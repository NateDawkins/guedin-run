import copy
from datetime import date
import importlib.util
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

if importlib.util.find_spec('fastmcp') is None:
    raise unittest.SkipTest('Les tests MCP nécessitent requirements-mcp.txt.')

from cryptography.hazmat.primitives.asymmetric import rsa
from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport
from fastmcp.exceptions import ToolError
from garminconnect import GarminConnectNotFoundError
import httpx
import jwt

from garmin_mcp import SCOPE, configured_auth, create_server, http_app

ORIGIN = 'https://garmin.example.invalid'
ISSUER = 'https://oauth.example.invalid/'
DAY = '2026-12-10'
ACTIVITY_ID = 101
WORKOUT = {'name_date': DAY, 'title': 'Intervalles', 'category': 'threshold', 'blocks': [
    {'phase': 'warmup', 'label': 'Échauffement', 'duration_seconds': 600, 'target': '6:00 min/km'},
    {'phase': 'work', 'label': 'Seuil', 'distance_meters': 1000, 'repetitions': 3,
     'recovery_seconds': 120, 'target': '5:00–5:10 min/km', 'recovery_target': '6:15 min/km'},
]}


class GarminFixture:
    garmin_connect_activities = '/activities'
    garmin_connect_biometric_url = '/biometric'

    def __init__(self):
        self.workouts = {}
        self.calendar = []
        self.uploads = 0
        self.schedules = 0
        self.lose_upload = False
        self.lose_schedule = False

    def connectapi(self, path, params=None):
        if path.endswith('/latestLactateThreshold'):
            return [{'heartRate': 172, 'speed': 0.35, 'calendarDate': DAY}]
        if params['start'] != '0':
            return []
        return {'activityList': [
            {'activityId': ACTIVITY_ID, 'startTimeLocal': DAY + ' 09:00:00', 'distance': 5300},
            {'activityId': ACTIVITY_ID + 1, 'startTimeLocal': DAY + ' 08:00:00', 'distance': 3000},
        ]}

    def get_activity(self, activity_id):
        return {'activityId': int(activity_id), 'activityName': 'Séance fictive',
                'activityTypeDTO': {'typeKey': 'running'}, 'ownerId': 456,
                'summaryDTO': {'distance': 5300, 'duration': 1600, 'movingDuration': 1550,
                               'elapsedDuration': 1620, 'averageSpeed': 3.125, 'startLatitude': 45.12}}

    def get_activity_details(self, activity_id, *, maxchart, maxpoly):
        assert activity_id == str(ACTIVITY_ID) and maxpoly == 0 and maxchart == 100_000
        keys = ['directHeartRate', 'directPower', 'sumDuration', 'directElevation', 'directSpeed',
                'directRunCadence', 'directLatitude', 'sumElapsedDuration']
        return {'totalMetricsCount': 3,
                'metricDescriptors': [{'key': key, 'metricsIndex': i} for i, key in enumerate(keys)],
                'activityDetailMetrics': [{'metrics': values} for values in (
                    [140, 230, 0, -5, 4, 170, 45.12, 0], [None, 0, 1, -6, 0, 0, 45.12, 5])],
                'geoPolylineDTO': {'latitude': 45.12}}

    def get_activity_laps(self, activity_id):
        return {'lapDTOs': [{'lapIndex': 1, 'intensityType': 'ACTIVE', 'startLatitude': 45.12},
                            {'lapIndex': 2, 'intensityType': 'REST'}]}

    def get_activity_splits(self, activity_id):
        return {'lapDTOs': []}

    def get_activity_typed_splits(self, activity_id):
        raise GarminConnectNotFoundError('missing')

    def get_activity_step_details(self, activity_id):
        return {'workoutSteps': [{'stepOrder': 2, 'distance': 1000}]}

    def get_heart_rate_zones_v2(self, *, generate_defaults):
        return []

    def get_max_metrics_latest(self, day):
        return {'generic': {'calendarDate': day, 'vo2MaxPreciseValue': 54.23}}

    def get_rhr_daily(self, start, end):
        return []

    def get_workouts(self, *, start, limit):
        return list(self.workouts.values())[start:start + limit]

    def upload_workout(self, payload):
        self.uploads += 1
        self.workouts[200] = {**copy.deepcopy(payload), 'workoutId': 200}
        if self.lose_upload:
            raise TimeoutError('payload with confidential details')
        return {'workoutId': 200}

    def get_workout_by_id(self, workout_id):
        return self.workouts[workout_id]

    def get_scheduled_workouts_by_period(self, start, end):
        return [entry for entry in self.calendar if start <= entry['calendarDate'] <= end]

    def schedule_workout(self, workout_id, day):
        self.schedules += 1
        self.calendar.append({'workoutId': workout_id, 'calendarDate': day, 'workoutScheduleId': 300})
        if self.lose_schedule:
            raise TimeoutError('payload with confidential details')
        return {}


class GarminMCPTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        cls.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.journal = Path(folder.name) / 'mcp.sqlite3'
        self.garmin = GarminFixture()
        self.factory = Mock(return_value=self.garmin)
        self.env = {'GUEDIN_MCP_PUBLIC_ORIGIN': ORIGIN, 'GUEDIN_MCP_OAUTH_ISSUER': ISSUER,
                    'GUEDIN_MCP_OAUTH_JWKS_URL': ISSUER + '.well-known/jwks.json',
                    'GUEDIN_MCP_OAUTH_SUBJECT': 'owner', 'GUEDIN_MCP_OAUTH_CLIENT_ID': 'chatgpt-client'}

        key = jwt.algorithms.RSAAlgorithm.to_jwk(self.key.public_key(), as_dict=True)
        jwks = {'keys': [{**key, 'kid': 'fixture-key', 'alg': 'RS256', 'use': 'sig'}]}

        def public_keys(request):
            self.assertEqual(str(request.url), self.env['GUEDIN_MCP_OAUTH_JWKS_URL'])
            return httpx.Response(200, json=jwks)

        fake_http = SimpleNamespace(AsyncClient=lambda: httpx.AsyncClient(
            transport=httpx.MockTransport(public_keys)), HTTPError=httpx.HTTPError)
        request_patch = patch('fastmcp.server.auth.providers.jwt.httpx', fake_http)
        request_patch.start()
        self.addCleanup(request_patch.stop)

    def app(self, writes=True):
        origin, auth = configured_auth(self.env)
        return http_app(create_server(auth, self.factory, journal_path=self.journal,
                                      writes_enabled=writes, clock=lambda: date.fromisoformat(DAY)), origin)

    def token(self, signing_key=None, **changes):
        claims = {'iss': ISSUER, 'sub': 'owner', 'aud': ORIGIN + '/mcp', 'scope': SCOPE,
                  'client_id': 'chatgpt-client', 'exp': int(time.time()) + 600, **changes}
        return jwt.encode(claims, signing_key or self.key, algorithm='RS256', headers={'kid': 'fixture-key'})

    def client(self, app):
        transport = StreamableHttpTransport(ORIGIN + '/mcp', auth=self.token(),
                                            httpx_client_factory=lambda **kw: httpx.AsyncClient(
                                                transport=httpx.ASGITransport(app=app), **kw))
        return Client(transport)

    async def test_transport_oauth_metadata_and_rejection(self):
        app = self.app()
        async with app.router.lifespan_context(app), httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url=ORIGIN) as http:
            response = await http.post('/mcp')
            self.assertEqual(response.status_code, 401)
            self.assertEqual(response.headers['cache-control'], 'no-store')
            self.assertIn(ORIGIN + '/.well-known/oauth-protected-resource/mcp', response.headers['www-authenticate'])
            metadata = (await http.get('/.well-known/oauth-protected-resource/mcp')).json()
            self.assertEqual(metadata['resource'], ORIGIN + '/mcp')
            self.assertEqual(metadata['authorization_servers'], [ISSUER])
            self.assertEqual(metadata['scopes_supported'], [SCOPE])
            variants = [{'sub': 'other'}, {'scope': 'unrelated'}, {'aud': ORIGIN},
                        {'iss': 'https://other.invalid/'}, {'exp': 1}, {'exp': None},
                        {'nbf': int(time.time()) + 600}, {'client_id': 'other'},
                        {'signing_key': rsa.generate_private_key(public_exponent=65537, key_size=2048)}]
            for variant in variants:
                with self.subTest(variant=variant):
                    response = await http.post('/mcp', headers={'Authorization': 'Bearer ' + self.token(**variant)})
                    self.assertIn(response.status_code, (401, 403))
            response = await http.post('/mcp', headers={'Origin': 'https://elsewhere.invalid'})
            self.assertEqual(response.status_code, 403)
            response = await http.post('/mcp', headers={'Host': 'elsewhere.invalid'})
            self.assertEqual(response.status_code, 400)
        self.factory.assert_not_called()

    async def test_reads_through_mcp(self):
        app = self.app(writes=False)
        async with app.router.lifespan_context(app), self.client(app) as client:
            tools = await client.list_tools()
            self.assertTrue(all(tool.annotations.readOnlyHint and tool.meta['securitySchemes'][0]['scopes'] == [SCOPE]
                                for tool in tools))
            self.assertEqual({tool.name for tool in tools}, {
                'list_activities', 'get_activity', 'get_activity_intervals', 'get_activity_series',
                'get_physiological_references'})
            listing = (await client.call_tool('list_activities', {'start_date': DAY, 'end_date': DAY,
                                                                  'limit': 1})).structured_content
            self.assertEqual((listing['total'], listing['next_offset']), (2, 1))
            self.assertEqual(listing['activities'][0]['activity_id'], ACTIVITY_ID)
            args = {'activity_id': ACTIVITY_ID}
            details = (await client.call_tool('get_activity', args)).structured_content
            self.assertEqual((details['timer_duration_s'],
                              details['elapsed_duration_s'], details['moving_duration_s']), (1600, 1620, 1550))
            self.assertNotIn('ownerId', details)
            self.assertNotIn('45.12', str(details))
            intervals = (await client.call_tool('get_activity_intervals', args)).structured_content
            self.assertEqual(intervals['laps']['data']['lapDTOs'][0], {'lapIndex': 1, 'intensityType': 'ACTIVE'})
            self.assertEqual(intervals['typed_splits']['status'], 'unavailable')
            laps = (await client.call_tool('get_activity_intervals', {**args, 'kind': 'laps', 'limit': 1})).structured_content
            self.assertEqual(laps['laps']['next_offset'], 1)
            laps = (await client.call_tool('get_activity_intervals', {**args, 'kind': 'laps', 'offset': 1})).structured_content
            self.assertEqual(laps['laps']['data']['lapDTOs'][0]['lapIndex'], 2)
            self.assertIsNone(laps['laps']['next_offset'])
            self.assertEqual(intervals['workout_steps']['data']['workoutSteps'][0]['distance'], 1000)
            series = (await client.call_tool('get_activity_series', {**args, 'limit': 1})).structured_content
            self.assertEqual(series['next_offset'], 1)
            self.assertTrue(series['upstream_may_be_downsampled'])
            self.assertEqual(series['samples'][0], {'index': 0, 'timer_s': 0, 'elapsed_s': 0,
                                                   'heart_rate_bpm': 140, 'power_w': 230,
                                                   'pace_s_per_km': 250, 'running_cadence_spm': 170,
                                                   'altitude_m': -5})
            next_page = (await client.call_tool('get_activity_series', {**args, 'offset': 1})).structured_content
            self.assertIsNone(next_page['samples'][0]['pace_s_per_km'])
            self.assertEqual(next_page['samples'][0]['power_w'], 0)
            self.assertIsNone(next_page['next_offset'])
            refs = (await client.call_tool('get_physiological_references', {})).structured_content
            groups = {item['key']: item['values'] for item in refs['groups']}
            self.assertEqual(groups['threshold_hr']['threshold_hr'], '172')
            self.assertEqual(groups['threshold']['threshold'], '4:46')
            self.assertEqual(groups['vo2']['vo2'], '54.23')
        self.assertFalse(self.journal.exists())

    async def test_workout_creation_and_calendar_reconcile_after_lost_responses(self):
        self.garmin.lose_upload = self.garmin.lose_schedule = True
        app = self.app()
        async with app.router.lifespan_context(app), self.client(app) as client:
            with self.assertRaisesRegex(ToolError, 'indisponible'):
                await client.call_tool('create_running_workout', WORKOUT)
        app = self.app()
        schedule_args = {'workout_id': 200, 'scheduled_date': DAY}
        async with app.router.lifespan_context(app), self.client(app) as client:
            created = (await client.call_tool('create_running_workout', WORKOUT)).structured_content
            self.assertEqual(created, {'workout_id': 200, 'workout_name': 'SEUIL 10/12', 'status': 'verified'})
            steps = self.garmin.workouts[200]['workoutSegments'][0]['workoutSteps']
            self.assertTrue(any(step['type'] == 'RepeatGroupDTO' for step in steps))
            with self.assertRaisesRegex(ToolError, 'indisponible'):
                await client.call_tool('schedule_running_workout', schedule_args)
            scheduled = (await client.call_tool('schedule_running_workout', schedule_args)).structured_content
            self.assertEqual(scheduled, {'workout_id': 200, 'scheduled_workout_id': 300,
                                         'date': DAY, 'status': 'scheduled'})
            self.garmin.calendar.clear()
            with self.assertRaisesRegex(ToolError, 'Planification précédente incertaine'):
                await client.call_tool('schedule_running_workout', schedule_args)
        self.assertEqual((self.garmin.uploads, self.garmin.schedules), (1, 1))

    async def test_workout_name_collision_and_schedule_success(self):
        self.garmin.workouts[199] = {'workoutId': 199, 'workoutName': 'SEUIL 10/12', 'description': 'Autre séance',
                                     'sportType': {'sportTypeKey': 'cycling'}}
        app = self.app()
        async with app.router.lifespan_context(app), self.client(app) as client:
            created = (await client.call_tool('create_running_workout', WORKOUT)).structured_content
            self.assertEqual(created['workout_name'], 'SEUIL 10/12 v2')
            with self.assertRaisesRegex(ToolError, 'Seuls les entraînements de course'):
                await client.call_tool('schedule_running_workout', {'workout_id': 199, 'scheduled_date': DAY})
            scheduled = (await client.call_tool('schedule_running_workout', {
                'workout_id': created['workout_id'], 'scheduled_date': DAY})).structured_content
            self.assertEqual(scheduled['scheduled_workout_id'], 300)
        self.assertEqual((self.garmin.uploads, self.garmin.schedules), (1, 1))

    async def test_invalid_workouts_and_dates_never_reach_garmin(self):
        workout = copy.deepcopy(WORKOUT)
        workout['blocks'][0]['distance_meters'] = 300
        app = self.app()
        async with app.router.lifespan_context(app), self.client(app) as client:
            with self.assertRaisesRegex(ToolError, 'durée OU une distance'):
                await client.call_tool('create_running_workout', workout)
            with self.assertRaisesRegex(ToolError, '84 jours'):
                await client.call_tool('list_activities', {'start_date': '2025-01-01', 'end_date': DAY})
        self.factory.assert_not_called()

    def test_auth_configuration_is_mandatory(self):
        with self.assertRaisesRegex(ValueError, 'GUEDIN_MCP_PUBLIC_ORIGIN'):
            configured_auth({})
        with self.assertRaisesRegex(ValueError, 'HTTPS'):
            configured_auth({**self.env, 'GUEDIN_MCP_PUBLIC_ORIGIN': 'http://example.invalid'})
