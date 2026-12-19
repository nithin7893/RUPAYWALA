# RUPAYWALA — Post UI Redesign Release Readiness Audit

**Date:** 24 November 2026  
**Audit type:** Read-only source/evidence audit. No application code, tests, configuration, database, migration, `.env`, secret or production data was modified.  
**Canonical Flutter source:** `C:\RUPAAY_WALA\rupaywala_mobile`  
**Backend / reports:** `C:\RUPAAY_WALA\rupaywala_backend`  
**Branch observed:** `ui-redesign` at `C:\RUPAAY_WALA\rupaywala_backend`; no commit or push was made.  
**Deliverable created by this audit:** this report only.

---

## 1. Executive summary

The UI redesign is broadly implemented and the automated checks are green: **28 Flutter tests pass**, `flutter analyze --no-pub` reports **0 errors and 0 warnings** (62 pre-existing/info-level deprecations), and the **25 targeted C-01/H-01 backend security tests pass**. The approved five-colour Design 3 palette is consistently used; no fake data, fake charts, decorative buttons or unapproved colour literals were found in production UI code.

However, the implementation is **not release ready**:

1. **Critical — existing-email OTP login is broken.** The client verifies the OTP and then sends the same consumed code to `/auth/email-login`; the backend enforces single-use OTPs correctly, so the second call fails and the user is redirected to password login.
2. **High — H-02 remains blocked.** There is no approved production API domain, HTTPS configuration, web origin approval or deployment verification. Default builds still embed loopback HTTP URLs.
3. **High — field members can lock themselves out.** Setting availability to `false` causes the backend to reject even `/field-member/my-profile`, `/my-stats`, `/my-assignments` and `/availability`; the normal UI then cannot restore availability.
4. **High — the “all 39 rows Verified” claim is not supported by visual evidence.** No device/browser run, screenshot, golden test or DOCX image inspection exists. Many rows were only statically checked.
5. **High/Medium — desktop navigation has real defects.** The admin top-bar profile control opens Overview instead of the account/profile destination, and the unread badge is painted on every desktop sidebar item.

**Final recommendation: `BLOCKED`.**  
The build is not ready for production, and it should not be called staging-ready until the Critical and functional High findings are fixed and retested. H-02 independently blocks production.

---

## 2. Findings register

Severity definitions: **Critical** = breaks a core user flow or security contract; **High** = release blocker or materially misleading broken behaviour; **Medium** = functional/quality defect with workaround or limited exposure; **Low** = cleanup/latent issue; **Passed** = verified evidence supports the claim.

| ID | Severity | Area | Finding | Evidence | Impact / recommendation |
|---|---|---|---|---|---|
| AUD-001 | **Critical** | Auth / C-01 client compatibility | Existing-user email OTP login consumes the OTP twice. | `lib/features/auth/otp_screen.dart:133-155` calls `verifyEmailOtp(email, code)` and then `emailLogin(email: ..., otp: code)` with the same code. `backend/app/routes/auth_routes.py:217-252` consumes the code in `/verify-email-otp`; `backend/app/routes/auth_routes.py:255-292` consumes it again in `/email-login`; `backend/app/services/otp_service.py:251-309` filters unused OTPs and atomically sets `is_used = true`. `tests/test_c01_email_otp_security.py:161-171,205-215` confirms replay is rejected. | Existing verified email users cannot log in via OTP; the client falls back to password login at `otp_screen.dart:147-155`. Do not verify-and-reuse the code for `next == 'login'`; return an authenticated result from one verification step while preserving C-01 single-use semantics. Add a regression test for an existing email user. |
| AUD-002 | **High** | H-02 / production deployment | No real production API domain, HTTPS configuration or deployment verification exists. | `lib/core/config/app_config.dart:15-36` accepts any non-empty override and falls back to `http://10.0.2.2:8000` / `http://127.0.0.1:8000`. `RUPAYWALA_H02_PRODUCTION_API_HTTPS_FIX_REPORT.md:5-24,34-40` states `BLOCKED — production API domain not established`; no reverse-proxy/Docker/nginx deployment config found. `web/index.html` remains the unmodified Flutter template. | Production builds could embed development HTTP endpoints. Provide the approved HTTPS API domain, web origins, trusted hosts/proxies and deployment topology; then rebuild and inspect artifacts. Do not claim production readiness before this is done. |
| AUD-003 | **High** | Field-member availability | A field member can set `is_available=false` and then cannot recover through the app. | `lib/features/field_member/field_member_dashboard.dart:78-113` and `field_profile_screen.dart` allow toggling off. `backend/app/utils/dependencies.py:81-105` rejects non-operational members; `backend/app/models/field_member.py:49-54` defines operational as approved **and** available. `backend/app/routes/field_member_routes.py:162-182,406-415` gates both `/my-profile` and `/availability` on that dependency. | Read-only profile/stats/assignments and even the recovery toggle return 403 after toggling off. Admin can restore access. Gate only assignment acceptance/start/complete, or add a recovery route that does not require operational status. |
| AUD-004 | **High** | Evidence / visual verification | Inventory rows marked Verified are not supported by functional or visual evidence for all screens. | Reports admit DOCX images were not visually inspected (`RUPAYWALA_COMPLETE_UI_REDESIGN_PROGRESS_REPORT.md:12,242`). `test/` contains 28 mocked widget/model tests, no golden/screenshot/browser/device captures. Only one desktop shell test exists (`test/desktop_shell_test.dart:16-103`, customer only). | Design 3A/3B fidelity and per-screen responsive behaviour are unconfirmed. Perform phone/tablet/desktop visual QA for all 39 rows, add golden/screenshot evidence for critical screens, and add field/admin desktop shell tests. |
| AUD-005 | **High** | Desktop navigation | Admin desktop “Profile and account settings” control opens Overview, not profile/account. | `lib/features/shell/role_shell.dart:388` always calls `_openTab(ShellTab.profile)`. Admin tabs are `overview, requests, team, payments, more` at `role_shell.dart:246-252`; `_indexForTab` falls back to index `0` at `:254-255`. The control is labelled in `lib/widgets/responsive_shell.dart:319-321`. A real account route exists at `lib/features/admin/admin_more_screen.dart:133-139`. | Misleading broken control for admins on web. Route to the existing account destination or the More tab and add a desktop admin navigation test. |
| AUD-006 | **Medium** | Desktop navigation / badges | Unread count is shown on every desktop sidebar item, not only Notifications. | `lib/widgets/responsive_shell.dart:87-90` uses `notificationCount` as a fallback for every item with `badgeCount == 0`. `role_shell.dart:375` passes `_unread` to the sidebar; only the field-member Notifications item sets a badge (`:143-148`). Mobile uses the per-label map correctly (`lib/widgets/app_bottom_nav.dart:74`). | False unread affordances on Home/Policies/etc. Use the item-specific badge only, or pass a badge map to the desktop sidebar. |
| AUD-007 | **Medium** | Session / 401 handling | Global 401 callback fires for expected auth failures, and the session-expiry message is not rendered. | `lib/core/api/api_client.dart:201-205` calls `onUnauthorized` on every 401, including `/auth/login`. `session_controller.dart:170-176` clears tokens and sets “session expired”; `main.dart:89-95` routes to `PhoneInputScreen`, but `phone_input_screen.dart:28,141` never reads `session.error`. | Login failures can briefly trigger session-expiry state; genuine expiry notice is dropped. Scope the callback to authenticated requests and surface `session.error` on the signed-out screen. |
| AUD-008 | **Medium** | Forgot-password form | Reset entry rejects username/email identifiers although login accepts them. | `lib/features/auth/password_login_screen.dart:80-86` requires exactly 10 digits. `backend/app/routes/auth_routes.py` forgot-password flow is phone OTP based (`app/routes/auth_routes.py:163-174` per repository mapping). | Users who signed in with username/email cannot start reset from that screen. Either accept and resolve identifiers or explain the phone-only requirement in the login UI. |
| AUD-009 | **Medium** | Documents / multipart | Multipart helper adds JSON `Content-Type`, which can break the generated boundary if proof upload is enabled. | `lib/core/api/api_client.dart:28-31,134-159` adds `_headers()` (including `Content-Type: application/json`) to `http.MultipartRequest`. Backend expects `Form` data at `backend/app/routes/field_member_routes.py:339-345`. | Latent only: no proof picker exists and current completion passes no bytes (`field_task_detail_screen.dart:147-153`). For multipart, send only `Accept` and `Authorization`. |
| AUD-010 | **Medium** | Payments / idempotency | Extra-charge payments send a client idempotency key that the backend ignores. | `lib/core/api/repositories/payment_repository.dart:21-27` and `payment_screen.dart:116-124` send `idempotency_key`. `backend/app/routes/payment_routes.py:92-94` does not pass it; `backend/app/services/payment_service.py:196-207` derives `request:{request_id}` and dedupes at `:330-350`. | No demonstrated duplicate-intent bug because backend request-scoped dedupe exists, but the client contract is misleading. Align or remove the key. |
| AUD-011 | **Medium** | H-02 / backend CORS | Production config validation does not require HTTPS CORS origins. | `backend/app/config.py:356-397` requires CORS origins and trusted hosts but does not check `https://` scheme. `RUPAYWALA_H02_PRODUCTION_API_HTTPS_FIX_REPORT.md:74` records the same gap. | A production config with `http://` origins could pass validation. Reject non-HTTPS origins in production. |
| AUD-012 | **Medium** | Loading interactions | Many refresh buttons remain tappable during loading but perform no action. | `onPressed: _loading ? () {} : _load` appears in at least 15 screens, including `notifications_screen.dart:190`, `field_history_screen.dart:91`, `subscription_screen.dart:251`, `admin_field_members_screen.dart:295`, `admin_payments_screen.dart:218`, `admin_request_detail_screen.dart:242`, `admin_requests_screen.dart:153`, `customer_profile_hub_screen.dart:144`, `payment_history_screen.dart:82`, `request_detail_screen.dart:171`, `my_requests_screen.dart:117`, `policy_list_screen.dart:76`, `field_profile_screen.dart:124`, `field_task_detail_screen.dart:235`. `AppBarIconButton` requires a non-null callback (`app_scaffold.dart:157,174`). | Buttons look enabled and do nothing. Prefer a disabled visual state or an already-loading indicator with no tap target. |
| AUD-013 | **Medium** | Status identity consistency | Customer request detail uses a neutral status badge while field/admin detail use mapped status styling. | `lib/features/service/request_detail_screen.dart:317-320` uses `StatusBadge(label: request.statusLabel, dense: true)` without `StatusStyle.forStage`; `field_task_detail_screen.dart:360-374`, `field_job_card.dart:22,66-72`, `admin_request_detail_screen.dart:468-475` use the mapped style. | Same request stage reads differently by role. Apply the shared status mapping in the customer detail view. |
| AUD-014 | **Low** | Forgot-password layout | Reset form uses a non-scrolling `Column + Spacer` inside `SafeArea/ConstrainedBody`, unlike other auth screens' `AuthScrollBody`. | `lib/features/auth/forgot_password_screen.dart:126-203`. | Potential keyboard/large-text overflow on small phones; not observed in a device run. Use `AuthScrollBody`. |
| AUD-015 | **Low** | Distance-rate form | Validator is declared without a `Form` ancestor and never fires; copy overstates editable fields. | `lib/features/admin/admin_distance_rate_screen.dart:257-266` declares `validator`, but `_updateRateCard()` at `:225-278` manually validates at `:71-84`. `admin_more_screen.dart:88` mentions threshold/tax/round-trip, while `admin_distance_rate_screen.dart:96-101` only edits `rate_per_km`. | Manual validation still protects the request; misleading copy/dead code should be cleaned. |
| AUD-016 | **Low** | Add-policy dialog | A `TextEditingController` is created inside `build()` without disposal. | `lib/features/policy/add_policy_screen.dart:344-348`; family-member controllers are disposed at `:169-175`. | Minor leak while the category sheet is open. Create/dispose the controller in state. |
| AUD-017 | **Low** | Payment history | Dead `_totalsError` UI branch is always null. | `lib/features/payment/payment_history_screen.dart:24,50,119-124`; `Future.wait` failures set `_error` at `:53-59`. | No user-facing break; remove dead state or wire it to totals failures. |
| AUD-018 | **Low** | Legacy code | `MyTasksScreen` remains unreferenced and self-only. | `grep MyTasksScreen` found matches only inside `lib/features/field_member/my_tasks_screen.dart:7-208`. | Disclosed in inventory row 26; retained intentionally. Do not delete without approval. |
| AUD-019 | **Low** | Dead parameters | `expectedNext` (`otp_screen.dart:21,29-31`) and `isNewUser` (`set_password_screen.dart:20,29`) are passed but unused. | Call sites: `phone_input_screen.dart:117`, `email_input_screen.dart:73`, `otp_screen.dart:164`. | No functional impact; remove or implement deliberately. |
| AUD-020 | **Low** | Accessibility text scaling | Bottom nav clamps text scale to `0.9–2.2` and height to `62–86` (`app_bottom_nav.dart:51-52`), while `main.dart:60-63` comments that scale is respected as-is. | Labels are `maxLines: 1` with ellipsis (`app_bottom_nav.dart:196-198`). | Large accessibility text may truncate labels. Align documentation and behaviour; visually verify. |
| AUD-021 | **Low** | Design semantics | Approved semantic colours collapse into the same five hues: success/info/primary are Electric Blue, error is Indigo, warning is Purple. | `lib/core/theme/app_tokens.dart:45-53`; `status_style.dart` supplies text/icon meaning. | Meaning depends on icon/label rather than colour. This is a consequence of the approved palette, not a violation. |
| AUD-022 | **Passed** | Automated Flutter tests | Full Flutter suite passes. | Command `flutter test --no-pub`: **28 passed**. | Covers login flows, auth controls, account/password, payment QR, subscription models, admin field members, distance rate, desktop shell, responsive primitives and document display. |
| AUD-023 | **Passed** | Static analysis | No errors or warnings. | Command `flutter analyze --no-pub`: **62 issues found**, all info-level `package:flutter/material.dart` deprecations; filtered output contained no `error` or `warning` lines. | Exit code 1 is caused only by infos; no new static defect. |
| AUD-024 | **Passed** | C-01/H-01 backend tests | Targeted security suites pass. | `python -m pytest tests/test_c01_email_otp_security.py tests/test_h01_trusted_proxy_security.py -q`: **25 passed**. | Backend single-use OTP and trusted-proxy protections are intact. They do not cover the client double-verification in AUD-001. |
| AUD-025 | **Passed** | C-02 Android permission | `INTERNET` permission is present once in the all-variant manifest. | `android/app/src/main/AndroidManifest.xml:6`; debug/profile manifests contain no duplicate declaration. C-02 report records build/aapt verification (`RUPAYWALA_C02_ANDROID_RELEASE_PERMISSION_FIX_REPORT.md:77-97,120-159`). | Source-level protection intact. Live release connectivity was not tested and is still covered by H-02. |
| AUD-026 | **Passed** | Palette / Design 3 identity | Only approved colours and alpha derivations are used. | Literal `Color(0x...)` values occur only in `app_tokens.dart:13-17,34-39,55-56,155,160,168` and white-alpha header text in `app_scaffold.dart:299,325`. Raw `Colors.*` is limited to `Colors.white` and `Colors.transparent`. Shared gradients/cards/hero/auth components are used across screens. | No unapproved hex, semantic `Colors.red/green/...`, fake data, fake charts or demo buttons found. |
| AUD-027 | **Passed** | Navigation foundation | Role maps, `IndexedStack`, revision keys and imperative routing are intact. | `role_shell.dart:100-184` nav maps, `:231-256` tab/index maps, `:258-267` revision bump, `:318-331` `KeyedSubtree`/`IndexedStack`, `:343-396` mobile/desktop shells. `go_router` remains declared but unused. | Core navigation preserved; exceptions are AUD-005/AUD-006. |
| AUD-028 | **Passed** | Responsive primitives | Breakpoints, content caps and responsive widgets are implemented and width-tested. | `app_tokens.dart:177-204` (tablet 640, desktop 1024, cap 1280); `responsive_shell.dart:383-474` (`ResponsiveGrid`, `ResponsiveTwoPane` with 40% trailing cap and 320px primary floor); `test/responsive_layout_test.dart:14-55` at 390/768/1440px. | Generic primitives render without exceptions; per-screen visual verification still required (AUD-004). |
| AUD-029 | **Passed** | Document display | Authenticated document bytes and real retry are implemented. | `secure_document_image.dart:50-66,90-146`; `api_client.dart:105-132`; `responsive_layout_test.dart:57-97` verifies legacy path normalization, real error message and Retry. Backend `document_routes.py:21-32` requires auth and sets `no-store`/`nosniff`. | No document picker/scan exists, matching the prior disclosure. No real document transaction was performed in this audit. |
| AUD-030 | **Passed** | Payment safeguards | UPI/QR, polling, expiry, UTR and web guidance are preserved. | `payment_screen.dart:101-124` create intent, `:160-208` 5s polling, `:210-223` web UPI block, `:250-295` UTR submission, `:463-474` expired QR, `:519-535` web QR guidance; `payment_screen_test.dart:17-124`. | No real transaction was performed. Idempotency contract caveat is AUD-010. |
| AUD-031 | **Passed** | Real interactions | Drawer/dialog/action flows call real APIs and preserve confirmations. | Assign sheet `admin_assign_sheet.dart:13-25,48-70,131-145`; field start/complete `field_task_detail_screen.dart:71-176`; admin assign/unassign/cancel `admin_request_detail_screen.dart:94-230`; create/approve/reject/deactivate/availability `admin_field_members_screen.dart:81-272`; branch CRUD `admin_branches_screen.dart:45-155`. | No fake success states or decorative action buttons found. Refresh-only no-op caveat is AUD-012. |

---

## 3. Inventory verification (rows 1–39)

“Audit result” below reflects current source evidence. `P` = passed; `P*` = implemented with a listed low/medium caveat; `Gap` = finding requiring remediation. The full detail is in the findings register.

| # | Screen / state | Inventory says | Audit result | Finding IDs |
|---:|---|---|---|---|
| 1 | Splash / session restore | Verified | P | — |
| 2 | Phone entry / identity check | Verified | P | — |
| 3 | OTP verification | Verified | P* | AUD-019 |
| 4 | Email entry | Verified | P | — |
| 5 | Password login | Verified | Gap | AUD-001, AUD-007, AUD-008 |
| 6 | Set password / email registration | Verified | P* | AUD-019 |
| 7 | Forgot password | Verified | Gap | AUD-008, AUD-014 |
| 8 | Customer dashboard | Verified | P | — |
| 9 | Policy list | Verified | P* | AUD-004 (no dedicated test) |
| 10 | Add policy | Verified | P* | AUD-016 |
| 11 | Service request wizard | Verified | P | — |
| 12 | My requests | Verified | P* | AUD-004 (no dedicated test) |
| 13 | Request detail (customer) | Verified | Gap | AUD-012, AUD-013 |
| 14 | Subscription / plans / family | Verified | P* | model tests only; AUD-004 |
| 15 | Payment (UPI/QR) | Verified | P | AUD-010 caveat only |
| 16 | Payment history | Verified | P* | AUD-012, AUD-017 |
| 17 | Profile hub | Verified | P* | AUD-004 (no dedicated test) |
| 18 | Profile edit | Verified | P | — |
| 19 | Account & security | Verified | P | — |
| 20 | Notifications | Verified | Gap | AUD-006, AUD-012 |
| 21 | Field dashboard | Verified | P | — |
| 22 | Field task detail | Verified | P* | AUD-012 |
| 23 | Field history | Verified | P* | AUD-004 (no dedicated test) |
| 24 | Field profile | Verified | P* | AUD-012 |
| 25 | Field job card | Verified | P | — |
| 26 | Legacy `MyTasksScreen` | Verified (retained) | P* | AUD-018; unreferenced by design |
| 27 | Admin dashboard | Verified | P | — |
| 28 | Admin requests queue | Verified | P* | AUD-012 |
| 29 | Admin request detail | Verified | P* | AUD-012 |
| 30 | Assign member sheet | Verified | P | — |
| 31 | Field team | Verified | P | — |
| 32 | Admin payments | Verified | P* | AUD-012 |
| 33 | Branch management | Verified | P | — |
| 34 | Distance rate | Verified | P* | AUD-015 |
| 35 | Admin more / settings | Verified | P* | AUD-015 |
| 36 | Shell tab bar | Verified | Gap | AUD-005, AUD-006, AUD-020 |
| 37 | Session-expired / auth errors | Verified | Gap | AUD-007 |
| 38 | Loading / empty / error / skeleton | Verified | Gap | AUD-004, AUD-012 |
| 39 | Document display | Verified | P | — |

No row is unimplemented. The gaps are behavioural, evidentiary or deployment-related rather than missing screens.

---

## 4. Navigation verification

### Passed
- Customer tabs: `DashboardScreen`, `PolicyListScreen(embedded:true)`, `ServiceRequestScreen`, `MyRequestsScreen`, `CustomerProfileHubScreen` (`role_shell.dart:233-239,288-302`).
- Field tabs: dashboard, history, notifications, profile (`role_shell.dart:240-245`).
- Admin tabs: overview, requests, team, payments, more (`role_shell.dart:246-252`).
- `IndexedStack`, `KeyedSubtree` revision keys, mobile bottom bar and desktop rail/top bar are intact (`role_shell.dart:258-396`).
- Imperative `Navigator` pushes and push-fallback patterns remain; `go_router` is declared but unused.
- Real destinations exist for notifications, account/profile, payment, branches, distance rate, request detail and task detail.

### Gaps
- **AUD-005**: admin desktop profile control misroutes to Overview.
- **AUD-006**: unread badge leaks to all desktop sidebar items.
- Only customer desktop navigation is automatically tested (`desktop_shell_test.dart`); field and admin desktop shells are untested (AUD-004).

---

## 5. Mobile, tablet and desktop responsive verification

### Passed
- Breakpoints: tablet `>=640`, desktop `>=1024`, wide cap `1280` (`app_tokens.dart:177-204`).
- Mobile keeps the text-scale-aware `AppBottomNavBar`; desktop renders `DesktopSidebar` (248px) + `DesktopTopBar` (76px) (`responsive_shell.dart:32-39,255-266`).
- `ResponsiveGrid` and `ResponsiveTwoPane` are used across dashboards, queues, detail pages, profiles, payment/subscription flows and admin/field screens; two-pane logic caps the trailing panel and requires a 320px primary pane (`responsive_shell.dart:383-474`).
- Generic primitives render without exceptions at **390px, 768px and 1440px** (`responsive_layout_test.dart:14-55`).

### Gaps
- The width tests cover generic primitives only, not every redesigned screen.
- No real device, browser, emulator screenshot, golden file or manual visual inspection was performed.
- The approved DOCX images were not visually inspected; Design 3A/3B fidelity is therefore inferred from written specification and token usage (AUD-004).
- No explicit 1024px breakpoint-boundary test was found.

---

## 6. Broken buttons, forms, dialogs and incomplete interactions

- No fabricated/fake buttons, charts, success states or demo navigation were found (`design3_components.dart:93-95,166-176,257-271`; admin dashboard uses real `StatTile` values).
- Real API-backed confirmations exist for assignment, unassignment, cancellation, payment verification, field start/complete, branch CRUD and approval/rejection.
- **AUD-005** admin desktop profile control is effectively wrong.
- **AUD-012** 15 refresh controls are no-ops while loading.
- **AUD-015** distance-rate validator is dead; manual validation still protects the request.
- **AUD-008/AUD-014** forgot-password identifier restriction and non-scrolling layout.
- **AUD-016/AUD-017** controller leak and dead error branch.
- **AUD-009** latent multipart header defect; no current screen supplies proof bytes, so no picker/upload capability is claimed.

---

## 7. API integration and request/response compatibility

### Passed
Endpoint/body call sites were mapped from feature screens to `lib/core/api/repositories/` and checked against backend routes/schemas. No redesign-generated endpoint or request-body changes were found. Representative matches:

- Auth: `/auth/check-user`, `/auth/send-otp`, `/auth/send-email-otp`, `/auth/verify-otp`, `/auth/verify-email-otp`, `/auth/register`, `/auth/register/email`, `/auth/email-login`, `/auth/login`, `/auth/me`, `/auth/change-password`, `/auth/username`, forgot-password send/reset.
- Customer/service: `/profile/me`, `/profile/update`, `/policies/list`, `/policies/add`, `/service/service-types`, `/service/geocode`, `/service/nearest-branches`, `/service/check-distance`, `/service/quote`, `/service/request`, `/service/my-requests`.
- Field: `/field-member/my-assignments`, `/my-stats`, `/my-profile`, `/start-request`, `/update-status`, `/complete-request`, `/availability`.
- Admin: dashboard, requests, assign/unassign/cancel, field members CRUD/review/availability, payments list/summary/verify, branches, distance rate.
- Payments/subscriptions/notifications/documents: create/submit/status/my-payments, plans/subscription/visits/family, feed/count/read/delete, authenticated document bytes.

### Gaps
- **AUD-001** sequence-level incompatibility between client and C-01 backend OTP semantics.
- **AUD-003** backend field-member availability gating blocks normal UI recovery.
- **AUD-009** multipart header contract issue (latent).
- **AUD-010** client idempotency key not honoured for extra-charge payments.
- **AUD-011** production CORS HTTPS validation gap.

---

## 8. Authentication, authorization and session handling

### Passed
- Bearer tokens are attached from a secure/in-memory token store (`api_client.dart:37-46`).
- Session restore calls `/auth/me`, keeps tokens on network failure and clears them on non-network auth failure (`session_controller.dart:34-59`).
- Backend reloads the user each request and applies role gates (`backend/app/utils/dependencies.py:27-78`).
- Role-specific screens and shell tabs are separated; no cross-role route leak was found in source.

### Gaps
- **AUD-001** existing-email OTP login failure.
- **AUD-003** field-member self-lockout.
- **AUD-007** blanket 401 callback and dropped session-expiry message.
- No live token-expiry/refresh scenario was exercised against a real backend.

---

## 9. Document upload/viewing and payment workflow

### Documents
- **Passed:** authenticated display uses `getBytes`, preserves legacy path normalization and surfaces real errors/retry (`secure_document_image.dart:50-146`). Backend document content requires auth and sets `no-store`/`nosniff` (`document_routes.py:21-32`).
- **Passed/disclosed:** no document picker/scanner/photo upload exists; the audit did not add one. Proof viewing is display-only in customer, field and admin detail screens.
- **Medium latent issue:** AUD-009 multipart content-type.

### Payments
- **Passed:** QR is generated from the real UPI URL; 5-second polling, expiry banner, UTR submission, web QR-only guidance and new-QR flow are preserved (`payment_screen.dart:101-295,463-535`). Tests assert QR creation (`payment_screen_test.dart`).
- **Passed:** no real transaction, payment submission or admin verification was performed during this audit.
- **Medium caveat:** AUD-010 idempotency key ignored for extra-charge payments; backend request-scoped dedupe remains.

---

## 10. Design 3A / 3B consistency

- **Passed:** approved five-colour palette, alpha-derived neutrals, shared gradients, hero cards, membership cards, quick actions, responsive grids/two-pane and the desktop rail/top bar are used consistently. No unapproved hex or raw semantic colour literals were found.
- **Passed:** no decorative fake controls or hardcoded demo data found.
- **Medium:** AUD-013 customer status badge differs from field/admin status mapping.
- **Low:** AUD-021 semantic success/info/error colours collapse into similar hues; icons and labels carry meaning.
- **High:** AUD-004 no visual/golden evidence; written-spec compliance cannot be equated with pixel-level Design 3A/3B approval.

---

## 11. Screens marked Verified but not functionally or visually tested

The following inventory rows have implementation/static evidence but no dedicated functional widget/integration test and no visual evidence: **9, 12, 14 (model tests only), 17, 20, 21, 22, 23, 24, 27, 28, 29, 30, 32, 33, 34, 35, 37, 38**. Splash/login/dashboard/profile tabs are exercised by broader login-flow tests, but not visually. The only desktop shell test is customer-only at 1440px. No field-member or admin desktop shell interaction, admin top-bar profile control, badge-count rendering, or breakpoint-boundary layout is tested. See AUD-004 and AUD-005/AUD-006.

---

## 12. C-01, C-02 and H-01 verification

| Protection | Source/test evidence | Result |
|---|---|---|
| C-01 email OTP security | `backend/app/routes/auth_routes.py:217-252,255-292`; `backend/app/services/otp_service.py:251-309`; `tests/test_c01_email_otp_security.py`; pytest run: 25 total C-01/H-01 tests passed. Backend single-use, purpose, expiry, attempt limits and non-enumerating errors are intact. | **Backend Passed / Client Critical gap AUD-001** |
| C-02 Android INTERNET release permission | `android/app/src/main/AndroidManifest.xml:6`; build/aapt evidence in `RUPAYWALA_C02_ANDROID_RELEASE_PERMISSION_FIX_REPORT.md:77-97,120-159`. | **Passed** (source and prior build report; no new build performed) |
| H-01 trusted proxy | `backend/app/utils/proxy.py:73-131`; `backend/app/main.py:108-148`; `backend/app/utils/rate_limit.py:48-69`; `tests/test_h01_trusted_proxy_security.py`; pytest run passed. No backend security file was modified by the redesign. | **Passed** |

---

## 13. H-02 production deployment blocker (separate assessment)

H-02 is independently **BLOCKED**:

- No real production API domain is established in repository docs, `.env` files or approved config (`RUPAYWALA_H02_PRODUCTION_API_HTTPS_FIX_REPORT.md:5-24,98`).
- `app_config.dart:27-35` accepts any override and otherwise falls back to loopback HTTP; no fail-closed release validation.
- Production web origin/CORS values are not approved; backend production validation does not enforce HTTPS origins (AUD-011).
- No reverse proxy, Docker/compose, nginx, Procfile or deployment workflow was found.
- `web/index.html` remains the unmodified Flutter web template.
- No production build, DNS/TLS check or live connectivity test was performed.

**Production readiness cannot be claimed.** Supplied inputs required: approved HTTPS API base URL, approved web origins/hosts, proxy/trust topology, and deployment verification plan. Then rebuild and inspect compiled artifacts before any staging/production release.

---

## 14. Commands re-run during this audit

All commands were read-only with respect to application/config/data files.

| Command | Working directory | Result |
|---|---|---|
| `flutter analyze --no-pub 2>&1 \| Select-String -Pattern '^\s*(error\|warning)•\|issues found'` | `rupaywala_mobile` | `62 issues found.` No `error` or `warning` lines; only deprecation infos. |
| `flutter test --no-pub` | `rupaywala_mobile` | **28 passed** |
| `python -m pytest tests/test_c01_email_otp_security.py tests/test_h01_trusted_proxy_security.py -q` | `rupaywala_backend` | **25 passed** |

No live API calls, migrations, database operations, deployments, real payments, document uploads or production transactions were performed.

---

## 15. Final recommendation

**Recommendation: `BLOCKED`.**

Evidence summary:

- The functional UI redesign and approved palette are largely present, and automated analysis/tests are green (AUD-022–AUD-031).
- A Critical authentication defect prevents existing email users from completing OTP login (AUD-001).
- Field members can self-lockout (AUD-003), and admin desktop profile navigation is broken (AUD-005).
- The “all 39 Verified” claim lacks visual and per-screen functional evidence (AUD-004).
- H-02 independently blocks production with no approved HTTPS API domain or deployment verification (AUD-002, AUD-011, Section 13).

Exit criteria before reconsidering release:

1. Fix AUD-001 and add a regression test for **existing-user email OTP login**; re-run C-01 and Flutter suites.
2. Fix AUD-003 so field members can restore availability without admin intervention.
3. Fix AUD-005 and AUD-006; add field and admin desktop shell tests.
4. Resolve H-02: approved HTTPS domain, web origins, trusted proxy/hosts, deployment config, release build and artifact verification.
5. Perform documented phone/tablet/desktop visual QA for all 39 rows and attach evidence.
6. Address Medium findings AUD-007–AUD-013 before staging sign-off.

Until these are complete, this audit does **not** support `READY FOR STAGING` or `READY FOR PRODUCTION`.
