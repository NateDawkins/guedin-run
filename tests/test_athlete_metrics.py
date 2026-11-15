import unittest
from datetime import date

from athlete_metrics import validate_metrics,heart_rate_reference,cardiac_comparison
from coach_service import CoachError
import test_athlete_context as athlete_fixture
import test_analysis_service as analysis_fixture


class AthleteMetricTests(unittest.TestCase):
    def test_unknown_references_remain_unknown_and_activity_peak_never_fills_them(self):
        reference=heart_rate_reference({})
        result=cardiac_comparison({'average_hr_bpm':150,'max_hr_bpm':190},reference)
        self.assertIsNone(reference['max_hr']['bpm'])
        self.assertIsNone(result['mean_percent_declared_max_hr'])
        self.assertIsNone(result['mean_percent_declared_hr_reserve'])
        self.assertEqual(reference['zones_bpm'],[])

    def test_percentages_keep_their_distinct_bases_and_flag_exceeded_reference(self):
        profile={'max_hr':'200','resting_hr':'50','threshold_hr':'170','max_hr_source':'observed_activity'}
        result=cardiac_comparison({'average_hr_bpm':150,'max_hr_bpm':210},heart_rate_reference(profile))
        self.assertEqual(result['mean_percent_declared_max_hr'],75)
        self.assertEqual(result['mean_percent_declared_hr_reserve'],66.7)
        self.assertEqual(result['mean_percent_declared_threshold_hr'],88.2)
        self.assertTrue(result['observed_peak_exceeds_reference'])
        self.assertEqual(heart_rate_reference(profile)['max_hr']['source'],'observed_activity')

    def test_invalid_values_dates_and_cross_reference_contradictions_are_blocked(self):
        cases=[{'max_hr':'200.5'},{'max_hr':'NaN'},{'resting_hr':'200'},
               {'max_hr':'180','resting_hr':'185'},{'threshold_hr':'180','max_hr':'175'},
               {'threshold_hr':'50','resting_hr':'55'},{'max_hr_date':'2099-01-01'},
               {'max_hr_source':'invented'},{'resting_hr_source':'observed_activity'},{'zone_method':'VO2'},{'vma':'NaN'}]
        for profile in cases:
            with self.subTest(profile=profile),self.assertRaises(CoachError):validate_metrics(profile,date(2026,11,2))

    def test_partial_zones_are_supported_shared_boundaries_are_not_physiological_precision(self):
        values={'hr_z1_min':'100','hr_z1_max':'140','hr_z2_min':'140','hr_z2_max':'155','zone_method':'hr_reserve'}
        validate_metrics(values,date(2026,11,2))
        self.assertEqual(len(heart_rate_reference(values)['zones_bpm']),2)
        for bad in ({'hr_z2_min':'140'},{'hr_z2_min':'160','hr_z2_max':'150'},values|{'hr_z2_min':'135'}):
            with self.assertRaises(CoachError):validate_metrics(bad,date(2026,11,2))

    def test_persistence_context_and_clearing_references_preserve_existing_profile(self):
        f=athlete_fixture.AthleteContextTests();f.setUp();self.addCleanup(f.doCleanups)
        original=f.store.state()
        values={'max_hr':'195','max_hr_source':'garmin_estimate','max_hr_date':'2026-11-01',
                'resting_hr':'50','threshold_hr':'170','threshold_hr_source':'measured_test',
                'zone_method':'threshold_hr','hr_z2_min':'135','hr_z2_max':'150','hr_sensor':'chest_strap',
                'easy_pace':'5:45–6:15/km','vma':'15.5','reference_date':'2026-10-18','reference_context':'Route, plat'}
        saved=f.store.save_athlete({'section':'profile','revision':original['revision'],'values':values})
        self.assertEqual(saved['profile']['frequency'],original['profile']['frequency'])
        snapshot=f.store.snapshot()
        self.assertEqual(snapshot['heart_rate_reference']['max_hr']['bpm'],195)
        self.assertEqual(snapshot['heart_rate_reference']['max_hr']['source'],'garmin_estimate')
        self.assertEqual(snapshot['profile']['easy_pace'],'5:45–6:15/km')
        with self.assertRaises(CoachError):f.store.save_athlete({'section':'profile','revision':saved['revision'],'values':{'resting_hr':'210'}})
        self.assertEqual(f.store.state()['revision'],saved['revision'])
        f.store.save_athlete({'section':'profile','revision':saved['revision'],'values':{'max_hr':''}})
        self.assertIsNone(f.store.snapshot()['heart_rate_reference']['max_hr']['bpm'])

    def test_analysis_gets_declared_cardio_references_and_computed_ratios(self):
        f=analysis_fixture.AnalysisTests();f.setUp();self.addCleanup(f.doCleanups)
        current=f.athlete.state()
        f.athlete.save_athlete({'section':'profile','revision':current['revision'],'values':{'max_hr':'200','resting_hr':'50','threshold_hr':'170','max_hr_source':'garmin_estimate'}})
        f.service.generate(f.request())
        context=f.calls[-1]
        self.assertEqual(context['heart_rate_reference']['max_hr']['bpm'],200)
        self.assertEqual(context['analysis_request']['cardiac_comparison']['mean_percent_declared_max_hr'],75)
        self.assertEqual(context['analysis_request']['cardiac_comparison']['mean_percent_declared_hr_reserve'],66.7)
        self.assertEqual(context['profile']['threshold_hr'],'170')
