# Stabilization Phase 2 Release Record

## Status

- Release state: Accepted in the local release gate
- Production state: Not deployed
- Date: 2026-08-14
- Branch: `codex/stabilization-phase-2-branches`
- Parent release: `2ba9512b2698651055d0d5478a4d69a8f96325f5`

## Objective

Introduce organizations and branches without breaking the established single-clinic application, then enforce subscription branch capacity and explicit branch context everywhere authentication enters the clinic workspace.

## Architecture

- Every legacy clinic remains intact and becomes the primary branch of a newly created organization.
- `clinic_id` remains the authoritative backward-compatible branch identifier; `branch_id` mirrors it.
- Branches carry an organization ID, stable code, primary flag and authoritative IANA timezone.
- Active memberships carry organization and branch IDs plus branch-specific role IDs.
- The optional `X-Branch-ID` request header is accepted only when the user has an active membership in an active branch of the same organization.
- Frontend branch selection is session-scoped, cleared on login/logout and revalidated by `/auth/me`.
- Existing patient and longitudinal records gain additive organization/origin-branch tags. Contact details never auto-merge patient identities.

## Plan entitlements

- Starter: 1 active branch
- Growth: 1 active branch
- Pro: 5 active branches
- Enterprise and Legacy: unlimited
- Super Admin can configure a positive integer or null/unlimited in the plan editor.
- Branch creation and reactivation are rejected when capacity is exhausted.
- Lowering a plan limit never silently deletes or deactivates an existing branch.

## Changed areas

- Organization migration/helper and branch APIs
- Authentication request context and CORS header policy
- Canonical role assignment/membership synchronization
- Plan definitions, validation and Super Admin capacity editor
- Patient creation/origin tagging and legacy record enrichment
- Clinic branch management screen and global dashboard selector
- Deterministic Phase 2 acceptance tests

## Verification evidence

The final Docker release candidate passed Python compilation and 22/22 serial backend tests covering:

- Legacy clinic-to-organization migration invariants
- Branch code uniqueness and origin tags
- Active-branch limit rejection and allowed creation
- Explicit membership and role assignment
- Selected branch propagation into legacy clinic APIs
- Cross-organization header denial
- Phase 1 onboarding and RBAC
- Prior multi-clinic identity rules
- Clinic operations, timezone handling and clinical integrity

The optimized frontend production build compiled successfully, and rebuilt backend/MongoDB services were healthy.

## Deployment procedure

1. Take and restore-verify a MongoDB backup; record collection counts.
2. Record current backend/frontend artifacts and Phase 1 commit/image rollback references.
3. Deploy the Phase 2 backend first and wait for readiness after the idempotent migration.
4. Verify every clinic has exactly one organization, `branch_id == clinic_id`, one primary branch per organization and valid IANA timezone.
5. Deploy the frontend and verify Branches, plan capacity editing and selector behavior.
6. Run same-branch positives and foreign-organization negatives before accepting production.
7. Record live evidence and artifact hashes in the module completion log.

## Monitoring

- Startup migration exceptions and duration
- Organization/branch counts and duplicate-index errors
- Branch-limit HTTP 409 rates
- Invalid branch-context/cross-organization HTTP 403 rates
- Missing `organization_id`/`branch_id` on newly created patient records
- Branch selector API errors and frontend recovery events
- Audit events for branch create/activate/deactivate

## Rollback

The migration is additive and idempotent. No destructive down-migration should be run.

- Restore code/images to Phase 1 commit `2ba9512b2698651055d0d5478a4d69a8f96325f5`.
- Existing `organization_id`, `branch_id` and branch metadata may remain; Phase 1 ignores those fields.
- Restore the pre-deployment database backup only if migration integrity is incorrect—not merely to remove harmless additive fields.
- Recheck readiness, primary clinic login, appointments and patient access after rollback.

## Deferred scope

Multi-period branch availability, cross-branch doctor collision/travel rules and unified calendars belong to Phase 3. Follow-up/booking, longitudinal branch-labelled UI, service assignment, staff assignment, billing and reporting remain in their later phases. Pharmacy/POS remains deferred.
