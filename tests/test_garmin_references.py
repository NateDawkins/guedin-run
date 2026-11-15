import json
import threading
import unittest
import urllib.error
import urllib.request
from datetime import date,datetime,timedelta,timezone

from app_server import handler_class
from coach_service import CoachError,CoachService
from garmin_references import GarminReferences,normalize_references,threshold_pace
from http.server import ThreadingHTTPServer
import test_athlete_context as fixture


DAY=date(2026,11,2)


def resources():
    return {'zones':[{'sport':'DEFAULT','trainingMethod':'HR_MAX','maxHeartRateUsed':200,
        'restingHeartRateUsed':70,'lactateThresholdHeartRateUsed':180,
        **{f'zone{z}Floor':v for z,v in enumerate([100,120,140,160,180],1)},
        'privateUserId':'must-not-copy'}],
        'threshold':[{'heartRate':180,'calendarDate':'2026-11-01T10:00:00','userProfilePK':123},
                     {'speed':.38333226,'calendarDate':'2026-10-09T19:00:00','userProfilePK':123}],
        'vo2':{'generic':{'calendarDate':'2026-11-02','vo2MaxPreciseValue':55.6,'vo2MaxValue':56},
               'cycling':{'vo2MaxValue':90}},
        'rest':[{'calendarDate':f'2026-10-{d}','value':v} for d,v in [(29,50),(30,52),(31,54)]]}


class FakeGarmin:
    garmin_connect_biometric_url='/biometric-service/biometric'
    def __init__(self,data=None):self.data=data or resources();self.calls=[]
    def get_heart_rate_zones_v2(self,generate_defaults=False):
        self.calls.append(('zones',generate_defaults));return self.data['zones']
    def connectapi(self,path):
        assert path.endswith('/latestLactateThreshold');self.calls.append(('threshold',path));return self.data['threshold']
    def get_max_metrics_latest(self,day):self.calls.append(('vo2',day));return self.data['vo2']
    def get_rhr_daily(self,start,end):self.calls.append(('rest',start,end));return self.data['rest']


class GarminReferenceTests(unittest.TestCase):
    def setUp(self):
        f=fixture.AthleteContextTests();f.setUp();self.addCleanup(f.doCleanups)
        self.athlete,self.root=f.store,f.root
        self.client=FakeGarmin();self.lock=threading.Lock()
        self.service=GarminReferences(self.athlete,self.lock,lambda:self.client,lambda:DAY)

    def test_read_preview_does_not_change_profile_or_use_identifiers_and_protects_manual_values(self):
        state=self.athlete.state()
        self.athlete.save_athlete({'section':'profile','revision':state['revision'],'values':{'threshold':'4:20','max_hr':'195','max_hr_source':'measured_test'}})
        before=self.athlete.state();preview=self.service.preview()
        self.assertEqual(self.athlete.state(),before)
        groups={g['key']:g for g in preview['groups']}
        self.assertFalse(groups['max_hr']['selected_by_default'])
        self.assertFalse(groups['threshold']['selected_by_default'])
        self.assertTrue(groups['resting_hr']['selected_by_default'])
        self.assertEqual(len(self.client.calls),4)
        self.assertEqual(self.client.calls[0],('zones',False))
        self.assertNotIn('privateUserId',json.dumps(preview))
        self.assertNotIn('userProfilePK',json.dumps(preview))

    def test_raw_speed_conversion_and_separate_dates_are_explicit_no_mps_guess(self):
        self.assertEqual(threshold_pace(.38333226),'4:21')
        self.assertEqual(threshold_pace(.353),'4:43')
        for value in (0,-1,3.8333,float('nan'),True,None,'0.383'):
            self.assertIsNone(threshold_pace(value))
        groups,_=normalize_references(resources(),DAY);groups={g['key']:g for g in groups}
        self.assertEqual(groups['threshold']['values']['threshold_date'],'2026-10-09')
        self.assertEqual(groups['threshold_hr']['values']['threshold_hr_date'],'2026-11-01')
        self.assertEqual(groups['vo2']['values']['vo2'],'55.6')

    def test_default_zones_keep_sport_and_used_references_separate_from_resting_trend(self):
        groups,notices=normalize_references(resources(),DAY);groups={g['key']:g for g in groups}
        zone=groups['zones']
        self.assertEqual(zone['values']['hr_z2_min'],'120')
        self.assertEqual(zone['values']['hr_z2_max'],'139')
        self.assertEqual(zone['values']['hr_z5_max'],'200')
        self.assertEqual(zone['provenance']['sport'],'DEFAULT')
        self.assertFalse(zone['provenance']['inheritance_verified'])
        self.assertEqual(zone['provenance']['reference_bpm']['resting_hr'],70)
        self.assertEqual(groups['resting_hr']['values']['resting_hr'],'52')
        self.assertEqual(groups['resting_hr']['provenance']['aggregation'],'median')
        self.assertTrue(any('général' in n for n in notices))
        self.assertEqual(groups['max_hr']['values']['max_hr_date'],'')

    def test_running_is_preferred_and_other_sports_and_ambiguous_profiles_are_not_used(self):
        data=resources();running={**data['zones'][0],'sport':'RUNNING','maxHeartRateUsed':205}
        data['zones']+=[running,{**running,'sport':'CYCLING','maxHeartRateUsed':220}]
        groups,_=normalize_references(data,DAY)
        self.assertEqual(next(g for g in groups if g['key']=='max_hr')['summary'],'205 bpm')
        self.assertEqual(next(g for g in groups if g['key']=='zones')['provenance']['sport'],'RUNNING')
        data['zones'].append(running)
        self.assertFalse(any(g['key'] in ('max_hr','zones') for g in normalize_references(data,DAY)[0]))
        data['zones']=[{'sport':'CYCLING','maxHeartRateUsed':220}]
        self.assertFalse(any(g['key']=='max_hr' for g in normalize_references(data,DAY)[0]))

    def test_missing_invalid_and_future_values_do_not_become_zero_or_replace_existing_references(self):
        data={'zones':[], 'threshold':[{'speed':3.8333,'heartRate':0},{'speed':.4,'calendarDate':'2099-01-01'}],
              'vo2':{'cycling':{'vo2MaxValue':60}},'rest':[{'calendarDate':'2026-10-01','value':50}]}
        groups,notices=normalize_references(data,DAY)
        self.assertEqual(groups,[]);self.assertTrue(notices)
        self.client.data=data
        before=self.athlete.state()
        with self.assertRaises(CoachError):self.service.preview()
        self.assertEqual(self.athlete.state(),before)

    def test_selected_apply_is_atomic_persistent_idempotent_and_reaches_coach_context(self):
        preview=self.service.preview()
        original=self.athlete.state()
        body={'preview_id':preview['id'],'revision':preview['revision'],'groups':['max_hr','resting_hr','zones'],
              'values':{'max_hr':'250'}}
        saved=self.service.apply(body)
        self.assertEqual(saved['profile']['max_hr'],'200')
        self.assertNotIn('threshold_hr',saved['profile'])
        self.assertEqual(saved['profile']['frequency'],original['profile']['frequency'])
        self.assertEqual(self.service.apply(body)['revision'],saved['revision'])
        restarted=GarminReferences(self.athlete,self.lock,lambda:self.fail('Apply must not call Garmin'),lambda:DAY)
        self.assertEqual(restarted.apply(body)['revision'],saved['revision'])
        context=self.athlete.snapshot()
        self.assertEqual(context['heart_rate_reference']['zones_garmin_import']['sport'],'DEFAULT')
        self.assertEqual(context['reference_imports']['resting_hr']['sample_days'],3)
        with self.assertRaises(CoachError):self.service.apply({**body,'groups':['vo2']})

    def test_conflict_invalid_combination_and_expired_preview_preserve_whole_profile(self):
        current=self.athlete.state()
        self.athlete.save_athlete({'section':'profile','revision':current['revision'],'values':{'max_hr':'170'}})
        preview=self.service.preview();before=self.athlete.state()
        with self.assertRaises(CoachError):self.service.apply({'preview_id':preview['id'],'revision':preview['revision'],'groups':['threshold_hr','resting_hr']})
        self.assertEqual(self.athlete.state(),before)
        self.athlete.save_athlete({'section':'profile','revision':before['revision'],'values':{'volume':'30'}})
        with self.assertRaises(CoachError) as conflict:self.service.apply({'preview_id':preview['id'],'revision':preview['revision'],'groups':['max_hr']})
        self.assertEqual(conflict.exception.status,409)
        preview=self.service.preview()
        preview['fetched_at']=(datetime.now(timezone.utc)-timedelta(hours=1)).isoformat()
        with self.athlete.connect() as db:db.execute('UPDATE garmin_reference_previews SET data=? WHERE id=?',(json.dumps(preview),preview['id']))
        with self.assertRaises(CoachError):self.service.apply({'preview_id':preview['id'],'revision':preview['revision'],'groups':['max_hr']})

    def test_editing_a_reference_invalidates_only_its_import_provenance(self):
        preview=self.service.preview()
        saved=self.service.apply({'preview_id':preview['id'],'revision':preview['revision'],'groups':['max_hr','zones']})
        changed=self.athlete.save_athlete({'section':'profile','revision':saved['revision'],'values':{'max_hr':'205'}})
        self.assertNotIn('max_hr',changed['reference_imports'])
        self.assertIn('zones',changed['reference_imports'])
        self.assertIsNone(self.athlete.snapshot()['heart_rate_reference']['max_hr']['garmin_import'])
        self.assertIn('repères Garmin',changed['source'])
        goal=self.athlete.save_athlete({'section':'goal','revision':changed['revision'],'values':{'name':'Objectif corrigé'}})
        self.assertIn('zones',goal['reference_imports'])
        self.assertIn('repères Garmin',goal['source'])

    def test_network_lock_partial_failure_and_sensitive_errors(self):
        self.lock.acquire()
        try:
            with self.assertRaises(CoachError):self.service.preview()
            self.assertEqual(self.client.calls,[])
        finally:self.lock.release()
        self.client.get_max_metrics_latest=lambda day: (_ for _ in ()).throw(RuntimeError('secret-token'))
        preview=self.service.preview()
        self.assertNotIn('vo2',[g['key'] for g in preview['groups']])
        self.assertNotIn('secret-token',json.dumps(preview))
        self.assertFalse(self.lock.locked())

    def test_http_preview_apply_origin_validation_and_no_llm(self):
        coach=CoachService(self.root/'coach.sqlite3','')
        server=ThreadingHTTPServer(('127.0.0.1',0),handler_class(coach,self.athlete,references=self.service))
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        self.addCleanup(server.server_close);self.addCleanup(server.shutdown)
        base=f'http://127.0.0.1:{server.server_port}'
        def post(path,body,origin=None):
            req=urllib.request.Request(base+path,data=json.dumps(body).encode(),headers={'Origin':origin or base,'Content-Type':'application/json'})
            with urllib.request.urlopen(req) as response:return json.load(response)
        with self.assertRaises(urllib.error.HTTPError) as denied:post('/api/garmin/references/preview',{},'https://other.example')
        self.assertEqual(denied.exception.code,403)
        preview=post('/api/garmin/references/preview',{})
        saved=post('/api/garmin/references/apply',{'preview_id':preview['id'],'revision':preview['revision'],'groups':['max_hr']})
        self.assertEqual(saved['profile']['max_hr'],'200')


if __name__=='__main__':unittest.main()
