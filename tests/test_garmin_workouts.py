import copy
import json
import tempfile
import threading
import unittest
from datetime import date
from pathlib import Path

from coach_service import CoachError
from garmin_workouts import GarminWorkouts, build_workout, session_key, verify_workout, target,short_workout_name,digest
from planning_service import PlanningService
from test_planning_service import proposal


class FakeGarmin:
    def __init__(self):
        self.library = {}
        self.uploads = self.pushes = 0
        self.lose_create = self.lose_push = self.corrupt = False
        self.before_push = None

    def get_devices(self):
        return [{'productDisplayName': 'Forerunner 955', 'deviceId': 123}]

    def get_workouts(self, start=0, limit=100):
        return list(self.library.values())[start:start+limit]

    def upload_workout(self, payload):
        self.uploads += 1
        item = copy.deepcopy(payload) | {'workoutId': self.uploads}
        self.library[self.uploads] = item
        if self.lose_create:
            self.lose_create = False
            raise TimeoutError('private provider URL and tokens must not leak')
        return item

    def get_workout_by_id(self, workout_id):
        result = copy.deepcopy(self.library[workout_id])
        if self.corrupt:
            result['workoutSegments'][0]['workoutSteps'][1]['endConditionValue'] += 1
        if self.before_push:
            self.before_push()
            self.before_push = None
        return result

    def push_workout_to_device(self, workout_id, device_id):
        self.pushes += 1
        if self.lose_push:
            raise TimeoutError('sensitive-url')
        return {}


class GarminWorkoutTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.planner = PlanningService(self.root/'planning.sqlite3', lambda: {}, clock=lambda: date(2026,11,1))
        self.s = proposal()['sessions'][0]
        self.s['blocks'][1]['target'] = "Allure seuil 4'30/km"
        with self.planner.connect() as db:
            db.execute('INSERT INTO planning_weeks (week_start,sessions_json,updated,proposal_id) VALUES (?,?,?,?)',
                ('2026-11-02',json.dumps([self.s]),'2026-11-01','accepted-test'))
        self.key = session_key(self.planner.snapshot()['weeks'][1]['sessions'][0])
        self.client = FakeGarmin()
        self.service = GarminWorkouts(self.root/'transfers.sqlite3',self.planner,client_factory=lambda:self.client)

    def preview(self):
        return self.service.preview(self.key)

    def send(self):
        return self.service.send(self.key,self.preview()['preview_hash'])

    def test_preview_does_not_connect_or_write_and_preserves_59_minutes(self):
        p=self.preview()
        self.assertEqual(self.client.uploads,0)
        self.assertEqual(self.service.receipts(),[])
        self.assertEqual(len(p['steps']),7)
        self.assertEqual(sum(s['seconds'] for s in p['steps']),3540)
        self.assertEqual([s['label'] for s in p['steps']].count('Récupération entre fractions'),2)
        self.assertTrue(p['steps'][1]['numeric_target'])

    def test_watch_pace_policy_blocks_legacy_workout_before_garmin(self):
        self.planner.require_running_pace = True
        with self.assertRaisesRegex(CoachError, 'Allures à compléter.*Échauffement.*Récupération.*Retour au calme'):
            self.preview()
        with self.assertRaisesRegex(CoachError, 'Allures à compléter'):
            self.service.send(self.key, 'old-preview-hash')
        self.assertEqual(self.service.receipts(), [])
        self.assertEqual((self.client.uploads, self.client.pushes), (0, 0))

    def test_corrected_tempo_has_pace_alerts_on_every_step_and_keeps_loop(self):
        self.planner.require_running_pace = True
        self.s['blocks'][0]['target'] = '5:40–6:00 min/km'
        self.s['blocks'][1].update(target='4:30–4:40 min/km', recovery_target='6:00–6:20 min/km')
        self.s['blocks'][2]['target'] = '5:50–6:10 min/km'
        with self.planner.connect() as db:
            db.execute('UPDATE planning_weeks SET sessions_json=?', (json.dumps([self.s]),))
        self.key = session_key(self.planner.snapshot()['weeks'][1]['sessions'][0])
        preview = self.preview()
        self.assertTrue(all(step['numeric_target'] for step in preview['steps']))
        self.service.send(self.key, preview['preview_hash'])
        payload = self.client.library[1]
        warmup, loop, cooldown = payload['workoutSegments'][0]['workoutSteps']
        self.assertEqual(loop['numberOfIterations'], 3)
        self.assertTrue(loop['skipLastRestStep'])
        work, recovery = loop['workoutSteps']
        for step in (warmup, work, recovery, cooldown):
            self.assertEqual(step['targetType']['workoutTargetTypeKey'], 'pace.zone')
        self.assertAlmostEqual(work['targetValueOne'], 1000 / 280)
        self.assertAlmostEqual(work['targetValueTwo'], 1000 / 270)

    def test_distance_fractions_and_pace_are_not_replaced_with_estimated_time(self):
        s=copy.deepcopy(self.s)
        s['title']='2 × 3 km spécifique'
        s['blocks'][1].update(seconds=None,distance_m=3000,phase='work',repeat=2,target='4:18–4:22/km')
        for b in s['blocks']:
            b.setdefault('distance_m',None)
            b.setdefault('phase','warmup' if 'Échauffement' in b['label'] else 'cooldown')
        value=build_workout(s)
        steps=value['payload']['workoutSegments'][0]['workoutSteps']
        work=steps[1]['workoutSteps'][:1]
        self.assertEqual(steps[1]['numberOfIterations'],2)
        self.assertEqual(work[0]['endCondition']['conditionTypeKey'],'distance')
        self.assertEqual(work[0]['endConditionValue'],3000)
        self.assertAlmostEqual(work[0]['targetValueOne'],1000/262)
        self.assertAlmostEqual(work[0]['targetValueTwo'],1000/258)
        self.assertEqual(len(steps),3)
        self.assertEqual(len(value['steps']),5)

    def test_repeated_send_and_restart_do_not_create_or_push_twice(self):
        receipt=self.send()
        self.assertEqual(receipt['state'],'queued')
        self.assertFalse(receipt['watch_received'])
        restarted=GarminWorkouts(self.service.database,self.planner,client_factory=lambda:self.client)
        self.assertEqual(restarted.send(self.key,self.preview()['preview_hash']),receipt)
        self.assertEqual((self.client.uploads,self.client.pushes),(1,1))
        self.assertEqual(restarted.confirm_received(self.key)['received_source'],'Confirmation utilisateur')

    def test_lost_create_response_reconciles_library_without_duplicate(self):
        self.client.lose_create=True
        with self.assertRaises(CoachError) as error:self.send()
        self.assertNotIn('private',str(error.exception))
        self.assertEqual(self.service.get(self.key)['state'],'uncertain_create')
        self.assertEqual(self.send()['state'],'queued')
        self.assertEqual((self.client.uploads,self.client.pushes),(1,1))

    def test_uncertain_missing_creation_is_not_recreated(self):
        p=self.preview()
        self.service.save({'session_key':self.key,'date':self.s['date'],'title':self.s['title'],
            'workout_name':p['workout_name'],'preview_hash':p['preview_hash'],'state':'creating','format_version':p['format_version']})
        with self.assertRaisesRegex(CoachError,'incertaine'):self.send()
        self.assertEqual(self.client.uploads,0)

    def test_lost_push_response_cannot_trigger_a_second_push(self):
        self.client.lose_push=True
        with self.assertRaises(CoachError):self.send()
        with self.assertRaisesRegex(CoachError,'incertain'):self.send()
        self.assertEqual((self.client.uploads,self.client.pushes),(1,1))
        self.assertEqual(self.service.confirm_received(self.key)['state'],'received')

    def test_readback_mismatch_blocks_push_and_can_resume_after_readback_fixed(self):
        self.client.corrupt=True
        with self.assertRaisesRegex(CoachError,'diffère'):self.send()
        self.assertEqual(self.client.pushes,0)
        self.client.corrupt=False
        self.send()
        self.assertEqual(self.client.uploads,1)

    def test_changed_preview_or_calendar_blocks_write(self):
        with self.assertRaises(CoachError):self.service.send(self.key,'stale-hash')
        self.assertEqual(self.client.uploads,0)
        self.client.before_push=lambda:self.clear_plan()
        with self.assertRaisesRegex(CoachError,'plus dans le programme'):self.send()
        self.assertEqual(self.client.pushes,0)

    def clear_plan(self):
        with self.planner.connect() as db:db.execute('UPDATE planning_weeks SET sessions_json=?',('[]',))

    def test_no_implicit_sport_conversion_and_no_loss_of_unknown_numeric_targets(self):
        s=copy.deepcopy(self.s);s['sport']='climbing'
        with self.assertRaises(CoachError):build_workout(s)
        for text in ('90 % VMA',"4'70/km",'150 bpm et 180 bpm et 190 bpm','À définir'):
            with self.subTest(target=text),self.assertRaises(CoachError):target(text)
        self.assertEqual(target('Trot facile')['targetType']['workoutTargetTypeId'],1)
        self.assertEqual(target('150–160 bpm')['targetValueTwo'],160)
        self.assertEqual(target('FC Z2')['zoneNumber'],2)

    def test_network_operations_are_serialized(self):
        self.service.lock.acquire()
        try:
            with self.assertRaisesRegex(CoachError,'déjà en cours'):self.send()
        finally:self.service.lock.release()

    def test_native_loop_keeps_three_efforts_but_only_two_recoveries(self):
        value=build_workout(self.s)
        steps=value['payload']['workoutSegments'][0]['workoutSteps']
        self.assertEqual([s['type'] for s in steps],['ExecutableStepDTO','RepeatGroupDTO','ExecutableStepDTO'])
        loop=steps[1]
        self.assertEqual(loop['numberOfIterations'],3)
        self.assertIs(loop['skipLastRestStep'],True)
        work,recovery=loop['workoutSteps']
        self.assertEqual((work['endConditionValue'],recovery['endConditionValue']),(600,120))
        self.assertEqual(work['targetType']['workoutTargetTypeKey'],'pace.zone')
        self.assertEqual(steps[0]['endConditionValue']+3*work['endConditionValue']+2*recovery['endConditionValue']+steps[2]['endConditionValue'],3540)
        self.assertEqual(value['structure'][1]['repetitions'],3)

    def test_loop_without_recovery_does_not_skip_the_last_effort(self):
        s=copy.deepcopy(self.s);s['blocks'][1]['recovery_seconds']=0
        value=build_workout(s)
        loop=value['payload']['workoutSegments'][0]['workoutSteps'][1]
        self.assertEqual(len(loop['workoutSteps']),1)
        self.assertIs(loop['skipLastRestStep'],False)
        self.assertEqual(sum(s['seconds'] for s in value['steps']),3300)

    def test_readback_checks_loop_count_last_recovery_and_nested_targets(self):
        payload=build_workout(self.s)['payload']
        for change in ('count','recovery','target'):
            with self.subTest(change=change):
                stored=copy.deepcopy(payload)
                group=stored['workoutSegments'][0]['workoutSteps'][1]
                if change=='count':group['numberOfIterations']=4
                if change=='recovery':group.pop('skipLastRestStep')
                if change=='target':group['workoutSteps'][0]['targetValueOne']+=0.1
                with self.assertRaises(CoachError):verify_workout(stored,payload)
        verify_workout(copy.deepcopy(payload),payload)

    def test_old_receipt_resumes_its_original_flat_format_without_new_duplicate(self):
        old=build_workout(self.s,format_version=1)
        self.service.save({'session_key':self.key,'date':self.s['date'],'title':self.s['title'],
            'workout_name':old['payload']['workoutName'],'preview_hash':old['preview_hash'],'state':'prepared','watch_received':False})
        self.assertEqual(self.preview()['format_version'],1)
        receipt=self.send()
        stored=self.client.library[receipt['workout_id']]
        self.assertTrue(all(s['type']=='ExecutableStepDTO' for s in stored['workoutSegments'][0]['workoutSteps']))
        restarted=GarminWorkouts(self.service.database,self.planner,client_factory=lambda:self.client)
        self.assertEqual(restarted.send(self.key,old['preview_hash']),receipt)
        self.assertEqual((self.client.uploads,self.client.pushes),(1,1))

    def test_short_names_use_category_and_day_month_and_remain_within_fifteen_characters(self):
        for category,code in [('ef','EF'),('long','SL'),('threshold','SEUIL'),('specific','AS'),('vo2','VO2'),('recovery','REC'),('other','CAP')]:
            session={**self.s,'category':category,'title':'Séance de course'}
            self.assertEqual(short_workout_name(session),f'{code} 03/11')
            self.assertLessEqual(len(short_workout_name(session,99)),15)
        for title,code in [('Spécifique 10 km','AS10'),('AS21','AS21'),('Allure semi-marathon','AS21'),('Allure marathon','AS42')]:
            self.assertEqual(short_workout_name({**self.s,'category':'specific','title':title}),code+' 03/11')
        value=build_workout(self.s)
        self.assertEqual(value['payload']['workoutName'],'SEUIL 03/11')
        self.assertIn(self.key,value['payload']['description'])
        self.assertIn('2026-11-03',value['payload']['description'])

    def test_old_loop_receipt_keeps_its_original_name_hash_and_structure(self):
        old=build_workout(self.s,format_version=2)
        self.assertEqual(old['preview_hash'],digest(['running-transfer-v2-loops',old['payload']]))
        self.service.save({'session_key':self.key,'date':self.s['date'],'title':self.s['title'],'format_version':2,
            'workout_name':old['payload']['workoutName'],'preview_hash':old['preview_hash'],'state':'prepared','watch_received':False})
        self.assertTrue(self.preview()['workout_name'].startswith('GR2 '))
        receipt=self.send()
        self.assertEqual(receipt['workout_name'],old['payload']['workoutName'])
        self.assertEqual(self.client.library[receipt['workout_id']]['workoutSegments'][0]['workoutSteps'][1]['type'],'RepeatGroupDTO')

    def test_changed_session_same_day_gets_versioned_name_and_lost_response_resumes_without_duplicate(self):
        first=self.send()
        changed=copy.deepcopy(self.s);changed['notes']='Consigne ajustée par le coach.'
        with self.planner.connect() as db:db.execute('UPDATE planning_weeks SET sessions_json=? WHERE week_start=?',(json.dumps([changed]),'2026-11-02'))
        self.key=session_key(self.planner.snapshot()['weeks'][1]['sessions'][0])
        p=self.preview();self.assertEqual(p['workout_name'],'SEUIL 03/11 v2')
        self.client.lose_create=True
        with self.assertRaises(CoachError):self.send()
        self.service=GarminWorkouts(self.service.database,self.planner,client_factory=lambda:self.client)
        self.assertEqual(self.preview()['workout_name'],p['workout_name'])
        second=self.send()
        self.assertNotEqual(first['workout_id'],second['workout_id'])
        self.assertEqual((self.client.uploads,self.client.pushes),(2,2))

    def test_same_name_of_an_unrelated_garmin_workout_blocks_transfer_instead_of_overwriting(self):
        other=copy.deepcopy(build_workout(self.s)['payload']);other.update(workoutId=99,description='Entraînement personnel sans lien avec cette séance.')
        self.client.library[99]=other
        with self.assertRaisesRegex(CoachError,'nom court'):self.send()
        self.assertEqual((self.client.uploads,self.client.pushes),(0,0))

    def test_reconciliation_reads_details_when_the_library_omits_descriptions(self):
        self.client.lose_create=True
        with self.assertRaises(CoachError):self.send()
        self.client.get_workouts=lambda start=0,limit=100:[{k:v for k,v in item.items() if k!='description'} for item in list(self.client.library.values())[start:start+limit]]
        self.assertEqual(self.send()['state'],'queued')
        self.assertEqual((self.client.uploads,self.client.pushes),(1,1))

    def test_readback_rejects_different_identity_even_with_same_name_and_blocks(self):
        payload=build_workout(self.s)['payload'];stored=copy.deepcopy(payload)
        stored['description']='[GR3:'+'0'*64+']'
        with self.assertRaisesRegex(CoachError,'référence'):verify_workout(stored,payload)


if __name__=='__main__':unittest.main()
