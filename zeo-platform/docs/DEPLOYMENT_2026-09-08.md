# Live backend deployment — 8 September 2026

Release: `20260908-review-fixes-v1`.

Deployed the reviewed `routes/patients_module_routes.py` fixes for linked-clinic document downloads and next-appointment status selection. The live source was checked against the committed base before deployment. Only this application file was included; frontend assets and other backend files were preserved.

## Verification

- Candidate application import succeeded.
- Live health and readiness returned HTTP 200; database and field-encryption checks passed.
- Live source SHA-256 exactly matches the reviewed candidate: `348cb52098de618d2df4260b0daf396d755dc255184a37849d40232f76930e9c`.
- Active image: `sha256:e55eefec160cce415d235c8156ff2517ecca704a24de37b8e4cef5eb91bc9e87`.
- Container running with zero restarts at verification.
- Public plans, clinic directory, doctor directory and website returned HTTP 200.
- Existing authenticated QA smoke script stopped at its first login with Invalid credentials. Authenticated live journeys are not certified by this deployment. The isolated predeployment acceptance remains 165 backend tests and 46 frontend tests passed.

## Rollback

- Previous image: `medigenie-backend-rollback:20260908-review-fixes-v1`.
- Backup folder: `/opt/medigenie/backups/20260908-review-fixes-v1`.
- Source/configuration archive and MongoDB archive are present. Archive integrity was checked during deployment. This specific live backup was not restored during this release; the separate synthetic restore drill is documented in `FIX_ACCEPTANCE_2026-09-08.md`.
- Restore the previous image tag to `backend-backend` and recreate only the backend service if rollback is necessary. No database schema changes were made by the patch.

The deployment did not commit or push local source/test changes. Test dependency and fixture changes remain local; the production image inherits the existing runtime dependencies. Credentials were entered interactively and were not written into release files.
