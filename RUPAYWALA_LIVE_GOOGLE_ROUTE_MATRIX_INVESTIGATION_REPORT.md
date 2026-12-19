# RUPAYWALA — Live Google Routes API ComputeRouteMatrix Investigation Report

**Date:** 24 November 2026  
**Backend:** `C:\RUPAAY_WALA\rupaywala_backend`  
**Endpoint:** `POST /service/nearest-branches`  
**Status:** **ROOT CAUSE REPRODUCED LIVE**. The remaining failure is a genuine element-level Google `google.rpc.Status` error, not a false rejection of a successful `code=0` status.  
**Production code changed during this investigation:** **none**.  
**Commit/push:** **none**.

---

## 1. Executive summary

The exact backend error text was reproduced against the live Google Routes API:

```text
Map provider error: Google Maps could not process the route request
```

The live `computeRouteMatrix` call returned **HTTP 200**, but one matrix element contained:

```json
{
  "originIndex": 0,
  "destinationIndex": 0,
  "status": { "code": 3 },
  "condition": null
}
```

No `error`, `distanceMeters` or `duration` fields were present. Google code `3` is `INVALID_ARGUMENT`. The previous status-parser fix correctly detects this as a non-zero status; it is **not** the old `{"code": 0}` truthiness bug.

The exception is raised at:

```text
google_maps.py:226  _raise_google_rpc_code()
google_maps.py:361  _raise_routes_http_error()
google_maps.py:1326 distances_from_origin()
service_routes.py:84-86 _maps_guard()  -> HTTP 400
```

The internal `status_code=400` seen in the traceback is synthesized by the matrix parser to reuse the shared error mapper; Google's actual HTTP response was **200**.

**Conclusion:** the backend is not incorrectly rejecting a valid route in the reproduced case. It is surfacing a genuine Google element-level error with an overly generic message. No validation weakening is justified.

---

## 2. Complete execution trace

### 2.1 Route entry point

`app/routes/service_routes.py:402-424`

```text
POST /service/nearest-branches
  -> loads all active Branch rows
  -> builds origins = [(branch.latitude, branch.longitude), ...]
  -> _maps_guard(lambda svc: svc.distances_from_origin(origins, dest_lat, dest_lng))
```

### 2.2 Provider selection

`app/services/map_service.py:568-583`

```text
get_map_service()
  -> provider = "google"
  -> returns singleton GoogleMapsService
  -> raises GoogleNotConfiguredError only when the API key is absent
```

The API key is present. Its value was never printed or logged.

### 2.3 Guard / HTTP mapping

`app/routes/service_routes.py:71-88`

```text
_maps_guard()
  -> maps.run_async(fn(service, ...))
  -> except MapProviderError as exc:
       logger.warning("Map provider error: %s", exc)
       raise HTTPException(status_code=400, detail=str(exc))
```

This produces the observed backend log line and HTTP 400 response.

### 2.4 Provider matrix call

`app/services/map_providers/google_maps.py:1237-1354`

```text
distances_from_origin()
  -> validates destination and all origin coordinates
  -> serves cached origin->destination results first
  -> for missing entries, calls _post_json(..., _ROUTE_MATRIX_ENDPOINT, _ROUTE_MATRIX_FIELD_MASK)
  -> accepts top-level list, or dict with "elements"/"routeMatrixElements"
  -> maps elements by originIndex; destinationIndex must be 0
  -> calls _route_element_error(element) during the scan
  -> surfaces request-level errors without originIndex
  -> calls _route_element_error(element) again per requested origin
  -> on error payload, calls _raise_routes_http_error(synthesized_400, {"error": error_payload})
  -> evaluates condition independently
  -> normalises distanceMeters/duration/staticDuration
  -> returns one result per input origin, in input order
```

### 2.5 Transport

`app/services/map_providers/google_maps.py:386-444`

```text
_post_json()
  -> POST with X-Goog-Api-Key and X-Goog-FieldMask
  -> if response.status_code >= 400: map via _raise_routes_http_error()
  -> if payload is None: malformed response
  -> if payload is a dict with "error": map via _raise_routes_http_error()
  -> otherwise return payload unchanged
```

For every live probe in this investigation, `response.status_code` was **200** and the payload was a top-level **list**, so `_post_json()` returned the list at line 444 without calling `_raise_routes_http_error()`.

### 2.6 Error mapping

`app/services/map_providers/google_maps.py:329-384`

```text
_raise_routes_http_error()
  -> _extract_routes_error(payload)
  -> _parse_route_status(err, allow_message_only=True)
  -> if code is not None: _raise_google_rpc_code(code, message, context="route")
```

`app/services/map_providers/google_maps.py:202-226`

```text
_raise_google_rpc_code()
  -> code 0: return
  -> code 5: NoRouteFoundError
  -> code 7/16: InvalidCredentialsError
  -> code 8: BillingOrQuotaError / ProviderRateLimitedError
  -> code 4: ProviderTimeoutError
  -> code 2/12/13/14/15: MapProviderUnavailable
  -> code 3 and other unlisted non-zero codes:
       MapProviderError("Google Maps could not process the route request")   # line 226
```

The same generic text also exists at lines 371 and 384, but those branches were **not** taken in the reproduced live failure; the captured traceback identifies line 226.

---

## 3. Exact reproduced failure

A live probe used one active branch as origin and a synthetic unroutable destination. No customer or branch coordinates were printed.

```text
http_status=200
top_level_type=list
element_count=1
status_code=3
status_message_category=coordinate
condition=None
has_error=False
has_distanceMeters=False
has_duration=False
parser_exception_type=MapProviderError
parser_exception_message=Google Maps could not process the route request
parser_frames=[
  'probe_route_matrix_variants.py:108:probe',
  'google_maps.py:1326:distances_from_origin',
  'google_maps.py:361:_raise_routes_http_error',
  'google_maps.py:226:_raise_google_rpc_code'
]
```

`status_message_category=coordinate` was produced by keyword matching only. The raw Google message was not printed or stored.

---

## 4. Sanitized live response structure

### 4.1 Active branches + generic destination

```text
http_status=200
top_level_type=list
top_level_keys=[]
element_count=2
element[0] originIndex=1 destinationIndex=0 status_code=None status_message_category=none condition='ROUTE_EXISTS' has_error=False has_distanceMeters=True has_duration=True has_staticDuration=True
element[1] originIndex=0 destinationIndex=0 status_code=None status_message_category=none condition='ROUTE_EXISTS' has_error=False has_distanceMeters=True has_duration=True has_staticDuration=True
parser_result=OK count=2
```

`status_code=None` means the `status` field was absent, not `code=0`.

### 4.2 Most recent database request destination

Only the request ID was printed; coordinates were not.

```text
selected_recent_request_id=9
active_branch_count=2
http_status=200
top_level_type=list
element_count=2
element[0] originIndex=1 destinationIndex=0 status_code=None status_message_category=none condition='ROUTE_EXISTS' has_error=False has_distanceMeters=True has_duration=True has_staticDuration=True
element[1] originIndex=0 destinationIndex=0 status_code=None status_message_category=none condition='ROUTE_EXISTS' has_error=False has_distanceMeters=True has_duration=True has_staticDuration=True
parser_result=OK count=2
```

### 4.3 Live variants

| Case | Live element structure | Parser outcome |
|---|---|---|
| Synthetic ocean/0,0 destination | `status.code=3`, `condition=None`, no distance/duration, no `error` | `MapProviderError` at line 226 — **exact reported message reproduced** |
| Several distant synthetic destinations | no `status`, `condition='ROUTE_NOT_FOUND'`, no distance/duration | `NoRouteFoundError` at line 1332 |
| Nearby synthetic destination | no `status`, `condition='ROUTE_EXISTS'`, distance/duration present | parsed OK |

---

## 5. Root cause

Google `computeRouteMatrix` can return **HTTP 200 with a per-element non-zero `google.rpc.Status` code**. In the reproduced failing case that code is `3` (`INVALID_ARGUMENT`), with no `condition` and no route fields.

The parser handles this correctly:

1. `_route_element_error()` at line 239 reads `status`.
2. `_parse_route_status()` at line 188 returns `code=3`.
3. Because `code != 0`, the element is treated as an error at line 245.
4. `distances_from_origin()` calls `_raise_routes_http_error()` at line 1326.
5. `_raise_routes_http_error()` calls `_raise_google_rpc_code()` at line 361.
6. `_raise_google_rpc_code()` has no explicit mapping for code 3, so line 226 raises the generic `MapProviderError`.
7. `_maps_guard()` logs it and converts it to HTTP 400.

This is a genuine provider error element. It is **not** caused by:

- the old `if isinstance(element_error, dict) or status:` truthiness bug;
- a `status: {"code": 0}` success object;
- a missing `status` field;
- a `ROUTE_EXISTS` element with valid distance and duration;
- the request-level error branch;
- `_post_json()` HTTP error handling.

---

## 6. Is the backend incorrectly rejecting a valid response?

**No, for the reproduced response.** Google explicitly reports `code=3` and supplies no route geometry/distance/duration. Accepting it would require inventing a route or silently skipping a genuine provider error, both of which are prohibited.

The only defect exposed is **diagnostic quality**: code 3 falls through to a generic message, so the user and backend log cannot distinguish an unroutable/invalid coordinate from other request-processing failures.

---

## 7. Minimal proposed correction (not applied)

No parser change is required to accept the reproduced response; it must remain rejected.

If a product-level improvement is desired, the narrowest safe change is:

1. Keep all validation unchanged.
2. Add a specific element-level mapping for `status.code == 3` **only when**:
   - the element has `originIndex`,
   - `condition` is absent or not `ROUTE_EXISTS`, and
   - `distanceMeters` and `duration` are absent.
3. In that narrow case, raise a stable user-facing error such as `NoRouteFoundError("No road route could be found between these locations")` instead of the generic `MapProviderError`.
4. Leave request-level code 3 as `MapProviderError`, because it can indicate a genuinely malformed request.

This would change only the exception type/message; it would not accept malformed data, weaken validation, alter index mapping, or hide genuine API errors.

I did **not** apply this change because:

- the instruction was investigation first;
- the original failing customer payload was unavailable;
- the exact desired product behavior for an unroutable branch/customer pair is a design decision.

---

## 8. Tests performed

```powershell
python -m pytest tests/test_google_routes_stage3.py -q
```

Result:

```text
36 passed
```

```powershell
python -m pytest `
  tests/test_google_maps_stage1.py `
  tests/test_google_geocoding_stage2.py `
  tests/test_google_routes_stage3.py `
  tests/test_google_places_stage4.py -q
```

Result:

```text
124 passed
```

The tests are mocked; they confirm the current parser behavior but do not reproduce the live element. Live behavior was verified separately with sanitized probes against the real `computeRouteMatrix` endpoint. The probes used the configured key only in request headers; no key, header, request body, coordinate pair, raw provider message or personal data was printed.

---

## 9. Safety and scope

Not modified during this investigation:

- `.env`, API keys or credentials;
- database, migrations or data;
- authentication/session code;
- Flutter code;
- unrelated map providers;
- production parser code.

No temporary diagnostic logging was added to production code. All probes lived outside the repository in `C:\Users\NITHIN\AppData\Local\Temp\opencode\` and are removed after this report. No commit or push was performed.

---

## 10. Remaining limitations

1. The original failing `/service/nearest-branches` request body and backend log line are unavailable, so the exact original customer destination cannot be confirmed.
2. The reproduced live case used a synthetic unroutable destination. It produces the exact reported error text and traceback, but it does not prove every future failure has code 3.
3. The raw Google status message was deliberately not captured. Only a keyword category (`coordinate`) was recorded.
4. If the product wants `/service/nearest-branches` to succeed when one branch is unroutable, that requires a separate policy decision about skipping/failing individual branches. It was not implemented here.
5. No permanent code correction was applied, per the investigation-first instruction.

---

## 11. Conclusion

The remaining live failure is a real Google Routes API element-level error: HTTP 200 response, top-level list, one element with `status.code=3`, no `condition`, and no distance/duration. The backend correctly rejects it. The exact failing branch is `google_maps.py:226`, reached through `google_maps.py:361` and `google_maps.py:1326`, then mapped to HTTP 400 by `service_routes.py:84-86`.

The minimal safe correction is improved error specificity for narrow element-level code 3 cases, not acceptance of the response. All 124 relevant Google provider tests pass. No production code was changed and no commit or push was performed.
