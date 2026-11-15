"""Local, explicit links between a planned session and an imported activity."""
import json
import sqlite3
from contextlib import contextmanager
from datetime import date, timedelta
from pathlib import Path

from athlete_context import stamp
from coach_service import CoachError
from garmin_workouts import session_key


def sport_family(value):
    if 'running' in value or value == 'run':
        return 'running'
    if 'climb' in value or 'boulder' in value:
        return 'climbing'
    if 'cycling' in value or 'biking' in value:
        return 'cycling'
    return value


class ActivityCalendar:
    def __init__(self, database, planner, athlete):
        self.database, self.planner, self.athlete = Path(database), planner, athlete
        self.database.parent.mkdir(parents=True, exist_ok=True)
        with self.db() as db:
            db.execute('''CREATE TABLE IF NOT EXISTS activity_plan_links (
                activity_id TEXT PRIMARY KEY, session_key TEXT NOT NULL UNIQUE,
                session_json TEXT NOT NULL, linked_at TEXT NOT NULL)''')

    @contextmanager
    def db(self):
        db = sqlite3.connect(self.database, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def state(self, planning=None):
        planning = planning or self.planner.snapshot()
        start = planning.get('previous_week', self.planner.previous_week())['week_start']
        end = (date.fromisoformat(planning['weeks'][-1]['week_start']) + timedelta(days=6)).isoformat()
        activities = self.athlete.activities(limit=500, start=start, end=end)
        with self.db() as db:
            rows = db.execute('SELECT * FROM activity_plan_links').fetchall()
        links = [{**dict(row), 'session': json.loads(row['session_json'])} for row in rows]
        for link in links:
            link.pop('session_json')
        return {'activities': activities, 'links': links,
                'rule': 'Même date et même sport suggèrent un rapprochement, jamais une validation automatique.'}

    def link(self, key, activity_id):
        planning = self.planner.snapshot()
        session = next((s for w in planning['weeks'] + [self.planner.previous_week()] for s in w['sessions'] if session_key(s) == key), None)
        activity = next((a for a in self.state(planning)['activities'] if a['id'] == activity_id), None)
        if not session or not activity:
            raise CoachError('Séance ou activité introuvable dans le calendrier courant. Actualisez la page.', 409)
        if not activity['date'] or activity['date'][:10] != session['date'] or sport_family(activity['sport']) != session['sport']:
            raise CoachError('L’association nécessite la même date et le même sport. Corrigez la date du programme si nécessaire.', 400)
        with self.db() as db:
            db.execute('BEGIN IMMEDIATE')
            existing = db.execute('SELECT session_key FROM activity_plan_links WHERE activity_id=?', (activity_id,)).fetchone()
            if existing and existing[0] == key:
                return self.state(planning)
            if existing or db.execute('SELECT 1 FROM activity_plan_links WHERE session_key=?', (key,)).fetchone():
                raise CoachError('Cette séance ou activité est déjà associée. Retirez son association avant de la modifier.', 409)
            db.execute('INSERT INTO activity_plan_links VALUES (?,?,?,?)', (activity_id,key,json.dumps(session,ensure_ascii=False),stamp()))
        return self.state(planning)

    def unlink(self, activity_id):
        if not isinstance(activity_id, str) or not activity_id.isdigit():
            raise CoachError('Identifiant d’activité invalide.', 400)
        with self.db() as db:
            db.execute('DELETE FROM activity_plan_links WHERE activity_id=?', (activity_id,))
        return self.state()
