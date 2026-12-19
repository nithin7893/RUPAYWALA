# RUPAYWALA — UI Redesign Phase 2: Design System Definition and Customer Dashboard Planning

**Date:** 24 November 2026  
**Phase:** Phase 2 — design system definition and customer dashboard planning  
**Status:** REPORT COMPLETE — visual implementation deliberately not started  
**Client design reference:** Design 3 (client-approved) — **reference files were not found in the workspace; see Section 1 and Section 4**  
**Canonical Flutter source:** `C:\RUPAAY_WALA\rupaywala_mobile`  
**Report location:** `C:\RUPAAY_WALA\rupaywala_backend\RUPAYWALA_UI_REDESIGN_PHASE_2_DESIGN_SYSTEM_PLAN.md`

---

## 0. Scope and strict-rule compliance

This report performs Tasks A–H for Phase 2:

| Task | Covered in |
|---|---|
| A. Inspect approved Design 3 references | Section 1 and Section 4 |
| B. Extract actual visual specifications | Section 1 (confirmed set is empty) and Section 2 (current app only) |
| C. Map specifications to Flutter architecture | Section 3.2 |
| D. Identify reusable vs redesign-needed shared widgets | Section 3.3 |
| E. Customer Dashboard mobile / tablet / desktop-web plan | Section 3.4 |
| F. Existing dashboard functionality that must remain intact | Section 2.3 |
| G. Responsive breakpoints and adaptive navigation | Section 3.4 and Section 3.5 |
| H. Screen-by-screen implementation and regression checklist | Section 3.6 |

| Strict rule | Status |
|---|---|
| Do not modify application source code | **PASS** — only this Markdown report was created |
| Do not modify backend APIs, DB, migrations, auth/authz, or business logic | **PASS** — mapping/read-only inspection only |
| Do not delete or rename existing screens | **PASS** |
| Do not invent unsupported Design 3 specifications | **PASS** — no visual values are claimed as Design 3 |
| Preserve all existing functionality | **PASS** — preservation requirements are explicit in Sections 2.3 and 3.6 |
| Do not switch Git branches | **PASS** — no branch/checkout/commit operations performed |
| Stop after report | **PASS** — no implementation performed |

---

# 1. Confirmed Design 3 specifications

## 1.1 Inspection outcome

**No approved Design 3 reference file was found in the workspace.**

Checks performed during Phase 2:

- Filename/content searches across `C:\RUPAAY_WALA` for `Design 3`, `DESIGN 3`, `design`, `mockup`, `figma`, `reference`, `phase 2`, and related variants.
- Searches for Figma / Sketch / XD / PDF / SVG / image assets.
- Inspection of `C:\RUPAAY_WALA\rupaywala_app` — directory is empty.
- Entry-name scan of all five root zip archives — only legacy `rupaywala_app` / backend / build artefacts and library reference files; no Design 3 reference.
- The only textual matches for “Design 3” are references inside the Phase 1 audit report itself.

Phase 1 reached the same conclusion in `RUPAYWALA_UI_REDESIGN_PHASE_1_ARCHITECTURE_AUDIT.md`, Section 6.

## 1.2 Requested specification matrix

| Requested specification | Confirmed Design 3 value | Status |
|---|---|---|
| Color palette | None available | **Not confirmed** — no approved reference supplied |
| Typography / font family | None available | **Not confirmed** |
| Font sizes and weights | None available | **Not confirmed** |
| Spacing system | None available | **Not confirmed** |
| Border radii | None available | **Not confirmed** |
| Shadows / elevation | None available | **Not confirmed** |
| Button styles and states | None available | **Not confirmed** |
| Input styles and states | None available | **Not confirmed** |
| Cards and navigation styles | None available | **Not confirmed** |
| Icons and visual assets | None available | **Not confirmed** |
| Responsive breakpoints | None available | **Not confirmed** |
| Adaptive navigation pattern | None available | **Not confirmed** |

## 1.3 Consequence

- The **confirmed Design 3 specification set is empty**.
- No colour, type, spacing, radius, shadow, button, card, icon, breakpoint, or navigation value in this report is claimed to be Design 3.
- Section 2 documents **current application behavior only**.
- Section 3 documents **proposed implementation structure and decisions requiring approval**.
- Visual implementation must not begin until an authoritative Design 3 reference is supplied.

---

# 2. Existing application behavior

This section is evidence from the current Flutter code. It is **not** a Design 3 specification.

## 2.1 Repository and baseline state

### 2.1.1 Verified baseline

The Phase 2 brief baseline has been independently verified from PowerShell and is accepted as the repository baseline:

- Repository root: `C:/RUPAAY_WALA/rupaywala_backend`
- Latest commit: `38a3bb5 Initial stable baseline - RUPAYWALA application`
- Current branch: `ui-redesign`
- Local branches: `main`, `ui-redesign`
- Remote-tracking branches: `origin/main`, `origin/ui-redesign`
- Tag: `v1.0-working-baseline`
- Remote tracking: `ui-redesign` tracks `origin/ui-redesign` and is up to date

### 2.1.2 Verified Git state (corrected)

The authoritative Git state for this report is:

- **Repository root:** `C:/RUPAAY_WALA/rupaywala_backend`
- **Current branch:** `ui-redesign`
- **Latest commit:** `38a3bb5 Initial stable baseline - RUPAYWALA application`
- **Branches:** `main`, `ui-redesign`, `origin/main`, `origin/ui-redesign`
- **Tag:** `v1.0-working-baseline`
- **Remote tracking:** `ui-redesign` tracks `origin/ui-redesign` and is up to date
- **Git status:** no tracked modifications; only two untracked audit reports:
  - `RUPAYWALA_UI_REDESIGN_PHASE_1_ARCHITECTURE_AUDIT.md`
  - `RUPAYWALA_UI_REDESIGN_PHASE_2_DESIGN_SYSTEM_PLAN.md`

The Git baseline is verified and is not an implementation blocker. This corrected section supersedes any earlier contradictory statement in this report. No Git checkout, reset, clean, commit, or push operation was performed.

### 2.1.3 Source-of-truth

- **Canonical:** `C:\RUPAAY_WALA\rupaywala_mobile`
- **Stale duplicate:** `rupaywala_backend\rupaywala_mobile` — not used for this report
- **Empty:** `rupaywala_app`

## 2.2 Current design system inventory

### 2.2.1 Colour tokens — `lib/core/theme/app_tokens.dart`

| Group | Token | Current value |
|---|---|---|
| Brand | `primary` | `#123B7A` |
| Brand | `primaryDark` | `#0B2751` |
| Brand | `primarySoft` | `#E8EFFA` |
| Brand | `secondary` | `#10B981` |
| Brand | `secondaryDark` | `#059669` |
| Brand | `secondarySoft` | `#E7F7F1` |
| Brand | `onDarkAccent` | `#6EE7B7` |
| Neutral | `background` | `#F5F7FA` |
| Neutral | `surface` | `#FFFFFF` |
| Neutral | `surfaceMuted` | `#F8FAFC` |
| Neutral | `border` | `#E3E8EF` |
| Neutral | `divider` | `#EDF1F6` |
| Text | `textPrimary` | `#101828` |
| Text | `textSecondary` | `#5A6779` |
| Text | `textHint` | `#98A2B3` |
| Text | `textOnPrimary` | `#FFFFFF` |
| Semantic | `success` / `successSoft` | `#12805C` / `#E6F6F0` |
| Semantic | `warning` / `warningSoft` | `#B54708` / `#FDF3E7` |
| Semantic | `error` / `errorSoft` | `#B42318` / `#FDECEA` |
| Semantic | `info` / `infoSoft` | `#175CD3` / `#EBF2FD` |
| Semantic | `neutralSoft` | `#F1F4F8` |
| State | `disabled` | `#E4E7EC` |
| Gradient | `gradientStart` / `gradientEnd` | `#123B7A` / `#10B981` |

Current gradient usage is specific:

- `GradientHeader`: `gradientStart (#123B7A)` → `primaryDark (#0B2751)`
- Dashboard “Request a service” CTA: `primary (#123B7A)` → `primaryDark (#0B2751)`
- `BrandMark`: `secondary (#10B981)` → `secondaryDark (#059669)`

### 2.2.2 Typography — `lib/core/theme/app_theme.dart` and `app_scaffold.dart`

Font family: **Inter**, bundled locally in `assets/fonts/` at weights 400, 500, 600, 700. `pubspec.yaml` also maps the Roboto fallback family to the same bundled Inter files to avoid an external web font fetch.

| Style | Size | Weight | Line height / tracking |
|---|---:|---:|---|
| `displayLarge` | 34 | 700 | 1.15 / -0.8 |
| `displayMedium` | 28 | 700 | 1.2 / -0.6 |
| `screenTitle` | 24 | 700 | 1.25 / -0.4 |
| `sectionTitle` | 18 | 600 | 1.3 / -0.2 |
| `cardTitle` | 16 | 600 | 1.35 / -0.1 |
| `title` | 15 | 600 | 1.4 |
| `body` | 15 | 400 | 1.5 |
| `bodyMuted` | 15 | 400 | 1.5, secondary text |
| `caption` | 13 | 400 | 1.45, secondary text |
| `overline` | 11 | 600 | 1.3 / 0.8 |
| `label` | 14 | 500 | 1.4 |
| `button` | 15 | 600 | 1.2 / 0.1 |
| `buttonSmall` | 13 | 600 | 1.2 / 0.1 |
| `metric` | 26 | 700 | 1.1 / -0.5 |
| `metricLarge` | 34 | 700 | 1.1 / -0.8 |

Header-specific styles in `HeaderText`:

| Style | Size | Weight | Colour |
|---|---:|---:|---|
| `greeting` | 13 | 500 | white at 80% opacity |
| `name` | 21 | 700 | white |
| `metric` | 30 | 700 | white |
| `caption` | 12.5 | 400 | white at 70% opacity |

Additional current overrides:

- `AppPageHeader` title: 19 / 600
- `StatusBadge`: 12 / 600, dense 10.5 / 600
- App bar title: 18 / 600
- Nav labels: 11 / 500 or 700 when active

### 2.2.3 Spacing, radii, elevation, motion

| Category | Current values |
|---|---|
| Spacing scale | `2, 4, 8, 12, 16, 20, 24, 32` (`xxs…xxxl`) |
| Screen padding | `EdgeInsets.fromLTRB(16, 8, 16, 24)` |
| Card padding | `EdgeInsets.all(16)` |
| Field padding | horizontal `16`, vertical `14` |
| Radii | `sm 8`, `md 12`, `lg 16`, `xl 20`, `pill 999` |
| Card elevation | `#0A101828` blur 2 offset (0,1); `#0F101828` blur 12 offset (0,4) |
| Raised elevation | `#14101828` blur 20 offset (0,8) |
| Bottom nav shadow | `#0A101828` blur 12 offset (0,-2) |
| Motion | `kFastAnimation 160ms`, `kMediumAnimation 260ms` |
| Skeleton pulse | 1100ms reverse repeat |
| Shimmer | 1400ms repeating sweep |

### 2.2.4 Buttons, inputs, cards, navigation

| Area | Current implementation |
|---|---|
| Buttons | `AppButton` with variants `primary`, `secondary`, `ghost`, `success`, `danger`; sizes small 40, medium 48, large 54; radius 12; disabled fill `#E4E7EC`; loading spinner; semantic `button` + `enabled`; optional icon, trailing icon and count badge |
| Inputs | `AppTextField` wrapping `TextFormField`; filled white surface; `isDense`; border `#E3E8EF`, focus `#123B7A` at 1.6px, error `#B42318`; label 14/500, hint 14, floating label 13/600, error 12/500 |
| OTP | `OtpInput`: 6 boxes, 56px high, radius 12, digits-only, paste/autofill via transparent overlay, error border `#B42318` |
| Phone | `PhoneNumberField`: fixed `🇮🇳 +91` prefix, 10-digit digit-only input |
| Cards | `AppCard`: white surface, 1px `#E3E8EF` border, soft shadow, default radius 16, padding 16, ink tap only when `onTap` is provided |
| Dashboard cards | `DashboardCard` extends `AppSectionCard`; icon tile 40px default, title/subtitle, trailing chevron when tappable |
| Status | `StatusBadge`: colour + icon + text; never colour alone; dense and regular densities |
| Bottom nav | `AppBottomNavBar`: labels always visible; height 62–86 based on text scale; active state uses colour + filled icon + weight; raised primary tab; badges cap at `9+` |
| Shell | `RoleShell`: one `Scaffold`, `IndexedStack`, role-specific tabs, `KeyedSubtree` revision on revisit, unread badge refresh |
| Feedback | `EmptyStateView`, `ErrorStateView`, `LoadingView`, `ConnectionBanner`, `InfoBanner`, `Skeleton` variants |
| Dialogs/sheets | Radius 20 for dialogs and top-rounded bottom sheets; confirm dialog helper for destructive actions |

### 2.2.5 Icons and assets

| Area | Current implementation |
|---|---|
| Icon family | Material icons via `Icons.*` |
| Size tokens | `AppIcon.sm 16`, `md 20`, `lg 24`, `xl 32` |
| Service icons | `serviceTypeIcon()` maps backend slugs `assignment`, `description`, `search`, `support_agent`, default `handyman` |
| Status icons | Centralised in `StatusStyle` for request/payment/approval/subscription states |
| Dashboard icons | `badge_outlined`, `verified_rounded`, `info_outline_rounded`, `card_membership_outlined`, `verified_user_outlined`, `add_rounded`, `arrow_forward_rounded`, `receipt_long_outlined`, `shield_outlined`, `person_outline_rounded`, `local_shipping_outlined`, `sync_rounded`, `support_agent_outlined` |
| Brand asset | `BrandMark` is a generated gradient square with the letter “R”; no supplied logo file |
| Bundled assets | Only Inter font files and license under `assets/fonts/` |
| Image assets | No declared `assets/images/` or `assets/icons/` in `pubspec.yaml`; platform launcher icons and generated QR code exist |
| Document images | `SecureDocumentImage` fetches authenticated bytes from the document API; it does not use a local asset |

### 2.2.6 Responsive and web behavior

| Area | Current implementation |
|---|---|
| Breakpoints | `AppBreakpoints.tablet = 640`, `desktop = 1024`, `maxContentWidth = 720` |
| Width capping | `ConstrainedBody` / `ConstrainedBoxBody` cap most pages to 720px |
| Dashboard exception | `DashboardScreen` uses `Scaffold` + `CustomScrollView` directly and is **not** wrapped in `ConstrainedBody`; content can stretch on wide screens |
| Adaptive navigation | None — bottom bar is used on web and all widths; no `NavigationRail`, `Drawer`, or master-detail shell |
| Narrow layout | `ProfileScreen` has a `LayoutBuilder` narrow case below 360px; auth uses `LayoutBuilder` for keyboard/large-text safety |
| Web branches | `kIsWeb` in `AppConfig` (emulator vs web API host) and `PaymentScreen` (QR-only guidance; “Open UPI App (mobile only)” label) |
| Web metadata | `web/index.html` is still the Flutter template: title `rupaywala_app`, description “A new Flutter project.” |
| Routing | Imperative `Navigator`; `go_router` declared but unused |
| Text scaling | Deliberately not clamped; layouts must adapt to user text scale |
| Accessibility | Status never colour-only; nav has semantics; minimum touch target 48; nav height grows with text scale |

## 2.3 Customer dashboard functionality that must remain intact

Source: `lib/features/dashboard/dashboard_screen.dart` plus repositories in `lib/core/api/repositories/`.

### 2.3.1 Data loading

The dashboard performs **six parallel real API loads** using `_attempt()` + `Future.wait`:

| # | Repository call | Endpoint | Used for |
|---:|---|---|---|
| 1 | `api.customer.profile()` | `GET /profile/me` | Profile completion banner; profile editing input |
| 2 | `api.customer.policies()` | `GET /policies/list` | Policy count and latest policy section |
| 3 | `api.subscriptions.currentSubscription()` | `GET /subscriptions/my-subscription` | Membership state, plan name, expiry, visits |
| 4 | `api.subscriptions.visitBalance()` | `GET /subscriptions/visits/balance` | Remaining / total visits fallback and header chip |
| 5 | `api.service.myRequests()` | `GET /service/my-requests` | Active request, shortcut count, recent requests |
| 6 | `api.notifications.unreadCount()` | `GET /notifications/unread-count` | Notification bell badge |

Rules currently encoded:

- Each load fails independently via `_attempt<T>()`.
- A missing subscription is a normal state, not an error.
- `_fatalError` is set only when **profile, policies, requests, and subscription all fail**.
- A request-list failure with an empty list shows a local `InfoBanner` with retry.
- A failed unread-count load preserves the previous badge value.
- Pull-to-refresh calls `_load()` and then `session.refresh()`.
- No mock data is used.

### 2.3.2 Visible sections and interactions

| Section | Existing behavior that must be preserved |
|---|---|
| Header | Time-based greeting via `Fmt.greeting()`; display name from session with fallback `there`; gradient `GradientHeader`; notification bell opens `NotificationsScreen` and refreshes unread count afterward |
| Plan chip | Active plan: verified icon plus remaining visits from `VisitBalance.remainingVisits ?? CustomerSubscription.remainingVisits`; inactive: info icon and “No active plan”; action opens `SubscriptionScreen` (“Manage plan” / “View plans”) then reloads dashboard |
| Profile banner | Shown when session `profileCompleted == false` or loaded profile is incomplete; warning `InfoBanner`; “Complete profile” opens `ProfileScreen(existing: _profile)` then reloads |
| Membership card | No active membership: card with “View plans”. Active membership: plan name, valid-till date or expiring-soon warning, remaining/total visits, progress bar, “Plan details” action |
| Request CTA | Large gradient card opens the customer `Request` shell tab via `context.openShellTab(ShellTab.request)` |
| Shortcuts | Three cards: Requests with total count → `ShellTab.requests`; Policies with saved count → `ShellTab.policies`; Profile → `ShellTab.profile` |
| Active request | Picks the first request where `isActive`, `isAwaitingPayment`, or `isOpen && !isCompleted && !isCancelled`; shows type, reference, status badge, optional “Assigned to”, and opens `RequestDetailScreen`; detail pop reloads dashboard |
| Policies | Shows the first policy title, provider · policy number, count, and “View all” → policies tab; card tap also opens policies tab |
| Recent requests | Up to three non-active requests; each shows type, `reference · relative time`, dense status badge, and opens `RequestDetailScreen`; “See all” → requests tab |
| Loading | `_HomeLoading` skeleton: greeting/name blocks plus three `ListCardSkeleton` cards |
| Fatal error | `ErrorStateView(title: 'Home could not load', ...)` with retry |
| Request error | Local error banner titled “Requests unavailable” with retry when request load fails and list is empty |
| Navigation fallback | `context.openShellTab()` returns `false` when no shell exists; screens still work standalone in tests/deep links |
| Bottom nav | Customer tabs remain Home, Policies, Request (primary), Requests, Profile |

### 2.3.3 Existing customer data contract

- `CustomerProfile`: profile fields and `profileCompleted`.
- `Policy`: policy type/provider/number, validity, active/valid flags; `title` falls back to provider name.
- `CustomerSubscription`: plan name, status, visits, start/end dates, `isExpiringSoon` when active and `daysRemaining <= 7`.
- `VisitBalance`: `hasActiveSubscription`, totals, `canRequestService`, `reason`.
- `ServiceRequest`: reference, type, status label, `stage`, assignment, payment, timestamps; `isActive`, `isAwaitingPayment`, `isOpen`, `isCompleted`, `isCancelled`.

## 2.4 Baseline quality evidence

From Phase 1, with no code changed since:

- Flutter tests: **22 passed**
- `flutter analyze`: **0 errors / 0 warnings**, 58 pre-existing info-level deprecations
- Backend suite: **441 passed**

Phase 2 did not re-run suites because no application code was changed. These are carried forward as the regression baseline.

---

# 3. Proposed implementation decisions requiring approval

Everything in this section is a **proposal**. It must not be implemented until the Design 3 reference and the decisions below are approved.

## 3.1 Gating decision

**Do not start visual implementation until:**

1. An authoritative Design 3 reference is supplied.
2. The responsive/navigation decisions in Section 3.5 are approved.
3. The production API/web origin question is resolved if production web builds are in scope.

The Git baseline is verified (`ui-redesign`, `38a3bb5`, tag `v1.0-working-baseline`) and is no longer a gating item. Design 3 reference files remain a blocking requirement for visual implementation.

## 3.2 Spec-to-Flutter architecture mapping

This mapping defines **where approved values would go**. It does not define the values themselves.

| Design category | Flutter seam | Proposed mapping rule |
|---|---|---|
| Colour palette | `lib/core/theme/app_tokens.dart` (`AppColors`), `app_theme.dart` (`ColorScheme`, component themes), `status_style.dart` | Replace token values only after reference is supplied; screens must not hardcode Design 3 colours |
| Typography | `AppText`, `buildAppTheme().textTheme`, `HeaderText`, component text styles | Replace the type ramp centrally; preserve bundled font/no-external-fetch behavior unless approved otherwise |
| Font sizes / weights | `AppText`, `AppPageHeader`, `StatusBadge`, `HeaderText` | Keep a single named scale; avoid one-off `fontSize` overrides in screens except documented density exceptions |
| Spacing | `AppSpacing`, `AppSpacing.screen/card/field`, component paddings | Adopt approved spacing scale; update dashboard paddings via tokens |
| Radii | `AppRadius`, `AppCard.radius`, button/input/dialog/sheet shapes | Adopt approved radius names; keep pill status/chip semantics unless Design 3 differs |
| Shadows | `AppElevation`, `AppBottomNavBar` decoration, `BrandMark` | Introduce named elevation levels; avoid raw `BoxShadow` literals in feature screens |
| Buttons | `AppButton`, `FilledButtonThemeData`, `OutlinedButtonThemeData`, `TextButtonThemeData` | Reconcile existing five variants with Design 3 variants and all states (enabled, disabled, loading, hover/focus/pressed where applicable) |
| Inputs | `AppTextField`, `OtpInput`, `PhoneNumberField`, `InputDecorationTheme` | Reconcile labels, hints, helper/error text, focus, disabled, filled, and OTP states centrally |
| Cards | `AppCard`, `AppSectionCard`, `DashboardCard`, `IconTile`, `StatTile`, `ProgressMeter` | Restyle token-driven surfaces; preserve tap/null-tap and semantics behavior |
| Navigation | `AppBottomNavBar`, `RoleShell`, `ShellTab`, `RoleShellScope` | Keep `ShellTab` API stable; any rail/sidebar is an additional adaptive shell, not a replacement of routing logic |
| Status/chips | `StatusStyle`, `StatusBadge`, `MetaPill`, `FilterChipRow` | Preserve icon + text + colour rule; replace palette only from approved spec |
| Icons/assets | `Icons.*`, `serviceTypeIcon()`, `StatusStyle`, `pubspec.yaml`, `assets/`, `web/` | Introduce a central icon mapping if Design 3 uses another family; add real asset files only when supplied |
| Loading/empty/error | `Skeleton`, `EmptyStateView`, `ErrorStateView`, `InfoBanner`, `ConnectionBanner` | Restyle but keep retry/action affordances and async semantics |
| Responsive | `AppBreakpoints`, `ConstrainedBody`, `RoleShell`, `DashboardScreen` | Replace or extend breakpoints only after approval; dashboard width cap must be an explicit decision |
| Web | `web/index.html`, `kIsWeb` branches, `AppConfig` | Update metadata/URL strategy only with production values; keep QR-only UPI guidance on web |

## 3.3 Shared widget classification

### 3.3.1 Reuse unchanged — behavior and integration layer

These should keep their current contracts. Visual styling around them may change, but their logic should not.

| Component / layer | Reason |
|---|---|
| `AppScope`, `context.api`, `context.session` | Single dependency injection seam |
| `Api`, `ApiClient`, `TokenStore`, `SessionController` | Auth, token refresh, 401 handling, HTTP concerns |
| All eight repositories | Must keep request shapes and endpoints unchanged |
| Models and `Fmt` formatters | Parsing/formatting behavior is business-adjacent and must remain stable |
| `SessionStatus` gate in `main.dart` | Single role-routing point; preserve splash → auth → shell behavior |
| `ShellTab`, `RoleShellScope`, `openShellTab()` | Role-neutral navigation API used by many screens |
| Dashboard `_attempt()` / `Future.wait` load strategy | Independent failure isolation is existing product behavior |
| `KeyedSubtree` tab revisions in `RoleShell` | Prevents stale data on tab revisit |
| `SecureDocumentImage` authentication flow | Do not replace with public URLs |
| `ErrorStateView`, `EmptyStateView` retry/action contracts | Preserve user recovery paths |
| `kIsWeb` payment branches | Required because browsers cannot open UPI apps |

### 3.3.2 Reuse structurally, restyle after Design 3 approval

| Widget / group | Classification | Notes |
|---|---|---|
| `AppColors`, `AppText`, `AppSpacing`, `AppRadius`, `AppElevation` | Reuse as token layer; replace values | Primary place for Design 3 translation |
| `AppButton` | Reuse vocabulary; restyle states | Existing five variants may need mapping/renaming, but keep one button component |
| `AppTextField`, `PhoneNumberField`, `OtpInput` | Reuse structure; restyle states | Preserve validation, paste/autofill, digit filtering |
| `AppCard`, `AppSectionCard`, `DashboardCard`, `IconTile`, `AppAvatar` | Reuse surface primitives | Restyle border/shadow/radius/padding; keep optional tap behavior |
| `StatusBadge`, `StatusStyle`, `MetaPill` | Reuse status system | Preserve colour + icon + label; do not reduce to colour only |
| `SectionHeader`, `InfoRow`, `StatTile`, `ProgressMeter`, `FilterChipRow` | Reuse layout vocabulary | Reconcile with approved component specs |
| `InfoBanner`, `ErrorStateView`, `EmptyStateView`, `Skeleton` variants | Reuse async/feedback vocabulary | Restyle tones and shapes; keep retry/action behavior |
| `AppPageHeader`, `AppBarIconButton`, `GradientHeader`, `HeaderText` | Reuse shell/header components | Dashboard header visual treatment is a key Design 3 decision |
| `AppBottomNavBar`, `AppNavItem` | Reuse for compact widths | Desktop rail/sidebar would be additional, not an ad-hoc replacement |
| `BrandMark` | Reuse as generated placeholder or replace when assets supplied | No Design 3 logo asset currently exists |
| `AuthScrollBody`, `ConstrainedBody`, `ConstrainedBoxBody` | Reuse width/keyboard safety | Dashboard currently bypasses `ConstrainedBody`; changing that needs approval |
| `shimmer`, `SkeletonBox` | Reuse loading primitives | Restyle motion/duration only from approved spec |

### 3.3.3 Redesign or new capability only if Design 3 requires it

| Candidate | Why it is not automatically in scope |
|---|---|
| Responsive `NavigationRail` / sidebar shell | No Design 3 reference; no existing desktop navigation |
| Dashboard grid / master-detail layout | No approved layout or breakpoint spec |
| New dashboard metric tiles, charts, tabs or carousels | Not present in current dashboard; would change information architecture |
| Document capture / scanner / picker | No existing screen or dependency; backend accepts optional proof but upload call site is unused |
| Declarative routing via `go_router` | Dependency exists but is unused; migration is architectural, not visual |
| Replacement brand image / illustration set | No approved assets supplied |
| Separate web frontend | Phase 1 recommended retaining the existing Flutter web target |

## 3.4 Customer Dashboard layout plan

### 3.4.1 Non-negotiable behavior across all breakpoints

Every proposed layout must preserve Section 2.3:

- six parallel real API loads;
- independent section failures and fatal-error rule;
- pull-to-refresh plus `session.refresh()`;
- notification badge and deep navigation;
- profile completion banner and profile edit return/reload;
- membership / plan actions and expiring-soon wording;
- active request selection logic and detail navigation;
- policy and recent-request navigation;
- all existing shell-tab actions;
- web UPI/QR behavior unchanged.

### 3.4.2 Mobile layout — compact width

**Status:** retain current single-column structure; restyle only after Design 3 approval.

Proposed structure:

1. Safe-area gradient header: greeting, name, visits chip, notification bell.
2. Profile completion banner when required.
3. Membership card.
4. Primary “Request a service” CTA.
5. Shortcut row: Requests / Policies / Profile.
6. In-progress request card when present.
7. Policies card when present.
8. Recent requests list, maximum three.
9. Bottom navigation bar with primary `Request` action.

Mobile acceptance notes:

- Keep the current vertical order unless Design 3 explicitly approves a different hierarchy.
- Keep all cards tappable only when they navigate.
- Keep skeletons shaped close to final cards to avoid layout jumps.
- Keep labels visible in bottom navigation; no icon-only tabs.
- Test at narrow width, large text scale, and with long plan/policy/request names.

### 3.4.3 Tablet layout

**Status:** proposed — no Design 3 layout supplied. Uses the existing `640` breakpoint token, but that token is not Design 3-confirmed.

Proposed adaptation:

- Keep the header full-width with the same information.
- Convert the content area below the header into two columns:
  - left: membership card and request CTA;
  - right: shortcut row plus active request card;
  - policies and recent requests remain full-width or paired depending on approved density.
- Keep bottom navigation at tablet width unless a Design 3-approved rail is supplied.
- Preserve all taps, reloads, and failure states unchanged.

Tablet acceptance notes:

- No information may be removed to fit two columns.
- Cards must not truncate critical status or action text without an affordance.
- At large text scale, columns should collapse toward the mobile layout rather than clip.

### 3.4.4 Desktop / web layout

**Status:** proposed — no Design 3 layout or navigation pattern supplied. Uses the existing `1024` breakpoint token, but that token is not Design 3-confirmed.

Proposed adaptation:

- Keep the dashboard header full-width, with content aligned to an approved centred container.
- Replace the current uncapped dashboard width with an explicit maximum width; the current app-wide `720px` cap is likely too narrow for desktop dashboard content, but the replacement value requires approval.
- Use a wider multi-column dashboard grid:
  - membership / visit summary;
  - primary request CTA;
  - shortcuts;
  - active request;
  - policies;
  - recent requests.
- If approved, introduce a persistent navigation rail or sidebar at desktop width while retaining the same `ShellTab` destinations and role visibility.
- If approved, use master-detail behavior for requests: list/selection on one side and request detail on the other. This must preserve the current pushed `RequestDetailScreen` behavior as a fallback.
- Keep `kIsWeb` payment guidance unchanged: browser users scan the QR with a phone; the UPI deep-link button is labelled “Open UPI App (mobile only)”.
- Keep role-based visibility from the backend/session; UI layout is never an authorization layer.

Desktop/web acceptance notes:

- Do not generate a separate web project; Phase 1 recommended evolving the existing Flutter web target.
- Do not change API base URL behavior until H-02 values are supplied.
- `web/index.html` metadata may be modernised only as a separate approved task.
- Test at 390 / 768 / 1280 logical widths and with browser text scaling.

## 3.5 Responsive and adaptive-navigation decision register

| Item | Current value | Proposed action | Status |
|---|---|---|---|
| Tablet breakpoint | `640` (`AppBreakpoints.tablet`) | Reuse as adaptive trigger | **Requires approval** — not Design 3-confirmed |
| Desktop breakpoint | `1024` (`AppBreakpoints.desktop`) | Reuse as adaptive trigger | **Requires approval** — not Design 3-confirmed |
| Content width cap | `720` for most pages; dashboard not capped | Define dashboard-specific or global desktop cap | **Requires approval** |
| Bottom navigation | Used for all roles at all widths | Retain for compact widths | Existing behavior |
| Rail / sidebar | Not implemented | Add only if Design 3 specifies it | **Requires approval** |
| Master-detail | Not implemented | Add for desktop request screens only if approved | **Requires approval** |
| Column collapse | Only profile <360 and auth keyboard handling | Define collapse rules for dashboard columns | **Requires approval** |
| Text scale | Not clamped | Preserve non-clamped behavior | Existing requirement; conflict needs resolution if Design 3 assumes fixed text |
| Status indication | Colour + icon + text | Preserve | Existing accessibility rule |
| URL strategy / base href | Flutter template defaults | Decide with production web origin | **Blocked by H-02** |

## 3.6 Screen-by-screen implementation and regression-testing checklist

These checklists are for the **future approved implementation**, not for Phase 2 execution.

### 3.6.1 Token and theme layer

- [ ] Obtain Design 3 values for colours, type, spacing, radii, shadows, states, and motion.
- [ ] Translate values into `app_tokens.dart`, `app_theme.dart`, and `status_style.dart`.
- [ ] Remove or justify screen-level hardcoded colours/sizes introduced during restyle.
- [ ] Verify contrast for text on all soft/semantic surfaces.
- [ ] Keep status indication as colour + icon + text.
- [ ] Keep text scale unclamped.
- [ ] Run `flutter analyze` and `flutter test`.

**Regression checks**

- [ ] Login → dashboard reachable.
- [ ] All role shells reachable.
- [ ] Status badge matrix still renders labels/icons.
- [ ] Large-text smoke test shows no clipped labels.

### 3.6.2 Primitive widgets

- [ ] `AppButton`: all variants, sizes, disabled, loading, icons, badges.
- [ ] `AppTextField`, `PhoneNumberField`, `OtpInput`: labels, helper/error, focus, disabled, paste/autofill.
- [ ] `AppCard`, `AppSectionCard`, `DashboardCard`, `IconTile`: surfaces and tap targets.
- [ ] `StatusBadge`, `MetaPill`, `FilterChipRow`: dense/regular states.
- [ ] `InfoBanner`, `ErrorStateView`, `EmptyStateView`, `ConnectionBanner`, `Skeleton`: tones and actions.

**Regression checks**

- [ ] `auth_controls_test.dart` green.
- [ ] `account_profile_screen_test.dart` green.
- [ ] `payment_screen_test.dart` green.
- [ ] `admin_field_members_screen_test.dart` and `admin_distance_rate_screen_test.dart` green.
- [ ] Retry buttons still call the same callbacks.

### 3.6.3 Shell and navigation

- [ ] Keep `RoleShell` tab maps unchanged unless approved.
- [ ] Keep `IndexedStack` and revision keys.
- [ ] Keep `context.openShellTab()` fallback behavior.
- [ ] Restyle `AppBottomNavBar` for compact widths.
- [ ] Add responsive rail/sidebar only if approved.
- [ ] Keep unread badge refresh behavior.

**Regression checks**

- [ ] Customer login reaches Home and sees five tabs.
- [ ] Field login reaches Today and sees four tabs.
- [ ] Admin tab map remains Overview / Requests / Team / Payments / More.
- [ ] Tab revisit refreshes data.
- [ ] Notification mark/read updates shell badge where applicable.

### 3.6.4 Customer dashboard

- [ ] Header greeting/name/visits chip/bell.
- [ ] Profile completion banner + edit return/reload.
- [ ] Membership card active/inactive/expiring states.
- [ ] Request CTA opens `ShellTab.request`.
- [ ] Shortcuts open Requests / Policies / Profile.
- [ ] Active request selection and detail navigation.
- [ ] Policies section and “View all”.
- [ ] Recent requests, maximum three, detail navigation.
- [ ] Loading skeleton.
- [ ] Fatal error and retry.
- [ ] Request-only error banner and retry.
- [ ] Pull-to-refresh calls `_load()` then `session.refresh()`.
- [ ] Apply approved mobile / tablet / desktop layouts.

**Regression checks**

- [ ] Mock server receives exactly the six existing dashboard endpoints.
- [ ] No new endpoint or changed request body/query.
- [ ] 404 subscription still renders “No active plan”.
- [ ] One failing section does not blank the page.
- [ ] All four core failures produce “Home could not load”.
- [ ] Unread count retains previous value on failure.
- [ ] Active request with assignment still shows “Assigned to”.
- [ ] Detail pop reloads dashboard.
- [ ] Large text and 390 / 768 / 1280 widths have no clipping or overflow.
- [ ] Web build continues to show QR guidance and mobile-only UPI label.

### 3.6.5 Authentication screens

- [ ] Phone, OTP, email, password, set-password, forgot-password restyled consistently.
- [ ] Keep OTP delivery-failure and resend behavior.
- [ ] Keep backend rejection messaging and retry unlock behavior.
- [ ] Keep C-01 email OTP security fix intact.

**Regression checks**

- [ ] `app_login_flow_test.dart` green for password, field-member rejection/retry, and email OTP registration.
- [ ] `auth_controls_test.dart` green.
- [ ] No account-enumeration wording introduced.

### 3.6.6 Policies

- [ ] Policy list restyled in embedded tab and standalone variants.
- [ ] Add-policy long form restyled without changing validation or payloads.

**Regression checks**

- [ ] Embedded tab still reachable from dashboard and shell.
- [ ] Add policy payload shape unchanged.
- [ ] Keyboard and long-form scrolling still work.

### 3.6.7 Service request wizard

- [ ] Restyle step/progress treatment only after Design 3 approval.
- [ ] Keep service types, policy selection, location autosuggest, nearest branches, distance quote, fixed quote, and request creation order.
- [ ] Never compute charges client-side.

**Regression checks**

- [ ] All seven existing repository calls still occur with unchanged shapes.
- [ ] Server-generated quote values are displayed, not recalculated.
- [ ] Created request opens Requests tab via existing callback.

### 3.6.8 My requests and request detail

- [ ] Restyle filters, list cards, timeline, charge breakdown, assignment card, proof viewer, cancel, and extra-charge payment.
- [ ] Keep proof viewing through `SecureDocumentImage`.

**Regression checks**

- [ ] All eight `RequestStage` values render with icon + label.
- [ ] Cancel confirmation unchanged.
- [ ] Extra-charge payment flow unchanged.
- [ ] Document authentication bytes path unchanged.

### 3.6.9 Subscription

- [ ] Restyle plans, current subscription, balance, history, family management, and payment navigation.
- [ ] Keep backend entitlement flags as source of truth.

**Regression checks**

- [ ] `subscription_model_test.dart` green.
- [ ] Family add/remove calls unchanged.
- [ ] Expiring-soon logic unchanged.
- [ ] Payment navigation unchanged.

### 3.6.10 Payment and payment history

- [ ] Restyle QR, UTR, polling, expiry, and status cards.
- [ ] Preserve exact UPI URL handling.
- [ ] Preserve `kIsWeb` copy and behavior.

**Regression checks**

- [ ] `payment_screen_test.dart` green.
- [ ] QR generated from the same UPI URL.
- [ ] Browser does not attempt UPI deep link.
- [ ] Polling cadence and expiry behavior unchanged.
- [ ] Payment history summary and list actions unchanged.

### 3.6.11 Profile, account, notifications

- [ ] Restyle profile hub, profile edit, account/security, and notifications.
- [ ] Keep narrow `<360` profile layout behavior.
- [ ] Keep username/password flows.
- [ ] Keep notification mark-read, mark-all-read, delete, and role-specific deep links.

**Regression checks**

- [ ] Dashboard profile banner opens edit and reloads on return.
- [ ] `account_profile_screen_test.dart` green.
- [ ] Notification tap opens `RequestDetailScreen` for customer.
- [ ] Field/admin roles still open their own detail screens.

### 3.6.12 Field and admin smoke regression

Shared widget changes affect all roles even when the redesign focuses on the customer dashboard.

- [ ] Field dashboard availability toggle, stats, job cards.
- [ ] Field task start/complete guards and completion notes.
- [ ] Admin dashboard shortcuts.
- [ ] Admin requests queue, assignment, unassignment, cancellation.
- [ ] Admin field-team create/approve/reject/deactivate/availability.
- [ ] Admin payments verification.
- [ ] Admin branches and distance-rate configuration.
- [ ] Backend role guards untouched.

**Regression checks**

- [ ] Existing admin widget tests green.
- [ ] No UI-only role hiding replaces server authorization.
- [ ] No server-side pricing/quote verification moved to the client.

### 3.6.13 Web shell

- [ ] Update `web/index.html` metadata only after approval.
- [ ] Decide base href / URL strategy with real production origin (H-02).
- [ ] Decide whether to adopt or remove unused `go_router`.

**Regression checks**

- [ ] Web build smoke test.
- [ ] No stale “A new Flutter project” / `rupaywala_app` metadata if metadata update is approved.
- [ ] No hardcoded production API URL without H-02 values.
- [ ] QR-only payment guidance visible in browser.

## 3.7 Proposed implementation sequence

1. Resolve Design 3, responsive/navigation, and H-02 inputs.
2. Update token/theme layer.
3. Update primitive widgets and status semantics.
4. Update shell/navigation for approved compact and adaptive layouts.
5. Implement Customer Dashboard typography/colour/spacing/layout while preserving all behavior.
6. Add dashboard-focused widget tests for partial failures and responsive widths.
7. Roll restyle outward to adjacent customer screens in the order listed in Section 3.6.
8. Smoke-test field and admin roles because shared widgets changed.
9. Run full Flutter tests, `flutter analyze`, and backend suite.
10. Document any routing/dead-code cleanup decisions separately.

---

# 4. Missing assets or unresolved questions

The Git baseline is verified (`C:/RUPAAY_WALA/rupaywala_backend`, branch `ui-redesign`, commit `38a3bb5`, tag `v1.0-working-baseline`, tracking `origin/ui-redesign`) and is not an unresolved question or implementation blocker. Design 3 reference files remain a blocking requirement for visual implementation.

| ID | Item | Why it matters | Block level |
|---|---|---|---|
| D3-01 | Approved Design 3 source file, Figma link, or exported screenshots | Without it, no visual value can be confirmed | **Blocking all visual implementation** |
| D3-02 | Token-level spec: colours, type ramp, spacing, radii, shadows, states, motion | Needed to update `app_tokens.dart` / `app_theme.dart` without guesswork | **Blocking token update** |
| D3-03 | Component specs for buttons, inputs, cards, chips, banners, skeletons, dialogs | Needed to restyle shared widgets consistently | **Blocking component work** |
| D3-04 | Logo, icon set, illustrations, font files and license terms | Current app has only generated `BrandMark`, Material icons, and bundled Inter | **Blocking asset replacement** |
| D3-05 | Customer Dashboard information hierarchy and content rules | Current order is known; any reordering must be approved | **Blocking dashboard layout change** |
| RESP-01 | Approved tablet/desktop breakpoints | Existing 640/1024 are code tokens, not Design 3-confirmed | **Blocking adaptive layout** |
| RESP-02 | Approved adaptive navigation pattern | No rail/sidebar/master-detail exists today | **Blocking shell redesign** |
| RESP-03 | Dashboard maximum width on desktop | Dashboard currently uncapped; most pages cap at 720 | **Blocking desktop layout** |
| H02-01 | Production HTTPS API base URL | H-02 remains unresolved; no fake production URL should be generated | Blocks production build/connectivity verification |
| H02-02 | Approved production web origin(s) and whether API/web share a domain | Needed for CORS, base href, URL strategy, and release config | Blocks production web verification |
| WEB-01 | Web metadata and URL strategy decision | Current `web/index.html` is template default | Blocks web polish only |
| DOC-01 | Whether Design 3 includes document capture/scanning | No such screen/dependency exists; would be a new capability | Blocks that capability only if in scope |
| CLEAN-01 | Decision on unused `go_router` and unreferenced `MyTasksScreen` | Do not delete during redesign; decide in a separate approved change | Non-blocking; must be recorded |
| A11Y-01 | How Design 3 handles large text and status indication | Current rule: text scale not clamped; status never colour-only | Must preserve or explicitly approve change |

---

## 5. Stop condition

Phase 2 planning is complete. No application source, backend API, database model, migration, authentication, authorization, business logic, screen, or asset was modified. No branch was switched. No Design 3 visual specification was inferred. No implementation was performed.

Implementation requires the approved Design 3 reference and the decisions/questions in Section 4 to be resolved.
