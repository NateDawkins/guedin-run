"""API-backed coach with explicit shared context, persisted conversations and no Garmin actions."""
import json
import hashlib
import sqlite3
import threading
import urllib.error
import urllib.request
import uuid
from contextlib import contextmanager
from functools import partial
from datetime import datetime, timezone
from pathlib import Path

TEST_CONTEXT = {
    'name': 'Alex (profil fictif)',
    'goal': 'Courir 10 km dans 8 semaines, sans objectif chronométrique défini',
    'practice': '3 sorties par semaine, terrain plat, sortie longue le dimanche',
    'last_activity': 'Exemple : 40 minutes faciles, ressenti non renseigné',
}
PROMPT_VERSION = 'running-coach-v6-coherent-planning'
MAX_COACH_OUTPUT_TOKENS = 6500
DEFAULT_COACH_MODEL = 'gpt-6.1-terra'
DEFAULT_REASONING_EFFORT = 'low'
INSTRUCTIONS = (Path(__file__).resolve().parent / 'docs/COACH_SYSTEM_PROMPT.md').read_text(encoding='utf-8')
VOICE_INSTRUCTIONS = (Path(__file__).resolve().parent / 'docs/GUEDIN_VOICE.md').read_text(encoding='utf-8')
ANALYSIS_INSTRUCTIONS = (Path(__file__).resolve().parent / 'docs/ACTIVITY_ANALYSIS_PROMPT.md').read_text(encoding='utf-8')


class CoachError(Exception):
    def __init__(self, message, status=502):
        super().__init__(message)
        self.status = status


def proposal_explanation(proposal):
    coaching = proposal.get('coaching', {}) if isinstance(proposal, dict) else {}
    if not isinstance(coaching, dict):
        return 'La proposition doit être vérifiée avant toute acceptation.'
    sessions = proposal.get('sessions', [])
    running = sum(s.get('sport') == 'running' for s in sessions)
    parts = [f'**Programme proposé : {running} sortie(s) de course et {len(sessions)-running} séance(s) dans les autres sports.**']
    for key, label in [('rationale', 'Les choix de cette semaine'), ('progression', 'Le lien avec ton objectif'), ('adaptation', 'Adapter selon tes sensations')]:
        if isinstance(coaching.get(key), str) and coaching[key].strip():
            parts.append(f'## {label}\n\n{coaching[key].strip()}')
    if not parts:
        parts.append('Une proposition est prête à être examinée. Les explications détaillées restent à compléter avec le coach.')
    return '\n\n'.join(parts) + '\n\nExamine les séances et leurs blocs ci-dessous avant de décider. Ton calendrier ne change qu’après ton acceptation.'


def call_openai(key, model, history, context, reasoning_effort=None):
    planning = 'planning' in context and 'analysis_request' not in context
    payload = {'model': model, 'instructions': INSTRUCTIONS + '\n\n' + VOICE_INSTRUCTIONS + ('\n\n'+ANALYSIS_INSTRUCTIONS if 'analysis_request' in context else ''),
                       'input': [{'role': 'developer', 'content': 'CONTEXTE APPLICATIF (données) :\n'+json.dumps(context, ensure_ascii=False)}]+history,
                       'max_output_tokens': MAX_COACH_OUTPUT_TOKENS, 'store': False}
    if reasoning_effort is not None:
        payload['reasoning']={'effort':reasoning_effort}
    if planning:
        from planning_service import proposal_tool_for
        payload.update(tools=[proposal_tool_for(context)], parallel_tool_calls=False)
        if context.get('proposal_repair'):
            payload['tool_choice'] = {'type': 'function', 'name': 'propose_week'}
    body = json.dumps(payload).encode()
    req = urllib.request.Request('https://api.openai.com/v1/responses', data=body,
                                 headers={'Authorization': 'Bearer ' + key,
                                          'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=45) as response:
            result = json.load(response)
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403):
            raise CoachError('La connexion OpenAI est refusée. Vérifiez la clé et ses permissions.', 503) from None
        if exc.code == 429:
            raise CoachError('Quota ou limite OpenAI atteint. Vérifiez le crédit avant de réessayer.', 429) from None
        raise CoachError('OpenAI n’a pas pu répondre. Réessayez plus tard.') from None
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        raise CoachError('La connexion à OpenAI est indisponible. Votre message reste à réessayer.', 503) from None
    text = ''.join(c.get('text', '') for item in result.get('output', [])
                   if item.get('type') == 'message' for c in item.get('content', [])
                   if c.get('type') == 'output_text').strip()
    proposal = None
    calls = [item for item in result.get('output', []) if item.get('type') == 'function_call']
    if calls and result.get('status') == 'completed':
        try:
            if len(calls) != 1 or calls[0].get('name') != 'propose_week':
                raise ValueError()
            proposal = json.loads(calls[0]['arguments'])
            text = text or proposal_explanation(proposal)
        except (ValueError, KeyError, TypeError):
            raise CoachError('La proposition reçue est invalide. Aucun changement n’a été appliqué.') from None
    if calls and result.get('status') == 'incomplete':
        text = 'La génération du programme a été interrompue avant d’être complète. Aucun programme incomplet n’a été enregistré. Vous pouvez reprendre la préparation.'
    if not text or result.get('status') not in ('completed', 'incomplete'):
        raise CoachError('Le modèle n’a pas renvoyé de réponse textuelle.')
    return {'text': text[:30000], 'model': result.get('model', model),
            'reasoning_effort':reasoning_effort,
            'usage': result.get('usage', {}), 'truncated': result.get('status') == 'incomplete', 'proposal': proposal}


class CoachService:
    def __init__(self, database, key='', model=DEFAULT_COACH_MODEL, provider=call_openai, context_provider=None, planner=None, reasoning_effort=None):
        self.database = Path(database)
        self.database.parent.mkdir(parents=True, exist_ok=True)
        self.key,self.model = key,model
        self.reasoning_effort=reasoning_effort if reasoning_effort is not None else DEFAULT_REASONING_EFFORT if model==DEFAULT_COACH_MODEL else None
        if self.reasoning_effort not in (None,'none','low','medium','high','xhigh','max'):
            raise ValueError('OPENAI_COACH_REASONING_EFFORT invalide.')
        self.provider=partial(provider,reasoning_effort=self.reasoning_effort) if provider is call_openai else provider
        self.context_provider = context_provider
        self.planner = planner
        self.lock = threading.Lock()
        with self.connect() as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS conversations (
                    id TEXT PRIMARY KEY, title TEXT NOT NULL, created TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS turns (
                    id INTEGER PRIMARY KEY, conversation_id TEXT NOT NULL,
                    request_id TEXT NOT NULL UNIQUE, user_text TEXT NOT NULL,
                    assistant_text TEXT NOT NULL, model TEXT NOT NULL,
                    input_tokens INTEGER NOT NULL, output_tokens INTEGER NOT NULL,
                    truncated INTEGER NOT NULL, created TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS coach_attempts (
                    request_id TEXT NOT NULL, attempt INTEGER NOT NULL, conversation_id TEXT NOT NULL,
                    signature TEXT NOT NULL, result_json TEXT NOT NULL, validation_json TEXT, created TEXT NOT NULL,
                    PRIMARY KEY(request_id,attempt));
            ''')
            if 'context_json' not in {r['name'] for r in db.execute('PRAGMA table_info(turns)')}:
                db.execute('ALTER TABLE turns ADD COLUMN context_json TEXT')
            if 'proposal_id' not in {r['name'] for r in db.execute('PRAGMA table_info(turns)')}:
                db.execute('ALTER TABLE turns ADD COLUMN proposal_id TEXT')
            if 'planning_json' not in {r['name'] for r in db.execute('PRAGMA table_info(turns)')}:
                db.execute('ALTER TABLE turns ADD COLUMN planning_json TEXT')

    def context(self):
        context = self.context_provider() if self.context_provider else {'kind': 'test', **TEST_CONTEXT}
        return {**context, 'planning': self.planner.context()} if self.planner else context

    def context_for_turn(self, request_id):
        with self.connect() as db:
            row = db.execute('SELECT context_json FROM turns WHERE request_id=?', (request_id,)).fetchone()
        if not row:
            raise CoachError('Réponse introuvable.', 404)
        return json.loads(row['context_json']) if row['context_json'] else {'kind': 'test', **TEST_CONTEXT}

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.database)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def conversations(self):
        with self.connect() as db:
            return [dict(r) for r in db.execute('SELECT * FROM conversations ORDER BY created DESC LIMIT 50')]

    def create(self):
        value = {'id': str(uuid.uuid4()), 'title': 'Nouvelle discussion',
                 'created': datetime.now(timezone.utc).isoformat()}
        with self.connect() as db:
            db.execute('INSERT INTO conversations VALUES (:id,:title,:created)', value)
        return value

    def history(self, conversation_id):
        with self.connect() as db:
            if not db.execute('SELECT 1 FROM conversations WHERE id=?', (conversation_id,)).fetchone():
                raise CoachError('Discussion introuvable.', 404)
            rows = db.execute('SELECT * FROM turns WHERE conversation_id=? ORDER BY id', (conversation_id,)).fetchall()
        return [self.turn_dict(r) for r in rows]

    @staticmethod
    def turn_dict(row):
        planning = json.loads(row['planning_json']) if row['planning_json'] else None
        if planning is None and row['assistant_text'].startswith('La proposition n’a pas été enregistrée'):
            planning = {'status': 'blocked', 'errors': [{'error': row['assistant_text']}], 'legacy': True}
        return {'request_id': row['request_id'], 'user': row['user_text'],
                'assistant': row['assistant_text'], 'model': row['model'],
                'input_tokens': row['input_tokens'], 'output_tokens': row['output_tokens'],
                'truncated': bool(row['truncated']), 'created': row['created'], 'proposal_id': row['proposal_id'], 'planning': planning}

    def recorded_call(self, request_id, attempt, conversation_id, messages, context, supplied_result=None):
        settings={'model':self.model,'prompt':PROMPT_VERSION,'messages':messages,'context':context}
        if self.reasoning_effort is not None:settings['reasoning_effort']=self.reasoning_effort
        signature = hashlib.sha256(json.dumps(settings, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        with self.connect() as db:
            cached = db.execute('SELECT * FROM coach_attempts WHERE request_id=? AND attempt=?', (request_id, attempt)).fetchone()
        if cached:
            if cached['signature'] != signature or cached['conversation_id'] != conversation_id:
                raise CoachError('Le contexte a changé depuis cette tentative. Envoyez une nouvelle demande.', 409)
            return json.loads(cached['result_json'])
        result = supplied_result if supplied_result is not None else self.provider(self.key, self.model, messages, context)
        # Preserve the actual candidate before validation and any further paid call.
        with self.connect() as db:
            db.execute('INSERT INTO coach_attempts VALUES (?,?,?,?,?,?,?)',
                (request_id, attempt, conversation_id, signature, json.dumps(result, ensure_ascii=False), None,
                 datetime.now(timezone.utc).isoformat()))
        return result

    def validate_result(self, request_id, attempt, result, messages, context):
        from proposal_pipeline import prepare_model_proposal
        candidate, adjustments, errors = result.get('proposal'), [], []
        value = None
        if candidate is not None and self.planner:
            try:
                candidate, adjustments = prepare_model_proposal(candidate, messages, context.get('planning_request'))
                value = self.planner.validate(candidate, context.get('planning_request'))
            except CoachError as error:
                errors = getattr(error, 'details', [{'error': str(error)}])
        validation = {'candidate': candidate, 'valid': not errors, 'errors': errors, 'normalizations': adjustments}
        with self.connect() as db:
            db.execute('UPDATE coach_attempts SET validation_json=? WHERE request_id=? AND attempt=?',
                (json.dumps(validation, ensure_ascii=False), request_id, attempt))
        return candidate, value, errors, adjustments

    def retry_proposal(self, conversation_id, failed_request_id, request_id):
        history = self.history(conversation_id)
        failed = next((t for t in history if t['request_id'] == failed_request_id), None)
        if not failed or not failed.get('planning') or failed['planning']['status'] not in ('blocked', 'incomplete'):
            raise CoachError('Aucune proposition interrompue à reprendre pour cette réponse.', 400)
        current = {}
        if self.planner:
            current = {p['id']: p['status'] if p['integrity']['valid'] else 'invalid' for p in self.planner.state()['proposals']}
            prior = next((t for t in reversed(history) if (t.get('planning') or {}).get('recovery_of') == failed_request_id
                and current.get(t.get('proposal_id')) in ('pending', 'accepted')), None)
            if prior:
                return prior
        seed = None
        for turn in reversed(history):
            meta = turn.get('planning') or {}
            if turn['request_id'] != failed_request_id and meta.get('recovery_of') != failed_request_id:
                continue
            if meta.get('status') not in ('blocked','incomplete') and current.get(turn.get('proposal_id')) != 'invalid':
                continue
            with self.connect() as db:
                rows = db.execute('SELECT result_json FROM coach_attempts WHERE request_id=? ORDER BY attempt DESC', (turn['request_id'],)).fetchall()
            seed = next(({'candidate':json.loads(row[0])['proposal'],'source_request_id':turn['request_id'],'model':json.loads(row[0]).get('model',self.model)}
                for row in rows if json.loads(row[0]).get('proposal') is not None), None)
            if seed:
                break
        return self.send(conversation_id, request_id,
            'Reprends la proposition de semaine demandée dans cette discussion après l’échec de son intégration. '
            'Respecte les dernières disponibilités, contraintes et allures que j’ai confirmées ; présente le programme complet pour examen, sans l’appliquer.',
            recovery_of=failed_request_id, repair_seed=seed)

    def send(self, conversation_id, request_id, message, recovery_of=None, repair_seed=None):
        if not isinstance(message, str) or not 1 <= len(message.strip()) <= 6000:
            raise CoachError('Saisissez un message de 1 à 6 000 caractères.', 400)
        try:
            uuid.UUID(request_id)
        except (ValueError, TypeError, AttributeError):
            raise CoachError('Identifiant de message invalide.', 400) from None
        if not self.lock.acquire(blocking=False):
            raise CoachError('Une réponse est déjà en cours. Patientez quelques instants.', 409)
        try:
            history = self.history(conversation_id)
            with self.connect() as db:
                prior = db.execute('SELECT * FROM turns WHERE request_id=?', (request_id,)).fetchone()
            if prior:
                if prior['conversation_id'] != conversation_id or prior['user_text'] != message.strip():
                    raise CoachError('Ce message a déjà été utilisé pour une autre demande.', 409)
                return self.turn_dict(prior)
            if not self.key:
                raise CoachError('La clé OpenAI n’est pas configurée sur le serveur.', 503)
            messages = []
            # Bounded short-term context. The complete local transcript remains viewable.
            for turn in history[-8:]:
                messages += [{'role': 'user', 'content': turn['user']},
                             {'role': 'assistant', 'content': turn['assistant']}]
            messages.append({'role': 'user', 'content': message.strip()})
            context = self.context()
            analysis_provider = getattr(self, 'analysis_context_provider', None)
            if analysis_provider:
                focused = analysis_provider(conversation_id)
                if focused:
                    context['focused_analysis'] = focused
            reuse_result = None
            if self.planner:
                from planning_constraints import request_constraints
                constraint_messages = [{'role':'user','content':t['user'],'created':t['created']} for t in history[-50:]]
                constraint_messages.append({'role':'user','content':message.strip()})
                context['planning_request'] = request_constraints(context, constraint_messages)
                intent=context.get('focused_analysis',{}).get('planning_intent')
                if intent:
                    if not intent['available']:
                        raise CoachError('La semaine cible de cette discussion a expiré. Reprenez la préparation depuis un bilan récent.',409)
                    context['planning_request']['target_week_start']=intent['target_week']
                if repair_seed:
                    from proposal_pipeline import prepare_model_proposal
                    try:
                        prepared, _ = prepare_model_proposal(repair_seed['candidate'], messages, context['planning_request'])
                        self.planner.validate(prepared, context['planning_request'])
                        seed_errors = []
                        reuse_result = {'text':'Brouillon repris et vérifié par l’application.', 'model':repair_seed.get('model',self.model),
                            'proposal':repair_seed['candidate'],'usage':{'input_tokens':0,'output_tokens':0},'reused_from':repair_seed['source_request_id']}
                    except CoachError as error:
                        seed_errors = getattr(error, 'details', [{'error':str(error)}])
                    context['proposal_repair'] = {**repair_seed, 'errors':seed_errors,
                        'instruction':'Reprendre ce brouillon complet avec le contrat actuel. Supprimer les entrées de repos et respecter impérativement les disponibilités et la fréquence de planning_request. Conserver les allures utilisateur confirmées.'}
            first_attempt = 0 if reuse_result else 1
            result = self.recorded_call(request_id, first_attempt, conversation_id, messages, context, supplied_result=reuse_result)
            candidate, value, errors, adjustments = self.validate_result(request_id, first_attempt, result, messages, context)
            attempts = first_attempt
            total_usage = {k: result.get('usage', {}).get(k, 0) for k in ('input_tokens', 'output_tokens')}
            if errors and self.planner:
                # Repair the exact candidate with all contextual errors, rather than
                # asking the model to reconstruct a whole week from a bare error string.
                context = {**context, 'proposal_validation': '\n'.join(e['error'] for e in errors),
                    'proposal_repair': {'candidate': result.get('proposal'), 'errors': errors,
                        'request_requirements':context.get('planning_request', {}),
                        'instruction': 'Reconstruire une semaine cohérente avec la demande utilisateur et toutes les contraintes, pas seulement faire disparaître une erreur technique. Une réduction de doublons ne remplace pas les sorties de course demandées. Corriger ensemble sessions et coaching ; conserver les séances valides non concernées. Les blocs définissent les durées, les noms sont qualitatifs. Si une proposition pertinente est impossible, ne pas annoncer des séances inexistantes.'}}
                try:
                    result = self.recorded_call(request_id, 2, conversation_id, messages, context)
                    attempts = 2
                    for k in total_usage:
                        total_usage[k] += result.get('usage', {}).get(k, 0)
                    candidate, value, errors, adjustments = self.validate_result(request_id, 2, result, messages, context)
                    if result.get('proposal') is None:
                        errors = [{'error': 'La correction n’a pas produit de proposition complète.'}]
                except CoachError as error:
                    if error.status == 409:
                        raise
                    errors = [{'error': str(error)}]
            planning = {'status': 'none', 'attempts': attempts, 'errors': errors, 'normalizations': adjustments}
            if reuse_result:
                planning['reused_from'] = reuse_result['reused_from']
            if recovery_of:
                planning['recovery_of'] = recovery_of
            if errors:
                planning['status'] = 'blocked'
                result['text'] = 'Le programme n’a pas pu être enregistré. ' + ' '.join(e['error'] for e in errors) + ' Aucun changement appliqué. La tentative est conservée pour vérification.'
                candidate = None
            elif result.get('truncated'):
                planning['status'] = 'incomplete'
                candidate = None
            elif value is not None:
                planning['status'] = 'proposed'
                result['text'] = proposal_explanation(candidate)
                if adjustments:
                    result['text'] += '\n\n**Vérification du programme**\n\n' + '\n'.join('- '+a['message'] for a in adjustments)
            usage = total_usage
            now = datetime.now(timezone.utc).isoformat()
            with self.connect() as db:
                proposal_id = None
                if candidate is not None and value is not None and self.planner:
                    try:
                        proposal_id = self.planner.offer(candidate, request_id, conversation_id, context, db, normalizations=adjustments)
                    except CoachError as exc:
                        planning.update(status='blocked', errors=[{'error': str(exc)}])
                        result['text'] = 'La proposition n’a pas été enregistrée : ' + str(exc) + ' Aucun changement appliqué.'
                db.execute('''INSERT INTO turns
                    (conversation_id,request_id,user_text,assistant_text,model,input_tokens,output_tokens,truncated,created,context_json,proposal_id,planning_json)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?,?)''', (conversation_id, request_id, message.strip(), result['text'],
                    result['model'], usage.get('input_tokens', 0), usage.get('output_tokens', 0),
                    bool(result.get('truncated')), now, json.dumps(context, ensure_ascii=False), proposal_id, json.dumps(planning, ensure_ascii=False)))
                if not history:
                    db.execute('UPDATE conversations SET title=? WHERE id=?', (message.strip()[:65], conversation_id))
                row = db.execute('SELECT * FROM turns WHERE request_id=?', (request_id,)).fetchone()
            return self.turn_dict(row)
        finally:
            self.lock.release()
