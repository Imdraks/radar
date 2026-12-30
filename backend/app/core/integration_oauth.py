"""One-use Google integration state shared by workers, bound to the Radar session."""
import json
import secrets
import time
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from fastapi import HTTPException
from fastapi.responses import RedirectResponse
from redis.exceptions import WatchError
from app.core.cache import redis_client
from app.core.config import settings
from app.core.login_sessions import claims, require_session
from app.api.deps import resolve_workspace_id
from app.db.models.user import User

TTL = 600
TOKEN_PREFIX = {"drive": "google_workspace_tokens", "calendar": "google_calendar_tokens"}


def token_key(provider, user_id):
    return f"{TOKEN_PREFIX[provider]}:{user_id}"


def pending_key(key):
    return f"radar:integration-oauth:pending:{key}"


def is_configured():
    return bool(settings.google_client_id and settings.google_client_secret)


def safe_redirect(path):
    path = path or '/workspace/settings'
    parsed = urlsplit(path)
    if not path.startswith('/') or path.startswith('//') or '\\' in path or parsed.netloc or parsed.scheme or any(ord(c) < 32 for c in path):
        raise HTTPException(422, 'Chemin de retour non autorisé.')
    return path


def return_to_settings(path, **result):
    parsed = urlsplit(safe_redirect(path))
    params = [(key, value) for key, value in parse_qsl(parsed.query, keep_blank_values=True) if key not in result]
    query = urlencode([*params, *result.items()])
    destination = urlunsplit(parsed._replace(query=query))
    return RedirectResponse(url=f"{settings.frontend_url.rstrip('/')}{destination}")


def disconnect(provider, user_id):
    key = token_key(provider, user_id)
    try:
        redis_client.delete(f"cache:{key}", pending_key(key))
    except Exception:
        raise HTTPException(503, 'La connexion Google n’a pas pu être retirée de Radar.') from None
    return {"success": True}


def issue(db, user, workspace, request, provider, redirect=None):
    session = require_session(db, user, claims(request))
    # Hex keeps all 256 random bits without SQL-comment sequences such as "--"
    # that the generic query filter can mistake for an injection attempt.
    state = secrets.token_hex(32)
    payload = {'user_id': user.id, 'workspace_id': workspace.id, 'sid': str(session.id),
               'mfa_ver': user.mfa_version or 0, 'provider': provider,
               'created_at': time.time(), 'redirect': safe_redirect(redirect)}
    try:
        with redis_client.pipeline() as transaction:
            transaction.setex('radar:integration-oauth:' + state, TTL, json.dumps(payload))
            transaction.setex(pending_key(token_key(provider, user.id)), TTL, state)
            if not all(transaction.execute()):
                raise RuntimeError('State not persisted')
    except Exception:
        raise HTTPException(503, 'La connexion Google est temporairement indisponible.') from None
    return state


def validate_context(db, payload):
    user = db.query(User).filter_by(id=payload['user_id']).populate_existing().first()
    if not user or not user.is_active or not (user.is_whitelisted or user.is_superuser) or (user.mfa_version or 0) != payload['mfa_ver']:
        raise HTTPException(403, 'Accès au compte révoqué.')
    require_session(db, user, payload)
    resolve_workspace_id(db, user, payload['workspace_id'])
    return user


def consume(db, state, provider):
    if not isinstance(state, str) or not 32 <= len(state) <= 128:
        raise HTTPException(400, 'Autorisation Google invalide ou expirée.')
    try:
        raw = redis_client.getdel('radar:integration-oauth:' + state)
    except Exception:
        raise HTTPException(503, 'La connexion Google est temporairement indisponible.') from None
    try:
        payload = json.loads(raw) if raw else None
        if not payload or payload['provider'] != provider or not 0 <= time.time() - payload['created_at'] <= TTL:
            raise ValueError('Expired')
        safe_redirect(payload['redirect'])
    except (ValueError, KeyError, TypeError):
        raise HTTPException(400, 'Autorisation Google invalide ou expirée.') from None
    validate_context(db, payload)
    try:
        pending = redis_client.get(pending_key(token_key(provider, payload['user_id'])))
    except Exception:
        raise HTTPException(503, 'La connexion Google est temporairement indisponible.') from None
    if pending != state:
        raise HTTPException(400, 'Autorisation Google invalide ou expirée.')
    payload['state'] = state
    return payload


def save_tokens(db, payload, tokens):
    from app.core.credential_cache import encode
    validate_context(db, payload)  # Recheck after the external round trip too.
    key = token_key(payload['provider'], payload['user_id'])
    pending = pending_key(key)
    try:
        with redis_client.pipeline() as transaction:
            transaction.watch(pending)
            if transaction.get(pending) != payload['state']:
                raise HTTPException(409, 'Cette demande de connexion Google n’est plus active.')
            transaction.multi()
            transaction.setex('cache:' + key, 86400 * 30, encode(key, tokens))
            transaction.delete(pending)
            if not transaction.execute()[0]:
                raise RuntimeError('Tokens not persisted')
    except WatchError:
        raise HTTPException(409, 'Cette demande de connexion Google n’est plus active.') from None
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(503, 'Les autorisations Google n’ont pas pu être enregistrées.') from None
