"""Rate limiting.

Two layers are used:

* ``hit()`` - the primitive, useful inside a service.
* ``rate_limit()`` - a FastAPI dependency that throttles a route by client IP
  for a fixed window and answers with a proper 429 + ``Retry-After``.

The store is in-process, which is correct for a single-instance deployment.
Swap the ``_buckets`` mapping for Redis when running more than one worker; a
per-process limit is multiplied by the number of workers.

Memory safety
-------------
``_buckets`` is an LRU-ordered, bounded mapping. Each value is a sliding
window of timestamps. Expired timestamps are pruned whenever a bucket is
touched, and a periodic sweep removes empty buckets. When the bucket cap is
reached, only genuinely empty buckets are reclaimed. If every bucket is still
active, a new client is denied rather than evicting a live counter, because
evicting active state would create an easy limit bypass.

Client identity comes from :func:`app.utils.proxy.client_ip`: forwarding headers
are honoured only for explicitly configured trusted proxies. Limits and scopes
are unchanged by that hardening.
"""

import hashlib
import threading
import time
from collections import OrderedDict, deque

from fastapi import HTTPException, Request, status

from app.config import RATE_LIMIT_MAX_BUCKETS
from app.utils.proxy import client_ip

_MAX_BUCKETS = max(1, RATE_LIMIT_MAX_BUCKETS)
_MAX_KEY_CHARS = 256
_SWEEP_INTERVAL_SECONDS = 30.0
_EVICT_SCAN_LIMIT = 64

_lock = threading.Lock()
_buckets: "OrderedDict[str, _Bucket]" = OrderedDict()
_last_sweep = float("-inf")


class _Bucket:
    """A single client's sliding window."""

    __slots__ = ("times", "window_seconds")

    def __init__(self, window_seconds: int) -> None:
        self.times: deque[float] = deque()
        self.window_seconds = window_seconds


def _bucket_key(key: str) -> str:
    """Return a bounded key without changing distinct client identities.

    The proxy layer already supplies short, validated IP strings. This is a
    defensive bound for direct ``hit()`` callers and unusual transport values:
    empty/malformed keys share a fixed bucket, and oversized keys are hashed so
    a header cannot create an arbitrarily large dictionary key.
    """
    if not isinstance(key, str) or not key:
        return "invalid"
    if len(key) > _MAX_KEY_CHARS:
        digest = hashlib.sha256(key.encode("utf-8", "replace")).hexdigest()
        return f"sha256:{digest}"
    return key


def _prune(bucket: _Bucket, now: float) -> None:
    cutoff = now - bucket.window_seconds
    while bucket.times and bucket.times[0] < cutoff:
        bucket.times.popleft()


def _sweep_locked(now: float) -> None:
    """Periodically drop empty buckets without scanning on every request."""
    global _last_sweep
    if now - _last_sweep < _SWEEP_INTERVAL_SECONDS:
        return
    _last_sweep = now
    for key in list(_buckets.keys()):
        bucket = _buckets[key]
        _prune(bucket, now)
        if not bucket.times:
            del _buckets[key]


def _evict_empty_locked(now: float, needed: int) -> int:
    """Reclaim up to *needed* empty buckets, oldest first.

    Only buckets with no timestamps inside their window are removed. Live
    counters are never discarded, so capacity pressure cannot reset a limit.
    """
    removed = 0
    for key in list(_buckets.keys())[:_EVICT_SCAN_LIMIT]:
        bucket = _buckets[key]
        _prune(bucket, now)
        if not bucket.times:
            del _buckets[key]
            removed += 1
            if removed >= needed:
                break
    return removed


def hit(key: str, limit: int, window_seconds: int) -> tuple[bool, int]:
    """Record an occurrence.

    Returns (allowed, retry_after_seconds). ``allowed`` is False once ``limit``
    calls have been made inside the window.
    """
    if limit <= 0 or window_seconds <= 0:
        return False, max(1, int(window_seconds) if window_seconds > 0 else 60)

    now = time.monotonic()
    key = _bucket_key(key)

    with _lock:
        _sweep_locked(now)

        bucket = _buckets.get(key)
        if bucket is None:
            if len(_buckets) >= _MAX_BUCKETS:
                _evict_empty_locked(now, len(_buckets) - _MAX_BUCKETS + 1)
            if len(_buckets) >= _MAX_BUCKETS:
                # Every retained bucket is active. Refuse the new identity
                # instead of evicting a live counter and granting a bypass.
                return False, max(1, int(window_seconds))
            bucket = _Bucket(window_seconds)
            _buckets[key] = bucket
        else:
            if window_seconds > bucket.window_seconds:
                bucket.window_seconds = window_seconds
            _buckets.move_to_end(key)

        _prune(bucket, now)
        if len(bucket.times) >= limit:
            retry_after = int(bucket.times[0] + bucket.window_seconds - now) + 1
            return False, max(1, retry_after)

        bucket.times.append(now)
        return True, max(0, limit - len(bucket.times))


def enforce(key: str, limit: int, window_seconds: int = 60) -> None:
    """Raise the standard 429 response when *key* is over its limit."""
    allowed, retry_after = hit(key, limit, window_seconds)
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many requests. Please wait a moment and try again.",
            headers={"Retry-After": str(retry_after)},
        )


def _client_key(request: Request, scope: str) -> str:
    """Bounded, validated identity; never taken from an untrusted header."""
    return f"{scope}:{client_ip(request)}"


def rate_limit(limit: int, window_seconds: int = 60, scope: str | None = None):
    """Throttle a route by client IP.

    Usage::

        @router.post("/send-otp", dependencies=[Depends(rate_limit(5, 60, "send-otp"))])
    """

    def dependency(request: Request) -> None:
        enforce(_client_key(request, scope or request.url.path), limit, window_seconds)

    return dependency


def reset(key: str | None = None) -> None:
    global _last_sweep
    with _lock:
        if key is None:
            _buckets.clear()
            _last_sweep = float("-inf")
        else:
            _buckets.pop(_bucket_key(key), None)
