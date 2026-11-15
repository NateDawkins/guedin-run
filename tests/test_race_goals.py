import copy
import json
import sqlite3
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from datetime import date
from pathlib import Path
from unittest.mock import patch

from app_server import LocalAppServer, handler_class
from athlete_context import AthleteContext
from coach_service import CoachError, CoachService
from planning_service import fingerprint


class RaceGoalTests(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory();self.addCleanup(folder.cleanup)
        self.root=Path(folder.name)
        self.clock=patch('athlete_context.today',return_value=date(2026,11,9));self.clock.start();self.addCleanup(self.clock.stop)
        self.store=AthleteContext(self.root/'athlete.sqlite3',self.root/'profile.json',self.root/'activities.sqlite3')

    def change(self,action='save',**data):
        return self.store.save_goal({'action':action,'revision':self.store.state()['revision'],**data})

    def add(self,name='Backyard',**values):
        before={g['id'] for g in self.store.state()['goals']}
        result=self.change(values={'name':name,'month':'2027-06','format':'backyard','priority':'A','target':'Tenir 12 boucles',**values})
        return next(g for g in result['goals'] if g['id'] not in before)

    def test_existing_goal_migrates_once_without_losing_metrics_or_identity(self):
        old={'profile':{'volume':'35'},'goal':{'name':'Course historique','date':'2026-11-14','distance':'10','elevation':'75','terrain':'Route','time':'43:00–44:00'},'revision':7,'source':'Test','updated':'old'}
        with self.store.connect() as db:db.execute('UPDATE athlete SET data=? WHERE id=1',(json.dumps(old),))
        migrated=AthleteContext(self.store.database,self.root/'missing.json',self.store.activities_file)
        first=migrated.state()
        self.assertEqual(len(first['goals']),1)
        self.assertEqual(first['revision'],8)
        for key,value in old['goal'].items():self.assertEqual(first['goal'][key],value)
        again=AthleteContext(self.store.database,self.root/'missing.json',self.store.activities_file).state()
        self.assertEqual(first['goals'],again['goals'])
        self.assertEqual(first['revision'],again['revision'])
        self.assertEqual(again['profile'],old['profile'])

    def test_multiple_formats_partial_dates_and_targets_reach_every_chat(self):
        backyard=self.add()
        half=self.add('Semi',month='',date='2027-09-19',format='road',priority='B',distance='21,1',time='1 h 40',target='')
        context=self.store.snapshot()
        self.assertEqual([g['name'] for g in context['goals']],['Backyard','Semi'])
        self.assertEqual(context['goal']['id'],backyard['id'])
        self.assertEqual(context['goals'][0]['date'],'')
        self.assertEqual(context['goals'][0]['date_precision'],'month')
        self.assertEqual(context['goals'][1]['distance'],'21.1')
        coach=CoachService(self.root/'coach.sqlite3',context_provider=self.store.snapshot)
        self.assertEqual(coach.context()['goals'],context['goals'])
        self.assertEqual(context['goal_focus']['mode'],'automatic')
        self.assertNotEqual(backyard['id'],half['id'])

    def test_focus_archive_restore_and_automatic_chronology_survive_restart(self):
        first=self.add();second=self.add('Semi',month='2027-09',format='road',priority='A')
        self.change('focus',id=second['id'])
        self.assertEqual(self.store.state()['goal']['id'],second['id'])
        self.assertEqual(self.store.state()['goal_focus']['mode'],'manual')
        self.change('archive',id=second['id'])
        self.assertEqual([g['id'] for g in self.store.snapshot()['goals']],[first['id']])
        self.assertEqual(self.store.state()['goal']['id'],first['id'])
        self.change('restore',id=second['id']);self.change('focus',id=None)
        restarted=AthleteContext(self.store.database,self.root/'missing.json',self.store.activities_file)
        self.assertEqual(restarted.state()['goal']['id'],first['id'])
        self.assertEqual(len(restarted.snapshot()['goals']),2)

    def test_month_stays_upcoming_through_its_last_day_and_past_focus_expires(self):
        first=self.add();second=self.add('Semi',month='2027-09')
        self.change('focus',id=first['id'])
        with patch('athlete_context.today',return_value=date(2027,6,30)):
            self.assertEqual(self.store.state()['goal']['id'],first['id'])
        with patch('athlete_context.today',return_value=date(2027,7,1)):
            self.assertEqual(self.store.state()['goal']['id'],second['id'])
            self.assertEqual(self.store.state()['goal_focus']['mode'],'automatic')
            with self.assertRaises(CoachError):self.change('focus',id=first['id'])

    def test_conflicting_edits_unknown_ids_and_bad_inputs_never_erase_goals(self):
        first=self.add();original=self.store.state()
        self.change(values={'name':'Another','date':'2027-10-10'})
        with self.assertRaises(CoachError) as conflict:self.store.save_goal({'action':'archive','id':first['id'],'revision':original['revision']})
        self.assertEqual(conflict.exception.status,409)
        for values in [{'date':'2027-02-30'}, {'date':'2027-06-10','month':'2027-06'}, {'month':'2027-13'}, {'month':'2027-6'}, {'distance':'NaN'}, {'distance':'Infinity'}, {'priority':'primary'}, {'format':'unknown'}, {'notes':'x'*501}, {'name':''}, {'private_data':'secret'}, {'date':False}]:
            with self.subTest(values=values),self.assertRaises(CoachError):self.change(id=first['id'],values=values)
        with self.assertRaises(CoachError):self.change('archive',id='missing')
        with self.assertRaises(CoachError):self.change('save',id=False,values={'name':'Invalid'})
        self.assertEqual(len(self.store.state()['goals']),2)
        self.assertEqual(self.store.state()['goals'][0],first)

    def test_legacy_goal_edits_preserve_other_objectives_and_profile(self):
        first=self.add();self.add('Semi',month='2027-09')
        profile=copy.deepcopy(self.store.state()['profile'])
        result=self.store.save_athlete({'section':'goal','values':{'name':'New title','date':'2027-06-20'},'revision':self.store.state()['revision']})
        self.assertEqual(len(result['goals']),2)
        self.assertEqual(result['goal']['id'],first['id'])
        self.assertEqual(result['goal']['name'],'New title')
        self.assertEqual(result['goal']['month'],'')
        self.assertEqual(result['profile'],profile)

    def test_secondary_goal_change_invalidates_context_even_if_focus_does_not_change(self):
        first=self.add();second=self.add('Semi',month='2027-09')
        old=self.store.snapshot();self.change(id=second['id'],values={'target':'Finish comfortably'})
        new=self.store.snapshot()
        self.assertEqual(old['goal'],new['goal'])
        self.assertEqual(new['goal']['id'],first['id'])
        self.assertNotEqual(fingerprint(old),fingerprint(new))

    def test_goal_api_is_origin_protected_persistent_and_conflict_checked(self):
        coach=CoachService(self.root/'coach.sqlite3',context_provider=self.store.snapshot)
        server=LocalAppServer(('127.0.0.1',0),handler_class(coach,self.store))
        threading.Thread(target=server.serve_forever,daemon=True).start()
        base=f'http://127.0.0.1:{server.server_port}'
        def post(body,origin=base):
            req=urllib.request.Request(base+'/api/goals',data=json.dumps(body).encode(),headers={'Content-Type':'application/json','Origin':origin})
            with urllib.request.urlopen(req) as response:return json.load(response)
        body={'action':'save','revision':self.store.state()['revision'],'values':{'name':'API race','month':'2027-06','format':'backyard'}}
        try:
            with self.assertRaises(urllib.error.HTTPError) as blocked:post(body,'https://example.invalid')
            self.assertEqual(blocked.exception.code,403)
            result=post(body)
            self.assertEqual(result['goals'][0]['name'],'API race')
            with self.assertRaises(urllib.error.HTTPError) as conflict:post(body)
            self.assertEqual(conflict.exception.code,409)
            self.assertEqual(len(self.store.state()['goals']),1)
        finally:server.shutdown();server.server_close()
