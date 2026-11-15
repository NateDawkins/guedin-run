import unittest

from coach_service import CoachError
from planning_constraints import request_constraints
import test_proposal_pipeline as pipeline_tests


class ConstraintExtractionTests(unittest.TestCase):
    def test_user_exclusions_and_frequency_are_grounded_and_not_global_memory(self):
        context={'profile':{'frequency':'3–4'}}
        constraints=request_constraints(context,[{'role':'user','content':'Je suis dispo tous les soirs hormis jeudi et vendredi (jeudi sortie collègue et vendredi escalade).'},
            {'role':'assistant','content':'Tu es indisponible mercredi.'}])
        self.assertEqual(constraints['blocked_running_weekdays'],[3,4])
        self.assertEqual(constraints['max_running_sessions'],4)
        self.assertEqual(constraints['reserved_sport_weekdays'],{'climbing':4})
        self.assertEqual(context,{'profile':{'frequency':'3–4'}})
        self.assertTrue(constraints['evidence'])

    def test_later_explicit_availability_and_frequency_override(self):
        constraints=request_constraints({'profile':{'frequency':'3–4'}},[
            {'role':'user','content':'Jeudi je ne pourrai pas. Vendredi off.'},
            {'role':'user','content':'Finalement vendredi je peux courir. Je souhaite 5 sorties de course.'}])
        self.assertEqual(constraints['blocked_running_weekdays'],[3])
        self.assertEqual(constraints['max_running_sessions'],5)

    def test_old_one_off_exclusions_expire_without_becoming_shared_memory(self):
        context={'as_of':'2026-11-01','profile':{'frequency':'3–4'}}
        constraints=request_constraints(context,[{'role':'user','content':'Vendredi off.','created':'2026-10-01T10:00:00Z'}])
        self.assertEqual(constraints['blocked_running_weekdays'],[])
        self.assertEqual(constraints['max_running_sessions'],4)


class ConstraintIntegrationTests(unittest.TestCase):
    setUp = pipeline_tests.ProposalPipelineTests.setUp
    send = pipeline_tests.ProposalPipelineTests.send

    def test_running_content_cannot_bypass_availability_as_another_sport(self):
        payload=pipeline_tests.footing_payload()
        payload['sessions'][0].update(title='Footing facile',sport='other',category='other',date='2026-11-06')
        with self.assertRaisesRegex(CoachError,'jour explicitement exclu'):
            self.planner.validate(payload,{'blocked_running_weekdays':[4]})

    def test_declared_climbing_day_cannot_be_changed_silently(self):
        payload=pipeline_tests.footing_payload()
        payload['sessions'][0].update(title='Escalade',sport='climbing',category='other',date='2026-11-07')
        with self.assertRaisesRegex(CoachError,'jour explicitement'):
            self.planner.validate(payload,{'reserved_sport_weekdays':{'climbing':4}})
    def test_request_constraints_reach_generation_and_acceptance(self):
        self.context['profile']={'frequency':'3–4'}
        self.payload=pipeline_tests.footing_payload()
        self.payload['sessions'][0]['date']='2026-11-06'
        failed=self.send(text='Prépare la semaine ; je suis disponible hormis jeudi et vendredi.')
        self.assertEqual(failed['planning']['status'],'blocked')
        self.assertEqual(self.calls[0]['planning_request']['blocked_running_weekdays'],[3,4])
        self.assertEqual(self.planner.state()['proposals'],[])
        self.payload['sessions'][0]['date']='2026-11-04'
        turn=self.service.retry_proposal(self.cid,failed['request_id'],'ca290d35-d7dc-43d3-af3e-57ff3fba9f31')
        result=self.planner.decide(turn['proposal_id'],'accept')
        self.assertEqual(result['weeks'][1]['request_constraints']['blocked_running_weekdays'],[3,4])

    def test_frequency_guard_catches_six_runs_and_skips_other_sports(self):
        self.context['profile']={'frequency':'3–4'}
        self.payload=pipeline_tests.footing_payload()
        import copy
        self.payload['sessions']=[{**copy.deepcopy(self.payload['sessions'][0]),'date':f'2026-11-0{d}'} for d in range(2,8)]
        turn=self.send()
        self.assertEqual(turn['planning']['status'],'blocked')
        self.assertIn('maximum 4',turn['assistant'])
        for session in self.payload['sessions'][3:]:
            session.update(sport='cycling',title='Vélo facile',category='other')
        self.assertEqual(self.send()['planning']['status'],'proposed')
