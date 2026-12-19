"""
Google (Gmail) sign-in.

The mobile app obtains a Google ID token and posts it here. The token is
verified server-side against Google's public keys, the audience is checked
against the configured client id, and only then is a new account created.
Existing accounts are never linked by email; that requires a future explicit,
re-authenticated linking flow.

Email is therefore never "accepted because it looked like an email" - it has
been cryptographically proved by Google.

JWKS cache security
-------------------
Google publishes the RSA keys used to sign ID tokens as a JWKS document. That
document changes when Google rotates keys, so this module keeps a small,
process-local cache with a bounded lifetime and a controlled refresh path:

* A fetched document is validated before it is cached. Malformed documents are
  never cached and never used.
* Cached keys are trusted for ``GOOGLE_JWKS_CACHE_TTL`` seconds, measured with a
  monotonic clock. Only a successful fetch updates the cache timestamp, so a
  failed request can never extend the lifetime of old keys.
* A token whose ``kid`` is not in the cached set triggers at most one refresh
  per ``GOOGLE_JWKS_REFRESH_COOLDOWN`` seconds. If the key is still unknown
  after that refresh the token is rejected.
* Refreshes are single-flight: concurrent callers wait for one in-progress
  fetch instead of stampeding Google.

This cache is *not* distributed. Multiple workers each keep their own copy; the
key rotation handling above is still correct per worker because every worker
can refresh independently.
"""

import base64
import binascii
import logging
import threading
import time
from dataclasses import dataclass

import httpx
from fastapi import HTTPException
from jose import jwt

from app.config import (
    GOOGLE_CLIENT_ID,
    GOOGLE_JWKS_CACHE_TTL,
    GOOGLE_JWKS_REFRESH_COOLDOWN,
    GOOGLE_JWKS_TIMEOUT,
)

logger = logging.getLogger(__name__)

GOOGLE_JWKS_URL = "https://www.googleapis.com/oauth2/v3/certs"
GOOGLE_TOKENINFO_URL = "https://oauth2.googleapis.com/tokeninfo"
GOOGLE_ISSUER = "accounts.google.com"

_ALLOWED_KTY = "RSA"
_ALLOWED_USE = "sig"
_ALLOWED_ALG = "RS256"

_CACHE_TTL_SECONDS = max(1, GOOGLE_JWKS_CACHE_TTL)
_REFRESH_COOLDOWN_SECONDS = max(0, GOOGLE_JWKS_REFRESH_COOLDOWN)

# Explicit, bounded timeouts for every phase of the JWKS fetch. TLS
# certificate verification is deliberately left at the httpx default (on).
_HTTP_TIMEOUT = httpx.Timeout(
    connect=GOOGLE_JWKS_TIMEOUT,
    read=GOOGLE_JWKS_TIMEOUT,
    write=GOOGLE_JWKS_TIMEOUT,
    pool=GOOGLE_JWKS_TIMEOUT,
)

# Cache state. All of it is guarded by ``_cache_condition``; the actual HTTP
# fetch happens outside the lock so unrelated verification never blocks on it.
_monotonic = time.monotonic
_cache_condition = threading.Condition()
_jwks_document: dict | None = None
_jwks_fetched_at = float("-inf")
_refresh_in_progress = False
_last_refresh_attempt_at = float("-inf")
_last_refresh_failed = False
_last_rotation_refresh_at = float("-inf")


class _InvalidJwks(Exception):
    """Raised when a fetched JWKS document fails validation."""


@dataclass(frozen=True)
class GoogleIdentity:
    sub: str
    email: str
    email_verified: bool
    name: str | None = None
    picture: str | None = None


def _b64url_to_positive_int(value: object) -> int | None:
    """Decode a base64url JWK parameter into a positive integer."""
    if not isinstance(value, str) or not value:
        return None
    try:
        padded = value + "=" * (-len(value) % 4)
        raw = base64.urlsafe_b64decode(padded.encode("ascii"))
    except (binascii.Error, ValueError, UnicodeEncodeError):
        return None
    if not raw:
        return None
    number = int.from_bytes(raw, "big")
    return number if number > 0 else None


def _validate_jwks(document: object) -> dict[str, dict]:
    """Validate a JWKS document and return its usable keys by ``kid``.

    Raises :class:`_InvalidJwks` when the document is not a non-empty JWKS with
    at least one usable RS256 signing key. Keys are only accepted when their
    structure is sound; keys of an unsupported type/use/algorithm are ignored
    (Google may publish keys for other purposes), but a document with no usable
    key is rejected outright. Duplicate ``kid`` values are always rejected.
    """
    if not isinstance(document, dict):
        raise _InvalidJwks("JWKS is not a JSON object")

    keys = document.get("keys")
    if not isinstance(keys, list) or not keys:
        raise _InvalidJwks("JWKS has no keys")

    by_kid: dict[str, dict] = {}
    seen_kids: set[str] = set()
    for index, key in enumerate(keys):
        if not isinstance(key, dict):
            raise _InvalidJwks(f"key {index} is not an object")

        kid = key.get("kid")
        if not isinstance(kid, str) or not kid.strip():
            raise _InvalidJwks(f"key {index} has no kid")
        # Duplicates are rejected even when one of the keys would be skipped
        # below; two keys with the same id make key selection ambiguous.
        if kid in seen_kids:
            raise _InvalidJwks(f"duplicate kid {kid!r}")
        seen_kids.add(kid)

        # Unsupported key types / uses / algorithms are not usable for ID-token
        # verification. Skip them; the document is only rejected if nothing
        # usable remains. ``use`` and ``alg`` may legitimately be absent.
        if key.get("kty") != _ALLOWED_KTY:
            continue
        if key.get("use") is not None and key.get("use") != _ALLOWED_USE:
            continue
        if key.get("alg") is not None and key.get("alg") != _ALLOWED_ALG:
            continue

        n = _b64url_to_positive_int(key.get("n"))
        e = _b64url_to_positive_int(key.get("e"))
        if n is None or e is None:
            # A key claiming to be an RS256 signing key but carrying broken
            # public parameters is malformed: reject the whole document.
            raise _InvalidJwks(f"key {kid!r} has malformed RSA parameters")

        by_kid[kid] = key

    if not by_kid:
        raise _InvalidJwks("JWKS has no usable RSA signing key")
    return by_kid


def _download_jwks() -> dict:
    """Fetch and validate Google's JWKS, returning a sanitised document."""
    try:
        response = httpx.get(GOOGLE_JWKS_URL, timeout=_HTTP_TIMEOUT)
        response.raise_for_status()
        document = response.json()
    except Exception as exc:  # network error, bad status, invalid JSON
        logger.error("Could not fetch Google signing keys: %s", exc)
        raise HTTPException(
            status_code=503, detail="Google sign-in is temporarily unavailable"
        )

    try:
        by_kid = _validate_jwks(document)
    except _InvalidJwks as exc:
        logger.error("Google signing keys response was rejected: %s", exc)
        raise HTTPException(
            status_code=503, detail="Google sign-in is temporarily unavailable"
        )

    # Cache/use only the keys that passed validation.
    return {"keys": list(by_kid.values())}


def _document_keys(document: object) -> list:
    if isinstance(document, dict):
        keys = document.get("keys")
        if isinstance(keys, list):
            return keys
    return []


def _document_has_kid(document: object, kid: object) -> bool:
    if not isinstance(kid, str) or not kid:
        return False
    return any(
        isinstance(key, dict) and key.get("kid") == kid
        for key in _document_keys(document)
    )


def _cache_is_fresh(now: float) -> bool:
    return (
        _jwks_document is not None
        and (now - _jwks_fetched_at) < _CACHE_TTL_SECONDS
    )


def _install(document: dict) -> None:
    """Store a validated document. Caller must hold ``_cache_condition``."""
    global _jwks_document, _jwks_fetched_at, _last_refresh_failed
    _jwks_document = document
    _jwks_fetched_at = _monotonic()
    _last_refresh_failed = False


class GoogleAuthService:
    @staticmethod
    def is_configured() -> bool:
        return bool(GOOGLE_CLIENT_ID)

    @staticmethod
    def clear_cache() -> None:
        """Drop all cached state (used by tests and operational reloads)."""
        global _jwks_document, _jwks_fetched_at, _refresh_in_progress
        global _last_refresh_attempt_at, _last_refresh_failed, _last_rotation_refresh_at
        with _cache_condition:
            _jwks_document = None
            _jwks_fetched_at = float("-inf")
            _refresh_in_progress = False
            _last_refresh_attempt_at = float("-inf")
            _last_refresh_failed = False
            _last_rotation_refresh_at = float("-inf")
            _cache_condition.notify_all()

    @staticmethod
    def _fetch_jwks() -> dict:
        """Return a non-expired validated JWKS, refreshing if necessary."""
        global _refresh_in_progress, _last_refresh_attempt_at, _last_refresh_failed

        with _cache_condition:
            if _cache_is_fresh(_monotonic()):
                return _jwks_document

            # Single-flight: if someone is already refreshing, wait and then
            # use the result instead of issuing a duplicate request.
            while _refresh_in_progress:
                _cache_condition.wait()
                if _cache_is_fresh(_monotonic()):
                    return _jwks_document

            if _cache_is_fresh(_monotonic()):
                return _jwks_document

            now = _monotonic()
            if (
                _last_refresh_failed
                and (now - _last_refresh_attempt_at) < _REFRESH_COOLDOWN_SECONDS
            ):
                # A very recent attempt failed. Back off briefly instead of
                # hammering Google on every request.
                raise HTTPException(
                    status_code=503,
                    detail="Google sign-in is temporarily unavailable",
                )

            _refresh_in_progress = True
            _last_refresh_attempt_at = now
            _last_refresh_failed = True  # pessimistic until we install keys

        try:
            document = _download_jwks()
        except BaseException:
            with _cache_condition:
                _refresh_in_progress = False
                _cache_condition.notify_all()
            raise

        with _cache_condition:
            _install(document)
            _refresh_in_progress = False
            _cache_condition.notify_all()
        return document

    @staticmethod
    def _refresh_jwks_for_unknown_kid() -> dict | None:
        """Cooldown-limited refresh triggered by an unknown ``kid``.

        Returns the current document when a refresh is not permitted (cooldown)
        or the newest document after a successful refresh. Raises a 503 when the
        fetch itself fails; the caller then fails closed.
        """
        global _refresh_in_progress, _last_refresh_attempt_at
        global _last_refresh_failed, _last_rotation_refresh_at

        with _cache_condition:
            # Wait for any in-flight fetch so we observe its result.
            while _refresh_in_progress:
                _cache_condition.wait()

            now = _monotonic()
            if (now - _last_rotation_refresh_at) < _REFRESH_COOLDOWN_SECONDS:
                # Already refreshed recently for an unknown kid; do not issue
                # another Google request during the cooldown.
                return _jwks_document
            if (
                _last_refresh_failed
                and (now - _last_refresh_attempt_at) < _REFRESH_COOLDOWN_SECONDS
            ):
                return _jwks_document

            _refresh_in_progress = True
            _last_rotation_refresh_at = now
            _last_refresh_attempt_at = now
            _last_refresh_failed = True

        try:
            document = _download_jwks()
        except BaseException:
            with _cache_condition:
                _refresh_in_progress = False
                _cache_condition.notify_all()
            raise

        with _cache_condition:
            _install(document)
            _refresh_in_progress = False
            _cache_condition.notify_all()
        return document

    @classmethod
    def _decode_id_token(cls, id_token: str, jwks: dict) -> dict:
        return jwt.decode(
            id_token,
            jwks,
            algorithms=["RS256"],
            audience=GOOGLE_CLIENT_ID,
            access_token=None,
        )

    @classmethod
    def verify_id_token(cls, id_token: str) -> GoogleIdentity:
        if not cls.is_configured():
            raise HTTPException(
                status_code=503,
                detail="Google sign-in is not configured on this server",
            )
        if not id_token:
            raise HTTPException(status_code=400, detail="A Google ID token is required")

        try:
            jwks = cls._fetch_jwks()
        except HTTPException:
            raise
        except Exception as exc:  # defensive: never leak internals
            logger.error("Could not obtain Google signing keys: %s", exc)
            raise HTTPException(
                status_code=503, detail="Google sign-in is temporarily unavailable"
            )

        try:
            unverified_header = jwt.get_unverified_header(id_token)
        except Exception as exc:
            logger.warning("Google ID token rejected: %s", exc)
            raise HTTPException(status_code=401, detail="Google sign-in could not be verified")

        kid = unverified_header.get("kid") if isinstance(unverified_header, dict) else None

        # When a validated key set is available, the token must name one of its
        # keys. An unknown kid gets one cooldown-limited refresh (key rotation);
        # if it is still unknown afterwards the token is rejected. A token is
        # never accepted merely because its kid is unknown.
        if _document_keys(jwks) and not _document_has_kid(jwks, kid):
            try:
                refreshed = cls._refresh_jwks_for_unknown_kid()
            except HTTPException:
                raise
            except Exception as exc:
                logger.error("Google signing-key refresh failed: %s", exc)
                raise HTTPException(
                    status_code=503,
                    detail="Google sign-in is temporarily unavailable",
                )

            if (
                refreshed is not None
                and refreshed is not jwks
                and _document_has_kid(refreshed, kid)
            ):
                jwks = refreshed
            else:
                logger.warning("Google ID token references an unknown signing key")
                raise HTTPException(
                    status_code=401, detail="Google sign-in could not be verified"
                )

        try:
            claims = cls._decode_id_token(id_token, jwks)
        except HTTPException:
            raise
        except Exception as exc:
            logger.warning("Google ID token rejected: %s", exc)
            raise HTTPException(status_code=401, detail="Google sign-in could not be verified")

        if claims.get("iss") not in (GOOGLE_ISSUER, f"https://{GOOGLE_ISSUER}"):
            raise HTTPException(status_code=401, detail="Google sign-in could not be verified")

        email_verified = claims.get("email_verified")
        if isinstance(email_verified, str):
            email_verified = email_verified.strip().lower() == "true"
        if not bool(email_verified):
            raise HTTPException(
                status_code=403,
                detail="Your Google account email is not verified. Please verify it first.",
            )

        sub = str(claims.get("sub") or "").strip()
        email = str(claims.get("email") or "").strip().lower()
        if not sub or "@" not in email:
            raise HTTPException(status_code=401, detail="Google sign-in could not be verified")

        return GoogleIdentity(
            sub=sub,
            email=email,
            email_verified=True,
            name=claims.get("name"),
            picture=claims.get("picture"),
        )

    @classmethod
    def verify_access_token(cls, access_token: str) -> GoogleIdentity:
        """Fallback path: introspect an OAuth access token via tokeninfo."""
        if not cls.is_configured():
            raise HTTPException(
                status_code=503, detail="Google sign-in is not configured on this server"
            )
        try:
            response = httpx.get(
                GOOGLE_TOKENINFO_URL, params={"access_token": access_token}, timeout=10.0
            )
        except Exception as exc:  # pragma: no cover - network dependent
            logger.error("Google tokeninfo request failed: %s", exc)
            raise HTTPException(
                status_code=503, detail="Google sign-in is temporarily unavailable"
            )

        if response.status_code != 200:
            raise HTTPException(status_code=401, detail="Google sign-in could not be verified")

        data = response.json()
        if data.get("aud") != GOOGLE_CLIENT_ID:
            raise HTTPException(status_code=401, detail="Google sign-in could not be verified")

        email_verified = data.get("email_verified")
        if isinstance(email_verified, str):
            email_verified = email_verified.strip().lower() == "true"
        if not bool(email_verified):
            raise HTTPException(
                status_code=403,
                detail="Your Google account email is not verified",
            )

        sub = str(data.get("sub") or "").strip()
        email = str(data.get("email") or "").strip().lower()
        if not sub or "@" not in email:
            raise HTTPException(status_code=401, detail="Google sign-in could not be verified")

        return GoogleIdentity(
            sub=sub,
            email=email,
            email_verified=True,
            name=data.get("name"),
            picture=data.get("picture"),
        )
