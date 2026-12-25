# API Documentation

The backend exposes a comprehensive RESTful API under the `/api` prefix. Due to the size of the application, this document highlights the primary domains and patterns. For complete route definitions, refer to `/app/backend/routes/`.

## Authentication (`/api/auth`)
- `POST /api/auth/login`: Authenticates user and returns JWT.
- `GET /api/auth/me`: Returns current user profile and effective permissions.
- `POST /api/auth/register-clinic`: Public clinic self-signup — creates a new `clinics` doc + a `clinic_admin` user in one call, seeds a trial subscription.
- `POST /api/auth/google/session`: Emergent-managed Google Sign-In exchange. Frontend redirects the browser to `https://auth.emergentagent.com/?redirect=<origin>/auth/callback`; the callback page reads `#session_id` from the URL fragment and POSTs it here. Backend calls Emergent's session-data endpoint (`GoogleOAuthService`) to resolve the Google-verified email/name/picture, then either logs in an existing user or auto-provisions a new `patient` (no `clinic_id`) if `patient_portal_signup_enabled`. Returns a `session_token` set as an `httpOnly`, `secure`, `samesite=none` cookie (7-day expiry, tracked in the `user_sessions` collection) — this is a *separate* auth mechanism from the JWT Bearer flow used everywhere else, gated end-to-end by `GoogleOAuthService.signin_enabled()`/`patient_portal_signup_enabled()` feature flags (Super Admin controlled).
- `POST /api/auth/logout`: Clears the session (works for both the JWT Bearer and the Google-session-cookie flow).

## Appointments (`/api/appointments`, `/api/clinic/appointments-x`)
- `GET /api/appointments`: Fetches appointments, filterable by date, doctor, status.
- `POST /api/appointments`: Creates a new appointment.
- `POST /api/clinic/appointments-x/{id}/check-in`: Transitions status to "Checked In" and automatically creates a draft `Encounter`.
- `PATCH /api/appointments/{id}/status`: Manual status override.
- `GET /api/appointments/public/slots`, `GET /api/appointments/slots`, and `GET /api/clinic/slots/available`: Public and staff slot surfaces backed by the same schedule engine.
- `POST /api/appointments/public/book` and `POST /api/appointments`: Online and staff booking; both reject times outside configured working blocks.
- `POST /api/clinic/appointments-x/{id}/reschedule` and `POST /api/appointments/{id}/patient-reschedule`: Rescheduling paths that revalidate the requested time against current availability.

Doctor schedules store `periods: [{start_time, end_time}, ...]`. Gaps between non-overlapping periods are unavailable and function as unlimited breaks. The shared engine also subtracts leave, blocked slots, buffers, daily limits, and cross-branch conflicts. Follow-up conversion (`POST /api/clinic/followups-x/{id}/convert`) uses the same slot validator.

## Encounters (`/api/encounters`)
- `POST /api/encounters`: Starts an encounter (changes status to `in_consultation`).
- `GET /api/encounters/{id}`: Retrieves encounter details alongside prescriptions, patient, and doctor info.
- `PATCH /api/encounters/{id}`: Updates notes, vitals, diagnosis, and allows closing the encounter by passing `status: "Completed"`.

## Billing (`/api/billing`)
- `POST /api/billing/invoices`: Creates a new invoice from a completed encounter.
- `POST /api/billing/invoices/{id}/payments`: Records a payment and updates the invoice balance.

## Admin & Platform (`/api/admin`)
- `GET /api/admin/dashboard-stats`: Global SaaS statistics.
- `GET /api/admin/encounters?clinic_id=X`: Retrieves encounters for a specific clinic (Super Admin only).
- `POST /api/admin/clinics`: Registers a new tenant.

## Public & Clinic Websites (`/api/public`, `/api/clinic/website`)
- `GET /api/public/website/{slug}`: Hydrates the dynamic public clinic website, gathering active services, doctors, gallery, and configuration logic.
- `PATCH /api/clinic/website`: Allows Clinic Admins to update their website theme, colors, SEO, and layout configurations.
- `POST /api/clinic/website/publish`: Commits the draft state of a site to production visibility.
- `PATCH /api/clinic/website/pages/{id}` / `DELETE /api/clinic/website/pages/{id}`: Edit page `content_json` (Hero/About text, section headings) or remove a page.
- `PATCH|DELETE /api/clinic/website/faqs/{id}`, `/testimonials/{id}`: Full CRUD (previously Add-only).
- `GET|POST|PATCH|DELETE /api/clinic/website/gallery`: Clinic photo gallery (base64 upload, max 5MB, served from `/static/website_gallery/`).

## RBAC (`/api/rbac`)
- `GET /api/rbac/roles`: Lists roles visible to the caller (Super Admin sees all; Clinic Admin sees their own custom/override roles + un-overridden global system templates).
- `PATCH /api/rbac/roles/{id}`: Edits a role. Editing a *global* system role as a non-super-admin auto-creates (or updates) a clinic-specific override instead of mutating the shared template — see `CHANGELOG.md` for the full tenant-isolation design. `slug == "super_admin"` is permanently blocked.
- `DELETE /api/rbac/roles/{id}`: Deletes a custom role, or "resets to default" a clinic's own override of a system role (global templates cannot be deleted).
- `GET /api/rbac/me/effective`: Returns the caller's fully-resolved effective permission set.

## Calendar Sync & Doctor iCal
- Calendar sync (create/update/cancel appointment) is now async — see `enqueue_calendar_sync()` in `calendar_sync_worker.py`. No dedicated API surface; it's triggered internally by appointment mutations.
- `GET /api/integrations/google/calendar/sync-jobs/{doctor_id}`: Recent sync job history for a doctor (clinic-scoped visibility).
- `GET /api/clinic/doctors-x/{doctor_id}/ical-token`: Get-or-create a doctor's private calendar subscription token.
- `POST /api/clinic/doctors-x/{doctor_id}/ical-token/regenerate`: Rotates the token (invalidates old subscriptions).
- `GET /api/public/calendar/{doctor_id}/{token}.ics`: Unauthenticated `.ics` feed of the doctor's upcoming appointments.

## Webhook Events (`/api/admin/webhooks`, Super Admin only)
- `GET /api/admin/webhooks/events`: List Stripe/Razorpay webhook events (filters: `provider`, `status`).
- `POST /api/admin/webhooks/events/{id}/replay`: Re-processes a `status: "failed"` event using its stored payload.

## Subscriptions & Plans (`/api/subscriptions`)
- `GET /api/subscriptions/plans`: Active, publicly-visible plan catalog (excludes private/internal tiers) — used by Clinic Admin self-upgrade.
- `GET /api/subscriptions/clinic/{clinic_id}`: Current subscription + effective features. Tenant-gated — non-super-admins may only query their own `clinic_id`.
- `POST /api/subscriptions/clinic/{clinic_id}/change-plan`: Switches plan (Clinic Admin self-service or Super Admin on behalf of a clinic). Tenant-gated.
- `POST /api/subscriptions/clinic/{clinic_id}/payment/create-order` / `/payment/verify`: Optional payment collection on top of a plan change. Tenant-gated.
- `GET /api/plans/public`: Marketing plan catalog. Includes `branch_limit`, sourced from `limits.branches`; `null` means unlimited.

## General Patterns
- **Auth Headers**: `Authorization: Bearer <token>`
- **Response Format**: Mostly direct JSON objects or arrays. Errors return `{"detail": "Error message"}` with appropriate HTTP status codes (400, 401, 403, 404).
