"""Synthetic regressions for repeated other-sport sessions instead of requested runs."""
import copy
import json
import unittest

from coach_service import CoachError
from planning_constraints import request_constraints, explanation_errors
from planning_service import proposal_tool_for
from workout_contract import normalize_session, session_input
from test_planning_service import proposal
import test_proposal_pipeline as pipeline_tests


def climbing(day='2026-11-03'):
    session = proposal(day)['sessions'][0]
    session.update(title='Escalade technique', sport='climbing', category='other',
                   blocks=[{'label':'Escalade', 'seconds':3600, 'repeat':1,
                            'recovery_seconds':0, 'target':'Libre', 'recovery_target':''}])
    return session


class AvailabilityTests(unittest.TestCase):
    def constraints(self, *texts):
        return request_constraints({'profile':{'frequency':'3–4'}},
                                   [{'role':'user','content':t} for t in texts])

    def test_coordinated_days_are_not_lost(self):
        result = self.constraints('Mercredi et jeudi je ne pourrai pas courir. Mardi escalade.')
        self.assertEqual(result['blocked_running_weekdays'], [2,3])
        self.assertEqual(result['reserved_sport_weekdays'], {'climbing':1})

    def test_lunch_exception_preserves_restriction_and_condition(self):
        result = self.constraints('Prépare mon entraînement pour la semaine qui arrive. '
            'Mercredi et jeudi je ne pourrai pas courir. Mardi escalade. '
            'Je pourrais essayer de courir un midi mardi, mercredi et jeudi si vraiment cohérent. '
            'Ces soirs-là je ne pourrai pas.')
        self.assertEqual(result['blocked_running_weekdays'], [])
        self.assertEqual(result['running_time_slots'], {'1':['midday'],'2':['midday'],'3':['midday']})
        self.assertEqual(result['conditional_running_weekdays'], [1,2,3])
        self.assertTrue(result['requires_running'])
        self.assertIsNone(result['requested_running_sessions'])

    def test_new_availability_can_reopen_restricted_day(self):
        result = self.constraints('Jeudi uniquement à midi, pas le soir.',
                                  'Finalement jeudi je peux courir.')
        self.assertNotIn('3', result['running_time_slots'])
        self.assertNotIn(3, result['blocked_running_weekdays'])

    def test_lunch_does_not_reopen_unrelated_day_off(self):
        result = self.constraints('Vendredi off. Mardi escalade. Jeudi uniquement à midi, pas le soir.')
        self.assertEqual(result['blocked_running_weekdays'], [4])
        self.assertEqual(result['running_time_slots'], {'3':['midday']})

    def test_evening_is_not_mistaken_for_a_full_day_exclusion(self):
        result = self.constraints('Mercredi et jeudi je ne pourrai pas courir le soir.')
        self.assertEqual(result['blocked_running_weekdays'], [])
        self.assertEqual(result['running_time_slots'], {'2':['morning','midday'],'3':['morning','midday']})
        self.assertEqual(result['conditional_running_weekdays'], [2,3])

    def test_negation_before_day_list(self):
        self.assertEqual(self.constraints('Je ne pourrai pas courir mercredi et jeudi.')['blocked_running_weekdays'], [2,3])

    def test_rest_is_explicit_and_not_inferred_from_a_complaint(self):
        result = self.constraints('Prépare mon entraînement pour la semaine.',
                                  'Tu ne proposes aucune séance de course, juste l’escalade ?')
        self.assertTrue(result['requires_running'])
        result = self.constraints('Prépare mon entraînement pour la semaine.',
                                  'Je veux une semaine de repos complet.')
        self.assertFalse(result['requires_running'])

    def test_slot_survives_roundtrip_without_changing_blocks(self):
        raw = proposal()['sessions'][0]
        raw['time_slot'] = 'midday'
        before = copy.deepcopy(raw)
        normalized = normalize_session(raw)
        self.assertEqual(normalize_session(session_input(normalized))['time_slot'], 'midday')
        self.assertEqual(raw, before)
        raw['time_slot'] = 'midnight'
        with self.assertRaisesRegex(CoachError, 'Créneau'):
            normalize_session(raw)


class PlanningRegressionTests(unittest.TestCase):
    setUp = pipeline_tests.ProposalPipelineTests.setUp
    send = pipeline_tests.ProposalPipelineTests.send

    def test_incomplete_tempo_is_blocked_and_repair_gets_specific_blocks(self):
        self.planner.require_running_pace = True
        self.payload = proposal()
        self.payload['sessions'][0]['blocks'][1]['target'] = '4:25–4:35 min/km'
        self.payload['sessions'][0]['blocks'][1]['recovery_target'] = '6:05/km ou FC 130 bpm'
        result = self.send()
        self.assertEqual(result['planning']['status'], 'blocked')
        self.assertEqual(self.planner.state()['proposals'], [])
        self.assertTrue(self.calls[0]['planning']['require_running_pace'])
        paths = {error['path'] for error in self.calls[1]['proposal_repair']['errors']}
        self.assertEqual(paths, {'sessions[0].blocks[0].target', 'sessions[0].blocks[1].recovery_target',
                                 'sessions[0].blocks[2].target'})
        self.payload['sessions'][0]['blocks'][0]['target'] = '5:50 min/km'
        self.payload['sessions'][0]['blocks'][1]['recovery_target'] = '6:10–6:25 min/km'
        self.payload['sessions'][0]['blocks'][2]['target'] = '6:00–6:10 min/km'
        self.payload['sessions'].append(climbing())
        self.assertEqual(self.send()['planning']['status'], 'proposed')

    def test_two_identical_sessions_are_blocked_even_with_different_titles(self):
        self.payload = proposal()
        self.payload['sessions'] = [climbing(), climbing()]
        self.payload['sessions'][1]['title'] = 'Autre nom pour la même escalade'
        turn = self.send(text='Prépare mon entraînement pour la semaine.')
        self.assertEqual(turn['planning']['status'], 'blocked')
        self.assertIsNone(turn['proposal_id'])
        self.assertIn('doublon', turn['assistant'])
        self.assertEqual(self.planner.snapshot()['revision'], 0)

    def test_same_day_different_sports_are_still_allowed(self):
        raw = proposal()
        raw['sessions'].append(climbing())
        self.assertEqual(len(self.planner.validate(raw)['sessions']), 2)

    def test_repair_must_rebuild_running_week_not_just_remove_duplicates(self):
        self.context['profile'] = {'frequency':'3–4'}
        contexts = []
        def provider(key, model, messages, context):
            contexts.append(copy.deepcopy(context))
            payload = proposal()
            payload['sessions'] = [climbing()] * (5 if len(contexts) == 1 else 1)
            return {'text':'Je corrige et ajoute des sorties.', 'model':'test', 'proposal':payload, 'usage':{}}
        self.service.provider = provider
        turn = self.send(text='Prépare mon entraînement pour la semaine qui arrive.')
        self.assertEqual(turn['planning']['status'], 'blocked')
        self.assertIn('aucune sortie de course', turn['assistant'])
        self.assertTrue(contexts[1]['proposal_repair']['request_requirements']['requires_running'])
        self.assertIn('Reconstruire', contexts[1]['proposal_repair']['instruction'])
        self.assertEqual(len(contexts), 2)
        self.assertEqual(self.planner.state()['proposals'], [])

    def test_successful_full_repair_and_explicit_acceptance(self):
        self.context['profile'] = {'frequency':'3–4'}
        calls = []
        def provider(key, model, messages, context):
            calls.append(context)
            payload = proposal()
            payload['sessions'] = [climbing(), climbing()] if len(calls) == 1 else [
                climbing(), proposal('2026-11-06')['sessions'][0], proposal('2026-11-08')['sessions'][0]]
            return {'text':'Test', 'model':'test', 'proposal':payload, 'usage':{}}
        self.service.provider = provider
        turn = self.send(text='Je souhaite 2 sorties de course. Prépare la semaine.')
        self.assertEqual(turn['planning']['status'], 'proposed')
        self.assertIn('2 sortie(s) de course', turn['assistant'])
        self.assertEqual(self.planner.snapshot()['revision'], 0)
        accepted = self.planner.decide(turn['proposal_id'], 'accept')
        self.assertEqual(accepted['revision'], 1)
        self.assertEqual(len(accepted['weeks'][1]['sessions']), 3)

    def test_slot_required_and_displayed_without_retiming_silently(self):
        self.payload = proposal()
        self.payload['sessions'][0]['date'] = '2026-11-05'
        turn = self.send(text='Prépare la semaine. Jeudi uniquement à midi, pas le soir.')
        self.assertEqual(turn['planning']['status'], 'blocked')
        self.payload['sessions'][0]['time_slot'] = 'midday'
        turn = self.send(text='Reprends la proposition.')
        self.assertEqual(turn['planning']['status'], 'proposed')
        accepted = self.planner.decide(turn['proposal_id'], 'accept')
        session = accepted['weeks'][1]['sessions'][0]
        self.assertEqual(session['time_slot'], 'midday')
        self.assertIn('Créneau : midi', session['notes'])

    def test_explicit_rest_week_is_allowed(self):
        self.payload = proposal()
        self.payload['sessions'] = []
        turn = self.send(text='Je veux une semaine de repos complet.')
        self.assertEqual(turn['planning']['status'], 'proposed')

    def test_invalid_legacy_pending_duplicate_cannot_be_accepted(self):
        self.payload = proposal()
        turn = self.send()
        with self.planner.connect() as db:
            db.execute('UPDATE planning_proposals SET sessions_json=? WHERE id=?',
                       (json.dumps([normalize_session(climbing())]*2), turn['proposal_id']))
        state = self.planner.state()['proposals'][0]
        self.assertEqual(state['status'], 'invalid')
        with self.assertRaisesRegex(CoachError, 'doublon'):
            self.planner.decide(turn['proposal_id'], 'accept')
        self.assertEqual(self.planner.snapshot()['revision'], 0)

    def test_legacy_missing_running_is_rechecked_from_its_own_request(self):
        turn = self.send(text='Prépare mon entraînement pour la semaine.')
        with self.planner.connect() as db:
            db.execute('UPDATE planning_proposals SET sessions_json=?,request_constraints_json=? WHERE id=?',
                       (json.dumps([normalize_session(climbing())]), '{}', turn['proposal_id']))
        self.assertEqual(self.planner.state()['proposals'][0]['status'], 'invalid')
        with self.assertRaisesRegex(CoachError, 'aucune sortie de course'):
            self.planner.decide(turn['proposal_id'], 'accept')

    def test_explanation_cannot_announce_nonexistent_running(self):
        raw = proposal()
        raw['sessions'] = [climbing()]
        errors = explanation_errors(raw['sessions'], {'rationale':'Je conserve l’escalade et ajoute des sorties faciles.'})
        self.assertTrue(errors)
        errors = explanation_errors(raw['sessions'], {'rationale':'Je propose trois sorties de course.'})
        self.assertTrue(errors)
        self.assertFalse(explanation_errors(raw['sessions'], {'rationale':'Aucune course prévue cette semaine. Les footings reprendront plus tard.'}))

    def test_schema_offers_explicit_slots_for_constrained_running(self):
        context = {'planning':{'today':'2026-11-01','weeks':[{'week_start':'2026-11-02'}]}}
        tool = proposal_tool_for(context)
        branch = tool['parameters']['properties']['sessions']['items']
        self.assertIn('time_slot', branch['required'])
        self.assertIn('midday', branch['properties']['time_slot']['enum'])
