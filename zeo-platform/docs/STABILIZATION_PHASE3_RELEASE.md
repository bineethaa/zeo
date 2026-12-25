# Stabilization Phase 3 Release Record

## Status

- Release state: Accepted in the local release gate
- Production state: Not deployed
- Date: 2026-08-14
- Branch: `codex/stabilization-phase-3-availability`
- Parent release: `cbf70591dc87ef11fd37640b9d5cc178d239f2f0`

## Objective

Provide one branch-timezone-aware availability system that supports split working periods and prevents a doctor from being double-booked across organization branches.

## Delivered behavior

- A weekday may contain zero or multiple non-overlapping work periods.
- Schedules are scoped by doctor and branch; a schedule from another branch can no longer be selected accidentally.
- Periods, leaves and blocks are interpreted in the selected branch's configured IANA timezone.
- Slot output remains timezone-aware UTC and includes branch-local timestamps/timezone for display.
- Consultation duration follows doctor-service override, service, doctor, clinic and fallback priority.
- Slot buffer controls spacing inside the branch schedule.
- Optional travel buffer expands appointments at another branch before subtracting them.
- Full/partial leaves and explicit timezone-aware blocked intervals remove overlapping slots.
- All doctor profiles representing the same user inside one organization participate in collision checks.
- Appointment creation, edits, operator rescheduling and patient rescheduling reject overlaps with HTTP 409.
- Timezone-naive appointment/block writes and invalid/overlapping periods are rejected.
- The doctor schedule UI supports adding/removing labeled periods and configuring slot/travel buffers.

## Migration

`availability_migrations.migrate_schedule_periods()` runs idempotently at startup:

- A legacy working interval without a break becomes one period.
- A valid legacy break becomes two periods.
- Non-working days become an empty period list.
- Legacy fields remain untouched for backward compatibility.
- Supporting schedule, leave, block and appointment lookup indexes are created.

## Verification evidence

The final rebuilt Docker candidate passed Python compilation and 24/24 serial backend tests. Deterministic Phase 3 coverage verifies:

- Two work periods round-trip without loss
- Internal and public slot endpoints return the same UTC instants
- Exact branch-local hours survive conversion
- Overlapping periods are rejected
- Partial leave and explicit UTC blocks are subtracted
- A second-branch appointment removes the first-branch slot
- Cross-branch travel buffer removes adjacent slots
- Direct creation into a cross-branch conflict returns HTTP 409
- Phase 1–2 RBAC, organizations, identities, clinic operations, timezone and clinical lifecycle remain green

The optimized frontend production build compiled successfully, and local backend/MongoDB services were healthy.

## Deployment procedure

1. Take and restore-verify a MongoDB backup.
2. Record Phase 2 backend/frontend image references and commit `cbf7059`.
3. Deploy backend first; wait for migration completion and readiness.
4. Reconcile schedule counts and inspect migrated split periods for a sample of doctors with legacy breaks.
5. Smoke internal and public slots in at least two branch timezones.
6. Create a controlled cross-branch collision and confirm both slot suppression and HTTP 409 on direct booking.
7. Deploy frontend and verify period editing, copy-to-all, buffers and branch selector interaction.
8. Record live artifact hashes and evidence in the completion log.

## Monitoring

- Startup schedule migration errors and migrated count
- Availability endpoint latency and `reason` distribution
- Appointment collision HTTP 409 rate by branch
- Invalid timezone/naive datetime rejection
- Schedule overlap validation errors
- Doctors with multiple branch profiles but missing explicit memberships
- Appointments lacking timezone-aware ISO timestamps

## Rollback

- Restore code/images to Phase 2 commit `cbf70591dc87ef11fd37640b9d5cc178d239f2f0`.
- Retain additive `periods`, schema-version fields and indexes; Phase 2 ignores them.
- Legacy start/end/break fields remain available, so no destructive schedule rewrite is required.
- Restore the pre-deployment database only if migration integrity is incorrect.
- After rollback verify schedule reads, public slots, appointment creation and branch context.

## Operational limitation

Overlap detection is authoritative at request time but spans multiple MongoDB records. At very high concurrent booking volume, add a dedicated slot-reservation/lease collection or transaction-backed reservation before horizontal booking-worker scaling.

## Deferred scope

Slot-based user-facing rescheduling, patient duplicate warnings and follow-up confirmation belong to Phase 4. Treatment-chain decisions and branch-labelled clinical timelines belong to Phase 5. Pharmacy/POS remains deferred.
