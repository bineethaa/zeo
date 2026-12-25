# Stabilization Phase 4 Release Record

## Status

- Release state: Accepted in the local release gate
- Production state: Not deployed
- GitHub state: Not pushed
- Date: 2026-08-14
- Branch: `codex/stabilization-phase-4-booking`
- Local release commit: `c29118d`
- Parent release: `8ad2825e52e21b6889b0f87159ec6489b26a3a3b`

## Objective

Make booking and rescheduling consume the authoritative branch-timezone slot engine, prevent duplicate patient creation across an organization, and enforce the agreed target-date → patient-contact → confirmation → slot-booking follow-up workflow.

## Delivered behavior

- Clinic Admin, receptionist, doctor and patient rescheduling select a real available slot instead of entering an arbitrary datetime.
- Clinic Admin and receptionist appointment creation also use authoritative slots.
- Direct appointment creation, public booking, operator rescheduling and patient rescheduling reject a datetime that is not currently offered by the availability engine.
- Slot labels are rendered from branch-local metadata without device-timezone conversion.
- Inline receptionist patient registration checks possible duplicates across all branches in the organization.
- Duplicate warnings show the originating branch and match reason; an authorized operator can select an existing current-branch record or create a linked local branch record with the same global patient identity.
- Contact-only matches are warnings, never automatic medical-record merges.
- Follow-ups store a branch-local target date and do not reserve capacity when created.
- Staff record explicit patient agreement and confirmation channel before conversion is permitted.
- Conversion accepts only a live authoritative slot, retains `followup_id` and `treatment_chain_id`, and conditionally claims the follow-up so repeated/concurrent conversion cannot create two appointments.
- Failed conversion releases the claim for safe retry.
- Clinic-application provisioning now creates organization/primary-branch metadata immediately, closing a cumulative regression exposed by the Phase 4 gate.

## Verification evidence

- Backend Python compilation: passed in the rebuilt container.
- Optimized frontend production build: passed (`main.4823e920.js` in the local build candidate).
- Focused Phase 1–4 stabilization gate: 11/11 passed serially.
- Cumulative regression gate: 50/50 passed serially across RBAC, clinic operations, onboarding/timezone, multi-clinic identity, clinic applications, platform billing, dashboard reporting, online consultations, deployment readiness, clinical integrity, billing integrity and Stabilization Phases 1–4.
- Docker backend and MongoDB were healthy during the final gate.

## Deployment procedure

1. Take a MongoDB backup and verify it can be restored.
2. Record the currently deployed backend/frontend image hashes.
3. Deploy backend first and wait for readiness/startup migrations.
4. Smoke organization duplicate lookup using patients in two controlled branches.
5. Verify appointment creation and rescheduling for Clinic Admin, receptionist, doctor and patient against branch-local slots.
6. Verify follow-up creation does not reserve a slot; record patient agreement; then select a slot and confirm the linked appointment/treatment chain.
7. Deploy frontend and clear only the application shell/CDN HTML cache; fingerprinted assets remain immutable.
8. Run tenant-isolation and booking-collision smoke tests, then record live evidence in the completion log.

## Monitoring

- Appointment/follow-up HTTP 409 rates and reasons
- Slot endpoint latency and no-slot reason distribution
- Follow-ups left in `booking_in_progress` beyond a short recovery threshold
- Organization duplicate-check latency and number of 409 duplicate blocks
- Linked branch patient creation and any global-identity mismatches
- Patient/reschedule failures by role and branch timezone
- Clinic/application records missing organization or branch metadata

## Rollback

- Restore code/images to Phase 3 commit `8ad2825e52e21b6889b0f87159ec6489b26a3a3b`.
- The new patient identity links and organization fields are additive and should remain; do not destructively split identities during an application rollback.
- Existing appointments and converted follow-ups remain valid records.
- If a rollout is interrupted, reconcile any `booking_in_progress` follow-ups before reopening booking.
- Restore the pre-deployment database only if data-integrity verification fails.

## Operational limitation

The conditional follow-up claim prevents duplicate conversion, while general slot booking still performs availability and collision checks across multiple MongoDB records. Before high-volume horizontal booking scale, add a dedicated unique slot-reservation/lease record or transaction-backed reservation.

## Deferred scope

Pharmacy/POS remains deferred. Production deployment of this stabilization release requires a separate explicit instruction.
