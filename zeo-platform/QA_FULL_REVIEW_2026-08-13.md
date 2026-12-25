# MediGenie Full Workflow QA Review

## Remediation status — 2026-08-13

The release-blocking issues found in this review have been remediated in the local workspace. The final combined verification gate passes **37 backend tests**, including clinical record integrity, patient scoping, billing/refund integrity, RBAC, role overrides, tenant isolation, and website CMS behavior. The frontend production build succeeds without warnings.

Completed repair modules:

- Clinical safety and privacy: patient-scoped follow-ups, terminal encounter guards, immutable closed encounters, doctor-owned consultation transitions, and minimum close requirements.
- Clinic onboarding and RBAC: canonical role assignments for newly created admins, doctors, and receptionists; authoritative seed permissions; safe one-time temporary credentials.
- Patient and reception: repaired patient booking, live clinic discovery, secure cancellation/rescheduling, usable booking selectors, explicit error/loading states, and doctor-owned clinical completion.
- Doctor workflow: prescription rendering, functional follow-up and chain actions, enriched Patient 360 clinical history, corrected doctor names and chain metadata.
- Platform/CMS: CMS upsert/publish/SEO persistence, retryable error screens, dynamic local webhook URLs, consistent trial messaging, and shared-clinic login rate limiting that counts failed—not successful—sign-ins.
- Documents: secure tenant/patient-scoped upload, authenticated download, visibility controls, soft deletion, audit logging, file signature/type/size validation, and persistent private Docker storage.
- Billing/output: validated payments and refunds, overpayment prevention, concurrency-safe invoice numbering, corrected Patient 360 totals, and safely escaped Print / Save PDF output.
- Accessibility/quality: accessible names for icon controls, human-readable statuses, secure credential guidance, and resolved React hook dependency warnings.

This status records code and automated regression completion. External payment-provider sandbox certification and a formal cross-browser/device matrix remain deployment-environment checks; no real provider transaction was performed during local QA.

**Date:** 2026-08-13
**Environment:** Local Docker (`frontend:3000`, `backend:8001`, MongoDB)
**Method:** Role-play UI testing, direct API verification, database evidence checks, browser console review, and repository pytest suites.

## Executive assessment

The core product concept is strong and a substantial portion of the operational lifecycle works: public booking can create a patient and appointment, reception can check in a patient, doctors can persist encounter notes and prescriptions through the API, closing an encounter can synchronize appointment state and create a treatment chain, and billing supports invoices and partial payments.

The application is **not ready for production clinical use**. The review confirmed two critical clinical-integrity defects, multiple onboarding blockers, broken patient/reception booking screens, missing clinical safeguards, and error handling that can show a blank page or a false empty clinical history. The highest-risk issue is cross-patient follow-up information appearing inside the wrong patient's encounter.

## Test coverage

### Roles exercised

- Super Admin
- Newly onboarded Clinic Admin
- Existing Clinic Admin
- Doctor
- Receptionist
- Patient
- Public/unauthenticated visitor

### Lifecycle exercised

1. Super Admin login and platform navigation.
2. New clinic creation with primary administrator.
3. Clinic Admin login and onboarding checklist.
4. Doctor, service, working-hours, and staff onboarding attempts.
5. Public clinic discovery and appointment booking.
6. Patient creation and portal review.
7. Reception queue, check-in, and consultation handoff.
8. Doctor encounter, notes/problems, prescription, treatment chain, close, follow-up surfaces.
9. Invoice generation and partial payment.
10. Patient 360, reports, subscriptions, CMS, integrations, webhook, iCal, RBAC, and tenant isolation.

## Critical findings

### QA-001 — Cross-patient PHI appears in an encounter

**Severity:** Critical / release blocker
**Area:** Doctor encounter, follow-up chain, privacy

An encounter for the QA patient displayed Patient 1's follow-up (`Blood pressure review`, due 2026-08-18). The frontend calls the legacy `/followups?patient_id=...` route, while that backend route ignores the `patient_id` filter. Correct patient-scoped endpoints already exist.

**Risk:** A clinician can make a decision using another patient's care plan. This is a confidentiality breach and a clinical-safety risk.

**Required fix:** Replace the legacy call with the patient-scoped/followups-x endpoint, enforce `patient_id` in the backend, add cross-patient negative tests, and audit every clinical enrichment query for tenant and patient scope.

### QA-002 — Completed encounters can be reopened

**Severity:** Critical / release blocker
**Area:** Encounter lifecycle integrity

A completed appointment still showed `Start encounter`. Posting `/api/encounters` for it reused the existing completed encounter ID and changed its status back to `in_consultation` instead of rejecting the request.

**Risk:** Finalized clinical documentation can be silently reopened, undermining record integrity, billing state, and auditability.

**Required fix:** Backend terminal-state guard, immutable close metadata, explicit amendment workflow, UI action suppression, and regression tests for every terminal appointment/encounter state.

### QA-003 — Fresh Clinic Admin onboarding is permission-blocked after manual seed

**Severity:** Critical onboarding blocker
**Area:** RBAC, clinic onboarding

The manual seed recreates the global Clinic Admin role with only 14 view-heavy permissions. A newly created admin cannot create doctors or services, and the UI hides those actions despite the onboarding checklist instructing them to do so. The current permission catalog contains the missing permissions, and an API restart refreshes the role.

**Required fix:** Make `seed_manual_testing_env.py` seed roles through the authoritative catalog, assign `user_roles` during clinic/admin creation, and add a fresh-clinic smoke test that creates a doctor, service, and receptionist without restarting.

## High-severity findings

### QA-004 — Patient booking route crashes

`/patient/book` produces a blank/error page because `PatientBookAppointment` references `useNavigate` without importing it. This breaks the primary booking CTA for signed-in patients.

### QA-005 — Receptionist booking form is unusable

Patient, service, and doctor options render as blank/malformed values (`•`, `— ₹ ( min)`, `—`). The DOM places a `<span>` inside `<option>`, which is invalid and triggers a React hydration/runtime warning.

### QA-006 — Login validation errors crash React

Clinic creation accepts an email using a reserved test domain, but login validation returns FastAPI structured error objects. The frontend attempts to render those objects directly, causing `Objects are not valid as a React child` and a development overlay instead of a useful message.

### QA-007 — Clinical close has no minimum documentation safeguards

A doctor can close a `waiting_for_doctor` encounter without starting it and with no vitals, observations, chief complaint, or diagnosis. The appointment becomes completed.

### QA-008 — Prescription creation succeeds but rows render blank

Prescription documents contain `items[]`, but the encounter table treats the returned document as one medication item. Both seeded and newly created prescriptions displayed blank rows.

### QA-009 — Follow-up and treatment-chain actions are nonfunctional

`Add Follow-Up`, `View Chain Details`, and `Initial Encounter` buttons produced no navigation, modal, or API call. Treatment-chain cards also have no usable detail action.

### QA-010 — Reception can bypass clinical workflow

Reception can move a checked-in appointment to `In Consultation` and is then offered `Complete`, without doctor documentation. Completion should be doctor-owned or require a completed encounter.

### QA-011 — Public booking does not establish patient portal access

Public booking creates a patient record, but there is no patient account activation/password-claim workflow. The login page only advertises clinic registration.

### QA-012 — Staff creation paths have inconsistent security

Users → Add Receptionist rejects the operation as permission escalation, while Staff → Add Receptionist succeeds and assigns the shared password `password123`, displayed in the UI.

### QA-013 — Network failures become blank pages or false empty clinical states

Uncaught Axios `Network Error` overlays occurred across patient, receptionist, doctor dashboard, billing, and treatment-chain screens. Some pages displayed zero/empty history despite records existing, then showed data after a tab toggle.

## Medium-severity workflow and data issues

- Patient dashboard suggests nonexistent `/clinic/sunrise`; no usable clinic-discovery UI is exposed although the public clinics API returns clinics.
- No patient-facing cancellation or reschedule controls; receptionist Today's Queue also lacks these exception workflows.
- Doctor Patient 360 lacks Encounters, Prescriptions, Vitals, Notes, and Timeline despite the doctor having the relevant permissions.
- Doctors cannot review their own configured schedule (`doctor_schedules.view` missing); the doctor UI has no proper schedule/calendar/queue view.
- Doctor schedule `Copy to all` copied working flags/duration but not entered start/end values, creating seven invalid working days.
- Service creation displayed both `Failed` and `Created` simultaneously even though creation succeeded.
- Clinic creation showed success while also reporting `Failed to load clinic` in an independent admin review.
- Clinic CMS and Plan pages can remain forever at `Loading...` after permission/API failure rather than showing an error.
- Website publish returns public `mode: basic` when the test expects `advanced`.
- SEO PATCH returns success, but `seo_title`/`seo_description` are absent on read-back.
- Receptionist Patient 360 totals show ₹0 billed/paid/due while the invoice table shows a paid ₹700 invoice.
- Doctor name enrichment shows `Unknown` in appointment/follow-up views and `Dr. Dr. Asha Rao` in encounters.
- Treatment-chain initial consultation date uses patient creation time instead of encounter time; follow-up doctor is a placeholder.
- Public clinic header renders `Email not provided` instead of omitting an absent field.
- Patient Documents is explicitly under construction.
- Internal IDs are exposed instead of a clinic-facing MRN; no duplicate-patient warning/merge flow was found.
- Subscription detail exposes contradictory actions (for example Reactivate while already active/trial).
- Super Admin/Clinic Admin doctor counts use inconsistent entity semantics.
- Local integration webhook URLs point to a stale Emergent preview host.
- Several icon-only buttons have no accessible names.
- Landing copy says both 14-day trial and 7-day Starter trial.

## Verified working behavior

- Super Admin, Clinic Admin, Doctor, Receptionist, and Patient seeded logins.
- Role-specific navigation and Clinic Admin redirect away from Super Admin UI.
- Super Admin API rejects Clinic Admin access.
- Cross-clinic patient access was rejected/not found.
- Public booking flow can select clinic/service/doctor/date/slot, capture patient details and consent, and create an appointment.
- Reception queue receives the booking; check-in persists and creates/updates encounter flow.
- Doctor encounter notes/problems persist.
- Prescription creation API persists medication details.
- Closing an encounter synchronizes appointment completion and can create a treatment chain.
- Invoice creation and ₹200 partial payment correctly produced Partial status.
- Doctor iCal feed returns valid `text/calendar`; cross-doctor token access is rejected.
- Subscription tenant guards reject cross-clinic access.
- CMS FAQ/gallery CRUD and tenant isolation mostly passed.
- Web/API health and Docker persistence remained stable throughout testing.

## Automated test results

### Full repository suite

- Collected: **920**
- Passed: **170**
- Skipped: **89**
- Failed: **163**
- Errors: **499**
- Duration: approximately 7m42s

These numbers are not 662 independent product regressions. The suite repeatedly hit the production login limiter (10 attempts/60 seconds/IP); fixture failures then cascaded through hundreds of tests. Several tests also rely on mutable shared records and historical credentials.

### Focused handover regression batch after clean seed/cache reset

- Passed: **30**
- Failed: **2**
- Blocked by login-rate-limit setup errors: **19**

Confirmed failures:

1. Published advanced website returned public `mode: basic`.
2. SEO update returned success but values were missing on GET.

The passing portion covered appointment/calendar worker behavior, subscription tenant guards, cross-doctor iCal restrictions, gallery/FAQ CRUD, and CMS isolation.

## Recommended remediation order

1. Fix QA-001 cross-patient PHI leak and audit patient-scope enforcement.
2. Fix QA-002 encounter terminal-state integrity and introduce controlled amendments.
3. Fix fresh-clinic RBAC/role assignment and remove shared `password123` creation path.
4. Restore patient/reception booking screens and add contained error boundaries.
5. Enforce doctor-owned clinical transitions and minimum close requirements.
6. Repair prescriptions, follow-up actions, treatment-chain detail, and Doctor Patient 360.
7. Build patient account activation plus cancellation/reschedule workflows.
8. Standardize API error normalization and loading/error/empty states.
9. Repair CMS mode/SEO persistence and stale integration URLs.
10. Rebuild test authentication so full-suite runs do not exercise the production rate limiter; isolate mutable test data by module/worker.

## Exit criteria before production

- Zero cross-patient or cross-tenant disclosure tests failing.
- Terminal encounters cannot reopen outside an audited amendment workflow.
- A brand-new clinic can onboard staff, doctor, service, schedule, and booking without restart/manual DB repair.
- Patient and receptionist booking paths render and submit successfully.
- Reception cannot close a clinical encounter.
- Encounter close requires documented minimums or an explicit, audited exception.
- Full regression suite runs deterministically without 429 cascades.
- No uncaught browser errors on critical role workflows.
