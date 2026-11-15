import json
import threading
import unittest
import urllib.error
import urllib.request
import uuid
from http.server import ThreadingHTTPServer

from app_server import handler_class
import test_analysis_service as fixtures


class AnalysisHttpTests(unittest.TestCase):
    def test_http_optional_debrief_analysis_receipt_week_and_discussion(self):
        f=fixtures.AnalysisTests();f.setUp();self.addCleanup(f.doCleanups)
        server=ThreadingHTTPServer(('127.0.0.1',0),handler_class(f.coach,f.athlete,calendar=f.calendar,analysis=f.service))
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        self.addCleanup(server.server_close);self.addCleanup(server.shutdown)
        base=f'http://127.0.0.1:{server.server_port}'
        def request(path,body=None,origin=None):
            req=urllib.request.Request(base+path,data=json.dumps(body).encode() if body is not None else None,
                headers={'Content-Type':'application/json','Origin':origin or base})
            with urllib.request.urlopen(req) as response:return json.load(response)
        self.assertTrue(request('/api/health')['analysis'])
        with urllib.request.urlopen(base+'/api/health') as checked:
            self.assertEqual(checked.headers['X-Frame-Options'],'DENY')
            self.assertIn("script-src 'self'",checked.headers['Content-Security-Policy'])
        self.assertEqual(request('/api/analysis')['new_count'],0)
        request('/api/activity-note',{'activity_id':'1','text':'Ressenti écrit.'})
        request('/api/analysis/review',{'activity_id':'1','status':'debriefed','question':'Ma régularité ?'})
        self.assertEqual(f.calls,[])
        body={'kind':'activity','target':'1','question':'Ma régularité ?','request_id':str(uuid.uuid4())}
        with self.assertRaises(urllib.error.HTTPError) as denied:request('/api/analysis/generate',body,origin='https://evil.example')
        self.assertEqual(denied.exception.code,403)
        result=request('/api/analysis/generate',body)
        self.assertEqual(request('/api/analysis/generate',body),result)
        self.assertEqual(len(f.calls),1)
        self.assertEqual(request('/api/analysis/activity/1')['analyses'][0]['text'],result['text'])
        receipt=request('/api/analysis/receipt/'+result['request_id'])
        self.assertEqual(receipt['analysis_request']['activity']['note']['text'],'Ressenti écrit.')
        for private in ('private-name','Latitude','test-key'):self.assertNotIn(private,json.dumps(receipt))
        request('/api/analysis/review',{'activity_id':'1','status':'skipped'})
        self.assertEqual(request('/api/analysis/week/2026-11-02')['evidence']['totals']['activity_count'],1)
        discussion=request('/api/analysis/discuss',{'request_id':result['request_id']})
        self.assertEqual(request('/api/analysis/discuss',{'request_id':result['request_id']})['id'],discussion['id'])
        self.assertEqual(request('/api/analysis/discussion/'+discussion['id'])['question'],'Ma régularité ?')
        request('/api/messages',{'conversation_id':discussion['id'],'request_id':str(uuid.uuid4()),'message':'Approfondissons.'})
        self.assertIn('focused_analysis',f.calls[-1])
        prepared=request('/api/analysis/prepare-week',{'week':'2026-11-02','mode':'next'})
        self.assertEqual(prepared['target_week'],'2026-11-09')
        self.assertIn('training_history',request('/api/context'))
        self.assertEqual(len(request('/api/history')['weeks']),8)
