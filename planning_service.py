"""Local weekly proposals. Only an explicit decision may change the accepted calendar."""
import hashlib
import json
import sqlite3
import uuid
import copy
from contextlib import contextmanager
from datetime import date, timedelta
from pathlib import Path

from athlete_context import today, stamp
from coach_service import CoachError
from workout_contract import normalize_session, running_pace_issues, session_input
from planning_constraints import constraint_errors, explanation_errors


def fingerprint(context):
    # The plan has its own revision. The remaining context must still match at acceptance.
    value = {k: v for k, v in context.items() if k not in ('planning', 'proposal_validation', 'proposal_repair', 'planning_request', 'focused_analysis')}
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def object_schema(properties):
    return {'type': 'object', 'properties': properties, 'required': list(properties), 'additionalProperties': False}


PROPOSAL_TOOL = {
    'type': 'function', 'name': 'propose_week', 'strict': True,
    'description': 'Préparer une proposition de semaine complète, jamais appliquer un changement. '
                   'Utiliser seulement à la demande de l’utilisateur et quand les informations nécessaires sont connues. '
                   'Pour adapter, conserver toutes les autres séances futures de cette semaine. '
                   'Les jours absents restent sans séance. OMITTRE les jours de repos de sessions : ne jamais créer de séance Repos ni de bloc vide. Durées en secondes, récupérations entre répétitions seulement.',
    'parameters': object_schema({
        'week_start': {'type': 'string', 'description': 'Lundi ISO YYYY-MM-DD, cette semaine ou la suivante.'},
        'coaching': object_schema({
            'title': {'type': 'string', 'description': 'Intention de semaine, titre court sans durée inventée.'},
            'objective': {'type': 'string', 'description': 'Objectif de cette semaine, 240 caractères maximum.'},
            'rationale': {'type': 'string', 'description': 'Bilan des données disponibles, choix des séances et bénéfices attendus. Plusieurs paragraphes, 3500 caractères maximum.'},
            'progression': {'type': 'string', 'description': 'Lien avec la course et la phase de préparation, 2000 caractères maximum.'},
            'adaptation': {'type': 'string', 'description': 'Récupération, contraintes et possibilités pour alléger ou déplacer, 1500 caractères maximum.'}
        }),
        'sessions': {'type': 'array', 'maxItems':14, 'items': object_schema({
            'date': {'type': 'string', 'description': 'Date ISO future ou aujourd’hui, dans la semaine choisie.'},
            'time_slot': {'type':'string', 'enum':['unspecified','morning','midday','evening'],
                          'description':'Créneau déclaré : morning=matin, midday=midi, evening=soir. unspecified si non précisé. Respecter running_time_slots ; justifier dans purpose un créneau conditionnel.'},
            'name': {'type': 'string', 'description': 'Nom QUALITATIF de la séance, sans durée totale ni nombre de répétitions. Exemples : Endurance fondamentale, Seuil long. Les durées et fractions affichées sont calculées par l’application depuis les blocs.'},
            'sport': {'type': 'string', 'enum': ['running', 'climbing', 'cycling']},
            'category': {'type': 'string', 'enum': ['ef', 'long', 'threshold', 'specific', 'vo2', 'recovery', 'other']},
            'notes': {'type': 'string', 'description': 'Consignes et objectif de la séance, sans inventer de mesures.'},
            'purpose': {'type': 'string', 'description': 'Pourquoi cette séance : adaptation visée, lien avec l’objectif et place dans la semaine. 2000 caractères maximum.'},
            'blocks': {'type': 'array', 'minItems':1, 'maxItems':12, 'items': object_schema({
                'phase': {'type': 'string', 'enum': ['warmup', 'work', 'recovery', 'cooldown', 'other']},
                'label': {'type': 'string', 'description': 'Terme technique : Échauffement, Travail au seuil, Retour au calme…'},
                'duration_seconds': {'type': ['integer', 'null'], 'description': 'Durée d’UNE répétition. Pour 3 × 10 min : 600. null si prescription en distance.'},
                'distance_meters': {'type': ['integer', 'null'], 'description': 'Distance d’UNE répétition. Pour 2 × 3 km : 3000. null si prescription en durée.'},
                'repetitions': {'type': 'integer', 'description': 'Nombre de répétitions. Pour 3 × 10 min : 3, jamais 10. Pour 2 × 3 km : 2.'},
                'recovery_seconds': {'type': 'integer', 'description': 'Récupération entre répétitions uniquement ; 0 si repetitions=1.'},
                'target': {'type': 'string', 'description': 'Si planning.require_running_pace est vrai, cible de course en m:ss min/km ou m:ss–m:ss min/km, sans autre texte. Autres sports : effort expliqué.'},
                'recovery_target': {'type': 'string', 'description': 'Même format d’allure pour les récupérations de course si planning.require_running_pace est vrai. Chaîne vide sans récupération.'}
            })}
        })}
    })
}


def proposal_tool_for(context):
    """Use one session shape for mixed-sport arrays.

    Per-sport anyOf branches produced repeated climbing sessions in the live
    regression. Keep date/sport relations in explicit instructions and validate
    them locally instead of branching the shape of each array element.
    """
    tool = copy.deepcopy(PROPOSAL_TOOL)
    planning = context.get('planning', {})
    weeks = [w['week_start'] for w in planning.get('weeks', []) if 'week_start' in w]
    target=context.get('planning_request',{}).get('target_week_start')
    if target:weeks=[week for week in weeks if week==target]
    if not weeks:
        return tool
    allowed = sorted({(date.fromisoformat(week)+timedelta(days=i)).isoformat() for week in weeks for i in range(7)
                      if (date.fromisoformat(week)+timedelta(days=i)).isoformat() >= planning.get('today', '')})
    properties = tool['parameters']['properties']
    properties['week_start']['enum'] = weeks
    constraints = context.get('planning_request', {})
    dates_by_sport = {'running':[d for d in allowed if date.fromisoformat(d).weekday()
                                not in constraints.get('blocked_running_weekdays', [])]}
    for sport in ('climbing', 'cycling'):
        reserved = constraints.get('reserved_sport_weekdays', {}).get(sport)
        dates_by_sport[sport] = [d for d in allowed if reserved is None or date.fromisoformat(d).weekday() == reserved]
    session = properties['sessions']['items']['properties']
    session['date']['enum'] = allowed
    session['sport']['enum'] = [sport for sport, dates in dates_by_sport.items() if dates]
    tool['description'] += ' Chaque élément de sessions représente une activité distincte. Dates autorisées par sport : ' + json.dumps(dates_by_sport, ensure_ascii=False) + '. Respecter aussi running_time_slots et week_start. Les relations entre date, sport et créneau sont revérifiées par l’application.'
    return tool


def text_field(value, maximum, label, allow_empty=False):
    if not isinstance(value, str) or len(value.strip()) > maximum or (not value.strip() and not allow_empty):
        raise CoachError(f'{label} invalide.', 400)
    return value.strip()


def integer(value, minimum, maximum):
    if type(value) is not int or not minimum <= value <= maximum:
        raise CoachError('Durée ou répétition de bloc invalide.', 400)
    return value


class PlanningService:
    def __init__(self, database, context_provider, clock=today, *, require_running_pace=False):
        self.database, self.context_provider, self.clock = Path(database), context_provider, clock
        self.require_running_pace = require_running_pace
        self.database.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS planning_meta (id INTEGER PRIMARY KEY CHECK(id=1), revision INTEGER NOT NULL);
                INSERT OR IGNORE INTO planning_meta VALUES (1,0);
                CREATE TABLE IF NOT EXISTS planning_weeks (week_start TEXT PRIMARY KEY, sessions_json TEXT NOT NULL,
                    updated TEXT NOT NULL, proposal_id TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS planning_proposals (id TEXT PRIMARY KEY, request_id TEXT NOT NULL UNIQUE,
                    conversation_id TEXT NOT NULL, week_start TEXT NOT NULL, summary TEXT NOT NULL,
                    sessions_json TEXT NOT NULL, before_json TEXT NOT NULL, base_revision INTEGER NOT NULL,
                    context_hash TEXT NOT NULL, status TEXT NOT NULL, created TEXT NOT NULL, decided TEXT);
            ''')
            for table in ('planning_weeks', 'planning_proposals'):
                if 'coaching_json' not in {r['name'] for r in db.execute(f'PRAGMA table_info({table})')}:
                    db.execute(f"ALTER TABLE {table} ADD COLUMN coaching_json TEXT NOT NULL DEFAULT '{{}}'")
                if 'normalizations_json' not in {r['name'] for r in db.execute(f'PRAGMA table_info({table})')}:
                    db.execute(f"ALTER TABLE {table} ADD COLUMN normalizations_json TEXT NOT NULL DEFAULT '[]'")
                if 'request_constraints_json' not in {r['name'] for r in db.execute(f'PRAGMA table_info({table})')}:
                    db.execute(f"ALTER TABLE {table} ADD COLUMN request_constraints_json TEXT NOT NULL DEFAULT '{{}}'")

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.database)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def window(self):
        current = self.clock()
        monday = current - timedelta(days=current.weekday())
        return current, [monday.isoformat(), (monday + timedelta(days=7)).isoformat()]

    def validate(self, payload, constraints=None):
        if not isinstance(payload, dict) or set(payload) not in ({'week_start', 'summary', 'sessions'}, {'week_start', 'summary', 'sessions', 'coaching'}):
            raise CoachError('Proposition de planning invalide.', 400)
        now, weeks = self.window()
        if payload['week_start'] not in weeks:
            raise CoachError('Seules cette semaine et la suivante peuvent être préparées.', 400)
        if constraints and constraints.get('target_week_start') and payload['week_start']!=constraints['target_week_start']:
            raise CoachError('La proposition doit concerner la semaine cible choisie depuis le bilan.',400)
        summary = text_field(payload['summary'], 800, 'Motif')
        if not isinstance(payload['sessions'], list) or len(payload['sessions']) > 14:
            raise CoachError('Le planning doit contenir au maximum 14 séances.', 400)
        start = date.fromisoformat(payload['week_start'])
        sessions, per_day, errors = [], {}, []
        for index, value in enumerate(payload['sessions']):
            if not isinstance(value, dict) or not {'date', 'title', 'sport', 'category', 'notes', 'blocks'} <= set(value):
                raise CoachError('Séance proposée invalide.', 400)
            try:
                day = date.fromisoformat(value['date'])
            except (ValueError, TypeError):
                raise CoachError('Date de séance invalide.', 400) from None
            if day.isoformat() != value['date'] or not start <= day < start + timedelta(days=7) or day < now:
                raise CoachError('Une proposition ne peut pas modifier les jours passés ni sortir de sa semaine.', 400)
            per_day[value['date']] = per_day.get(value['date'], 0) + 1
            if per_day[value['date']] > 2:
                errors.append({'path':f'sessions[{index}]','date':value['date'],
                               'error':'Au maximum deux séances par jour.'})
            if value['sport'] not in ('running', 'climbing', 'cycling', 'other') or value['category'] not in ('ef', 'long', 'threshold', 'specific', 'vo2', 'recovery', 'other'):
                raise CoachError('Sport ou type de séance invalide.', 400)
            if value['sport'] == 'other' and isinstance(value.get('title'), str) and value['title'].lower().startswith(('repos','jour sans','journée sans')):
                errors.append({'path':f'sessions[{index}]','date':value['date'],'title':value['title'],
                    'error':'Un jour de repos doit être omis des séances ; il ne constitue pas un entraînement structuré.'})
                continue
            try:
                session = normalize_session(value)
            except CoachError as error:
                errors.append({'path': f'sessions[{index}]', 'date': value['date'], 'title': value.get('title'), 'error': str(error)})
            else:
                sessions.append(session)
                errors.extend(self.pace_errors(session, index))
        errors += constraint_errors(sessions, constraints)
        if errors:
            error = CoachError('\n'.join(f'{e.get("date", "Semaine")} · {e.get("title", "Programme")} : {e["error"]}' for e in errors), 400)
            error.details = errors
            raise error
        coaching = payload.get('coaching', {})
        limits = {'title': 100, 'objective': 240, 'rationale': 3500, 'progression': 2000, 'adaptation': 1500}
        if not isinstance(coaching, dict) or set(coaching) - set(limits):
            raise CoachError('Explication de semaine invalide.', 400)
        if coaching and set(coaching) != set(limits):
            raise CoachError('L’intention et les explications de la semaine doivent être complètes.', 400)
        coaching = {k: text_field(v, limits[k], 'Explication de semaine') for k, v in coaching.items()}
        if coaching and any(not s['purpose'] for s in sessions):
            raise CoachError('Chaque séance doit expliquer son intérêt dans la préparation.', 400)
        claims = explanation_errors(sessions, coaching)
        if claims:
            error = CoachError('\n'.join(e['error'] for e in claims), 400)
            error.details = claims
            raise error
        return {'week_start': payload['week_start'], 'summary': summary, 'coaching': coaching, 'sessions': sorted(sessions, key=lambda s: s['date'])}

    def pace_errors(self, session, index):
        if not self.require_running_pace:
            return []
        return [{'path': f'sessions[{index}].{issue["path"]}', 'date': session['date'],
                 'title': session['title'], 'error': issue['error']}
                for issue in running_pace_issues(session)]

    def snapshot(self):
        now, window = self.window()
        with self.connect() as db:
            revision = db.execute('SELECT revision FROM planning_meta WHERE id=1').fetchone()[0]
            rows = {r['week_start']: r for r in db.execute('SELECT * FROM planning_weeks WHERE week_start IN (?,?)', window)}
        return {'today': now.isoformat(), 'revision': revision,
                'weeks': [{'week_start': week, 'accepted': week in rows,
                    'sessions': [normalize_session(s, strict=False) for s in json.loads(rows[week]['sessions_json'])] if week in rows else [],
                    'coaching': json.loads(rows[week]['coaching_json']) if week in rows else {},
                    'normalizations': json.loads(rows[week]['normalizations_json']) if week in rows else [],
                    'request_constraints': json.loads(rows[week]['request_constraints_json']) if week in rows else {},
                    'updated': rows[week]['updated'] if week in rows else None} for week in window],
                'rule': 'Proposer uniquement ; le calendrier change après acceptation explicite. Les jours absents sont sans séance.'}

    def offer(self, payload, request_id, conversation_id, context, db, normalizations=None):
        """Use the coach's transaction so a proposal and its answer commit together."""
        value = self.validate(payload, context.get('planning_request'))
        existing = db.execute('SELECT id FROM planning_proposals WHERE request_id=?', (request_id,)).fetchone()
        if existing:
            return existing['id']
        before = next((w['sessions'] for w in context['planning']['weeks'] if w['week_start'] == value['week_start']), [])
        pid = str(uuid.uuid4())
        db.execute('''INSERT INTO planning_proposals
            (id,request_id,conversation_id,week_start,summary,sessions_json,before_json,base_revision,context_hash,status,created,coaching_json,normalizations_json,request_constraints_json)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
            (pid, request_id, conversation_id, value['week_start'], value['summary'], json.dumps(value['sessions'], ensure_ascii=False),
             json.dumps(before, ensure_ascii=False), context['planning']['revision'], fingerprint(context), 'pending', stamp(), json.dumps(value['coaching'], ensure_ascii=False), json.dumps(normalizations or [], ensure_ascii=False), json.dumps(context.get('planning_request', {}), ensure_ascii=False)))
        return pid

    def previous_week(self):
        # Historical results do not count toward the two-week preparation horizon.
        _, window = self.window()
        start = (date.fromisoformat(window[0]) - timedelta(days=7)).isoformat()
        with self.connect() as db:
            row = db.execute('SELECT * FROM planning_weeks WHERE week_start=?', (start,)).fetchone()
        return {'week_start': start, 'accepted': row is not None,
                'sessions': [normalize_session(s, strict=False) for s in json.loads(row['sessions_json'])] if row else [],
                'coaching': json.loads(row['coaching_json']) if row else {},
                'normalizations': json.loads(row['normalizations_json']) if row else [],
                'historical': True}

    def state(self):
        snapshot = self.snapshot()
        current_hash = fingerprint(self.context_provider())
        with self.connect() as db:
            rows = db.execute('SELECT * FROM planning_proposals ORDER BY created DESC LIMIT 30').fetchall()
        proposals = []
        for r in rows:
            p = dict(r)
            p['sessions'] = [normalize_session(s, strict=False) for s in json.loads(p.pop('sessions_json'))]
            p['before'] = [normalize_session(s, strict=False) for s in json.loads(p.pop('before_json'))]
            p['coaching'] = json.loads(p.pop('coaching_json'))
            p['normalizations'] = json.loads(p.pop('normalizations_json'))
            p['request_constraints'] = self.proposal_constraints(r) if p['status'] == 'pending' else json.loads(r['request_constraints_json'])
            p.pop('request_constraints_json')
            p['constraint_errors'] = constraint_errors(p['sessions'], p['request_constraints']) + explanation_errors(p['sessions'], p['coaching'])
            if p['status'] == 'pending':
                for index, session in enumerate(p['sessions']):
                    p['constraint_errors'].extend(self.pace_errors(session, index))
            p['integrity'] = {'valid': all(s['integrity']['valid'] for s in p['sessions']) and not p['constraint_errors']}
            stale = p['base_revision'] != snapshot['revision'] or p['context_hash'] != current_hash
            dates_passed = any(s['date'] < snapshot['today'] for s in p['sessions'])
            if p['status'] == 'pending' and not p['integrity']['valid']:
                p['status'] = 'invalid'
            elif p['status'] == 'pending' and (stale or dates_passed or p['week_start'] not in [w['week_start'] for w in snapshot['weeks']]):
                p['status'] = 'stale'
            p.pop('context_hash')
            proposals.append(p)
        return {**snapshot, 'proposals': proposals}

    def context(self):
        state = self.state()
        return {k: v for k, v in state.items() if k != 'proposals'} | {
            'require_running_pace': self.require_running_pace,
            'pending_proposals': [{k: p[k] for k in ('id', 'week_start', 'summary', 'sessions', 'coaching')}
                for p in state['proposals'] if p['status'] == 'pending'][:2]}

    def proposal_constraints(self, row):
        """Recheck legacy pending proposals against their own recorded request,
        never today's unrelated discussion. No stored transcript is rewritten.
        """
        constraints = json.loads(row['request_constraints_json'])
        if 'requires_running' in constraints:
            return constraints
        from planning_constraints import request_constraints
        with self.connect() as db:
            turn = db.execute('SELECT context_json FROM turns WHERE request_id=?', (row['request_id'],)).fetchone()
            messages = db.execute('SELECT user_text,created FROM turns WHERE conversation_id=? AND created<=? ORDER BY created DESC LIMIT 50',
                                  (row['conversation_id'],row['created'])).fetchall()
        context = json.loads(turn[0]) if turn and turn[0] else {}
        recovered = request_constraints(context, [{'role':'user','content':r[0],'created':r[1]} for r in reversed(messages)])
        return constraints | {k:recovered[k] for k in ('requires_running','requested_running_sessions','running_time_slots','conditional_running_weekdays')}

    def decide(self, proposal_id, decision):
        if decision not in ('accept', 'reject') or not isinstance(proposal_id, str):
            raise CoachError('Décision invalide.', 400)
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT * FROM planning_proposals WHERE id=?', (proposal_id,)).fetchone()
            if not row:
                raise CoachError('Proposition introuvable.', 404)
            wanted = 'accepted' if decision == 'accept' else 'rejected'
            if row['status'] == wanted:
                return self.state()
            if row['status'] != 'pending':
                raise CoachError('Cette proposition a déjà été traitée.', 409)
            if decision == 'accept':
                revision = db.execute('SELECT revision FROM planning_meta WHERE id=1').fetchone()[0]
                if row['base_revision'] != revision or row['context_hash'] != fingerprint(self.context_provider()):
                    raise CoachError('Le planning ou votre contexte a changé. Demandez une nouvelle proposition au coach.', 409)
                sessions = json.loads(row['sessions_json'])
                # Recheck the rolling date window at the instant of acceptance.
                self.validate({'week_start': row['week_start'], 'summary': row['summary'],
                    'coaching': json.loads(row['coaching_json']), 'sessions': [session_input(s) for s in sessions]}, self.proposal_constraints(row))
                prior = db.execute('SELECT sessions_json FROM planning_weeks WHERE week_start=?', (row['week_start'],)).fetchone()
                past = [s for s in json.loads(prior[0]) if s['date'] < self.clock().isoformat()] if prior else []
                db.execute('INSERT OR REPLACE INTO planning_weeks (week_start,sessions_json,updated,proposal_id,coaching_json,normalizations_json,request_constraints_json) VALUES (?,?,?,?,?,?,?)',
                    (row['week_start'], json.dumps(past + sessions, ensure_ascii=False), stamp(), proposal_id, row['coaching_json'], row['normalizations_json'], row['request_constraints_json']))
                db.execute('UPDATE planning_meta SET revision=revision+1 WHERE id=1')
            db.execute('UPDATE planning_proposals SET status=?,decided=? WHERE id=?', (wanted, stamp(), proposal_id))
        return self.state()
