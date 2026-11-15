import copy
import io
import json
import tempfile
import unittest
import uuid
from datetime import date
from functools import partial
from pathlib import Path
from unittest.mock import patch

from coach_service import CoachService, call_openai
from planning_service import PlanningService, proposal_tool_for, PROPOSAL_TOOL
from multisport_fixture import candidate, MESSAGE, CONTEXT


class MultisportTransportTests(unittest.TestCase):
    def test_flat_schema_keeps_mixed_sports_and_does_not_mutate_template(self):
        original = copy.deepcopy(PROPOSAL_TOOL)
        tool = proposal_tool_for(CONTEXT)
        item = tool['parameters']['properties']['sessions']['items']
        self.assertNotIn('anyOf', json.dumps(tool))
        self.assertEqual(item['properties']['sport']['enum'], ['running','climbing','cycling'])
        self.assertEqual(len(item['properties']['date']['enum']), 7)
        self.assertEqual(PROPOSAL_TOOL, original)

    def test_raw_gateway_failure_then_retry_and_mixed_proposal_acceptance(self):
        with tempfile.TemporaryDirectory() as folder:
            context = {'kind':'test','profile':{'frequency':'2'}}
            planner = PlanningService(Path(folder)/'coach.sqlite3',lambda:context,clock=lambda:date(2026,11,15))
            service = CoachService(planner.database,'fake-key',provider=partial(call_openai,reasoning_effort='low'),
                                   context_provider=lambda:context,planner=planner)
            cid = service.create()['id']
            sent = []
            def transport(request, **kwargs):
                payload = json.loads(request.data)
                sent.append(payload)
                self.assertNotIn('anyOf',json.dumps(payload['tools']))
                # First request fails both attempts. Retry also starts badly,
                # then the fourth raw API response supplies the corrected week.
                result = {'status':'completed','model':'fixture','usage':{'input_tokens':10,'output_tokens':20},
                          'output':[{'type':'function_call','name':'propose_week',
                                     'arguments':json.dumps(candidate(broken=len(sent)<4))}]}
                return io.BytesIO(json.dumps(result).encode())
            with patch('coach_service.urllib.request.urlopen',side_effect=transport):
                failed = service.send(cid,str(uuid.uuid4()),MESSAGE)
                self.assertEqual(failed['planning']['status'],'blocked')
                self.assertEqual(planner.state()['proposals'],[])
                recovered = service.retry_proposal(cid,failed['request_id'],str(uuid.uuid4()))
                self.assertEqual(recovered['planning']['status'],'proposed')
                self.assertEqual(recovered['planning']['recovery_of'],failed['request_id'])
                self.assertEqual(recovered['output_tokens'],40)
                self.assertEqual(len(sent),4)
                self.assertEqual(planner.snapshot()['revision'],0)
                accepted = planner.decide(recovered['proposal_id'],'accept')
                self.assertEqual([(s['date'],s['sport']) for s in accepted['weeks'][1]['sessions']],
                                 [('2026-11-17','climbing'),('2026-11-20','running'),('2026-11-22','running')])
