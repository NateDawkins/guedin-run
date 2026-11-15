import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from athlete_context import AthleteContext
from coach_service import CoachError


class AthleteContextTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.profile = self.root/'profile.json'
        self.profile.write_text(json.dumps({'running': {'sessions_per_week_range': [3,4]},
            'goals': [{'priority':'primary','event_name':'Course','distance_m':10000,'date':'2026-11-14'}],
            'health_context': {'secret':'private-health'}, 'location':'precise-address'}))
        self.activities = self.root/'activities.sqlite3'
        with sqlite3.connect(self.activities) as db:
            db.executescript('CREATE TABLE activities (activity_id INTEGER,listing_json TEXT,updated_at TEXT); CREATE TABLE resources (activity_id INTEGER,name TEXT,data_json TEXT,status TEXT,succeeded_at TEXT);')
            db.execute('INSERT INTO activities VALUES (?,?,?)',(1,json.dumps({'activityType':{'typeKey':'running'},'startTimeLocal':'2026-10-30 12:00:00','distance':8000,'duration':2400,'elapsedDuration':2500,'startLatitude':48.0,'ownerFullName':'private-name'}),'2026-10-31'))
        db.close()
        self.store = AthleteContext(self.root/'athlete.sqlite3',self.profile,self.activities)

    def test_snapshot_excludes_private_sections_and_preserves_missing_values(self):
        snapshot=self.store.snapshot()
        self.assertNotIn('private-health',json.dumps(snapshot))
        self.assertNotIn('private-name',json.dumps(snapshot))
        self.assertNotIn('Latitude',json.dumps(snapshot))
        self.assertNotIn('precise-address',json.dumps(snapshot))
        activity=snapshot['activities'][0]
        self.assertEqual(activity['distance_m'],8000)
        self.assertEqual(activity['duration_s'],2400)
        self.assertEqual(activity['elapsed_duration_s'],2500)
        self.assertIsNone(activity['moving_duration_s'])
        self.assertIsNone(activity['average_hr_bpm'])

    def test_expiration_correction_and_removal(self):
        self.store.save_memory({'text':'Expired','scope':'temporary','until_date':'2000-01-01'})
        state=self.store.save_memory({'text':'Durable','scope':'durable'})
        memory=next(m for m in state['memories'] if m['text']=='Durable')
        self.assertEqual([m['text'] for m in self.store.snapshot()['memories']],['Durable'])
        self.store.save_memory({'id':memory['id'],'text':'Corrected','scope':'durable'})
        self.assertEqual(self.store.snapshot()['memories'][0]['text'],'Corrected')
        self.store.remove_memory(memory['id'])
        self.assertEqual(self.store.snapshot()['memories'],[])
        self.assertEqual(len(self.store.state()['memories']),1)
        with self.assertRaises(CoachError):
            self.store.save_memory({'text':'Temporary without date','scope':'temporary'})

    def test_profile_revision_and_validation(self):
        before=self.store.state()
        after=self.store.save_athlete({'section':'profile','revision':before['revision'],'values':{'volume':'35'}})
        self.assertEqual(after['profile']['volume'],'35')
        with self.assertRaises(CoachError):
            self.store.save_athlete({'section':'profile','revision':before['revision'],'values':{'volume':'40'}})
        with self.assertRaises(CoachError):
            self.store.save_athlete({'section':'profile','revision':after['revision'],'values':{'volume':'NaN'}})
        with self.assertRaises(CoachError):
            self.store.save_athlete({'section':'profile','revision':after['revision'],'values':{'health_context':'secret'}})
        restarted=AthleteContext(self.root/'athlete.sqlite3',self.profile,self.activities)
        self.assertEqual(restarted.state()['profile']['volume'],'35')

    def test_activity_note_is_dated_and_tied_to_real_id(self):
        self.store.save_note({'activity_id':'1','text':'Ressenti de test'})
        note=self.store.snapshot()['activities'][0]['note']
        self.assertEqual(note['text'],'Ressenti de test')
        self.assertTrue(note['updated'])
        with self.assertRaises(CoachError):
            self.store.save_note({'activity_id':'wrong','text':'No'})


if __name__=='__main__':
    unittest.main()
