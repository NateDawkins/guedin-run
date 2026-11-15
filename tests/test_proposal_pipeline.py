import copy
import json
import sqlite3
import tempfile
import threading
import unittest
import urllib.request
import uuid
from datetime import date
from http.server import ThreadingHTTPServer
from pathlib import Path

from app_server import handler_class
from coach_service import CoachService, CoachError
from planning_service import PlanningService
from proposal_pipeline import prepare_model_proposal
from test_planning_service import proposal


def footing_payload(v3=False):
    payload = proposal()
    session = payload['sessions'][0]
    session.update(title='Footing récupération 40 min', category='recovery', notes='Endurance facile.')
    session['blocks'][1].update(seconds=1500, repeat=1, recovery_seconds=0, target='Facile')
    # 15 + 25 + 10 = 50, despite the redundant generated title saying 40.
    if v3:
        session['name'] = session.pop('title')
    return payload


class ProposalPipelineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.database = Path(self.tmp.name)/'coach.sqlite3'
        self.context = {'kind': 'test', 'profile': {}, 'memories': []}
        self.planner = PlanningService(self.database, lambda: self.context, clock=lambda: date(2026,11,1))
        self.calls = []
        self.payload = footing_payload()
        def provider(key, model, history, context):
            self.calls.append(copy.deepcopy(context))
            return {'text': 'Explication', 'model': 'test', 'proposal': copy.deepcopy(self.payload),
                'usage': {'input_tokens': 10, 'output_tokens': 5}}
        self.service = CoachService(self.database, 'test-key', provider=provider,
            context_provider=lambda: copy.deepcopy(self.context), planner=self.planner)
        self.cid = self.service.create()['id']

    def send(self, rid=None, text='Prépare la semaine de démonstration.'):
        return self.service.send(self.cid, rid or str(uuid.uuid4()), text)

    def test_reported_40_vs_50_is_presented_from_blocks_without_changing_workout(self):
        for v3 in (False, True):
            with self.subTest(v3=v3):
                raw = footing_payload(v3)
                before = copy.deepcopy(raw['sessions'][0]['blocks'])
                prepared, changes = prepare_model_proposal(raw)
                validated = self.planner.validate(prepared)
                self.assertEqual(validated['sessions'][0]['total_seconds'], 3000)
                self.assertNotIn('40 min', validated['sessions'][0]['title'])
                self.assertEqual(prepared['sessions'][0]['blocks'], before)
                self.assertEqual(raw['sessions'][0]['blocks'], before)
                self.assertEqual(changes[0]['computed_seconds'], 3000)
                self.assertIn('40 min', changes[0]['original'])

    def test_explicit_user_duration_is_not_bypassed_by_relabeling(self):
        payload, _ = prepare_model_proposal(footing_payload(True), [{'role':'user','content':'Prépare un footing de 40 min au total.'}])
        with self.assertRaisesRegex(CoachError, '40 min'):
            self.planner.validate(payload)

    def test_fraction_mismatch_remains_blocking_and_v3_title_is_derived(self):
        raw = proposal()
        raw['sessions'][0]['name'] = raw['sessions'][0].pop('title')
        raw['sessions'][0]['blocks'][1]['repeat'] = 10
        prepared, _ = prepare_model_proposal(raw)
        with self.assertRaises(CoachError):
            self.planner.validate(prepared)
        raw['sessions'][0]['name'] = 'Seuil long'
        raw['sessions'][0]['blocks'][1]['repeat'] = 3
        prepared, _ = prepare_model_proposal(raw)
        self.assertIn('3 × 10 min', prepared['sessions'][0]['title'])
        self.assertEqual(self.planner.validate(prepared)['sessions'][0]['total_seconds'], 3540)

    def test_repair_receives_exact_candidate_and_errors_for_all_sessions(self):
        count = 0
        bad = proposal()
        bad['sessions'][0]['blocks'][1]['repeat'] = 10
        second = copy.deepcopy(bad['sessions'][0])
        second['date'] = '2026-11-04'
        bad['sessions'].append(second)
        def provider(key, model, history, context):
            nonlocal count
            count += 1
            if count == 1:
                payload = bad
            else:
                self.assertEqual(context['proposal_repair']['candidate'], bad)
                self.assertEqual(len(context['proposal_repair']['errors']), 2)
                self.assertEqual(context['proposal_repair']['errors'][1]['date'], '2026-11-04')
                payload = proposal()
            return {'text':'Explication', 'model':'test', 'proposal':copy.deepcopy(payload), 'usage':{'input_tokens':10,'output_tokens':5}}
        self.service.provider = provider
        result = self.send()
        self.assertEqual(count, 2)
        self.assertEqual(result['planning']['status'], 'proposed')
        self.assertEqual(result['input_tokens'], 20)
        with self.service.connect() as db:
            records = db.execute('SELECT * FROM coach_attempts ORDER BY attempt').fetchall()
        self.assertEqual(len(records), 2)
        self.assertEqual(json.loads(records[0]['result_json'])['proposal'], bad)
        self.assertEqual(len(json.loads(records[0]['validation_json'])['errors']), 2)

    def test_multiple_label_mismatches_do_not_trigger_another_paid_call(self):
        self.payload['sessions'].append(copy.deepcopy(self.payload['sessions'][0]))
        self.payload['sessions'][1]['date'] = '2026-11-04'
        result = self.send()
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(len(result['planning']['normalizations']), 2)
        self.assertEqual(result['planning']['status'], 'proposed')

    def test_rest_placeholders_are_not_empty_workouts_or_extra_calendar_days(self):
        raw=footing_payload(True)
        for day in ('2026-11-05','2026-11-09'):
            raw['sessions'].append({'date':day,'sport':'other','category':'other','name':'Repos complet',
                'blocks':[],'notes':'Repos','purpose':'Récupération'})
        prepared,adjustments=prepare_model_proposal(raw)
        self.assertEqual(len(prepared['sessions']),1)
        self.assertEqual(len(self.planner.validate(prepared)['sessions']),1)
        self.assertEqual(sum(a.get('kind')=='rest_placeholder_removed' for a in adjustments),2)

    def test_recovery_starts_from_the_last_failed_candidate(self):
        self.payload=proposal()
        self.payload['sessions'][0]['blocks'][1]['repeat']=10
        failed=self.send()
        original=copy.deepcopy(self.payload)
        self.payload=footing_payload()
        self.service.retry_proposal(self.cid,failed['request_id'],str(uuid.uuid4()))
        self.assertEqual(self.calls[-1]['proposal_repair']['candidate'],original)
        self.assertEqual(self.calls[-1]['proposal_repair']['source_request_id'],failed['request_id'])

    def test_rest_cannot_be_encoded_with_a_dummy_workout_block(self):
        payload=footing_payload()
        payload['sessions'][0].update(title='Repos complet',sport='other')
        with self.assertRaisesRegex(CoachError,'repos'):
            self.planner.validate(payload)

    def test_conversation_exclusions_reconcile_only_the_unavailable_session(self):
        raw=footing_payload(True)
        original=copy.deepcopy(raw['sessions'][0])
        raw['sessions'].append({**copy.deepcopy(original),'date':'2026-11-06','sport':'other'})
        raw['sessions'].append({'date':'2026-11-07','name':'Escalade','sport':'other','category':'other',
            'purpose':'Autre sport déclaré.','notes':'Séance conservée.','blocks':[{'phase':'work','label':'Escalade',
                'duration_seconds':3600,'distance_meters':None,'repetitions':1,'recovery_seconds':0,'target':'Libre','recovery_target':''}]})
        constraints={'blocked_running_weekdays':[3,4],'max_running_sessions':4,'reserved_sport_weekdays':{'climbing':4}}
        prepared,changes=prepare_model_proposal(raw,constraints=constraints)
        self.assertEqual(len(prepared['sessions']),2)
        self.assertEqual(prepared['sessions'][0]['blocks'],original['blocks'])
        self.assertEqual(prepared['sessions'][1]['date'],'2026-11-06')
        self.assertEqual(prepared['sessions'][1]['sport'],'climbing')
        self.assertEqual(prepared['sessions'][1]['blocks'],raw['sessions'][2]['blocks'])
        self.assertTrue(any(c.get('kind')=='excluded_running_day' for c in changes))
        self.planner.validate(prepared,constraints)

    def test_stored_failed_candidate_can_be_completed_without_another_paid_call(self):
        failed_id=str(uuid.uuid4())
        raw=footing_payload(True)
        result={'proposal':raw,'text':'Old failure','model':'test','usage':{'input_tokens':50,'output_tokens':20}}
        with self.service.connect() as db:
            db.execute('''INSERT INTO turns (conversation_id,request_id,user_text,assistant_text,model,input_tokens,output_tokens,truncated,created,planning_json)
                VALUES (?,?,?,?,?,?,?,?,?,?)''',(self.cid,failed_id,'Prépare la semaine.','Ancien blocage de titre.','test',50,20,False,
                    '2026-11-01T10:00:00Z',json.dumps({'status':'blocked'})))
            db.execute('INSERT INTO coach_attempts VALUES (?,?,?,?,?,?,?)',(failed_id,1,self.cid,'legacy',json.dumps(result),None,'2026-11-01T10:00:00Z'))
        recovered=self.service.retry_proposal(self.cid,failed_id,str(uuid.uuid4()))
        self.assertEqual(self.calls,[])
        self.assertEqual(recovered['planning']['attempts'],0)
        self.assertEqual(recovered['planning']['reused_from'],failed_id)
        self.assertEqual(recovered['input_tokens'],0)
        self.assertIsNotNone(recovered['proposal_id'])

    def test_completed_generation_is_reused_after_local_transaction_failure(self):
        rid = str(uuid.uuid4())
        original = self.planner.offer
        def failing(*args, **kwargs):
            original(*args, **kwargs)
            raise RuntimeError('Simulated failure before turn commit')
        self.planner.offer = failing
        with self.assertRaises(RuntimeError):
            self.send(rid)
        self.assertEqual(self.service.history(self.cid), [])
        self.assertEqual(self.planner.state()['proposals'], [])
        self.planner.offer = original
        result = self.send(rid)
        self.assertTrue(result['proposal_id'])
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(result, self.send(rid))

    def test_blocked_recovery_and_duplicate_click_do_not_duplicate_generation(self):
        self.payload = proposal()
        self.payload['sessions'][0]['blocks'][1]['repeat'] = 10
        failed = self.send()
        self.assertEqual(failed['planning']['status'], 'blocked')
        self.assertEqual(len(self.calls), 2)
        self.payload = footing_payload()
        recovered = self.service.retry_proposal(self.cid, failed['request_id'], str(uuid.uuid4()))
        self.assertEqual(recovered['planning']['recovery_of'], failed['request_id'])
        self.assertTrue(recovered['proposal_id'])
        same = self.service.retry_proposal(self.cid, failed['request_id'], str(uuid.uuid4()))
        self.assertEqual(same, recovered)
        self.assertEqual(len(self.calls), 3)

    def test_http_program_to_proposal_to_acceptance_and_restart(self):
        server = ThreadingHTTPServer(('127.0.0.1',0),handler_class(self.service))
        threading.Thread(target=server.serve_forever,daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        base=f'http://127.0.0.1:{server.server_port}'
        def post(path, data):
            request=urllib.request.Request(base+path,data=json.dumps(data).encode(),headers={'Content-Type':'application/json','Origin':base})
            with urllib.request.urlopen(request) as response:
                return json.load(response)
        turn=post('/api/messages',{'conversation_id':self.cid,'request_id':str(uuid.uuid4()),'message':'Préparer la semaine fictive.'})
        self.assertFalse(self.planner.snapshot()['weeks'][1]['accepted'])
        accepted=post('/api/planning/decision',{'id':turn['proposal_id'],'decision':'accept'})
        self.assertEqual(accepted['weeks'][1]['sessions'][0]['total_seconds'],3000)
        self.assertEqual(len(accepted['weeks'][1]['normalizations']),1)
        self.assertEqual(self.planner.decide(turn['proposal_id'],'accept')['revision'],1)
        restarted=PlanningService(self.database,lambda:self.context,clock=lambda:date(2026,11,1))
        self.assertEqual(restarted.snapshot(),self.planner.snapshot())
