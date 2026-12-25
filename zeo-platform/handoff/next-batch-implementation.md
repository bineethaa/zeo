# MediGenie next batch — local implementation, 3 September 2026

Status: implemented locally on Deployment; not committed or deployed. Compact work is deferred.

## Accepted behavior

- Consultation and visit completion do not require payment. Billing displays payment pending or invoice not issued separately.
- New invoices are issued directly. Staff review charges, issue the invoice, then optionally collect payment and print a receipt. Existing drafts remain editable.
- A patient cannot have overlapping appointments within a clinic, including different doctors. Adjacent appointments remain valid. A clinically completed visit does not prevent a subsequent visit.
- Encounter printing includes the patient-facing consultation and prescription; internal notes and body charts are excluded.

## Implemented changes

- Reception booking now obtains its clinic from the authenticated workspace, loads available slots, and prevents repeated submissions. Front Desk is the single navigation entry for the shared queue; the older queue URL remains compatible.
- Walk-in registration supports creating a patient and retaining that patient selection if registration needs retrying.
- Appointment creation, rescheduling, public/patient booking, and follow-up conversion share overlap checks and Mongo booking locks. Both appointment check-in endpoints share the patient lock with walk-in registration and reject a second active visit before creating its encounter.
- Patient360 has a visible tag editor, error feedback, refreshed tab data, normalized invoice money values, and vitals derived from saved encounters as well as manually recorded vitals.
- Encounter save/completion persists new prescriptions first. Prescription retry keys prevent duplicate inserts. Completion requires a started consultation, chief complaint, and diagnosis, marks the linked appointment completed and visit clinically complete, and preserves the existing treatment chain. Financial completion remains independent. Completed encounters require the audited amendment workflow for changes.
- Encounter, invoice, and receipt printing use a shared popup writer with image-load handling and a fallback Print / Save as PDF button.
- Doctor navigation includes follow-up list and detail pages with the existing doctor-scoped permissions.
- Patient dashboard includes profile and health information. Booking reuses public doctor/clinic directories and prefills editable patient details. Patient appointment lists display clinic/doctor details and filters. My Encounters is hidden and its former routes redirect to the patient profile.
- Patient appointment history includes all explicitly user-linked clinic patient records. Booking in another clinic creates a record linked to the authenticated user; an existing unlinked phone match requires clinic assistance instead of automatically linking its history.

## Baseline reconciliation

The checkout started at 9f6d733. Source changes from the previous working copy were carried forward before this batch, including patient/staff workspace boundaries, staff idle locking, body-chart privacy, encounter draft/save handling, financial dashboard corrections, follow-up reminders, and doctor treatment chains. These are present in the working diff alongside this batch; they are not all newly authored changes for this request. Dependencies, secrets, and deployment artifacts were not copied as source changes.

## Database and operations

- No environment variable or SQL migration was added for this batch.
- Mongo automatically creates booking_locks on first use; uniqueness uses its built-in _id index. Keys serialize patient bookings per clinic and doctor bookings across paths.
- Locks intentionally have no TTL so a slow database write cannot outlive an expired lock and admit a duplicate. After a worker crash, an abandoned lock can block subsequent bookings. An operator must stop/confirm no in-flight worker writes, inspect the affected appointment/visit state, and remove only the verified abandoned lock before retrying. Do not mass-delete locks while booking workers are active.
- Vitals are combined on read; existing encounters need no copying/backfill. Prescription idempotency uses deterministic Mongo identifiers when a retry key is provided.
- Encounter, appointment, visit, and audit writes remain separate database operations. Database failure recovery between those operations is not covered by a transaction in this batch.

## Verification

- 93 selected backend regression tests passed, including overlap, check-in, tenant boundaries, body-chart privacy, staff sessions, billing draft lifecycle, and unpaid visit completion.
- 46 frontend tests across 14 suites passed, including reception booking, direct invoice issuing, print privacy, filters, and existing draft/session coverage.
- Optimized production frontend build passed with CI warning enforcement enabled. Python compilation and git diff whitespace checks passed.
- Tests use local mocks; they do not constitute live Mongo concurrency, production role acceptance, browser print-dialog, physical printer, or payment-gateway verification.

## Remaining release work

Review the combined working diff, run role-based acceptance against a test environment (doctor, reception, patient), exercise actual print dialogs and the configured payment method, then deploy only with release authorization. No live billing, patient data, infrastructure, or Compact integration was changed in this run.
