import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from datetime import date
from http.server import ThreadingHTTPServer
from pathlib import Path

from app_server import handler_class, LocalAppServer
from athlete_context import AthleteContext
from activity_calendar import ActivityCalendar
from coach_service import CoachService
from garmin_workouts import GarminWorkouts
from planning_service import PlanningService
from test_garmin_workouts import FakeGarmin
from test_planning_service import proposal


class GarminHttpTests(unittest.TestCase):
    def test_local_app_port_is_exclusive_even_against_a_reusing_http_server(self):
        from http.server import SimpleHTTPRequestHandler
        with LocalAppServer(('127.0.0.1',0),SimpleHTTPRequestHandler) as server:
            with self.assertRaises(OSError):
                with ThreadingHTTPServer(server.server_address,SimpleHTTPRequestHandler):
                    self.fail('Two servers must never share the application port')

    def test_real_http_preview_send_idempotence_confirm_and_origins(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            athlete=AthleteContext(root/'athlete.sqlite3',root/'profile.json',root/'activities.sqlite3')
            planner=PlanningService(root/'plan.sqlite3',athlete.snapshot,clock=lambda:date(2026,11,1))
            session=proposal()['sessions'][0];session['blocks'][1]['target']='4:30/km'
            with planner.connect() as db:
                db.execute('INSERT INTO planning_weeks (week_start,sessions_json,updated,proposal_id) VALUES (?,?,?,?)',('2026-11-02',json.dumps([session]),'now','test'))
            client=FakeGarmin()
            workouts=GarminWorkouts(root/'integration.sqlite3',planner,client_factory=lambda:client)
            calendar=ActivityCalendar(workouts.database,planner,athlete)
            coach=CoachService(root/'plan.sqlite3','test-key',context_provider=athlete.snapshot,planner=planner)
            server=ThreadingHTTPServer(('127.0.0.1',0),handler_class(coach,athlete,workouts=workouts,calendar=calendar))
            thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
            base=f'http://127.0.0.1:{server.server_port}'
            def request(path,body=None,origin=None):
                req=urllib.request.Request(base+path,data=json.dumps(body).encode() if body is not None else None,
                    headers={'Content-Type':'application/json','Origin':origin or base})
                with urllib.request.urlopen(req) as response:return json.load(response)
            try:
                planning=request('/api/planning')
                key=planning['weeks'][1]['sessions'][0]['session_key']
                self.assertEqual(planning['calendar']['activities'],[])
                with self.assertRaises(urllib.error.HTTPError) as denied:
                    request('/api/garmin/send',{'session_key':key},origin='https://evil.example')
                self.assertEqual(denied.exception.code,403)
                p=request('/api/garmin/preview',{'session_key':key})
                self.assertEqual(client.uploads,0)
                body={'session_key':key,'preview_hash':p['preview_hash']}
                first=request('/api/garmin/send',body)
                self.assertEqual(request('/api/garmin/send',body),first)
                self.assertEqual(request('/api/planning')['garmin_transfers'][0]['state'],'queued')
                self.assertEqual(request('/api/garmin/received',{'session_key':key,'received':True})['state'],'received')
                self.assertEqual((client.uploads,client.pushes),(1,1))
                self.assertNotIn('test-key',json.dumps(planning))
            finally:
                server.shutdown();server.server_close();thread.join()
