"""Explicit, journalled transfers of accepted running sessions to Garmin Connect."""
import hashlib
import json
import re
import sqlite3
import threading
import unicodedata
from contextlib import contextmanager
from pathlib import Path
from datetime import date

from athlete_context import stamp
from coach_service import CoachError
from garmin_session import connect, MfaRequired
from workout_contract import normalize_session, running_pace_issues, session_input

SPORT = {'sportTypeId': 1, 'sportTypeKey': 'running', 'displayOrder': 1}
VERSION = 'running-transfer-v3-short-names'
TRANSFER_VERSIONS={1:'running-transfer-v1',2:'running-transfer-v2-loops',3:VERSION}


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()).hexdigest()


def session_key(session):
    return digest(session_input(session))


def plain(text):
    return ''.join(c for c in unicodedata.normalize('NFD', text.lower()) if not unicodedata.combining(c))


def target(text):
    """Translate only unambiguous explicit targets; never invent an intensity."""
    value = plain(text).strip()
    result = {'targetType': {'workoutTargetTypeId': 1, 'workoutTargetTypeKey': 'no.target', 'displayOrder': 1}}
    if re.search(r'(?:a (?:confirmer|definir|preciser)|non (?:defini|renseigne))', value):
        raise CoachError('Une cible reste à préciser. Faites confirmer la séance par le coach avant son envoi.', 400)
    paces = re.findall(r"(?<!\d)(\d{1,2})[:'’′](\d{2})(?!\d)", value)
    if paces and re.search(r'/\s*km|\bmin\s*/\s*km', value):
        if len(paces) > 2 or re.search(r'bpm|%|\bzone\b|km/h', value):
            raise CoachError('Cible multiple ou ambiguë : précisez une seule allure ou plage par bloc.', 400)
        seconds = [int(m) * 60 + int(s) for m, s in paces]
        if any(int(s) >= 60 for _, s in paces) or any(not 120 <= s <= 1200 for s in seconds):
            raise CoachError('Allure hors limites ou invalide.', 400)
        result = {'targetType': {'workoutTargetTypeId': 6, 'workoutTargetTypeKey': 'pace.zone', 'displayOrder': 6},
                  'targetValueOne': 1000 / max(seconds), 'targetValueTwo': 1000 / min(seconds)}
    elif re.search(r'\bbpm\b', value):
        numbers = [int(n) for n in re.findall(r'\d+', value)]
        if not 1 <= len(numbers) <= 2 or any(not 30 <= n <= 240 for n in numbers) or re.search(r'%|[:\u0027]|\bzone\b', value):
            raise CoachError('Cible cardiaque ambiguë : indiquez une valeur ou plage en bpm.', 400)
        result = {'targetType': {'workoutTargetTypeId': 4, 'workoutTargetTypeKey': 'heart.rate.zone', 'displayOrder': 4},
                  'targetValueOne': min(numbers), 'targetValueTwo': max(numbers)}
    elif re.fullmatch(r'(?:fc\s*)?(?:zone\s*|z)([1-5])', value):
        zone = int(re.search(r'[1-5]', value)[0])
        result = {'targetType': {'workoutTargetTypeId': 4, 'workoutTargetTypeKey': 'heart.rate.zone', 'displayOrder': 4}, 'zoneNumber': zone}
    elif re.search(r'\d', value):
        raise CoachError('Cible chiffrée non convertible : utilisez min:sec/km, bpm ou une zone cardio explicite.', 400)
    return result


def short_workout_name(session,revision=1):
    if type(revision) is not int or not 1<=revision<=99:
        raise CoachError('Trop de versions de séance pour cette date. Vérifiez la bibliothèque Garmin.',409)
    code={'ef':'EF','long':'SL','threshold':'SEUIL','specific':'AS','vo2':'VO2','recovery':'REC'}.get(session['category'],'CAP')
    if code=='AS':
        title=plain(session['title'])
        if re.search(r'\bas\s*10\b|\b10\s*km\b',title):code='AS10'
        elif re.search(r'\bas\s*21\b|\bsemi\b|\b21(?:[.,]1)?\s*km\b',title):code='AS21'
        elif re.search(r'\bas\s*42\b|\bmarathon\b|\b42(?:[.,]195)?\s*km\b',title):code='AS42'
    label=f'{code} {date.fromisoformat(session["date"]).strftime("%d/%m")}'
    return label+(f' v{revision}' if revision>1 else '')


def workout_marker(payload):
    match=re.search(r'\[GR3:[a-f0-9]{64}\]',str(payload.get('description') or ''))
    return match[0] if match else None


def build_workout(value, format_version=3,name_revision=1):
    if format_version not in TRANSFER_VERSIONS:raise CoachError('Version de transfert inconnue.',400)
    session = normalize_session(session_input(value))
    if session['sport'] != 'running':
        raise CoachError('Le transfert structuré est disponible pour la course à pied. Les autres sports restent au calendrier.', 400)
    key = session_key(session)
    # Old receipts retain byte-for-byte payloads and hashes. New identities live in the description.
    prefix = 'GR' if format_version == 1 else 'GR2'
    name = f'{prefix} {session["date"]} {key[:10]} {session["title"]}'[:80]
    if format_version==3:name=short_workout_name(session,name_revision)
    steps, preview, warnings = [], [], []
    groups = []

    def append(phase, label, seconds, distance, instruction):
        kind_id, kind = {'warmup': (1, 'warmup'), 'cooldown': (2, 'cooldown'),
                         'recovery': (4, 'recovery'), 'work': (3, 'interval'), 'other': (7, 'other')}[phase]
        intensity = target(instruction)
        timed = seconds is not None
        step = {'type': 'ExecutableStepDTO', 'stepOrder': len(steps) + 1,
                'stepType': {'stepTypeId': kind_id, 'stepTypeKey': kind, 'displayOrder': kind_id},
                'endCondition': {'conditionTypeId': 2 if timed else 3, 'conditionTypeKey': 'time' if timed else 'distance',
                                 'displayOrder': 2 if timed else 3, 'displayable': True},
                'endConditionValue': float(seconds if timed else distance), **intensity,
                'description': f'{label} · {instruction or "Libre"}'[:500]}
        steps.append(step)
        numeric = intensity['targetType']['workoutTargetTypeId'] != 1
        preview.append({'order': len(steps), 'label': label, 'seconds': seconds, 'distance_m': distance,
                        'target': instruction or 'Libre', 'numeric_target': numeric})
        if not numeric:
            warnings.append('Les consignes sans cible chiffrée sont conservées en texte, sans alerte d’allure ou de fréquence cardiaque.')

    for block in session['blocks']:
        start = len(steps)
        for repetition in range(block['repeat']):
            label = block['label'] + (f' · {repetition + 1}/{block["repeat"]}' if block['repeat'] > 1 else '')
            append(block['phase'], label, block['seconds'], block.get('distance_m'), block['target'])
            if repetition < block['repeat'] - 1 and block['recovery_seconds']:
                append('recovery', 'Récupération entre fractions', block['recovery_seconds'], None, block['recovery_target'])
        groups.append((block, start, len(steps)))
    structure = []
    if format_version >= 2:
        compact = []
        for block, start, end in groups:
            if block['repeat'] > 1:
                recovery = block['recovery_seconds'] > 0
                compact.append({'type': 'RepeatGroupDTO', 'stepType': {'stepTypeId': 6, 'stepTypeKey': 'repeat', 'displayOrder': 6},
                    'numberOfIterations': block['repeat'], 'endCondition': {'conditionTypeId': 7, 'conditionTypeKey': 'iterations', 'displayOrder': 7, 'displayable': False},
                    'endConditionValue': float(block['repeat']), 'smartRepeat': False, 'skipLastRestStep': recovery,
                    'workoutSteps': steps[start:start + (2 if recovery else 1)]})
                structure.append({'kind': 'repeat', 'label': block['label'], 'repetitions': block['repeat'],
                    'skip_last_recovery': recovery, 'steps': [{**preview[start], 'label': block['label']}] + (preview[start + 1:start + 2] if recovery else [])})
                # The loop itself identifies the repetition; omit the expanded 1/N suffix.
                compact[-1]['workoutSteps'][0]['description'] = f'{block["label"]} · {block["target"]}'[:500]
            else:
                compact += steps[start:end]
                structure += [{'kind': 'step', **s} for s in preview[start:end]]
        steps = compact
        counter = 0

        def number_steps(items):
            nonlocal counter
            for step in items:
                counter += 1
                step['stepOrder'] = counter
                if step.get('workoutSteps'):
                    number_steps(step['workoutSteps'])

        number_steps(steps)
        stored_count = counter
    else:
        structure = [{'kind': 'step', **s} for s in preview]
        stored_count = len(steps)
    if stored_count > 50:
        raise CoachError('Cette séance dépasse les 50 étapes prises en charge par ce convertisseur. Simplifiez ses blocs avant envoi.', 400)
    payload = {'workoutName': name, 'description': f'Guedin Run · {session["date"]} · {session["title"]}\n{session["notes"]}'[:2000],
               'sportType': SPORT, 'workoutSegments': [{'segmentOrder': 1, 'sportType': SPORT, 'workoutSteps': steps}]}
    if format_version==3:
        marker=f'[GR3:{key}]'
        payload['description']=payload['description'][:1999-len(marker)]+'\n'+marker
    estimate = session['total_seconds'] or session.get('estimated_seconds_max')
    if estimate is not None:
        payload['estimatedDurationInSecs'] = estimate
    return {'session_key': key, 'session': session, 'payload': payload, 'steps': preview, 'structure': structure,
            'format_version': format_version, 'warnings': list(dict.fromkeys(warnings)),
            'name_revision':name_revision,
            'preview_hash': digest([TRANSFER_VERSIONS[format_version], payload])}


def verify_workout(stored, expected):
    """Ignore server-added fields, but compare every execution quantity and target."""
    if stored.get('workoutName') != expected['workoutName'] or stored.get('sportType', {}).get('sportTypeKey') != 'running':
        raise CoachError('La séance relue dans Garmin ne correspond pas à l’aperçu. Transfert bloqué.', 409)
    if workout_marker(expected) and workout_marker(stored)!=workout_marker(expected):
        raise CoachError('La référence de la séance relue dans Garmin ne correspond pas à celle envoyée. Transfert bloqué.',409)
    segments = stored.get('workoutSegments') or []
    steps = segments[0].get('workoutSteps', []) if len(segments) == 1 else []
    wanted = expected['workoutSegments'][0]['workoutSteps']
    verify_steps(steps, wanted)


def verify_steps(steps, wanted):
    if not isinstance(steps, list) or len(steps) != len(wanted):
        raise CoachError('Garmin a renvoyé un nombre d’étapes différent. Transfert bloqué.', 409)
    for actual, goal in zip(steps, wanted):
        if actual.get('type') != goal['type']:
            raise CoachError('La structure de répétition diffère dans Garmin. Transfert bloqué.', 409)
        if goal['type'] == 'RepeatGroupDTO':
            for field in ('numberOfIterations', 'endConditionValue', 'stepOrder'):
                if type(actual.get(field)) not in (int, float) or actual[field] != goal[field]:
                    raise CoachError('Le nombre ou l’ordre des répétitions diffère dans Garmin. Transfert bloqué.', 409)
            if (actual.get('skipLastRestStep', False) is not goal['skipLastRestStep']
                    or actual.get('smartRepeat', False) not in (False, None)
                    or actual.get('endCondition', {}).get('conditionTypeKey') != 'iterations'
                    or actual.get('stepType', {}).get('stepTypeKey') != 'repeat'):
                raise CoachError('La récupération finale de la boucle diffère dans Garmin. Transfert bloqué.', 409)
            verify_steps(actual.get('workoutSteps'), goal['workoutSteps'])
            continue
        for field, key in [('stepType', 'stepTypeKey'), ('endCondition', 'conditionTypeKey'), ('targetType', 'workoutTargetTypeKey')]:
            if actual.get(field, {}).get(key) != goal[field][key]:
                raise CoachError('Un type de bloc ou de cible diffère dans Garmin. Transfert bloqué.', 409)
        for field in ('stepOrder', 'endConditionValue', 'targetValueOne', 'targetValueTwo', 'zoneNumber'):
            a, b = actual.get(field), goal.get(field)
            if b is None:
                # Garmin may populate unused values with zero.
                if a not in (None, 0):
                    raise CoachError('Une cible supplémentaire apparaît dans Garmin. Transfert bloqué.', 409)
            elif not isinstance(a, (int, float)) or abs(a - b) > 0.00001:
                raise CoachError('Une durée, distance ou cible diffère dans Garmin. Transfert bloqué.', 409)


class GarminWorkouts:
    def __init__(self, database, planner, client_factory=connect, network_lock=None):
        self.database, self.planner, self.client_factory = Path(database), planner, client_factory
        self.lock = network_lock or threading.Lock()
        self.database.parent.mkdir(parents=True, exist_ok=True)
        with self.db() as db:
            db.execute('CREATE TABLE IF NOT EXISTS workout_transfers (session_key TEXT PRIMARY KEY, data TEXT NOT NULL)')

    @contextmanager
    def db(self):
        db = sqlite3.connect(self.database, timeout=10)
        try:
            with db:
                yield db
        finally:
            db.close()

    def receipts(self):
        with self.db() as db:
            return [json.loads(r[0]) for r in db.execute('SELECT data FROM workout_transfers')]

    def get(self, key):
        return next((r for r in self.receipts() if r['session_key'] == key), None)

    def save(self, receipt, **updates):
        receipt.update(updates, updated=stamp())
        with self.db() as db:
            db.execute('INSERT OR REPLACE INTO workout_transfers VALUES (?,?)', (receipt['session_key'], json.dumps(receipt, ensure_ascii=False)))

    def resolve(self, key):
        if not isinstance(key, str) or not re.fullmatch('[0-9a-f]{64}', key):
            raise CoachError('Référence de séance invalide.', 400)
        state = self.planner.snapshot()
        for week in state['weeks']:
            for session in week['sessions']:
                if session_key(session) == key:
                    if session['date'] < state['today']:
                        raise CoachError('Une séance passée ne peut plus être envoyée depuis le calendrier.', 409)
                    return session
        raise CoachError('Cette séance n’est plus dans le programme accepté. Actualisez le calendrier.', 409)

    def preview(self, key):
        receipt = self.get(key)
        value = self.build(key,receipt)
        return {**{k: v for k, v in value.items() if k != 'payload'}, 'workout_name': value['payload']['workoutName'],
                'receipt': receipt, 'previous_versions': [r for r in self.receipts() if r['date'] == value['session']['date'] and r['session_key'] != key],
                'device_model': 'Forerunner 955'}

    def build(self,key,receipt=None):
        session=self.resolve(key)
        if not receipt and self.planner.require_running_pace:
            issues = running_pace_issues(session)
            if issues:
                raise CoachError('Allures à compléter avant l’envoi Garmin. ' + ' '.join(i['error'] for i in issues), 409)
        version=receipt.get('format_version',1) if receipt else 3
        revision=receipt.get('name_revision',1) if receipt else 1
        if not receipt:
            base=short_workout_name(session)
            for prior in self.receipts():
                match=re.fullmatch(re.escape(base)+r'(?: v(\d+))?',prior.get('workout_name',''))
                if prior.get('date')==session['date'] and prior['session_key']!=key and match:
                    revision=max(revision,int(match[1] or 1)+1)
        return build_workout(session,format_version=version,name_revision=revision)

    def send(self, key, preview_hash):
        if not self.lock.acquire(blocking=False):
            raise CoachError('Une opération Garmin est déjà en cours. Patientez avant de réessayer.', 409)
        try:
            existing = self.get(key)
            # Resume old receipts with their original format and hash; never recreate a sent workout just to change its layout.
            value = self.build(key,existing)
            if preview_hash != value['preview_hash']:
                raise CoachError('L’aperçu a changé. Examinez de nouveau la séance avant de l’envoyer.', 409)
            receipt = existing or {'session_key': key, 'date': value['session']['date'], 'title': value['session']['title'],
                'workout_name': value['payload']['workoutName'], 'preview_hash': preview_hash, 'state': 'prepared',
                'format_version': value['format_version'], 'watch_received': False}
            if not existing:receipt['name_revision']=value['name_revision']
            if receipt['state'] in ('queued', 'received'):
                return receipt
            if receipt['preview_hash'] != preview_hash:
                raise CoachError('Une autre version du convertisseur a préparé ce transfert. Vérification manuelle nécessaire.', 409)
            self.save(receipt, error=None)
            client = self.client_factory()
            devices = [d for d in client.get_devices() if 'forerunner 955' in d.get('productDisplayName', '').lower()]
            if len(devices) != 1:
                raise CoachError('Impossible d’identifier une unique Forerunner 955. Aucun transfert lancé.', 409)
            if receipt['state'] in ('pushing', 'uncertain_push'):
                raise CoachError('Le précédent envoi a un résultat incertain. Vérifiez Garmin Connect et la montre ; aucun second envoi automatique.', 409)
            if not receipt.get('workout_id'):
                matches = [];collisions=[]
                for start in range(0, 10000, 100):
                    batch = client.get_workouts(start=start, limit=100)
                    if not isinstance(batch, list):
                        raise CoachError('La bibliothèque Garmin ne peut pas être vérifiée.', 503)
                    for workout in batch:
                        if value['format_version']<3:
                            if workout.get('workoutName')==receipt['workout_name']:matches.append(workout)
                            continue
                        if str(workout.get('workoutName',''))[:15].casefold()!=receipt['workout_name'][:15].casefold():continue
                        detail=workout if workout.get('description') is not None else client.get_workout_by_id(workout['workoutId'])
                        if workout.get('workoutName')==receipt['workout_name'] and workout_marker(detail)==workout_marker(value['payload']):matches.append(workout)
                        else:collisions.append(workout)
                    if len(batch) < 100:
                        break
                else:
                    raise CoachError('Bibliothèque trop grande pour vérifier les doublons. Aucun nouvel envoi.', 409)
                if len(matches) > 1:
                    raise CoachError('Plusieurs exemplaires de cette séance existent dans Garmin. Vérification manuelle nécessaire.', 409)
                if collisions:
                    raise CoachError('Un autre entraînement Garmin porte déjà ce nom court. Renommez-le dans Connect avant de reprendre, pour distinguer les séances sur la montre.',409)
                if matches:
                    self.save(receipt, workout_id=matches[0]['workoutId'], state='created')
                elif receipt['state'] in ('creating', 'uncertain_create'):
                    raise CoachError('La précédente création est incertaine et reste introuvable. Vérifiez Connect avant toute nouvelle création.', 409)
                else:
                    self.save(receipt, state='creating')
                    uploaded = client.upload_workout(value['payload'])
                    workout_id = uploaded.get('workoutId') if isinstance(uploaded, dict) else None
                    if not isinstance(workout_id, (int, str)) or not str(workout_id).isdigit() or int(workout_id) <= 0:
                        raise CoachError('Création Garmin sans identifiant confirmé. Vérification nécessaire avant reprise.', 502)
                    self.save(receipt, workout_id=workout_id, state='created')
            verify_workout(client.get_workout_by_id(receipt['workout_id']), value['payload'])
            self.save(receipt, state='verified', connect_verified_at=stamp())
            # A calendar edit while the network was busy must not push the old session.
            self.resolve(key)
            self.save(receipt, state='pushing')
            client.push_workout_to_device(workout_id=receipt['workout_id'], device_id=devices[0]['deviceId'])
            self.save(receipt, state='queued', queued_at=stamp(), device_model='Forerunner 955', error=None)
            return receipt
        except Exception as error:
            receipt = self.get(key) if isinstance(key, str) else None
            if receipt and receipt['state'] not in ('queued', 'received'):
                stage = {'creating': 'uncertain_create', 'pushing': 'uncertain_push'}.get(receipt['state'], receipt['state'])
                message = str(error) if isinstance(error, CoachError) else self.error_message(error)
                self.save(receipt, state=stage, error=message)
            if isinstance(error, CoachError):
                raise
            raise CoachError(self.error_message(error), 503) from None
        finally:
            self.lock.release()

    @staticmethod
    def error_message(error):
        name = type(error).__name__
        if isinstance(error, MfaRequired):
            return 'Garmin demande un code de connexion. Lancez .\\run-garmin.cmd --interactive dans le terminal, puis reprenez ici.'
        if 'TooManyRequests' in name:
            return 'Garmin limite les requêtes. Attendez avant de reprendre ; les reçus sont conservés.'
        if 'Authentication' in name:
            return 'Garmin n’a pas pu valider la session. Vérifiez l’accès réseau du serveur ; si nécessaire, reconnectez-vous avec .\\run-garmin.cmd --interactive.'
        return 'Connexion Garmin interrompue. Le reçu est conservé ; actualisez le statut avant de réessayer.'

    def confirm_received(self, key):
        receipt = self.get(key)
        if not receipt or receipt['state'] not in ('queued', 'received', 'pushing', 'uncertain_push'):
            raise CoachError('Aucun transfert vers la montre à confirmer.', 409)
        self.save(receipt, state='received', watch_received=True, received_at=stamp(), received_source='Confirmation utilisateur', error=None)
        return receipt
