# Changelog

This log tracks feature-level changes to MediGenie session-by-session. It exists specifically to give a new developer (or a migration to another AI coding tool such as Codex) a fast, accurate picture of what changed, why, and which files were touched — without needing to diff the entire git history.

For the original scope and static requirements, see `PROJECT_OVERVIEW.md` and `FEATURES.md`. This file only records *incremental* changes going forward.

---

## 2026-08-15 — Branding, Public UX, Pricing Branches, and Multi-Block Scheduling

- Rolled out the approved three-pose MediGenie mascot set and versioned asset URLs; resized header, hero, footer, and login branding.
- Revised hero conversation/copy, removed the lamp artwork, expanded FAQs, and added the 2026/31 IT Solutions footer credit.
- Improved clinic-directory spacing and card alignment.
- Exposed `limits.branches` as `branch_limit` in the public plans API and displayed it on landing-page pricing cards.
- Rebuilt the doctor schedule editor around collapsible weekday cards and plain-language help.
- Standardized unlimited breaks as gaps between multiple non-overlapping working blocks.
- Added end-to-end coverage proving that gap times are excluded/rejected in public booking, manual booking, staff rescheduling, and follow-up conversion.

Full implementation and verification details: `UI_BRANDING_AND_SCHEDULING_UPDATE_2026-08-15.md`.

---

## Session N — RBAC: Editable System Roles (2026-07-02)

**Problem solved:** Clinic Admins could only *view* or *clone* system roles (Doctor, Receptionist, Nurse, etc.) — there was no way to directly edit a system role's permissions without creating a brand-new custom role and manually re-assigning every user. Super Admin role must never be editable (full platform access).

**Design decision (tenant-safe):** Editing a *global* system role (`clinic_id: null`) as a Clinic Admin does **not** mutate the global template. Instead the backend auto-creates a **clinic-specific override** row (`clinic_id` = the admin's clinic, `overrides_global_role_id` = source role_id) and re-points that clinic's existing `user_roles` assignments onto the new override — so other clinics are never affected. Super Admin editing the same role updates the platform-wide default template directly and sets `permissions_customized: true` so future reseeds never clobber the manual edit.

**Backend changes:**
- `permissions.py`:
  - `get_effective_permissions()` rewritten. Previously it **always** unioned in the hardcoded `DEFAULT_ROLE_PERMISSIONS` catalog on top of DB role permissions — meaning removing a permission from a role in the DB had zero effect. Now: if the user has explicit `user_roles` rows, permissions come **only** from those DB role docs (source of truth). The hardcoded catalog is only used as a last-resort fallback for users with zero role links.
  - New helper `resolve_role_doc_for_slug(role_slug, clinic_id)` — resolves the effective role doc for a legacy/unlinked user, preferring a clinic override over the global template.
- `seed_rbac.py`: `seed_default_roles()` no longer overwrites a role's `permissions` on every reseed if `permissions_customized: true` is set (prevents wiping Super Admin's manual template edits on server restart).
- `routes/rbac_routes.py`:
  - `update_role()`: blocks `slug == "super_admin"` unconditionally (400). Branches on whether the target is a global system-role template vs. a custom/override role. Blocks non-super-admin from overriding `role_type == "platform"` roles.
  - `list_roles()`: dedups — hides the global template for any slug the clinic has already overridden, so the UI never shows two "Doctor" cards.
  - `delete_role()`: now allowed for a clinic's own override (acts as "Reset to default" — the global template reappears in the list). Still blocked for global system templates (`clinic_id: null`).
  - `_ensure_can_assign_permissions()`: now diff-based — takes an `existing_perms` baseline and only validates *newly added* permissions against the actor's own effective set. Previously it validated the *entire* permission list on every edit, which blocked ANY edit to a role containing granular permissions the editor didn't personally hold (e.g. Clinic Admin editing Doctor role, which has doctor-only perms like `encounters.view_own`).
- Bug fixes found by testing agent (iteration_31) and resolved same session:
  1. **Zombie override**: re-editing a role after a "Reset to default" pointed users at a stale, soft-deleted override row. Fixed by filtering `status != "deleted"` in the override lookup and sweeping stale role_ids into the new override on re-creation.
  2. **SPA crash on save**: `RoleFormPage`/`UserFormPage` read the URL id via `window.location.pathname.split("/").pop()` instead of React Router's `useParams()` — broke on programmatic navigation. Fixed both.

**Frontend changes:**
- `frontend/src/pages/rbac/RBACPages.jsx`: `RolesPage` shows SYSTEM / CUSTOMIZED badges and conditional Edit / View / Reset-to-default actions. `RoleFormPage` is read-only **only** when `slug === "super_admin"`; shows contextual banners depending on whether the actor is Super Admin (editing the global default) or Clinic Admin (creating a clinic override).
- `frontend/src/App.js`: added the previously-missing `/clinic-admin/roles`, `/roles/new`, `/roles/:id` routes (Clinic Admin had **no** UI path to role management before this session — only Super Admin did).
- `frontend/src/pages/clinicadmin/ClinicAdminPages.jsx`: added "Roles & Permissions" sidebar link.

**Tested:** `iteration_31` — 100% backend + frontend after the 2 bug fixes above.

---

## Session N+1 — Clinic Website CMS: Full CRUD + Content Editing + Gallery (2026-07-02)

**Problem solved:** The Website CMS (built in a prior session) only supported: toggling page visibility (no content editing at all), adding FAQs/Testimonials (no edit/delete), and SEO fields were rendered but permanently `disabled`. Worse, the public website (`PublicWebsite.jsx`) never actually read `content_json` — Hero/About text was 100% hardcoded, and the "About" nav link pointed to a `#about` anchor that didn't exist anywhere in the DOM.

**Backend changes (`routes/clinic_website_routes.py`):**
- Added `DELETE /pages/{id}`, `DELETE /faqs/{id}`, `DELETE /testimonials/{id}` (none existed before).
- Added full Gallery CRUD: `GET/POST/PATCH/DELETE /gallery` — base64 image upload, saved to local disk at `/app/backend/static/website_gallery/{clinic_id}/{image_id}.{ext}` (max 5MB), served via the existing public `/static` StaticFiles mount. This mirrors the existing doctor-avatar upload pattern rather than introducing a new object-storage dependency.
- Fixed `create_page()` to be **idempotent** (upsert by `page_key`) — previously, clicking "Generate Default Pages" more than once created duplicate rows. 24 pre-existing duplicates were cleaned up in the DB during this session.
- `routes/public_website_routes.py`: added `gallery` to the aggregated `GET /api/public/website/{slug}` response.

**Frontend changes:**
- `frontend/src/pages/clinicadmin/ClinicWebsiteCMS.jsx` — largely rewritten:
  - `OverviewTab`: SEO Site Title / Meta Description fields are now genuinely editable with a "Save SEO" button (previously shown greyed-out/disabled with no backing logic).
  - `PagesTab`: added "Edit content" (opens `PageContentModal`) and Delete (with confirm). `PageContentModal` renders different fields per `page_key`: Home gets hero badge/title/subtitle/CTA labels + stats; About gets heading/subheading/body + 4 editable value cards; all other pages get a generic heading/subheading override.
  - `FaqsTab` / `TestimonialsTab`: added Edit (Pencil) + Delete (Trash) actions — previously "Add only".
  - New `GalleryTab`: image upload (native file picker → base64 → POST), inline caption editing (on blur), delete.
- `frontend/src/pages/PublicWebsite.jsx`:
  - Hero section now reads `content_json.hero_title/hero_subtitle/hero_badge_text/cta_primary_label/cta_secondary_label/stat_years_experience/stat_happy_patients` with fallback to the original hardcoded copy (never blank for un-customized clinics).
  - Fixed the broken `#about` anchor — the "Core Values" section is now properly wrapped in `id="about"` and reads `heading/subheading/body/values` from the About page's `content_json`.
  - Services/Doctors section headings are now overridable via their own page's `content_json`.
  - New Gallery section (only rendered if `gallery.length > 0`) + nav link.

**Tested:** `iteration_32` — 100% backend + frontend, no bugs found (one trivial `data-testid` suggestion applied to `CommonModal`'s shared Save/Cancel buttons).

---

## Session N+2 — Async Infra: Calendar Sync Worker, Webhook Replay, Doctor iCal, Clinic Self-Upgrade (2026-07-03)

Four backlog items delivered together (React hook-dependency warning cleanup — ~93 cosmetic occurrences — was explicitly deferred by the user).

### 1. Async calendar sync retry worker
**Problem:** Google Calendar sync ran **inline** inside 6 different appointment create/update/cancel code paths — blocking the HTTP response on a live external API call, with zero retry on failure (a transient Google API hiccup meant the sync was permanently lost).

**Solution:** New module `backend/calendar_sync_worker.py`:
- `enqueue_calendar_sync(appointment_id, action)` — inserts a `calendar_sync_jobs` document and fires the first attempt via `asyncio.create_task` (does not block the caller).
- `retry_sweep_loop()` — background loop (started from `server.py`'s `@app.on_event("startup")`) that retries `status: "failed"` jobs whose `next_retry_at` has elapsed, with exponential backoff (1 / 5 / 15 / 30 / 60 minutes, capped at `MAX_ATTEMPTS = 5`, after which the job is marked `"exhausted"`).
- All 6 call sites in `routes/appointment_routes.py` and `routes/appointments_module_routes.py` replaced `await CalendarSyncService.sync_appointment(...)` with `await enqueue_calendar_sync(appointment_id, action)`.
- Added `GET /api/integrations/google/calendar/sync-jobs/{doctor_id}` for clinic-side visibility into recent sync attempts.

### 2. Webhook replay/inspection dashboard (Super Admin)
- `integration_engine.py`: new `replay_webhook_event(webhook_event_id)` — re-runs the payment-transaction lookup/status-update logic from a **stored** webhook payload (no re-verification needed, signature was already checked on original receipt). Only `status: "failed"` events are eligible (raises `ValueError` → 400 otherwise, to prevent double-applying an already-processed event).
- `routes/admin_routes.py`: `GET /api/admin/webhooks/events` (filters: `provider`, `status`) and `POST /api/admin/webhooks/events/{id}/replay`, both `super_admin` only.
- New frontend page `frontend/src/pages/superadmin/WebhookEventsPage.jsx` + "Webhook Events" sidebar link — table with provider/status filters, a JSON payload viewer modal, and a Replay button (shown only for failed events).

### 3. Doctor iCal subscription
- `routes/doctor_module_routes.py`: `GET /{doctor_id}/ical-token` (get-or-create) and `POST /{doctor_id}/ical-token/regenerate`. Access is scoped via `_authorize_doctor_self_or_staff()` — either the doctor themselves, or clinic staff holding `doctors.view` for that doctor's own clinic.
- `routes/public_website_routes.py`: `GET /api/public/calendar/{doctor_id}/{token}.ics` — **unauthenticated**, token-gated. Hand-rolls a `VCALENDAR`/`VEVENT` text feed (no new `icalendar` pip dependency) of the doctor's upcoming appointments, consumable directly as a "subscribe by URL" feed in Google/Apple/Outlook calendar apps.
- Doctor doc gains a lazily-generated `ical_token` field (random hex, rotatable).
- Frontend: `CalendarSubscriptionCard` added to `DoctorOverview` (`frontend/src/pages/doctor/DoctorPages.jsx`) — shows the feed URL, Copy button, and Regenerate (with a confirm warning that the old link stops working).

### 4. Clinic Admin subscription self-upgrade
**Problem found & fixed:** `change_plan`, `payment/create-order`, `payment/verify`, and `GET /clinic/{clinic_id}` in `routes/subscriptions_routes.py` had **no tenant-ownership check at all** — any authorized role could act on *any* clinic's subscription simply by changing the `clinic_id` in the URL. This was a live security gap uncovered while implementing self-service upgrade (previously masked because only Super Admin held `subscriptions.change_plan`).

**Fix & feature:**
- New `_ensure_own_clinic_or_super(clinic_id, user)` guard applied to all 4 endpoints above — non-super-admin callers may only act on their own `clinic_id`.
- New `GET /api/subscriptions/plans` — active, publicly-visible plan catalog (excludes `status != "active"` and `visibility == "private"` plans, e.g. the internal "Legacy" plan and the sales-assisted "Enterprise" tier are correctly hidden from self-service).
- `permissions.py`: granted `clinic_admin` the `subscriptions.view`, `subscriptions.change_plan`, `plans.view` permissions (previously zero subscription-related permissions).
- New frontend page `frontend/src/pages/clinicadmin/ClinicBillingPage.jsx` + "Plan & Subscription" sidebar link (distinct from the pre-existing "Billing" link, which is for invoices/reports) — shows current plan + enabled features, lists switchable plans, and a confirm modal that diffs which features will be lost on downgrade before requiring a reason and submitting `change-plan`. Payment is **not** collected synchronously in this MVP — matches the existing Super-Admin-driven `change_plan` behavior (`payment_status: "pending"`, settled by invoice). Wiring a real Stripe/Razorpay checkout step on top is a natural next step if needed.

**Tested:** `iteration_33` — 100% backend (20/20 pytest across `test_iter33_worker_replay_upgrade.py` + `test_iter33_appointment_regression_webhook_replay.py`) + 100% frontend. One cosmetic UX fix applied (disable "Confirm Switch" button when the reason field is empty).

---

## Session N+3 — Pytest Suite Stabilization for Codex Handover (2026-07-03)

**Problem solved:** Pre-Codex-migration verification surfaced 2 failing pytest files: `test_iter32_website_cms.py` (intermittent `AssertionError`) and `test_iter33_appointment_regression_webhook_replay.py` (`AttributeError` at collection). Investigating the root cause also surfaced two broader pre-existing test-infrastructure issues affecting the whole `tests/` folder.

**Fix 1 — `test_iter33_appointment_regression_webhook_replay.py` AttributeError:** line 18 had `os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")` with no default, crashing with `AttributeError: 'NoneType' object has no attribute 'rstrip'` whenever the var wasn't literally exported in the shell (it normally only lives in `frontend/.env`). Fixed by adding the same hardcoded fallback URL already used by sibling files in the suite.

**Fix 2 — `test_iter32_website_cms.py` intermittent AssertionError (true race condition):** `TestPagesCRUD` and a standalone `TestPublicWebsitePassthrough` class both PATCH the same clinic-A "home" website page's `content_json`. Under this repo's `pytest.ini` (`-n 2 --dist loadscope`), pytest-xdist schedules different classes in the same module onto different worker processes — occasionally worker B's write landed between worker A's write and its own read-back assertion. Fixed by merging `test_publish_and_public_content_passthrough` into `TestPagesCRUD` so loadscope's per-class worker-pinning guarantees sequential execution. Verified stable across 3 back-to-back runs post-fix.

**Fix 3 — `tests/conftest.py` infra hardening (root-cause, applies suite-wide, zero per-file changes):**
- Loads `REACT_APP_BACKEND_URL` from `frontend/.env` into `os.environ` if not already set — ~15 other legacy test files fall back to an empty string when the var isn't exported, silently producing `BASE_URL=""` and a `requests.exceptions.MissingSchema` crash.
- Added a small on-disk login-response cache (`/tmp/.medigenie_pytest_login_cache.json`, 600s TTL, keyed by `email:password`) that transparently intercepts `requests.post(.../auth/login)` calls. ~27 test files each independently log in as the same handful of seeded accounts via their own module-scoped fixtures; run together, the aggregate volume trips the production anti-brute-force limiter (`rate_limit.py`, 10 attempts/60s/IP) with 429s unrelated to any real bug. Only successful (200) responses are cached — wrong-credential/401 calls always hit the real server, so `test_security_iter4.py::TestRateLimit::test_login_rate_limit_429` (which intentionally spams a wrong password to trigger a 429) is unaffected. **Known remaining limitation:** running the entire historical ~30-file `tests/` folder in one shot can still occasionally hit 429 on a cold cache (e.g. `test_iter31_role_edit_override.py` alone logs into 10 distinct accounts in one tight loop) — this pre-existing aggregate fragility was never previously validated as a whole (each past iteration only ran its own new file(s)) and is left as a documented backlog item rather than weakening the production rate limiter.

**Fix 4 — RBAC lockout bug found during regression testing (`permissions.py::get_effective_permissions`):** if a user's `user_roles` rows all pointed to a deleted/missing role document (e.g. a stale row left behind by an older reset-to-default flow), the function silently returned an **empty permission set** instead of falling back to slug-based role resolution — a real account-lockout class of bug (found live on `doctor1@medigenie.in` during the regression batch: 0 effective permissions). Fixed by adding the same `resolve_role_doc_for_slug()` fallback used by the "no `user_roles` rows at all" branch, so this now self-heals. Verified: `doctor1` went from 0 → 53 effective permissions after the fix.

**Tested:** `iteration_34` (testing_agent) — confirmed both originally-reported files pass reliably (test_iter32: 17/17 across 2 runs; test_iter33_appointment_regression_webhook_replay: 11/11), plus a 4-file regression batch (iter31/32/33×2) with no new issues beyond the documented pre-existing rate-limiter aggregate limitation.

---

## New collections/fields introduced across these sessions
See `DATABASE_DOCUMENTATION.md` for full details. Summary:
- `calendar_sync_jobs` (new collection)
- `clinic_website_gallery` (new collection)
- `roles.permissions_customized`, `roles.overrides_global_role_id` (new fields)
- `doctors.ical_token` (new field)
- `plans.visibility` (pre-existing field, now actively consumed by `/api/subscriptions/plans` filtering)

## New files introduced
- `backend/calendar_sync_worker.py`
- `backend/tests/test_iter31_role_edit_override.py`, `test_iter32_website_cms.py`, `test_iter33_worker_replay_upgrade.py`, `test_iter33_appointment_regression_webhook_replay.py`
- `frontend/src/pages/superadmin/WebhookEventsPage.jsx`
- `frontend/src/pages/clinicadmin/ClinicBillingPage.jsx`
