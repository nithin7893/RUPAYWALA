# RUPAYWALA — Local Network Host Header Validation Fix Report

**Date:** 24 November 2026  
**Backend:** `C:\RUPAAY_WALA\rupaywala_backend`  
**Issue:** `http://192.168.0.4:8000/docs` returned `Invalid host header`  
**Status:** **FIXED for local development**. Production host validation and H-01 trusted-proxy validation are unchanged.  
**Commit/push:** None. No application secrets, database, migrations, auth code or production configuration were modified.

---

## 1. Root cause

`app/main.py` registers Starlette `TrustedHostMiddleware` with:

```python
_trusted_hosts = TRUSTED_HOSTS or (
    ["localhost", "127.0.0.1", "testserver"] if not IS_PRODUCTION else []
)
```

`app/config.py` reads `TRUSTED_HOSTS` from the environment / `.env`. The active `.env` does **not** define `TRUSTED_HOSTS`, so:

- `ENVIRONMENT` defaults to `development`
- `TRUSTED_HOSTS` resolves to `[]`
- the development fallback allows only `localhost`, `127.0.0.1`, and `testserver`
- the request `Host: 192.168.0.4:8000` is rejected with `400 Invalid host header`

Confirmed with the current environment:

```text
ENVIRONMENT= development
TRUSTED_HOSTS= []
DEV_EXTRA_TRUSTED_HOSTS= ['192.168.0.4']
```

`TrustedHostMiddleware` matches the hostname without the port, so the allowlist entry is the bare IP `192.168.0.4`.

---

## 2. Correct configuration mechanism

The authoritative mechanism remains the existing `TRUSTED_HOSTS` environment variable. Setting it explicitly still overrides all fallbacks.

For development-only LAN access, a new narrowly scoped variable was added:

- **`DEV_EXTRA_TRUSTED_HOSTS`** — comma-separated extra hosts, merged into the development fallback **only** when `TRUSTED_HOSTS` is unset and `ENVIRONMENT != production`.

Default: `192.168.0.4` — the exact local development host supplied in this task. It is overridable and can be disabled with an empty value.

No `allowed_hosts=["*"]` was introduced. A wildcard in `DEV_EXTRA_TRUSTED_HOSTS` is rejected at configuration load.

---

## 3. Changes made

### 3.1 `app/config.py`

- Added `_parse_host_list()` at `app/config.py:262-264`.
- Added `DEV_EXTRA_TRUSTED_HOSTS` parsing at `app/config.py:270-281`:
  - default `192.168.0.4`
  - parsed as an explicit comma-separated list
  - rejects `*`
  - forced to `[]` when `IS_PRODUCTION`
- Reused the parser for `TRUSTED_HOSTS` at `app/config.py:267-268`.
- H-01 settings at `app/config.py:283-288` (`TRUST_PROXY_HEADERS`, `TRUSTED_PROXY_IPS`) were not changed.

### 3.2 `app/main.py`

- Imported `DEV_EXTRA_TRUSTED_HOSTS` at `app/main.py:31`.
- Development fallback now includes the configured extra hosts at `app/main.py:101-109`:

```python
_trusted_hosts = TRUSTED_HOSTS or (
    ["localhost", "127.0.0.1", "testserver"] + DEV_EXTRA_TRUSTED_HOSTS
    if not IS_PRODUCTION else []
)
```

Explicit `TRUSTED_HOSTS` still wins. Production still uses only the explicit list.

### 3.3 `.env.example`

Updated the development template at `.env.example:32-38`:

- documented that `TRUSTED_HOSTS` should be left unset in development to use the local fallback
- documented that production must set `TRUSTED_HOSTS` explicitly
- added `DEV_EXTRA_TRUSTED_HOSTS=192.168.0.4`

The real `.env` was **not** modified.

### 3.4 New focused tests

Created `tests/test_local_network_host_validation.py` with six tests:

| Test | Coverage |
|---|---|
| `test_development_default_allows_lan_host_and_local_hosts` | `localhost`, `127.0.0.1`, `192.168.0.4` → `200 /docs`; `evil.test` → `400 Invalid host header`; H-01 config values unchanged |
| `test_development_extra_host_can_be_overridden` | alternate LAN host works; old LAN host is rejected |
| `test_development_extra_host_can_be_disabled` | empty value removes the LAN host but keeps loopback hosts |
| `test_explicit_trusted_hosts_still_override_development_fallback` | explicit `TRUSTED_HOSTS` remains authoritative |
| `test_production_ignores_development_extra_hosts` | production rejects dev-only hosts even if injected |
| `test_wildcard_development_extra_hosts_rejected` | `DEV_EXTRA_TRUSTED_HOSTS=*` fails closed |

---

## 4. Resulting behavior

| Environment / configuration | Allowed hosts | Result for `192.168.0.4` |
|---|---|---|
| Development, `TRUSTED_HOSTS` unset, default `DEV_EXTRA_TRUSTED_HOSTS=192.168.0.4` | `localhost`, `127.0.0.1`, `testserver`, `192.168.0.4` | **Allowed** |
| Development, `DEV_EXTRA_TRUSTED_HOSTS=10.0.0.5` | `localhost`, `127.0.0.1`, `testserver`, `10.0.0.5` | Rejected |
| Development, `DEV_EXTRA_TRUSTED_HOSTS=` | `localhost`, `127.0.0.1`, `testserver` | Rejected |
| Development, explicit `TRUSTED_HOSTS=allowed.test` | `allowed.test` only | Rejected |
| Production, explicit `TRUSTED_HOSTS=api.example.com` | `api.example.com` only | Rejected; dev variable ignored |

The original start command needs no change for this machine:

```powershell
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

If the LAN IP changes, override it without editing source:

```powershell
$env:DEV_EXTRA_TRUSTED_HOSTS="192.168.0.9"
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

Or add the variable to a local development environment file that is not production configuration.

---

## 5. Production and H-01 safety

- **No wildcard:** `allowed_hosts=["*"]` is not used anywhere.
- **Production validation preserved:** `validate_runtime_configuration()` still requires explicit, non-wildcard `TRUSTED_HOSTS` in production (`app/config.py:356-400`).
- **Production fallback unchanged:** no implicit hosts are added when `IS_PRODUCTION` is true.
- **Dev variable ignored in production:** `DEV_EXTRA_TRUSTED_HOSTS` is forced to `[]` before middleware registration.
- **H-01 untouched:** `app/utils/proxy.py`, trusted-proxy tests, `TRUST_PROXY_HEADERS`, and `TRUSTED_PROXY_IPS` were not changed.
- **Auth/database/secrets untouched:** no authentication, database, migration, `.env`, secret, or production deployment file was modified.
- **No commit or push was performed.**

---

## 6. Tests executed

```powershell
python -m pytest tests/test_local_network_host_validation.py -q
```

First run exposed only a test assertion mismatch: Starlette returns the rejection body as plain text `Invalid host header`, not JSON. The test was corrected to assert `response.text`; no application behavior changed.

Final combined run:

```powershell
python -m pytest `
  tests/test_local_network_host_validation.py `
  tests/test_h01_trusted_proxy_security.py `
  tests/test_c01_email_otp_security.py `
  tests/test_stage56i_security_containment.py `
  tests/test_stage56j_private_documents.py -q
```

**Result: 58 passed.**

Included suites:

- new local-network host validation tests
- H-01 trusted-proxy security tests
- C-01 email OTP security tests
- stage 5.6I security containment tests
- stage 5.6J private document tests

No live production API call, payment, deployment, migration or database-content change was performed.

---

## 7. Files changed

Modified:

- `.env.example`
- `app/config.py`
- `app/main.py`

Added:

- `tests/test_local_network_host_validation.py`
- `RUPAYWALA_LOCAL_NETWORK_HOST_VALIDATION_FIX_REPORT.md`

Not modified:

- `.env`
- `app/utils/proxy.py`
- authentication code
- database code, migrations or data
- production deployment configuration
- any secret value

---

## 8. Conclusion

`http://192.168.0.4:8000/docs` now passes Host-header validation in the default local development environment while `localhost`, `127.0.0.1`, and `testserver` remain allowed. Unknown hosts are still rejected. Explicit `TRUSTED_HOSTS` remains authoritative, production remains explicit-only and wildcard-free, and H-01 trusted-proxy protections are intact.
