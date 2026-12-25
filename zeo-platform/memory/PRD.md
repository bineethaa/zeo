# MediGenie — Product Requirements (Living Doc)

> **Updated:** Jul 3, 2026 (Pytest suite stabilization + RBAC lockout fix for Codex handover)

## What is MediGenie?
Multi-tenant SaaS for clinic appointment booking, patient/encounter/billing management, and an AI assistant called MediGenie (mascot-led, role-aware).

## Personas
- **Super Admin** — SaaS operator. Onboards clinics, supports them, can impersonate.
- **Clinic Admin** — Owner of one clinic tenant.
- **Doctor** — Manages appointments, encounters, prescriptions.
- **Receptionist** — Front desk, check-in, payments.
- **Patient** — Books, views records, pays.

## Architecture
- **Frontend**: React + Tailwind + Shadcn UI (`/app/frontend`)
- **Backend**: FastAPI + Motor MongoDB driver (`/app/backend`)
- **AI**: OpenAI gpt-5.4 via emergentintegrations (Universal Key) — gated by `billing_engine.check_ai_eligibility`
- **Multi-tenant**: every row scoped by `clinic_id`
- **RBAC**: dynamic roles + permission slugs (`permissions.py`); **route guard is permission-first** (`<Protected perm="X">`) with a `patient`/`guest` shell-only deny so they never reach `/clinic-admin/*`.
- **SaaS billing layer**: `billing_engine.py` + `plans` / `clinic_subscriptions` / `clinic_feature_overrides` / `clinic_ai_settings` / `ai_usage_logs` / `subscription_plan_changes` collections

## What's been implemented

### Iteration 9 — Pytest Suite Stabilization + RBAC Lockout Fix (Jul 3, 2026) ✅ TESTED — iteration_34
- Fixed `test_iter33_appointment_regression_webhook_replay.py` collection-time `AttributeError` (missing `REACT_APP_BACKEND_URL` fallback) and `test_iter32_website_cms.py` intermittent `AssertionError` (a genuine pytest-xdist `--dist loadscope` race — two classes in the same module both mutating the same "home" website page could land on different workers and interleave; merged into one class to guarantee sequential execution).
- `tests/conftest.py` now (a) loads `REACT_APP_BACKEND_URL` from `frontend/.env` into `os.environ` if unset (fixes ~15 other legacy files that fall back to `""` and crash with `MissingSchema`), and (b) transparently caches successful `/auth/login` responses on disk (600s TTL, test-client side only) so the ~27 test files that each independently log into the same seeded accounts don't collectively trip the production 10-attempts/60s/IP anti-brute-force limiter. Known remaining limitation: running the entire ~30-file legacy `tests/` folder in one shot can still occasionally hit a 429 on a cold cache (documented backlog item, not fixed — was never previously validated as a whole suite run).
- Found + fixed a real RBAC **lockout bug** in `permissions.py::get_effective_permissions()`: when a user's `user_roles` rows all pointed to a deleted/missing role document, the function silently returned zero permissions instead of falling back to slug-based role resolution (the same fallback the "no rows at all" branch already had). Verified fix on `doctor1@medigenie.in` (0 → 53 effective permissions).
- See `/app/docs/CHANGELOG.md` "Session N+3" for full detail.

### Iteration 8 — Async infra: Calendar Sync Worker, Webhook Replay, Doctor iCal, Self-Upgrade (Jul 3, 2026) ✅ TESTED — iteration_33 (100% backend: 20/20 pytest, 100% frontend)
- **Calendar sync worker**: `calendar_sync_worker.py` — Google Calendar sync moved off the request path (fire-and-forget `asyncio.create_task`), tracked in new `calendar_sync_jobs` collection, auto-retried with exponential backoff (1/5/15/30/60 min, max 5 attempts) via a background sweep loop started at server startup. Refactored all 6 call sites across `appointment_routes.py` / `appointments_module_routes.py`.
- **Webhook replay dashboard** (Super Admin, `/super-admin/webhooks`): view `webhook_events` (provider/status filters, payload viewer), "Replay" re-runs `replay_webhook_event()` for failed events only (400 if already processed).
- **Doctor iCal subscription**: each doctor gets a private token-gated `.ics` feed (`/api/public/calendar/{doctor_id}/{token}.ics`, no auth) with upcoming appointments; "Calendar Subscription" card on Doctor Overview (copy link, regenerate token). Access scoped to the doctor themselves or clinic staff with `doctors.view`.
- **Clinic Admin subscription self-upgrade** (`/clinic-admin/subscription`): Clinic Admin can browse active, publicly-visible plans (`GET /api/subscriptions/plans` — excludes `visibility: private` tiers like Enterprise/Legacy which stay sales-assisted) and switch their own plan via the existing `change-plan` endpoint. Added `_ensure_own_clinic_or_super()` tenant guard to `change-plan`/`payment/create-order`/`payment/verify`/`GET clinic/{id}` — previously these had NO clinic-ownership check at all (any authorized role could target another tenant's subscription via URL clinic_id). Granted `clinic_admin` the `subscriptions.view`, `subscriptions.change_plan`, `plans.view` permissions.
- Regression test suite: `/app/backend/tests/test_iter33_worker_replay_upgrade.py` + `test_iter33_appointment_regression_webhook_replay.py` (20 tests, all passing).
- Deferred per user request: React hook-dependency warning cleanup (~93 spots, cosmetic-only, still in backlog).

### Iteration 7 — Clinic Website CMS: Full CRUD + Content Editing + Gallery (Jul 2, 2026) ✅ TESTED — iteration_32 (100% backend + frontend)
- Pages tab: added "Edit content" per page (PageContentModal) — Home gets hero badge/title/subtitle/CTA labels/stats fields, About gets heading/subheading/body + 4 editable value cards, other pages get heading/subheading overrides. Added page Delete (with confirm).
- Fixed `create_page()` to be idempotent (upsert by `page_key`) — previously re-clicking "Generate Default Pages" created duplicates; cleaned up 24 existing duplicate rows.
- FAQs & Testimonials tabs: added Edit (Pencil) + Delete (Trash) — previously "Add only".
- SEO fields (Site Title/Meta Description) on Overview tab were shown but permanently disabled — now editable with a "Save SEO" button.
- NEW Gallery tab: image upload (base64 → local disk `/app/backend/static/website_gallery/{clinic_id}/`, served via existing public `/static` mount, 5MB limit), caption edit, delete.
- `PublicWebsite.jsx`: Hero section now reads `content_json` (title/subtitle/badge/CTA labels/stats) with fallback to original hardcoded copy. Fixed a broken `#about` anchor — the "About" nav link previously pointed to a non-existent section; Core Values section is now properly `id="about"` and content-driven. Added a Gallery section + nav link (only rendered if photos exist).
- `public_website_routes.py` now includes `gallery` in the aggregated public response.

### Iteration 6 — RBAC: Editable System Roles (Jul 2, 2026) ✅ TESTED — iteration_31 (2 bugs found + fixed, then verified)
- Clinic Admins can now edit shared system roles (Doctor, Receptionist, Nurse, Billing Staff, Lab Staff, Support Staff, Clinic Admin, Patient) instead of only clone/view. Super Admin role stays permanently locked.
- Tenant-safe design: when a Clinic Admin edits a system role, backend auto-creates a **clinic-specific override** (`clinic_id` set) and re-points that clinic's existing users onto it — other clinics keep the untouched global default. Super Admin editing the same role updates the platform-wide default template instead (`permissions_customized` flag prevents `seed_rbac.py` from wiping manual edits on reseed).
- `get_effective_permissions()` rewritten: DB (`user_roles` → `roles.permissions`) is now the source of truth; hardcoded `DEFAULT_ROLE_PERMISSIONS` catalog is only an ultimate safety net for unlinked users (previously it was unconditionally unioned in, making permission removals from a role have zero effect).
- `_ensure_can_assign_permissions()` is now diff-based (only validates newly-added perms vs the role's existing list) — previously blocked ANY edit to a role containing granular permissions the editor didn't personally hold (e.g. Clinic Admin editing Doctor role).
- Added missing `/clinic-admin/roles`, `/roles/new`, `/roles/:id` routes + sidebar link (previously only existed for Super Admin — Clinic Admin had no UI path to role management at all).
- Roles list dedups: hides the global template once a clinic has its own override; shows "CUSTOMIZED" badge + "Reset to default" (deletes the override).
- Bugs found by testing agent and fixed: (1) zombie-override — re-editing after a "Reset to default" pointed users at a stale soft-deleted role; (2) SPA crash on save — `RoleFormPage`/`UserFormPage` used `window.location.pathname.split("/").pop()` instead of `useParams()`, breaking on React Router's history API.


### Iteration 5 — Real Integrations Activation (Jun 28, 2026) ✅ TESTED — testing_agent iteration_30
- Replaced integration stubs with real provider validation/runtime flows in `backend/integration_engine.py`.
- Payments (Stripe + Razorpay): real create-order/payment-intent APIs, transaction persistence, idempotency key handling, client verify endpoint wiring, and strict platform-vs-clinic context separation.
- Webhooks: real Stripe signature verification + Razorpay HMAC verification, event status lifecycle (`received/verified/processed/duplicate/failed`), safe event logging, and downstream payment transaction updates.
- Messaging (Resend/SendGrid/Twilio SMS/Twilio WhatsApp): real provider API send paths and test-send endpoint with role gates + graceful unconfigured fallback.
- Google: strengthened Emergent-managed Google sign-in gating in auth route; added doctor calendar connect/status/disconnect endpoints and real calendar sync hooks on appointment lifecycle when connected.
- Integrations UI enhanced with setup status badges and webhook verification visibility.
- Security maintained: encrypted credentials at rest, masked responses, cross-tenant and platform/clinic isolation checks.

### Complete QA + Cleanup + Manual Seed Sprint (Jun 28, 2026) ✅ TESTED — iterations 23,24,25,26,27,28,29
- Executed phased QA across auth, super-admin, clinic operations, clinical modules, billing/portal/public flows, and integration stubs.
- Addressed issues found during QA, including: Protected hook-order risk, billing route permission hardening, integration test endpoint role guard, and login page stale credential hints.
- Added support for `support_staff` role in permission defaults and enabled non-admin clinic staff workspace routing via permission-aware protected routes.
- Performed destructive preview cleanup and deterministic reseed via `backend/seed_manual_testing_env.py`.
- Final seeded environment now contains exactly:
  - 2 clinics: **MediGenie Demo Clinic A**, **MediGenie Demo Clinic B**
  - 18 role accounts (2 per requested role)
  - 4 doctors (2/clinic), 4 services (2/clinic), 4 patients (2/clinic), 4 appointments (2/clinic)
  - 2 followups, 2 encounters, 2 prescriptions, 2 invoices, 2 payments
  - doctor schedules for 7 days + leave/blocked-slot seed data
- Final retest (`iteration_29`) confirms login credential updates and role logins pass with new seeded password.

### Critical Security Stabilization Patch (Jun 27, 2026) ✅ TESTED — testing_agent iteration_21
**Scope: critical-only hardening (security, XSS, token storage, runtime-safe hooks, secret hygiene in tests)**
- Removed XSS risk in `AssistantWidget` by replacing `dangerouslySetInnerHTML` rendering with safe React-node markdown rendering.
- Hardened auth token storage from `localStorage` to `sessionStorage` across login/register/OAuth callback/API interceptor/logout.
- Verified token lifecycle works: token created on login, used for protected API requests, and removed on logout.
- Removed hardcoded frontend create-user default password in RBAC user form (password now optional and backend auto-generates temp password when blank).
- Applied targeted hook-safety updates in critical superadmin files to reduce stale-closure risk without broad refactors.
- Replaced hardcoded secret/password literals in flagged backend test files with env-driven pytest fixtures (`TEST_USER_PASSWORD`, etc.) via new `backend/tests/conftest.py` and `backend/tests/.env.example` placeholders.
- Re-verified patient access boundaries and encounter role gates remain intact after hardening.

### Super Admin Auth Diagnostics Panel (Jun 27, 2026) ✅ TESTED — testing_agent iteration_22
**Scope delivered exactly per user choice**
- Added a new **Auth Diagnostics** tab inside the existing **Super Admin Audit page** (`/super-admin/audit`) with no route redesign.
- Backend endpoint added: `GET /api/admin/auth/diagnostics` (super-admin only, read-only).
- Diagnostics payload includes:
  - token/session transport health (bearer/cookie presence + validity signals),
  - current `/auth/me` snapshot,
  - recent auth audit events (`login`, `logout`, `impersonation_start`, `impersonation_end`).
- Added frontend read-only panel with refresh action and event table.
- Verified non-super-admin access is blocked (403) and existing audit functionality remains intact.
- Regression checks passed: encounter role gates and patient access restrictions unchanged.

### Verification & Stability Pass (Jun 27, 2026) ✅ TESTED — testing_agent iteration_19 + iteration_20
**Patient Module + Encounter role-mode hardening**
- Ran full backend+frontend verification for Patient CRUD/module flows and Encounter Summary role modes.
- Confirmed role-mode behavior: Doctor view editable; Clinic Admin / Reception / Patient views read-only with mutation controls hidden.
- Verified prior UI fix: "Add Report" action no longer appears in read-only encounter contexts.
- Fixed patient self-access edge case for users with `clinic_id=null` by adding backend clinic scope fallback (`resolve_patient_scope`) that derives clinic from patient record for `/api/clinic/patients-x/me*` endpoints.
- Verified patient self endpoints now succeed for profile/appointments/encounters/prescriptions/followups/invoices/documents; internal-only endpoints still correctly return 403.
- Note: transient auth rate-limit (429) observed during parallel automated tests only; no product code regression.

### Master Clinic Sprint — Phase 5 (Mar 4, 2026) ✅ TESTED — 20/20 backend, frontend admin/doctor/receptionist/patient all green
**Appointments rebuild + Common Calendar + Route-gate refactor**
- Backend `/api/clinic/appointments-x` namespace:
  - GET list with 12+ composable filters (q for patient name/phone, status_filter, source, doctor_id, service_id, patient_id, date_from, date_to, payment_status, slot_window={morning|afternoon|evening}, has_encounter, is_followup, priority, include_deleted, sort_by, sort_dir). Filter composition uses `$and` so no silent swallowing.
  - GET `/{id}/detail` → appointment + patient + doctor + service + encounter + invoice + linked followup + activity[].
  - GET `/calendar?date_from&date_to&doctor_id&status_filter` → events shaped for the CommonCalendar.
  - PATCH `/{id}` (auto-recomputes duration via Phase 3 `resolve_duration` when doctor_id or service_id changes).
  - POST `/{id}/check-in`, `/complete`, `/no-show`, `/cancel`, `/reschedule` (each with terminal-state guard).
  - POST `/bulk` (cancel | mark_completed | mark_no_show | check_in | soft_delete).
  - Doctor scope: doctors are auto-scoped to their own doctor_id.
- Frontend `CommonCalendar.jsx` (shared component): day/week/month views, prev/today/next nav, view toggle; auto-fires `onRangeChange` so parents can refetch on navigation; clickable event chips coloured by `service.calendar_color`; status-aware left-border styling; clickable empty slots fire `onSelectSlot`.
- Frontend `AppointmentsModulePages.jsx`: list view with 12 filters panel, sortable table, CSV export, bulk-action bar; calendar mode toggle reuses `CommonCalendar`; detail page with Actions, Invoice, Encounter, Followup cards, and Reschedule modal.
- **Protected component refactor** (`App.js`): now permission-first — any role with the required perm slug can enter the route, regardless of role list. Patient/guest are hard-denied on perm-only `/clinic-admin/*` routes (they have their own shell). This unblocks the carry-over issue from iter15/16/17 where receptionists and doctors couldn't enter `/clinic-admin/*` pages despite having permissions.

### Master Clinic Sprint — Phase 4 (Mar 3, 2026) ✅ TESTED — 18/18 backend, 100% admin frontend
**Follow-Ups Module**
- Backend `/api/clinic/followups-x` namespace:
  - GET list with q/status_filter/priority/doctor_id/assigned_to/due_window={overdue|today|week|month}; enriched with patient, doctor, last_contact. (Filter composition uses `$and` so status_filter + due_window don't collide.)
  - GET `/{id}/detail` → followup + patient + doctor + linked encounter + linked appointment + contacts[] + activity[]
  - POST create / PATCH update / DELETE soft / POST `/restore` / POST `/assign`
  - POST `/{id}/contact` log contact attempt (channel + outcome + notes) — auto-transitions pending→contacted and increments `contact_attempts_count`
  - GET `/{id}/contacts`, PATCH/DELETE `/contacts/{cid}`
  - Status transitions: POST `/{id}/complete` | `/miss` | `/cancel` (each with timestamp)
  - POST `/{id}/convert` → creates a Scheduled appointment using `resolve_duration` (slot-duration priority from Phase 3); blocked on already-converted/completed/cancelled/missed/deleted
  - POST `/bulk` (mark_completed | mark_missed | cancel | soft_delete | restore | assign)
- Status enum (lowercase): `pending → contacted → completed | missed | cancelled | converted_to_appointment | deleted`. Tolerates legacy capitalized `Pending` via `_norm_status`.
- Priority: `low | normal | high | urgent`. Channels: `phone | sms | whatsapp | email | in_person | other`. Outcomes: `reached | no_answer | voicemail | wrong_number | declined | rescheduled | other`.
- **Encounter close hook**: `PATCH /api/encounters/{id}` extended with `requires_followup` + `followup_due_in_days` + `followup_reason` + `followup_priority`. When `status=Completed` + `requires_followup=true`, auto-creates a `followups` row with `auto_created=true` and `source_encounter_id` linked. Wrapped in try/except so encounter closure never fails on a followup-side error.
- **Dashboard backward-compat**: `/api/dashboard/clinic`, `/api/dashboard/doctor`, `/api/dashboard/patient` count queries now accept both legacy `Pending` and new `pending`/`contacted`.
- Frontend `FollowupsModulePages.jsx`:
  - List `/clinic-admin/followups`: rows with patient/doctor/reason/due (red+icon if overdue)/priority/attempts/last-contact/status; 4 filters (search/status/priority/due-window); selection + bulk-action bar.
  - Create modal: debounced patient search + doctor select + due-date + reason + priority + notes.
  - Detail `/clinic-admin/followups/{id}`: hero card (reason + status badge + priority + auto badge + patient/doctor/due), Actions card (Log contact, Convert, Complete, Missed, Cancel, Edit, Delete — each gated by its respective permission slug), Contact-attempts list with channel-specific icons, Activity timeline, and a "Converted to appointment" callout card when applicable.
  - Modals: `LogContactModal`, `ConvertModal` (service + datetime), `EditFollowupModal`.
- Sidebar entry "Follow-ups" added with `followups.view` perm.

### Master Clinic Sprint — Phase 3 (Mar 2, 2026) ✅ TESTED — 43/43 backend, 100% frontend
**Services Module + Doctor-Service assignment + shared ScheduleEngine**
- Backend `/api/clinic/services-x` namespace:
  - GET list with q/status/category/online filters; enriched with doctors_count + appointments_total.
  - GET `/{id}/detail` → service + assignments[] (with doctor name/spec/fee/duration) + appointment_stats{total,completed,cancelled} + revenue + activity[].
  - POST create / PATCH update (`exclude_unset=True`) / DELETE soft / POST restore / POST bulk (activate/deactivate/soft_delete/restore).
  - GET/POST/PATCH/DELETE doctor-service assignments (`/services-x/{id}/doctors[/{doctor_id}]`) with optional custom_fee + custom_duration_minutes overrides.
  - GET `/doctor-service/{doctor_id}/services` inverse list.
- **Shared ScheduleEngine** (`get_available_slots`, `resolve_duration`) honours: doctor weekly schedule (with legacy `doctor_availability` fallback), full-day + partial-day leaves, blocked datetime ranges, booked-appointment intersection, per-day max appointments, slot buffer minutes, and the **slot-duration priority rule**: DoctorService.custom_duration_minutes > Service.duration_minutes > Doctor.default_consultation_duration > Clinic.default_slot_duration > 15 (system fallback).
- Engine endpoint: `GET /api/clinic/slots/available?doctor_id&service_id&date` → `{slots, reason, duration_minutes}`. Reason codes: `off_day`, `on_leave`, `fully_booked`, `doctor_not_assigned`, `doctor_not_found`, `service_not_found`, `no_slots`.
- **Refactored consumers** (all now use the shared engine + resolve_duration):
  - `GET /api/appointments/slots` (manual booking) → engine with `strict_assignment=False`.
  - `POST /api/appointments` (manual create) → resolve_duration stamps the right duration.
  - `GET /api/appointments/public/slots` (public booking) → engine with `strict_assignment=False`.
  - `POST /api/appointments/public/book` → resolve_duration.
  - `assistant_chat.py` create_appointment flow → date step queries engine; confirm step uses resolve_duration.
- Frontend `ServicesModulePages.jsx`:
  - List: search + 3 filters + sort + CSV export + bulk action bar + permission-gated New/Edit buttons.
  - Detail with 4 tabs (Profile, Assigned Doctors, Stats, Activity); Assigned Doctors tab has Assign-doctor modal (with custom fee/duration), Edit-assignment modal, Remove action — each gated by `doctor_services.assign/edit/remove`.
  - Create/Edit page with 22 fields across 3 cards (Basics, Tax & Booking rules, Patient-facing instructions).
- Routes wired at `/clinic-admin/services-x` (and the legacy `/clinic-admin/services` now points to the new list page; legacy CRUD preserved at `/clinic-admin/services-legacy`).
- Permission slugs already seeded in Phase 1 (`services.restore/activate/deactivate/assign_doctors/manage_*/bulk_actions`, `doctor_services.view/assign/edit/remove`).

### Master Clinic Sprint — Phase 2 (Mar 1, 2026) ✅ TESTED
**Doctor Module: full CRUD + Weekly Schedule + Leaves + Blocked Slots + Avatar**
- Backend `/api/clinic/doctors-x` namespace with full surface area:
  - `GET /` list (search by name/email/phone/spec/qual/regno, status/specialization/qualification/online_booking filters, sort, include_deleted) enriched with appointments_today/upcoming/available_today.
  - `GET /{id}/detail` returns profile + schedule[] + leaves[] + blocked_slots[] + all_services[] + appointment_stats{5 statuses} + encounters_active + followups_pending + revenue_total + activity (last 20 audit logs).
  - `POST /` create doctor + linked user account, auto-gen temp password, audit (password NOT logged in metadata).
  - `PATCH /{id}` partial update via `exclude_unset=True` so users can explicitly clear optional fields.
  - `DELETE /{id}` soft-delete + `POST /{id}/restore` (with previous_status tracking).
  - `POST /bulk` activate/deactivate/soft_delete/restore.
  - `POST/DELETE /{id}/avatar` — base64 upload, 3MB cap, png/jpg/webp; serves from `/static/doctor_avatars/`.
  - `GET/PUT /{id}/schedule` — 7-day grid validated (no duplicates, working day requires start+end), atomic replace.
  - `GET/POST/PATCH/DELETE /{id}/leaves` — full-day & partial-day with validation.
  - `GET/POST/DELETE /{id}/blocked-slots` — datetime-range blocks.
- Frontend `DoctorModulePages.jsx`:
  - Doctors list page: search + 3 filters + sortable, bulk action bar, CSV export, avatar thumbnails.
  - Doctor detail with 6 tabs (Profile, Schedule, Leaves, Blocked, Stats, Activity). Schedule grid auto-refreshes on parent update via `useEffect`.
  - Create/Edit page handling all extended profile fields; sends explicit `null` for blanked optional fields so users can clear them.
  - Avatar upload via file input → base64 → API → static file URL.
- 4 new routes wired with `<Protected perm='doctors.*'>` permission gates.
- Tested via testing_agent_v3_fork: 34/34 backend, 95% frontend (CSV download is a Playwright headless quirk, real download works).

### Master Clinic Sprint — Phase 1 (Mar 1, 2026) ✅ TESTED
**Universal RBAC layout + permission-aware CommonDashboard**
- Added 60+ new clinic-side permission slugs (appointments.delete/view_calendar/view_all_clinic/view_own/bulk_actions; doctors.restore/activate/deactivate/upload_image/view_revenue/view_calendar/manage_schedule/manage_leave/manage_blocked_slots/assign_services/bulk_actions; doctor_schedules.*; doctor_leaves.*; doctor_services.*; services.restore/activate/deactivate/assign_doctors/manage_pricing/manage_duration/manage_booking_rules/view_revenue/export/bulk_actions; followups.delete/restore/assign_staff/contact_patient/convert_to_appointment/mark_completed/mark_missed/cancel/view_reports/export/bulk_actions; followup_contacts.*; dashboard.view_revenue/view_calendar; reports.revenue/appointments/services/doctors/followups; encounters.create/edit/close/view_active).
- Granted new perms to defaults: clinic_admin (130 perms), doctor, receptionist (matching the spec's role-based visibility rules).
- Frontend `PermissionProvider` + `usePermissions()` + `useCan()` + `useCanAny()` + `<IfCan>` + `<Protected perm/anyPerm>` route wrapper + `<UnauthorizedPage>`.
- New `CommonDashboard` component: 19 cards across 4 sections (Appointments, Revenue, Operations, Follow-ups) + 7-day chart, every card gated by `useCan(slug)`, every card clickable to a filtered list URL.
- `/api/dashboard/clinic` extended to 21 keys including online/manual/follow-up split, completed/cancelled/no-show today, services_total/active, encounters_active, followups_due_today/week/overdue, patients_new_this_month, invoices_outstanding.
- Sidebar links filtered by permission via `useClinicLinks()`.

### Super Admin Operations Sprint (Mar 1, 2026) ✅ TESTED — 3 phases, 0 issues

**Phase A — Clinic CRUD & Detail**
- New `/super-admin/clinics` list page: search, 6 filters (status/plan/trial/renewal/payment/include-deleted), sort, bulk select, CSV export, impersonate modal.
- New `/super-admin/clinics/:id` tabbed detail page (10 tabs: Profile, Subscription, Users, Doctors, Patients, Appointments, Revenue, Activity, Notes, Audit) + ActionModal for suspend/disable/reactivate/extend-trial/soft-delete/restore.
- New `/super-admin/clinics/:id/edit` and `/super-admin/clinics/new` pages.
- Backend: enriched `GET/POST/PATCH/DELETE /api/admin/clinics`, `/clinics/{id}/detail`, `/clinics/{id}/restore`, `/clinics/{id}/notes` (CRUD), `/clinics/bulk`. Auto-seeds trial subscription on create. 13 new clinic permission slugs.

**Phase B — Renewals Widget + Reporting + Charts**
- Overhauled `/super-admin` overview: 18 metric cards, renewals widget with 5 windows (7/15/30/overdue/trial-ending), 5 recharts (growth, revenue, status pie, plan dist, appointments).
- New `/super-admin/reports` page: 6 tabs (SaaS Revenue, Clinics, Users, Usage, AI Usage, Renewals) × 6 period filters.
- Backend: 15 new endpoints in `admin_reports_routes.py`.

**Phase C — Platform Users mgmt + Advanced Audit Log filters**
- `/super-admin/audit` rewritten: 12 filter inputs, paginated `{rows,total,limit,skip}`, detail modal with old/new value diff.
- `UsersPage` enhanced: role + status filters, CSV export, row-level Reset PW / Resend OTP / Resend Invite / Activate / Deactivate / Delete buttons, bulk action bar with 7 actions, ConfirmModal.
- Backend: filtered `GET /audit-logs` + `/audit-logs/{id}` + `/audit-logs/meta/filters`. `POST /api/rbac/users/{id}/reset-password|resend-otp|resend-invite`, `POST /api/rbac/users/bulk` with 8 actions. Last-super-admin guard + self-action guard enforced.

### Iteration 4 (Feb 27, 2026) — Dynamic Integration Settings Layer ✅ TESTED
- **Provider catalog** (`/api/integrations/catalog`) — payment (stripe/razorpay), email (resend/sendgrid), sms (twilio), whatsapp (twilio), google (oauth/calendar/signin), ai (openai). Returns secret_fields + public_fields per provider so the UI can render forms dynamically.
- **Platform CRUD** (`/api/integrations/platform`, Super Admin) for SaaS-side gateway configuration. Subscription invoices route here.
- **Clinic CRUD** (`/api/integrations/clinic`, Clinic Admin) for the clinic's own patient-payment gateway, custom email/SMS/WhatsApp, Google Calendar. Patient invoice payments settle directly to the clinic — never to MediGenie.
- **Fernet symmetric encryption** at rest (`INTEGRATION_ENCRYPTION_KEY`). Plaintext secrets are never returned in API responses (only masked / last-4).
- **Plan gating** on clinic-side providers: `clinic_payment_gateway`, `custom_email_provider`, `custom_sms_provider`, `custom_whatsapp_provider`, `google_calendar_sync`. UI shows an "Upgrade to Pro" lock badge when a category isn't unlocked.
- **Test connection** (`/api/integrations/test`) — stubbed for Iter 4. Persists `last_tested_at`, `last_test_status`, `last_error`.
- **Webhook receivers** (`/api/webhooks/{provider}/{owner_type}`) — stripe/razorpay/twilio/google, logged into `webhook_events`. URLs discoverable via `/api/integrations/webhook-urls`, with Super Admin override at `/api/integrations/webhook-base-url`.
- **Audit log** for every create/update/delete/test (`/api/integrations/audit-log`).
- **Permissions** added: `platform_integrations.{view,create,edit,delete,test}` (super admin), `clinic_integrations.{view,create,edit,delete,test}` (clinic admin).
- **Frontend**: shared `IntegrationsCenter.jsx`, wrappers at `/super-admin/integrations` and `/clinic-admin/integrations`. Hardened initial-load `Promise.all` with per-call `.catch()` to surface errors via toast instead of crashing into React's dev runtime overlay.
- **Stubs intentional** — real SDK bindings land in Iteration 5.

### Iteration 3 (Feb 27, 2026) — SaaS monetization layer
- **Pricing Plans CRUD** at `/api/plans` (super admin only). Create, edit, clone, archive, delete, toggle public/private, reorder, recommended badge. UI at `/super-admin/plans`.
- **DB-driven landing page pricing table** — `/api/plans/public` (no auth) returns only `status=active && visibility=public`. Landing page renders dynamic cards with trial / Premium AI / Recommended badges.
- **Plan feature matrix** — 33 feature keys grouped into Operations / Clinical / Finance / Reporting / AI / Integrations / Administration. Each plan stores `{feature_key: {enabled, limit}}`.
- **AI gating** — separate `chatbot_basic` and `chatbot_premium_llm` features + per-plan monthly/daily token & message limits. `billing_engine.check_ai_eligibility(user)` is the **only** path that authorises any OpenAI call. `record_ai_usage` writes to `ai_usage_logs` after every call.
- **Plan-specific free trials** — `trial_enabled`, `trial_days`, `trial_requires_payment_method`, `trial_auto_convert_to_paid`, `trial_expiry_action`. Per-plan trial days configurable. Super Admin can extend or end trials.
- **Clinic Subscription Management** at `/api/subscriptions/clinic/{id}` — view current plan + effective features + plan-change history; change plan with reason and downgrade warning; suspend / disable / reactivate / cancel; extend trial. UI at `/super-admin/clinics/{id}/subscription`.
- **Suspended vs Disabled enforcement** — `disabled` blocks login (403); `suspended` allows login but the dashboard/feature gating kicks in; `expired` also blocks. `/clinic-unavailable` page handles the disabled UX.
- **Permissions added**: `plans.view/create/edit/delete/archive/clone/manage_features/manage_ai/manage_trial`, `subscriptions.view/edit/change_plan/suspend/disable/reactivate/cancel/extend_trial`, `ai_settings.view/edit`, `ai_usage.view/export`.
- **Audit logging** for every plan + subscription + feature override + AI override event.
- **Auto-migration** — every existing clinic without a subscription row is placed on the private "Legacy (Internal)" plan (all features unlocked) so nothing breaks.

## Default plans seeded
| Plan | Visibility | Monthly | Trial | Premium AI |
|------|-----------|---------|-------|------------|
| Starter | public | ₹0 | 7d | ❌ |
| Growth | public · recommended | ₹2,999 | 14d | ❌ (basic only) |
| Pro | public | ₹7,999 | 14d | ✅ (500k tokens/mo) |
| Enterprise | private | ₹24,999 | — | ✅ unlimited |
| Legacy (Internal) | private | ₹0 | — | ✅ (200k tokens/mo) — migration target |

## Prioritized backlog

### P0 (Master Clinic Sprint complete — sprint done!)
- All 5 phases shipped: Phase 1 RBAC layout · Phase 2 Doctor Module · Phase 3 Services + ScheduleEngine · Phase 4 Follow-Ups · Phase 5 Appointments rebuild + Common Calendar + route-gate refactor.

### Iteration 5 — Real provider SDKs (Stripe, Razorpay, Resend, SendGrid, Twilio, Google) — deferred after master sprint completes.

### P1
- Trial-expiry reminder cron, plan-comparison UI, clinic admin self-upgrade, generic DataTable refactor, bulk actions on patients/invoices, assistant conversation history sidebar, login history table.
- Second pass on remaining non-critical React hook-dependency warnings (~93 occurrences across high-traffic pages).

### P2
- Multi-location clinic support, custom branding portal
- Full Encounter editor + Treatment Chain detail view polish
- PDF prescription download
- Patient portal payment self-service
- Backend test suite: eliminate remaining aggregate rate-limit fragility when running the entire ~30-file legacy `tests/` folder in one shot (some individual files log into 10+ distinct accounts in a tight loop, which can still saturate the production 10/60s/IP login limiter on a cold cache even with the Jul 3 conftest.py caching fix). Would require either a dedicated test-only JWT-minting bypass or serializing/staggering login calls suite-wide.
- Super-admin "Reset QA Seed" one-click action to regenerate the clean test dataset.
- QuickBookModal enhancement via dragging/clicking slots inside the Common Calendar.

## Mocked / placeholder integrations
- Razorpay / Stripe payment gateway
- Google Calendar sync
- Email / SMS / WhatsApp notifications

## Known minor items
- `export_routes.py` still uses `datetime.utcnow()` (deprecated in Py 3.12) — cosmetic.
- AI usage tokens are estimated client-side (`len // 4`) because the gpt-5.4 wrapper doesn't expose `usage` callbacks. Reasonable for quota enforcement, refine if real usage telemetry becomes available.
