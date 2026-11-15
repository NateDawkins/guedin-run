import io
import json
import unittest
import tempfile
from pathlib import Path
from unittest.mock import patch

from coach_service import call_openai,CoachService,CoachError
from planning_service import proposal_tool_for, PROPOSAL_TOOL


class Response(io.BytesIO):
    def __enter__(self): return self
    def __exit__(self, *args): self.close()


class CoachGatewayTests(unittest.TestCase):
    def test_activity_analysis_uses_specific_prompt_without_calendar_tools(self):
        response={'status':'completed','model':'test','usage':{},'output':[{'type':'message','content':[{'type':'output_text','text':'Analyse de test.'}]}]}
        with patch('coach_service.urllib.request.urlopen',return_value=Response(json.dumps(response).encode())) as request:
            call_openai('test-key','test-model',[{'role':'user','content':'Ma régularité ?'}],{'analysis_request':{'kind':'activity'},'planning':{}})
            body=json.loads(request.call_args.args[0].data)
        self.assertNotIn('tools',body)
        self.assertIn('post-activity-v7-minute-context',body['instructions'])
        self.assertFalse(body['store'])
        self.assertNotIn('reasoning',body)

    def test_guedin_voice_reaches_chat_plans_and_both_analysis_kinds(self):
        from coach_service import VOICE_INSTRUCTIONS
        response={'status':'completed','output':[{'type':'message','content':[{'type':'output_text','text':'Test.'}]}]}
        contexts=[{}, {'planning':{}}, {'analysis_request':{'kind':'activity'}}, {'analysis_request':{'kind':'week'}}]
        for context in contexts:
            with self.subTest(context=context), patch('coach_service.urllib.request.urlopen',return_value=Response(json.dumps(response).encode())) as request:
                call_openai('test-key','test-model',[{'role':'user','content':'Question test.'}],context)
                body=json.loads(request.call_args.args[0].data)
                self.assertEqual(body['instructions'].count(VOICE_INSTRUCTIONS),1)
                self.assertEqual('tools' in body,'planning' in context)

    def test_terra_low_sends_explicit_reasoning_with_structured_calendar_tools(self):
        response={'status':'completed','model':'gpt-6.1-terra','usage':{},'output':[{'type':'message','content':[{'type':'output_text','text':'Réponse test.'}]}]}
        with patch('coach_service.urllib.request.urlopen',return_value=Response(json.dumps(response).encode())) as request:
            call_openai('test-key','gpt-6.1-terra',[{'role':'user','content':'Prépare la semaine'}],{'planning':{}},reasoning_effort='low')
            body=json.loads(request.call_args.args[0].data)
        self.assertEqual(body['reasoning'],{'effort':'low'})
        self.assertEqual(body['model'],'gpt-6.1-terra')
        self.assertEqual(body['tools'][0]['name'],'propose_week')
        self.assertFalse(body['store'])

    def test_default_service_binds_low_reasoning_to_the_real_gateway(self):
        response={'status':'completed','model':'gpt-6.1-terra','usage':{},'output':[{'type':'message','content':[{'type':'output_text','text':'Analyse test.'}]}]}
        with tempfile.TemporaryDirectory() as folder:
            service=CoachService(Path(folder)/'test.sqlite3','test-key')
            with patch('coach_service.urllib.request.urlopen',return_value=Response(json.dumps(response).encode())) as request:
                result=service.recorded_call('test',1,'test',[],{'analysis_request':{}})
                body=json.loads(request.call_args.args[0].data)
            self.assertEqual(service.reasoning_effort,'low')
            self.assertEqual(body['reasoning'],{'effort':'low'})
            self.assertNotIn('tools',body)
            self.assertEqual(result['reasoning_effort'],'low')

    def test_cached_attempt_is_not_reused_under_a_different_reasoning_effort(self):
        with tempfile.TemporaryDirectory() as folder:
            db=Path(folder)/'test.sqlite3';calls=[]
            def provider(*args):calls.append(args);return {'text':'Test','model':'gpt-6.1-terra','usage':{}}
            first=CoachService(db,'test-key',provider=provider,reasoning_effort='low')
            first.recorded_call('same',1,'thread',[],{})
            changed=CoachService(db,'test-key',provider=provider,reasoning_effort='medium')
            with self.assertRaises(CoachError) as conflict:changed.recorded_call('same',1,'thread',[],{})
            self.assertEqual(conflict.exception.status,409)
            self.assertEqual(len(calls),1)

    def test_schema_limits_dates_running_availability_and_nonempty_blocks(self):
        context={'planning':{'today':'2026-11-01','weeks':[{'week_start':'2026-10-26'},{'week_start':'2026-11-02'}]},
            'planning_request':{'blocked_running_weekdays':[3,4]}}
        tool=proposal_tool_for(context)
        session=tool['parameters']['properties']['sessions']['items']
        self.assertNotIn('anyOf',session)
        self.assertEqual(session['properties']['sport']['enum'],['running','climbing','cycling'])
        self.assertIn('2026-11-06',session['properties']['date']['enum'])
        self.assertNotIn('2026-11-09',session['properties']['date']['enum'])
        self.assertNotIn('2026-10-31',session['properties']['date']['enum'])
        self.assertEqual(session['properties']['blocks']['minItems'],1)
        import re
        dates=json.loads(re.search(r'Dates autorisées par sport : (\{.*\})\.',tool['description']).group(1))
        self.assertNotIn('2026-11-06',dates['running'])
        self.assertIn('2026-11-06',dates['climbing'])
        self.assertNotIn('enum',PROPOSAL_TOOL['parameters']['properties']['week_start'])

    def test_repair_forces_function_and_sends_the_actual_candidate(self):
        candidate = {'week_start':'2026-11-02','sessions':[],'summary':'fixture'}
        context = {'kind':'test','planning':{},'proposal_repair':{'candidate':candidate,'errors':[{'date':'2026-11-03','error':'Répétitions différentes'}]}}
        response = {'status':'completed','model':'test','usage':{'input_tokens':20},'output':[
            {'type':'function_call','name':'propose_week','arguments':json.dumps(candidate)}]}
        with patch('coach_service.urllib.request.urlopen',return_value=Response(json.dumps(response).encode())) as request:
            result=call_openai('test-key','test-model',[{'role':'user','content':'Reprendre la semaine'}],context)
            body=json.loads(request.call_args.args[0].data)
        self.assertEqual(body['tool_choice'],{'type':'function','name':'propose_week'})
        self.assertFalse(body['parallel_tool_calls'])
        properties=body['tools'][0]['parameters']['properties']['sessions']['items']['properties']
        self.assertIn('name',properties)
        self.assertNotIn('title',properties)
        self.assertIn(json.dumps(candidate,ensure_ascii=False),body['input'][0]['content'])
        self.assertEqual(result['proposal'],candidate)

    def test_truncated_tool_call_is_not_a_partial_program(self):
        response={'status':'incomplete','usage':{'input_tokens':20,'output_tokens':30},'output':[
            {'type':'function_call','name':'propose_week','arguments':'{"week_start":'}]}
        with patch('coach_service.urllib.request.urlopen',return_value=Response(json.dumps(response).encode())):
            result=call_openai('test-key','test-model',[{'role':'user','content':'Prépare la semaine'}],{'kind':'test','planning':{}})
        self.assertTrue(result['truncated'])
        self.assertIsNone(result['proposal'])
        self.assertIn('interrompue',result['text'])
        self.assertEqual(result['usage']['output_tokens'],30)
