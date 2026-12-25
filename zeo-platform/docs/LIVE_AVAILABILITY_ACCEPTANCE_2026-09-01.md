# Live Doctor Availability Acceptance — 2026-09-01

## Result

The production availability engine passed every supported admin-managed scheduling journey against the dedicated synthetic QA clinic. The doctor-portal workflow gap found during the first run has now been fixed and verified in production.

The QA doctor's original weekly schedule was restored after every run. Temporary leave and blocked-time records were removed.

## Production scope

- Clinic: `clinic_7c60d53206ac`
- Doctor: `doc_81a9e708384b`
- Service: `svc_4daf924305f5`
- Test date: `2026-10-06`
- Reschedule history retained for inspection: `appt_ae97dd5f0ce1` → `appt_10502ae22198`

## Passed checks

- Weekly working-day configuration produced eight 30-minute service slots between 09:00 and 13:00.
- Internal and public slot endpoints returned the same slots.
- An admin-created 10:00–11:00 block removed both overlapping 30-minute slots.
- Reception and public booking attempts against the blocked period returned HTTP 409.
- Removing the block immediately restored the slots.
- Partial-day leave removed only overlapping slots.
- Full-day leave returned `on_leave` with no slots on internal and public endpoints.
- Doctor follow-up creation against a leave date returned HTTP 409.
- A scheduled appointment reserved its slot in internal and public availability.
- Conflicting appointment creation was rejected for clinic admin, doctor and receptionist roles.
- Doctor rescheduling created a new scheduled appointment, marked the old record as rescheduled, released the old slot and reserved the replacement slot.
- A non-working date returned `off_day`; direct booking returned HTTP 409.
- Invalid reversed blocked-time intervals returned HTTP 400.
- Overlapping weekly work periods returned HTTP 400.
- Service duration, timezone conversion and slot overlap behavior were consistent throughout the run.

## Doctor self-service availability — resolved

Doctors now have a dedicated **Availability** page with:

- Weekly schedule management
- Full-day leave
- Partial-day leave
- Specific blocked periods

The doctor-facing API uses `/api/clinic/doctors-x/me/...` routes and resolves the doctor profile from the authenticated user. It rejects clinic admins and prevents a doctor from selecting or modifying another doctor's profile. Existing clinic-admin routes remain unchanged and continue to manage all doctors in the clinic.

Production acceptance passed for schedule update/restore, full-day leave create/delete, partial-day leave create/delete, and blocked-period create/delete. All temporary production QA records were removed and the original weekly schedule was restored.

Deployment verification:

- Backend container `medigenie-backend-prod` healthy after rebuild.
- Frontend route `/doctor/availability` returns HTTP 200.
- Published frontend bundle: `main.91df13fc.js`.
- Frontend release SHA-256: `7f7109c71653c1af194ff0edcee684977e9b000697052d564fdaf2eb7e589cee`.
- VPS rollback backup: `/opt/medigenie/backups/20260901-doctor-availability/`.
- Hostinger rollback backup: `deployment-backups/20260901-doctor-availability/public_html-before.tar.gz`.

## Reusable acceptance

`backend/tests/manual_live_availability_acceptance.py` performs the production-safe test, restores the original schedule in a `finally` block, and removes temporary blocks/leaves.

`backend/tests/manual_doctor_self_availability_smoke.py` verifies doctor-only ownership enforcement and all four self-service availability operations, then restores the schedule and removes temporary overrides.
