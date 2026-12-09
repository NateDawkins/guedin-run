"""Authenticated Streamable HTTP entry point for the personal Garmin MCP server."""

import argparse
import asyncio
from datetime import date
import logging
import os
import threading
import time
from typing import Annotated, Literal
from urllib.parse import urlsplit

from dotenv import load_dotenv
from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from fastmcp.server.auth import RemoteAuthProvider
from fastmcp.server.auth.providers.jwt import JWTVerifier
from garminconnect import GarminConnectNotFoundError
from mcp.types import ToolAnnotations
from pydantic import AnyHttpUrl, BaseModel, ConfigDict, Field
from starlette.datastructures import MutableHeaders
from starlette.middleware import Middleware
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.responses import Response
import uvicorn

from athlete_context import today
from coach_service import CoachError
from garmin_mcp_reads import activity_intervals, activity_series, activity_summary
from garmin_mcp_workouts import WorkoutJournal, create_workout, schedule_workout, workout_preview
from garmin_references import read_references, reference_error
from garmin_session import ROOT, connect
from garmin_sync import activities_in_range

MCP_PATH = '/mcp'
SCOPE = 'garmin:access'
TOOL_AUTH = {'securitySchemes': [{'type': 'oauth2', 'scopes': [SCOPE]}]}
READ_ONLY = ToolAnnotations(readOnlyHint=True, openWorldHint=True)
WRITE = ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=True)
GarminID = Annotated[int, Field(strict=True, gt=0, le=9_223_372_036_854_775_807)]


class WorkoutBlock(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)

    phase: Literal['warmup', 'work', 'recovery', 'cooldown', 'other']
    label: str = Field(min_length=1, max_length=120)
    duration_seconds: int | None = Field(default=None, ge=1, le=14_400, description='Durée d’une répétition, si prescrite en temps.')
    distance_meters: int | None = Field(default=None, ge=10, le=100_000, description='Distance d’une répétition, si prescrite en distance.')
    repetitions: int = Field(default=1, ge=1, le=30)
    recovery_seconds: int = Field(default=0, ge=0, le=3600, description='Récupération entre les répétitions, en secondes.')
    target: str = Field(min_length=1, max_length=180, description='Allure explicite, par exemple 5:00–5:10 min/km.')
    recovery_target: str = Field(default='', max_length=180, description='Allure explicite si une récupération est prescrite.')


class OwnerTokenVerifier(JWTVerifier):
    def __init__(self, *, owner_subject, client_id, **kwargs):
        super().__init__(**kwargs)
        self.owner_subject = owner_subject
        self.client_id = client_id

    async def verify_token(self, token):
        verified = await super().verify_token(token)
        if verified is None:
            return None
        claims = verified.claims or {}
        now = time.time()
        expiry, not_before = claims.get('exp'), claims.get('nbf')
        client_claims = [claims[key] for key in ('client_id', 'azp') if key in claims]
        if (claims.get('sub') != self.owner_subject or not client_claims
                or any(client_id != self.client_id for client_id in client_claims)
                or type(expiry) not in (int, float) or not expiry > now
                or (not_before is not None and (type(not_before) not in (int, float) or not not_before <= now))):
            return None
        return verified


def https_url(value, *, origin=False):
    url = urlsplit(value)
    if (url.scheme != 'https' or not url.hostname or '*' in url.hostname or url.username is not None
            or url.query or url.fragment or (origin and url.path not in ('', '/'))):
        raise ValueError('Utilisez une URL HTTPS valide pour la configuration MCP.')
    canonical = str(AnyHttpUrl(value))
    return canonical.rstrip('/') if origin else canonical


def configured_auth(env):
    def required(name):
        value = env.get(name, '').strip()
        if not value:
            raise ValueError(f'{name} est requis.')
        return value

    origin = https_url(required('GUEDIN_MCP_PUBLIC_ORIGIN'), origin=True)
    issuer = https_url(required('GUEDIN_MCP_OAUTH_ISSUER'))
    jwks = https_url(required('GUEDIN_MCP_OAUTH_JWKS_URL'))
    verifier = OwnerTokenVerifier(owner_subject=required('GUEDIN_MCP_OAUTH_SUBJECT'),
                                  client_id=required('GUEDIN_MCP_OAUTH_CLIENT_ID'),
                                  issuer=issuer, jwks_uri=jwks, audience=origin + MCP_PATH,
                                  algorithm='RS256', required_scopes=[SCOPE])
    return origin, RemoteAuthProvider(verifier, [AnyHttpUrl(issuer)], base_url=origin,
                                      resource_name='Guedin Run Garmin')


class ProtectMCPHTTP:
    def __init__(self, app, origin):
        self.app, self.origin = app, origin

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http' or scope['path'] != MCP_PATH:
            await self.app(scope, receive, send)
            return
        origins = [value for key, value in scope['headers'] if key == b'origin']
        if origins and origins != [self.origin.encode('ascii')]:
            await Response(status_code=403)(scope, receive, send)
            return

        async def send_private(message):
            if message['type'] == 'http.response.start':
                MutableHeaders(scope=message)['Cache-Control'] = 'no-store'
            await send(message)

        await self.app(scope, receive, send_private)


def create_server(auth, client_factory=connect, *, journal_path=ROOT / '.local' / 'garmin-mcp.sqlite3',
                  writes_enabled=False, clock=today):
    server = FastMCP('Guedin Run Garmin', auth=auth, mask_error_details=True)
    lock = threading.Lock()
    journal = WorkoutJournal(journal_path)

    def with_garmin(operation, *args):
        if not lock.acquire(blocking=False):
            raise ToolError('Une opération Garmin est en cours. Réessayez une fois terminée.')
        try:
            return operation(client_factory(), *args)
        except CoachError as error:
            raise ToolError(str(error)) from None
        except GarminConnectNotFoundError:
            raise ToolError('Ressource Garmin introuvable.') from None
        except Exception as error:
            raise ToolError(reference_error(error)) from None
        finally:
            lock.release()

    @server.tool(annotations=READ_ONLY, meta=TOOL_AUTH)
    async def list_activities(start_date: date, end_date: date,
                        offset: Annotated[int, Field(ge=0, le=999)] = 0,
                        limit: Annotated[int, Field(ge=1, le=100)] = 50) -> dict:
        """Liste les activités Garmin sur des dates locales inclusives (84 jours maximum). Paginer avec next_offset."""
        if not 0 <= (end_date - start_date).days < 84:
            raise ToolError('Choisissez une période valide de 84 jours maximum.')
        start, end = start_date.isoformat(), end_date.isoformat()
        activities = await asyncio.to_thread(
            with_garmin, lambda client: list(activities_in_range(client, start, end)))
        stop = offset + limit
        return {'start_date': start, 'end_date': end, 'total': len(activities),
                'activities': [activity_summary(row, row['activityId']) for row in activities[offset:stop]],
                'next_offset': stop if stop < len(activities) else None}

    @server.tool(annotations=READ_ONLY, meta=TOOL_AUTH)
    async def get_activity(activity_id: GarminID) -> dict:
        """Lit le résumé détaillé Garmin d’une activité par identifiant, avec durées, distance et mesures disponibles."""
        return await asyncio.to_thread(with_garmin, lambda client: activity_summary(
            client.get_activity(str(activity_id)), activity_id))

    @server.tool(annotations=READ_ONLY, meta=TOOL_AUTH)
    async def get_activity_intervals(
        activity_id: GarminID,
        kind: Literal['laps', 'splits', 'typed_splits', 'workout_steps'] | None = None,
        offset: Annotated[int, Field(ge=0)] = 0,
        limit: Annotated[int, Field(ge=1, le=200)] = 100,
    ) -> dict:
        """Lit les tours, splits, splits typés et étapes Garmin. Pour paginer une ressource, préciser kind et next_offset."""
        return await asyncio.to_thread(with_garmin, activity_intervals, activity_id, kind, offset, limit)

    @server.tool(annotations=READ_ONLY, meta=TOOL_AUTH)
    async def get_activity_series(activity_id: GarminID, offset: Annotated[int, Field(ge=0, le=100_000)] = 0,
                            limit: Annotated[int, Field(ge=1, le=500)] = 200) -> dict:
        """Lit une page d’échantillons Garmin : fréquence cardiaque, allure, cadence, puissance, altitude et temps."""
        return await asyncio.to_thread(with_garmin, activity_series, activity_id, offset, limit)

    @server.tool(annotations=READ_ONLY, meta=TOOL_AUTH)
    async def get_physiological_references() -> dict:
        """Lit les repères Garmin disponibles, dont seuil lactique, VO₂ max, zones et fréquence cardiaque au repos."""
        current_date = clock()
        groups, notices, errors = await asyncio.to_thread(with_garmin, read_references, current_date)
        return {'as_of': current_date.isoformat(), 'groups': groups, 'notices': notices, 'errors': errors}

    if writes_enabled:
        @server.tool(annotations=WRITE, meta=TOOL_AUTH)
        async def create_running_workout(
            name_date: Annotated[date, Field(description='Date utilisée dans le nom court Garmin.')],
            title: Annotated[str, Field(min_length=1, max_length=120)],
            blocks: Annotated[list[WorkoutBlock], Field(min_length=1, max_length=12)],
            category: Literal['ef', 'long', 'threshold', 'specific', 'vo2', 'recovery', 'other'] = 'other',
            notes: Annotated[str, Field(max_length=1600)] = '',
        ) -> dict:
            """Crée un entraînement de course structuré dans la bibliothèque Garmin à la demande explicite de l’utilisateur. Retourne workout_id pour une planification distincte."""
            session = {'sport': 'running', 'date': name_date.isoformat(), 'title': title,
                       'category': category, 'notes': notes, 'blocks': [block.model_dump() for block in blocks]}
            try:
                value = workout_preview(session)
            except CoachError as error:
                raise ToolError(str(error)) from None
            return await asyncio.to_thread(with_garmin, create_workout, journal, session, value)

        @server.tool(annotations=WRITE, meta=TOOL_AUTH)
        async def schedule_running_workout(workout_id: GarminID, scheduled_date: date) -> dict:
            """Inscrit un entraînement de course existant au calendrier Garmin à la date locale choisie par l’utilisateur."""
            if scheduled_date.year < 2000:
                raise ToolError('Choisissez une date à partir de l’année 2000.')
            return await asyncio.to_thread(with_garmin, schedule_workout, journal, workout_id,
                                           scheduled_date.isoformat())

    return server


def http_app(server, origin):
    return server.http_app(path=MCP_PATH, transport='streamable-http', stateless_http=True, json_response=True,
                           middleware=[Middleware(TrustedHostMiddleware, allowed_hosts=[urlsplit(origin).hostname]),
                                       Middleware(ProtectMCPHTTP, origin=origin)])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host', default='127.0.0.1')
    parser.add_argument('--port', type=int, default=8766)
    args = parser.parse_args()
    load_dotenv(ROOT / '.env', override=False, interpolate=False)
    try:
        origin, auth = configured_auth(os.environ)
    except ValueError as error:
        parser.error(str(error))
    writes_enabled = os.getenv('GUEDIN_MCP_ENABLE_WRITES', '').lower() == 'true'
    logging.getLogger('fastmcp.server.auth.providers.jwt').setLevel(logging.WARNING)
    uvicorn.run(http_app(create_server(auth, writes_enabled=writes_enabled), origin),
                host=args.host, port=args.port, access_log=False)


if __name__ == '__main__':
    main()
