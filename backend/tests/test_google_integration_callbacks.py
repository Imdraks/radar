"""HTTP-level callbacks: state replaces a bearer header only on the Google return."""
import json
import asyncio
import time
from contextlib import contextmanager
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit
from unittest.mock import AsyncMock
import httpx
import pytest
from app.db.models.workspace import WorkspaceMember, WorkspaceRole
from app.db.models.login_session import UserSession
from app.core.security import decode_token


class StateStore:
    def __init__(self): self.values = {}
    def setex(self, key, ttl, value): self.values[key] = value; return True
    def getdel(self, key): return self.values.pop(key, None)
    def get(self, key): return self.values.get(key)
    def delete(self, *keys): return sum(self.values.pop(key, None) is not None for key in keys)

    @contextmanager
    def pipeline(self):
        queued = []
        yield SimpleNamespace(
            watch=lambda key: None,
            get=self.get,
            multi=lambda: None,
            setex=lambda *args: queued.append((self.setex, args)),
            delete=lambda *args: queued.append((self.delete, args)),
            execute=lambda: [operation(*args) for operation, args in queued],
        )


@pytest.fixture
def google(monkeypatch):
    from app.core.config import settings
    store = StateStore()
    monkeypatch.setattr('app.core.integration_oauth.redis_client', store)
    monkeypatch.setattr(settings, 'google_client_id', 'explicit-test-client')
    monkeypatch.setattr(settings, 'google_client_secret', 'explicit-test-secret')
    # Mock only external token/user-info calls; keep actual router dependencies,
    # Redis state serialization, session checks and database memberships.
    response = httpx.Response(200, json={'access_token': 'explicit-provider-token', 'refresh_token': 'explicit-provider-refresh', 'expires_in': 3600, 'scope': 'drive calendar'})
    profile = httpx.Response(200, json={'email': 'provider@example.com'})
    class Provider:
        post = AsyncMock(return_value=response)
        get = AsyncMock(return_value=profile)
        async def __aenter__(self): return self
        async def __aexit__(self, *args): pass
    monkeypatch.setattr('httpx.AsyncClient', lambda *args, **kwargs: Provider())
    return store, Provider


def paths(provider):
    return ('/api/v1/drive/auth/init', '/api/v1/drive/auth/callback') if provider == 'drive' else ('/api/v1/calendar/google/init', '/api/v1/calendar/google/callback')


@pytest.mark.parametrize('provider', ['drive', 'calendar'])
def test_random_state_format_survives_query_security_filter(client, headers, google, monkeypatch, provider):
    # These random bytes produce "--" in URL-safe base64, which the query
    # security middleware rejects. Keep the middleware active in this test.
    entropy = (bytes.fromhex('fbeffb') * 11)[:32]
    monkeypatch.setattr('secrets.token_bytes', lambda n: entropy if n == 32 else bytes(n))
    init, callback = paths(provider)
    started = client.get(init, headers=headers())
    assert started.status_code == 200, started.text
    assert started.json()['state'] == entropy.hex()
    result = client.get(callback, params={'code': 'fixture', 'state': started.json()['state']}, follow_redirects=False)
    assert result.status_code == 307, result.text
    assert 'error=' not in result.headers['location']


@pytest.mark.parametrize('provider', ['drive', 'calendar'])
def test_callback_without_bearer_uses_single_use_state_and_keeps_other_routes_private(client, actors, headers, google, provider):
    init, callback = paths(provider)
    assert client.get(init).status_code == 401
    for status in ['/api/v1/drive/auth/status', '/api/v1/calendar/google/status']:
        assert client.get(status).status_code == 401
    auth = headers()
    started = client.get(init, headers=auth)
    assert started.status_code == 200, started.text
    state = started.json()['state']
    result = client.get(callback, params={'code': 'explicit-provider-code', 'state': state}, follow_redirects=False)
    assert result.status_code == 307, result.text
    assert 'error' not in result.headers['location']
    key = f"cache:google_{'workspace' if provider == 'drive' else 'calendar'}_tokens:{actors[0][0].id}"
    from app.core.credential_cache import decode
    assert 'explicit-provider-token' not in google[0].values[key]
    assert decode(key.removeprefix('cache:'),google[0].values[key])['access_token'] == 'explicit-provider-token'
    assert client.get(callback, params={'code': 'explicit-provider-code', 'state': state}).status_code == 400
    assert client.get(callback, params={'code': 'explicit-provider-code', 'state': 'x'*43}).status_code == 400
    assert google[1].post.await_count == 1


@pytest.mark.parametrize('provider', ['drive', 'calendar'])
def test_callback_rejects_expired_and_cross_provider_states(client, headers, google, provider):
    init, callback = paths(provider)
    started = client.get(init, headers=headers()).json()
    key = 'radar:integration-oauth:' + started['state']
    value = json.loads(google[0].values[key]); value['created_at'] = time.time() - 601
    google[0].values[key] = json.dumps(value)
    assert client.get(callback, params={'code': 'fixture', 'state': started['state']}).status_code == 400
    started = client.get(init, headers=headers()).json()
    other_callback = paths('calendar' if provider == 'drive' else 'drive')[1]
    assert client.get(other_callback, params={'code': 'fixture', 'state': started['state']}).status_code == 400
    assert not google[1].post.called


@pytest.mark.parametrize('provider', ['drive', 'calendar'])
@pytest.mark.parametrize('revocation', ['session', 'membership', 'mfa', 'disabled'])
def test_callback_rechecks_radar_session_account_and_workspace(client, db_session, actors, headers, google, provider, revocation):
    user = actors[0][1]
    workspace = actors[1][0]
    db_session.add(WorkspaceMember(workspace_id=workspace.id, user_id=user.id, role=WorkspaceRole.MEMBER))
    db_session.commit()
    auth = headers(1)
    init, callback = paths(provider)
    started = client.get(init, headers=auth, params={'workspace_id': workspace.id}).json()
    if revocation == 'session':
        from datetime import datetime
        sid = decode_token(auth['Authorization'].removeprefix('Bearer '))['sid']
        db_session.query(UserSession).filter_by(id=sid).update({'revoked_at': datetime.utcnow()})
    elif revocation == 'membership':
        db_session.query(WorkspaceMember).filter_by(workspace_id=workspace.id, user_id=user.id).delete()
    elif revocation == 'mfa': user.mfa_version += 1
    else: user.is_active = False
    db_session.commit()
    result = client.get(callback, params={'code': 'fixture', 'state': started['state']}, follow_redirects=False)
    assert result.status_code in {401, 403}, result.text
    assert not google[1].post.called


def test_redirect_validation_and_redis_failure_are_explicit(client, headers, google):
    result = client.get('/api/v1/drive/auth/init', headers=headers(), params={'redirect': '//attacker.example'})
    assert result.status_code == 422
    google[0].setex = lambda *args: False
    result = client.get('/api/v1/drive/auth/init', headers=headers())
    assert result.status_code == 503


@pytest.mark.parametrize('provider', ['drive', 'calendar'])
def test_provider_failure_redirect_does_not_expose_private_response(client, headers, google, provider):
    init, callback = paths(provider)
    started = client.get(init, headers=headers()).json()
    google[1].post.return_value = httpx.Response(400, text='private-provider-response-token')
    result = client.get(callback, params={'code': 'fixture', 'state': started['state']}, follow_redirects=False)
    assert result.status_code == 307
    assert 'error=' in result.headers['location']
    assert 'private-provider' not in result.headers['location']


@pytest.mark.parametrize('provider', ['drive', 'calendar'])
def test_failed_token_persistence_does_not_claim_connected(client, headers, google, provider):
    init, callback = paths(provider)
    started = client.get(init, headers=headers()).json()
    google[0].setex = lambda *args: False
    result = client.get(callback, params={'code': 'fixture', 'state': started['state']}, follow_redirects=False)
    assert result.status_code == 307
    assert 'error=' in result.headers['location']
    assert 'connected=true' not in result.headers['location']


@pytest.mark.parametrize(
    ('provider', 'tab', 'error_param'),
    [('drive', 'google', 'google_error'), ('calendar', 'calendar', 'calendar_error')],
)
def test_denied_authorization_returns_to_its_settings_tab(client, headers, google, provider, tab, error_param):
    init, callback = paths(provider)
    params = {'redirect': '/workspace/settings?tab=google#drive'} if provider == 'drive' else {}
    started = client.get(init, headers=headers(), params=params)
    assert started.status_code == 200
    state = started.json()['state']
    denied = {'error': 'access_denied', 'state': state}
    response = client.get(callback, params=denied, follow_redirects=False)
    assert response.status_code == 307, response.text
    redirect = urlsplit(response.headers['location'])
    assert redirect.path == '/workspace/settings'
    assert parse_qs(redirect.query) == {'tab': [tab], error_param: ['access_denied']}
    if provider == 'drive':
        assert redirect.fragment == 'drive'
    assert not google[1].post.called
    assert client.get(callback, params=denied, follow_redirects=False).status_code == 400


@pytest.mark.parametrize('provider', ['drive', 'calendar'])
def test_missing_provider_secret_prevents_starting_oauth(client, headers, google, monkeypatch, provider):
    from app.core.config import settings

    monkeypatch.setattr(settings, 'google_client_secret', '')
    init, _ = paths(provider)
    assert client.get(init, headers=headers()).status_code == 503
    assert not google[0].values


@pytest.mark.parametrize(
    ('provider', 'token_prefix', 'path'),
    [
        ('drive', 'google_workspace_tokens', '/api/v1/drive/auth/disconnect'),
        ('calendar', 'google_calendar_tokens', '/api/v1/calendar/google/disconnect'),
    ],
)
def test_observer_can_remove_only_their_own_google_authorization(
    client, headers, actors, google, monkeypatch, provider, token_prefix, path
):
    from app.core.credential_cache import encode

    cache, _ = google
    observer_id = actors[0][3].id
    owner_id = actors[0][0].id
    token = {'access_token': 'fixture-google-token', 'expires_at': time.time() - 1}
    for user_id in (observer_id, owner_id):
        key = f'{token_prefix}:{user_id}'
        cache.setex(f'cache:{key}', 3600, encode(key, token))
    monkeypatch.setattr('app.core.cache.redis_client', cache)

    authorization = headers(3)

    def connection():
        response = client.get('/api/v1/integrations/status', headers=authorization)
        assert response.status_code == 200
        assert 'fixture-google-token' not in response.text
        return next(item for item in response.json()['providers'] if item['id'] == provider)

    assert connection()['state'] == 'authorization_expired'
    assert connection()['authorization_stored'] is True
    assert client.delete(path).status_code == 401
    assert client.delete(path, headers=authorization).status_code == 200
    assert connection()['state'] == 'not_connected'
    assert f'cache:{token_prefix}:{owner_id}' in cache.values
    assert client.delete(path, headers=authorization).status_code == 200

    def unavailable(*args):
        raise ConnectionError('Cache unavailable')

    monkeypatch.setattr(cache, 'get', unavailable)
    monkeypatch.setattr(cache, 'delete', unavailable)
    assert connection()['state'] == 'unknown'
    assert client.delete(path, headers=authorization).status_code == 503


@pytest.mark.parametrize('provider', ['drive', 'calendar'])
def test_disconnect_cancels_pending_continuations_only_for_its_provider(client, headers, google, provider):
    init, callback = paths(provider)
    other_provider = 'calendar' if provider == 'drive' else 'drive'
    other_init, other_callback = paths(other_provider)
    authorization = headers()
    state = client.get(init, headers=authorization).json()['state']
    other_state = client.get(other_init, headers=authorization).json()['state']
    assert client.delete(callback.replace('/callback', '/disconnect'), headers=authorization).status_code == 200

    assert client.get(callback, params={'code': 'fixture', 'state': state}).status_code == 400
    google[1].post.assert_not_awaited()
    result = client.get(other_callback, params={'code': 'fixture', 'state': other_state}, follow_redirects=False)
    assert result.status_code == 307 and 'connected=true' in result.headers['location']

    new_state = client.get(init, headers=authorization).json()['state']
    result = client.get(callback, params={'code': 'fixture', 'state': new_state}, follow_redirects=False)
    assert result.status_code == 307 and 'connected=true' in result.headers['location']


@pytest.mark.parametrize('provider', ['drive', 'calendar'])
def test_disconnect_while_google_is_responding_does_not_restore_authorization(
    client, headers, actors, google, provider
):
    from app.core import integration_oauth

    init, callback = paths(provider)
    authorization = headers()
    user_id = actors[0][0].id
    state = client.get(init, headers=authorization).json()['state']
    token_response = google[1].post.return_value

    async def finish_exchange_after_disconnect(*args, **kwargs):
        integration_oauth.disconnect(provider, user_id)
        return token_response

    google[1].post.side_effect = finish_exchange_after_disconnect
    result = client.get(callback, params={'code': 'fixture', 'state': state}, follow_redirects=False)
    assert result.status_code == 307
    assert 'connection_failed' in result.headers['location']
    assert 'cache:' + integration_oauth.token_key(provider, user_id) not in google[0].values


def test_google_operations_keep_drive_and_calendar_authorizations_separate(monkeypatch):
    from app.core.cache import cache_get, cache_set
    from app.services.google_workspace import GoogleWorkspaceService, TokenExpiredError

    cache = StateStore()
    monkeypatch.setattr('app.core.cache.redis_client', cache)
    for token_prefix, token in (
        ('google_workspace_tokens', 'test-drive-access'),
        ('google_calendar_tokens', 'test-calendar-access'),
    ):
        cache_set(f'{token_prefix}:1', {'access_token': token, 'expires_at': time.time() + 1800})
    service = GoogleWorkspaceService(1)
    assert asyncio.run(service.get_access_token()) == 'test-drive-access'
    assert asyncio.run(service.get_access_token(calendar=True)) == 'test-calendar-access'
    cache.delete('cache:google_workspace_tokens:1')
    with pytest.raises(TokenExpiredError):
        asyncio.run(service.get_access_token())
    assert asyncio.run(service.get_access_token(calendar=True)) == 'test-calendar-access'

    calendar_key = 'google_calendar_tokens:1'
    old_token = {'access_token': 'test-old-access', 'refresh_token': 'test-refresh', 'expires_at': 0}
    cache_set(calendar_key, old_token)

    async def disconnected_during_refresh(_):
        cache.delete(f'cache:{calendar_key}')
        return {'access_token': 'test-renewed-access', 'expires_at': time.time() + 1800}

    monkeypatch.setattr(service, '_refresh_token', disconnected_during_refresh)
    with pytest.raises(TokenExpiredError):
        asyncio.run(service.get_access_token(calendar=True))
    assert cache.get(f'cache:{calendar_key}') is None

    cache_set(calendar_key, old_token)

    async def refreshed(_):
        return {'access_token': 'test-renewed-access', 'expires_at': time.time() + 1800}

    monkeypatch.setattr(service, '_refresh_token', refreshed)
    assert asyncio.run(service.get_access_token(calendar=True)) == 'test-renewed-access'
    assert cache_get(calendar_key)['access_token'] == 'test-renewed-access'


def test_calendar_read_preserves_radar_session_on_provider_refusal(
    client, headers, actors, google, monkeypatch
):
    from app.core.cache import cache_set

    cache, provider = google
    monkeypatch.setattr('app.core.cache.redis_client', cache)
    cache_set(
        f'google_calendar_tokens:{actors[0][0].id}',
        {'access_token': 'test-calendar-access', 'expires_at': time.time() + 1800},
    )
    params = {'start_date': '2026-07-01', 'end_date': '2026-07-31'}
    authorization = headers()
    provider.get.return_value = httpx.Response(200, json={
        'items': [{
            'id': 'calendar-event', 'summary': 'Réunion de recette',
            'start': {'date': '2026-07-06'}, 'end': {'date': '2026-07-07'},
        }]
    })
    response = client.get('/api/v1/calendar/google/events', headers=authorization, params=params)
    assert response.status_code == 200
    assert response.json()[0]['summary'] == 'Réunion de recette'
    provider.get.return_value = httpx.Response(401, text='private-google-error')
    response = client.get('/api/v1/calendar/google/events', headers=authorization, params=params)
    assert response.status_code == 403
    assert 'private-google-error' not in response.text
    assert client.get('/api/v1/subscription/current', headers=authorization).status_code == 200


def test_calendar_reads_every_google_page_and_respects_local_date_bounds(
    client, headers, actors, google, monkeypatch
):
    from app.core.cache import cache_set

    cache, provider = google
    monkeypatch.setattr('app.core.cache.redis_client', cache)
    cache_set(
        f'google_calendar_tokens:{actors[0][0].id}',
        {'access_token': 'test-calendar-access', 'expires_at': time.time() + 1800},
    )
    path = '/api/v1/calendar/google/events'
    authorization = headers()
    params = {'start_at': '2026-03-29T00:00:00+01:00', 'end_before': '2026-03-31T00:00:00+02:00'}
    invalid = client.get(path, headers=authorization, params={**params, 'end_before': params['start_at']})
    assert invalid.status_code == 422
    assert not provider.get.called

    provider.get.side_effect = [
        httpx.Response(200, json={'items': [], 'nextPageToken': 'suite-google'}),
        httpx.Response(200, json={'items': [
            {
                'id': 'meeting-in-next-page', 'summary': 'Réunion sur deux jours',
                'start': {'date': '2026-03-29'}, 'end': {'date': '2026-03-31'},
            },
        ]}),
    ]
    response = client.get(path, headers=authorization, params=params)
    assert response.status_code == 200, response.text
    [item] = response.json()
    assert (item['id'], item['start'], item['end'], item['all_day']) == (
        'meeting-in-next-page', '2026-03-29', '2026-03-31', True,
    )
    second_request = provider.get.await_args_list[1].kwargs['params']
    assert second_request['timeMin'] == params['start_at']
    assert second_request['timeMax'] == params['end_before']
    assert second_request['pageToken'] == 'suite-google'

    provider.get.side_effect = [
        httpx.Response(200, json={'nextPageToken': 'suite-google'}),
        httpx.Response(200, json={'nextPageToken': 'suite-google'}),
    ]
    loop = client.get(path, headers=authorization, params=params)
    assert loop.status_code == 502
    assert 'suite-google' not in loop.text


@pytest.mark.parametrize('provider', ['drive', 'calendar'])
def test_missing_access_token_never_creates_a_google_authorization(client, headers, google, provider):
    init, callback = paths(provider)
    started = client.get(init, headers=headers())
    google[1].post.return_value = httpx.Response(200, json={'access_token': None})
    result = client.get(
        callback, params={'code': 'fixture', 'state': started.json()['state']}, follow_redirects=False
    )
    assert result.status_code == 307
    assert 'connection_failed' in result.headers['location']
    assert not google[1].get.called
    assert not any(key.startswith('cache:') for key in google[0].values)
    assert client.get(callback, params={'code': 'fixture', 'state': started.json()['state']}).status_code == 400
