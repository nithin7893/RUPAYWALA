"""
Centralised application configuration.

All environment variables are read and validated exactly once, here.
No other module should call os.getenv() directly.
"""

import os
from typing import List, Optional

from dotenv import load_dotenv

load_dotenv()


def _get(key: str, default: Optional[str] = None, required: bool = False) -> Optional[str]:
    value = os.getenv(key, default)
    if required and not value:
        raise RuntimeError(
            f"Missing required environment variable: {key}. "
            f"Add {key} to your .env file."
        )
    return value


def _get_int(key: str, default: int) -> int:
    raw = os.getenv(key)
    if raw is None or raw.strip() == "":
        return default
    try:
        return int(raw)
    except ValueError:
        raise RuntimeError(f"Environment variable {key} must be an integer, got: {raw!r}")


def _get_float(key: str, default: float) -> float:
    raw = os.getenv(key)
    if raw is None or raw.strip() == "":
        return default
    try:
        return float(raw)
    except ValueError:
        raise RuntimeError(f"Environment variable {key} must be a number, got: {raw!r}")


def _get_bool(key: str, default: bool) -> bool:
    raw = os.getenv(key)
    if raw is None or raw.strip() == "":
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


# ------------------------------------------------------------------
# Environment and database
# ------------------------------------------------------------------
ENVIRONMENT_RAW = _get("ENVIRONMENT", None)
if ENVIRONMENT_RAW is None or not ENVIRONMENT_RAW.strip():
    raise RuntimeError(
        "Missing required environment variable: ENVIRONMENT. "
        "Configure ENVIRONMENT as development, staging, production, or test."
    )
ENVIRONMENT = ENVIRONMENT_RAW.strip().lower()
if ENVIRONMENT not in {"development", "staging", "production", "test"}:
    raise RuntimeError(
        "ENVIRONMENT must be one of: development, staging, production, test"
    )
IS_DEVELOPMENT = ENVIRONMENT == "development"
IS_STAGING = ENVIRONMENT == "staging"
IS_PRODUCTION = ENVIRONMENT == "production"
IS_TEST = ENVIRONMENT == "test"
IS_HARDENED_ENVIRONMENT = IS_STAGING or IS_PRODUCTION

# Test-only switch. When enabled, the application startup hook performs no
# schema creation or reference-data seeding.
TESTING = _get_bool("TESTING", False)

# Test mode must never be inferred and must never leak into a hardened
# environment. Enforce both directions before any other configuration or
# startup side effect can occur.
if IS_TEST and not TESTING:
    raise RuntimeError(
        "ENVIRONMENT=test requires TESTING=true; test mode must be explicit"
    )
if TESTING and not IS_TEST:
    raise RuntimeError(
        "TESTING=true is only permitted when ENVIRONMENT=test; refusing to "
        f"enable test mode in {ENVIRONMENT}"
    )

DATABASE_URL = _get("DATABASE_URL", required=True)

# ------------------------------------------------------------------
# JWT
# ------------------------------------------------------------------
JWT_SECRET_KEY = _get("JWT_SECRET_KEY", required=True)
SUPPORTED_JWT_ALGORITHMS = frozenset({"HS256"})
JWT_ALGORITHM = (_get("JWT_ALGORITHM", "HS256") or "HS256").strip().upper()
if JWT_ALGORITHM not in SUPPORTED_JWT_ALGORITHMS:
    raise RuntimeError(
        "JWT_ALGORITHM must be HS256; none and unsupported algorithms are rejected"
    )
ACCESS_TOKEN_EXPIRE_MINUTES = _get_int("ACCESS_TOKEN_EXPIRE_MINUTES", 60 * 12)

# ------------------------------------------------------------------
# Fixed quotations
#   A quote is a persisted, single-use, integrity-protected price promise.
#   It expires server-side after the configured number of minutes.
# ------------------------------------------------------------------
QUOTE_VALIDITY_MINUTES = _get_int("QUOTE_VALIDITY_MINUTES", 15)

# Quote signing is a separate cryptographic domain. There is deliberately no
# fallback to JWT_SECRET_KEY: reusing the access-token key would mean a token
# key compromise also compromises every quotation MAC (and vice versa).
#
# Validation happens in ``resolve_quote_signing_secret`` so it can be tested as
# a pure function and enforced when the quote service is initialised. The raw
# value is never logged or returned in an error message.
QUOTE_SIGNING_SECRET = _get("QUOTE_SIGNING_SECRET")

# Optional, explicit migration bridge for quotations issued before this
# revision. Only used to verify rows whose ``signature_version`` is 1. If it is
# not configured, legacy rows fail closed with a clear conflict instead of
# being silently accepted under the wrong key.
QUOTE_LEGACY_SIGNING_SECRET = _get("QUOTE_LEGACY_SIGNING_SECRET")


def resolve_quote_signing_secret(value: Optional[str]) -> str:
    """Return a usable quote signing secret or refuse to start.

    An unset, empty or whitespace-only value is unsafe: HMAC with an empty key
    is still a valid MAC that anyone can compute. The message never includes
    the configured value.
    """
    if value is None:
        raise RuntimeError(
            "Missing required environment variable: QUOTE_SIGNING_SECRET. "
            "Quotation signing must use a dedicated secret; JWT_SECRET_KEY is "
            "not used as a fallback."
        )
    if not value.strip():
        raise RuntimeError(
            "QUOTE_SIGNING_SECRET must not be empty or whitespace-only. "
            "Set a dedicated, random secret before starting the application."
        )
    return value

# ------------------------------------------------------------------
# Security / rate limiting (in-process; swap for Redis in production)
# ------------------------------------------------------------------
OTP_EXPIRY_MINUTES = _get_int("OTP_EXPIRY_MINUTES", 5)
OTP_MAX_SEND_PER_HOUR = _get_int("OTP_MAX_SEND_PER_HOUR", 5)
OTP_RESEND_COOLDOWN_SECONDS = _get_int("OTP_RESEND_COOLDOWN_SECONDS", 45)
OTP_MAX_VERIFY_ATTEMPTS = _get_int("OTP_MAX_VERIFY_ATTEMPTS", 5)
OTP_LENGTH = _get_int("OTP_LENGTH", 6)
# When true the OTP is written to the server log instead of being sent by SMS.
# This is ONLY for local development. Never enable in production.
OTP_DEBUG_LOG = _get_bool("OTP_DEBUG_LOG", False)

# Hard cap on the number of per-client buckets held by the in-process limiter.
# This bounds memory if clients rotate source addresses. It does not make the
# limiter distributed; see app/utils/rate_limit.py.
RATE_LIMIT_MAX_BUCKETS = _get_int("RATE_LIMIT_MAX_BUCKETS", 10000)

# ------------------------------------------------------------------
# Email (SMTP)
# ------------------------------------------------------------------
SMTP_HOST = _get("SMTP_HOST", "")
SMTP_PORT = _get_int("SMTP_PORT", 587)
SMTP_USERNAME = _get("SMTP_USERNAME", "")
SMTP_PASSWORD = _get("SMTP_PASSWORD", "")
SMTP_SENDER_EMAIL = _get("SMTP_SENDER_EMAIL", "")
SMTP_SENDER_NAME = _get("SMTP_SENDER_NAME", "Rupaywala")
SMTP_USE_TLS = _get_bool("SMTP_USE_TLS", True)
SMTP_USE_SSL = _get_bool("SMTP_USE_SSL", False)
SMTP_TIMEOUT = _get_int("SMTP_TIMEOUT", 10)

# ------------------------------------------------------------------
# SMS (Fast2SMS)
# ------------------------------------------------------------------
FAST2SMS_API_KEY = _get("FAST2SMS_API_KEY", "")
FAST2SMS_SENDER_ID = _get("FAST2SMS_SENDER_ID", "")

# ------------------------------------------------------------------
# Google OAuth
#   GOOGLE_CLIENT_ID     - Web client id (used to verify the ID token audience)
#   GOOGLE_CLIENT_SECRET - used for server-side code exchange
# ------------------------------------------------------------------
GOOGLE_CLIENT_ID = _get("GOOGLE_CLIENT_ID", "")
GOOGLE_CLIENT_SECRET = _get("GOOGLE_CLIENT_SECRET", "")
GOOGLE_REDIRECT_URI = _get("GOOGLE_REDIRECT_URI", "")

# Google ID-token JWKS cache (process-local, not distributed).
#   GOOGLE_JWKS_CACHE_TTL          - how long a validated key set is trusted
#   GOOGLE_JWKS_REFRESH_COOLDOWN   - minimum gap between refreshes triggered by
#                                    an unknown key id, and failure backoff
#   GOOGLE_JWKS_TIMEOUT            - bounded connect/read/write/pool timeout
GOOGLE_JWKS_CACHE_TTL = _get_int("GOOGLE_JWKS_CACHE_TTL", 3600)
GOOGLE_JWKS_REFRESH_COOLDOWN = _get_int("GOOGLE_JWKS_REFRESH_COOLDOWN", 45)
GOOGLE_JWKS_TIMEOUT = _get_float("GOOGLE_JWKS_TIMEOUT", 10.0)

# ------------------------------------------------------------------
# Payments (UPI)
# ------------------------------------------------------------------
UPI_ID = _get("UPI_ID", required=True)
UPI_PAYEE_NAME = _get("UPI_PAYEE_NAME", "Rupaywala")
QR_EXPIRY_MINUTES = _get_int("QR_EXPIRY_MINUTES", 10)
PAYMENT_MAX_SUBMIT_ATTEMPTS = _get_int("PAYMENT_MAX_SUBMIT_ATTEMPTS", 3)

# ------------------------------------------------------------------
# Maps - Google Maps is the only active distance/location provider.
# Credentials are loaded from the environment and never hard-coded.
# ------------------------------------------------------------------
# Provider selection / Google-only mode. Google is always the active provider.
MAP_PROVIDER = _get("MAP_PROVIDER", "google").strip().lower()  # google

GOOGLE_MAPS_API_KEY = _get("GOOGLE_MAPS_API_KEY", "")
GOOGLE_MAPS_TIMEOUT = _get_float("GOOGLE_MAPS_TIMEOUT", 10.0)
GOOGLE_MAPS_RETRY_LIMIT = _get_int("GOOGLE_MAPS_RETRY_LIMIT", 2)
GOOGLE_MAPS_GEOCODE_CACHE_TTL = _get_int("GOOGLE_MAPS_GEOCODE_CACHE_TTL", 86400)
GOOGLE_MAPS_ROUTES_CACHE_TTL = _get_int("GOOGLE_MAPS_ROUTES_CACHE_TTL", 600)
GOOGLE_MAPS_PLACES_CACHE_TTL = _get_int("GOOGLE_MAPS_PLACES_CACHE_TTL", 86400)

# Legacy provider configuration retained for compatibility; not used as fallbacks.
MAPPLS_API_KEY = _get("MAPPLS_API_KEY", "")
MAPPLS_CLIENT_ID = _get("MAPPLS_CLIENT_ID", "")
MAPPLS_CLIENT_SECRET = _get("MAPPLS_CLIENT_SECRET", "")
MAPPLS_BASE_URL = _get("MAPPLS_BASE_URL", "https://atlas.mappls.com/api/places")
MAPPLS_ROUTING_BASE_URL = _get("MAPPLS_ROUTING_BASE_URL", "https://atlas.mappls.com/api/routes")
MAPPLS_TIMEOUT = _get_float("MAPPLS_TIMEOUT", 10.0)

OLA_MAPS_API_KEY = _get("OLA_MAPS_API_KEY", "")
OLA_MAPS_BASE_URL = _get("OLA_MAPS_BASE_URL", "https://api.olamaps.io")
OLA_MAPS_TIMEOUT = _get_float("OLA_MAPS_TIMEOUT", 10.0)

MAP_CACHE_TTL_SECONDS = _get_int("MAP_CACHE_TTL_SECONDS", GOOGLE_MAPS_ROUTES_CACHE_TTL)
MAP_GEOCODE_CACHE_TTL_SECONDS = _get_int(
    "MAP_GEOCODE_CACHE_TTL_SECONDS", GOOGLE_MAPS_GEOCODE_CACHE_TTL
)

# ------------------------------------------------------------------
# Business defaults. These are only used to seed the database when the
# operational configuration table is empty - they are NOT the authority.
# ------------------------------------------------------------------
DEFAULT_DISTANCE_THRESHOLD_KM = _get_float("DEFAULT_DISTANCE_THRESHOLD_KM", 10.0)
DEFAULT_CHARGE_PER_KM = _get_float("DEFAULT_CHARGE_PER_KM", 5.0)
DEFAULT_TAX_PERCENT = _get_float("DEFAULT_TAX_PERCENT", 18.0)
# Round-trip factor: the field member travels to the customer and back.
DISTANCE_ROUND_TRIP_FACTOR = _get_float("DISTANCE_ROUND_TRIP_FACTOR", 2.0)

# ------------------------------------------------------------------
# API documentation exposure
# ------------------------------------------------------------------
# Development preserves the existing docs default. Every other environment,
# including test, defaults to docs disabled.
EXPOSE_DOCS = _get_bool("EXPOSE_DOCS", IS_DEVELOPMENT)

# ------------------------------------------------------------------
# CORS - comma separated list of allowed origins.
# ------------------------------------------------------------------
_cors_raw = (_get("CORS_ALLOWED_ORIGINS", "") or "").strip()
if _cors_raw:
    CORS_ALLOWED_ORIGINS: List[str] = [
        o.strip() for o in _cors_raw.split(",") if o.strip()
    ]
else:
    CORS_ALLOWED_ORIGINS = (
        [
            "http://localhost:3000",
            "http://127.0.0.1:3000",
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            "http://localhost:8080",
            "http://127.0.0.1:8080",
        ]
        if IS_DEVELOPMENT
        else []
    )

_cors_has_wildcard = "*" in CORS_ALLOWED_ORIGINS
if _cors_has_wildcard and len(CORS_ALLOWED_ORIGINS) > 1:
    raise RuntimeError("CORS_ALLOWED_ORIGINS cannot include '*' with other origins")

# Development-only origin regex: allows localhost/127.0.0.1 on any numeric port
# (e.g. Flutter web random dev ports). Narrowly scoped - no other hosts.
_DEV_CORS_ORIGIN_REGEX = r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$"
_cors_origin_regex_raw = (_get("CORS_ALLOWED_ORIGIN_REGEX", "") or "").strip()
if _cors_origin_regex_raw:
    CORS_ALLOWED_ORIGIN_REGEX: str | None = (
        _cors_origin_regex_raw if IS_DEVELOPMENT else None
    )
else:
    CORS_ALLOWED_ORIGIN_REGEX = _DEV_CORS_ORIGIN_REGEX if IS_DEVELOPMENT else None

if IS_HARDENED_ENVIRONMENT and _cors_origin_regex_raw:
    raise RuntimeError(
        "CORS_ALLOWED_ORIGIN_REGEX is not allowed in staging or production"
    )

# Credentials remain enabled for explicit origin allowlists. Wildcards are
# rejected unconditionally instead of relying on Starlette/CORS middleware rules.
ALLOW_CREDENTIALS = True
if _cors_has_wildcard:
    raise RuntimeError("Wildcard CORS cannot be used when credentials are enabled")

# ------------------------------------------------------------------
# Host / HTTPS / proxy security
# ------------------------------------------------------------------
def _parse_host_list(raw: str | None) -> List[str]:
    """Parse a comma-separated host list without inventing entries."""
    return [h.strip() for h in (raw or "").split(",") if h.strip()]


_trusted_hosts_raw = (_get("TRUSTED_HOSTS", "") or "").strip()
TRUSTED_HOSTS: List[str] = _parse_host_list(_trusted_hosts_raw)

# Development-only extra hosts. When TRUSTED_HOSTS is unset, app.main merges
# these with the built-in localhost fallback. They are never used in production.
# The default is the explicit local LAN host supplied for this development
# machine; override it for another network or set it empty to disable it.
_dev_extra_hosts_raw = (
    _get("DEV_EXTRA_TRUSTED_HOSTS", "192.168.0.4") or ""
).strip()
DEV_EXTRA_TRUSTED_HOSTS: List[str] = _parse_host_list(_dev_extra_hosts_raw)
if any(h == "*" for h in DEV_EXTRA_TRUSTED_HOSTS):
    raise RuntimeError("DEV_EXTRA_TRUSTED_HOSTS cannot contain '*'")
if IS_HARDENED_ENVIRONMENT:
    DEV_EXTRA_TRUSTED_HOSTS = []

TRUST_PROXY_HEADERS = _get_bool("TRUST_PROXY_HEADERS", False)
TRUSTED_PROXY_IPS: List[str] = [
    h.strip()
    for h in (_get("TRUSTED_PROXY_IPS", "127.0.0.1") or "").split(",")
    if h.strip()
]
HTTPS_REDIRECT_ENABLED = _get_bool(
    "HTTPS_REDIRECT_ENABLED", IS_HARDENED_ENVIRONMENT
)
HSTS_ENABLED = _get_bool("HSTS_ENABLED", IS_HARDENED_ENVIRONMENT)
HSTS_MAX_AGE_SECONDS = _get_int("HSTS_MAX_AGE_SECONDS", 31536000)
CONTENT_SECURITY_POLICY = _get(
    "CONTENT_SECURITY_POLICY",
    "default-src 'self' https: data: blob:; "
    "script-src 'self' 'unsafe-inline' 'unsafe-eval' https:; "
    "style-src 'self' 'unsafe-inline' https:; "
    "img-src 'self' data: blob: https:; "
    "font-src 'self' data: https:; "
    "connect-src 'self' https:; "
    "frame-ancestors 'none'; object-src 'none'; base-uri 'self'",
)

# ------------------------------------------------------------------
# Uploads / document storage
# ------------------------------------------------------------------
UPLOAD_DIR = _get("UPLOAD_DIR", "uploads")
MAX_UPLOAD_BYTES = _get_int("MAX_UPLOAD_BYTES", 5 * 1024 * 1024)
ALLOWED_PROOF_EXTENSIONS = (".jpg", ".jpeg", ".png", ".webp", ".pdf")
ALLOWED_DOCUMENT_MIME_TYPES = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".pdf": "application/pdf",
}

# Storage provider: local (dev/migration) or s3-compatible private object storage.
STORAGE_PROVIDER = (_get("STORAGE_PROVIDER", "local") or "local").strip().lower()
STORAGE_BUCKET = _get("STORAGE_BUCKET", "")
STORAGE_REGION = _get("STORAGE_REGION", "")
STORAGE_ENDPOINT_URL = _get("STORAGE_ENDPOINT_URL", "")
STORAGE_ACCESS_KEY = _get("STORAGE_ACCESS_KEY", "")
STORAGE_SECRET_KEY = _get("STORAGE_SECRET_KEY", "")
STORAGE_USE_SSL = _get_bool("STORAGE_USE_SSL", True)
STORAGE_SIGNED_URL_EXPIRES_SECONDS = _get_int("STORAGE_SIGNED_URL_EXPIRES_SECONDS", 300)

# Malware scanning
MALWARE_SCAN_ENABLED = _get_bool("MALWARE_SCAN_ENABLED", False)
MALWARE_SCAN_PROVIDER = (_get("MALWARE_SCAN_PROVIDER", "clamav") or "clamav").strip().lower()
# The local loopback default is a development/test convenience only. Hardened
# environments must configure an explicit endpoint (which may deliberately be
# localhost for a sidecar). The default is never substituted there.
_clamav_host_default = "" if IS_HARDENED_ENVIRONMENT else "127.0.0.1"
CLAMAV_HOST = (
    _get("CLAMAV_HOST", _clamav_host_default) or ""
).strip()
CLAMAV_PORT = _get_int("CLAMAV_PORT", 3310)
CLAMAV_TIMEOUT_SECONDS = _get_int("CLAMAV_TIMEOUT_SECONDS", 30)
CLAMAV_MIN_PORT = 1
CLAMAV_MAX_PORT = 65535
# Bounded scanner timeout: at least 1 second, at most 5 minutes.
CLAMAV_MAX_TIMEOUT_SECONDS = 300

# Document retention (days). 0 disables automatic expiry.
DOCUMENT_RETENTION_DAYS = _get_int("DOCUMENT_RETENTION_DAYS", 0)

# ------------------------------------------------------------------
# Debug / logging
# ------------------------------------------------------------------
DEBUG = _get_bool("DEBUG", False)


def maps_configured() -> bool:
    """True when the active Google Maps provider has credentials available."""
    return bool(GOOGLE_MAPS_API_KEY)


_UNSAFE_SECRET_MARKERS = (
    "change-me",
    "changeme",
    "replace",
    "example",
    "default",
    "secret",
    "password",
    "admin",
    "test",
    "dev",
    "local",
)


def _looks_unsafe_secret(value: str | None) -> bool:
    if not value:
        return True
    v = value.strip()
    if len(v) < 32:
        return True
    lowered = v.lower()
    return any(marker in lowered for marker in _UNSAFE_SECRET_MARKERS)


def validate_runtime_configuration() -> None:
    """Fail fast on unsafe production configuration.

    Never include secret values in errors.
    """
    errors: list[str] = []

    if IS_HARDENED_ENVIRONMENT:
        if DEBUG:
            errors.append(f"DEBUG must be false in {ENVIRONMENT}")
        if TESTING:
            errors.append(f"TESTING must be false in {ENVIRONMENT}")
        if OTP_DEBUG_LOG:
            errors.append(f"OTP_DEBUG_LOG must be false in {ENVIRONMENT}")
        if EXPOSE_DOCS:
            errors.append(f"EXPOSE_DOCS must be false in {ENVIRONMENT}")

    if IS_HARDENED_ENVIRONMENT:
        if not CORS_ALLOWED_ORIGINS:
            errors.append(
                f"CORS_ALLOWED_ORIGINS must be explicitly configured in {ENVIRONMENT}"
            )
        if CORS_ALLOWED_ORIGIN_REGEX:
            errors.append(
                f"CORS_ALLOWED_ORIGIN_REGEX is not allowed in {ENVIRONMENT}; "
                "use explicit CORS_ALLOWED_ORIGINS"
            )
        if not TRUSTED_HOSTS:
            errors.append(
                f"TRUSTED_HOSTS must be explicitly configured in {ENVIRONMENT}"
            )
        if any(h == "*" for h in TRUSTED_HOSTS):
            errors.append(f"Wildcard TRUSTED_HOSTS is not allowed in {ENVIRONMENT}")

    if IS_PRODUCTION:
        if _cors_has_wildcard:
            errors.append("Wildcard CORS is not allowed in production")
        if _looks_unsafe_secret(JWT_SECRET_KEY):
            errors.append("JWT_SECRET_KEY is missing or unsafe for production")
        if _looks_unsafe_secret(QUOTE_SIGNING_SECRET):
            errors.append("QUOTE_SIGNING_SECRET is missing or unsafe for production")
        if STORAGE_PROVIDER != "s3":
            errors.append("STORAGE_PROVIDER must be s3 for production")
        elif not STORAGE_BUCKET.strip():
            errors.append("STORAGE_BUCKET must be configured for production")
        if not MALWARE_SCAN_ENABLED:
            errors.append("MALWARE_SCAN_ENABLED must be true in production")
        if MALWARE_SCAN_PROVIDER != "clamav":
            errors.append("MALWARE_SCAN_PROVIDER must be clamav in production")
        if not CLAMAV_HOST:
            errors.append("CLAMAV_HOST must be explicitly configured in production")
        if not (CLAMAV_MIN_PORT <= CLAMAV_PORT <= CLAMAV_MAX_PORT):
            errors.append(
                "CLAMAV_PORT must be between 1 and 65535 in production"
            )
        if not (1 <= CLAMAV_TIMEOUT_SECONDS <= CLAMAV_MAX_TIMEOUT_SECONDS):
            errors.append(
                "CLAMAV_TIMEOUT_SECONDS must be between 1 and "
                f"{CLAMAV_MAX_TIMEOUT_SECONDS} in production"
            )

    if IS_STAGING:
        if _looks_unsafe_secret(JWT_SECRET_KEY):
            errors.append("JWT_SECRET_KEY is missing or unsafe for staging")
        if _looks_unsafe_secret(QUOTE_SIGNING_SECRET):
            errors.append("QUOTE_SIGNING_SECRET is missing or unsafe for staging")
        if STORAGE_PROVIDER != "s3":
            errors.append("STORAGE_PROVIDER must be s3 for staging")
        elif not STORAGE_BUCKET.strip():
            errors.append("STORAGE_BUCKET must be configured for staging")
        if not MALWARE_SCAN_ENABLED:
            errors.append("MALWARE_SCAN_ENABLED must be true in staging")
        if MALWARE_SCAN_PROVIDER != "clamav":
            errors.append("MALWARE_SCAN_PROVIDER must be clamav in staging")
        if not CLAMAV_HOST:
            errors.append("CLAMAV_HOST must be explicitly configured in staging")
        if not (CLAMAV_MIN_PORT <= CLAMAV_PORT <= CLAMAV_MAX_PORT):
            errors.append("CLAMAV_PORT must be between 1 and 65535 in staging")
        if not (1 <= CLAMAV_TIMEOUT_SECONDS <= CLAMAV_MAX_TIMEOUT_SECONDS):
            errors.append(
                "CLAMAV_TIMEOUT_SECONDS must be between 1 and "
                f"{CLAMAV_MAX_TIMEOUT_SECONDS} in staging"
            )

    # Apply to all envs: wildcard+credentials is never safe.
    if _cors_has_wildcard and ALLOW_CREDENTIALS:
        errors.append("Wildcard CORS cannot be used when credentials are enabled")

    if errors:
        raise RuntimeError(
            "Unsafe runtime configuration: " + "; ".join(errors)
        )


validate_runtime_configuration()
