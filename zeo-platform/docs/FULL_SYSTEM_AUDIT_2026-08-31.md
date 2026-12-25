# Full-system audit — 31 August 2026

## Decision: production acceptance completed with stated limits

The two audit fixes are committed, pushed and deployed. Authenticated browser acceptance passed for the dedicated doctor, receptionist, clinic-admin and patient QA roles. A patient-side terminal-status action inconsistency found during browser acceptance was corrected in commit `ca58a3d`, deployed to Hostinger, and reverified live. Real external-provider settlement/delivery, load testing and a live super-admin journey remain outside this acceptance; do not describe the application as mathematically bug-free.

## Production acceptance addendum

- Backend application fix release: `f029f59`; verification-script commits: `0783924` and `fd4e4a6`.
- Patient terminal-appointment UI fix: `ca58a3d`.
- Live backend health/readiness: HTTP 200; container restart count remained zero.
- Live security regression: patient access to both legacy staff-doctor endpoints returns 403; the public doctor directory remains available.
- Live webhook replay regression: unmatched tenant/provider transaction remains Failed; correctly matched synthetic transaction reaches Processed; synthetic records were removed after the test.
- Browser acceptance: doctor daily queue, appointments, encounters, treatment chains, Patient 360 directory and billing loaded; doctor rescheduling displayed only availability-derived slots.
- Browser acceptance: reception daily queue, searchable appointment patient selection, service/doctor effective fee, availability-driven date/slot area, Patient 360 directory and billing loaded.
- Browser acceptance: clinic-admin appointments, encounters, doctors, services, follow-ups, patients, billing and reports loaded. Appointment filters include patient search, status, source, doctor, service and date range.
- Browser acceptance: patient booking, Health Record/Patient 360, appointments, encounters, prescriptions and invoices loaded. Historical Rescheduled rows no longer expose Reschedule, Cancel or online-join controls; Scheduled/Confirmed rows remain actionable.
- Browser console errors during the final role checks: none.
- Active Hostinger asset: `static/js/main.01ebfee9.js`, built with `https://api.medigenie.in` and without a localhost API endpoint.
- Hostinger rollback checkpoint: `/home/u277106413/deployment-backups/20260831T111900Z-ca58a3d/frontend-public-html.tar.gz` (SHA-256 `dce96b1dfb7145a3393a4024cad448fce6b088c902a8b9b21d0ebd0b955a127b`).

## Bounded load and super-admin acceptance addendum

- Authenticated live super-admin pages verified read-only: Overview, Clinics, Applications, Platform Users, Patients, Encounters, Renewals & Payments, Audit Logs, Webhook Events, Reports, Settings, API Documentation and Pricing Plans.
- Final browser console errors: none. Destructive controls, impersonation, plan changes, user resets/deactivation and webhook replay were intentionally not submitted.
- Production load probe mixed four public GET endpoints with four authenticated super-admin GET endpoints and reused one QA session token per stage.
- 1-worker baseline: 9 requests, 0 failures, p50 176.04 ms, p95 197.09 ms.
- 5-worker stage: 128 requests, 0 failures, p50 187.74 ms, p95 245.23 ms, p99 1212.39 ms.
- 10-worker stage: 377 requests, 0 failures, p50 184.49 ms, p95 249.63 ms, p99 1219.40 ms.
- Post-load backend state: running, zero restarts, health HTTP 200 in 41 ms. Snapshot usage was 0.26% CPU and 82.93 MiB RAM for the backend; MongoDB was 0.42% CPU and 121.5 MiB RAM.
- This is a bounded baseline up to ten concurrent workers and approximately 8.36 achieved requests/second, not a breaking-point, soak, write-path or payment-provider capacity test.
- Reusable bounded harness: `backend/tests/manual_live_read_load.py`. Credentials are supplied only via environment variables and are not stored in the script.

## Method and safety

Reviewed the master Doctor/Reception workflow plan and application route inventory: 316 API paths, 394 operations, 33 module tags. Executed the complete backend test directory, a clean current acceptance selection, additional CMS/integration suites, all frontend tests and live read-only checks.

Broad mutation tests ran only on copies of the local demo database in an internal Docker network with no external-provider connectivity. Neither the user-facing local database nor production clinical/financial data was used for those mutations. Live testing used only the four dedicated QA logins and GET requests; login/audit activity is expected. Production was not restarted or modified in this audit.

## Results

| Test group | Result | Interpretation |
| --- | --- | --- |
| Entire historical backend directory | 301 passed, 172 failed, 509 errors, 92 skipped; 1,074 reported cases | Not a green suite. Includes obsolete accounts, rate-limit contamination, missing dependency and untriaged historical assertions. |
| Current acceptance suites, final run | **155 passed**, 1 dependency deprecation warning | 151 current cases plus 4 new bug regressions, serial execution against isolated state. |
| Extended CMS/integration/legacy acceptance selection | 173 passed, 10 failed initially | Two confirmed defects; other failures include stale fixture/contract assumptions. See below. |
| Focused bug/security/scheduling retest | **60 passed** | Includes real HTTP patient rejection plus unit replay checks and existing regressions. Overlaps current-suite counts; do not add totals. |
| Correctly scoped payment replay happy-path retest | **1 passed** | Synthetic transaction reaches success with matching ownership, amount and currency. |
| All frontend unit suites | **14 passed**, 4 suites | Does not substitute for browser testing. |
| Live read-only API checks | **45/45 returned expected 200** | Four QA roles plus public endpoints. Confirms availability/access, not all data semantics or mutations. |

Initial current-suite run: 150 passed and one obsolete date-only follow-up test failed. Updated it to choose an available assigned-service slot and assert the resulting Scheduled appointment/chain link. A repeat-run registration test hit the correct five-signups-per-ten-minutes limit. Restarted only the disposable audit server to isolate that run-state effect; no rate limiter was weakened. Final current-suite run: 155 passed.

## Confirmed defects and local fixes

### P1 — Patient access to staff doctor records

`GET /api/clinic/doctors` allowed a patient account and returned full stored doctor documents rather than a patient-facing projection. The corresponding detail route used the same insufficient role restriction.

Local fix: both staff endpoints reject patient users with 403. Patient-facing public directory and availability APIs are unchanged. Regression tests cover list and detail; the previously failing HTTP access test now passes. These backend changes remain uncommitted in the working tree and are not live.

### P2 — Unmatched payment webhook replay reports success

`replay_webhook_event` marked a failed event Processed even when the provider/tenant-scoped transaction lookup found nothing. The transaction stayed Pending, while the event could no longer be retried as Failed.

Local fix: reject unmatched Stripe/Razorpay transactions before writing Processed. Preserve provider/tenant matching and amount/currency checks; do not broaden transaction lookup. New negative regressions pass. Updated the old success fixture to include matching tenant context, currency and amount; the valid replay path passes. Not deployed.

## Coverage by workflow/module

- Roles and tenant isolation: current RBAC, doctor ownership, patient identity, clinic separation, support impersonation and role customization tests pass. The separate role-edit/override suite passed all 14 tests.
- Doctor/reception clinical flow: appointment creation, availability, check-in, encounter start/resume, treatment chains, clinical notes, prescriptions, follow-up continuity, completed-record protection and amendments are covered by current passing tests. Walk-in regression passes. No new browser role simulation was completed.
- Patient 360 and clinical content: identity, pending-follow-up counts, patient tags, profiles, medication catalog and body-chart current tests pass.
- Scheduling: doctor replacement rescheduling, old/new slot handling, date-only rejection and slot-based follow-up creation regressions pass. Previous deployment's live mutation evidence is in `SLOT_SCHEDULING_UPDATE_2026-08-31.md`; this turn's live checks were read-only.
- Billing/reporting: current invoice, GST/minor-unit arithmetic, receipt, payment/refund idempotency, reconciliation and report tests pass using synthetic records. Real gateway settlement was not exercised.
- Super-admin/onboarding: clinic application review/activation, activation concurrency, package/payment approval, subscriptions, platform billing and dashboard tests pass in isolation. No live super-admin account was used in this audit.
- Website CMS: all 17 tests passed, covering content, FAQs, testimonials, gallery, publication and tenant separation in the isolated application.
- Integrations: 44/46 older integration-contract tests passed. Two expected 404 for nonexistent objects while omitting newly required idempotency/provider-verification fields; current API returns 422 first. Worker/replay suite: 9/9 passed. Provider callbacks, actual email/SMS/WhatsApp delivery, calendar delivery, OAuth and real payment settlement remain unverified end to end.
- Public site/directory: live plans, clinics, doctors, locations and specialties reads returned 200. Map interaction, responsive layout and accessibility were not browser-tested.
- Pharmacy remains outside the agreed product scope.

## Remaining test debt / limits

- Broad-run failure text classification: 539 of 681 failure/error entries mention invalid/obsolete logins or rate limiting; 1 is a missing `httpx` dependency; 141 need further individual triage. The absent async-client fixtures in the old sprint test also need maintenance before it is usable. Do not classify all 141 as harmless.
- Extended failures additionally include an assertion that the entire database contains exactly two clinics and five appointment tests reusing fixed patient phones that correctly trigger duplicate prevention. Updating the phone fixtures alone may reveal further obsolete date/slot assumptions; those journeys have not been declared passing.
- External-service isolation intentionally prevents real-provider end-to-end proof.
- Browser tooling previously explicitly blocked the local page. No workaround or alternate browser was attempted in this audit. Interactive browser acceptance remains outstanding.
- HTTP 200 responses and unit tests are not security certification, load testing, backup-restore verification or exhaustive coverage of all 394 operations.

## Handoff

Next release should include the two backend fixes and their regressions, followed by focused live QA and browser acceptance. Consolidate legacy fixtures/credentials, use isolated test runs and restore runnable dependencies before treating the full historical directory as a release gate.

Private raw XML evidence is retained under `.deploy-credentials/full-system-audit-20260831/` (Git ignored). The audit containers/network are separate from the normal local application and are stopped after evidence collection; retained container data supports investigation.
