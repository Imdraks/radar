"""Real Redis envelope migration on an explicitly loopback test broker, without FLUSH."""

import os
import uuid
from urllib.parse import urlsplit
import redis
from app.core import cache
from app.core.credential_cache import migrate, decode


def check_shared_auth_budget(client):
    from starlette.requests import Request
    from app.core.security_middleware import shared_auth_budget

    # Unique test identifier, with expiry and cleanup on the isolated broker.
    route = "/api/v1/auth/login"
    test_peer = "test-" + uuid.uuid4().hex
    request = Request({"type": "http", "path": route, "headers": [], "client": (test_peer, 1234)})
    key = f"radar:auth-rate:v1:{route}:{test_peer}"
    try:
        limits = {"max": 2, "window": 60}
        assert shared_auth_budget(request, limits)
        assert shared_auth_budget(request, limits)
        assert not shared_auth_budget(request, limits)
        assert 0 < client.ttl(key) <= 60
        print("PASS actual Redis auth budget: shared counter, configured limit, expiry")
    finally:
        client.delete(key)


def main():
    url = os.environ.get("RADAR_TEST_REDIS_URL", "")
    if os.environ.get("TESTING") != "true" or urlsplit(url).hostname not in {
        "localhost",
        "127.0.0.1",
    }:
        raise RuntimeError("Explicit disposable loopback Redis required")
    client = redis.from_url(url, decode_responses=True)
    cache.redis_client = client
    check_shared_auth_budget(client)
    key = "cache:google_workspace_tokens:" + uuid.uuid4().hex
    try:
        client.setex(key, 120, '{"access_token":"PRIVATE-TEST-TOKEN"}')
        before = client.ttl(key)
        migrate()
        after = client.ttl(key)
        raw = client.get(key)
        assert "PRIVATE-TEST-TOKEN" not in raw
        assert (
            decode(key.removeprefix("cache:"), raw)["access_token"]
            == "PRIVATE-TEST-TOKEN"
        )
        assert 0 < after <= before
        assert before - after < 5
        print(
            "PASS actual Redis migration: encrypted value, owner scope, original TTL preserved"
        )
    finally:
        client.delete(key)


if __name__ == "__main__":
    main()
