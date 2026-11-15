import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from garminconnect import GarminConnectNotFoundError, GarminConnectTooManyRequestsError

from garmin_import import activity_list, export_activity, import_activity, open_database


class ImportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db = open_database(Path(self.temp.name) / 'test.sqlite3')
        self.addCleanup(self.db.close)

    def resources(self, client, activity_id):
        return {
            'summary': lambda: {'activityId': activity_id},
            'details': lambda: {
                'metricDescriptors': [
                    {'key': 'directHeartRate', 'metricsIndex': 1},
                    {'key': 'sumDuration', 'metricsIndex': 0},
                ],
                'activityDetailMetrics': [{'metrics': [0, 120]}, {'metrics': [1, None]}],
            },
        }

    def test_reimport_no_duplicates_and_no_refetch(self):
        with patch('garmin_import.fetch_resources', side_effect=self.resources):
            import_activity(self.db, None, {'activityId': 1})
            result = import_activity(self.db, None, {'activityId': 1})
        self.assertEqual(result['cached'], 2)
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM activities').fetchone()[0], 1)
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM samples').fetchone()[0], 2)
        sample = json.loads(self.db.execute('SELECT metrics_json FROM samples WHERE sample_index=1').fetchone()[0])
        self.assertIsNone(sample['directHeartRate'])

    def test_failed_refresh_preserves_data_and_retries_next_run(self):
        with patch('garmin_import.fetch_resources', side_effect=self.resources):
            import_activity(self.db, None, {'activityId': 1})
        failing = {'details': Mock(side_effect=ValueError('private error'))}
        with patch('garmin_import.fetch_resources', return_value=failing):
            result = import_activity(self.db, None, {'activityId': 1}, refresh=True)
        self.assertEqual(result['errors'], 1)
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM samples').fetchone()[0], 2)
        row = self.db.execute("SELECT data_json,status FROM resources WHERE name='details'").fetchone()
        self.assertIsNotNone(row[0])
        self.assertEqual(row[1], 'error')
        with patch('garmin_import.fetch_resources', side_effect=self.resources):
            self.assertEqual(import_activity(self.db, None, {'activityId': 1})['downloaded'], 1)

    def test_recent_summary_can_refresh_without_downloading_cached_series_again(self):
        with patch('garmin_import.fetch_resources', side_effect=self.resources):
            import_activity(self.db, None, {'activityId': 1})
        summary=Mock(return_value={'activityId':1,'summaryDTO':{'distance':1234}})
        details=Mock(side_effect=AssertionError('Cached series must not be downloaded'))
        with patch('garmin_import.fetch_resources', return_value={'summary':summary,'details':details}):
            result=import_activity(self.db,None,{'activityId':1},refresh_resources=('summary',))
        self.assertEqual(result['downloaded'],1)
        self.assertEqual(result['cached'],1)
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM samples').fetchone()[0],2)

    def test_recent_summary_can_refresh_without_downloading_cached_series_again(self):
        with patch('garmin_import.fetch_resources', side_effect=self.resources):
            import_activity(self.db, None, {'activityId': 1})
        summary=Mock(return_value={'activityId':1,'summaryDTO':{'distance':1234}})
        details=Mock(side_effect=AssertionError('Cached series must not be downloaded'))
        with patch('garmin_import.fetch_resources', return_value={'summary':summary,'details':details}):
            result=import_activity(self.db,None,{'activityId':1},refresh_resources=('summary',))
        self.assertEqual(result['downloaded'],1)
        self.assertEqual(result['cached'],1)
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM samples').fetchone()[0],2)

    def test_successful_refresh_replaces_samples(self):
        with patch('garmin_import.fetch_resources', side_effect=self.resources):
            import_activity(self.db, None, {'activityId': 1})
        with patch('garmin_import.fetch_resources', return_value={'details': lambda: {
                'metricDescriptors': [{'key': 'sumDuration', 'metricsIndex': 0}],
                'activityDetailMetrics': [{'metrics': [9]}]}}):
            import_activity(self.db, None, {'activityId': 1}, refresh=True)
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM samples').fetchone()[0], 1)

    def test_not_found_is_distinct_from_transient_error(self):
        with patch('garmin_import.fetch_resources', return_value={
                'weather': Mock(side_effect=GarminConnectNotFoundError('absent'))}):
            result = import_activity(self.db, None, {'activityId': 1})
        self.assertEqual(result['unavailable'], 1)
        self.assertEqual(result['errors'], 0)

    def test_rate_limit_stops_and_keeps_committed_resources(self):
        with patch('garmin_import.fetch_resources', return_value={
                'summary': lambda: {'activityId': 1},
                'details': Mock(side_effect=GarminConnectTooManyRequestsError('stop'))}):
            with self.assertRaises(GarminConnectTooManyRequestsError):
                import_activity(self.db, None, {'activityId': 1})
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM resources').fetchone()[0], 1)

    def test_pagination(self):
        client = Mock()
        client.get_activities.side_effect = [[{'activityId': n} for n in range(20)], [{'activityId': 20}]]
        self.assertEqual(len(list(activity_list(client, 21))), 21)
        self.assertEqual(client.get_activities.call_args_list[1].args, (20, 1))

    def test_export_preserves_channel_names_missing_values_and_status(self):
        with patch('garmin_import.fetch_resources', side_effect=self.resources):
            import_activity(self.db, None, {'activityId': 1})
        path = export_activity(self.db, 1, Path(self.temp.name) / 'exports')
        doc = json.loads(path.read_text(encoding='utf-8'))
        self.assertEqual(doc['samples'][0]['sumDuration'], 0)
        self.assertIsNone(doc['samples'][1]['directHeartRate'])
        self.assertEqual(doc['resources']['details']['status'], 'ok')


if __name__ == '__main__':
    unittest.main()
