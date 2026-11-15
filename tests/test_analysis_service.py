import copy
import json
import tempfile
import unittest
import uuid
from datetime import date
from pathlib import Path
from unittest.mock import patch

from activity_calendar import ActivityCalendar
from analysis_service import AnalysisService
from athlete_context import AthleteContext
from coach_service import CoachService,CoachError
from garmin_import import open_database
from garmin_workouts import session_key
from planning_service import PlanningService
from test_planning_service import proposal


class AnalysisTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.path=self.root/'activities.sqlite3'
        self.add_activity('1')
        self.athlete=AthleteContext(self.root/'athlete.sqlite3',self.root/'profile.json',self.path)
        self.planner=PlanningService(self.root/'coach.sqlite3',self.athlete.snapshot,clock=lambda:date(2026,11,4))
        self.calendar=ActivityCalendar(self.root/'calendar.sqlite3',self.planner,self.athlete)
        self.calls=[]
        def provider(key,model,history,context):
            self.calls.append(copy.deepcopy(context))
            return {'text':'## Analyse\n\nRégularité à examiner avec les tours disponibles.','model':model,'usage':{'input_tokens':100,'output_tokens':30}}
        self.coach=CoachService(self.root/'coach.sqlite3','test-key',provider=provider,context_provider=self.athlete.snapshot,planner=self.planner)
        self.service=AnalysisService(self.root/'analyses.sqlite3',self.athlete,self.planner,self.calendar,self.coach)
        self.coach.analysis_context_provider=self.service.conversation_context

    def add_activity(self,aid,day='2026-11-03',distance=10000,duration=3000):
        db=open_database(self.path)
        with db:
            db.execute('INSERT INTO activities VALUES (?,?,?)',(int(aid),json.dumps({'activityType':{'typeKey':'running'},'startTimeLocal':day+' 12:00:00','distance':distance,'duration':duration,'averageHR':150,'startLatitude':48,'ownerFullName':'private-name'}),'now'))
        db.close()

    def request(self,**kwargs):
        return {'kind':'activity','target':'1','question':'Ma régularité ?','request_id':str(uuid.uuid4())}|kwargs

    def test_activity_and_week_analyses_receive_the_entire_race_portfolio(self):
        for name,month,kind in [('Backyard','2027-06','backyard'),('Semi','2027-09','road')]:
            self.athlete.save_goal({'action':'save','revision':self.athlete.state()['revision'],'values':{'name':name,'month':month,'format':kind}})
        for kind,target in [('activity','1'),('week','2026-11-02')]:
            context=self.service.context(kind,target)
            self.assertEqual([g['name'] for g in context['goals']],['Backyard','Semi'])
            self.assertEqual(context['goals'][0]['date_precision'],'month')
            self.assertIn('goal_focus',context)

    def test_discovery_baseline_new_import_and_skip_never_call_llm(self):
        self.assertEqual(self.service.state()['new_count'],0)
        self.add_activity('2')
        self.assertEqual(self.service.state()['new_count'],1)
        self.assertEqual(self.service.state()['new_count'],1)
        self.service.review('2','skipped')
        self.assertEqual(self.service.state()['new_count'],0)
        self.assertEqual(self.service.packet('week','2026-11-02')['totals']['activity_count'],2)
        self.assertEqual(self.calls,[])

    def test_note_and_question_without_analysis_persist_without_tokens(self):
        self.athlete.save_note({'activity_id':'1','text':'Sortie facile.'})
        self.service.review('1','debriefed','La régularité, plus tard.')
        detail=self.service.detail('activity','1')
        self.assertEqual(detail['review']['question'],'La régularité, plus tard.')
        self.assertEqual(detail['analyses'],[])
        self.assertEqual(self.calls,[])

    def test_analysis_without_note_is_saved_idempotent_and_survives_restart(self):
        data=self.request();first=self.service.generate(data)
        self.assertIsNone(self.calls[0]['analysis_request']['activity']['note'])
        self.assertNotIn('planning',self.calls[0])
        self.assertEqual(self.service.generate(data),first)
        restarted=AnalysisService(self.service.database,self.athlete,self.planner,self.calendar,self.coach)
        self.assertEqual(restarted.generate(data),first)
        self.assertEqual(len(self.calls),1)
        with self.assertRaises(CoachError):self.service.generate(data|{'question':'Une autre question'})
        self.assertEqual(self.planner.snapshot()['revision'],0)

    def test_changed_note_marks_old_analysis_stale_without_rewriting_or_regenerating(self):
        first=self.service.generate(self.request())
        self.athlete.save_note({'activity_id':'1','text':'Nouveau ressenti.'})
        latest=self.service.detail('activity','1')['analyses'][0]
        self.assertTrue(latest['stale'])
        self.assertEqual(latest['text'],first['text'])
        self.assertIsNone(self.service.receipt(first['request_id'])['analysis_request']['activity']['note'])
        self.assertEqual(len(self.calls),1)

    def test_completed_provider_reply_survives_local_save_failure_without_second_paid_call(self):
        data=self.request()
        with patch.object(self.service,'complete',side_effect=OSError('Local save interrupted')):
            with self.assertRaises(OSError):self.service.generate(data)
        self.assertEqual(self.service.detail('activity','1')['analyses'],[])
        self.service.generate(data)
        self.assertEqual(len(self.calls),1)

    def test_incomplete_analysis_is_not_published_and_does_not_change_calendar(self):
        self.coach.provider=lambda *args:{'text':'Début de réponse','model':'test','usage':{},'truncated':True}
        with self.assertRaises(CoachError):self.service.generate(self.request())
        self.assertEqual(self.service.detail('activity','1')['analyses'],[])
        self.assertEqual(self.planner.snapshot()['revision'],0)

    def test_week_uses_all_25_activities_even_without_feedback_or_individual_analysis(self):
        for i in range(2,26):self.add_activity(str(i),distance=None if i==2 else 10000,duration=None if i==2 else 3000)
        self.service.review('1','skipped')
        packet=self.service.packet('week','2026-11-02')
        self.assertEqual(len(self.athlete.activities()),20)
        self.assertEqual(packet['totals']['activity_count'],25)
        self.assertEqual(packet['totals']['with_note_count'],0)
        totals=packet['totals']['by_sport']['running']
        self.assertEqual((totals['distance_m'],totals['timer_duration_s']),(240000,72000))
        self.assertEqual((totals['missing_distance_count'],totals['missing_duration_count']),(1,1))
        self.assertFalse(packet['complete_week'])
        result=self.service.generate(self.request(kind='week',target='2026-11-02'))
        self.assertEqual(len(self.calls[-1]['analysis_request']['activities']),25)
        self.assertTrue(result['text'])

    def test_confirmed_plan_and_whitelisted_details_are_available_without_gps_or_fit(self):
        session=proposal()['sessions'][0]
        with self.planner.connect() as db:
            db.execute('INSERT INTO planning_weeks (week_start,sessions_json,updated,proposal_id) VALUES (?,?,?,?)',('2026-11-02',json.dumps([session]),'now','test'))
        self.calendar.link(session_key(self.planner.snapshot()['weeks'][0]['sessions'][0]),'1')
        db=open_database(self.path)
        with db:
            raw={'activityId':1,'lapDTOs':[{'lapIndex':1,'distance':1000,'duration':270,'averageHR':150,'averageSpeed':1000/270,'startLatitude':48,'ownerName':'private-name'}]}
            db.execute("INSERT INTO resources VALUES (?,?,?,NULL,'ok',NULL,?,?)",(1,'laps',json.dumps(raw),'now','now'))
            db.execute('INSERT INTO samples VALUES (?,?,?)',(1,0,json.dumps({'sumDuration':1,'directHeartRate':150,'directSpeed':3.7,'directLatitude':48})))
        db.close()
        packet=self.service.packet('activity','1')
        self.assertEqual(packet['comparison']['association'],'confirmed_by_user')
        self.assertEqual(packet['details']['laps'][0]['pace_s_per_km'],270)
        self.assertEqual(packet['details']['laps'][0]['pace_display'],'4:30/km')
        self.assertEqual(packet['details']['laps'][0]['duration_display'],'4 min 30 s')
        self.assertIn('computed_observations',packet['details'])
        self.assertEqual(packet['details']['series']['sample_count'],1)
        text=json.dumps(self.service.context('activity','1'))
        for forbidden in ('Latitude','private-name','data_blob','metrics_json','startLatitude'):self.assertNotIn(forbidden,text)

    def test_discussion_is_bound_to_analysis_and_current_evidence_across_reloads(self):
        result=self.service.generate(self.request())
        discussion=self.service.discuss(result['request_id'])
        self.assertEqual(self.service.discuss(result['request_id'])['id'],discussion['id'])
        self.athlete.save_note({'activity_id':'1','text':'Ressenti nouveau'})
        self.coach.send(discussion['id'],str(uuid.uuid4()),'Peux-tu approfondir ?')
        focused=self.calls[-1]['focused_analysis']
        self.assertTrue(focused['saved_analysis']['stale'])
        self.assertEqual(focused['current_evidence']['activity']['note']['text'],'Ressenti nouveau')

    def test_empty_future_week_and_concurrent_request_are_blocked_without_provider(self):
        with self.assertRaises(CoachError):self.service.generate(self.request(kind='week',target='2026-11-09'))
        with self.assertRaises(CoachError):self.service.generate(self.request(kind='week',target='2026-10-26'))
        self.coach.lock.acquire()
        try:
            with self.assertRaises(CoachError):self.service.generate(self.request())
        finally:self.coach.lock.release()
        self.assertEqual(self.calls,[])

    def test_week_with_only_missing_values_does_not_report_zero_distance_or_duration(self):
        db=open_database(self.path)
        with db:
            db.execute('UPDATE activities SET listing_json=?',(json.dumps({'activityType':{'typeKey':'running'},'startTimeLocal':'2026-11-03 12:00:00'}),))
        db.close()
        values=self.service.packet('week','2026-11-02')['totals']['by_sport']['running']
        self.assertIsNone(values['distance_m'])
        self.assertIsNone(values['timer_duration_s'])
        self.assertEqual(values['missing_distance_count'],1)

    def test_enriched_context_reaches_provider_and_changes_invalidate_analysis(self):
        db=open_database(self.path)
        with db:
            for name, raw in [('laps',{'activityId':1,'lapDTOs':[{'distance':1000,'duration':300,'elevationGain':12,'elevationLoss':8,'averagePower':240}]}),
                              ('hr_zones',[{'zoneNumber':2,'secsInZone':120,'zoneLowBoundary':125}]),
                              ('weather',{'temp':None,'latitude':48})]:
                db.execute("INSERT INTO resources VALUES (?,?,?,NULL,'ok',NULL,?,?)",(1,name,json.dumps(raw),'now','now'))
            for t in range(120):
                db.execute('INSERT INTO samples VALUES (?,?,?)',(1,t,json.dumps({'sumDuration':t,'directHeartRate':140+t/10,'directElevation':50,'directPower':240,'directAirTemperature':15,'directLongitude':2})))
        db.close()
        self.add_activity('2',day='2026-11-01')
        self.add_activity('3',day='2026-11-05')  # Future relative to analysed activity.
        self.add_activity('4',day='2026-11-01',distance=20000)
        self.athlete.save_note({'activity_id':'2','text':'Ressenti comparable fictif'})
        first=self.service.generate(self.request())
        packet=self.calls[-1]['analysis_request']
        self.assertEqual(packet['details']['laps'][0]['elevation_gain_m'],12)
        self.assertEqual(len(packet['details']['series']['minute_windows']['windows']),2)
        self.assertEqual(packet['details']['hr_zones']['zones'][0]['duration_s'],120)
        self.assertEqual([a['id'] for a in packet['comparable_activities']['activities']],['2'])
        self.assertIn('Ressenti comparable fictif',json.dumps(packet))
        self.assertNotIn('Longitude',json.dumps(packet))
        week=self.service.packet('week','2026-11-02')
        self.assertNotIn('minute_windows',json.dumps(week))
        self.assertIn('hr_zones',week['activity_detail_summaries']['activities'][0])
        db=open_database(self.path)
        with db:
            db.execute("UPDATE samples SET metrics_json=? WHERE activity_id=1 AND sample_index=0",(json.dumps({'sumDuration':0,'directHeartRate':140,'directElevation':500,'directPower':100}),))
        db.close()
        self.assertTrue(self.service.detail('activity','1')['analyses'][0]['stale'])
        self.assertEqual(len(self.calls),1)
