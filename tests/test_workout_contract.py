import copy
import unittest

from coach_service import CoachError
from workout_contract import normalize_session
from test_planning_service import proposal


class WorkoutContractTests(unittest.TestCase):
    def test_regression_three_by_ten_cannot_be_ten_by_ten(self):
        value = proposal()['sessions'][0]
        self.assertEqual(normalize_session(value)['total_seconds'], 3540)
        value['blocks'][1]['repeat'] = 10
        with self.assertRaisesRegex(CoachError, 'correspond'):
            normalize_session(value)
        audited = normalize_session(value, strict=False)
        self.assertFalse(audited['integrity']['valid'])
        self.assertEqual(audited['total_seconds'], 8580)

    def test_title_total_must_match_warmup_work_and_cooldown(self):
        value = proposal()['sessions'][0]
        value['title'] = 'Footing endurance 45 min'
        with self.assertRaisesRegex(CoachError, '45 min'):
            normalize_session(value)
        value['title'] = 'Footing endurance 59 min'
        self.assertTrue(normalize_session(value)['integrity']['valid'])

    def distance_session(self, target='4:18–4:22/km'):
        value = proposal()['sessions'][0]
        value['title'] = '2 × 3 km spécifique 10 km'
        value['category'] = 'specific'
        value['blocks'] = [
            {'phase': 'warmup', 'label': 'Échauffement', 'duration_seconds': 1200, 'distance_meters': None, 'repetitions': 1, 'recovery_seconds': 0, 'target': 'EF', 'recovery_target': ''},
            {'phase': 'work', 'label': 'Travail AS10', 'duration_seconds': None, 'distance_meters': 3000, 'repetitions': 2, 'recovery_seconds': 180, 'target': target, 'recovery_target': 'Trot'},
            {'phase': 'cooldown', 'label': 'Retour au calme', 'duration_seconds': 600, 'distance_meters': None, 'repetitions': 1, 'recovery_seconds': 0, 'target': 'EF', 'recovery_target': ''}
        ]
        return value

    def test_distance_stays_distance_and_estimate_is_separate(self):
        value = normalize_session(self.distance_session())
        self.assertIsNone(value['total_seconds'])
        self.assertEqual(value['known_distance_m'], 6000)
        self.assertEqual(value['known_seconds'], 1980)
        self.assertEqual(value['estimated_seconds_min'], 3528)
        self.assertEqual(value['estimated_seconds_max'], 3552)
        self.assertEqual(value['blocks'][1]['distance_m'], 3000)
        self.assertEqual(normalize_session(value), value)

    def test_no_estimate_from_unknown_pace(self):
        value = normalize_session(self.distance_session('Allure à définir'))
        self.assertIsNone(value['estimated_seconds_min'])
        self.assertIsNone(value['total_seconds'])

    def test_unconstrained_blocks_are_valid_without_an_invented_pace(self):
        value=proposal()['sessions'][0]
        value['title']='Footing libre'
        for block in value['blocks']:
            block['target']=''
        result=normalize_session(value)
        self.assertTrue(all(b['target']=='Sans cible chiffrée' for b in result['blocks']))
        self.assertEqual(result['total_seconds'],3540)

    def test_units_and_repetitions_are_unambiguous(self):
        for key, val in [('duration_seconds', 600), ('repetitions', True), ('distance_meters', None)]:
            value = self.distance_session()
            value['blocks'][1][key] = val
            with self.assertRaises(CoachError):
                normalize_session(value)
        value = self.distance_session()
        value['blocks'][0]['repetitions'] = 3
        with self.assertRaises(CoachError):
            normalize_session(value)

    def test_seuil_and_as10_are_not_one_target(self):
        value = proposal()['sessions'][0]
        value['blocks'][1]['target'] = 'allure seuil 10 km'
        with self.assertRaisesRegex(CoachError, 'confond'):
            normalize_session(value)

    def test_french_notation_and_fraction_seconds(self):
        value = proposal()['sessions'][0]
        for title in ('3 fois 10 min au seuil', '3*10 min au seuil'):
            value['title'] = title
            self.assertTrue(normalize_session(value)['integrity']['valid'])
        value['title'] = '6 × 1\'30"'
        value['blocks'][1].update(seconds=90, repeat=6)
        self.assertTrue(normalize_session(value)['integrity']['valid'])
