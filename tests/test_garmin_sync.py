import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from coach_service import CoachError
from garmin_sync import GarminSync
from garmin_workouts import GarminWorkouts
from planning_service import PlanningService


class GarminSyncTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        root=Path(self.tmp.name)
        self.workouts=GarminWorkouts(root/'integration.sqlite3',PlanningService(root/'plan.sqlite3',lambda:{},clock=lambda:date(2026,11,1)))
        self.sync=GarminSync(self.workouts,root/'activities.sqlite3',client_factory=lambda:object())

    def test_import_is_bounded_progress_persisted_and_errors_do_not_erase_success(self):
        progress={'state':'running','processed':0,'errors':0,'limit':10}
        self.workouts.lock.acquire()
        with patch('garmin_sync.activity_list',return_value=[{'activityId':1},{'activityId':2}]) as listing,patch('garmin_sync.import_activity',side_effect=[{'errors':0},{'errors':1}]) as importer:
            self.sync.run(progress)
        self.assertEqual(listing.call_args.args[1],10)
        self.assertEqual(importer.call_count,2)
        self.assertEqual(self.sync.state()['state'],'partial')
        self.assertEqual(self.sync.state()['processed'],2)
        self.assertFalse(self.workouts.lock.locked())
        self.assertTrue(self.sync.state()['finished_at'])

    def test_same_lock_prevents_overlapping_import_and_workout_transfer(self):
        self.workouts.lock.acquire()
        try:
            with self.assertRaises(CoachError):self.sync.start()
        finally:self.workouts.lock.release()

    def test_restart_reports_interruption_and_does_not_restart_network_automatically(self):
        self.sync.save({'state':'running','processed':1})
        restarted=GarminSync(self.workouts,self.sync.activities_file,client_factory=lambda:self.fail('No automatic network'))
        self.assertEqual(restarted.state()['state'],'interrupted')
        self.assertEqual(restarted.state()['processed'],1)

    def test_error_sanitization_and_lock_release(self):
        def failure():raise TimeoutError('private tokens and URL')
        self.sync.client_factory=failure
        self.workouts.lock.acquire()
        self.sync.run({'state':'running','processed':0,'errors':0,'limit':10})
        self.assertNotIn('tokens',str(self.sync.state()))
        self.assertEqual(self.sync.state()['state'],'error')
        self.assertFalse(self.workouts.lock.locked())
