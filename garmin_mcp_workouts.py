"""Create and schedule Garmin workouts with durable receipts before each POST."""

from contextlib import closing, contextmanager
import sqlite3

from coach_service import CoachError
from garmin_workouts import build_workout, short_workout_name, verify_workout, workout_marker
from workout_contract import running_pace_issues


def garmin_id(value):
    if type(value) is int and value > 0:
        return value
    if isinstance(value, str) and value.isascii() and value.isdecimal() and len(value) <= 20:
        return int(value) or None
    return None


class WorkoutJournal:
    def __init__(self, path):
        self.path = path

    @contextmanager
    def db(self):
        self.path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute('''CREATE TABLE IF NOT EXISTS operations (
                key TEXT PRIMARY KEY, name_revision INTEGER, remote_id TEXT
            )''')
            yield db

    def lookup(self, key):
        with self.db() as db:
            return db.execute('SELECT name_revision, remote_id FROM operations WHERE key=?', (key,)).fetchone()

    def reserve(self, key, revision=None):
        with self.db() as db:
            if not db.execute('INSERT OR IGNORE INTO operations VALUES (?, ?, NULL)', (key, revision)).rowcount:
                raise CoachError('Cette opération existe déjà. Relisez son résultat avant de poursuivre.', 409)

    def save_id(self, key, remote_id):
        with self.db() as db:
            db.execute('UPDATE operations SET remote_id=? WHERE key=?', (str(remote_id), key))


def find_library_workout(client, payload):
    expected_marker = workout_marker(payload)
    base = payload['workoutName']
    occupied, matches = set(), []
    for offset in range(0, 10_000, 100):
        batch = client.get_workouts(start=offset, limit=100)
        if not isinstance(batch, list) or len(batch) > 100:
            raise ValueError('Invalid workout library page')
        for row in batch:
            name = row['workoutName']
            occupied.add(name[:15].casefold())
            # Revisions of the same short name share a date and category.
            if name != base and not name.startswith(base + ' v'):
                continue
            workout_id = garmin_id(row.get('workoutId'))
            if workout_id is None:
                raise ValueError('Missing workout ID')
            detail = row if row.get('description') is not None else client.get_workout_by_id(workout_id)
            if workout_marker(detail) == expected_marker:
                matches.append((workout_id, name))
        if len(batch) < 100:
            break
    else:
        raise CoachError('Bibliothèque Garmin trop grande pour vérifier les doublons.', 409)
    if len(matches) > 1:
        raise CoachError('Plusieurs entraînements Garmin correspondent à cette séance.', 409)
    return occupied, next(iter(matches), None)


def workout_preview(session):
    value = build_workout(session)
    issues = running_pace_issues(value['session'])
    if issues:
        raise CoachError('Allures à compléter. ' + ' '.join(issue['error'] for issue in issues), 400)
    return value


def create_workout(client, journal, session, value):
    key = 'create:' + value['session_key']
    receipt = journal.lookup(key)
    if receipt and receipt[1]:
        revision, stored_id = receipt
        workout_id = int(stored_id)
    else:
        occupied, match = find_library_workout(client, value['payload'])
        if match:
            workout_id, name = match
            revision = next((i for i in range(1, 100) if short_workout_name(value['session'], i) == name), None)
            if revision is None or (receipt and receipt[0] != revision):
                raise CoachError('Le nom de la séance retrouvée diffère du reçu Garmin.', 409)
        elif receipt:
            raise CoachError('Création précédente incertaine. Vérifiez la bibliothèque Garmin avant toute nouvelle création.', 409)
        else:
            revision = next((i for i in range(1, 100)
                             if short_workout_name(value['session'], i).casefold() not in occupied), None)
            if revision is None:
                raise CoachError('Tous les noms courts de cette séance sont déjà utilisés dans Garmin.', 409)
        if not receipt:
            journal.reserve(key, revision)
        if not match:
            payload = build_workout(session, name_revision=revision)['payload']
            uploaded = client.upload_workout(payload)
            workout_id = garmin_id(uploaded.get('workoutId')) if isinstance(uploaded, dict) else None
            if workout_id is None:
                raise CoachError('Garmin n’a pas confirmé la création. Vérifiez la bibliothèque avant de réessayer.', 502)
        journal.save_id(key, workout_id)
    expected = build_workout(session, name_revision=revision)['payload']
    verify_workout(client.get_workout_by_id(workout_id), expected)
    return {'workout_id': workout_id, 'workout_name': expected['workoutName'], 'status': 'verified'}


def calendar_entry(client, workout_id, day):
    entries = client.get_scheduled_workouts_by_period(day, day)
    if not isinstance(entries, list) or any(not isinstance(row, dict) for row in entries):
        raise ValueError('Invalid Garmin calendar response')
    matches = [row for row in entries if garmin_id(row.get('workoutId')) == workout_id
               and (row.get('calendarDate') or row.get('date')) == day]
    if len(matches) > 1:
        raise CoachError('Plusieurs entrées Garmin correspondent à cet entraînement et à cette date.', 409)
    return next(iter(matches), None)


def schedule_workout(client, journal, workout_id, day):
    stored = client.get_workout_by_id(workout_id)
    if stored.get('sportType', {}).get('sportTypeKey') != 'running':
        raise CoachError('Seuls les entraînements de course peuvent être planifiés avec cet outil.', 400)
    key = f'schedule:{workout_id}:{day}'
    entry = calendar_entry(client, workout_id, day)
    if entry is None:
        if journal.lookup(key):
            raise CoachError('Planification précédente incertaine ou entrée retirée. Vérifiez le calendrier Garmin.', 409)
        journal.reserve(key)
        client.schedule_workout(workout_id, day)
        entry = calendar_entry(client, workout_id, day)
        if entry is None:
            raise CoachError('Garmin n’a pas encore confirmé la planification. Relisez le calendrier avant de reprendre.', 502)
    entry_id = garmin_id(entry.get('workoutScheduleId')) or garmin_id(entry.get('id'))
    return {'workout_id': workout_id, 'date': day, 'status': 'scheduled', 'scheduled_workout_id': entry_id}
