"""Create and queue one simple Garmin test workout; preview by default."""

import argparse
from datetime import datetime
import json
import logging
from pathlib import Path
from zoneinfo import ZoneInfo

from garminconnect import Garmin

ROOT = Path(__file__).resolve().parent
RECEIPT = ROOT / '.local' / 'test-workout-receipt.json'
NAME = 'TEST APP 3 MIN 31-10'
SPORT = {'sportTypeId': 1, 'sportTypeKey': 'running', 'displayOrder': 1}


def payload():
    steps = []
    for order, (kind_id, kind, description) in enumerate([
        (1, 'warmup', 'Test : 1 min tres facile'),
        (3, 'interval', 'Test : 1 min libre, sans objectif'),
        (2, 'cooldown', 'Test : 1 min retour au calme'),
    ], start=1):
        steps.append({
            'type': 'ExecutableStepDTO', 'stepOrder': order,
            'stepType': {'stepTypeId': kind_id, 'stepTypeKey': kind, 'displayOrder': order},
            'endCondition': {'conditionTypeId': 2, 'conditionTypeKey': 'time',
                             'displayOrder': 2, 'displayable': True},
            'endConditionValue': 60.0,
            'targetType': {'workoutTargetTypeId': 1, 'workoutTargetTypeKey': 'no.target',
                           'displayOrder': 1},
            'description': description,
        })
    return {
        'workoutName': NAME,
        'description': 'Test technique de transfert. 3 minutes sans cible allure ou cardio.',
        'sportType': SPORT, 'estimatedDurationInSecs': 180,
        'workoutSegments': [{'segmentOrder': 1, 'sportType': SPORT, 'workoutSteps': steps}],
    }


def save_receipt(receipt):
    RECEIPT.parent.mkdir(parents=True, exist_ok=True)
    RECEIPT.write_text(json.dumps(receipt, ensure_ascii=False, indent=2), encoding='utf-8')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--send', action='store_true', help='Creer puis envoyer le test autorise.')
    args = parser.parse_args()
    if not args.send:
        print(json.dumps(payload(), ensure_ascii=False, indent=2))
        return 0
    logging.disable(logging.CRITICAL)
    receipt = {'name': NAME, 'watch_received': None}
    try:
        if RECEIPT.exists():
            receipt = json.loads(RECEIPT.read_text(encoding='utf-8'))
            if receipt.get('queued_at_paris'):
                print('Envoi deja accepte : aucune nouvelle creation ni nouvel envoi.')
                print(json.dumps(receipt, ensure_ascii=True))
                return 0
        client = Garmin(retry_attempts=1)
        client.login(str(ROOT / '.local' / 'garmin-tokens'))
        devices = [d for d in client.get_devices()
                   if 'forerunner 955' in d.get('productDisplayName', '').lower()]
        if len(devices) != 1:
            raise ValueError('Unique Forerunner 955 not found')
        device_id = devices[0]['deviceId']
        workout_id = receipt.get('workout_id')
        if not workout_id:
            # Reconcile an uncertain previous creation before issuing another POST.
            matches = []
            for start in range(0, 10000, 100):
                workouts = client.get_workouts(start=start, limit=100)
                matches.extend(w for w in workouts if w.get('workoutName') == NAME)
                if len(workouts) < 100:
                    break
            else:
                raise ValueError('Workout library too large to reconcile safely')
            if len(matches) > 1:
                raise ValueError('Duplicate test names require manual reconciliation')
            if matches:
                workout_id = matches[0]['workoutId']
            else:
                workout_id = client.upload_workout(payload())['workoutId']
            receipt['workout_id'] = workout_id
            save_receipt(receipt)
        stored = client.get_workout_by_id(workout_id)
        steps = stored['workoutSegments'][0]['workoutSteps']
        if (stored['workoutName'] != NAME or len(steps) != 3
                or any(s.get('endConditionValue') != 60 for s in steps)):
            raise ValueError('Stored workout does not match expected test')
        receipt['connect_verified'] = True
        save_receipt(receipt)
        result = client.push_workout_to_device(workout_id=workout_id, device_id=device_id)
        receipt['queued_at_paris'] = datetime.now(ZoneInfo('Europe/Paris')).isoformat(timespec='seconds')
        receipt['device_model'] = 'Forerunner 955'
        receipt['push_response_type'] = type(result).__name__
        save_receipt(receipt)
        print('Seance verifiee dans Connect ; requete de transfert acceptee.')
        print(json.dumps(receipt, ensure_ascii=True))
        print('Reception sur la montre a confirmer apres synchronisation.')
        return 0
    except Exception as exc:
        print(f'Echec ({type(exc).__name__}). Details sensibles masques.')
        print('Consulter le recu local avant toute nouvelle tentative pour eviter les doublons.')
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
