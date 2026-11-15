import json
import sqlite3
import tempfile
import unittest
from datetime import date
from pathlib import Path

from activity_calendar import ActivityCalendar
from athlete_context import AthleteContext
from coach_service import CoachError
from garmin_workouts import session_key
from planning_service import PlanningService
from test_planning_service import proposal


class ActivityCalendarTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        root=Path(self.tmp.name)
        activities=root/'activities.sqlite3'
        with sqlite3.connect(activities) as db:
            db.executescript('CREATE TABLE activities (activity_id INTEGER, listing_json TEXT, updated_at TEXT); CREATE TABLE resources (activity_id INTEGER,name TEXT,data_json TEXT,status TEXT,succeeded_at TEXT);')
            for i in range(1,26):
                db.execute('INSERT INTO activities VALUES (?,?,?)',(i,json.dumps({'startTimeLocal':f'2026-11-03 12:{i:02}:00','activityType':{'typeKey':'running'},'duration':3000,'distance':10000,'startLatitude':48,'ownerFullName':'private'}),'2026-11-03'))
        db.close()
        self.athlete=AthleteContext(root/'athlete.sqlite3',root/'missing.json',activities)
        self.planner=PlanningService(root/'planning.sqlite3',self.athlete.snapshot,clock=lambda:date(2026,11,3))
        self.s=proposal()['sessions'][0]
        with self.planner.connect() as db:
            db.execute('INSERT INTO planning_weeks (week_start,sessions_json,updated,proposal_id) VALUES (?,?,?,?)',('2026-11-02',json.dumps([self.s]),'2026-11-03','test'))
        self.key=session_key(self.planner.snapshot()['weeks'][0]['sessions'][0])
        self.calendar=ActivityCalendar(root/'integration.sqlite3',self.planner,self.athlete)

    def test_real_results_are_visible_without_plan_or_automatic_association(self):
        state=self.calendar.state()
        self.assertEqual(len(state['activities']),25)
        self.assertEqual(len(self.athlete.snapshot()['activities']),20)
        self.assertEqual(state['links'],[])
        self.assertNotIn('private',json.dumps(state))
        with self.planner.connect() as db:db.execute('DELETE FROM planning_weeks')
        self.assertEqual(len(self.calendar.state()['activities']),25)

    def test_explicit_link_is_unique_persistent_reversible_and_keeps_original_intention(self):
        state=self.calendar.link(self.key,'1')
        self.assertEqual(state['links'][0]['session']['title'],self.s['title'])
        self.calendar.link(self.key,'1')
        with self.assertRaises(CoachError):self.calendar.link(self.key,'2')
        with self.planner.connect() as db:db.execute('DELETE FROM planning_weeks')
        restarted=ActivityCalendar(self.calendar.database,self.planner,self.athlete)
        self.assertEqual(restarted.state()['links'][0]['session_key'],self.key)
        self.assertEqual(restarted.unlink('1')['links'],[])
        self.assertEqual(len(self.calendar.state()['activities']),25)

    def test_wrong_activity_or_plan_is_rejected(self):
        with self.assertRaises(CoachError):self.calendar.link('bad','1')
        with self.assertRaises(CoachError):self.calendar.link(self.key,'999')
        self.s['sport']='cycling'
        with self.planner.connect() as db:db.execute('UPDATE planning_weeks SET sessions_json=?',(json.dumps([self.s]),))
        s=self.planner.snapshot()['weeks'][0]['sessions'][0]
        with self.assertRaises(CoachError):self.calendar.link(session_key(s),'1')

    def test_previous_week_results_and_links_survive_the_monday_rollover(self):
        self.planner.clock=lambda:date(2026,11,9)
        self.assertEqual(self.planner.previous_week()['week_start'],'2026-11-02')
        self.assertEqual(len(self.calendar.state()['activities']),25)
        self.assertEqual(self.calendar.link(self.key,'1')['links'][0]['activity_id'],'1')

    def test_calendar_activity_outside_last_twenty_can_still_receive_a_note(self):
        self.assertNotIn('1',[a['id'] for a in self.athlete.activities()])
        self.athlete.save_note({'activity_id':'1','text':'Contexte de cette séance ancienne.'})
        activity=next(a for a in self.calendar.state()['activities'] if a['id']=='1')
        self.assertEqual(activity['note']['text'],'Contexte de cette séance ancienne.')


if __name__=='__main__':unittest.main()
