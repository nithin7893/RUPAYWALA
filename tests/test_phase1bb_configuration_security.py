import importlib
import os
import sys
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SAFE_SECRET = "a1b2c3d4e5f6g7h8i9j0k1l2m3n4o5p6q7r8s9t0u1v2"


def _reload_config(tmp_path: Path, environment: str | None, **overrides):
    db_path = tmp_path / "configuration.db"
    env = {
        "ENVIRONMENT": environment,
        "DATABASE_URL": f"sqlite:///{db_path.as_posix()}",
        "JWT_SECRET_KEY": SAFE_SECRET,
        "JWT_ALGORITHM": "HS256",
        "QUOTE_SIGNING_SECRET": SAFE_SECRET,
        "UPI_ID": "test@upi",
        "DEBUG": "false",
        # Test mode must agree with the environment in both directions.
        "TESTING": "true" if (environment or "").strip().lower() == "test" else "0",
        "OTP_DEBUG_LOG": "false",
        "EXPOSE_DOCS": "false",
        "CORS_ALLOWED_ORIGINS": "https://app.example.com",
        "TRUSTED_HOSTS": "api.example.com",
        "STORAGE_PROVIDER": "s3",
        "STORAGE_BUCKET": "configuration-test-bucket",
        "MALWARE_SCAN_ENABLED": "true",
        "MALWARE_SCAN_PROVIDER": "clamav",
        "CLAMAV_HOST": "clamav.internal",
    }
    env.update(overrides)
    for key, value in env.items():
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = str(value)
    for name in list(sys.modules):
        if name == "app" or name.startswith("app."):
            sys.modules.pop(name, None)
    return importlib.import_module("app.config")


@pytest.fixture(autouse=True)
def _restore_config_modules_and_env():
    saved_modules = {
        name: module
        for name, module in sys.modules.items()
        if name == "app" or name.startswith("app.")
    }
    saved_env = os.environ.copy()
    yield
    for name in list(sys.modules):
        if name == "app" or name.startswith("app."):
            sys.modules.pop(name, None)
    sys.modules.update(saved_modules)
    current_env = os.environ.copy()
    for key in set(saved_env) | set(current_env):
        if key not in saved_env:
            os.environ.pop(key, None)
        else:
            os.environ[key] = saved_env[key]


@pytest.mark.parametrize("environment", ["development", "staging", "production", "test"])
def test_explicit_environment_is_supported(tmp_path, environment):
    config = _reload_config(tmp_path, environment)
    assert config.ENVIRONMENT == environment


def test_missing_environment_fails_closed(tmp_path):
    with pytest.raises(RuntimeError, match="ENVIRONMENT"):
        _reload_config(tmp_path, "")


def test_invalid_environment_is_rejected(tmp_path):
    with pytest.raises(RuntimeError, match="ENVIRONMENT"):
        _reload_config(tmp_path, "preview")


def test_development_preserves_dev_docs_and_cors(tmp_path):
    config = _reload_config(
        tmp_path,
        "development",
        EXPOSE_DOCS="true",
        CORS_ALLOWED_ORIGINS="",
    )
    assert config.EXPOSE_DOCS is True
    assert config.CORS_ALLOWED_ORIGIN_REGEX
    assert config.DEV_EXTRA_TRUSTED_HOSTS


@pytest.mark.parametrize("environment", ["staging", "production"])
def test_hardened_environment_defaults_docs_off(tmp_path, environment):
    config = _reload_config(tmp_path, environment)
    assert config.EXPOSE_DOCS is False
    assert config.CORS_ALLOWED_ORIGIN_REGEX is None


def test_staging_rejects_dev_cors_and_regex(tmp_path):
    with pytest.raises(RuntimeError):
        _reload_config(
            tmp_path,
            "staging",
            CORS_ALLOWED_ORIGINS="",
            CORS_ALLOWED_ORIGIN_REGEX=r"^https://.*example\.com$",
        )


def test_wildcard_cors_is_rejected(tmp_path):
    with pytest.raises(RuntimeError, match="Wildcard CORS"):
        _reload_config(tmp_path, "development", CORS_ALLOWED_ORIGINS="*")


@pytest.mark.parametrize("environment", ["staging", "production"])
def test_hardened_environment_requires_trusted_hosts(tmp_path, environment):
    with pytest.raises(RuntimeError, match="TRUSTED_HOSTS"):
        _reload_config(tmp_path, environment, TRUSTED_HOSTS="")


def test_wildcard_trusted_hosts_are_rejected(tmp_path):
    with pytest.raises(RuntimeError, match="Wildcard TRUSTED_HOSTS"):
        _reload_config(tmp_path, "production", TRUSTED_HOSTS="*")


@pytest.mark.parametrize("environment", ["staging", "production"])
def test_hardened_environment_rejects_local_storage(tmp_path, environment):
    with pytest.raises(RuntimeError, match="STORAGE_PROVIDER"):
        _reload_config(tmp_path, environment, STORAGE_PROVIDER="local")


@pytest.mark.parametrize("environment", ["staging", "production"])
def test_hardened_environment_rejects_disabled_scanning(tmp_path, environment):
    with pytest.raises(RuntimeError, match="MALWARE_SCAN_ENABLED"):
        _reload_config(tmp_path, environment, MALWARE_SCAN_ENABLED="false")


def test_unsupported_storage_provider_is_rejected(tmp_path):
    with pytest.raises(RuntimeError, match="STORAGE_PROVIDER"):
        _reload_config(tmp_path, "production", STORAGE_PROVIDER="gcs")


@pytest.mark.parametrize("algorithm", ["none", "unknown", "RS256"])
def test_rejected_jwt_algorithms(tmp_path, algorithm):
    with pytest.raises(RuntimeError, match="JWT_ALGORITHM"):
        _reload_config(tmp_path, "development", JWT_ALGORITHM=algorithm)


def test_hs256_jwt_algorithm_is_accepted(tmp_path):
    config = _reload_config(tmp_path, "development", JWT_ALGORITHM="HS256")
    assert config.JWT_ALGORITHM == "HS256"


@pytest.mark.parametrize("environment", ["staging", "production"])
@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("DEBUG", "true"),
        ("TESTING", "true"),
        ("OTP_DEBUG_LOG", "true"),
    ],
)
def test_hardened_environment_rejects_debug_settings(tmp_path, environment, key, value):
    with pytest.raises(RuntimeError, match=key):
        _reload_config(tmp_path, environment, **{key: value})


def test_missing_or_weak_staging_secrets_are_rejected(tmp_path):
    with pytest.raises(RuntimeError, match="JWT_SECRET_KEY|QUOTE_SIGNING_SECRET"):
        _reload_config(
            tmp_path,
            "staging",
            JWT_SECRET_KEY="short",
            QUOTE_SIGNING_SECRET="",
        )


def test_validation_error_never_contains_secret(tmp_path):
    secret = "a1b2c3d4e5f6g7h8i9j0k1l2m3n4o5p6q7r8s9t0u1v2"
    with pytest.raises(RuntimeError) as exc:
        _reload_config(
            tmp_path,
            "production",
            DEBUG="true",
            JWT_SECRET_KEY=secret,
            QUOTE_SIGNING_SECRET=secret,
        )
    assert secret not in str(exc.value)


# =========================================================================
# Phase 1B-B.1: test-environment consistency
# =========================================================================
def test_test_environment_with_testing_true_is_accepted(tmp_path):
    config = _reload_config(tmp_path, "test", TESTING="true")
    assert config.IS_TEST is True
    assert config.TESTING is True


def test_test_environment_with_testing_false_is_rejected(tmp_path):
    with pytest.raises(RuntimeError, match="TESTING"):
        _reload_config(tmp_path, "test", TESTING="false")


@pytest.mark.parametrize("environment", ["development", "staging", "production"])
def test_testing_true_outside_test_environment_is_rejected(tmp_path, environment):
    with pytest.raises(RuntimeError, match="TESTING"):
        _reload_config(tmp_path, environment, TESTING="true")


def test_existing_pytest_environment_is_consistent():
    # tests/conftest.py pins the whole process to the test environment and
    # enables test mode explicitly. This must keep working after the new rules.
    assert os.environ.get("ENVIRONMENT") == "test"
    assert os.environ.get("TESTING", "").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


# =========================================================================
# Phase 1B-B.1: development-only schema initialisation
# =========================================================================
class _StartupRecorder:
    """Mocks every startup side effect so no database is ever touched."""

    def __init__(self):
        self.create_all_calls = []
        self.seed_calls = []
        self.session_factory_calls = []

    def install(self, monkeypatch, main, *, testing, is_development):
        monkeypatch.setattr(main, "TESTING", testing)
        monkeypatch.setattr(main, "IS_DEVELOPMENT", is_development)
        monkeypatch.setattr(
            main.Base.metadata,
            "create_all",
            lambda **kwargs: self.create_all_calls.append(kwargs),
        )
        monkeypatch.setattr(
            main,
            "seed_reference_data",
            lambda db: self.seed_calls.append(db),
        )

        recorder = self

        def _session_factory():
            recorder.session_factory_calls.append(True)
            return _DummySession()

        monkeypatch.setattr(main, "SessionLocal", _session_factory)
        return self


class _DummySession:
    def rollback(self):
        pass

    def close(self):
        pass


def _main_for(tmp_path, environment, **overrides):
    _reload_config(tmp_path, environment, **overrides)
    return importlib.import_module("app.main")


def test_development_startup_creates_schema_and_seeds(tmp_path, monkeypatch):
    main = _main_for(tmp_path, "development", DEBUG="false")
    assert main.DEBUG is False
    recorder = _StartupRecorder().install(
        monkeypatch, main, testing=False, is_development=True
    )
    main.on_startup()
    assert recorder.create_all_calls
    assert len(recorder.seed_calls) == 1


@pytest.mark.parametrize("environment", ["staging", "production"])
def test_hardened_startup_never_creates_schema_or_seeds(
    tmp_path, monkeypatch, environment
):
    main = _main_for(tmp_path, environment)
    recorder = _StartupRecorder().install(
        monkeypatch, main, testing=False, is_development=False
    )
    main.on_startup()
    assert recorder.create_all_calls == []
    assert recorder.seed_calls == []
    assert recorder.session_factory_calls == []


def test_test_mode_startup_never_creates_schema_or_seeds(tmp_path, monkeypatch):
    main = _main_for(tmp_path, "test")
    recorder = _StartupRecorder().install(
        monkeypatch, main, testing=True, is_development=False
    )
    main.on_startup()
    assert recorder.create_all_calls == []
    assert recorder.seed_calls == []
    assert recorder.session_factory_calls == []


def test_test_mode_wins_even_if_development_flag_is_true(tmp_path, monkeypatch):
    main = _main_for(tmp_path, "test")
    recorder = _StartupRecorder().install(
        monkeypatch, main, testing=True, is_development=True
    )
    main.on_startup()
    assert recorder.create_all_calls == []
    assert recorder.seed_calls == []
    assert recorder.session_factory_calls == []


def test_development_startup_refuses_protected_database(tmp_path, monkeypatch):
    main = _main_for(
        tmp_path,
        "development",
        DATABASE_URL="postgresql://user:pass@localhost:5432/rupaywala_ori",
    )
    recorder = _StartupRecorder().install(
        monkeypatch, main, testing=False, is_development=True
    )
    with pytest.raises(RuntimeError, match="rupaywala_ori"):
        main.on_startup()
    assert recorder.create_all_calls == []
    assert recorder.seed_calls == []
    assert recorder.session_factory_calls == []


# =========================================================================
# Phase 1B-B.1: staging HTTPS and HSTS defaults
# =========================================================================
def test_development_https_and_hsts_defaults_remain_false(tmp_path):
    config = _reload_config(tmp_path, "development")
    assert config.HTTPS_REDIRECT_ENABLED is False
    assert config.HSTS_ENABLED is False


@pytest.mark.parametrize("environment", ["staging", "production"])
def test_hardened_https_and_hsts_defaults_are_true(tmp_path, environment):
    config = _reload_config(tmp_path, environment)
    assert config.HTTPS_REDIRECT_ENABLED is True
    assert config.HSTS_ENABLED is True


@pytest.mark.parametrize("environment", ["staging", "production"])
@pytest.mark.parametrize("value", ["true", "false"])
def test_hardened_https_and_hsts_overrides_are_respected(
    tmp_path, environment, value
):
    config = _reload_config(
        tmp_path,
        environment,
        HTTPS_REDIRECT_ENABLED=value,
        HSTS_ENABLED=value,
    )
    expected = value == "true"
    assert config.HTTPS_REDIRECT_ENABLED is expected
    assert config.HSTS_ENABLED is expected


# =========================================================================
# Phase 1B-B.1: ClamAV configuration validation
# =========================================================================
@pytest.mark.parametrize("environment", ["staging", "production"])
def test_hardened_environment_requires_explicit_clamav_host(
    tmp_path, environment
):
    with pytest.raises(RuntimeError, match="CLAMAV_HOST"):
        _reload_config(tmp_path, environment, CLAMAV_HOST=None)


@pytest.mark.parametrize("environment", ["staging", "production"])
def test_hardened_environment_rejects_blank_clamav_host(tmp_path, environment):
    with pytest.raises(RuntimeError, match="CLAMAV_HOST"):
        _reload_config(tmp_path, environment, CLAMAV_HOST="   ")


@pytest.mark.parametrize("host", ["localhost", "127.0.0.1", "clamav.internal"])
def test_hardened_environment_accepts_explicit_clamav_host(tmp_path, host):
    config = _reload_config(tmp_path, "production", CLAMAV_HOST=host)
    assert config.CLAMAV_HOST == host


@pytest.mark.parametrize("port", ["0", "-1", "65536", "not-a-port"])
def test_hardened_environment_rejects_invalid_clamav_port(tmp_path, port):
    with pytest.raises(RuntimeError, match="CLAMAV_PORT"):
        _reload_config(tmp_path, "production", CLAMAV_PORT=port)


def test_hardened_environment_accepts_valid_clamav_port(tmp_path):
    config = _reload_config(tmp_path, "production", CLAMAV_PORT="4317")
    assert config.CLAMAV_PORT == 4317


@pytest.mark.parametrize("timeout", ["0", "-5"])
def test_hardened_environment_rejects_non_positive_clamav_timeout(
    tmp_path, timeout
):
    with pytest.raises(RuntimeError, match="CLAMAV_TIMEOUT_SECONDS"):
        _reload_config(tmp_path, "production", CLAMAV_TIMEOUT_SECONDS=timeout)


def test_hardened_environment_rejects_excessive_clamav_timeout(tmp_path):
    with pytest.raises(RuntimeError, match="CLAMAV_TIMEOUT_SECONDS"):
        _reload_config(tmp_path, "production", CLAMAV_TIMEOUT_SECONDS="301")


def test_hardened_environment_accepts_valid_clamav_timeout(tmp_path):
    config = _reload_config(tmp_path, "production", CLAMAV_TIMEOUT_SECONDS="60")
    assert config.CLAMAV_TIMEOUT_SECONDS == 60


def test_development_clamav_defaults_remain_compatible(tmp_path):
    config = _reload_config(tmp_path, "development", CLAMAV_HOST=None)
    assert config.CLAMAV_HOST == "127.0.0.1"
    assert config.CLAMAV_PORT == 3310
    assert config.CLAMAV_TIMEOUT_SECONDS == 30
