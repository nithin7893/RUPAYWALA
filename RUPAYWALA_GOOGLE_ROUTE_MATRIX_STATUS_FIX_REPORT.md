# RUPAYWALA — Google Routes API ComputeRouteMatrix Status Handling Fix Report

**Date:** 24 November 2026  
**Backend:** `C:\RUPAAY_WALA\rupaywala_backend`  
**Target file:** `app/services/map_providers/google_maps.py`  
**Status:** **FIXED**. Route matrix element `status` objects are now interpreted by `google.rpc.Code`; success is not mistaken for an error.  
**Verification:** 36 focused Routes tests passed; 124 Google provider tests passed. No live Google API call was made. No commit or push was performed.

---

## 1. Root cause

`_ROUTE_MATRIX_FIELD_MASK` correctly requests `status` and `condition`:

```python
_ROUTE_MATRIX_FIELD_MASK = (
    "originIndex,destinationIndex,status,condition,distanceMeters,duration,staticDuration"
)
```

However, `distances_from_origin()` treated **any non-empty `status` value** as an error:

```python
if isinstance(element_error, dict) or status:
    ...
```

Google Routes API defines `RouteMatrixElement.status` as a `google.rpc.Status` object:

```json
{"code": 0}
```

`{"code": 0}` means **OK**. It is a non-empty dict, so the old truthiness check raised an error and rejected otherwise valid `ROUTE_EXISTS` elements. The same check was used both for the request-level scan (elements without `originIndex`) and for per-element handling.

`condition` was not evaluated independently: a valid `ROUTE_EXISTS` element carrying `status: {"code": 0}` never reached the condition check.

---

## 2. Investigation scope

Inspected:

- `_raise_google_api_status()` — string-status mapping for legacy/Google Maps-style responses (`app/services/map_providers/google_maps.py:126-159`)
- `_raise_routes_http_error()` — Routes API HTTP/error-body mapping (`app/services/map_providers/google_maps.py:329-377`)
- `_extract_routes_error()` — error body extraction (`app/services/map_providers/google_maps.py:306-320`)
- `_post_json()` — Routes HTTP handling (`app/services/map_providers/google_maps.py:379+`)
- `distances_from_origin()` — matrix parsing and index mapping (`app/services/map_providers/google_maps.py:1237+`)
- Existing Google tests:
  - `tests/test_google_maps_stage1.py`
  - `tests/test_google_geocoding_stage2.py`
  - `tests/test_google_routes_stage3.py`
  - `tests/test_google_places_stage4.py`

---

## 3. Changes made

### 3.1 `app/services/map_providers/google_maps.py`

Added three small helpers:

| Helper | Location | Purpose |
|---|---|---|
| `_parse_route_status()` | `google_maps.py:162` | Normalises `status` into `(code, status_text, message)`. Empty object, `code=0` and `OK` are success. A non-empty status object is not an error by itself. Malformed status shapes are rejected. |
| `_raise_google_rpc_code()` | `google_maps.py:203` | Maps canonical `google.rpc.Code` integers to the existing typed provider exceptions. `0` is OK; non-zero always raises. |
| `_route_element_error()` | `google_maps.py:229` | Returns a status-like error payload only for genuine element errors; returns `None` for `{}`, `{"code":0}` and `"OK"`. |

Updated `_raise_routes_http_error()` at `google_maps.py:329-356`:

- parses numeric Google RPC codes from `error` / `status` objects
- still supports legacy string statuses via `_raise_google_api_status()`
- keeps HTTP status-code fallback mapping
- keeps generic `ErrorInfo` reason enrichment without exposing raw provider messages to callers

Updated `distances_from_origin()` at `google_maps.py:1283-1327`:

- request-level errors without `originIndex` are normalised and surfaced immediately
- per-element errors use `_route_element_error()` instead of truthiness
- `condition` is still checked independently, so `ROUTE_NOT_FOUND` with `status: {"code": 0}` raises `NoRouteFoundError`
- duplicate `originIndex` is now rejected as malformed
- `originIndex` → input-order result mapping is unchanged

Numeric code mapping highlights:

| Code | Meaning | Exception |
|---:|---|---|
| 0 | OK | no error |
| 3 | INVALID_ARGUMENT | `MapProviderError` |
| 4 | DEADLINE_EXCEEDED | `ProviderTimeoutError` |
| 5 | NOT_FOUND | `NoRouteFoundError` |
| 7, 16 | PERMISSION_DENIED / UNAUTHENTICATED | `InvalidCredentialsError` |
| 8 | RESOURCE_EXHAUSTED | `BillingOrQuotaError` / `ProviderRateLimitedError` |
| 2, 12, 13, 14, 15 | transient/server-side | `MapProviderUnavailable` |
| other non-zero | genuine provider error | `MapProviderError` |

No raw provider message, API key, full coordinate pair or request body is logged.

### 3.2 `tests/test_google_routes_stage3.py`

Added 11 regression tests at `tests/test_google_routes_stage3.py:217-330`:

- `status: {"code": 0}` with `ROUTE_EXISTS` succeeds
- empty `status: {}` succeeds
- `status: "OK"` succeeds
- non-zero code `7` raises `InvalidCredentialsError`
- non-zero code `8` raises rate-limit/billing exception
- non-zero code `5` raises `NoRouteFoundError`
- `ROUTE_NOT_FOUND` with `status: {"code": 0}` still raises `NoRouteFoundError`
- request-level `status` error without `originIndex` is surfaced
- request-level `error` object without `originIndex` is surfaced
- message-only status object is rejected as malformed
- successful status with missing distance is still rejected as malformed
- duplicate `originIndex` is rejected as malformed

---

## 4. Test results

### Focused suite

```powershell
python -m pytest tests/test_google_routes_stage3.py -q
```

**Result: 36 passed.**

The first focused run exposed one compatibility issue: an existing HTTP 429 test uses a message-only error envelope `{"error": {"message": "rate limit"}}`. The strict status parser initially rejected it as malformed. The parser was adjusted with `allow_message_only=True` for generic error envelopes only; strict validation remains for real element `status` fields. Re-run: all 36 passed.

### Relevant Google provider suite

```powershell
python -m pytest `
  tests/test_google_maps_stage1.py `
  tests/test_google_geocoding_stage2.py `
  tests/test_google_routes_stage3.py `
  tests/test_google_places_stage4.py -q
```

**Result: 124 passed.**

No live Google Routes, Geocoding or Places API calls were made. All HTTP responses were mocked.

---

## 5. Safety and scope

Not modified:

- `.env`, API keys or credentials
- database, migrations or data
- authentication/session code
- unrelated map providers (Mappls, OLA)
- Flutter code
- production deployment configuration

Only two files were changed:

- `app/services/map_providers/google_maps.py`
- `tests/test_google_routes_stage3.py`

Plus this report file. No commit or push was performed.

---

## 6. Remaining issues / limitations

1. **No live API smoke test.** Verification is mocked. Confirm against a non-production Google project with a real `computeRouteMatrix` response that includes `status: {"code": 0}`.
2. **Unknown numeric codes** fall back to generic `MapProviderError`. They are not swallowed, but a more specific mapping can be added if Google introduces new codes.
3. **String statuses** continue to use the existing `_raise_google_api_status()` table. Unsupported strings still raise `MalformedProviderResponseError`, which is intentional fail-closed behavior.
4. **Existing `condition` behavior preserved:** values other than `ROUTE_EXISTS` are treated as no-route. Only `ROUTE_EXISTS` and `ROUTE_NOT_FOUND` are explicitly exercised.
5. **Request-level elements with a non-zero `destinationIndex`** are still skipped by the pre-existing filter. Google request-level errors normally omit `originIndex`/`destinationIndex`; no change was made to avoid altering unrelated matrix parsing.

---

## 7. Conclusion

The route matrix parser no longer treats `google.rpc.Status` objects as errors merely because they are non-empty. `code=0` / `OK` succeeds, non-zero codes raise typed provider exceptions, `condition` is evaluated independently, request-level errors are surfaced, and malformed or incomplete responses are still rejected. Origin-index mapping and input-order correspondence are preserved. All 124 relevant Google provider tests pass.
