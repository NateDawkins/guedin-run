import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from http.server import ThreadingHTTPServer

from coach_service import CoachService, CoachError, INSTRUCTIONS
from app_server import handler_class


class CoachTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.database = Path(self.tmp.name) / 'coach.sqlite3'
        self.calls = []

        def provider(key, model, history, context):
            self.calls.append(history)
            return {'text': 'Réponse de test', 'model': model,
                    'usage': {'input_tokens': 15, 'output_tokens': 5}}

        self.provider = provider
        self.service = CoachService(self.database, 'test-key', provider=provider)
        self.conversation = self.service.create()['id']

    def send(self, text='Message fictif', request_id=None):
        return self.service.send(self.conversation, request_id or str(uuid.uuid4()), text)

    def test_persistence_and_separate_conversations(self):
        self.send()
        restarted = CoachService(self.database, 'test-key', provider=self.provider)
        self.assertEqual(restarted.history(self.conversation)[0]['user'], 'Message fictif')
        other = restarted.create()['id']
        self.assertEqual(restarted.history(other), [])

    def test_shared_context_is_current_and_receipt_is_stable(self):
        memory = {'kind': 'personal', 'memory': 'dimanche'}
        contexts = []
        def provider(key, model, history, context):
            contexts.append(dict(context))
            return self.provider(key, model, history, context)
        self.service.context_provider = lambda: dict(memory)
        self.service.provider = provider
        turn = self.send()
        memory['memory'] = 'samedi'
        other = self.service.create()['id']
        self.service.send(other, str(uuid.uuid4()), 'Nouvelle discussion')
        self.assertEqual(contexts[-1]['memory'], 'samedi')
        self.assertEqual(self.service.context_for_turn(turn['request_id'])['memory'], 'dimanche')

    def test_retry_does_not_call_api_again(self):
        request_id = str(uuid.uuid4())
        first = self.send(request_id=request_id)
        self.assertEqual(first, self.send(request_id=request_id))
        self.assertEqual(len(self.calls), 1)
        with self.assertRaises(CoachError):
            self.send('Autre texte', request_id=request_id)

    def test_error_does_not_save_a_fake_reply(self):
        def failing(*args):
            raise CoachError('Indisponible')
        self.service.provider = failing
        with self.assertRaises(CoachError):
            self.send()
        self.assertEqual(self.service.history(self.conversation), [])
        self.assertTrue(self.service.lock.acquire(blocking=False))
        self.service.lock.release()

    def test_context_window_is_bounded_and_ordered(self):
        for i in range(10):
            self.send(f'Message {i}')
        self.assertEqual(len(self.calls[-1]), 17)
        self.assertEqual(self.calls[-1][0]['content'], 'Message 1')
        self.assertEqual(self.calls[-1][-1]['content'], 'Message 9')
        self.assertEqual(len(self.service.history(self.conversation)), 10)

    def test_validation_and_missing_key(self):
        for message in ('', ' ' * 4, 'a' * 6001, None):
            with self.assertRaises(CoachError):
                self.send(message)
        self.service.key = ''
        with self.assertRaises(CoachError):
            self.send()
        self.assertEqual(self.calls, [])
        self.assertEqual(self.service.context()['kind'], 'test')

    def test_http_boundaries(self):
        server = ThreadingHTTPServer(('127.0.0.1', 0), handler_class(self.service))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        base = f'http://127.0.0.1:{server.server_port}'
        with urllib.request.urlopen(base+'/api/health') as response:
            data = json.load(response)
        self.assertTrue(data['configured'])
        self.assertNotIn('test-key', json.dumps(data))
        with urllib.request.urlopen(base+'/app.js') as response:
            self.assertEqual(response.headers.get_content_type(), 'text/javascript')
        for path in ('/.env', '/.local/profile.json', '/../.env', '/%2e%2e/.env'):
            with self.assertRaises(urllib.error.HTTPError) as error:
                urllib.request.urlopen(base+path)
            self.assertEqual(error.exception.code, 404)
        request = urllib.request.Request(base+'/api/conversations', data=b'{}',
            headers={'Content-Type': 'application/json', 'Origin': 'https://example.com'})
        with self.assertRaises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(request)
        self.assertEqual(error.exception.code, 403)
        request = urllib.request.Request(base+'/api/conversations', data=b'{}',
            headers={'Content-Type': 'application/json', 'Origin': base})
        with urllib.request.urlopen(request) as response:
            self.assertEqual(response.status, 201)


if __name__ == '__main__':
    unittest.main()
