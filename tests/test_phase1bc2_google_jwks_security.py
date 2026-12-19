"""Phase 1B-C.2 regression tests: Google JWKS cache and rotation security.

Everything is database-independent and hermetic:

* RSA keys are generated locally with the ``rsa`` library.
* JWT signing/verification uses the real ``python-jose`` implementation.
* The only mocked piece is ``httpx.get`` (or the download helper), so no live
  Google request is ever made.
* No PostgreSQL connection, schema operation or TestClient app startup occurs.

The clock used for TTL/cooldown decisions is injected through ``ga._monotonic``
so time can be advanced deterministically without mutating the global time
module.
"""

import base64
import threading
import time
from functools import lru_cache

import httpx
import pytest
import rsa
from fastapi import HTTPException
from jose import jwt

from app.services import google_auth_service as ga

CLIENT_ID = "test-client"


# ---------------------------------------------------------------------------
# Locally generated RSA keys / JWKS documents
# ---------------------------------------------------------------------------
def _b64url_uint(value: int) -> str:
    length = max(1, (value.bit_length() + 7) // 8)
    return base64.urlsafe_b64encode(value.to_bytes(length, "big")).rstrip(b"=").decode()


@lru_cache(maxsize=None)
def _key(kid: str):
    public, private = rsa.newkeys(2048)
    jwk = {
        "kty": "RSA",
        "kid": kid,
        "use": "sig",
        "alg": "RS256",
        "n": _b64url_uint(public.n),
        "e": _b64url_uint(public.e),
    }
    pem = private.save_pkcs1(format="PEM").decode()
    return jwk, pem


def _doc(*kids: str) -> dict:
    return {"keys": [_key(kid)[0] for kid in kids]}


def _claims(**overrides) -> dict:
    base = {
        "iss": "accounts.google.com",
        "aud": CLIENT_ID,
        "sub": "sub-1",
        "email": "User@Example.com",
        "email_verified": True,
        "exp": int(time.time()) + 3600,
    }
    base.update(overrides)
    return base


def _token(kid: str, signing_kid: str | None = None, **claim_overrides) -> str:
    _, pem = _key(signing_kid or kid)
    return jwt.encode(
        _claims(**claim_overrides),
        pem,
        algorithm="RS256",
        headers={"kid": kid},
    )


# ---------------------------------------------------------------------------
# HTTP mocking helpers
# ---------------------------------------------------------------------------
class _Resp:
    def __init__(self, payload=None, status_code=200, json_exc=None):
        self._payload = payload
        self._status_code = status_code
        self._json_exc = json_exc

    def raise_for_status(self):
        if self._status_code >= 400:
            request = httpx.Request("GET", ga.GOOGLE_JWKS_URL)
            response = httpx.Response(self._status_code, request=request)
            raise httpx.HTTPStatusError(
                "error", request=request, response=response
            )

    def json(self):
        if self._json_exc is not None:
            raise self._json_exc
        return self._payload


def _serve(monkeypatch, *items):
    """Patch ``httpx.get`` with a sequence of responses/exceptions.

    The last item is repeated once the sequence is exhausted.
    """
    calls = []

    def fake_get(url, **kwargs):
        calls.append((url, kwargs))
        item = items[min(len(calls) - 1, len(items) - 1)]
        if isinstance(item, BaseException):
            raise item
        return item

    monkeypatch.setattr(ga.httpx, "get", fake_get)
    return calls


@pytest.fixture(autouse=True)
def _isolated_service(monkeypatch):
    monkeypatch.setattr(ga, "GOOGLE_CLIENT_ID", CLIENT_ID)
    ga.GoogleAuthService.clear_cache()
    yield
    ga.GoogleAuthService.clear_cache()


@pytest.fixture()
def clock(monkeypatch):
    state = {"t": 10_000.0}
    monkeypatch.setattr(ga, "_monotonic", lambda: state["t"])
    return state


# ---------------------------------------------------------------------------
# Cache behavior
# ---------------------------------------------------------------------------
def test_first_verification_fetches_jwks(monkeypatch):
    calls = _serve(monkeypatch, _Resp(_doc("k1")))

    identity = ga.GoogleAuthService.verify_id_token(_token("k1"))

    assert identity.sub == "sub-1"
    assert len(calls) == 1
    assert calls[0][0] == ga.GOOGLE_JWKS_URL


def test_subsequent_verification_reuses_valid_cache(monkeypatch):
    calls = _serve(monkeypatch, _Resp(_doc("k1")))

    for _ in range(3):
        assert ga.GoogleAuthService.verify_id_token(_token("k1")).sub == "sub-1"

    assert len(calls) == 1


def test_cache_refreshes_after_ttl_expiration(monkeypatch, clock):
    calls = _serve(monkeypatch, _Resp(_doc("k1")))

    ga.GoogleAuthService.verify_id_token(_token("k1"))
    ga.GoogleAuthService.verify_id_token(_token("k1"))
    assert len(calls) == 1

    clock["t"] += ga._CACHE_TTL_SECONDS + 1
    ga.GoogleAuthService.verify_id_token(_token("k1"))

    assert len(calls) == 2


def test_failed_fetch_does_not_extend_ttl(monkeypatch, clock):
    calls = _serve(
        monkeypatch,
        _Resp(_doc("k1")),
        httpx.ConnectError("boom"),
        _Resp(_doc("k1")),
    )

    ga.GoogleAuthService.verify_id_token(_token("k1"))
    first_fetched_at = ga._jwks_fetched_at

    clock["t"] += ga._CACHE_TTL_SECONDS + 1
    with pytest.raises(HTTPException) as exc_info:
        ga.GoogleAuthService.verify_id_token(_token("k1"))
    assert exc_info.value.status_code == 503
    # The failed request must not extend the lifetime of the cached keys.
    assert ga._jwks_fetched_at == first_fetched_at

    # After the failure backoff, a successful fetch updates the timestamp.
    clock["t"] += ga._REFRESH_COOLDOWN_SECONDS + 1
    ga.GoogleAuthService.verify_id_token(_token("k1"))
    assert len(calls) == 3
    assert ga._jwks_fetched_at > first_fetched_at


def test_malformed_response_is_not_cached(monkeypatch):
    _serve(monkeypatch, _Resp({"keys": "not-a-list"}))

    with pytest.raises(HTTPException) as exc_info:
        ga.GoogleAuthService.verify_id_token(_token("k1"))

    assert exc_info.value.status_code == 503
    assert ga._jwks_document is None


# ---------------------------------------------------------------------------
# Document validation
# ---------------------------------------------------------------------------
def test_empty_keys_list_is_rejected():
    with pytest.raises(ga._InvalidJwks):
        ga._validate_jwks({"keys": []})
    with pytest.raises(ga._InvalidJwks):
        ga._validate_jwks({})


def test_duplicate_key_ids_are_rejected():
    key, _ = _key("dup")
    with pytest.raises(ga._InvalidJwks):
        ga._validate_jwks({"keys": [key, dict(key)]})


def test_duplicate_kid_is_rejected_even_for_an_unsupported_key():
    key, _ = _key("dupe")
    ec = dict(key, kty="EC")
    with pytest.raises(ga._InvalidJwks):
        ga._validate_jwks({"keys": [ec, key]})


def test_invalid_key_type_is_rejected():
    key, _ = _key("ec")
    ec = dict(key, kty="EC")
    with pytest.raises(ga._InvalidJwks):
        ga._validate_jwks({"keys": [ec]})


def test_invalid_signing_algorithm_is_rejected():
    key, _ = _key("alg")
    with pytest.raises(ga._InvalidJwks):
        ga._validate_jwks({"keys": [dict(key, alg="RS512")]})


@pytest.mark.parametrize(
    "broken",
    [
        {"n": "", "e": "AQAB"},
        {"n": "not-base64!!", "e": "AQAB"},
        {"n": None, "e": "AQAB"},
    ],
)
def test_missing_or_malformed_rsa_parameters_are_rejected(broken):
    key, _ = _key("rsa")
    candidate = dict(key)
    candidate.update(broken)
    with pytest.raises(ga._InvalidJwks):
        ga._validate_jwks({"keys": [candidate]})


def test_optional_use_and_alg_may_be_absent():
    key, _ = _key("minimal")
    minimal = {
        "kty": "RSA",
        "kid": "minimal",
        "n": key["n"],
        "e": key["e"],
    }
    validated = ga._validate_jwks({"keys": [minimal]})
    assert set(validated) == {"minimal"}


# ---------------------------------------------------------------------------
# Rotation
# ---------------------------------------------------------------------------
def test_unknown_kid_triggers_refresh_and_new_key_is_accepted(monkeypatch):
    calls = _serve(monkeypatch, _Resp(_doc("k1")), _Resp(_doc("k1", "k2")))

    ga.GoogleAuthService.verify_id_token(_token("k1"))
    identity = ga.GoogleAuthService.verify_id_token(_token("k2"))

    assert identity.sub == "sub-1"
    assert len(calls) == 2


def test_unknown_kid_remains_rejected_after_refresh(monkeypatch):
    calls = _serve(monkeypatch, _Resp(_doc("k1")))

    with pytest.raises(HTTPException) as exc_info:
        ga.GoogleAuthService.verify_id_token(_token("unknown"))

    assert exc_info.value.status_code == 401
    assert len(calls) == 2  # cold fetch + one rotation refresh


def test_repeated_unknown_kid_within_cooldown_does_not_refetch(monkeypatch, clock):
    calls = _serve(monkeypatch, _Resp(_doc("k1")))

    for _ in range(3):
        with pytest.raises(HTTPException) as exc_info:
            ga.GoogleAuthService.verify_id_token(_token("unknown"))
        assert exc_info.value.status_code == 401

    assert len(calls) == 2


def test_cooldown_expiry_allows_another_refresh(monkeypatch, clock):
    calls = _serve(monkeypatch, _Resp(_doc("k1")))

    for _ in range(2):
        with pytest.raises(HTTPException):
            ga.GoogleAuthService.verify_id_token(_token("unknown"))
    assert len(calls) == 2

    clock["t"] += ga._REFRESH_COOLDOWN_SECONDS + 1
    with pytest.raises(HTTPException):
        ga.GoogleAuthService.verify_id_token(_token("unknown"))
    assert len(calls) == 3


def test_known_cached_key_does_not_trigger_refresh(monkeypatch):
    calls = _serve(monkeypatch, _Resp(_doc("k1")))

    ga.GoogleAuthService.verify_id_token(_token("k1"))
    ga.GoogleAuthService.verify_id_token(_token("k1"))

    assert len(calls) == 1


# ---------------------------------------------------------------------------
# Concurrency
# ---------------------------------------------------------------------------
def _run_threads(worker, count=5, timeout=10):
    barrier = threading.Barrier(count)
    errors = []

    def wrapped():
        try:
            barrier.wait(timeout=timeout)
            worker()
        except BaseException as exc:  # pragma: no cover - asserted below
            errors.append(exc)

    threads = [threading.Thread(target=wrapped) for _ in range(count)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=timeout)
    return errors


def test_concurrent_cold_refresh_is_single_flight(monkeypatch):
    document = _doc("k1")
    calls = []

    def slow_download():
        calls.append(1)
        time.sleep(0.1)
        return document

    monkeypatch.setattr(ga, "_download_jwks", slow_download)

    results = []
    errors = _run_threads(lambda: results.append(ga.GoogleAuthService._fetch_jwks()))

    assert not errors
    assert len(calls) == 1
    assert len(results) == 5
    assert all(result is results[0] for result in results)


def test_concurrent_cache_reads_are_safe(monkeypatch):
    calls = _serve(monkeypatch, _Resp(_doc("k1")))
    ga.GoogleAuthService._fetch_jwks()

    results = []

    def worker():
        for _ in range(20):
            results.append(ga.GoogleAuthService._fetch_jwks())

    errors = _run_threads(worker, count=8)

    assert not errors
    assert len(calls) == 1
    assert all(result is results[0] for result in results)


def test_failed_refresh_releases_locks_and_allows_retry(monkeypatch, clock):
    def boom():
        raise RuntimeError("network down")

    monkeypatch.setattr(ga, "_download_jwks", boom)

    with pytest.raises(RuntimeError):
        ga.GoogleAuthService._fetch_jwks()

    assert ga._refresh_in_progress is False

    document = _doc("k1")
    monkeypatch.setattr(ga, "_download_jwks", lambda: document)
    clock["t"] += ga._REFRESH_COOLDOWN_SECONDS + 1

    assert ga.GoogleAuthService._fetch_jwks() is document


def test_concurrent_unknown_kid_requests_respect_cooldown(monkeypatch):
    served = _doc("k1")
    calls = []

    def download():
        calls.append(1)
        time.sleep(0.05)
        return served

    monkeypatch.setattr(ga, "_download_jwks", download)
    ga.GoogleAuthService._fetch_jwks()  # warm the cache (1 call)

    token = _token("k2")
    statuses = []

    def worker():
        try:
            ga.GoogleAuthService.verify_id_token(token)
        except HTTPException as exc:
            statuses.append(exc.status_code)

    errors = _run_threads(worker)

    assert not errors
    assert statuses == [401] * 5
    assert len(calls) == 2  # exactly one rotation refresh for the whole burst


# ---------------------------------------------------------------------------
# Network safety
# ---------------------------------------------------------------------------
def test_explicit_timeout_configuration():
    assert isinstance(ga._HTTP_TIMEOUT, httpx.Timeout)
    assert ga._HTTP_TIMEOUT.connect == ga.GOOGLE_JWKS_TIMEOUT
    assert ga._HTTP_TIMEOUT.read == ga.GOOGLE_JWKS_TIMEOUT
    assert ga._HTTP_TIMEOUT.write == ga.GOOGLE_JWKS_TIMEOUT
    assert ga._HTTP_TIMEOUT.pool == ga.GOOGLE_JWKS_TIMEOUT


def test_http_error_status_is_handled_safely(monkeypatch):
    _serve(monkeypatch, _Resp(status_code=500))

    with pytest.raises(HTTPException) as exc_info:
        ga.GoogleAuthService.verify_id_token(_token("k1"))

    assert exc_info.value.status_code == 503


def test_network_exception_is_handled_safely(monkeypatch):
    _serve(monkeypatch, httpx.ConnectError("boom"))

    with pytest.raises(HTTPException) as exc_info:
        ga.GoogleAuthService.verify_id_token(_token("k1"))

    assert exc_info.value.status_code == 503


def test_invalid_json_is_handled_safely(monkeypatch):
    _serve(monkeypatch, _Resp(json_exc=ValueError("not json")))

    with pytest.raises(HTTPException) as exc_info:
        ga.GoogleAuthService.verify_id_token(_token("k1"))

    assert exc_info.value.status_code == 503


def test_tls_verification_remains_enabled(monkeypatch):
    calls = _serve(monkeypatch, _Resp(_doc("k1")))

    ga.GoogleAuthService.verify_id_token(_token("k1"))

    url, kwargs = calls[0]
    assert url == ga.GOOGLE_JWKS_URL
    assert url.startswith("https://")
    # No explicit verify=False; httpx keeps certificate verification on.
    assert kwargs.get("verify", True) is not False
    assert "timeout" in kwargs


# ---------------------------------------------------------------------------
# Authentication regression
# ---------------------------------------------------------------------------
def test_valid_token_still_verifies_with_mocked_jwks(monkeypatch):
    _serve(monkeypatch, _Resp(_doc("k1")))

    identity = ga.GoogleAuthService.verify_id_token(
        _token("k1", name="Alice", picture="https://example.com/a.png")
    )

    assert identity.sub == "sub-1"
    assert identity.email == "user@example.com"
    assert identity.email_verified is True
    assert identity.name == "Alice"
    assert identity.picture == "https://example.com/a.png"


def test_invalid_signature_is_rejected(monkeypatch):
    calls = _serve(monkeypatch, _Resp(_doc("k1")))

    # Header claims kid=k1 but the token is signed by a different key.
    token = _token("k1", signing_kid="k2")

    with pytest.raises(HTTPException) as exc_info:
        ga.GoogleAuthService.verify_id_token(token)

    assert exc_info.value.status_code == 401
    assert len(calls) == 1  # known kid: no unnecessary rotation refresh


def test_expired_token_is_rejected(monkeypatch):
    _serve(monkeypatch, _Resp(_doc("k1")))

    with pytest.raises(HTTPException) as exc_info:
        ga.GoogleAuthService.verify_id_token(
            _token("k1", exp=int(time.time()) - 10)
        )

    assert exc_info.value.status_code == 401


def test_wrong_issuer_is_rejected(monkeypatch):
    _serve(monkeypatch, _Resp(_doc("k1")))

    with pytest.raises(HTTPException) as exc_info:
        ga.GoogleAuthService.verify_id_token(
            _token("k1", iss="https://evil.example")
        )

    assert exc_info.value.status_code == 401


def test_wrong_audience_is_rejected(monkeypatch):
    _serve(monkeypatch, _Resp(_doc("k1")))

    with pytest.raises(HTTPException) as exc_info:
        ga.GoogleAuthService.verify_id_token(_token("k1", aud="other-client"))

    assert exc_info.value.status_code == 401
