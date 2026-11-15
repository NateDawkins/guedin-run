import copy
import json
import tempfile
import unittest
import uuid
from datetime import date, timedelta
from pathlib import Path

from coach_service import CoachService, CoachError
from planning_service import PlanningService


def proposal(day='2026-11-03'):
    return {'week_start': '2026-11-02', 'summary': 'Test de disponibilité, séance courte sur terrain plat.', 'sessions': [{
        'date': day, 'title': '3 × 10 min au seuil', 'sport': 'running', 'category': 'threshold', 'notes': 'Exemple technique de blocs.',
        'blocks': [
            {'label': 'Échauffement', 'seconds': 900, 'repeat': 1, 'recovery_seconds': 0, 'target': 'Libre', 'recovery_target': ''},
            {'label': 'Travail au seuil', 'seconds': 600, 'repeat': 3, 'recovery_seconds': 120, 'target': 'À définir', 'recovery_target': 'Trot'},
            {'label': 'Retour au calme', 'seconds': 600, 'repeat': 1, 'recovery_seconds': 0, 'target': 'Libre', 'recovery_target': ''}
        ]}]}


class PlanningTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = Path(self.tmp.name) / 'coach.sqlite3'
        self.context = {'kind': 'personal', 'profile': {'frequency': '3'}, 'goal': {'name': 'Test'}, 'memories': []}
        self.day = date(2026, 11, 1)
        self.planner = PlanningService(self.db, lambda: self.context, clock=lambda: self.day)
        self.payload = proposal()
        self.calls = 0
        def provider(*args):
            self.calls += 1
            return {'text': 'Proposition à examiner.', 'model': 'test', 'usage': {}, 'proposal': self.payload}
        self.coach = CoachService(self.db, 'test-key', provider=provider, context_provider=lambda: copy.deepcopy(self.context), planner=self.planner)
        self.cid = self.coach.create()['id']

    def offer(self, request_id=None):
        return self.coach.send(self.cid, request_id or str(uuid.uuid4()), 'Prépare une semaine de test.')

    def test_pending_reject_accept_and_restart(self):
        first = self.offer()
        self.assertFalse(self.planner.snapshot()['weeks'][1]['accepted'])
        self.assertEqual(self.coach.context()['planning']['pending_proposals'][0]['id'], first['proposal_id'])
        state = self.planner.decide(first['proposal_id'], 'reject')
        self.assertFalse(state['weeks'][1]['accepted'])
        self.assertEqual(self.coach.context()['planning']['pending_proposals'], [])
        second = self.offer()
        state = self.planner.decide(second['proposal_id'], 'accept')
        self.assertTrue(state['weeks'][1]['accepted'])
        # 15 + (3*10 + 2*2) + 10 = 59 min, not 61.
        self.assertEqual(state['weeks'][1]['sessions'][0]['total_seconds'], 3540)
        self.assertEqual(self.planner.decide(second['proposal_id'], 'accept')['revision'], 1)
        restarted = PlanningService(self.db, lambda: self.context, clock=lambda: self.day)
        self.assertEqual(restarted.snapshot(), self.planner.snapshot())
        self.assertTrue(self.coach.context()['planning']['weeks'][1]['accepted'])

    def test_retry_cannot_duplicate_proposal_or_paid_call(self):
        rid = str(uuid.uuid4())
        first = self.offer(rid)
        self.assertEqual(first, self.offer(rid))
        self.assertEqual(len(self.planner.state()['proposals']), 1)
        self.assertEqual(self.calls, 1)

    def test_changed_context_or_other_acceptance_blocks_old_proposal(self):
        first, second = self.offer(), self.offer()
        self.planner.decide(first['proposal_id'], 'accept')
        with self.assertRaises(CoachError):
            self.planner.decide(second['proposal_id'], 'accept')
        third = self.offer()
        self.context['memories'] = [{'text': 'Indisponible mardi'}]
        self.assertEqual(self.planner.state()['proposals'][0]['status'], 'stale')
        with self.assertRaises(CoachError):
            self.planner.decide(third['proposal_id'], 'accept')
        self.assertEqual(self.planner.snapshot()['revision'], 1)

    def test_expired_dates_and_horizon(self):
        for bad in ('2026-11-16', '2026-10-19', 'not-a-date'):
            payload = proposal()
            payload['week_start'] = bad
            with self.assertRaises(CoachError):
                self.planner.validate(payload)
        payload = proposal('2026-11-01')
        with self.assertRaises(CoachError):
            self.planner.validate(payload)
        first = self.offer()
        self.day = date(2026, 11, 4)
        with self.assertRaises(CoachError):
            self.planner.decide(first['proposal_id'], 'accept')

    def test_invalid_model_output_is_saved_as_explanation_without_plan(self):
        self.payload['sessions'][0]['blocks'][0]['seconds'] = True
        turn = self.offer()
        self.assertIsNone(turn['proposal_id'])
        self.assertIn('Aucun changement appliqué', turn['assistant'])
        self.assertEqual(self.planner.state()['proposals'], [])

    def test_past_sessions_are_preserved_and_future_can_be_cleared(self):
        first = self.offer()
        self.planner.decide(first['proposal_id'], 'accept')
        self.day = date(2026, 11, 4)
        self.payload = {'week_start': '2026-11-02', 'summary': 'Pas de séances restantes cette semaine.', 'sessions': []}
        second = self.offer()
        state = self.planner.decide(second['proposal_id'], 'accept')
        self.assertEqual(len(state['weeks'][0]['sessions']), 1)
        self.assertEqual(state['weeks'][0]['sessions'][0]['date'], '2026-11-03')
        # Nothing is mislabeled as a completed Garmin activity.
        self.assertNotIn('completed', json.dumps(state))

    def test_semantic_repair_is_bounded_accounted_and_still_requires_acceptance(self):
        count = 0
        def provider(key, model, history, context):
            nonlocal count
            count += 1
            payload = proposal()
            if count == 1:
                payload['sessions'][0]['blocks'][1]['repeat'] = 10
            else:
                self.assertIn('proposal_validation', context)
            return {'text': 'Explications.', 'model': 'test', 'proposal': payload,
                'usage': {'input_tokens': 10*count, 'output_tokens': count}}
        self.coach.provider = provider
        turn = self.offer()
        self.assertEqual(count, 2)
        self.assertEqual(turn['input_tokens'], 30)
        self.assertFalse(self.planner.snapshot()['weeks'][1]['accepted'])
        self.assertEqual(self.planner.decide(turn['proposal_id'], 'accept')['weeks'][1]['sessions'][0]['total_seconds'], 3540)

    def test_old_invalid_proposal_is_not_accepted_after_upgrade(self):
        turn = self.offer()
        with self.planner.connect() as db:
            row = db.execute('SELECT sessions_json FROM planning_proposals WHERE id=?', (turn['proposal_id'],)).fetchone()
            sessions = json.loads(row[0])
            sessions[0]['blocks'][1]['repeat'] = 10
            db.execute('UPDATE planning_proposals SET sessions_json=? WHERE id=?', (json.dumps(sessions), turn['proposal_id']))
        self.assertEqual(self.planner.state()['proposals'][0]['status'], 'invalid')
        with self.assertRaises(CoachError):
            self.planner.decide(turn['proposal_id'], 'accept')
        self.assertFalse(self.planner.snapshot()['weeks'][1]['accepted'])


if __name__ == '__main__':
    unittest.main()
