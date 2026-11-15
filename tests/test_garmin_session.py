import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from garminconnect import GarminConnectConnectionError
from garmin_session import MfaRequired, connect


class GarminSessionTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.tokens = self.root / '.local/garmin-tokens'
        self.tokens.mkdir(parents=True)
        for target, kwargs in [
            ('garmin_session.ROOT', {'new': self.root}),
            ('garmin_session.load_dotenv', {}),
        ]:
            patcher = patch(target, **kwargs)
            patcher.start()
            self.addCleanup(patcher.stop)
        env = patch.dict('os.environ', {'GARMIN_USERNAME': 'test@example.invalid', 'GARMIN_PASSWORD': 'fictional'}, clear=True)
        env.start()
        self.addCleanup(env.stop)

    def test_cached_session_keeps_credentials_available_for_library_fallback(self):
        (self.tokens / 'garmin_tokens.json').write_text('{}')
        with patch('garmin_session.Garmin') as factory:
            client = connect()
        self.assertEqual(factory.call_args.kwargs['email'], 'test@example.invalid')
        self.assertEqual(factory.call_args.kwargs['password'], 'fictional')
        self.assertEqual(factory.call_args.kwargs['retry_attempts'], 1)
        client.login.assert_called_once_with(str(self.tokens))

    def test_token_only_session_still_works_without_env_credentials(self):
        (self.tokens / 'garmin_tokens.json').write_text('{}')
        with patch.dict('os.environ', {}, clear=True), patch('garmin_session.Garmin') as factory:
            connect()
        self.assertNotIn('email', factory.call_args.kwargs)
        factory.return_value.login.assert_called_once()

    def test_no_session_and_no_credentials_fails_before_any_network_client(self):
        with patch.dict('os.environ', {}, clear=True), patch('garmin_session.Garmin') as factory:
            with self.assertRaises(ValueError):
                connect()
        factory.assert_not_called()

    def test_wrapped_mfa_callback_becomes_actionable_without_prompting_in_server(self):
        def factory(**kwargs):
            def login(_path):
                try:
                    kwargs['prompt_mfa']()
                except MfaRequired as error:
                    raise GarminConnectConnectionError('connector wrapped the callback') from error
            return Mock(login=login)
        with patch('garmin_session.Garmin', side_effect=factory), patch('garmin_session.getpass.getpass') as prompt:
            with self.assertRaises(MfaRequired):
                connect()
        prompt.assert_not_called()

    def test_interactive_mfa_requires_a_terminal_and_returns_a_hidden_code(self):
        with patch('garmin_session.Garmin') as factory, patch('garmin_session.sys.stdin.isatty', return_value=True), patch('garmin_session.getpass.getpass', return_value=' 123456 ') as prompt:
            connect(interactive=True)
            self.assertEqual(factory.call_args.kwargs['prompt_mfa'](), '123456')
        prompt.assert_called_once()

    def test_network_failure_does_not_trigger_an_extra_login_loop(self):
        error = GarminConnectConnectionError('fictional transport failure')
        with patch('garmin_session.Garmin') as factory:
            factory.return_value.login.side_effect = error
            with self.assertRaises(GarminConnectConnectionError) as caught:
                connect()
        self.assertIs(caught.exception, error)
        factory.assert_called_once()
        factory.return_value.login.assert_called_once()
