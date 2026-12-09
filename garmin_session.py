"""Shared local Garmin authentication, without logging credentials."""

import getpass
import logging
import os
from pathlib import Path
import sys

from dotenv import load_dotenv
from garminconnect import Garmin

ROOT = Path(__file__).resolve().parent


class MfaRequired(Exception):
    pass


def connect(interactive=False):
    logging.getLogger('garminconnect').setLevel(logging.CRITICAL + 1)
    load_dotenv(ROOT / '.env', override=False, interpolate=False)
    tokens = ROOT / '.local' / 'garmin-tokens'
    tokens.mkdir(parents=True, mode=0o700, exist_ok=True)

    def mfa(*_args, **_kwargs):
        if not interactive or not sys.stdin.isatty():
            raise MfaRequired()
        return getpass.getpass('Code Garmin : ').strip()

    kwargs = {'prompt_mfa': mfa, 'retry_attempts': 1}
    username = os.getenv('GARMIN_USERNAME', '').strip()
    password = os.getenv('GARMIN_PASSWORD', '')
    if username and password:
        # The library tries saved tokens first, including their automatic refresh.
        # Credentials also let its single fallback recover a rejected session.
        kwargs.update(email=username, password=password)
    elif not (tokens / 'garmin_tokens.json').exists():
        raise ValueError('GARMIN_USERNAME et GARMIN_PASSWORD requis')
    client = Garmin(**kwargs)
    try:
        client.login(str(tokens))
    except Exception as error:
        # The connector wraps callback errors; preserve the actionable MFA signal.
        cause = error
        seen = set()
        while cause is not None and id(cause) not in seen:
            if isinstance(cause, MfaRequired):
                raise MfaRequired() from None
            seen.add(id(cause))
            cause = cause.__cause__ or cause.__context__
        raise
    return client
