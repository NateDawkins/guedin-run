import json
import unittest

from activity_analysis_windows import minute_windows, environmental_context, MAX_WINDOWS


class WindowTests(unittest.TestCase):
    def test_exact_boundaries_and_partial_minute(self):
        rows = [{'sumDuration': t, 'directHeartRate': 100+t, 'directSpeed': 0 if t < 30 else 4,
                 'directElevation': 50+t/10, 'directAirTemperature': -2,
                 'directLatitude': 48, 'ownerName': 'SECRET'} for t in range(61)]
        result = minute_windows(rows)
        a, b = result['windows']
        self.assertEqual((a['sample_count'], b['sample_count']), (60, 1))
        self.assertEqual(a['hr_bpm']['median'], 129.5)
        self.assertEqual(a['hr_bpm']['first_15s_median'], 107)
        self.assertEqual(a['hr_bpm']['last_15s_median'], 152)
        self.assertEqual(a['speed_mps']['median'], 2)
        self.assertEqual(a['sensor_temperature_c']['median'], -2)
        self.assertEqual(b['first_observed_s'], 60)
        self.assertEqual(result['positive_step_s']['median'], 1)
        self.assertNotIn('SECRET', json.dumps(result))
        self.assertNotIn('Latitude', json.dumps(result))

    def test_missing_channels_gaps_bad_times_and_no_interpolation(self):
        rows = [{'sumDuration': t, 'directHeartRate': hr} for t, hr in
                [(None,150),(-1,150),(0,0),(0,130),(5,None),(4,150),(125,160)]]
        result = minute_windows(rows)
        self.assertEqual(result['rejected_time_samples'], 4)
        self.assertEqual([w['start_s'] for w in result['windows']], [0,120])
        self.assertNotIn('hr_bpm', result['windows'][0])
        self.assertEqual(result['positive_step_s']['gaps_over_5s'], 1)
        self.assertEqual(result['windows'][1]['hr_bpm']['median'],160)
        self.assertIsNone(result['windows'][1]['hr_bpm']['last_15s_median'])

    def test_limit_and_nonfinite_values(self):
        result = minute_windows([{'sumDuration':0,'directHeartRate':float('nan')},
                                 {'sumDuration':60*MAX_WINDOWS,'directPower':100}])
        self.assertEqual(result['omitted_samples_after_limit'],1)
        self.assertNotIn('hr_bpm',result['windows'][0])
        json.dumps(result,allow_nan=False)

    def test_zones_preserve_activity_boundaries_and_unknowns(self):
        result = environmental_context('hr_zones',[
            {'zoneNumber':1,'secsInZone':12.5,'zoneLowBoundary':103,'private':'SECRET'},
            {'zoneNumber':2,'secsInZone':0}, {'zoneNumber':3,'secsInZone':None},
            {'zoneNumber':4,'secsInZone':-1}])
        self.assertEqual(len(result['zones']),2)
        self.assertEqual(result['zones'][0]['lower_boundary_bpm'],103)
        self.assertEqual(result['zones'][1]['duration_s'],0)
        self.assertIsNone(result['zones'][1]['lower_boundary_bpm'])
        self.assertNotIn('SECRET',json.dumps(result))

    def test_weather_whitelist_does_not_guess_units(self):
        result = environmental_context('weather',{'temp':50,'windSpeed':None,'latitude':48,
                                                  'weatherStationDTO':{'name':'SECRET'}})
        self.assertEqual(result['values']['temp'],50)
        self.assertIsNone(result['values']['windSpeed'])
        self.assertIn('non confirmées',result['units'])
        self.assertNotIn('latitude',json.dumps(result))
        self.assertNotIn('SECRET',json.dumps(result))
