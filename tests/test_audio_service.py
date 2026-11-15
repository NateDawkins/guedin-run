import io
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
import uuid
import wave
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from app_server import handler_class
from audio_service import AudioService, MAX_AUDIO_BYTES, transcribe_openai
from coach_service import CoachService, CoachError


def wav():
    out = io.BytesIO()
    with wave.open(out, 'wb') as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(16000)
        audio.writeframes(b'\0\0' * 1600)
    return out.getvalue()


class AudioTests(unittest.TestCase):
    def setUp(self):
        self.calls = []
        def provider(key, model, content, mime):
            self.calls.append((model, content, mime))
            return {'text': 'Je suis indisponible vendredi.', 'model': model}
        self.audio = AudioService('test-key', provider=provider)

    def test_retry_returns_same_transcript_without_second_call(self):
        rid = str(uuid.uuid4())
        first = self.audio.transcribe(rid, wav(), 'audio/wav')
        self.assertEqual(first, self.audio.transcribe(rid, wav(), 'audio/wav'))
        self.assertEqual(len(self.calls), 1)
        with self.assertRaises(CoachError):
            self.audio.transcribe(rid, wav()+b'\0', 'audio/wav')

    def test_invalid_audio_missing_key_and_busy_do_not_call_provider(self):
        for content, mime in ((b'not audio'*5, 'audio/mp4'), (wav(), 'text/plain'), (b'', 'audio/wav'), (b'0'*(MAX_AUDIO_BYTES+1), 'audio/wav')):
            with self.assertRaises(CoachError):
                self.audio.transcribe(str(uuid.uuid4()), content, mime)
        self.audio.key = ''
        with self.assertRaises(CoachError):
            self.audio.transcribe(str(uuid.uuid4()), wav(), 'audio/wav')
        self.audio.key = 'test-key'
        self.audio.lock.acquire()
        try:
            with self.assertRaises(CoachError):
                self.audio.transcribe(str(uuid.uuid4()), wav(), 'audio/wav')
        finally:
            self.audio.lock.release()
        self.assertEqual(self.calls, [])

    def test_provider_multipart_and_network_error(self):
        class Response(io.BytesIO):
            def __enter__(self): return self
            def __exit__(self, *args): self.close()
        with patch('audio_service.urllib.request.urlopen', return_value=Response(json.dumps({'text': 'Bonjour'}).encode())) as call:
            self.assertEqual(transcribe_openai('test-key', 'gpt-transcribe', wav(), 'audio/wav')['text'], 'Bonjour')
            request = call.call_args.args[0]
            self.assertIn(b'name="model"\r\n\r\ngpt-transcribe', request.data)
            self.assertIn(b'filename="message.wav"', request.data)
            self.assertIn(wav(), request.data)
            self.assertNotIn(b'test-key', request.data)
        with patch('audio_service.urllib.request.urlopen', side_effect=urllib.error.URLError('offline')):
            with self.assertRaises(CoachError):
                transcribe_openai('test-key', 'gpt-transcribe', wav(), 'audio/wav')

    def test_http_transcription_is_same_origin_and_does_not_create_chat(self):
        with tempfile.TemporaryDirectory() as temp:
            service = CoachService(Path(temp)/'coach.sqlite3', 'test-key')
            server = ThreadingHTTPServer(('127.0.0.1', 0), handler_class(service, audio=self.audio))
            threading.Thread(target=server.serve_forever, daemon=True).start()
            base = f'http://127.0.0.1:{server.server_port}'
            try:
                for origin, expected in (('https://example.com', 403), (base, 200)):
                    request = urllib.request.Request(base+'/api/transcriptions', data=wav(), headers={
                        'Content-Type': 'audio/wav', 'Origin': origin, 'X-Recording-ID': str(uuid.uuid4())})
                    if expected == 403:
                        with self.assertRaises(urllib.error.HTTPError) as err:
                            urllib.request.urlopen(request)
                        self.assertEqual(err.exception.code, expected)
                    else:
                        with urllib.request.urlopen(request) as response:
                            self.assertIn('vendredi', json.load(response)['text'])
                self.assertEqual(service.conversations(), [])
            finally:
                server.shutdown()
                server.server_close()


if __name__ == '__main__':
    unittest.main()
