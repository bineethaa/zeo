# Stabilization Phase 6 Release Record

## Status

- Release state: Accepted in the local release gate
- Production state: Not deployed
- GitHub state: Not pushed
- Date: 2026-08-14
- Branch: `codex/stabilization-phase-6-services`
- Local implementation commit: `96bc7e5`
- Parent release: `cbe7d40`

## Objective

Complete the branch-owned service/category lifecycle and make in-person, online and hybrid consultation selection consistent across every booking workflow while preserving secure online-consultation controls.

## Delivered behavior

- Categories now use stable `category_id` references while retaining category-name snapshots for backward compatibility and reporting.
- Category names are normalized and unique within a branch; create, edit, archive and restore are audited and tenant-scoped.
- Every branch has a protected system `Uncategorized` category.
- Archiving a category moves linked active and legacy-name-linked services to Uncategorized without rewriting historical appointment snapshots.
- Clinic Admin category management is available inside service create/edit, with inline creation selecting the new category.
- Category UI distinguishes loading, failed and genuinely empty states and provides Retry and accessible labels/actions.
- Service prices, durations, assignments, statistics, revenue and activity are branch-scoped.
- Service and doctor-service numerical values and service statuses are validated.
- Public booking, Clinic Admin booking, service Quick Book, Patient 360 booking and follow-up conversion require an explicit in-person/online choice for hybrid services.
- Fixed-mode services reject incompatible mode requests, and new appointments store an immutable `consultation_mode` snapshot.
- Patient 360 booking now uses the valid appointment API and normalized service/slot data.
- Online-consultation reminders remain link-free and record truthful sent, partial, failed or provider-unconfigured delivery outcomes.
- Legacy or incomplete appointments with missing references remain listable and no longer crash the whole appointment dashboard; enrichment is null-safe and branch-scoped.

## Independent QA evidence

- Independent QA verdict: PASS.
- Focused Phase 6 acceptance: 2/2 passed.
- Targeted Phase 6, online-consultation and Stabilization Phase 1–5 matrix: 19/19 passed.
- Full cumulative regression gate: 53/53 passed serially.
- Optimized frontend production build: passed (`main.1e0f852c.js`, `main.f8cf5b68.css`).
- Python compilation and `git diff --check`: passed.
- Local backend and MongoDB healthy; frontend running.

## QA corrections made before acceptance

- Replaced inconsistent category-name/category-ID linkage.
- Added tenant-safe statistics, enrichment and atomic write filters.
- Added category duplicate, archive/restore, migration, error-state and accessibility controls.
- Added explicit hybrid selection to every identified booking path.
- Made reminder delivery state truthful and link-free.
- Made legacy appointment enrichment null-safe and tenant-scoped.

## Deployment procedure

1. Back up MongoDB and verify restoration.
2. Record currently deployed backend/frontend image hashes.
3. Deploy backend and wait for readiness/startup checks.
4. Verify category migration counts and inspect each branch's Uncategorized category.
5. Smoke category create/edit/archive/restore and confirm service reassignment.
6. Smoke service pricing/duration and doctor assignment in two branches.
7. Smoke in-person, online and both hybrid choices across public, operator, Patient 360 and follow-up booking.
8. Confirm existing appointments retain their consultation-mode snapshot after service edits.
9. Verify link-free reminder status and provider-unconfigured behavior.
10. Deploy frontend and smoke category loading/error/retry plus all booking selectors.

## Monitoring

- Category migration/reassignment counts and duplicate-name conflicts
- Services missing category IDs or assigned to archived categories
- Cross-branch service/statistics access denials
- Booking HTTP 422 rates for consultation-mode validation
- Appointments missing consultation-mode snapshots
- Reminder sent/partial/failed/provider-unconfigured distribution
- Legacy appointment enrichment failures and missing-reference counts
- Category and service UI error-boundary/network events

## Rollback

- Restore code to Phase 5 documentation checkpoint `cbe7d40` (implementation `2031287`).
- Stable category IDs and Uncategorized assignments are additive and should remain; do not destructively restore archived category links without reconciliation.
- Existing appointment consultation-mode snapshots remain valid and should not be removed.
- Restore the pre-deployment database only if migration or tenant-integrity verification fails.

## Deferred scope

- Provider credential/SDK/webhook expansion belongs to Stabilization Phase 10.
- Pharmacy/POS remains deferred.
- Production deployment requires a separate explicit instruction.
