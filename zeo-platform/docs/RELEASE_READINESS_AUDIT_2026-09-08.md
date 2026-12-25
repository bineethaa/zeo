# Release readiness audit — 8 September 2026

Scope: release `20260908-review-fixes-v1` on `api.medigenie.in` and `medigenie.in`.

## Verified

| Area | Evidence |
| --- | --- |
| Deployed source | VPS container SHA-256 matches the tested patient module candidate: `348cb52098de618d2df4260b0daf396d755dc255184a37849d40232f76930e9c`. |
| Service health | Backend container is running with zero restarts. Health and readiness return HTTP 200; database and field-encryption integrity checks pass. |
| Rollback | Prior image is retained and the source/configuration plus MongoDB backup archives exist. Compose configuration validates. |
| Runtime errors | No `ERROR`, `CRITICAL`, or traceback entries were found in the previous 20 minutes of backend logs. |
| Public security | HTTPS site returns HSTS, `nosniff`, and frame protections. Anonymous patient-record access returns HTTP 401. |
| CORS | `https://medigenie.in` is allowed; `https://untrusted.example` is rejected with HTTP 400 and no allow-origin header. |
| Public routes | Website, plans, clinic directory, and doctor directory returned HTTP 200. |
| Frontend tests | 14 suites and 46 tests passed in this audit. |
| Backend quality | Python compilation and Git whitespace check passed. The dedicated pre-release acceptance already passed 165 backend tests. |

## Release blockers and follow-up

### Blocker — production JWT secret fails validation

`validate_production_config.py` returns `weak:JWT_SECRET`; the configured secret has fewer than 64 characters. The application is currently healthy, but this violates the project’s production configuration standard.

Correcting it requires generating a new 64+-character secret, updating `/opt/medigenie/backend/.env.production` with restrictive permissions, restarting only the backend, then testing readiness and logins. This invalidates existing JWT sessions and therefore must be scheduled and authorized as a session rotation.

### Release governance — deployed patch must be committed and pushed

The live patch was deployed from the local working tree while the tracked source/test changes remained uncommitted. The selected release files should be committed to `Deployment` and pushed to `origin/Deployment` so Git is an auditable representation of production.

Generated frontend build folders, temporary test files, historic release bundles, and unrelated untracked content are excluded from that commit.

### Test data hygiene — legacy weak seed credentials remain

Older `seed.py`, historical test modules, and assistant text still contain `password123`. Production validation and the current manual seed use different credentials, so this is not proof of a live-account defect. However, the legacy files make accidental insecure local deployment and misleading test runs more likely. Replace legacy defaults with environment-only test credentials or quarantine the obsolete test suite before using it as a release gate.

### Authenticated live acceptance remains unavailable

The existing role-based QA audit stopped on an Invalid credentials response. Public and unauthenticated negative checks were completed, but doctor, receptionist, clinic-admin, patient, and super-admin live journeys require current disposable QA account credentials.

## Non-blocking limits

The 165-test backend run includes functional, integrity, concurrency, and synthetic load checks. It does not prove external payment settlement, email/SMS/WhatsApp delivery, Google OAuth/calendar synchronization, long-duration capacity, or end-user browser/accessibility paths on production.
