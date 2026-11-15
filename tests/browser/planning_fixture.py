"""Isolated HTTP app with raw Responses transport fixtures; no external calls."""
import argparse
import io
import json
import sys
import tempfile
from datetime import date
from functools import partial
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT/'tests')]
from app_server import handler_class
from athlete_context import AthleteContext
from coach_service import CoachService, call_openai
from planning_service import PlanningService
from multisport_fixture import candidate

parser = argparse.ArgumentParser()
parser.add_argument('--port',type=int,required=True)
args = parser.parse_args()
with tempfile.TemporaryDirectory(prefix='guedin-multisport-') as folder:
    root = Path(folder)
    athlete = AthleteContext(root/'athlete.sqlite3',root/'missing.json',root/'missing-activities.sqlite3')
    state = athlete.state()
    athlete.save_athlete({'section':'profile','revision':state['revision'],'values':{'frequency':'2'}})
    planner = PlanningService(root/'coach.sqlite3',athlete.snapshot,clock=lambda:date(2026,11,15))
    service = CoachService(planner.database,'fixture-key',provider=partial(call_openai,reasoning_effort='low'),
                           context_provider=athlete.snapshot,planner=planner)
    calls = []
    def transport(request, **kwargs):
        sent = json.loads(request.data)
        assert 'anyOf' not in json.dumps(sent['tools'])
        calls.append(sent)
        body = {'status':'completed','model':'fixture-no-network','usage':{},
                'output':[{'type':'function_call','name':'propose_week',
                           'arguments':json.dumps(candidate(broken=len(calls)<4))}]}
        return io.BytesIO(json.dumps(body).encode())
    server = ThreadingHTTPServer(('127.0.0.1',args.port),handler_class(service,athlete))
    with patch('coach_service.urllib.request.urlopen',side_effect=transport):
        print('Isolated fixture ready',flush=True)
        try:
            server.serve_forever()
        finally:
            server.server_close()
