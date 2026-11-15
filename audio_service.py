"""Bounded file transcription. Recordings stay in memory and are never written to disk."""
import hashlib
import json
import threading
import urllib.error
import urllib.request
import uuid
from collections import OrderedDict

from coach_service import CoachError

MAX_AUDIO_BYTES = 8 * 1024 * 1024
FORMATS = {'audio/webm': 'webm', 'audio/mp4': 'mp4', 'audio/m4a': 'm4a', 'audio/x-m4a': 'm4a',
           'audio/wav': 'wav', 'audio/x-wav': 'wav', 'audio/mpeg': 'mp3', 'audio/mp3': 'mp3',
           'audio/ogg': 'ogg', 'audio/flac': 'flac', 'audio/x-flac': 'flac'}


def transcribe_openai(key, model, content, mime):
    boundary = 'guedin-' + uuid.uuid4().hex
    body = (f'--{boundary}\r\nContent-Disposition: form-data; name="model"\r\n\r\n{model}\r\n'
            f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="message.{FORMATS[mime]}"\r\n'
            f'Content-Type: {mime}\r\n\r\n').encode() + content + f'\r\n--{boundary}--\r\n'.encode()
    request = urllib.request.Request('https://api.openai.com/v1/audio/transcriptions', data=body,
        headers={'Authorization': 'Bearer ' + key, 'Content-Type': 'multipart/form-data; boundary=' + boundary})
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            result = json.load(response)
    except urllib.error.HTTPError as exc:
        if exc.code == 429:
            raise CoachError('Limite OpenAI atteinte. Votre audio reste disponible pour réessayer.', 429) from None
        if exc.code in (401, 403):
            raise CoachError('La connexion OpenAI est refusée. Vérifiez les permissions de la clé.', 503) from None
        if exc.code in (400, 404):
            raise CoachError('OpenAI refuse le format audio ou le modèle de transcription configuré.', 502) from None
        raise CoachError('La transcription OpenAI a échoué. Votre audio reste disponible.', 502) from None
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        raise CoachError('Connexion interrompue pendant la transcription. Vous pouvez réessayer.', 503) from None
    text = result.get('text') if isinstance(result, dict) else None
    text = text.strip() if isinstance(text, str) else ''
    if not text or len(text) > 12000:
        raise CoachError('Aucune transcription exploitable. Réessayez avec un message plus court.', 422)
    return {'text': text, 'model': model}


class AudioService:
    def __init__(self, key='', model='gpt-transcribe', provider=transcribe_openai):
        self.key, self.model, self.provider = key, model, provider
        self.lock, self.results = threading.Lock(), OrderedDict()

    def transcribe(self, request_id, content, content_type):
        try:
            uuid.UUID(request_id)
        except (ValueError, TypeError, AttributeError):
            raise CoachError('Identifiant d’enregistrement invalide.', 400) from None
        mime = content_type.split(';')[0].strip().lower()
        if mime not in FORMATS:
            raise CoachError('Format audio non pris en charge. Utilisez M4A, MP4, WebM, MP3, WAV, OGG ou FLAC.', 415)
        if not 12 <= len(content) <= MAX_AUDIO_BYTES:
            raise CoachError('Enregistrement vide ou supérieur à 8 Mo.', 413)
        # Reject text/HTML mislabeled as audio before sending a paid request.
        plausible = {'webm': content.startswith(b'\x1aE\xdf\xa3'),
            'mp4': content[4:8] == b'ftyp', 'm4a': content[4:8] == b'ftyp',
            'wav': content.startswith(b'RIFF') and content[8:12] == b'WAVE',
            'mp3': content.startswith(b'ID3') or content[:1] == b'\xff',
            'ogg': content.startswith(b'OggS'), 'flac': content.startswith(b'fLaC')}
        if not plausible[FORMATS[mime]]:
            raise CoachError('Ce fichier ne ressemble pas au format audio annoncé.', 415)
        digest = hashlib.sha256(content + mime.encode()).hexdigest()
        if not self.lock.acquire(blocking=False):
            raise CoachError('Une transcription est déjà en cours.', 409)
        try:
            if request_id in self.results:
                previous_hash, result = self.results[request_id]
                if previous_hash != digest:
                    raise CoachError('Cet identifiant correspond à un autre enregistrement.', 409)
                return result
            if not self.key:
                raise CoachError('La clé OpenAI n’est pas configurée sur le serveur.', 503)
            result = self.provider(self.key, self.model, content, mime)
            self.results[request_id] = (digest, result)
            if len(self.results) > 30:
                self.results.popitem(last=False)
            return result
        finally:
            self.lock.release()
