"""Focused Host-header validation tests for local-network development.

These tests exercise the real TrustedHostMiddleware registration in app.main
using the same environment-reload pattern as the existing security suites.
"""

import importlib
import os
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _set_base_env(tmp_path: Path, **overrides):
    db_path = tmp_path / "host_validation.db"
    upload_dir = tmp_path / "uploads"
    upload_dir.mkdir(parents=True, exist_ok=True)
    env = {
        "ENVIRONMENT": "development",
        "DEBUG": "false",
        "TESTING": "0",
        "EXPOSE_DOCS": "true",
        "DATABASE_URL": f"sqlite:///{db_path.as_posix()}",
        "JWT_SECRET_KEY": "test-jwt-secret-key-0123456789abcdef0123456789",
        "QUOTE_SIGNING_SECRET": "test-quote-signing-secret-0123456789abcdef0123",
        "UPI_ID": "test@upi",
        "CORS_ALLOWED_ORIGINS": "http://localhost:3000",
        # Unset by default so the development fallback is exercised.
        "TRUSTED_HOSTS": None,
        "DEV_EXTRA_TRUSTED_HOSTS": "192.168.0.4",
        "TRUST_PROXY_HEADERS": "false",
        "TRUSTED_PROXY_IPS": "127.0.0.1",
        "HTTPS_REDIRECT_ENABLED": "false",
        "HSTS_ENABLED": "false",
        "UPLOAD_DIR": str(upload_dir),
        "STORAGE_PROVIDER": "s3",
        "STORAGE_BUCKET": "test-document-bucket",
        "MALWARE_SCAN_ENABLED": "true",
        "MALWARE_SCAN_PROVIDER": "clamav",
    }
    env.update(overrides)
    for key, value in env.items():
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = str(value)


def _reload_app(tmp_path: Path, **env_overrides):
    _set_base_env(tmp_path, **env_overrides)
    for mod in list(sys.modules.keys()):
        if mod == "app" or mod.startswith("app."):
            sys.modules.pop(mod, None)
    config = importlib.import_module("app.config")
    importlib.import_module("app.database")
    main = importlib.import_module("app.main")
    return config, main


@pytest.fixture(autouse=True)
def _restore_app_modules():
    """Keep module/env reloads local to each test."""
    saved_modules = {
        name: module
        for name, module in sys.modules.items()
        if name == "app" or name.startswith("app.")
    }
    saved_env = os.environ.copy()
    yield
    for name in list(sys.modules):
        if name == "app" or name.startswith("app."):
            if name not in saved_modules:
                sys.modules.pop(name, None)
    sys.modules.update(saved_modules)
    current_env = os.environ.copy()
    for key in set(saved_env) | set(current_env):
        if key not in saved_env:
            os.environ.pop(key, None)
        elif current_env.get(key) != saved_env[key]:
            os.environ[key] = saved_env[key]


def test_development_default_allows_lan_host_and_local_hosts(tmp_path):
    config, main = _reload_app(tmp_path)
    assert config.DEV_EXTRA_TRUSTED_HOSTS == ["192.168.0.4"]
    # H-01 settings are untouched by the host fix.
    assert config.TRUST_PROXY_HEADERS is False
    assert config.TRUSTED_PROXY_IPS == ["127.0.0.1"]

    with TestClient(main.app) as client:
        for host in ("localhost", "127.0.0.1", "192.168.0.4"):
            response = client.get("/docs", headers={"Host": host})
            assert response.status_code == 200, (host, response.text)

        denied = client.get("/docs", headers={"Host": "evil.test"})
        assert denied.status_code == 400
        assert denied.text == "Invalid host header"


def test_development_extra_host_can_be_overridden(tmp_path):
    _, main = _reload_app(tmp_path, DEV_EXTRA_TRUSTED_HOSTS="10.0.0.5")
    with TestClient(main.app) as client:
        assert client.get("/docs", headers={"Host": "10.0.0.5"}).status_code == 200
        assert client.get("/docs", headers={"Host": "localhost"}).status_code == 200
        assert client.get("/docs", headers={"Host": "192.168.0.4"}).status_code == 400
        assert client.get("/docs", headers={"Host": "evil.test"}).status_code == 400


def test_development_extra_host_can_be_disabled(tmp_path):
    _, main = _reload_app(tmp_path, DEV_EXTRA_TRUSTED_HOSTS="")
    with TestClient(main.app) as client:
        assert client.get("/docs", headers={"Host": "localhost"}).status_code == 200
        assert client.get("/docs", headers={"Host": "127.0.0.1"}).status_code == 200
        assert client.get("/docs", headers={"Host": "192.168.0.4"}).status_code == 400


def test_explicit_trusted_hosts_still_override_development_fallback(tmp_path):
    _, main = _reload_app(tmp_path, TRUSTED_HOSTS="allowed.test")
    with TestClient(main.app) as client:
        assert client.get("/docs", headers={"Host": "allowed.test"}).status_code == 200
        assert client.get("/docs", headers={"Host": "192.168.0.4"}).status_code == 400
        assert client.get("/docs", headers={"Host": "localhost"}).status_code == 400


def test_production_ignores_development_extra_hosts(tmp_path):
    safe_secret = "a1b2c3d4e5f6g7h8i9j0k1l2m3n4o5p6q7r8s9t0u1v2"
    config, main = _reload_app(
        tmp_path,
        ENVIRONMENT="production",
        DEBUG="false",
        TESTING="0",
        EXPOSE_DOCS="false",
        JWT_SECRET_KEY=safe_secret,
        QUOTE_SIGNING_SECRET=safe_secret,
        CORS_ALLOWED_ORIGINS="https://app.example.com",
        TRUSTED_HOSTS="api.example.com",
        DEV_EXTRA_TRUSTED_HOSTS="evil.test,192.168.0.4",
        HTTPS_REDIRECT_ENABLED="false",
        HSTS_ENABLED="false",
        CLAMAV_HOST="clamav.internal",
    )
    assert config.DEV_EXTRA_TRUSTED_HOSTS == []
    with TestClient(main.app) as client:
        assert client.get("/health", headers={"Host": "api.example.com"}).status_code == 200
        for host in ("evil.test", "192.168.0.4", "localhost"):
            assert client.get("/health", headers={"Host": host}).status_code == 400


def test_wildcard_development_extra_hosts_rejected(tmp_path):
    with pytest.raises(RuntimeError, match=r"DEV_EXTRA_TRUSTED_HOSTS cannot contain '\*'"):
        _reload_app(tmp_path, DEV_EXTRA_TRUSTED_HOSTS="*")
