import copy
import json
import unittest
import uuid
from contextlib import closing
from datetime import date,timedelta
from unittest.mock import patch

from coach_service import CoachError
from garmin_import import open_database
from garmin_sync import GarminSync,activities_in_range
from garmin_workouts import GarminWorkouts
from planning_service import proposal_tool_for
from training_history import history_summary,coverage
from test_planning_service import proposal
import test_analysis_service as analysis_fixture


class RangeClient:
    garmin_connect_activities='/activities'
    def __init__(self,count=25):
        self.rows=[{'activityId':100+i,'startTimeLocal':'2026-11-01 12:00:00','activityType':{'typeKey':'running'},'distance':1000,'duration':400} for i in range(count)]
        self.pages=[];self.summaries=[]
    def connectapi(self,url,params):
        self.pages.append(copy.deepcopy(params));offset=int(params['start']);return self.rows[offset:offset+20]
    def get_activity(self,aid):
        self.summaries.append(aid);row=next(row for row in self.rows if row['activityId']==int(aid))
        return {'activityId':int(aid),'activityTypeDTO':row['activityType'],'summaryDTO':row}


class HistoryFollowupTests(unittest.TestCase):
    def setUp(self):
        self.f=analysis_fixture.AnalysisTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.workouts=GarminWorkouts(self.f.root/'integration.sqlite3',self.f.planner)
        self.client=RangeClient()
        self.sync=GarminSync(self.workouts,self.f.path,lambda:self.client,clock=lambda:date(2026,11,4))
    def run_range(self):
        self.workouts.lock.acquire()
        self.sync.run({'state':'running','processed':0,'errors':0,'limit':1000,'mode':'range','start':'2026-11-01','end':'2026-11-01'})
        return self.sync.state()

    def test_pagination_reaches_empty_page_beyond_twenty_and_rejects_repeats_or_cap(self):
        rows=list(activities_in_range(self.client,'2026-11-01','2026-11-01'))
        self.assertEqual(len(rows),25);self.assertEqual([p['start'] for p in self.client.pages],['0','20','40'])
        self.assertEqual(self.client.pages[0]['startDate'],'2026-11-01')
        with self.assertRaises(CoachError):list(activities_in_range(self.client,'2026-11-01','2026-11-01',maximum=20))
        self.client.connectapi=lambda url,params:self.client.rows[:20]
        with self.assertRaises(ValueError):list(activities_in_range(self.client,'2026-11-01','2026-11-01'))

    def test_range_import_fetches_only_summaries_and_persists_verified_window_without_duplicates(self):
        state=self.run_range();self.assertEqual(state['state'],'completed');self.assertEqual(state['processed'],25)
        self.assertFalse(self.workouts.lock.locked())
        with closing(open_database(self.f.path)) as db, db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM resources WHERE name!='summary'").fetchone()[0],0)
            self.assertEqual(json.loads(db.execute('SELECT data FROM activity_import_windows').fetchone()[0])['activity_count'],25)
        self.run_range()
        history=history_summary(self.f.athlete,date(2026,11,4))
        week=next(w for w in history['weeks'] if w['week_start']=='2026-10-26')
        self.assertEqual(week['activity_count'],25)
        self.assertFalse(week['coverage']['listing_verified']) # only Sunday was checked

    def test_failed_summary_keeps_listing_coverage_distinct_from_complete_summary_coverage(self):
        self.client.get_activity=lambda aid:(_ for _ in ()).throw(TimeoutError('secret'))
        state=self.run_range();self.assertEqual(state['state'],'partial')
        with closing(open_database(self.f.path)) as db:window=json.loads(db.execute('SELECT data FROM activity_import_windows').fetchone()[0])
        self.assertTrue(window['listing_complete']);self.assertFalse(window['summary_complete'])
        self.assertNotIn('secret',json.dumps(state))

    def test_range_rejects_future_dates_long_periods_and_bad_mode_before_network(self):
        for data in ({'mode':'range','start':'2026-11-01','end':'2099-01-01'},
                     {'mode':'range','start':'2026-01-01','end':'2026-11-01'},
                     {'mode':'range','start':'bad','end':'2026-11-01'},{'mode':'anything'}):
            with self.subTest(data=data),self.assertRaises(CoachError):self.sync.start(data)
        self.assertEqual(self.client.pages,[])

    def test_summary_distinguishes_unknown_empty_partial_and_other_sports(self):
        self.f.add_activity('2',day='2026-10-27',distance=None,duration=None)
        self.f.athlete.save_note({'activity_id':'2','text':'Sortie sans chiffres.'})
        with closing(open_database(self.f.path)) as db, db:
            row=json.loads(db.execute('SELECT listing_json FROM activities WHERE activity_id=1').fetchone()[0]);row['activityType']={'typeKey':'cycling'}
            db.execute('UPDATE activities SET listing_json=? WHERE activity_id=1',(json.dumps(row),))
        history=history_summary(self.f.athlete,date(2026,11,4))
        self.assertEqual(history['activity_count'],2)
        self.assertEqual(history['weeks'][-1]['by_sport']['cycling']['count'],1)
        previous=history['weeks'][-2]
        self.assertEqual(previous['with_note_count'],1);self.assertIsNone(previous['by_sport']['running']['distance_m'])
        self.assertFalse(previous['coverage']['listing_verified'])
        self.assertIsNone(history['comparison']['running_distance_change_m'])
        for private in ('private-name','Latitude','ownerFullName'):self.assertNotIn(private,json.dumps(history))

    def test_coverage_can_be_combined_and_only_verified_finished_weeks_get_a_volume_comparison(self):
        self.f.add_activity('2',day='2026-10-27',distance=20000)
        self.f.add_activity('3',day='2026-10-20',distance=10000)
        windows=[{'start':'2026-10-19','end':'2026-11-04','checked_at':'2026-11-04T10:00:00Z','listing_complete':True,'summary_complete':True}]
        with closing(open_database(self.f.path)) as db, db:
            db.execute('CREATE TABLE activity_import_windows (id TEXT PRIMARY KEY,data TEXT NOT NULL)')
            db.execute('INSERT INTO activity_import_windows VALUES (?,?)',('test',json.dumps(windows[0])))
        history=history_summary(self.f.athlete,date(2026,11,4))
        self.assertEqual(history['comparison']['running_distance_change_m'],10000)
        self.assertEqual(history['comparison']['running_distance_change_percent'],100)
        self.assertTrue(history['weeks'][-1]['provisional'])
        split=[{**windows[0],'end':'2026-10-22'},{**windows[0],'start':'2026-10-23'}]
        self.assertTrue(coverage(split,date(2026,10,19),date(2026,10,25))['summaries_verified'])

    def test_prepare_is_idempotent_without_analysis_or_llm_and_receives_all_week_activities(self):
        for aid in range(2,27):self.f.add_activity(str(aid),day='2026-10-27')
        data={'week':'2026-10-26','mode':'next'}
        initial=self.f.planner.snapshot()
        prepared=self.f.service.prepare_week(data)
        self.assertEqual(self.f.service.prepare_week(data)['id'],prepared['id'])
        self.assertEqual(self.f.calls,[]);self.assertEqual(self.f.planner.snapshot(),initial)
        self.f.coach.send(prepared['id'],str(uuid.uuid4()),prepared['draft']+'Je suis disponible mardi et samedi.')
        context=self.f.calls[-1]
        self.assertEqual(context['focused_analysis']['current_evidence']['totals']['activity_count'],25)
        self.assertEqual(context['planning_request']['target_week_start'],'2026-11-02')
        self.assertIn('training_history',context)
        self.assertEqual(proposal_tool_for(context)['parameters']['properties']['week_start']['enum'],['2026-11-02'])
        self.assertEqual(self.f.service.discussion_info(prepared['id'])['kind'],'planning_transition')

    def test_preparation_produces_pending_proposal_then_existing_acceptance_updates_only_target_week(self):
        data=self.f.service.prepare_week({'week':'2026-11-02','mode':'next'})
        candidate=proposal('2026-11-10');candidate['week_start']='2026-11-09'
        self.f.coach.provider=lambda *args:{'text':'Programme à examiner.','proposal':candidate,'model':'test','usage':{}}
        turn=self.f.coach.send(data['id'],str(uuid.uuid4()),'Prépare la semaine cible, je suis disponible mardi.')
        self.assertIsNotNone(turn['proposal_id'])
        self.assertFalse(self.f.planner.snapshot()['weeks'][1]['accepted'])
        self.f.planner.decide(turn['proposal_id'],'accept')
        self.assertTrue(self.f.planner.snapshot()['weeks'][1]['accepted'])
        self.assertFalse(self.f.planner.snapshot()['weeks'][0]['accepted'])

    def test_expired_or_wrong_target_cannot_generate_or_accept_a_program_for_another_week(self):
        prepared=self.f.service.prepare_week({'week':'2026-10-26','mode':'next'})
        wrong=proposal('2026-11-10');wrong['week_start']='2026-11-09'
        with self.assertRaises(CoachError):self.f.planner.validate(wrong,{'target_week_start':'2026-11-02'})
        with patch.object(self.f.planner,'clock',return_value=date(2026,11,16)):
            with self.assertRaises(CoachError):self.f.coach.send(prepared['id'],str(uuid.uuid4()),'Prépare mon programme.')
        self.assertEqual(self.f.calls,[])
        with self.assertRaises(CoachError):self.f.service.prepare_week({'week':'2026-10-12','mode':'next'})
