# Slot-based appointment and follow-up update

Status: release `74de6d5` deployed locally and live; live HTTP QA passed. Browser click-through remains unverified.

## Final deployment evidence

- User approved doctor rescheduling of their own appointments. Added `appointments.reschedule` to doctor defaults; startup refreshed the uncustomized production doctor role. Existing tenant/doctor self-scope and explicit user overrides remain enforced.
- Local HTTP smoke passed with the doctor performing the reschedule. Backend regression suites: **55 passed**; frontend regression suites: **13 passed**; production frontend compiled successfully.
- Backend image: `sha256:24175c81b5c3a55263962991cfe969695c5fb041788dcdcf8d7f1051604b73d1`. Container running with zero restarts; public health and readiness both 200.
- Live frontend: `main.25aa5a7f.js`. Public `/login` returns 200 and references this bundle. Uploaded HTML and JS hashes match the local production build.
- HTML SHA256: `ad6fc781654116dfb91c87ec16e51da6026926dc9218cbe6d8c8f3c2ab533955`.
- JS SHA256: `551b28629cf4ecaf5e77a782551bb5479817f12f8800f79fac40cedd1d8e154c`.
- Backups: `/opt/medigenie/backups/20260831-doctor-slot-release` (code, prior image ID, Mongo archive); `/home/u277106413/deployment-backups/20260831-doctor-slot-release/frontend.tar.gz`. Gzip integrity passed; no isolated database restore was performed.
- Live QA: four role logins passed; doctor permission present; doctor rescheduling created `appt_6ae46e4e49eb` from `appt_bd30761ed60b`; original history retained, old slot freed, replacement slot reserved, repeat original reschedule rejected.
- Live slot-based follow-ups passed for doctor (`fu_6cb8f9efa7d8`), reception (`fu_f6c201abd505`) and admin (`fu_5258ff73daf3`); each has a linked Scheduled appointment. Date-only and outside-hours booking rejected.
- Live doctor calendar API includes the replacement appointment; an inaccessible appointment ID is rejected with 404. Automated regression verifies both clinic and doctor ownership are included in the reschedule lookup.
- All live writes for workflow testing were confined to `clinic_7c60d53206ac` and its synthetic, notification-opted-out QA patient. No real appointments, patient records or financial records were edited. QA records remain available for team inspection.

## Approved behavior

- Rescheduling retains the original appointment as Rescheduled and creates a new Scheduled appointment with a new ID. The original date/time remains in history.
- Both patient and staff reschedule routes validate future doctor availability and service assignment. The old calendar event is cancelled and the replacement is queued for calendar creation.
- A linked follow-up moves to the replacement appointment and selected clinic-local date.
- New follow-ups in the follow-up module, Patient 360 and encounter summary share a service/doctor/available-slot booking form. Saving requires patient agreement and creates the Scheduled appointment immediately.
- Legacy pending follow-ups still use confirmation and slot-based conversion. Existing records are not automatically migrated.
- Date-only follow-up creation and generic edits that bypass rescheduling are rejected. Existing booked follow-ups cannot change their date independently of the appointment.
- Changing booking doctor, service or date clears stale slot selections; outdated Patient 360 availability responses are ignored.

## Automated evidence

- Backend scheduling, production-audit and business-policy suites: 53 passed. One existing python_multipart deprecation warning.
- Frontend booking policy, options and slot picker suites: 13 passed.
- Final production-target frontend compilation passed, including the Patient 360 stale-response guard (main.25aa5a7f.js).
- Local Docker services rebuilt and restarted with the update. Explicit local-only HTTP smoke (`backend/tests/manual_local_slot_smoke.py`) passed: four demo-role logins; receptionist replacement appointment; old time/history retained; old slot released and replacement slot reserved; duplicate reschedule rejected; doctor/reception/admin follow-ups each create a linked Scheduled appointment; date-only and outside-hours requests rejected. Synthetic records were retained in the local demo clinic.

## Current release gates

- Browser navigation first returned an empty response during frontend startup, then the browser tool explicitly blocked further access by URL policy. No alternate browser or policy workaround was attempted. Browser role journeys remain unverified.
- Resolved: the initial doctor default lacked `appointments.reschedule` and returned 403. The user approved adding it; local and live doctor rescheduling now pass.
- The first HTTP smoke stopped on that doctor permission check after creating a synthetic replacement pair. The corrected test used reception for rescheduling and passed. Both runs' local synthetic records remain for inspection; no production data was changed.

## Release checks still required

1. Complete browser role journeys through an allowed browser session; HTTP checks do not replace visual/interactive verification.
2. Check external calendar delivery separately; enqueueing an event is not proof that a connected calendar received it.

No real patient data, production doctor mappings or service assignments were changed for this update. Tests do not establish exhaustive concurrency/crash recovery or a bug-free system.
