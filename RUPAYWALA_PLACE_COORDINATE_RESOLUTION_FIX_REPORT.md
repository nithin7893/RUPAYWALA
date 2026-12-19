# RUPAYWALA — Customer Place Selection and Coordinate Resolution Fix Report

**Date:** 24 November 2026  
**Scope:** Flutter customer place selection, coordinate model safety, and reuse of the existing backend `/service/place-details` endpoint.  
**Status:** **IMPLEMENTED**. Autocomplete suggestions no longer produce a zero coordinate pair; place ids are resolved to validated coordinates before `/service/nearest-branches` is called.  
**Backend changes:** **none**. The existing place-details implementation and coordinate validation were verified and left untouched.  
**Commit/push:** **none**.

---

## 1. Fix summary

The confirmed root cause was in Flutter:

- Google Places Autocomplete returns `place_id` but no coordinates.
- The backend correctly returns `latitude: null` and `longitude: null` in `PlaceSuggestionResponse`.
- Flutter parsed those nulls with `J.dbl(null)`, whose default fallback is `0.0`.
- The app then called `/service/nearest-branches` with the resulting zero pair.
- Google returned `status.code = 3` (`INVALID_ARGUMENT`).

The fix introduces a strict separation:

```text
PlaceSuggestion (coordinates may be null)
  -> POST /service/place-details with place_id
  -> PlaceDetails (validated nullable coordinates)
  -> ResolvedPlace (non-null, validated coordinates)
  -> POST /service/nearest-branches
```

`nearest-branches` is now unreachable from the UI until place-details has succeeded and coordinates have passed validation.

---

## 2. Backend verification — no changes made

Verified existing backend contracts:

`app/schemas/service_request_schema.py`

```text
PlaceSuggestionResponse:
  latitude: Optional[float] = None
  longitude: Optional[float] = None

PlaceDetailsResponse:
  latitude: float   # required
  longitude: float  # required

PlaceDetailsRequest:
  place_id: str = Field(..., min_length=1, max_length=200)
  session_token: Optional[str] = None
```

`app/routes/service_routes.py:318-334` exposes:

```text
POST /service/place-details
```

`app/services/map_providers/google_maps.py:945-1017` resolves place details, converts coordinates with `float()`, calls `validate_coordinates()`, and rounds to 7 decimals.

No independently verified backend defect was found. No validation was weakened. No backend file was modified for this fix.

---

## 3. Changed files

All implementation changes are in the canonical Flutter tree `C:\RUPAAY_WALA\rupaywala_mobile`.

### 3.1 `lib/core/models/json_utils.dart`

Added:

```dart
static double? dblOrNull(dynamic value)
```

It parses `num` or numeric strings, returns `null` for missing values, and returns `null` for non-finite values. The existing `J.dbl()` behavior was left unchanged for unrelated numeric fields.

### 3.2 `lib/core/models/service_models.dart`

- `PlaceSuggestion.latitude` and `.longitude` changed from `double` to `double?`.
- Autocomplete coordinates are parsed with `J.dblOrNull`, so missing values stay `null`.
- Added `hasCoordinates` to `PlaceSuggestion`.
- Added `PlaceDetails` model for `POST /service/place-details`, with nullable coordinate parsing through `J.dblOrNull`.
- Added `ResolvedPlace`:
  - holds non-null `double latitude` / `double longitude`;
  - factory `ResolvedPlace.fromAutocomplete(suggestion, details)` requires a place id and coordinates;
  - rejects missing latitude, missing longitude, non-finite values, out-of-range values, and the legacy zero-derived pair;
  - preserves the user-selected display text and address from the autocomplete suggestion, using place-details text only as a fallback;
  - exposes `hasValidCoordinates` for a final pre-request guard.
- Changed persisted `ServiceRequest.customerLatitude` / `.customerLongitude` parsing to `J.dblOrNull` so non-finite API values do not become valid-looking zeros. No type change: these fields were already nullable.

### 3.3 `lib/core/models/ops_models.dart`

Changed `FieldMemberJob.customerLatitude` / `.customerLongitude` parsing to `J.dblOrNull`. No type change: these fields were already nullable.

### 3.4 `lib/core/api/repositories/service_repository.dart`

Added:

```dart
Future<PlaceDetails> placeDetails(String placeId)
Future<ResolvedPlace> resolvePlace(PlaceSuggestion suggestion)
```

`placeDetails()` posts to the existing `/service/place-details` endpoint with `{'place_id': placeId}` and reuses `ApiClient`. `resolvePlace()` calls place-details and then validates through `ResolvedPlace.fromAutocomplete()`. No duplicate Google integration was added.

### 3.5 `lib/features/service/service_request_screen.dart`

- `_place` is now `ResolvedPlace?` instead of `PlaceSuggestion?`.
- Added `_pendingSuggestion`, `_resolvingPlace`, and `_placeError`.
- `_selectPlace()`:
  - ignores duplicate taps while resolution is in progress;
  - clears stale branch/quote state;
  - resolves the suggestion through `resolvePlace()`;
  - calls `_loadBranches()` only after successful resolution;
  - catches resolution failures and sets a meaningful location error.
- Added `_loadBranches(ResolvedPlace place)` with a final `hasValidCoordinates` guard before `nearestBranches()`.
- Quote creation and request submission now use the resolved non-null coordinates.
- UI:
  - shows `AppLoading(message: 'Confirming location...')` while resolving;
  - disables suggestion taps during resolution;
  - shows `InfoBanner(title: 'Location not confirmed', ...)` with a **Retry** action on failure;
  - keeps “Branches unavailable” scoped to the resolved-place block, so an unresolved location does not show that misleading message;
  - branch retry now calls `_loadBranches(_place!)`, not place selection again.
- Navigation and service-request flow are unchanged. Design 3 widgets and styling are reused; no redesign was performed.

### 3.6 `test/place_coordinate_resolution_test.dart`

New focused test file using `MockClient` and `ApiClient`. It covers all requested cases listed in section 5.

---

## 4. `J.dbl()` coordinate audit

| Location | Decision |
|---|---|
| `service_models.dart` `Branch.fromJson` latitude/longitude | Left unchanged. Backend schema guarantees non-null valid coordinates for branches; changing this would be unrelated scope. |
| `service_models.dart` `PlaceSuggestion.fromJson` latitude/longitude | Changed to nullable `J.dblOrNull`. This was the root cause. |
| `service_models.dart` `ServiceRequest.customerLatitude/Longitude` | Hardened to `J.dblOrNull`; already nullable, no type change. |
| `ops_models.dart` `FieldMemberJob.customerLatitude/Longitude` | Hardened to `J.dblOrNull`; already nullable, no type change. |
| Distance/amount/rate fields across models | Left unchanged; not coordinates and unrelated to this issue. |

---

## 5. Tests added

`flutter test test/place_coordinate_resolution_test.dart` — 10 tests:

1. autocomplete suggestion with null coordinates keeps them null;
2. non-finite coordinate string from autocomplete is rejected;
3. successful place-details resolution preserves selected name/address;
4. place-details HTTP failure surfaces `ApiException`;
5. missing latitude raises `FormatException`;
6. missing longitude raises `FormatException`;
7. non-finite coordinates (`NaN`, `Infinity`, `-Infinity`) raise `FormatException`;
8. out-of-range coordinates raise `FormatException`;
9. legacy zero-derived pair is rejected;
10. nearest-branches is called only after place-details succeeds, with validated coordinates.

Failure tests also assert `/service/nearest-branches` never appears in recorded request paths.

---

## 6. Test results

### Focused Flutter tests

```powershell
flutter test test/place_coordinate_resolution_test.dart
```

Result:

```text
10 passed
```

### Flutter analyze

```powershell
flutter analyze
```

Result:

```text
0 errors
62 pre-existing info-level deprecation notices
```

All notices are the existing `package:flutter/material.dart is deprecated` advisory across untouched files. No new warning or error was introduced by this fix.

Re-run with infos non-fatal:

```powershell
flutter analyze --no-fatal-infos
```

Result: success with the same 62 pre-existing info notices.

### Full Flutter suite

```powershell
flutter test
```

Result:

```text
38 passed
```

### Relevant backend Google tests

```powershell
python -m pytest `
  tests/test_google_places_stage4.py `
  tests/test_google_routes_stage3.py -v --disable-warnings
```

Result:

```text
98 passed in 4.10s
```

No live Google API call was made during test runs.

---

## 7. Safety and scope

Not modified:

- backend code, schemas, routes, provider implementations;
- database, migrations or data;
- `.env`, API keys or credentials;
- authentication or session code;
- unrelated map providers;
- unrelated numeric model fields;
- unrelated UI/redesign work.

No exact coordinates, customer details, API keys or request bodies were logged. No commit or push was performed.

Existing uncommitted backend changes from earlier, separate tasks remain in the working tree and were not altered by this fix.

---

## 8. Remaining blockers / limitations

1. **No live end-to-end Flutter run against the deployed backend.** Verification was via mocked HTTP tests; a manual device/emulator pass through the address search wizard is still advisable.
2. **No dedicated widget test for the retry banner.** UI state is implemented using the existing `InfoBanner`/`AppLoading` components, and failure behavior is covered at repository/model level. A widget-level test could be added later if desired.
3. **Autocomplete session token is not sent.** The backend accepts an optional `session_token`, and the current app did not previously generate one. This fix preserves that behavior and does not expand scope.
4. **Zero-pair rejection is conservative.** A genuine place exactly at the null island coordinate would be rejected; this is intentional because the zero pair was the legacy sentinel for missing autocomplete coordinates.

---

## 9. Conclusion

The confirmed null-to-zero coordinate bug is fixed. Flutter now treats autocomplete coordinates as optional, resolves the selected `place_id` through the existing `/service/place-details` endpoint, validates the result, and only then calls `/service/nearest-branches`. Loading, duplicate-tap prevention, meaningful failure messaging and retry are in place. All focused, full Flutter and relevant backend tests pass. No backend change, database change, credential change, redesign, commit or push was performed.
