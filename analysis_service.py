"""Optional activity debriefs and paid analyses, with complete local weekly accounting."""
import hashlib
import json
import sqlite3
import uuid
from contextlib import contextmanager, closing
from datetime import date, timedelta
from pathlib import Path

from athlete_context import stamp, today
from coach_service import CoachError
from activity_analysis_data import details_for
from activity_calendar import sport_family
from athlete_metrics import heart_rate_reference, cardiac_comparison
from training_history import history_summary,coverage,import_windows

ANALYSIS_VERSION = 'post-activity-v7-minute-context'


def evidence_hash(value):
    def clean(item):
        if isinstance(item, dict):
            return {k: clean(v) for k,v in item.items() if k not in ('imported_at','updated','created','discovered_at','linked_at')}
        if isinstance(item, list):
            return [clean(v) for v in item]
        return item
    return hashlib.sha256(json.dumps(clean(value),sort_keys=True,ensure_ascii=False).encode()).hexdigest()


class AnalysisService:
    def __init__(self, database, athlete, planner, calendar, coach):
        self.database, self.athlete, self.planner, self.calendar, self.coach = Path(database), athlete, planner, calendar, coach
        self.database.parent.mkdir(parents=True, exist_ok=True)
        with self.db() as db:
            db.executescript('''CREATE TABLE IF NOT EXISTS analysis_meta (id INTEGER PRIMARY KEY CHECK(id=1));
                CREATE TABLE IF NOT EXISTS activity_reviews (activity_id TEXT PRIMARY KEY, status TEXT NOT NULL,
                    question TEXT NOT NULL DEFAULT '', discovered_at TEXT NOT NULL, updated TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS activity_analyses (request_id TEXT PRIMARY KEY, kind TEXT NOT NULL,
                    target TEXT NOT NULL, question TEXT NOT NULL, evidence_hash TEXT NOT NULL,
                    context_json TEXT NOT NULL, status TEXT NOT NULL, result_json TEXT, created TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS analysis_discussions (request_id TEXT PRIMARY KEY, conversation_id TEXT NOT NULL UNIQUE);
                CREATE TABLE IF NOT EXISTS weekly_planning_threads (conversation_id TEXT PRIMARY KEY,source_week TEXT NOT NULL,
                    target_week TEXT NOT NULL,mode TEXT NOT NULL,created TEXT NOT NULL,UNIQUE(source_week,target_week,mode));
            ''')
            baseline = db.execute('SELECT 1 FROM analysis_meta').fetchone() is None
        self.discover(baseline=baseline)

    @contextmanager
    def db(self):
        db = sqlite3.connect(self.database, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def discover(self, baseline=False):
        rows = []
        if self.athlete.activities_file.exists():
            with closing(sqlite3.connect(self.athlete.activities_file.resolve().as_uri()+'?mode=ro',uri=True)) as source:
                if source.execute("SELECT 1 FROM sqlite_master WHERE name='activities'").fetchone():
                    rows = source.execute("SELECT activity_id,json_extract(listing_json,'$.startTimeLocal') FROM activities").fetchall()
        cutoff = (self.planner.clock()-timedelta(days=14)).isoformat()
        with self.db() as db:
            for aid, day in rows:
                state = 'seen' if baseline or not day or day[:10] < cutoff else 'new'
                db.execute('INSERT OR IGNORE INTO activity_reviews VALUES (?,?,?,?,?)',(str(aid),state,'',stamp(),stamp()))
            db.execute('INSERT OR IGNORE INTO analysis_meta VALUES (1)')

    def state(self):
        self.discover()
        with self.db() as db:
            reviews = [dict(r) for r in db.execute('SELECT * FROM activity_reviews ORDER BY discovered_at DESC LIMIT 500')]
            records = [dict(r) for r in db.execute("SELECT request_id,kind,target,question,created FROM activity_analyses WHERE status='completed' ORDER BY created DESC LIMIT 100")]
        return {'reviews': reviews, 'analyses': records, 'new_count': sum(r['status']=='new' for r in reviews),
                'rule': 'Ressenti et analyse facultatifs. Toutes les activités importées participent au bilan hebdomadaire.'}

    def review(self, activity_id, status, question=None):
        self.activity(activity_id)
        if status not in ('seen','skipped','debriefed','analyzed') or question is not None and (not isinstance(question,str) or len(question)>1200):
            raise CoachError('Choix de débrief invalide.',400)
        self.discover()
        with self.db() as db:
            if question is None:
                db.execute('UPDATE activity_reviews SET status=?,updated=? WHERE activity_id=?',(status,stamp(),activity_id))
            else:
                db.execute('UPDATE activity_reviews SET status=?,question=?,updated=? WHERE activity_id=?',(status,question.strip(),stamp(),activity_id))
        return self.state()

    def activity(self, activity_id):
        if not isinstance(activity_id,str) or not activity_id.isdigit() or len(activity_id)>20:
            raise CoachError('Identifiant d’activité invalide.',400)
        rows = self.athlete.activities(limit=1,activity_id=activity_id)
        if not rows:
            raise CoachError('Activité importée introuvable.',404)
        return rows[0]

    def packet(self, kind, target):
        if kind == 'activity':
            activity = self.activity(target)
            with self.calendar.db() as db:
                row = db.execute('SELECT session_json FROM activity_plan_links WHERE activity_id=?',(target,)).fetchone()
            planned = json.loads(row[0]) if row else None
            comparison = {'association': 'confirmed_by_user' if planned else 'not_confirmed', 'planned': planned}
            if planned:
                expected, actual = planned.get('total_seconds'), activity['duration_s']
                comparison['timer_duration_difference_s'] = actual-expected if expected is not None and actual is not None else None
                comparison['limits'] = 'La durée globale inclut échauffement, fractions et récupérations ; elle ne mesure pas à elle seule le respect des fractions.'
            athlete_state=self.athlete.state()
            reference=heart_rate_reference(athlete_state['profile'],athlete_state.get('reference_imports'))
            return {'kind':kind,'activity':activity,'comparable_activities':self.comparable_activities(activity),'comparison':comparison,'cardiac_comparison':cardiac_comparison(activity,reference),'details':details_for(self.athlete.activities_file,target)}
        if kind != 'week' or not isinstance(target,str):
            raise CoachError('Type d’analyse invalide.',400)
        try:
            start = date.fromisoformat(target)
            if start.isoformat()!=target or start.weekday()!=0 or start>self.planner.clock():
                raise ValueError()
        except (ValueError,TypeError):
            raise CoachError('Choisissez une semaine commencée, datée de son lundi.',400) from None
        end = start+timedelta(days=6)
        activities = self.athlete.activities(limit=201,start=target,end=end.isoformat())
        if len(activities)>200:
            raise CoachError('Cette période dépasse 200 activités. Le bilan n’est pas généré pour éviter une synthèse tronquée.',400)
        with self.planner.connect() as db:
            row = db.execute('SELECT sessions_json FROM planning_weeks WHERE week_start=?',(target,)).fetchone()
        planned = json.loads(row[0]) if row else []
        ids = {a['id'] for a in activities}
        with self.calendar.db() as db:
            linked = [dict(r) for r in db.execute('SELECT activity_id,session_key,session_json FROM activity_plan_links') if r['activity_id'] in ids]
        for link in linked:
            link['planned'] = json.loads(link.pop('session_json'))
        by_sport = {}
        for activity in activities:
            group = by_sport.setdefault(sport_family(activity['sport']),{'count':0,'distance_m':0,'timer_duration_s':0,'missing_distance_count':0,'missing_duration_count':0})
            group['count'] += 1
            for field, missing in [('distance_m','missing_distance_count'),('duration_s','missing_duration_count')]:
                if activity[field] is None:
                    group[missing] += 1
                else:
                    group['distance_m' if field=='distance_m' else 'timer_duration_s'] += activity[field]
        for group in by_sport.values():
            if group['missing_distance_count'] == group['count']:
                group['distance_m'] = None
            if group['missing_duration_count'] == group['count']:
                group['timer_duration_s'] = None
        return {'kind':kind,'week_start':target,'week_end':end.isoformat(),'as_of':self.planner.clock().isoformat(),
                'complete_week': self.planner.clock()>end,'activities':activities,'planned_sessions':planned,'confirmed_links':linked,
                'activity_detail_summaries':self.week_details(activities),
                'coverage':coverage(import_windows(self.athlete.activities_file),start,min(end,self.planner.clock())),
                'totals':{'activity_count':len(activities),'with_note_count':sum(bool(a['note']) for a in activities),'by_sport':by_sport},
                'limits':['Toutes les activités locales de la période sont comptées, indépendamment des débriefs et analyses.',
                          'L’import récent ne garantit pas l’exhaustivité de toute la semaine Garmin. Une activité sans association n’est pas une séance manquée.']}

    def week_details(self, activities):
        # Keep weekly packets bounded: no minute timeline or duplicated lap tables.
        items = []
        for activity in activities[:20]:
            detail = details_for(self.athlete.activities_file, activity['id'])
            series = detail.get('series', {})
            items.append({'activity_id':activity['id'],
                          'series':{k:v for k,v in series.items() if k != 'minute_windows'},
                          'hr_zones':detail.get('hr_zones'), 'weather':detail.get('weather'),
                          'lap_observations':detail.get('computed_observations'),
                          'resources':detail['resources'], 'limits':detail['limits']})
        return {'activities':items, 'omitted_activity_count':max(0,len(activities)-20),
                'limits':'Compléments des vingt premières activités au maximum ; chronologies et tableaux de tours réservés aux analyses individuelles. Les totaux hebdomadaires incluent toutes les activités.'}

    def comparable_activities(self, activity):
        """Past same-sport distance matches; resemblance is not equivalent effort."""
        day = (activity.get('date') or '')[:10]
        if not day:
            return {'activities': [], 'limits': 'Date inconnue.'}
        end = date.fromisoformat(day) - timedelta(days=1)
        rows = self.athlete.activities(limit=1001, start=(end-timedelta(days=55)).isoformat(), end=end.isoformat())
        distance = activity.get('distance_m')
        candidates = [a for a in rows[:1000] if a['sport'] == activity['sport'] and distance and distance > 0
                      and a.get('distance_m') is not None and .8 * distance <= a['distance_m'] <= 1.2 * distance]
        return {'activities': candidates[:5], 'selection': 'Même sport, distance ±20 %, 56 jours précédents, cinq plus récentes.',
                'truncated_history': len(rows) > 1000,
                'limits': 'Résumés et ressentis déclarés seulement. Aucune équivalence de terrain, météo, intention ou effort garantie. '
                          'Historique importé potentiellement incomplet ; aucune progression physiologique déduite automatiquement.'}

    def context(self, kind, target, packet=None):
        base = self.athlete.snapshot()
        return {k:base[k] for k in ('profile','heart_rate_reference','reference_imports','training_history','goal','goals','goal_focus','memories','units')} | {
            'analysis_version':ANALYSIS_VERSION,'analysis_request':packet or self.packet(kind,target),
            'recent_activity_summaries':[{k:v for k,v in a.items() if k!='note'} for a in base['activities'][:12]],
            'limits':'Après effort uniquement. Aucune coordonnée GPS, série brute, fichier FIT ni section santé du profil.'}

    def detail(self, kind, target):
        packet = self.packet(kind,target)
        source_hash = evidence_hash(self.context(kind,target,packet))
        with self.db() as db:
            rows = db.execute("SELECT * FROM activity_analyses WHERE kind=? AND target=? AND status='completed' ORDER BY created DESC LIMIT 10",(kind,target)).fetchall()
            review = db.execute('SELECT * FROM activity_reviews WHERE activity_id=?',(target,)).fetchone() if kind=='activity' else None
        return {'evidence':packet,'review':dict(review) if review else None,
                'analyses':[self.result(r,source_hash) for r in rows]}

    @staticmethod
    def result(row, current_hash=None):
        value = json.loads(row['result_json'])
        return {**value,'request_id':row['request_id'],'kind':row['kind'],'target':row['target'],
                'question':row['question'],'created':row['created'],
                'stale':current_hash is not None and row['evidence_hash']!=current_hash}

    def generate(self, data):
        kind,target,question,rid = data.get('kind'),data.get('target'),data.get('question',''),data.get('request_id')
        try:
            uuid.UUID(rid)
        except (ValueError,TypeError,AttributeError):
            raise CoachError('Identifiant d’analyse invalide.',400) from None
        if not isinstance(question,str) or len(question)>1200:
            raise CoachError('La question doit contenir au maximum 1 200 caractères.',400)
        question = question.strip()
        if not self.coach.lock.acquire(blocking=False):
            raise CoachError('Le coach prépare déjà une réponse. Patientez avant de demander une analyse.',409)
        try:
            with self.db() as db:
                row = db.execute('SELECT * FROM activity_analyses WHERE request_id=?',(rid,)).fetchone()
            if row and (row['kind'],row['target'],row['question'])!=(kind,target,question):
                raise CoachError('Cet identifiant appartient à une autre demande d’analyse.',409)
            if row and row['status']=='completed':
                return self.result(row,evidence_hash(self.context(kind,target)))
            if not self.coach.key:
                raise CoachError('La clé OpenAI n’est pas configurée sur le serveur.',503)
            context = json.loads(row['context_json']) if row else self.context(kind,target)
            if kind == 'week' and not context['analysis_request']['activities']:
                raise CoachError('Aucune activité importée pour cette semaine. Actualisez Garmin avant de demander un bilan.',400)
            if not row:
                with self.db() as db:
                    db.execute('INSERT INTO activity_analyses VALUES (?,?,?,?,?,?,?,?,?)',
                        (rid,kind,target,question,evidence_hash(context),json.dumps(context,ensure_ascii=False),'pending',None,stamp()))
            message = ('Analyse cette activité après effort.' if kind=='activity' else 'Prépare le bilan de toutes les activités importées de cette semaine.')
            message += '\nAngle demandé : '+(question or 'Bilan général, enseignements et pistes pour la suite.')
            result = self.coach.recorded_call(rid,1,'analysis:'+rid,[{'role':'user','content':message}],context)
            if result.get('truncated') or result.get('proposal') is not None or not result.get('text','').strip():
                raise CoachError('L’analyse reçue est incomplète. Aucune analyse complète n’a été publiée ; formulez une nouvelle demande plus ciblée.',422)
            value = {'text':result['text'],'model':result.get('model',self.coach.model),
                     'usage':result.get('usage',{}),'prompt_version':context['analysis_version']}
            row = self.complete(rid,value)
            if kind=='activity':
                self.review(target,'analyzed',question)
            return self.result(row,evidence_hash(self.context(kind,target)))
        finally:
            self.coach.lock.release()

    def complete(self, rid, value):
        with self.db() as db:
            db.execute("UPDATE activity_analyses SET status='completed',result_json=? WHERE request_id=?",(json.dumps(value,ensure_ascii=False),rid))
            return db.execute('SELECT * FROM activity_analyses WHERE request_id=?',(rid,)).fetchone()

    def receipt(self, rid):
        with self.db() as db:
            row = db.execute('SELECT context_json FROM activity_analyses WHERE request_id=?',(rid,)).fetchone()
        if not row:
            raise CoachError('Contexte d’analyse introuvable.',404)
        return json.loads(row[0])

    def discuss(self, rid):
        with self.db() as db:
            db.execute('BEGIN IMMEDIATE')
            if not db.execute("SELECT 1 FROM activity_analyses WHERE request_id=? AND status='completed'",(rid,)).fetchone():
                raise CoachError('Analyse introuvable.',404)
            row = db.execute('SELECT conversation_id FROM analysis_discussions WHERE request_id=?',(rid,)).fetchone()
            if row:
                return {'id':row[0]}
            conversation = self.coach.create()
            db.execute('INSERT INTO analysis_discussions VALUES (?,?)',(rid,conversation['id']))
        return conversation

    def conversation_context(self, conversation_id):
        with self.db() as db:
            transition=db.execute('SELECT * FROM weekly_planning_threads WHERE conversation_id=?',(conversation_id,)).fetchone()
        if transition:
            return self.planning_context(transition)
        with self.db() as db:
            row = db.execute('SELECT a.* FROM activity_analyses a JOIN analysis_discussions d USING(request_id) WHERE d.conversation_id=?',(conversation_id,)).fetchone()
        if not row:
            return None
        current = self.context(row['kind'],row['target'])
        return {'saved_analysis':self.result(row,evidence_hash(current)), 'current_evidence':current['analysis_request'],
                'instruction':'Cette discussion approfondit l’analyse jointe. Une analyse ancienne n’est pas une nouvelle mesure. Utiliser les données courantes et signaler les différences.'}

    def discussion_info(self, conversation_id):
        context = self.conversation_context(conversation_id)
        if not context:
            return None
        if context.get('planning_intent'):
            return {'kind':'planning_transition','target':context['source_week'],**context['planning_intent'],
                    'stale':bool(context.get('saved_analysis',{}).get('stale'))}
        value = context['saved_analysis']
        return {k:value[k] for k in ('kind','target','question','created','stale')}

    def prepare_week(self,data):
        source,mode=data.get('week'),data.get('mode')
        self.packet('week',source)
        if mode not in ('next','adapt'):raise CoachError('Action de préparation inconnue.',400)
        current=self.planner.clock()-timedelta(days=self.planner.clock().weekday())
        target=(date.fromisoformat(source)+timedelta(days=7)) if mode=='next' else current
        available=[w['week_start'] for w in self.planner.snapshot()['weeks']]
        if target.isoformat() not in available:
            raise CoachError('La semaine suivante de ce bilan est déjà passée. Ouvrez un bilan récent ou choisissez Adapter mon programme.',400)
        with self.db() as db:
            db.execute('BEGIN IMMEDIATE')
            row=db.execute('SELECT conversation_id FROM weekly_planning_threads WHERE source_week=? AND target_week=? AND mode=?',(source,target.isoformat(),mode)).fetchone()
            if row:cid=row[0]
            else:
                cid=self.coach.create()['id']
                db.execute('INSERT INTO weekly_planning_threads VALUES (?,?,?,?,?)',(cid,source,target.isoformat(),mode,stamp()))
        action='Prépare' if mode=='next' else 'Propose une adaptation de'
        draft=f'{action} la semaine du {target.isoformat()} à partir du bilan du {source}, des activités réellement importées et de ma progression récente. Tiens compte de mon objectif, de mes repères actuels et des contraintes confirmées. Explique les choix ; présente une proposition à examiner sans modifier directement le calendrier.\n\nMes disponibilités, ma récupération et mes nouvelles contraintes pour cette semaine : '
        return {'id':cid,'draft':draft,'source_week':source,'target_week':target.isoformat(),'mode':mode}

    def planning_context(self,transition):
        source,target=transition['source_week'],transition['target_week']
        packet=self.packet('week',source)
        available=target in [w['week_start'] for w in self.planner.snapshot()['weeks']]
        with self.db() as db:
            row=db.execute("SELECT * FROM activity_analyses WHERE kind='week' AND target=? AND status='completed' ORDER BY created DESC LIMIT 1",(source,)).fetchone()
        result={'source_week':source,'planning_intent':{'target_week':target,'mode':transition['mode'],'available':available},
                'current_evidence':packet,'training_history':history_summary(self.athlete,self.planner.clock()),
                'instruction':'Préparer une proposition pour la semaine cible à partir de TOUT le réalisé, y compris les sorties sans débrief, des repères actuels et des contraintes utilisateur. Une analyse enregistrée est une interprétation, pas une nouvelle mesure. Signaler les périodes non vérifiées. Demander les contraintes manquantes ; ne pas appliquer de changement ni envoyer à Garmin.'}
        if row:result['saved_analysis']=self.result(row,evidence_hash(self.context('week',source,packet)))
        return result
