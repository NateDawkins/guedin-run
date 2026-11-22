"""Serve the app over loopback, optionally behind private Tailscale Serve."""
import argparse
import json
import os
import re
import socket
from dataclasses import dataclass
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit, unquote

from dotenv import load_dotenv
from coach_service import CoachError, CoachService, TEST_CONTEXT, PROMPT_VERSION, MAX_COACH_OUTPUT_TOKENS,DEFAULT_COACH_MODEL,DEFAULT_REASONING_EFFORT
from athlete_context import AthleteContext,today
from planning_service import PlanningService
from audio_service import AudioService, MAX_AUDIO_BYTES
from garmin_workouts import GarminWorkouts, session_key
from activity_calendar import ActivityCalendar
from garmin_sync import GarminSync
from analysis_service import AnalysisService
from garmin_references import GarminReferences
from training_history import history_summary

ROOT = Path(__file__).resolve().parent
WEB = ROOT / 'web'


@dataclass(frozen=True)
class ServeAccess:
    origin: str
    login: str

    def __post_init__(self):
        label = r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?'
        if not re.fullmatch(rf'https://{label}\.{label}\.ts\.net', self.origin):
            raise ValueError('GUEDIN_TAILSCALE_ORIGIN doit être une adresse https://machine.reseau.ts.net sans chemin ni port.')
        if not re.fullmatch(r'[!-~]+', self.login):
            raise ValueError('GUEDIN_TAILSCALE_LOGIN doit contenir le nom de connexion Tailscale autorisé.')

    @classmethod
    def from_environment(cls):
        origin = os.getenv('GUEDIN_TAILSCALE_ORIGIN', '').strip()
        login = os.getenv('GUEDIN_TAILSCALE_LOGIN', '').strip()
        return cls(origin, login) if origin or login else None

    def matches(self, host, headers):
        # Serve replaces these headers and connects from loopback. The application
        # port must never be reachable from another machine or a generic proxy.
        return (f'https://{host}' == self.origin
                and headers.get_all('X-Forwarded-Host') == [host]
                and headers.get_all('X-Forwarded-Proto') == ['https']
                and headers.get_all('Tailscale-User-Login') == [self.login]
                and 'Tailscale-Funnel-Request' not in headers)


class LocalAppServer(ThreadingHTTPServer):
    # Serve can open several loopback connections at once while a browser
    # downloads the app scripts. The default queue of five can overflow on Windows.
    request_queue_size = 64

    # Windows SO_REUSEADDR can let two servers bind the same port, leaving an
    # older process handling requests. Fail visibly instead of sharing a port.
    allow_reuse_address = False

    def server_bind(self):
        if hasattr(socket, 'SO_EXCLUSIVEADDRUSE'):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def handler_class(service, athlete=None, audio=None, workouts=None, calendar=None, sync=None, analysis=None,
                  references=None, *, serve_access=None):
    class Handler(SimpleHTTPRequestHandler):
        extensions_map = {**SimpleHTTPRequestHandler.extensions_map,
                          '.js': 'text/javascript', '.css': 'text/css',
                          '.html': 'text/html', '.webmanifest': 'application/manifest+json',
                          '.svg': 'image/svg+xml', '.png': 'image/png'}

        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(WEB), **kwargs)

        def log_message(self, *args):
            # Never log request payloads, credentials or conversation contents.
            pass

        def end_headers(self):
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Referrer-Policy', 'same-origin')
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Frame-Options','DENY')
            self.send_header('Permissions-Policy','camera=(), geolocation=(), microphone=(self)')
            self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src 'self' https://fonts.gstatic.com data:; img-src 'self' data: blob:; media-src 'self' blob:; connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'")
            super().end_headers()

        def allowed_origin(self):
            hosts = self.headers.get_all('Host', [])
            if len(hosts) != 1 or self.client_address[0] != '127.0.0.1':
                return None
            host = hosts[0]
            proxy_headers = ('Forwarded', 'X-Forwarded-Host', 'X-Forwarded-Proto', 'X-Forwarded-For',
                             'Tailscale-User-Login', 'Tailscale-Funnel-Request')
            local_hosts = (f'127.0.0.1:{self.server.server_port}', f'localhost:{self.server.server_port}')
            if host in local_hosts and not any(name in self.headers for name in proxy_headers):
                return f'http://{host}'
            if serve_access and serve_access.matches(host, self.headers):
                return serve_access.origin
            return None

        def write_json(self, status, payload):
            data = json.dumps(payload, ensure_ascii=False).encode('utf-8')
            self.send_response(status)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if not self.allowed_origin():
                return self.write_json(403, {'error': 'Accès refusé.'})
            path = urlsplit(self.path).path
            try:
                if path == '/api/health':
                    return self.write_json(200, {'mode': 'personal' if athlete else 'test', 'configured': bool(service.key),
                        'model': service.model, 'reasoning_effort':service.reasoning_effort, 'context': service.context(), 'history_turns': 8,
                        'planning': bool(service.planner), 'voice': bool(audio and audio.key),
                        'analysis': bool(analysis),
                        'garmin_references':bool(references),
                        'coach_prompt_version': PROMPT_VERSION, 'max_output_tokens': MAX_COACH_OUTPUT_TOKENS,
                        'transcription_model': audio.model if audio else None})
                if path == '/api/planning' and service.planner:
                    planning = service.planner.state()
                    planning['previous_week'] = service.planner.previous_week()
                    if workouts:
                        for week in planning['weeks'] + [planning['previous_week']]:
                            for session in week['sessions']:
                                session['session_key'] = session_key(session)
                                session['pace_issues'] = service.planner.pace_errors(session, 0)
                        planning['garmin_transfers'] = workouts.receipts()
                    if calendar:
                        planning['calendar'] = calendar.state(planning)
                    if sync:
                        planning['garmin_import'] = sync.state()
                    if analysis:
                        planning['analysis_flow'] = analysis.state()
                    return self.write_json(200, planning)
                if path == '/api/analysis' and analysis:
                    return self.write_json(200, analysis.state())
                if path.startswith('/api/analysis/discussion/') and analysis:
                    return self.write_json(200, analysis.discussion_info(path.removeprefix('/api/analysis/discussion/')))
                if path.startswith('/api/analysis/receipt/') and analysis:
                    return self.write_json(200, analysis.receipt(path.removeprefix('/api/analysis/receipt/')))
                if path.startswith('/api/analysis/activity/') and analysis:
                    return self.write_json(200, analysis.detail('activity',path.removeprefix('/api/analysis/activity/')))
                if path.startswith('/api/analysis/week/') and analysis:
                    return self.write_json(200, analysis.detail('week',path.removeprefix('/api/analysis/week/')))
                if path == '/api/garmin/status' and sync:
                    return self.write_json(200, {'import': sync.state(), 'transfers': workouts.receipts()})
                if path == '/api/athlete' and athlete:
                    return self.write_json(200, athlete.state())
                if path == '/api/history' and athlete:
                    return self.write_json(200,history_summary(athlete,service.planner.clock() if service.planner else today()))
                if path == '/api/context':
                    return self.write_json(200, service.context())
                if path.startswith('/api/context-for-turn/'):
                    return self.write_json(200, service.context_for_turn(path.removeprefix('/api/context-for-turn/')))
                if path == '/api/conversations':
                    return self.write_json(200, {'conversations': service.conversations()})
                if path.startswith('/api/conversations/'):
                    cid = path.removeprefix('/api/conversations/')
                    return self.write_json(200, {'turns': service.history(cid)})
                if path.startswith('/api/'):
                    return self.write_json(404, {'error': 'Route introuvable.'})
            except CoachError as exc:
                return self.write_json(exc.status, {'error': str(exc)})
            target = (WEB / unquote(path).lstrip('/')).resolve()
            if not target.is_relative_to(WEB) or target.is_symlink() or not target.is_file() and path != '/':
                return self.write_json(404, {'error': 'Fichier introuvable.'})
            if target.is_file() and any(part.startswith('.') for part in target.relative_to(WEB).parts):
                return self.write_json(404, {'error': 'Fichier introuvable.'})
            super().do_GET()

        def do_HEAD(self):
            if not self.allowed_origin():
                return self.write_json(403, {'error': 'Accès refusé.'})
            return self.write_json(405, {'error': 'Méthode indisponible.'})

        def do_POST(self):
            origin = self.allowed_origin()
            if not origin or self.headers.get_all('Origin') != [origin] or self.headers.get('Sec-Fetch-Site') == 'cross-site':
                return self.write_json(403, {'error': 'Origine refusée.'})
            if self.path == '/api/transcriptions' and audio:
                try:
                    if self.headers.get('Transfer-Encoding'):
                        raise CoachError('Taille de fichier requise.', 400)
                    length = int(self.headers.get('Content-Length', '0'))
                    if not 0 < length <= MAX_AUDIO_BYTES:
                        raise CoachError('Enregistrement vide ou supérieur à 8 Mo.', 413)
                    self.connection.settimeout(30)
                    content = self.rfile.read(length)
                    if len(content) != length:
                        raise CoachError('Enregistrement incomplet.', 400)
                    return self.write_json(200, audio.transcribe(self.headers.get('X-Recording-ID'), content,
                        self.headers.get('Content-Type', '')))
                except CoachError as exc:
                    return self.write_json(exc.status, {'error': str(exc)})
                except (ValueError, TimeoutError, OSError):
                    return self.write_json(400, {'error': 'Enregistrement incomplet ou invalide.'})
            if self.headers.get('Content-Type', '').split(';')[0] != 'application/json':
                return self.write_json(415, {'error': 'Contenu JSON attendu.'})
            if self.headers.get('Transfer-Encoding'):
                return self.write_json(400,{'error':'Taille de requête explicite requise.'})
            try:
                length = int(self.headers.get('Content-Length', '0'))
                if not 0 < length <= 40000:
                    return self.write_json(413, {'error': 'Message trop volumineux.'})
                self.connection.settimeout(30)
                data = json.loads(self.rfile.read(length))
                if not isinstance(data, dict):
                    raise ValueError()
            except (ValueError, UnicodeError,TimeoutError,OSError):
                return self.write_json(400, {'error': 'Requête invalide.'})
            try:
                if self.path == '/api/conversations':
                    return self.write_json(201, service.create())
                if self.path == '/api/athlete' and athlete:
                    return self.write_json(200, athlete.save_athlete(data))
                if self.path == '/api/goals' and athlete:
                    return self.write_json(200, athlete.save_goal(data))
                if self.path == '/api/garmin/references/preview' and references:
                    return self.write_json(200, references.preview())
                if self.path == '/api/garmin/references/apply' and references:
                    return self.write_json(200, references.apply(data))
                if self.path == '/api/memories' and athlete:
                    return self.write_json(200, athlete.save_memory(data))
                if self.path == '/api/memories/remove' and athlete:
                    return self.write_json(200, athlete.remove_memory(data.get('id')))
                if self.path == '/api/activity-note' and athlete:
                    result = athlete.save_note(data)
                    if analysis:
                        analysis.review(data.get('activity_id'),'debriefed' if data.get('text','').strip() else 'seen')
                    return self.write_json(200, result)
                if self.path == '/api/analysis/generate' and analysis:
                    return self.write_json(200, analysis.generate(data))
                if self.path == '/api/analysis/review' and analysis:
                    return self.write_json(200, analysis.review(data.get('activity_id'),data.get('status'),data.get('question')))
                if self.path == '/api/analysis/discuss' and analysis:
                    return self.write_json(200, analysis.discuss(data.get('request_id')))
                if self.path == '/api/analysis/prepare-week' and analysis:
                    return self.write_json(200,analysis.prepare_week(data))
                if self.path == '/api/planning/decision' and service.planner:
                    return self.write_json(200, service.planner.decide(data.get('id'), data.get('decision')))
                if self.path == '/api/garmin/preview' and workouts:
                    return self.write_json(200, workouts.preview(data.get('session_key')))
                if self.path == '/api/garmin/send' and workouts:
                    return self.write_json(200, workouts.send(data.get('session_key'), data.get('preview_hash')))
                if self.path == '/api/garmin/received' and workouts and data.get('received') is True:
                    return self.write_json(200, workouts.confirm_received(data.get('session_key')))
                if self.path == '/api/garmin/import' and sync:
                    return self.write_json(202, sync.start(data))
                if self.path == '/api/calendar/link' and calendar:
                    return self.write_json(200, calendar.link(data.get('session_key'), data.get('activity_id')))
                if self.path == '/api/calendar/unlink' and calendar:
                    return self.write_json(200, calendar.unlink(data.get('activity_id')))
                if self.path == '/api/messages':
                    result = service.send(data.get('conversation_id'), data.get('request_id'), data.get('message'))
                    return self.write_json(200, result)
                if self.path == '/api/messages/retry-proposal':
                    return self.write_json(200, service.retry_proposal(data.get('conversation_id'), data.get('failed_request_id'), data.get('request_id')))
                return self.write_json(404, {'error': 'Route introuvable.'})
            except CoachError as exc:
                return self.write_json(exc.status, {'error': str(exc)})
            except Exception:
                return self.write_json(500, {'error': 'Le serveur a rencontré une erreur. Réessayez plus tard.'})
    return Handler


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--port', type=int, default=8766)
    args = parser.parse_args()
    load_dotenv(ROOT / '.env')
    try:
        serve_access = ServeAccess.from_environment()
    except ValueError as error:
        parser.error(str(error))
    athlete = AthleteContext(ROOT / '.local/athlete.sqlite3', ROOT / '.local/profile.json', ROOT / '.local/activities.sqlite3')
    database = ROOT / '.local/coach-personal.sqlite3'
    planner = PlanningService(database, athlete.snapshot, require_running_pace=True)
    key = os.getenv('OPENAI_API_KEY', '').strip()
    model=os.getenv('OPENAI_COACH_MODEL',DEFAULT_COACH_MODEL).strip() or DEFAULT_COACH_MODEL
    effort=os.getenv('OPENAI_COACH_REASONING_EFFORT',DEFAULT_REASONING_EFFORT if model==DEFAULT_COACH_MODEL else '').strip() or None
    service = CoachService(database, key, model,
                           context_provider=athlete.snapshot, planner=planner,reasoning_effort=effort)
    audio = AudioService(key, os.getenv('OPENAI_TRANSCRIPTION_MODEL', 'gpt-transcribe'))
    integration_db = ROOT / '.local/garmin-integration.sqlite3'
    workouts = GarminWorkouts(integration_db, planner)
    calendar = ActivityCalendar(integration_db, planner, athlete)
    sync = GarminSync(workouts, athlete.activities_file)
    analysis = AnalysisService(ROOT / '.local/analyses.sqlite3', athlete, planner, calendar, service)
    references = GarminReferences(athlete,workouts.lock)
    service.analysis_context_provider = analysis.conversation_context
    server = LocalAppServer(('127.0.0.1', args.port), handler_class(
        service, athlete, audio, workouts, calendar, sync, analysis, references, serve_access=serve_access))
    print(f'Guedin Run : http://127.0.0.1:{args.port}/#coach', flush=True)
    if serve_access:
        print(f'Adresse configurée pour Tailscale Serve : {serve_access.origin}/', flush=True)
    print('Coach API · profil sportif et résumés Garmin locaux · Ctrl+C pour arrêter.', flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == '__main__':
    main()
