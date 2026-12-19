"""Phase 1B-C.1 regression tests: auth rate limits and limiter memory safety.

Everything here is database-independent. The tests exercise the real limiter,
the real route dependencies, and the real authentication handlers with tiny
in-memory fakes. No PostgreSQL connection, schema operation, Google API call or
TestClient app startup is involved (the one TestClient case uses a standalone
two-route app with no database dependency).
"""

import asyncio
import json
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi import Depends, FastAPI, HTTPException
from fastapi.testclient import TestClient
from pydantic import BaseModel
from starlette.requests import Request

from app import config
from app.main import app
from app.routes import auth_routes as ar
from app.schemas.auth_schema import (
    EmailRegisterRequest,
    PhoneOnly,
    RegisterRequest,
)
from app.utils import rate_limit
from app.utils.proxy import client_ip

CLIENT_A = "203.0.113.10"
CLIENT_B = "2001:db8::10"
ATTACKER = "198.51.100.99"
PROXY = "10.0.0.1"


def _request(path="/auth/google", client=CLIENT_A, body=None, xff=None):
    """Build a bare ASGI request with a controlled peer/body."""
    raw = b""
    headers = []
    if body is not None:
        raw = json.dumps(body).encode()
        headers.append((b"content-type", b"application/json"))
    if xff is not None:
        headers.append((b"x-forwarded-for", xff.encode()))
    scope = {
        "type": "http",
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "headers": headers,
        "client": (client, 50000) if client else None,
        "server": ("testserver", 80),
    }

    async def receive():
        return {"type": "http.request", "body": raw, "more_body": False}

    return Request(scope, receive)


def _run_google(body, client=CLIENT_A, xff=None):
    asyncio.run(
        ar._google_login_rate_limit(
            _request(path="/auth/google", client=client, body=body, xff=xff)
        )
    )


def _expect_429(call):
    with pytest.raises(HTTPException) as exc_info:
        call()
    assert exc_info.value.status_code == 429
    assert int(exc_info.value.headers["Retry-After"]) > 0
    return exc_info.value


def _route_calls(path):
    for route in app.routes:
        if getattr(route, "path", None) == path and "POST" in getattr(
            route, "methods", set()
        ):
            return [dep.call for dep in route.dependant.dependencies]
    raise AssertionError(f"route not found: {path}")


def _rate_dependency(path):
    for call in _route_calls(path):
        if getattr(call, "__name__", None) == "dependency":
            return call
    raise AssertionError(f"rate-limit dependency not found on {path}")


@pytest.fixture(autouse=True)
def _clean_limiter():
    rate_limit.reset()
    yield
    rate_limit.reset()


@pytest.fixture()
def clock(monkeypatch):
    value = [1000.0]
    monkeypatch.setattr(rate_limit.time, "monotonic", lambda: value[0])
    return value


# ---------------------------------------------------------------------------
# Google endpoint limits
# ---------------------------------------------------------------------------
def test_google_allows_ten_id_token_requests_then_rejects():
    body = {"id_token": "x" * 20}
    for _ in range(10):
        _run_google(body)
    _expect_429(lambda: _run_google(body))


def test_google_hourly_limit_is_enforced(clock):
    body = {"id_token": "x" * 20}
    for _ in range(3):
        for _ in range(10):
            _run_google(body)
        clock[0] += 61

    # Thirty requests were allowed inside the hour; the minute window is empty
    # again, so the rejection must come from the hourly bucket.
    _expect_429(lambda: _run_google(body))


def test_google_access_token_path_has_stricter_limit():
    body = {"access_token": "x" * 20}
    for _ in range(5):
        _run_google(body)
    _expect_429(lambda: _run_google(body))


def test_google_limit_applies_regardless_of_token_validity():
    body = {"id_token": "not-a-real-token"}
    for _ in range(10):
        _run_google(body)
    _expect_429(lambda: _run_google(body))


def test_google_id_token_path_cannot_bypass_common_limit():
    # The route prefers a non-empty id_token. The stricter access-token limit
    # must not accidentally replace the common limit for this request.
    body = {"id_token": "x" * 20, "access_token": "y" * 20}
    for _ in range(10):
        _run_google(body)
    _expect_429(lambda: _run_google(body))


def test_google_429_includes_retry_after():
    body = {"id_token": "x" * 20}
    for _ in range(10):
        _run_google(body)
    exc = _expect_429(lambda: _run_google(body))
    assert exc.headers["Retry-After"].isdigit()


def test_google_dependency_does_not_consume_request_body():
    class Payload(BaseModel):
        id_token: str | None = None
        access_token: str | None = None

    test_app = FastAPI()

    @test_app.post(
        "/x", dependencies=[Depends(ar._google_login_rate_limit)]
    )
    def endpoint(payload: Payload):
        return {"id_token": payload.id_token}

    with TestClient(test_app) as client:
        response = client.post("/x", json={"id_token": "x" * 20})

    assert response.status_code == 200
    assert response.json() == {"id_token": "x" * 20}


# ---------------------------------------------------------------------------
# Account enumeration and registration
# ---------------------------------------------------------------------------
def test_check_user_limit_is_twenty_per_minute():
    dependency = _rate_dependency("/auth/check-user")
    for _ in range(20):
        dependency(_request(path="/auth/check-user"))
    _expect_429(lambda: dependency(_request(path="/auth/check-user")))


def test_register_limit_is_five_per_minute():
    dependency = _rate_dependency("/auth/register")
    for _ in range(5):
        dependency(_request(path="/auth/register"))
    _expect_429(lambda: dependency(_request(path="/auth/register")))


def test_register_email_limit_is_five_per_minute():
    dependency = _rate_dependency("/auth/register/email")
    for _ in range(5):
        dependency(_request(path="/auth/register/email"))
    _expect_429(lambda: dependency(_request(path="/auth/register/email")))


class _EmptyQuery:
    def filter(self, *args, **kwargs):
        return self

    def order_by(self, *args, **kwargs):
        return self

    def first(self):
        return None


class _EmptySession:
    def query(self, *args, **kwargs):
        return _EmptyQuery()


def test_register_still_requires_phone_otp_proof():
    payload = RegisterRequest(
        phone_number="9999999999",
        username="newuser",
        password="StrongPass1!",
    )
    with pytest.raises(HTTPException) as exc_info:
        ar.register(payload, db=_EmptySession())
    assert exc_info.value.status_code == 400
    assert "Verify your mobile number" in exc_info.value.detail


def test_register_email_still_requires_email_otp_proof():
    payload = EmailRegisterRequest(
        email="new@example.com",
        username="newuser",
        password="StrongPass1!",
    )
    with pytest.raises(HTTPException) as exc_info:
        ar.register_email(payload, db=_EmptySession())
    assert exc_info.value.status_code == 400
    assert "Verify your email" in exc_info.value.detail


def test_check_user_response_behavior_is_preserved():
    result = ar.check_user(PhoneOnly(phone_number="9999999999"), db=_EmptySession())
    assert result == {"exists": False, "has_password": False, "next": "send_otp"}


@pytest.mark.parametrize(
    "path,limit",
    [
        ("/auth/send-otp", 5),
        ("/auth/verify-otp", 10),
        ("/auth/send-email-otp", 5),
        ("/auth/verify-email-otp", 10),
        ("/auth/email-login", 10),
        ("/auth/login", 10),
        ("/auth/forgot-password/send-otp", 5),
        ("/auth/forgot-password/reset", 10),
    ],
)
def test_existing_auth_rate_limits_are_preserved(path, limit):
    dependency = _rate_dependency(path)
    for _ in range(limit):
        dependency(_request(path=path))
    _expect_429(lambda: dependency(_request(path=path)))


# ---------------------------------------------------------------------------
# Limiter memory safety
# ---------------------------------------------------------------------------
def test_expired_timestamps_are_removed(clock):
    assert rate_limit.hit("k", 2, 10)[0] is True
    clock[0] = 1005
    assert rate_limit.hit("k", 2, 10)[0] is True
    clock[0] = 1011
    assert rate_limit.hit("k", 2, 10)[0] is True

    assert list(rate_limit._buckets["k"].times) == [1005.0, 1011.0]


def test_idle_buckets_are_evicted_by_periodic_sweep(clock):
    rate_limit.hit("idle", 5, 60)
    assert "idle" in rate_limit._buckets

    clock[0] += 100
    rate_limit.hit("active", 5, 60)

    assert "idle" not in rate_limit._buckets
    assert "active" in rate_limit._buckets


def test_capacity_reclaims_expired_bucket_without_scanning_every_request(
    clock, monkeypatch
):
    monkeypatch.setattr(rate_limit, "_MAX_BUCKETS", 1)
    monkeypatch.setattr(rate_limit, "_SWEEP_INTERVAL_SECONDS", 10**9)

    rate_limit.hit("old", 5, 60)
    clock[0] += 100
    assert rate_limit.hit("new", 5, 60)[0] is True

    assert "old" not in rate_limit._buckets
    assert "new" in rate_limit._buckets


def test_maximum_bucket_count_is_enforced(clock, monkeypatch):
    monkeypatch.setattr(rate_limit, "_MAX_BUCKETS", 3)
    for key in ("a", "b", "c"):
        assert rate_limit.hit(key, 5, 60)[0] is True

    allowed, retry_after = rate_limit.hit("d", 5, 60)

    assert allowed is False
    assert retry_after > 0
    assert len(rate_limit._buckets) == 3
    assert "d" not in rate_limit._buckets


def test_active_buckets_survive_capacity_pressure(clock, monkeypatch):
    monkeypatch.setattr(rate_limit, "_MAX_BUCKETS", 1)
    assert rate_limit.hit("a", 5, 60)[0] is True

    assert rate_limit.hit("b", 5, 60)[0] is False
    assert rate_limit.hit("a", 5, 60)[0] is True

    assert list(rate_limit._buckets) == ["a"]
    assert len(rate_limit._buckets["a"].times) == 2


def test_concurrent_requests_do_not_corrupt_bucket_state():
    def attempt(_):
        return rate_limit.hit("same-client", 10, 60)[0]

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(attempt, range(100)))

    assert sum(results) == 10
    assert len(rate_limit._buckets) == 1
    assert len(rate_limit._buckets["same-client"].times) == 10


def test_reset_clears_all_state(clock):
    rate_limit.hit("a", 5, 60)
    rate_limit.hit("b", 5, 60)
    rate_limit.reset()
    assert len(rate_limit._buckets) == 0

    rate_limit.hit("a", 5, 60)
    rate_limit.reset("a")
    assert "a" not in rate_limit._buckets


def test_sliding_window_semantics_remain_correct(clock):
    assert rate_limit.hit("k", 2, 10)[0] is True
    clock[0] = 1005
    assert rate_limit.hit("k", 2, 10)[0] is True
    clock[0] = 1006
    assert rate_limit.hit("k", 2, 10)[0] is False
    clock[0] = 1011
    assert rate_limit.hit("k", 2, 10)[0] is True


def test_bucket_keys_are_bounded():
    rate_limit.hit("x" * 10000, 1, 60)
    stored = next(iter(rate_limit._buckets))
    assert len(stored) <= rate_limit._MAX_KEY_CHARS
    assert stored.startswith("sha256:")

    rate_limit.hit("", 1, 60)
    assert "invalid" in rate_limit._buckets


# ---------------------------------------------------------------------------
# Trusted-proxy behavior for the new endpoints
# ---------------------------------------------------------------------------
def test_untrusted_forwarded_headers_cannot_bypass_google_limit(monkeypatch):
    monkeypatch.setattr(config, "TRUST_PROXY_HEADERS", False)
    body = {"id_token": "x" * 20}
    for index in range(10):
        _run_google(body, client=ATTACKER, xff=f"203.0.113.{100 + index}")
    _expect_429(
        lambda: _run_google(body, client=ATTACKER, xff="203.0.113.200")
    )


def test_trusted_proxy_chain_resolves_the_real_client(monkeypatch):
    monkeypatch.setattr(config, "TRUST_PROXY_HEADERS", True)
    monkeypatch.setattr(config, "TRUSTED_PROXY_IPS", [PROXY])

    request = _request(client=PROXY, xff=f"{CLIENT_A}, {PROXY}")
    assert client_ip(request) == CLIENT_A


def test_trusted_proxy_clients_get_separate_buckets(monkeypatch):
    monkeypatch.setattr(config, "TRUST_PROXY_HEADERS", True)
    monkeypatch.setattr(config, "TRUSTED_PROXY_IPS", [PROXY])
    body = {"id_token": "x" * 20}

    for _ in range(10):
        _run_google(body, client=PROXY, xff=f"{CLIENT_A}, {PROXY}")
    for _ in range(10):
        _run_google(body, client=PROXY, xff=f"{CLIENT_B}, {PROXY}")

    _expect_429(
        lambda: _run_google(body, client=PROXY, xff=f"{CLIENT_A}, {PROXY}")
    )
    _expect_429(
        lambda: _run_google(body, client=PROXY, xff=f"{CLIENT_B}, {PROXY}")
    )


def test_malformed_and_oversized_forwarding_chains_fall_back(monkeypatch):
    monkeypatch.setattr(config, "TRUST_PROXY_HEADERS", True)
    monkeypatch.setattr(config, "TRUSTED_PROXY_IPS", [PROXY])

    assert client_ip(_request(client=PROXY, xff="not-an-ip")) == PROXY
    oversized = ", ".join(["203.0.113.10"] * 33 + [PROXY])
    assert client_ip(_request(client=PROXY, xff=oversized)) == PROXY
