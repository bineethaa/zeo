# Handover Document

## Welcome to the MediGenie Project
This document is intended for the next developer or AI coding tool taking over the development of MediGenie. The system has reached a stable checkpoint and development of new features was paused specifically to ensure this clean handover.

## Current App Status
- **Stable**: The core clinical workflow is entirely stable. This includes user authentication, role-based navigation, patient registration, appointment scheduling, front-desk check-in, doctor encounter documentation (EHR), treatment chain linking, invoicing, and manual payment collection.
- **Stable**: Tenant isolation (clinic-by-clinic) and global RBAC, including per-clinic customization of shared system roles (added 2026-07-02 — see `CHANGELOG.md`).
- **Stable**: Async calendar sync with retry/backoff (added 2026-07-03) — appointment mutations no longer block on Google Calendar API calls.
- **Stable**: Webhook replay dashboard, Doctor iCal subscriptions, Clinic Admin subscription self-upgrade (all added 2026-07-03).
- **Stable**: Backend pytest suite for `test_iter32_website_cms.py` and `test_iter33_appointment_regression_webhook_replay.py` — both had failing tests going into Codex handover prep (a pytest-xdist race condition and a missing env-var default respectively); root-caused and fixed 2026-07-03, plus a general `tests/conftest.py` hardening (env-var loading + login-response caching) that stabilizes the whole `tests/` folder against cross-file login-rate-limit collisions. See `CHANGELOG.md` "Session N+3".
- **Fixed**: An RBAC lockout bug in `permissions.py::get_effective_permissions()` — a user whose `user_roles` rows all pointed to a deleted role document got zero effective permissions instead of a fallback resolution. Found live on a seeded doctor account during regression testing, fixed 2026-07-03.
- **Pending**: Frontend integration for online payment gateways (Stripe/Razorpay checkout UI). The backend webhook processing, intent generation, and replay routes exist and are tested, but no frontend checkout flow is wired up yet — the current self-upgrade flow changes the plan immediately and settles payment by invoice, matching how Super Admin already managed plans manually.
- **Deferred (explicit user request, 2026-07-03)**: ~93 non-critical React hook dependency warnings remain unaddressed.
- **Known backlog item (not a regression)**: running the entire ~30-file legacy `tests/` folder in one `pytest` invocation can still occasionally hit the production login rate limiter (10 attempts/60s/IP) on a cold cache — this was never previously validated as a full-suite run (each past session only ran its own new file(s)). See `CHANGELOG.md` "Session N+3" for the mitigation already in place and what a full fix would require.

## How to Test the App
1. Use the provided seed script `/app/backend/seed_manual_testing_env.py` to reset the database to a clean, deterministic state.
2. The global testing password for seeded accounts is `MediGenie@Test2026!`.
3. Seeded accounts include:
   - `superadmin1@medigenie.in` (Super Admin)
   - `clinicadmin1@medigenie.in` (Clinic Admin)
   - `doctor1@medigenie.in` (Doctor)
   - `receptionist1@medigenie.in` (Front Desk)
4. Execute the Python script `/app/test_workflow.py` (if present) to run a simulated end-to-end API test.

## Important Files to Understand First
1. `/app/backend/models.py`: Contains the entire database schema logic.
2. `/app/backend/permissions.py`: Explains exactly who can do what.
3. `/app/frontend/src/App.js`: Maps out the frontend routing and protected route wrappers.
4. `/app/backend/integration_engine.py`: Crucial to understand if you intend to touch any 3rd party API (Payments, SMS, Email). DO NOT hardcode API requests in routes; always use this engine.

## Warnings Before Making Changes
- **Tenant Isolation**: Every database query in the backend *must* include `clinic_id: user["clinic_id"]` unless it's a super-admin route. Failing to do this causes massive data leaks between competing clinics.
- **Authentication**: The frontend uses `sessionStorage` strictly. Do not switch to `localStorage` due to XSS vulnerability risks.
- **State Spreading**: When updating MongoDB documents or React state, ensure you do not inadvertently overwrite critical status flags by spreading objects out of order (e.g. `{ status: "Completed", ...form }` is wrong; it should be `{ ...form, status: "Completed" }`).

## Suggested Order for Future Development
1. Wire up the Frontend Payment Gateway (Stripe/Razorpay Elements/Checkout) on top of the existing `change-plan` + `payment/create-order`/`verify` backend endpoints, so plan upgrades (and other paid actions) can collect payment synchronously instead of settling by invoice.
2. Address the ~93 React Hook dependency warnings in the console to pay off technical debt (explicitly deferred by the user in the 2026-07-03 session).
3. Build the Document Upload feature in Patient 360 (currently a placeholder).
4. Consider a "Preview as visitor" button inside the Website CMS so admins can see live public-site changes without leaving the dashboard.

## Read This First: `CHANGELOG.md`
`/app/docs/CHANGELOG.md` records every feature-level change session-by-session with the exact files touched and the reasoning behind non-obvious design decisions (e.g. why editing a system role creates a clinic-specific override instead of mutating it in place). Read it before making structural changes to RBAC, the Website CMS, or subscriptions — it also documents a tenant-isolation gap that was found and fixed in subscription endpoints, which is a useful example of the kind of bug class to watch for elsewhere.