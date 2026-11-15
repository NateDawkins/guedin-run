"""Bounded, background import initiated explicitly from the local application."""
import threading
import json
import uuid
from datetime import date,timedelta
from contextlib import closing

from athlete_context import stamp,today
from coach_service import CoachError
from garmin_import import open_database, import_activity, activity_list
from garmin_session import connect
from garmin_workouts import GarminWorkouts


def activities_in_range(client,start,end,maximum=1000):
    """Page the filtered listing until an EMPTY page; never call a partial result complete."""
    seen=set()
    for offset in range(0,maximum+20,20):
        batch=client.connectapi(client.garmin_connect_activities,params={'startDate':start,'endDate':end,'start':str(offset),'limit':'20','sortOrder':'desc'})
        if isinstance(batch,dict):batch=batch.get('activityList')
        if not isinstance(batch,list):raise ValueError('Invalid activity page')
        if not batch:return
        if len(batch)>20 or len(seen)+len(batch)>maximum:raise CoachError('La période dépasse la limite de 1 000 activités. Réduisez-la ; sa couverture ne sera pas marquée complète.',400)
        for item in batch:
            aid=item.get('activityId') if isinstance(item,dict) else None
            day=item.get('startTimeLocal') if isinstance(item,dict) else None
            if type(aid) is not int or aid<=0 or aid in seen or not isinstance(day,str) or not start<=day[:10]<=end:
                raise ValueError('Inconsistent paginated activity listing')
            seen.add(aid)
            yield item
    raise ValueError('Incomplete pagination')


class GarminSync:
    def __init__(self, workouts, activities_file, client_factory=connect, clock=today):
        self.workouts, self.activities_file, self.client_factory = workouts, activities_file, client_factory
        self.clock=clock
        with workouts.db() as db:
            db.execute('CREATE TABLE IF NOT EXISTS activity_import_job (id INTEGER PRIMARY KEY CHECK(id=1), data TEXT NOT NULL)')
        previous = self.state()
        if previous.get('state') == 'running':
            self.save({**previous, 'state': 'interrupted', 'error': 'Import interrompu par un redémarrage. Les activités déjà enregistrées sont conservées.'})

    def state(self):
        import json
        with self.workouts.db() as db:
            row = db.execute('SELECT data FROM activity_import_job WHERE id=1').fetchone()
        return json.loads(row[0]) if row else {'state': 'idle'}

    def save(self, value):
        import json
        with self.workouts.db() as db:
            db.execute('INSERT OR REPLACE INTO activity_import_job VALUES (1,?)', (json.dumps(value, ensure_ascii=False),))

    def start(self,data=None):
        data=data or {}
        mode=data.get('mode','recent')
        extra={}
        if mode=='range':
            try:
                start,end=(date.fromisoformat(data[key]) for key in ('start','end'))
                if start.isoformat()!=data['start'] or end.isoformat()!=data['end'] or not self.clock()-timedelta(days=366)<=start<=end<=self.clock() or (end-start).days>=84:
                    raise ValueError()
            except (KeyError,TypeError,ValueError):
                raise CoachError('Choisissez une période passée ou actuelle de 84 jours maximum, dans les douze derniers mois.',400) from None
            extra={'start':start.isoformat(),'end':end.isoformat()}
        elif mode!='recent':raise CoachError('Type d’import inconnu.',400)
        if not self.workouts.lock.acquire(blocking=False):
            raise CoachError('Une opération Garmin est déjà en cours. Patientez avant de reprendre.', 409)
        try:
            value = {'state': 'running', 'started_at': stamp(), 'processed': 0, 'errors': 0, 'limit': 1000 if mode=='range' else 10,'mode':mode,**extra}
            self.save(value)
            threading.Thread(target=self.run, args=(value,), daemon=True).start()
            return value
        except Exception:
            self.workouts.lock.release()
            raise

    def run(self, progress):
        try:
            client = self.client_factory()
            with closing(open_database(self.activities_file)) as db:
                known = {row[0] for row in db.execute('SELECT activity_id FROM activities')}
                progress['new_activity_ids'] = []
                ranged=progress.get('mode')=='range'
                items=activities_in_range(client,progress['start'],progress['end']) if ranged else activity_list(client,progress['limit'])
                summary_missing=0
                for listing in items:
                    options={'resource_names':('summary',)} if ranged else {}
                    counts = import_activity(db, client, listing, refresh=False,
                        refresh_resources=('summary',) if ranged or progress['processed'] < 3 else (),**options)
                    progress['processed'] += 1
                    progress['errors'] += counts['errors']
                    if ranged:
                        row=db.execute("SELECT status FROM resources WHERE activity_id=? AND name='summary'",(listing['activityId'],)).fetchone()
                        summary_missing+=not row or row[0]!='ok'
                    if int(listing['activityId']) not in known:
                        progress['new_activity_ids'].append(str(listing['activityId']))
                        known.add(int(listing['activityId']))
                    self.save(progress)
                if ranged:
                    progress['summary_missing']=summary_missing
                    window={'start':progress['start'],'end':progress['end'],'checked_at':stamp(),'listing_complete':True,
                            'summary_complete':not summary_missing,'activity_count':progress['processed']}
                    with db:
                        db.execute('CREATE TABLE IF NOT EXISTS activity_import_windows (id TEXT PRIMARY KEY,data TEXT NOT NULL)')
                        db.execute('INSERT INTO activity_import_windows VALUES (?,?)',(str(uuid.uuid4()),json.dumps(window)))
                        db.execute('DELETE FROM activity_import_windows WHERE id NOT IN (SELECT id FROM activity_import_windows ORDER BY rowid DESC LIMIT 300)')
            self.save({**progress, 'state': 'partial' if progress['errors'] or progress.get('summary_missing') else 'completed', 'finished_at': stamp()})
        except Exception as error:
            self.save({**progress, 'state': 'error', 'finished_at': stamp(), 'error': GarminWorkouts.error_message(error)})
        finally:
            self.workouts.lock.release()
