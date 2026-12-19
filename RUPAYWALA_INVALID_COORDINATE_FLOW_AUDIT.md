# RUPAYWALA — INVALID_ARGUMENT Coordinate Flow Audit

**Date:** 24 November 2026  
**Scope:** Flutter customer destination selection → `/service/nearest-branches` → PostgreSQL branch origins → Google `computeRouteMatrix`  
**Status:** **ROOT CAUSE IDENTIFIED**. The failing destination is a null-derived zero coordinate pair created in Flutter after Google Autocomplete, not a backend transformation, branch database, or Google bug.  
**Investigation only:** no Flutter code, backend code, database, migrations, credentials or API keys were changed. No commit or push was performed.  
**Privacy:** no exact coordinates, customer information, API keys, Authorization headers or request bodies were logged.

---

## 1. Executive finding

Google Places Autocomplete (New) does **not** return coordinates. The backend deliberately returns `latitude: null` and `longitude: null` for every autocomplete suggestion.

The canonical Flutter app reads those null values through a defensive accessor that silently substitutes `0`:

```dart
static num? numeric(dynamic value) {
  if (value is num) return value;
  if (value is String) return num.tryParse(value);
  return null;
}

static double dbl(dynamic value, [double fallback = 0]) =>
    numeric(value)?.toDouble() ?? fallback;
```

`PlaceSuggestion.fromJson()` calls `J.dbl(json['latitude'])` and `J.dbl(json['longitude'])`. A null from `/service/geocode` therefore becomes a finite, in-range, but semantically invalid zero coordinate pair.

Immediately after the user selects a suggestion, Flutter calls `nearestBranches(...)` with that pair. The backend Pydantic schema accepts it because zero is within `-90..90` / `-180..180`. Google then correctly rejects the matrix element with:

```text
status.code = 3          // INVALID_ARGUMENT
condition = null
distanceMeters = absent
duration = absent
```

**Failing stage:** Flutter model conversion after `/service/geocode`, before `/service/nearest-branches`.  
**Failure origin:** Flutter input/handoff.  
**Google validation:** correct.  
**Branch database:** valid.  
**Backend transformation:** preserves supplied values; no reversal or transformation found in the failing matrix path.

---

## 2. Flutter trace

Canonical source: `C:\RUPAAY_WALA\rupaywala_mobile`. The stale duplicate under `rupaywala_backend\rupaywala_mobile` was not treated as authoritative.

### 2.1 Destination selection

`lib/features/service/service_request_screen.dart`

```text
:114-127  _onPlaceChanged() debounces user input and calls _searchPlaces()
:129-147  _searchPlaces() calls context.api.service.searchPlaces(query)
:150-168  _selectPlace(place):
            - stores the PlaceSuggestion in _place
            - immediately calls nearestBranches(
                latitude: place.latitude,
                longitude: place.longitude,
              )
:186-207  _selectBranch() later reuses the same place.latitude/longitude for /service/quote
:222-249  _submit() later reuses the same pair for /service/request
```

There is no call to `/service/place-details` anywhere in the canonical Flutter source. A repository-wide search for `placeDetails`, `place-details` and `PlaceDetailsResponse` returned **no matches**.

### 2.2 API repository

`lib/core/api/repositories/service_repository.dart`

```text
:24-27    searchPlaces(query) -> POST /service/geocode { "query": query }
:30-38    nearestBranches(latitude, longitude)
            -> POST /service/nearest-branches
               { "customer_latitude": latitude, "customer_longitude": longitude }
:41-58    checkDistance() uses the same customer_* field names
:61-87    createFixedQuote() uses the same customer_* field names
:89-120   createRequest() uses the same customer_* field names
```

`lib/core/api/api_client.dart:57-68` serializes the body with Dart `jsonEncode(body)` under `Content-Type: application/json`. No coordinate transformation occurs there.

### 2.3 Flutter model conversion — failure introduction point

`lib/core/models/service_models.dart:95-117`

```dart
class PlaceSuggestion {
  final double latitude;
  final double longitude;

  factory PlaceSuggestion.fromJson(Map<String, dynamic> json) {
    return PlaceSuggestion(
      ...
      latitude: J.dbl(json['latitude']),
      longitude: J.dbl(json['longitude']),
    );
  }
}
```

Because the backend sends `null`, and `J.dbl(null)` returns `0.0`, the object held in `_place` is not nullable and carries the substituted zero pair. This is the exact point where a valid “no coordinate yet” response becomes a syntactically valid but semantically invalid coordinate pair.

---

## 3. Backend trace

### 3.1 Autocomplete response

`app/routes/service_routes.py:298-315`

```text
POST /service/geocode
  -> svc.autosuggest(query)
  -> PlaceSuggestionResponse(
       place_id=..., name=..., address=...,
       latitude=r.latitude,
       longitude=r.longitude,
     )
```

`app/schemas/service_request_schema.py:23-30` declares both fields as `Optional[float] = None`.

`app/services/map_providers/base.py:81-89` documents why:

```text
Google Places Autocomplete (New) does not return coordinates.
Place Details provides them.
```

`app/services/map_providers/google_maps.py:843-917` constructs every suggestion with:

```python
latitude=None,
longitude=None,
```

Live sanitized verification through the real provider returned:

```text
autocomplete[suggestions]=3
autocomplete[0] latitude_is_null=true longitude_is_null=true place_id_present=true
autocomplete[1] latitude_is_null=true longitude_is_null=true place_id_present=true
autocomplete[2] latitude_is_null=true longitude_is_null=true place_id_present=true
```

### 3.2 Place Details — correct coordinate path exists but is unused

`app/routes/service_routes.py:318-334` exposes `/service/place-details`.

`app/services/map_providers/google_maps.py:945-1017` reads `location.latitude` / `location.longitude`, converts with `float()`, calls `validate_coordinates()`, and rounds to 7 decimals.

Live sanitized verification:

```text
place_details[0] latitude_present=true longitude_present=true finite_numbers=true within_geographic_range=true source=google.place_details
```

This confirms the backend can supply valid coordinates when Flutter requests them, but Flutter never does.

### 3.3 `/service/nearest-branches` request schema

`app/schemas/service_request_schema.py:53-61`

```python
class DistanceQuoteRequest(BaseModel):
    customer_latitude: float = Field(..., ge=-90, le=90)
    customer_longitude: float = Field(..., ge=-180, le=180)
```

The schema is strict about type, range, NaN and infinity, but has no semantic rejection of the zero pair. Sanitized schema probes:

| Probe | Accepted | Notes |
|---|---:|---|
| null-derived zero pair | true | finite and in range; `both_zero=true` |
| representative valid pair | true | finite and in range |
| latitude out of range | false | `ValidationError` |
| longitude out of range | false | `ValidationError` |
| swapped values | false | `ValidationError` |
| NaN latitude | false | `ValidationError` |
| infinite longitude | false | `ValidationError` |
| numeric strings | true | coerced to float |
| non-numeric strings | false | `ValidationError` |
| null pair | false | `ValidationError` |

`app/services/map_providers/base.py:186-192` also range-checks coordinates before the Google request. Zero passes this check because it is numerically in range.

### 3.4 Matrix request construction

`app/routes/service_routes.py:416-424`

```text
origins = [(float(b.latitude), float(b.longitude)) for b in branches]
distances_from_origin(
    origins=origins,
    dest_lat=payload.customer_latitude,
    dest_lng=payload.customer_longitude,
)
```

`app/services/map_providers/google_maps.py:1207-1229`

```text
origins[].waypoint.location.latLng.latitude  <- float(lat)
origins[].waypoint.location.latLng.longitude <- float(lng)
destinations[].waypoint.location.latLng.latitude  <- float(dest_lat)
destinations[].waypoint.location.latLng.longitude <- float(dest_lng)
```

No reversal is present in the failing matrix path. `latitude` maps to `latitude` and `longitude` maps to `longitude` at every layer.

A separate fallback at `service_routes.py:427-437` swaps customer/branch roles for per-branch `calculate_distance()` calls. It was not involved in the observed HTTP 200 matrix failure, and road distance is symmetric, so it is not the cause.

---

## 4. PostgreSQL coordinate audit

`app/models/branch.py:14-15` defines both branch coordinates as `Numeric(10, 7)`, non-nullable.

Sanitized live database probe results:

```text
database[branches] total=2 active=2 source=postgresql.branches
database[active_branch_0] lat_present=true lng_present=true lat_type=Decimal lng_type=Decimal conversion_ok=true finite_numbers=true within_geographic_range=true both_zero=false looks_swapped=false all_valid=true
database[active_branch_1] lat_present=true lng_present=true lat_type=Decimal lng_type=Decimal conversion_ok=true finite_numbers=true within_geographic_range=true both_zero=false looks_swapped=false all_valid=true
```

Sanitized stored customer coordinate sample:

```text
database[stored_customer_requests] sampled=2 source=postgresql.service_requests
database[stored_customer_0] lat_present=true lng_present=true lat_type=Decimal lng_type=Decimal conversion_ok=true finite_numbers=true within_geographic_range=true both_zero=false looks_swapped=false all_valid=true
database[stored_customer_1] lat_present=true lng_present=true lat_type=Decimal lng_type=Decimal conversion_ok=true finite_numbers=true within_geographic_range=true both_zero=false looks_swapped=false all_valid=true
```

No branch or stored customer coordinate was null, zero, non-finite, out of range, swapped, or a string requiring conversion. No database changes were made.

---

## 5. Sanitized indicator summary

| Stage | Source | latitude valid | longitude valid | finite numbers | within geographic range | both zero | failing stage |
|---|---|---:|---:|---:|---:|---:|---|
| Google Autocomplete response | `/service/geocode` | false | false | false | false | false | backend intentionally returns null |
| Flutter `PlaceSuggestion` after `J.dbl` | Flutter model | true | true | true | true | **true** | **failure introduced here** |
| `/service/nearest-branches` schema | Pydantic | true | true | true | true | true | schema accepts semantically invalid zero pair |
| Google matrix element | `computeRouteMatrix` | false | false | n/a | n/a | true | Google rejects with `status.code=3` |
| Active branches | PostgreSQL `branches` | true | true | true | true | false | not failing |
| Stored customer requests | PostgreSQL `service_requests` | true | true | true | true | false | not failing |
| Place Details probe | Google Place Details | true | true | true | true | false | not used by Flutter |

“latitude valid / longitude valid” above means usable for routing, not merely type- or range-valid. The zero pair is numerically valid but geographically unusable as a customer visit destination.

---

## 6. Successful vs failing paths

### Failing path — current Flutter autocomplete selection

```text
user types address
  -> POST /service/geocode
  -> Google Autocomplete returns place predictions with place_id, no coordinates
  -> backend returns latitude=null, longitude=null
  -> Flutter PlaceSuggestion.fromJson() converts null -> 0.0 via J.dbl fallback
  -> _selectPlace() immediately calls /service/nearest-branches with both_zero=true
  -> Pydantic accepts the pair
  -> Google computeRouteMatrix returns HTTP 200 with element status.code=3
  -> backend maps to HTTP 400 "Google Maps could not process the route request"
```

### Successful path — explicit valid destination

```text
caller supplies a genuine non-zero destination coordinate pair
  -> /service/nearest-branches schema accepts
  -> matrix builder maps lat/lng without reversal
  -> active PostgreSQL branches are valid origins
  -> Google returns ROUTE_EXISTS with distanceMeters/duration
  -> parser returns ranked branches
```

Live sanitized probes with an explicit valid destination from stored data succeeded. Generic distant destinations returned `ROUTE_NOT_FOUND` correctly, showing that Google distinguishes “valid but unreachable” from `INVALID_ARGUMENT`.

### Correct path available but unused

```text
POST /service/place-details with place_id
  -> Google Places Details returns location
  -> backend validates and rounds coordinates
  -> Flutter could then call /service/nearest-branches with valid coordinates
```

Canonical Flutter contains no call to this endpoint.

---

## 7. Root cause determination

| Candidate | Finding |
|---|---|
| Flutter input/handoff | **Cause.** Autocomplete nulls are converted to zero by `J.dbl` and sent immediately. |
| Backend transformation | Not cause. Branch Decimal values are converted with `float()` correctly; customer values pass through unchanged; field names map consistently. |
| Branch database data | Not cause. All active branch coordinates are finite, in range, non-zero and not swapped. |
| Google API validation | Not cause. Google correctly rejects a zero/zero waypoint as `INVALID_ARGUMENT`. |
| NaN / infinity | Not cause. Pydantic rejects NaN/infinity; database values are finite. |
| Out-of-range values | Not cause. Rejected by Pydantic and provider validation. |
| String-to-number problems | Not cause in the failing path. Pydantic accepts numeric strings but Flutter sends JSON numbers. Non-numeric strings are rejected. |
| Reversal | Not cause in the matrix path. Lat/lng names align at every layer. |
| Null request fields | Not cause at the HTTP schema layer; null is rejected. Cause is null becoming zero inside Flutter before the request. |

---

## 8. Minimal correction direction — not applied

This audit did not change code. The narrowest safe correction would be to make Flutter resolve the selected `place_id` through `/service/place-details` before calling `/service/nearest-branches`, and to avoid representing unknown coordinates as `0.0`.

A complementary backend guard could reject a customer coordinate pair where both values are zero, but that would be defense-in-depth, not the primary fix. No validation was weakened or changed during this investigation.

---

## 9. Evidence and limitations

1. The original failing Flutter request body was unavailable, so the investigation relied on code tracing plus live sanitized probes through the same provider methods.
2. The `both_zero=true` conclusion is deterministic from `json_utils.dart:34-41` and `service_models.dart:110-117`; no customer coordinate was printed.
3. Live autocomplete verification used a generic query and printed only null/validity indicators, never place text or coordinates.
4. The canonical Flutter tree was used. The stale duplicate under `rupaywala_backend\rupaywala_mobile` was ignored.
5. No code, database row, migration, credential, API key, Flutter file or unrelated provider was modified.
6. No commit or push was performed.

---

## 10. Conclusion

The `INVALID_ARGUMENT` coordinate failure originates in Flutter, before the backend request. Google Autocomplete deliberately provides no coordinates; the backend faithfully returns nulls; Flutter converts those nulls to zero and immediately sends them as the customer destination. PostgreSQL branch origins are valid, backend field mapping is correct, and Google’s rejection is appropriate.

The fix should be a Flutter flow correction: resolve `place_id` via `/service/place-details` and only then compute nearest branches. No code change was made in this investigation.
