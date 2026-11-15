"""Opt-in paid integration check. Never discovered by unittest; fictitious data only.

Run explicitly: .\\.venv\\Scripts\\python.exe tests/check_multisport_live.py --live
At most two API calls, no Garmin calls and no writes to personal databases.
"""
import argparse
import copy
import json
import os
import sys
import tempfile
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from dotenv import load_dotenv
from coach_service import call_openai, DEFAULT_COACH_MODEL
from planning_service import PlanningService
from proposal_pipeline import prepare_model_proposal
from multisport_fixture import CONTEXT, MESSAGE


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live',action='store_true',help='Authorize two paid API calls with synthetic data')
    args = parser.parse_args()
    if not args.live:
        parser.error('--live is required; this check uses API credit')
    load_dotenv(ROOT/'.env')
    key = os.getenv('OPENAI_API_KEY','').strip()
    if not key:
        parser.error('Configure OPENAI_API_KEY locally')
    results = []
    with tempfile.TemporaryDirectory() as folder:
        planner = PlanningService(Path(folder)/'test.sqlite3',lambda:{},clock=lambda:date(2026,11,15))
        for index in range(2):
            context = copy.deepcopy(CONTEXT)
            context['proposal_repair'] = {'candidate':{},'errors':[], 'instruction':MESSAGE}
            result = call_openai(key,os.getenv('OPENAI_COACH_MODEL',DEFAULT_COACH_MODEL),
                                 [{'role':'user','content':MESSAGE}],context,reasoning_effort='low')
            assert not result.get('truncated'), 'Incomplete generation'
            prepared,_ = prepare_model_proposal(result['proposal'],constraints=CONTEXT['planning_request'])
            value = planner.validate(prepared,CONTEXT['planning_request'])
            actual = [(s['date'],s['sport']) for s in value['sessions']]
            assert actual == [('2026-11-17','climbing'),('2026-11-20','running'),('2026-11-22','running')], actual
            results.append({'trial':index+1,'valid':True,'sessions':actual,'usage':result.get('usage',{})})
            print(json.dumps(results[-1]),flush=True)
    (ROOT/'.local').mkdir(exist_ok=True)
    (ROOT/'.local/multisport-live-check.json').write_text(json.dumps(results,indent=2),encoding='utf-8')


if __name__ == '__main__':
    main()
