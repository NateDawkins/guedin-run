"""Editable athlete context; read-only whitelist over imported Garmin summaries."""
import json
import math
import sqlite3
import uuid
from contextlib import contextmanager, closing
from datetime import date, datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from coach_service import CoachError
from athlete_metrics import EXTRA_PROFILE_KEYS, REFERENCE_GROUP_FIELDS, validate_metrics, heart_rate_reference
from race_goals import migrate_goals, goal_view, apply_goal_change, LEGACY_FIELDS


def stamp():
    return datetime.now(timezone.utc).isoformat()


def today():
    try:
        return datetime.now(ZoneInfo('Europe/Paris')).date()
    except ZoneInfoNotFoundError:
        return datetime.now().astimezone().date()


def number(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) else None


class AthleteContext:
    def __init__(self, database, profile_file, activities_file):
        self.database, self.activities_file = Path(database), Path(activities_file)
        self.database.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS athlete (id INTEGER PRIMARY KEY CHECK(id=1), data TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS memories (id TEXT PRIMARY KEY, text TEXT NOT NULL,
                    scope TEXT NOT NULL, until_date TEXT, source TEXT NOT NULL, updated TEXT NOT NULL,
                    deleted INTEGER NOT NULL DEFAULT 0);
                CREATE TABLE IF NOT EXISTS activity_notes (activity_id TEXT PRIMARY KEY, text TEXT NOT NULL,
                    updated TEXT NOT NULL);
            ''')
            if not db.execute('SELECT 1 FROM athlete').fetchone():
                try:
                    raw = json.loads(Path(profile_file).read_text(encoding='utf-8-sig'))
                except (OSError, ValueError):
                    raw = {}
                running = raw.get('running', {})
                goal = next((g for g in raw.get('goals', []) if g.get('priority') == 'primary'), {})
                frequency = running.get('sessions_per_week_range') or []
                best = next((b for b in running.get('personal_bests', []) if b.get('distance_m') == 10000), {})
                best_s = best.get('time_s')
                target = goal.get('acceptable_time_range_s') or []
                initial = {'profile': {
                    'frequency': '–'.join(str(v) for v in frequency),
                    'volume': str(running.get('weekly_distance_km') or ''), 'years': '', 'vo2': '', 'threshold': '',
                    'reference': f'{int(best_s)//60}:{int(best_s)%60:02d}' if best_s else '',
                    'long_day': 'dimanche' if running.get('preferred_long_run_day') == 'sunday' else '',
                    'terrain': 'plutôt plat' if running.get('usual_terrain') == 'mostly_flat' else '',
                    'other_sports': ', '.join({'climbing': 'escalade', 'cycling': 'vélo'}.get(s.get('sport'), '') for s in raw.get('other_sports', [])),
                }, 'goal': {
                    'name': goal.get('event_name', ''), 'date': goal.get('date', ''),
                    'distance': str(goal.get('distance_m', 0) / 1000) if goal.get('distance_m') else '',
                    'elevation': str(goal.get('elevation_gain_m_estimate', '')),
                    'terrain': 'route · dénivelé estimé' if goal else '',
                    'time': '–'.join(f'{int(s)//60}:{int(s)%60:02d}' for s in target) if target else '',
                }, 'source': 'Déclarations utilisateur du profil local · champs sportifs sélectionnés',
                    'updated': stamp(), 'revision': 1}
                # No raw profile, medical section, location or credentials are copied.
                db.execute('INSERT INTO athlete VALUES (1,?)', (json.dumps(initial, ensure_ascii=False),))
            if not db.in_transaction:
                db.execute('BEGIN IMMEDIATE')
            current = json.loads(db.execute('SELECT data FROM athlete WHERE id=1').fetchone()[0])
            if migrate_goals(current):
                current.update(updated=stamp(), revision=current['revision']+1)
                db.execute('UPDATE athlete SET data=? WHERE id=1', (json.dumps(current, ensure_ascii=False),))

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.database)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def activities(self, limit=20, start=None, end=None, activity_id=None):
        if not self.activities_file.exists():
            return []
        uri = self.activities_file.resolve().as_uri() + '?mode=ro'
        try:
            with closing(sqlite3.connect(uri, uri=True)) as db:
                rows = db.execute('''SELECT a.activity_id, a.listing_json, a.updated_at,
                    r.data_json,r.status,r.succeeded_at FROM activities a LEFT JOIN resources r
                    ON a.activity_id=r.activity_id AND r.name='summary'
                    WHERE (? IS NULL OR substr(COALESCE(json_extract(r.data_json,'$.summaryDTO.startTimeLocal'), json_extract(a.listing_json,'$.startTimeLocal')),1,10)>=?)
                    AND (? IS NULL OR substr(COALESCE(json_extract(r.data_json,'$.summaryDTO.startTimeLocal'), json_extract(a.listing_json,'$.startTimeLocal')),1,10)<=?)
                    AND (? IS NULL OR a.activity_id=?)
                    ORDER BY json_extract(a.listing_json,'$.startTimeLocal') DESC LIMIT ?''', (start,start,end,end,activity_id,activity_id,limit)).fetchall()
        except sqlite3.Error:
            raise CoachError('Les résumés Garmin locaux ne sont pas lisibles.', 503) from None
        with self.connect() as db:
            notes = {r['activity_id']: dict(r) for r in db.execute('SELECT * FROM activity_notes')}
        result = []
        for aid, listing_raw, imported, summary_raw, status, succeeded in rows:
            listing = json.loads(listing_raw)
            summary = json.loads(summary_raw) if summary_raw else {}
            metrics = summary.get('summaryDTO') or listing
            sport = (summary.get('activityTypeDTO') or listing.get('activityType') or {}).get('typeKey', 'unknown')
            item = {'id': str(aid), 'sport': sport, 'date': metrics.get('startTimeLocal') or listing.get('startTimeLocal'),
                    'imported_at': succeeded or imported, 'source': 'Résumé Garmin importé',
                    'summary_status': status or 'listing_only'}
            for dest, key in {'distance_m': 'distance', 'duration_s': 'duration',
                              'elapsed_duration_s': 'elapsedDuration', 'moving_duration_s': 'movingDuration',
                              'average_hr_bpm': 'averageHR', 'max_hr_bpm': 'maxHR',
                              'average_speed_mps': 'averageSpeed', 'elevation_gain_m': 'elevationGain'}.items():
                item[dest] = number(metrics.get(key))
            note = notes.get(str(aid))
            item['note'] = {'text': note['text'], 'updated': note['updated'], 'source': 'Ressenti déclaré'} if note and note['text'].strip() else None
            result.append(item)
        return result

    def state(self):
        with self.connect() as db:
            athlete = json.loads(db.execute('SELECT data FROM athlete WHERE id=1').fetchone()[0])
            memories = [dict(r) for r in db.execute('SELECT id,text,scope,until_date,source,updated FROM memories WHERE deleted=0 ORDER BY updated DESC')]
        for item in memories:
            item['active'] = item['scope'] == 'durable' or item['until_date'] >= today().isoformat()
        return {**athlete, **goal_view(athlete, today()), 'as_of': today().isoformat(), 'memories': memories, 'activities': self.activities()}

    def snapshot(self):
        current = self.state()
        from training_history import history_summary
        return {'kind': 'personal', 'profile': current['profile'], 'heart_rate_reference':heart_rate_reference(current['profile'],current.get('reference_imports')), 'goal': current['goal'],
                'goals': [g for g in current['goals'] if g.get('status') != 'archived'], 'goal_focus': current['goal_focus'],
                'reference_imports':current.get('reference_imports',{}),
                'training_history':history_summary(self,today()),
                'units': {'goal.distance': 'km', 'goal.elevation': 'm de D+ estimé',
                          'goal.time': 'Temps visé déclaré en texte ; conserver ses unités, ne pas confondre avec une allure.',
                          'goals.distance': 'km ; distance connue ou cible déclarée, facultative notamment pour une backyard.',
                          'goals.time': 'Temps visé déclaré en texte avec ses unités, facultatif.',
                          'goals': 'Courses déclarées : A=prioritaire, B=secondaire, C=participation ; le cap actuel ne supprime pas les autres objectifs.',
                          'goals.month': 'YYYY-MM : seul le mois est connu, aucun jour de course confirmé.',
                          'goals.target': 'Intention de résultat libre ; les unités et le format sont déclarés, jamais déduits.',
                          'profile.volume': 'km/semaine', 'profile.years': 'années',
                          'profile.vo2': 'ml/kg/min', 'profile.threshold': 'min/km',
                          'profile.max_hr':'bpm · référence déclarée, voir origine et date',
                          'profile.resting_hr':'bpm · valeur de repos déclarée', 'profile.threshold_hr':'bpm · seuil déclaré',
                          'profile.vma':'km/h · VMA déclarée, non déduite de la VO2 max', 'profile.easy_pace':'min/km · allure facile habituelle déclarée',
                          'profile.reference': 'durée sur 10 km en min:sec ; date inconnue'},
                'profile_source': current['source'], 'profile_updated': current['updated'],
                'memories': [m for m in current['memories'] if m['active']],
                'activities': current['activities'], 'as_of': today().isoformat(),
                'limits': '20 résumés importés au maximum, sans GPS ni séries détaillées. Données absentes = inconnues. '
                          'Aucune conclusion médicale. La section santé du profil local n’est pas incluse.'}

    def save_athlete(self, data):
        if not isinstance(data, dict) or data.get('section') not in ('profile', 'goal') or not isinstance(data.get('values'), dict):
            raise CoachError('Profil ou objectif invalide.', 400)
        section, values = data['section'], data['values']
        if section == 'goal':
            if set(values) - set(LEGACY_FIELDS):
                raise CoachError('Champ d’objectif inconnu.', 400)
            current = self.state()
            # Legacy forms edit the current goal, never replace the portfolio.
            return self.save_goal({'action': 'save', 'id': current['goal_focus']['id'],
                                   'values': {**values, **({'month': ''} if 'date' in values else {})}, 'revision': data.get('revision')})
        allowed = {'frequency','volume','years','vo2','threshold','reference','long_day','terrain','other_sports'} | EXTRA_PROFILE_KEYS if section == 'profile' else {'name','date','distance','elevation','terrain','time'}
        if set(values) - allowed or any(not isinstance(v, str) or len(v) > 150 for v in values.values()):
            raise CoachError('Champ inconnu ou trop long.', 400)
        numeric = {'volume': (0, 1000), 'years': (0, 100), 'vo2': (1, 100)} if section == 'profile' else {'distance': (.1, 1000), 'elevation': (0, 100000)}
        for key, (low, high) in numeric.items():
            if values.get(key, '').strip():
                try:
                    value = float(values[key])
                    if not math.isfinite(value) or not low <= value <= high:
                        raise ValueError()
                except ValueError:
                    raise CoachError('Valeur numérique hors limites.', 400) from None
        if values.get('date'):
            try:
                date.fromisoformat(values['date'])
            except ValueError:
                raise CoachError('Date invalide.', 400) from None
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            current = json.loads(db.execute('SELECT data FROM athlete WHERE id=1').fetchone()[0])
            if data.get('revision') != current['revision']:
                raise CoachError('Le profil a changé. Rechargez avant de le modifier.', 409)
            merged={**current[section],**{k:v.strip() for k,v in values.items()}}
            if section=='profile':
                validate_metrics(merged,today())
                for group,fields in REFERENCE_GROUP_FIELDS.items():
                    if any(merged.get(key,'')!=current['profile'].get(key,'') for key in fields):
                        current.get('reference_imports',{}).pop(group,None)
            current[section]=merged
            source='Profil sportif · saisies utilisateur et repères Garmin' if current.get('reference_imports') else 'Déclarations utilisateur dans Guedin Run'
            current.update(source=source, updated=stamp(), revision=current['revision']+1)
            db.execute('UPDATE athlete SET data=? WHERE id=1', (json.dumps(current, ensure_ascii=False),))
        return self.state()

    def save_goal(self, data):
        if not isinstance(data, dict):
            raise CoachError('Objectif invalide.', 400)
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            current = json.loads(db.execute('SELECT data FROM athlete WHERE id=1').fetchone()[0])
            if type(data.get('revision')) is not int or data['revision'] != current['revision']:
                raise CoachError('Le profil ou les objectifs ont changé. Rechargez avant d’enregistrer.', 409)
            apply_goal_change(current, data, today())
            current.update(updated=stamp(), revision=current['revision']+1)
            db.execute('UPDATE athlete SET data=? WHERE id=1', (json.dumps(current, ensure_ascii=False),))
        return self.state()

    def save_memory(self, data):
        text, scope, until = data.get('text'), data.get('scope'), data.get('until_date')
        if not isinstance(text, str) or not 1 <= len(text.strip()) <= 500 or scope not in ('temporary', 'durable'):
            raise CoachError('Mémoire invalide : texte de 1 à 500 caractères et durée requise.', 400)
        if scope == 'temporary':
            try:
                date.fromisoformat(until)
            except (TypeError, ValueError):
                raise CoachError('Une date de fin est requise pour une contrainte temporaire.', 400) from None
        else:
            until = None
        memory_id = data.get('id') or str(uuid.uuid4())
        with self.connect() as db:
            existing = db.execute('SELECT id FROM memories WHERE id=? AND deleted=0', (memory_id,)).fetchone()
            if data.get('id') and not existing:
                raise CoachError('Mémoire introuvable.', 404)
            if not existing and db.execute('SELECT COUNT(*) FROM memories WHERE deleted=0').fetchone()[0] >= 30:
                raise CoachError('Limite de 30 informations partagées : corrigez ou retirez une information existante.', 400)
            db.execute('''INSERT INTO memories VALUES (?,?,?,?,?,?,0)
                ON CONFLICT(id) DO UPDATE SET text=excluded.text,scope=excluded.scope,
                until_date=excluded.until_date,source=excluded.source,updated=excluded.updated''',
                (memory_id, text.strip(), scope, until, 'Déclaration confirmée par l’utilisateur', stamp()))
        return self.state()

    def remove_memory(self, memory_id):
        with self.connect() as db:
            db.execute('UPDATE memories SET deleted=1 WHERE id=?', (memory_id,))
        return self.state()

    def save_note(self, data):
        aid, text = data.get('activity_id'), data.get('text')
        if not isinstance(text, str) or len(text) > 2000 or not isinstance(aid, str) or not aid.isdigit() or not self.activities(limit=1, activity_id=aid):
            raise CoachError('Activité ou ressenti invalide.', 400)
        with self.connect() as db:
            db.execute('''INSERT INTO activity_notes VALUES (?,?,?) ON CONFLICT(activity_id)
                DO UPDATE SET text=excluded.text,updated=excluded.updated''', (aid, text.strip(), stamp()))
        return self.state()
