import unittest
from http.client import HTTPConnection
from threading import Thread
from unittest.mock import Mock

from app_server import LocalAppServer, ServeAccess, handler_class


HOST = 'guedin-test.testnet.ts.net'
ORIGIN = f'https://{HOST}'
LOGIN = 'runner@example.test'
HEADERS = {'Host': HOST, 'X-Forwarded-Host': HOST, 'X-Forwarded-Proto': 'https',
           'X-Forwarded-For': '100.64.0.1', 'Tailscale-User-Login': LOGIN}


class TailscaleAccessTests(unittest.TestCase):
    def setUp(self):
        self.coach = Mock()
        self.coach.create.return_value = {'id': 'fictitious'}
        self.coach.context.return_value = {}
        self.coach.key = ''
        self.coach.model = 'fixture'
        self.coach.reasoning_effort = None
        self.server = LocalAppServer(('127.0.0.1', 0), handler_class(
            self.coach, serve_access=ServeAccess(ORIGIN, LOGIN)))
        Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def request(self, method, path, headers):
        connection = HTTPConnection('127.0.0.1', self.server.server_port, timeout=5)
        try:
            if method == 'POST':
                connection.request(method, path, body='{}', headers={**headers, 'Content-Type': 'application/json'})
            else:
                connection.request(method, path, headers=headers)
            response = connection.getresponse()
            response.read()
            return response.status, response.headers
        finally:
            connection.close()

    def test_authorized_proxy_serves_app_and_supports_same_origin_write(self):
        for path in ('/', '/manifest.webmanifest', '/api/health'):
            with self.subTest(path=path):
                status, headers = self.request('GET', path, HEADERS)
                self.assertEqual(status, 200)
                self.assertEqual(headers['Cache-Control'], 'no-store')
        status, _ = self.request('POST', '/api/conversations', {**HEADERS, 'Origin': ORIGIN})
        self.assertEqual(status, 201)
        self.coach.create.assert_called_once()

    def test_all_reads_and_writes_require_the_right_https_proxy_identity(self):
        incorrect = [
            {key: value for key, value in HEADERS.items() if key != 'Tailscale-User-Login'},
            {**HEADERS, 'Tailscale-User-Login': 'other@example.test'},
            {**HEADERS, 'Tailscale-Funnel-Request': '?1'},
            {**HEADERS, 'X-Forwarded-Proto': 'http'},
            {**HEADERS, 'X-Forwarded-Host': 'other.testnet.ts.net'},
            {**HEADERS, 'Host': f'localhost:{self.server.server_port}'},
            {'Host': HOST},
        ]
        for headers in incorrect:
            with self.subTest(headers=headers):
                self.assertEqual(self.request('GET', '/', headers)[0], 403)
                self.assertEqual(self.request('GET', '/api/health', headers)[0], 403)
                self.assertEqual(self.request('POST', '/api/conversations', {**headers, 'Origin': ORIGIN})[0], 403)
        self.coach.context.assert_not_called()
        self.coach.create.assert_not_called()

    def test_local_access_still_works_and_post_origin_must_match_host(self):
        local = f'127.0.0.1:{self.server.server_port}'
        self.assertEqual(self.request('GET', '/api/health', {'Host': local})[0], 200)
        self.assertEqual(self.request('POST', '/api/conversations', {'Host': local, 'Origin': f'http://{local}'})[0], 201)
        for headers in (HEADERS, {**HEADERS, 'Origin': f'http://{local}'},
                        {**HEADERS, 'Origin': ORIGIN, 'Sec-Fetch-Site': 'cross-site'},
                        {'Host': local, 'Origin': ORIGIN}):
            with self.subTest(headers=headers):
                self.assertEqual(self.request('POST', '/api/conversations', headers)[0], 403)
        self.coach.create.assert_called_once()

    def test_rejects_incomplete_or_noncanonical_configuration(self):
        for origin, login in ((ORIGIN, ''), ('', LOGIN), (f'{ORIGIN}/', LOGIN),
                              ('http://' + HOST, LOGIN), ('https://example.test', LOGIN),
                              ('https://*.testnet.ts.net', LOGIN)):
            with self.subTest(origin=origin, login=login), self.assertRaises(ValueError):
                ServeAccess(origin, login)
