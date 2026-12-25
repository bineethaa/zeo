# Stabilization Phase 1 Release Record

## Status

- Release state: Accepted in the local release gate
- Production state: Not deployed
- Date: 2026-08-14
- Branch: `codex/stabilization-phase-1-onboarding`
- Production source checkpoint: `4ba2c6b30ea5823c95f54de44b35a838ac031253`
- Stabilization documentation baseline: `0a2f7e9`

## Objective

Make first-time clinic setup reliable and enforce the confirmed authority rule that Clinic Admin accounts are managed only by the platform Super Admin.

## Root causes and corrections

1. Setup checklist dismissal used one global browser-storage key. Dismissing it for one clinic hid it for other clinics and users in the same browser. The key is now scoped by authenticated `clinic_id` and `user_id`.
2. Clinic users with broad RBAC permissions could create, assign or modify the Clinic Admin role and accounts. Backend rules now reserve those operations for a non-impersonated platform Super Admin. The clinic UI also hides Clinic Admin role assignment and makes its role definition read-only.
3. Doctor onboarding wrote the login, role assignment and doctor profile sequentially without compensation. A late failure could leave an orphan login or role. Creation now compensates all records created by the failed operation.

The checklist API continues to provide exact destinations for clinic profile, new doctor, new service, selected-doctor availability and new staff. Completed items remain reviewable.

## Changed files

- `backend/routes/rbac_routes.py`
- `backend/routes/doctor_module_routes.py`
- `backend/tests/test_stabilization_phase1_onboarding.py`
- `frontend/src/components/SetupChecklist.jsx`
- `frontend/src/pages/rbac/RBACPages.jsx`
- `docs/MODULE_COMPLETION_LOG.md`
- `docs/STABILIZATION_PHASE1_RELEASE.md`

## Verification evidence

Local Docker images for backend and frontend were rebuilt from the release candidate. The serial backend gate passed 17/17:

- Stabilization Phase 1 onboarding acceptance
- Phase 1 RBAC acceptance
- Phase 2 clinic operations
- Phase 3 onboarding and timezone
- Phase 5 clinic applications
- Clinical lifecycle integrity

The optimized frontend production build compiled successfully. MongoDB and the rebuilt backend were healthy before the frontend container started.

## Deployment checklist

1. Take recoverable backend/database and frontend backups.
2. Record the deployed commit and image digests.
3. Deploy the accepted Phase 1 commit without combining later phases.
4. Verify readiness, login, checklist links, doctor creation and Clinic Admin denial rules.
5. Monitor RBAC 403/5xx rates, doctor-create errors, orphan doctor/user/role counts, checklist API failures and frontend error-boundary events.
6. Record live evidence in `MODULE_COMPLETION_LOG.md` before declaring production complete.

## Rollback

No schema migration or destructive data rewrite is part of this phase.

- Code rollback: revert the dedicated Phase 1 release commit, or redeploy stabilization baseline `0a2f7e9`.
- Full production rollback reference: `4ba2c6b30ea5823c95f54de44b35a838ac031253` plus the production backup taken immediately before deployment.
- After rollback: verify API readiness, Clinic Admin login, doctor list integrity and frontend asset version; retain logs and failed-operation IDs for reconciliation.

## Deferred scope

Organization/branch entitlements, multi-branch schedules, booking workflow refinements and later stabilization phases remain separate Git releases. Pharmacy/POS remains deferred.
