# RUPAYWALA — UI Redesign Phase 1: Frontend Architecture Audit

**Date:** 23 November 2026
**Phase:** Phase 1 — inspection and planning only
**Client design reference:** Design 3 (client-approved) — **reference files not found in the repository; see Section 6**
**Status:** AUDIT COMPLETE — implementation deliberately not started

---

## 0. Scope, method and repository state

### 0.1 What was inspected

- Canonical Flutter project: `C:\RUPAAY_WALA\rupaywala_mobile` (**74 Dart files** under `lib/`).
- Backend read for integration mapping only: `C:\RUPAAY_WALA\rupaywala_backend\app\routes`, `app/main.py`, `app/utils/dependencies.py`, `app/models/user.py`.
- Flutter platform folders: `android/`, `ios/`, `web/`, `linux/`, `macos/`, `windows/`.
- Tests: `rupaywala_mobile/test/` (8 files, 22 tests).
- Existing audit/report Markdown, `.env.example`, `pubspec.yaml`, and the five root zip archives (entry-name scan only).

### 0.2 Strict-rule compliance

| Rule | Status |
|---|---|
| No source code modified | PASS — only this Markdown report was created |
| No backend API / DB / migration changes | PASS |
| No auth/authz changes | PASS — mapping only |
| No features removed | PASS |
| API integrations kept (no mocks) | PASS |
| Git main branch untouched | PASS — no checkout, commit or branch switch |
| No new Flutter project | PASS |

### 0.3 Branch and duplicate-source observations

- Current branch is **`master`**, not the requested `ui-redesign`. No branch operation was performed. Before implementation, confirm whether `ui-redesign` should be created from the current tree.
- Root repository is dirty: `rupaywala_backend/`, `rupaywala_mobile/`, and several zip archives are untracked. Git history is not a reliable baseline.
- `rupaywala_backend/rupaywala_mobile/` is a **stale duplicate**; `rupaywala_app/` (seen inside zip archives) is an older project name. All findings below use `C:\RUPAAY_WALA\rupaywala_mobile` as canonical.

---

## 1. Existing frontend architecture

### 1.1 Entry point and app lifecycle

`lib/main.dart`:

- `main()` → `WidgetsFlutterBinding.ensureInitialized()`, fixed system UI overlay, `runApp(const RupaywalaApp())`.
- `RupaywalaApp` creates one `Api` and one `SessionController`, injects them via `AppScope` in the `MaterialApp.builder`, and sets `home: const _SessionGate()`.
- `_SessionGate` is the **single role-routing point**:
  - `SessionStatus.restoring` → `_SplashScreen`
  - `SessionStatus.signedOut` → `PhoneInputScreen`
  - `SessionStatus.signedIn` → `RoleShell` keyed by role wire name
- `MaterialApp` uses `buildAppTheme()`, `debugShowCheckedModeBanner: false`. No named routes, no `onGenerateRoute`, no `GoRouter`.
- Text scale is deliberately **not clamped**; layouts must remain flexible (accessibility requirement already encoded in comments).

State/dependency infrastructure:

| File | Role |
|---|---|
| `core/state/app_scope.dart` | `InheritedWidget` providing `Api` + `SessionController`; `context.api` / `context.session` extensions. |
| `core/state/session_controller.dart` | `ChangeNotifier`; token restore via `GET /auth/me`, login/register/logout, username change, refresh, 401 handling. |
| `core/config/app_config.dart` | `API_BASE_URL` from `String.fromEnvironment`; dev loopback defaults (H-02 blocker, unchanged here). |
| `core/api/api.dart` | Factory creating one shared `TokenStore` and `ApiClient`, then 8 repositories. |
| `core/api/api_client.dart` | Single HTTP layer: bearer header, JSON encode/decode, timeouts, `ApiException`, `Retry-After`, 401 callback, `getBytes()` for documents, `multipart()` for proof upload. |
| `core/api/token_store.dart` | `flutter_secure_storage` JWT + cached role/name; in-memory fallback on failure. |
| `core/api/api_exception.dart` | User-safe error type consumed by `ErrorStateView` / banners. |
| `core/models/*.dart` | `auth_models.dart`, `customer_models.dart`, `service_models.dart`, `ops_models.dart`, `json_utils.dart` (defensive JSON parsing). |
| `core/utils/formatters.dart` | Shared money/date/distance formatting (`Fmt`). |

### 1.2 Navigation architecture

- **Signed-out:** imperative `Navigator.of(context).push(MaterialPageRoute(...))` chains between phone → OTP/password → registration/set-password/forgot-password.
- **Signed-in:** one persistent `Scaffold` in `RoleShell` with `IndexedStack` + custom `AppBottomNavBar`; tab pages are built lazily and re-keyed on revisit to avoid stale data.
- `ShellTab` enum + `RoleShellScope` give screens role-neutral tab navigation (`context.openShellTab(...)`), with a fallback push when no shell is present (tests/deep links).
- Detail screens (request detail, payment, subscription, admin configuration, notifications, account) are pushed routes above the shell.
- **`go_router` is declared in `pubspec.yaml` but not used anywhere in `lib/`** — routing is entirely imperative. This is a dependency-cleanup and deep-link consideration for the redesign, not a functional defect.

### 1.3 Role shells and navigation maps

| Role | Bottom tabs (in order) | Pages |
|---|---|---|
| `customer` | Home, Policies, **Request** (primary), Requests, Profile | `DashboardScreen`, `PolicyListScreen(embedded: true)`, `ServiceRequestScreen`, `MyRequestsScreen`, `CustomerProfileHubScreen` |
| `field_member` | Today, History, Notifications, Profile | `FieldMemberDashboard`, `FieldHistoryScreen`, `NotificationsScreen(isTab: true)`, `FieldProfileScreen` |
| `admin` | Overview, Requests, Team, Payments, More | `AdminDashboardScreen`, `AdminRequestsScreen`, `AdminFieldMembersScreen`, `AdminPaymentsScreen`, `AdminMoreScreen` |

Role values are `customer`, `field_member`, `admin` in both Flutter (`AppRole.wireName`) and backend (`UserRole`).

---

## 2. Screen inventory

All paths below are relative to `rupaywala_mobile/lib/`. "API" names refer to section 4 repositories.

### 2.1 Authentication screens

| Screen | File | Existing implementation | API dependencies | Shared widgets | Current tests |
|---|---|---|---|---|---|
| Phone entry / identity check | `features/auth/phone_input_screen.dart` (247) | Country-coded phone field, `checkUser` decides OTP vs password; links email, create-account, forgot-password. Shows `AppConfig.baseUrlHost`. | `auth.checkUser`, `auth.sendOtp` | `AuthScrollBody`, `AppButton`, `AppTextField`, `BrandMark` | `auth_controls_test.dart`, `app_login_flow_test.dart` |
| OTP verify (phone + email) | `features/auth/otp_screen.dart` (324) | 6-digit OTP, resend timers, routes to register/set-password or signs in. | `auth.sendOtp`, `auth.sendEmailOtp`, `auth.verifyOtp`, `auth.verifyEmailOtp`, `auth.emailLogin` | `AuthScrollBody`, state views | `app_login_flow_test.dart`, `auth_controls_test.dart` |
| Email entry | `features/auth/email_input_screen.dart` (190) | Email validation, dispatch OTP, links password login. | `auth.sendEmailOtp` | `AuthScrollBody`, `AppButton` | `auth_controls_test.dart` |
| Password login | `features/auth/password_login_screen.dart` (182) | Identifier + password, backend rejection handling. | `session.login` → `auth.login` | `AuthScrollBody`, `AppButton` | `auth_controls_test.dart`, `app_login_flow_test.dart` |
| Set password / email registration | `features/auth/set_password_screen.dart` (266) | Creates email account with password, signs in. | `auth.registerEmail` | `AuthScrollBody` | `auth_controls_test.dart`, `app_login_flow_test.dart` |
| Forgot password | `features/auth/forgot_password_screen.dart` (208) | Phone → OTP → new password. | `auth.sendForgotPasswordOtp`, `auth.resetPassword` | `AuthScrollBody` | `auth_controls_test.dart` |

### 2.2 Customer screens

| Screen | File (lines) | Existing implementation | API dependencies | Shared widgets | Current tests |
|---|---|---|---|---|---|
| Customer dashboard | `features/dashboard/dashboard_screen.dart` (857) | `GradientHeader`, 6 parallel `_attempt()` loads, quick actions, visit balance, subscription/policy/request/notification cards; opens shell tabs. | `customer.profile`, `customer.policies`, `subscriptions.currentSubscription`, `subscriptions.visitBalance`, `service.myRequests`, `notifications.unreadCount` | `GradientHeader`, `DashboardCard`, `StatusBadge`, `Skeleton`, `ErrorStateView`, `AppCard` | `app_login_flow_test.dart` (reachability) |
| Policy list | `features/policy/policy_list_screen.dart` (299) | Embedded (tab) and standalone list, add policy entry. | `customer.policies` | `AppScaffold`, `SectionHeader`, `EmptyState` | — |
| Add policy | `features/policy/add_policy_screen.dart` (556) | Long form with member details and validation. | `customer.addPolicy` | `AppTextField`, `AppButton`, `InfoBanner` | — |
| Service request wizard | `features/service/service_request_screen.dart` (1097) | Largest screen: service type, policy, location autosuggest, nearest branches, distance quote, fixed quote, request creation. | `service.serviceTypes`, `customer.policies`, `service.searchPlaces`, `service.nearestBranches`, `service.checkDistance`, `service.createFixedQuote`, `service.createRequest` | `AppTextField`, `AppCard`, `InfoBanner`, request components | — |
| My requests | `features/service/my_requests_screen.dart` (431) | Status-filtered list, empty/error states, opens detail or request tab. | `service.myRequests` | `RequestSummaryCard`, `StatusBadge`, `EmptyState` | — |
| Request detail | `features/service/request_detail_screen.dart` (337) | Timeline, summary, charge breakdown, assignment card, proof viewer, cancel and extra-charge payment. | `service.request`, `service.cancelRequest`, `payments.createRequestPayment` | `RequestTimeline`, `RequestSummaryCard`, `ChargeBreakdownCard`, `AssignmentCard`, `SecureDocumentImage` | — |
| Subscription plans / family | `features/subscription/subscription_screen.dart` (793) | Plan cards, current subscription, balance, history, family member add/remove, payment navigation. | `subscriptions.plans`, `currentSubscription`, `visitBalance`, `allSubscriptions`, `visitHistory`, `familyMembers`, `addFamilyMember`, `removeFamilyMember` | `AppCard`, `StatusBadge`, dialogs | `subscription_model_test.dart` (model-level) |
| Payment (UPI) | `features/payment/payment_screen.dart` (709) | QR display (`qr_flutter`), polling, UTR submission, UPI deep link, explicit `kIsWeb` branches. | `payments.createPlanPayment`, `createRequestPayment`, `status`, `submitUtr`; `service.submitRequestUtr` via request path | `AppPageHeader`, `InfoBanner`, `QrImageView` | `payment_screen_test.dart` |
| Payment history | `features/payment/payment_history_screen.dart` (296) | Payment list + summary, opens detail. | `payments.myPayments`, `subscriptions.paymentSummary` | `StatusBadge`, `AppCard` | — |
| Profile hub | `features/profile/customer_profile_hub_screen.dart` (533) | Profile/submission/balance summary, routes to edit, policies, requests, account, logout. | `customer.profile`, `subscriptions.currentSubscription`, `subscriptions.visitBalance` | `AppCard`, `StatusBadge`, `SectionHeader` | — |
| Profile edit | `features/profile/profile_screen.dart` (407) | Full customer form; `LayoutBuilder` narrow layout at <360px. | `customer.saveProfile` | `AppTextField`, `AppButton` | — |
| Account & security | `features/profile/account_profile_screen.dart` (278) | Username and password change. | `auth.changePassword`, `session.changeUsername` | `AppTextField`, `AppButton`, `showConfirmDialog` | `account_profile_screen_test.dart` |
| Notifications | `features/notifications/notifications_screen.dart` (376) | Feed, mark read/all, delete, deep-link to request/payment destinations; tab mode for field members. | `notifications.feed`, `markRead`, `markAllRead`, `delete` | `AppScaffold`, `EmptyState`, `StatusBadge` | — |

### 2.3 Field-member screens

| Screen | File (lines) | Existing implementation | API dependencies | Shared widgets | Current tests |
|---|---|---|---|---|---|
| Field dashboard | `features/field_member/field_member_dashboard.dart` (396) | Availability toggle, stats, current assignments via `FieldJobCard`. | `fieldMember.profile`, `stats`, `assignments`, `setAvailability` | `GradientHeader`, `FieldJobCard`, `Skeleton` | — |
| Today's jobs / complete | `features/field_member/field_task_detail_screen.dart` (545) | Start/complete transitions, mandatory completion notes, proof display; calls multipart repository. | `fieldMember.job`, `start`, `complete` | `RequestSummaryCard`, `SecureDocumentImage`, confirm dialogs | — |
| History | `features/field_member/field_history_screen.dart` (172) | Completed assignments + stats. | `fieldMember.assignments(statuses: ['completed'])`, `stats` | `FieldJobCard` | — |
| Profile | `features/field_member/field_profile_screen.dart` (376) | Profile, availability, account links, sign out. | `fieldMember.profile`, `setAvailability`, `session.logout` | `AppCard`, `AppAvatar`, `SectionHeader` | — |
| Job card widget | `features/field_member/field_job_card.dart` (157) | Shared list row used by dashboard and history. | — | `StatusBadge`, `AppCard` | — |
| **Unreferenced legacy** | `features/field_member/my_tasks_screen.dart` (208) | Declares `MyTasksScreen`; **no import/reference found in `lib/`**. Candidate for removal only after approval — do not delete in this phase. | `fieldMember.assignments`, `complete` | — | — |

### 2.4 Admin screens

| Screen | File (lines) | Existing implementation | API dependencies | Shared widgets | Current tests |
|---|---|---|---|---|---|
| Admin dashboard | `features/admin/admin_dashboard_screen.dart` (447) | Stats, shortcuts to requests/team/payments with shell-tab fallback. | `admin.dashboard` | `GradientHeader`, `DashboardCard`, `Skeleton` | — |
| Requests queue | `features/admin/admin_requests_screen.dart` (384) | Filterable list, assign action, opens detail. | `admin.requests`, `admin.assignFieldMember` | `RequestSummaryCard`, `StatusBadge` | — |
| Request detail / assignment | `features/admin/admin_request_detail_screen.dart` (429) | Assign/unassign/cancel with confirmation, proof viewer. | `admin.requests(limit: 500)`, `assignFieldMember`, `unassignFieldMember`, `cancelRequest` | `RequestTimeline`, `RequestSummaryCard`, `SecureDocumentImage` | — |
| Assign sheet | `features/admin/admin_assign_sheet.dart` (304) | Bottom sheet selecting approved/available field members. | `admin.fieldMembers` | `AppCard`, `AppAvatar`, `StatusBadge` | — |
| Field team | `features/admin/admin_field_members_screen.dart` (781) | Create, review/approve/reject, deactivate, availability; largest admin form. | `admin.fieldMembers`, `createFieldMember`, `reviewFieldMember`, `deactivateFieldMember`, `setFieldMemberAvailability` | `StatusBadge`, `AppTextField`, dialogs | `admin_field_members_screen_test.dart` |
| Payments review | `features/admin/admin_payments_screen.dart` (480) | Filter, summary, UTR verify actions. | `admin.payments`, `paymentSummary`, `verifyPayment` | `StatusBadge`, `AppCard` | — |
| Branches | `features/admin/admin_branches_screen.dart` (417) | Add/edit/deactivate branches. | `admin.branches`, `addBranch`, `updateBranch`, `deactivateBranch` | `AppCard`, dialogs | — |
| Distance rate | `features/admin/admin_distance_rate_screen.dart` (247) | Threshold/rate/tax/round-trip editor. | `admin.distanceRate`, `updateDistanceRate` | `AppTextField`, `AppButton` | `admin_distance_rate_screen_test.dart` |
| More | `features/admin/admin_more_screen.dart` (282) | Profile card, configuration links, notifications, account, sign out. Notes service-catalogue activation is not exposed by backend. | `session.session`, `session.logout` | `SectionHeader`, `AppCard`, `AppAvatar` | — |

### 2.5 Document upload / scanning — important gap

- There is **no dedicated upload screen and no scanner/document-picker screen** in `lib/`.
- `features/field_member/field_task_detail_screen.dart` calls `fieldMember.complete(proofPath: proofBytes: ...)`, and `FieldMemberRepository.complete()` uses `ApiClient.multipart()` for `/field-member/complete-request`, but no call site supplies a picked file and `pubspec.yaml` has **no `image_picker`/`file_picker`/scanner dependency**. The backend accepts an optional validated proof photo (`app/routes/field_member_routes.py:339-380`).
- Display side exists: `widgets/secure_document_image.dart` normalises `/documents/...`, `/uploads/...`, or legacy relative paths and fetches authenticated bytes via `ApiClient.getBytes()`. Used by customer, field and admin request detail screens.
- Backend document API: `GET /documents/{id}`, `GET /documents/{id}/content`, `DELETE /documents/{id}` — all require `get_current_user` (no role restriction; service-level access checks apply).
- **Design 3 planning implication:** if the approved design includes document capture/scanning, it is a new capability requiring dependency and API decisions — it is **not** a restyle of an existing screen. Do not assume it exists.

### 2.6 Shared widget library

`widgets/widgets.dart` is the single export barrel. Components:

| Widget | File | Purpose |
|---|---|---|
| `AppButton` (+ variants primary/secondary/ghost/success/danger, sizes) | `app_button.dart` | Button vocabulary; `AppButtonVariant` / `AppButtonSize` in tokens. |
| `AppTextField` / `AppInputField` | `app_text_field.dart` | Labelled inputs, OTP boxes, validation display. |
| `AppCard`, `AppSectionCard`, `DashboardCard` | `app_card.dart` | Card surface used across roles. |
| `AppBottomNavBar`, `AppNavItem` | `app_bottom_nav.dart` | Role bottom navigation; visible labels, badges, primary action, text-scale-aware height. |
| `AppScaffold`, `ConstrainedBody`, `ConstrainedBoxBody`, `AppPageHeader`, `AppBarIconButton`, `GradientHeader`, `HeaderText` | `app_scaffold.dart` | Page shell, width cap (720px), gradient dashboard header. |
| `AuthScrollBody` | `auth_layout.dart` | Keyboard/large-text-safe auth forms. |
| `RequestTimeline`, `RequestSummaryCard`, `ChargeBreakdownCard`, `AssignmentCard`, `InfoRow`, `IconTile` | `request_components.dart` | Cross-role request vocabulary. |
| `SectionHeader`, `InfoBanner` (+ tones), confirm dialog helpers | `section_header.dart` | Sectioning and messaging. |
| `EmptyStateView` / `EmptyState`, `ErrorStateView`, `LoadingView` / `AppLoading`, `ConnectionBanner`, `InfoBanner` | `state_views.dart` | Full set of async/empty/error states. |
| `Skeleton` variants | `skeleton.dart` | Loading placeholders including bottom-nav-aware spacing. |
| `SecureDocumentImage` | `secure_document_image.dart` | Authenticated proof image. |
| `StatusBadge` / `StatusChip`, `AppAvatar` | `status_badge.dart` | Status vocabulary. |
| `BrandMark` | `brand_mark.dart` | Brand logo/lockup used by splash and auth. |

---

## 3. Mobile and web architecture

### 3.1 Evidence

| Signal | Finding |
|---|---|
| Platform folders | `android`, `ios`, `web`, `linux`, `macos`, `windows` all present — a full Flutter multi-platform project. |
| `kIsWeb` usage | `core/config/app_config.dart:32` (emulator vs web fallback), `features/payment/payment_screen.dart:214,515,524` (UPI app deep link disabled in browser; QR-only guidance and different button label). These are deliberate web branches, not dead code. |
| `dart:io` usage | `app_config.dart` (`Platform.isAndroid`) and `api_client.dart` (`File`, `SocketException`, multipart). Guarded for web via `kIsWeb`. |
| Responsive support | `AppBreakpoints` (tablet 640, desktop 1024, max content width 720), `ConstrainedBody`, `AuthScrollBody` `LayoutBuilder`, `profile_screen.dart` narrow layout <360, `admin_assign_sheet.dart` height cap. No `NavigationRail`, `Drawer`, `PageView`, or master-detail desktop layout. |
| Navigation | Imperative `Navigator` + bottom bar everywhere; identical on mobile and web. No platform-specific navigation. |
| Secure storage | `TokenStore` uses `flutter_secure_storage`; on web it falls back to namespaced `localStorage` (documented in code). |
| Testing | 22 Flutter widget/unit tests run headless; archived zip files contain `.dart_tool/chrome-device/…`, showing the web target has previously been exercised in Chrome. |
| `build/web/` | Does not currently exist; no stale compiled bundle in the working tree. |
| `web/index.html` | Unmodified Flutter template: description "A new Flutter project", title `rupaywala_app`, `apple-mobile-web-app-title: rupaywala_app`, unexpanded `$FLUTTER_BASE_HREF`. `web/flutter_bootstrap.js` is the unexpanded template. |
| `go_router` | Declared, unused — no declarative/deep-link/web URL strategy implementation. |

### 3.2 Conclusion

**The current Flutter application is already used for both mobile and web**, not mobile-only: web-specific code paths exist, the web target is configured, and prior web builds are evidenced in archives. It is a single codebase with a mobile-shaped shell reused on web.

### 3.3 Mobile/web separation recommendation (for approval, not implemented)

1. **Retain the existing Flutter web target for Phase 2** of the redesign. A separate web project would duplicate tokens, models, 8 repositories, auth/session logic and API contracts with no architectural benefit at this stage.
2. **Evolve the shell responsively rather than forking it**: keep the bottom bar on compact widths and introduce a rail/sidebar + master-detail layout for ≥`AppBreakpoints.desktop` in admin and service-queue screens. This is a new layout layer, not a new project.
3. **Keep the `kIsWeb` payment branches** (UPI deep link cannot work in a browser) and reflect them in the Design 3 web states.
4. **Modernise web shell metadata** (`index.html` title/description/theme, base href) and decide URL strategy when `--dart-define=API_BASE_URL` is supplied (H-02 dependency).
5. **Re-evaluate a separate web frontend only if** a future requirement demands SEO, public marketing pages, non-Flutter web auth, or a materially different admin information architecture. Record that decision then, not now.
6. Remove or replace the unused `go_router` dependency either by adopting declarative routes for deep links, or by dropping it — do not leave it ambiguous after the redesign.

---

## 4. Backend integration protection — API dependency mapping

### 4.1 Common infrastructure (must not change)

- `app/main.py` registers: `auth`, `profile`, `policy`, `subscription`, `service`, `payment`, `admin`, `payment_admin`, `field_member`, `notification`, `document`.
- `app/utils/dependencies.py`: JWT decoded then **user reloaded from DB on every request**; suspended accounts → 403; token version (`tv`) checked; role guards `admin_required`, `customer_required`, `field_member_required`, and `get_approved_field_member` (approved **and** available).
- H-01 proxy gate (`app/utils/proxy.py`, `is_trusted_peer()`) and rate limits (5/60, 10/60, 20/60) must remain untouched by UI work.
- C-01 email OTP protection and C-02 Android INTERNET permission are fixed and must remain intact.

### 4.2 Repository → endpoint → role map

| Repository (Flutter) | Endpoints used | Backend auth dependency |
|---|---|---|
| `AuthRepository` | `POST /auth/check-user`, `/send-otp`, `/verify-otp`, `/send-email-otp`, `/verify-email-otp`, `/email-login`, `/register`, `/register/email`, `/login`, `/logout`, `/change-password`, `/forgot-password/send-otp`, `/forgot-password/reset`; `GET /auth/me`; `PUT /auth/username` | Public for issue/verify/login/register/forgot; `get_current_user` for `me`, `logout`, `change-password`, `username`. Rate-limited routes unchanged. |
| `CustomerRepository` | `GET /profile/me`, `PUT /profile/update`, `GET /policies/list`, `POST /policies/add`, `DELETE /policies/delete/{id}` | `customer_required` |
| `SubscriptionRepository` | `GET /subscriptions/plans`, `/my-subscription`, `/my-subscriptions`, `/visits/balance`, `/visits/history`, `/family-members`, `/payments/summary`; `POST /family-members`; `DELETE /family-members/{id}` | `customer_required` |
| `ServiceRepository` | `POST /service/geocode`, `/nearest-branches`, `/check-distance`, `/quote`, `/request`, `/request/{id}/cancel`, `/request/{id}/pay-extra-charge`, `/request/{id}/submit-extra-charge-utr`; `GET /service/service-types`, `/branches`, `/my-requests`, `/request/{id}` | `customer_required` (quote creation/verification logic stays server-side) |
| `PaymentRepository` | `POST /payments/create`, `/payments/submit`; `GET /payments/status/{txn}`, `/payments/my-payments` | `customer_required` for create/submit/list; `get_current_user` for status. Rate-limited create/submit. |
| `FieldMemberRepository` | `GET /field-member/my-assignments`, `/request/{id}`, `/my-stats`, `/my-profile`; `POST /start-request`, `/update-status`, `/complete-request` (multipart), `/availability`; plus `GET /service/request/{id}` snapshot | `get_approved_field_member` for all `/field-member/*`; `customer_required` for the `/service/request/{id}` snapshot. |
| `AdminRepository` | `GET /admin/dashboard`, `/requests`, `/field-members`, `/users`, `/branches`, `/distance-rate`, `/service-types`, `/payments/summary`, `/payments/list`, `/admin/payments/*`; `POST /assign-field-member`, `/unassign-field-member`, `/requests/{id}/cancel`, `/field-members`, `/field-members/{id}/review`, `/availability`, `/users/{id}/status`, `/users/{id}/role`, `/branches/add`, `/service-types/{id}/toggle`, `/plans`, `/maintenance/run`; `PUT /distance-rate`, `/branches/{id}`, `/payments/verify`; `DELETE /field-members/{id}`, `/branches/{id}` | `admin_required` (payment admin routes also `admin_required`) |
| `NotificationRepository` | `GET /notifications`, `/notifications/unread-count`; `PUT /notifications/{id}/read`, `/mark-all-read`; `DELETE /notifications/{id}` | `get_current_user` — available to all roles |
| Document display (via `ApiClient.getBytes`) | `GET /documents/{id}/content` (and metadata/delete routes exist) | `get_current_user`; access checked in `DocumentService` |

### 4.3 Backend capabilities not yet surfaced in the UI

Informational only — do **not** add these during a UI restyle without product approval:
`POST /service/place-details`, `GET /subscriptions/pricing-info`, `/subscriptions/entitlements`, `POST /subscriptions/subscribe`, `GET /admin/plans`, plan activate/deactivate/patch, `POST /admin/service-types`, `GET /admin/policies`, `/auth/google`, `/admin/payments/expire-pending`.

### 4.4 Protection rules for Phase 2

- Keep every repository method signature and request body/query shape unchanged; restyle widgets only.
- Keep `Api`, `ApiClient`, `TokenStore`, `SessionController`, and `AppScope` as the single integration seam; do not call `http` directly from screens.
- Preserve the customer → field-member → admin state transitions and server-side pricing/quote verification; never compute charges in the UI.
- Preserve role-based tab visibility in `RoleShell` and all server-side role checks; UI hiding is never an authorization control.
- No mock data, no fake payment success, no local role spoofing in tests or previews.

---

## 5. Design system assessment (current state)

The project already has a consolidated token system — the redesign should **replace token values/structure where Design 3 differs**, not bypass them with ad-hoc styling.

| Area | Current implementation | Notes for Design 3 mapping |
|---|---|---|
| Primary / secondary | `AppColors.primary #123B7A`, `primaryDark #0B2751`, `primarySoft #E8EFFA`; `secondary #10B981`, `secondaryDark #059669`, `secondarySoft #E7F7F1`; `onDarkAccent #6EE7B7`; gradient `#123B7A → #10B981` | Depth of navy/emerald established; compare token-for-token with Design 3. |
| Neutrals / surfaces | `background #F5F7FA`, `surface #FFF`, `surfaceMuted #F8FAFC`, `border #E3E8EF`, `divider #EDF1F6`; text `#101828 / #5A6779 / #98A2B3` | — |
| Semantic | success `#12805C`, warning `#B54708`, error `#B42318`, info `#175CD3` + soft variants; disabled `#E4E7EC` | Also encoded in `StatusStyle` with text + icon, never colour alone. |
| Typography | Bundled **Inter** (4 weights); `AppText` scale: display 34/28, screen title 24, section 18, card 16, body 15, caption 13, overline 11, metric 26/34. Web maps Roboto fallback to bundled Inter to avoid remote font fetch. | Needs direct comparison to Design 3 type ramp; keep bundle/no-external-font behaviour. |
| Spacing | 2/4/8/12/16/20/24/32 scale; screen padding `16,8,16,24`, card 16, field `16×14` | — |
| Radii | sm 8, md 12, lg 16, xl 20, pill 999 | — |
| Elevation | `AppElevation.card` (two soft shadows), `raised` | — |
| Cards | `AppCard` / `AppSectionCard` / `DashboardCard`; 16px padding, radius 12–16 | — |
| Buttons | `AppButton` with 5 variants, 3 sizes; 48px min touch target; theme-level Filled/Outlined/TextButton styles | Design 3 button vocabulary must be reconciled with existing variants. |
| Navigation | Bottom bar with persistent labels, primary raised action, badges, text-scale-aware height; `IndexedStack`; role-specific tabs | Design 3 navigation pattern (bottom vs rail/sidebar) must be confirmed before changing shell structure. |
| Responsive | Breakpoints 640/1024, 720px content cap, safe areas, scrollable auth, <360px profile layout | No desktop master-detail yet — needed for web admin. |
| Iconography | Material Symbols via `Icons.*`; `AppIcon` sizes 16/20/24/32; `serviceTypeIcon()` slug mapping; status icons in `StatusStyle` | If Design 3 specifies another icon family, introduce it as a token-level mapping, not scattered literals. |
| Motion | `kFastAnimation` 160ms, `kMediumAnimation` 260ms | — |
| Accessibility | Text scale not clamped; status never colour-only; semantics on nav; confirm dialogs; clipboard fallback in assignment card | Preserve as non-negotiable acceptance criteria. |

---

## 6. Design 3 reference availability — blocker for visual specification

Exhaustive checks performed:

- Filename glob across `C:\RUPAAY_WALA` for `design`, `mockup`, `figma`, `reference`, `ui` → only build artefacts, `requirements.txt`, and the Google Maps configuration guide.
- Content search for `Design 3`, `DESIGN 3`, `client-approved`, `approved design` → **no matches**.
- Image/PDF/Figma/Sketch file glob → only app icons, platform launcher assets, and `qr_output.png`.
- Entry-name scan of all five root zip archives → only legacy `rupaywala_app` project/build artefacts; no design reference.

**Conclusion:** the client-approved Design 3 reference is **not present in the workspace**. Therefore:

- No colours, type ramp, spacing, radii, component specs, or responsive behaviour have been inferred or invented.
- Section 5 documents only the **current** system so a future token-by-token diff can be made.
- Phase 2 visual implementation should start only after the reference (Figma link/file, exported specs, or approved screenshots) is supplied. The roadmap below uses neutral wording ("align to Design 3") rather than guessed visuals.

---

## 7. Screen-by-screen redesign roadmap

All items below are **planning only**. Each screen keeps its existing repository calls, request payloads, role checks and state transitions.

### 7.1 Mobile customer application

| # | Screen | Required UI improvements (Design 3 to be supplied) | API dependencies (unchanged) | Shared widgets to evolve | Testing requirements |
|---|---|---|---|---|---|
| 1 | Phone entry | Align auth layout, input and primary CTA to Design 3; keep delivery-failure messaging; remove/relocate raw host display if design requires (H-02 config still needed). | `auth.checkUser`, `sendOtp` | `AuthScrollBody`, `AppTextField`, `AppButton`, `BrandMark` | Update `auth_controls_test.dart` golden/widget assertions; keep invalid-phone and delivery-failure cases. |
| 2 | OTP verify | Redesign OTP cells, resend affordance and error states; preserve phone and email variants. | `auth.sendOtp`, `sendEmailOtp`, `verifyOtp`, `verifyEmailOtp`, `emailLogin` | `AuthScrollBody`, OTP field in `app_text_field.dart` | Extend `app_login_flow_test.dart` for both OTP paths. |
| 3 | Email entry / set password / forgot password | Common Design 3 auth form rhythm; preserve validation and retry unlock behaviour. | `auth.sendEmailOtp`, `registerEmail`, forgot endpoints | `AuthScrollBody`, `InfoBanner` | Extend `auth_controls_test.dart` cases already covering these. |
| 4 | Password login | Restyle only; keep identical error text semantics (no account enumeration). | `session.login` | `AuthScrollBody`, `AppButton` | Existing login-flow tests must stay green. |
| 5 | Customer dashboard | Rework `GradientHeader`, metric cards, quick actions and list density to Design 3; keep 6 parallel loads and independent failure isolation. | `customer.profile/policies`, `subscriptions.currentSubscription/visitBalance`, `service.myRequests`, `notifications.unreadCount` | `GradientHeader`, `DashboardCard`, `Skeleton`, `ErrorStateView` | New tests for partial-failure states and tab-open actions. |
| 6 | Policy list / add policy | Card and form redesign; keep embedded vs standalone variants; long-form keyboard behaviour. | `customer.policies`, `addPolicy` | `AppCard`, `SectionHeader`, `AppTextField` | Add form validation + embedded tab tests. |
| 7 | Service request wizard (largest) | Stepper/progress treatment per Design 3; location autosuggest, branch quotes and fixed quote review; preserve order and server-generated pricing. | 7 `service`/`customer` calls listed in 2.2 | `AppTextField`, `InfoBanner`, `AppCard` | Add widget tests with stubbed repository for each step; verify no charge computed client-side. |
| 8 | My requests / request detail | List density, timeline, charge breakdown, assignment card, proof viewer; preserve cancel confirmation and extra-charge flow. | `service.myRequests`, `request`, `cancelRequest`, `createRequestPayment` | `RequestTimeline`, `RequestSummaryCard`, `ChargeBreakdownCard`, `AssignmentCard`, `SecureDocumentImage` | Add status-matrix golden tests (all `RequestStage` values). |
| 9 | Subscription / plans / family | Plan comparison cards, balance, history, family management dialogs; keep entitlement flags from backend. | 8 `subscriptions` calls | `AppCard`, `StatusBadge`, dialogs | Extend `subscription_model_test.dart`; add family add/remove widget tests. |
| 10 | Payment screen | Redesign QR/UTR flow; keep polling, expiry, `kIsWeb` branches and exact UPI URL handling. | `payments.create*`, `status`, `submitUtr` | `QrImageView`, `InfoBanner`, `AppButton` | Keep `payment_screen_test.dart`; add expiry/retry and UTR validation tests. |
| 11 | Payment history | Table/card treatment per Design 3; keep summary. | `payments.myPayments`, `subscriptions.paymentSummary` | `StatusBadge`, `AppCard` | Add list/empty/error tests. |
| 12 | Profile hub / profile edit / account | Information hierarchy, avatar treatment, form layout incl. <360px case; preserve username/password flows. | `customer.*`, `subscriptions.*`, `auth.changePassword`, `session.changeUsername` | `AppAvatar`, `SectionHeader`, `AppTextField` | Keep `account_profile_screen_test.dart`; add narrow-width layout test. |
| 13 | Notifications | Design 3 feed, mark-read/delete affordances, deep links. | `notifications.*` | `EmptyState`, `StatusBadge` | Add tab-mode + deep-link tests. |

### 7.2 Mobile field-member application

| # | Screen | Required UI improvements | API dependencies | Shared widgets | Testing requirements |
|---|---|---|---|---|---|
| 1 | Field dashboard | Availability toggle, stats, job cards aligned to Design 3; large touch targets for field use. | `fieldMember.profile/stats/assignments/setAvailability` | `GradientHeader`, `FieldJobCard`, `Skeleton` | Tests for available/unavailable/approval-pending states. |
| 2 | Task detail / start / complete | Clear primary action states; mandatory completion notes; proof display. **If Design 3 includes photo capture, treat as new scoped capability** (see 2.5). | `fieldMember.job/start/complete` | `RequestSummaryCard`, `SecureDocumentImage`, confirm dialogs | Unit test transition guards (start only when assigned, complete only when in progress); multipart payload test if capture added. |
| 3 | History | Completed jobs list + stats redesign. | `fieldMember.assignments(completed)`, `stats` | `FieldJobCard` | Empty/error/loaded states. |
| 4 | Profile | Field profile, availability, account links, sign-out redesign. | `fieldMember.profile`, `setAvailability`, `session.logout` | `AppCard`, `AppAvatar` | Sign-out confirmation test. |
| 5 | Notifications tab | Reuse customer notification redesign with field-specific entry points. | `notifications.*` | As customer | Tab badge refresh test via `RoleShell`. |
| 6 | Legacy `MyTasksScreen` | **Do not delete during redesign**; confirm with product whether it is obsolete, then remove or migrate in a separate approved change. | Same as task detail | — | No new tests until decision. |

### 7.3 Mobile admin interface

| # | Screen | Required UI improvements | API dependencies | Shared widgets | Testing requirements |
|---|---|---|---|---|---|
| 1 | Admin dashboard | KPI hierarchy and shortcuts aligned to Design 3; shell-tab fallback preserved. | `admin.dashboard` | `GradientHeader`, `DashboardCard` | Shortcut navigation tests with/without shell. |
| 2 | Requests queue + detail | Dense operational table/card treatment, filter chips, assignment/unassign/cancel confirmations, proof viewer. | `admin.requests`, `assignFieldMember`, `unassignFieldMember`, `cancelRequest` | `RequestTimeline`, `RequestSummaryCard`, `SecureDocumentImage` | Filter + destructive-action confirmation tests. |
| 3 | Assign sheet | Design 3 bottom sheet / selector; show availability and approval status clearly. | `admin.fieldMembers` | `AppAvatar`, `StatusBadge` | Sheet selection/empty tests. |
| 4 | Field team | Member table, approval workflow, create form, availability toggles; longest admin form needs responsive care. | 5 `admin.fieldMembers*` calls | `AppTextField`, `StatusBadge`, dialogs | Keep `admin_field_members_screen_test.dart`; add approval-path tests. |
| 5 | Payments review | Verification queue, summary cards, UTR review actions. | `admin.payments`, `paymentSummary`, `verifyPayment` | `AppCard`, `StatusBadge` | Verify/reject action tests. |
| 6 | Branches | Configuration form/list redesign. | `admin.branches*` | `AppCard`, dialogs | Add/edit/deactivate tests. |
| 7 | Distance rate | Form redesign with validation and preview. | `admin.distanceRate`, `updateDistanceRate` | Keep `admin_distance_rate_screen_test.dart`; add invalid-input tests. |
| 8 | More / account | Settings-style grouping per Design 3; preserve documented limitation that service-type activation is not editable. | `session.session`, `session.logout` | `SectionHeader`, `AppCard` | Sign-out test. |

### 7.4 Web customer interface (existing Flutter web target)

| # | Screen | Required UI improvements | API dependencies | Shared widgets | Testing requirements |
|---|---|---|---|---|---|
| 1 | Web shell / `web/index.html` | Replace template metadata (title, description, apple title, theme colours), confirm base href/URL strategy; no API URL in source. | none | `BrandMark` | Web smoke test after build; inspect compiled output for stale dev strings (H-02). |
| 2 | Auth + dashboard | Reuse customer mobile components; widen to centred 720–1024px layout using `AppBreakpoints` rather than stretching. | Same as mobile customer 1–5 | `ConstrainedBody`, `GradientHeader` | Responsive widget tests at 390/768/1280 widths. |
| 3 | Service request + quote | Multi-column step layout on desktop; QR/location maps per Design 3 web behaviour. | Same as mobile customer 7 | `AppCard`, `InfoBanner` | Step tests at desktop widths. |
| 4 | Requests / detail / subscription / payments | Master-detail where width permits; retain all actions and polling. | Same as mobile customer 8–11 | `RequestTimeline`, `StatusBadge`, `QrImageView` | Desktop layout + interaction tests. |
| 5 | Payment (web-specific) | Keep QR-only guidance: browser cannot open UPI apps (`kIsWeb` branch). | Same as mobile payment | `QrImageView`, `InfoBanner` | Web-specific copy/branch test. |
| 6 | Profile / notifications | Reuse mobile components with wider form grids. | Same as mobile customer 12–13 | `AppTextField`, `AppCard` | Large-text and keyboard tests on web target. |

### 7.5 Web admin dashboard (existing Flutter web target)

| # | Screen | Required UI improvements | API dependencies | Shared widgets | Testing requirements |
|---|---|---|---|---|---|
| 1 | Admin dashboard | Replace bottom bar with sidebar/rail at `AppBreakpoints.desktop`; KPI cards and charts per Design 3. | `admin.dashboard` | `DashboardCard`, `AppCard` | Layout tests at desktop breakpoint; role guard unchanged. |
| 2 | Requests queue + detail | Two-pane list/detail, filters, assignment sheet, proof viewer; preserve all admin actions. | `admin.requests`, assignment/cancel endpoints | `RequestTimeline`, `SecureDocumentImage` | Pane-selection and action tests. |
| 3 | Field team / branches / distance rate | Wide data tables + editing panels; preserve approval and configuration semantics. | `admin.fieldMembers*`, `admin.branches*`, `admin.distanceRate` | `StatusBadge`, `AppTextField` | Table pagination/filter tests; keep existing admin widget tests. |
| 4 | Payments review | Wide verification table with summary strip. | `admin.payments*`, `admin.paymentSummary` | `AppCard`, `StatusBadge` | Verify/reject tests. |
| 5 | Account / notifications | Settings-style pages; sign-out. | `session.*`, `notifications.*` | `SectionHeader` | Sign-out and notification tests. |

---

## 8. Implementation sequence (proposed, after approval)

1. **Unblock inputs** — Design 3 reference files/specs; branch decision (`master` vs `ui-redesign`); H-02 production API/web origin values if production builds are in scope.
2. **Token layer** — translate Design 3 into `app_tokens.dart` / `app_theme.dart` / `status_style.dart` first; add token documentation and, if useful, a token-preview widget in tests only. No screen-level hardcoded colours.
3. **Primitive widgets** — `AppButton`, `AppTextField`, `AppCard`, `StatusBadge`, `AppAvatar`, `InfoBanner`, state views, skeletons, `AppPageHeader`.
4. **Shell & navigation** — `AppBottomNavBar`, `RoleShell`, responsive shell variant for web admin, `AppScaffold` width behaviour. Keep `ShellTab` role-neutral API intact.
5. **Cross-role shared components** — request timeline/summary/charge/assignment cards, doc viewer, notification rows.
6. **Customer mobile**: auth → dashboard → policies → service wizard → requests/detail → subscription → payment → profile/notifications.
7. **Field mobile**: dashboard → task detail → history → profile.
8. **Admin mobile**: dashboard → requests/detail/assign → payments → field team → configuration → more.
9. **Web customer**: shell metadata → responsive auth/dashboard → request/payment/subscription/profile.
10. **Web admin**: sidebar shell → queues/tables → configuration.
11. **Regression & cleanup** — full Flutter tests, analyze, backend tests, document any `go_router` decision and legacy `MyTasksScreen` decision. No API, auth or DB changes at any step.

---

## 9. Risks and dependencies

| Risk / dependency | Impact | Mitigation |
|---|---|---|
| **Design 3 reference missing** | No authoritative visual spec; any UI work would be guesswork. | Blocking input. Request Figma/exported specs before Phase 2. |
| **H-02 production endpoint unresolved** | No valid production API base URL or web origin; release/web builds blocked; no live connectivity can be claimed. | Keep development config unchanged; obtain real values before production builds (see H-02 report). |
| **Branch mismatch (`master` vs `ui-redesign`)** | Risk of working on wrong branch / touching main. | Confirm branch plan; create/switch only with approval; current audit made no branch changes. |
| **Dirty, untracked workspace and stale duplicate project** | Wrong-source edits; report confusion. | Canonical path is `C:\RUPAAY_WALA\rupaywala_mobile`; ignore `rupaywala_backend/rupaywala_mobile` and zip contents. |
| Large screens (1097-line service wizard, 793-line subscription, 781-line field-team) | High regression risk during restyle. | Change in small commits; keep repository calls and validators unchanged; add focused widget tests. |
| `kIsWeb` payment behaviour | Web UPI deep links cannot work. | Preserve branches; test web copy and QR fallback explicitly. |
| Text scaling / accessibility | Design 3 visuals may conflict with non-clamped text scale and status icon+text rule. | Treat as acceptance criteria; test with large text. |
| Proof upload/scan gap | A designed capture flow may not exist. | Confirm scope; do not invent endpoints; backend already stores validated proofs from `complete-request`. |
| Unused `go_router` and legacy `MyTasksScreen` | Dead code ambiguity. | Decide explicitly; remove only in an approved change. |
| Hidden role assumptions in UI | UI hiding is not authorization. | Keep backend guards (`admin_required`, `customer_required`, `get_approved_field_member`) and all server-side pricing/quote checks untouched. |
| Test coverage uneven (22 tests, mostly auth/payment/admin config) | Regressions in dashboard, service wizard, subscription, field flows may go unnoticed. | Add widget tests per roadmap before/with each screen restyle. |

---

## 10. Baseline and stop condition

- Flutter baseline (this audit, no code changes): **22 tests passed**; `flutter analyze` **0 errors / 0 warnings**, 58 pre-existing info-level deprecations.
- Backend baseline from H-02: **441 passed, 0 failed**.
- No UI changes were implemented, no API mocked, no branch switched, no production build generated.

**Stopping here as instructed.** Approval is required before any Phase 2 implementation, plus the Design 3 reference files/specs (and H-02 production values if production builds are part of Phase 2).
