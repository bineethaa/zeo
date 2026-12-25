# Live team QA handoff — 31 August 2026

## Ready for controlled team testing, not blanket production acceptance

Login at https://medigenie.in/login. Use the **DEMO ONLY — MediGenie Team QA** clinic only.

Private login details are in `.deploy-credentials/LIVE_QA_TEAM_ACCESS.md` on the owner's computer. That directory is excluded from Git. The four roles are doctor, patient, receptionist and clinic administrator; no new super-admin account was created.

## Deployed release

Superseded by scheduling release `74de6d5`. See `SLOT_SCHEDULING_UPDATE_2026-08-31.md` for current hashes, backups and successful live QA. Doctor rescheduling is now enabled and creates a replacement Scheduled appointment. The release details below describe the preceding deployment.

- Application release: `f3663d8` (includes `d712285`).
- Backend image: `sha256:17d0d27b88d2d6873d6549afd1dd0b7f400139797068390b7f70649ef46cc598`.
- Frontend main script: `main.52b5a4d9.js`, built with `https://api.medigenie.in`.
- HTML SHA-256: `ed5fce848c804abf656b621d9d9de719b5e72787478639e6f0bf1b19e112de19`.
- Main script SHA-256: `cda964af88f0415ec5d2f730b140c0d92e622980a200cb0940dca1b891fabca8`.
- VPS backup: `/opt/medigenie/backups/20260831-team-qa-fixes` (previous code/image reference and Mongo archive).
- Frontend backup: `/home/u277106413/deployment-backups/20260831-team-qa-fixes/frontend.tar.gz`.
- Backup gzip integrity checks passed. No isolated database restore was performed.

## Changes delivered

- Missing/inactive/wrong-branch doctor profile cannot broaden appointment, encounter, prescription or legacy follow-up lists.
- Caller-supplied doctor/patient filters cannot replace appointment self-scope; encounter doctor filters also reject another doctor.
- Terminal appointment checks run before check-in encounter creation, encounter resume and treatment-chain creation.
- Alternate appointment edit/reschedule paths cannot reopen terminal records.
- Doctor My Appointments hides encounter-start on terminal records, including Rescheduled.
- Setup checklist explicitly checks active doctor-service mappings and working hours for the assigned doctor, rather than independent clinic-wide counts.
- Reception explains an empty assigned-doctor selector.

These are targeted fixes, not a claim that all clinical detail permissions or every historical module have undergone a new security review.

## Important unresolved rescheduling behavior

Further source review found that the existing reschedule operation changes the same appointment's date and sets its status to Rescheduled, while other modules treat Rescheduled as terminal. The deployed guards now consistently refuse to start or reopen terminal records, but this exposes the underlying reschedule-model inconsistency.

Resolved in `74de6d5`: the user approved retaining the original as Rescheduled and creating a new Scheduled appointment from an available doctor slot. This is implemented and live HTTP QA passed, including doctor rescheduling. Browser click-through acceptance remains outstanding.

## Dedicated QA data

- Clinic ID: `clinic_7c60d53206ac`; slug: `medigenie-team-qa-20260831`.
- One linked dummy doctor, one linked patient login, one receptionist and one clinic administrator.
- Four clearly named demo patients, two assigned services and daily 08:00–22:00 availability (Asia/Kolkata).
- General Consultation: standard INR 500; doctor override INR 450.
- Follow-up Consultation: standard INR 300; no custom override.
- Three seeded appointments. One was subsequently checked in and completed by the live HTTP verification; two remained scheduled at the end of that test.
- One waiting walk-in retained for the team.
- Two completed synthetic encounters and two follow-ups, including the live HTTP workflow exercise.
- No invoices or real payments created. The two encounters are available for invoice-draft exercises.
- Directory publication is disabled for this QA clinic and doctor. Do not interpret this as private authentication for every legacy public endpoint; all contents must remain synthetic.
- The four seeded patients have notifications opted out and no phone/email recipients. Do not add real contact details or enable notifications.
- A Pro trial subscription was created through the normal clinic-creation logic; no purchase or charge was made. Trial expiration will eventually limit testing.
- Setup checklist is 6/7 (86%): the synthetic clinic deliberately has no real telephone number, so profile completion remains unfinished. Doctor/service booking setup is present.

Real clinic profile links and service mappings were **not** changed. Their owners still need to provide the actual mappings.

## Verification performed

- Isolated local backend tests: **38 passed**, one dependency deprecation warning.
- Frontend tests: **12 passed across two suites**.
- Optimized production frontend build compiled successfully; uploaded artifact hashes match the local build.
- Provisioning was trialled in a separate local QA clinic before running on production.
- All four live QA logins returned HTTP 200.
- Live doctor/reception queue and appointment lists, admin setup/options, and patient profile/clinical-summary endpoints returned HTTP 200.
- Doctor requests overriding the doctor ID returned 403; patient request overriding the patient ID returned 403.
- Live HTTP workflow: reception check-in → doctor encounter start → seven vitals saved → reload verified → completed → follow-up created. All operational requests returned 200.
- Completed encounter edit and completed appointment check-in both returned 409.
- Appointment price snapshots were verified as INR 450.
- Live completed HTTP-test encounter: `enc_ba9bc8f48da6`; follow-up: `fu_6b204ad40681`.
- Production login page rendered in the browser. Authenticated browser checks await explicit confirmation to enter the newly generated dummy credentials; no credential/session injection was used.

This does not certify provider integrations, notifications, payment/refund processing, invoice issuance, exhaustive tenant isolation, load performance or disaster recovery. No real patient or financial record was intentionally changed by QA provisioning or workflow tests.

## Suggested team exercise

1. Use separate browser profiles for each role, or sign out before changing accounts. Hard-refresh if an older screen remains cached.
2. Reception: search for DEMO patients; open today's queue; check in a remaining scheduled appointment.
3. Doctor: find that patient in today's queue, start the encounter, choose new versus existing treatment chain deliberately, enter notes and vitals, and close with or without follow-up.
4. Doctor without reception: use the retained waiting walk-in or register a new synthetic walk-in directly.
5. Reception/admin: inspect the created follow-up. Record patient agreement only as a clearly labelled simulated QA interaction before conversion.
6. Patient: check own appointments and Patient 360, ensuring other demo patients are not visible through the patient account.
7. Billing: inspect an invoice draft for a completed demo encounter. Do not make gateway payments or send invoices to real recipients.
8. Record role, screen, steps, expected result and screenshot for each issue. Do not claim every module passes merely because login works.

Seeded appointments use the date of creation. Later test days must use an appropriate date filter or new demo bookings; unattended appointments expire after the clinic-local day ends.
