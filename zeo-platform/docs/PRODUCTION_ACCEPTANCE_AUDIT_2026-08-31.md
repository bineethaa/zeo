# Production acceptance audit — 31 August 2026

## Decision

**HOLD: deployment parity is verified, but full production workflow acceptance has not passed.**

The deployed application matches release `8367bce672ffbb9f46a397d35ce2056d3ad6bd4e`. Local repository HEAD is documentation commit `c1f1b6e50eb76f0558a52455d902aa9c6b52d3e3` on `Deployment`. Matching application files does not mean matching database configuration or successful end-to-end workflows.

This audit used production browser inspections, authenticated API GET requests, minimal database projections/counts, source review and isolated tests of the production image. No patient, appointment, encounter, prescription, invoice, payment, account-linkage or service-assignment records were intentionally changed. Logins can create authentication/audit activity. Temporary test containers were run with automatic removal; production containers were not restarted.

## Blocking findings

### P1 — Doctor read access does not consistently fail closed

- Production QA doctor has no linked doctor profile.
- Its `/api/visits/today` and `/api/visits/options` correctly return 403; `/api/clinic/appointments-x` returns an empty list.
- The same account receives HTTP 200 with **9 appointments**, **6 encounters** and **2 prescriptions** from legacy `/api/appointments`, `/api/encounters` and `/api/prescriptions` respectively.
- `backend/routes/appointment_routes.py:67`, `backend/routes/encounter_routes.py:381` and the prescription-list handler only add a doctor restriction if a profile is found. If it is absent, the query remains clinic-wide.
- The legacy appointment-list handler also applies a caller-supplied `doctor_id` after the doctor restriction. This overwrite is confirmed in source, but was not exercised against another doctor's production records. Its analogous patient-filter overwrite also requires a focused permission regression test.
- Required remediation: centralize fail-closed role/profile scoping; prevent request filters from overriding self-scope; add missing-profile and cross-doctor/cross-patient tests before deployment.

### P1 — Production has no doctor-service assignments

Read-only database comparison:

| Configuration | Local Docker database | Production database |
| --- | ---: | ---: |
| Doctor-service assignment documents | 6 | 0 |
| QA doctor linked doctor profiles | 1 | 0 |
| QA patient linked patient profiles | 1 | 0 |

- Reception and clinic-admin `/api/visits/options` return 8 patients, 4 doctors and 4 services, but **zero doctor-service assignments**.
- In the reception booking browser form, selecting General Consultation or Follow-up Consultation leaves the doctor selector empty.
- The frontend explicitly filters doctors using those assignments (`frontend/src/lib/bookingOptions.js` and `frontend/src/pages/reception/ReceptionPages.jsx`). This is not a selector-normalization failure: its source collection is empty.
- Appointment and follow-up conversion forms relying on the same options cannot be accepted until service mappings are configured.
- Do not copy the local database into production. Confirm the intended doctor/service/fee mappings, then apply only approved configuration changes.

### P1 — QA doctor and patient accounts lack production profile links

- `doctor1@medigenie.in` logs in but has no corresponding `doctors.user_id` link. Doctor dashboard queue, Patient 360 booking options and walk-in options are blocked.
- `patient1@medigenie.in` logs in but has no corresponding `patients.user_id` link. `/api/clinic/patients-x/me` returns 404; the patient-portal Patient 360 regression fails for that reason.
- The equivalent local accounts each have the expected link. Production deployment preserved the existing database; it did not migrate local QA fixtures.
- These observations concern these QA accounts, not every doctor or patient account.
- Required decision: identify approved existing records to link, or authorize isolated production QA profiles. Never infer a real patient's identity or assign a doctor automatically.

### P2 — Rescheduled appointments expose a stale encounter-start action

- Doctor My Appointments rendered a Rescheduled row with “Start encounter.”
- `frontend/src/pages/doctor/DoctorPages.jsx:265` excludes Completed, Cancelled, No Show and Expired, but not Rescheduled.
- The newer appointment module treats Rescheduled as terminal; the visit check-in guard (`backend/routes/visit_routes.py:287`) does not include it, and the Today queue exclusion also omits it.
- The action was **not submitted** on production. The UI defect and inconsistent guards are source-confirmed; no claim is made that an actual duplicate consultation was created.
- Required remediation: use one consistent terminal-status policy across list, queue, check-in and encounter-start paths, with regression coverage.

### P2 — Setup checklist reports complete despite blocked booking

- Production `/api/clinic/setup-checklist` returns 6/6, 100% for the QA clinic.
- `backend/services.py:5` checks independent counts of doctors, services and availability, but not an actual bookable doctor-service combination.
- Required remediation: check linked, active doctor/service/schedule combinations and provide an actionable setup warning.

## Deployment evidence

- Backend release staging versus deployed source comparison found no differences after excluding environment/configuration, storage and generated files.
- Fourteen changed backend runtime files were also hash-compared between deployed source and the running container; they matched.
- Production backend image: `sha256:0c0084b746712509c84549864d06d186b61bf3712675f9063949285b97553292`.
- Backend remained running with **zero restarts** at the final check.
- Prior checks in this audit recorded healthy database/readiness/encryption status, anonymous protected requests returning 401, and correct approved-origin CORS behavior.
- Fresh public HTTP downloads confirmed all three frontend resources returned HTTP 200:

| Resource | SHA-256 |
| --- | --- |
| `/` | `62dd93d5c752c29722cbe34624ee327b1d47f977482978dfa669d39730d9bec1` |
| `/static/js/main.f63b35c6.js` | `56b04552378c8fc127b9726b12a36c01c4a3e29401c3a9765ea927a441f8bedc` |
| `/static/css/main.c0aa5943.css` | `9222dcf7b1daa3db24ee6c26a09d240081aafae6800c51bd670c5d14a49ef3cf4` |

The HTML and JavaScript hashes match the staged production build. The JavaScript contains `https://api.medigenie.in` and does not contain the checked localhost API addresses (`http://localhost:8000`, `http://localhost:8001`). The earlier incorrectly configured frontend build is not the active release.

## Module acceptance coverage

| Area | Evidence and result | Remaining acceptance work |
| --- | --- | --- |
| Landing, mascot, public directories, clinic profile | Production pages rendered; current landing and login rechecked | Booking submission and contact-only production scenario not completed |
| Doctor dashboard / Today | Latest UI present; queue rejects unlinked QA account correctly | Link approved QA profile and execute complete journey |
| Reception Today / walk-in | Queue HTTP 200; options load; one existing clinically-complete visit visible | No new walk-in/check-in submitted; existing activity is not audit-created evidence |
| Staff appointment booking | Searchable patient form present; service selection reproduced empty doctor list | Configure approved service assignments and test saved booking |
| Patient search | Mobile-number search narrowed the visible patient list; searchable booking inputs present | Large-data pagination, all selector surfaces and performance not certified |
| Appointment filters | Doctor patient/service/status/date filters present; admin expanded filters exist in source | Admin date filters were collapsed in browser; full filter combinations not exercised |
| Encounter filters | Patient/service/status/from/to controls observed | Save/start flows and all filter combinations not completed |
| Patient 360 | Clinical summary, chains and quick actions render; doctor/reception count regressions pass | Patient portal blocked by missing profile; quick actions blocked for QA doctor |
| Follow-up continuity | Reception confirmation/channel/notes modal opened; list APIs return 200 | Confirmation cancelled without recording patient agreement; conversion not submitted |
| Consultation-only controls | Doctor page renders control only for `consultation_mode === 'online'`; no control observed on in-person rows | Actual provider join and complete terminal-state matrix not tested |
| Invoices | Doctor/reception/admin lists load, readable patient/branch names observed | No production invoice issuance, payment, tax, refund or product/service posting performed |
| Seven vitals, clinical completion and locking | Deployed source and earlier local evidence exist | No production clinical writes/reload/locking journey executed |
| Automatic Expired policy | Expired rows observed; production-image unit test passed | No forced production clock/status changes; manual No Show transition not submitted |
| Doctor-specific fee | Production-image custom-fee/fallback unit test passed | Live custom-fee booking blocked by missing assignments |
| Patient portal | Login/dashboard HTTP 200; profile HTTP 404 | Full patient journey blocked |
| Super admin / plans / API documentation | Login plus overview, clinics, plans and API-spec GET requests return HTTP 200 | Browser management actions, impersonation start/stop and plan changes not executed |
| Patient tagging / earlier updates | Existing deployed code is not equivalent to behavior certification | No tag mutation or complete historical-feature regression performed in this audit |

Reception access to the admin-only setup checklist returned 403 as expected. An initial audit probe used nonexistent `/api/visits` and returned 404; it was corrected to `/api/visits/today`. That probe error is not an application defect.

## Automated test interpretation

- Earlier in this audit, the isolated five-test unit subset passed after supplying disposable environment settings.
- Production-targeted, read-only Patient 360 integration tests: **2 passed, 1 failed**. The failure is the QA patient's missing profile (404), not a counts mismatch.
- Final rerun of `tests/test_business_policies.py` inside the production image: **2 passed**, one dependency deprecation warning. It used a disposable JWT secret and fake data; it did not connect to or update the production database.
- Initial isolated-container attempts failed test collection due to missing environment variables; an attempt to run integration tests without a test API failed connection checks. These harness failures were not production outages, and the corrected runs are distinguished above.
- Earlier local reports of 92 passing backend checks, eight focused checks and two frontend checks are historical local evidence, **not a full production rerun**. Counts overlap and must not be added together.

## Security and operational follow-up

- All five documented QA-role accounts, including super admin, successfully authenticate on production with the documented shared QA credential. Arrange controlled rotation/disablement of demo access before real-patient use; do not change credentials during a read-only audit.
- Backend and database published-port exposure was observed earlier. Verify intended firewall restrictions; no external reachability/security scan was performed here.
- Existing deployment rollback archives were retained. The Mongo backup received a restore **dry run**, not a completed restore into an isolated database. It is not evidence of a fully tested recovery, and the archive was not encrypted by the backup command.
- No payment, SMS/email/WhatsApp delivery, calendar/provider integration, load test, exhaustive security test or disaster-recovery drill was completed.
- The current browser is at the production sign-in page. Further authenticated browser testing requires user sign-in or explicit confirmation before entering the QA credentials. No browser authentication was injected through storage or hidden APIs.

## Safe next sequence

1. Authorize and implement the clear code fixes: fail-closed access, immutable role scope, Rescheduled guards and accurate setup readiness. Test locally with isolated fixtures.
2. Confirm the production QA doctor/patient identities and service mappings, or authorize isolated QA fixtures. Back up before approved changes; never replace production data with local seeds.
3. Deploy only reviewed fixes and approved configuration changes, preserving rollback checkpoints.
4. Execute controlled synthetic journeys for online/call booking, reception check-in, doctor-direct check-in, walk-in, new versus continuing treatment, seven vitals, close versus follow-up, invoice draft/issue and patient visibility. Obtain approval for each production write/notification-sensitive journey.
5. Re-run permission, filtering, pricing, terminal-state and role-specific regressions, then issue a new acceptance decision. Pharmacy remains excluded by the user's decision.

This report records known passes, failures and untested areas. It does not certify that every module is bug-free or that production is ready for unrestricted live use.
