# Backend Architecture

## Framework & Stack
- **Framework**: FastAPI (Python 3.11).
- **Server**: Uvicorn running under Supervisor.
- **Database Driver**: Motor (Async MongoDB).
- **Validation**: Pydantic v2.
- **Authentication**: JWT (JSON Web Tokens) with PyJWT and Passlib (Bcrypt).

## Folder Structure
```text
/app/backend/
 ├── routes/                  # API endpoint modules
 │    ├── admin_routes.py     # Super admin endpoints
 │    ├── appointment*.py     # Scheduling endpoints
 │    ├── auth_routes.py      # Login/Registration
 │    ├── billing_routes.py   # Invoices, payments
 │    ├── clinic_routes.py    # Clinic admin configuration
 │    ├── encounter_routes.py # EHR, Prescriptions, Chains
 │    ├── integrations*.py    # 3rd party settings & webhooks
 │    └── webhooks_routes.py  # 3rd party async listeners
 ├── models.py                # Pydantic schemas (DB models & Input validators)
 ├── db.py                    # Motor client initialization
 ├── auth.py                  # JWT logic and core Depends guards
 ├── permissions.py           # RBAC logic and slug definitions
 ├── calendar_sync_worker.py  # Async retry queue for Google Calendar sync (added 2026-07-03)
 ├── integration_engine.py    # Real API SDK implementations (Stripe, Twilio, etc.)
 ├── billing_engine.py        # SaaS subscription limits logic
 ├── crypto_helper.py         # Fernet symmetric encryption for secrets
 ├── server.py                # FastAPI app initialization and CORS
 └── tests/                   # Pytest suite
```

## Security & Middleware
- **CORS**: Configured in `server.py` to allow frontend origins.
- **Encryption**: Integration keys are encrypted at rest using `crypto_helper.py`.
- **Tenant Isolation**: Handled manually in route logic. Every query incorporates `clinic_id: user["clinic_id"]` unless the user is a `super_admin`. As of 2026-07-03, subscription endpoints (`subscriptions_routes.py`) also enforce this via `_ensure_own_clinic_or_super()` — a gap that previously allowed any authorized role to target another tenant's subscription by URL `clinic_id` was found and fixed while building the Clinic Admin self-upgrade flow (see `CHANGELOG.md`).

## Async / Background Work
- `calendar_sync_worker.py` (added 2026-07-03): Google Calendar sync no longer runs inline in the request/response cycle. `enqueue_calendar_sync()` records a `calendar_sync_jobs` document and fires the first attempt via `asyncio.create_task` (non-blocking); a `retry_sweep_loop()` background task (started from `server.py`'s startup event) retries failed jobs with exponential backoff (max 5 attempts). This is a lightweight in-process queue — no Celery/Redis dependency was introduced, matching the existing stack.

## Testing (`backend/tests/`)
- Pytest, run via `cd /app/backend && python -m pytest <path> -v`. `pytest.ini` pins `-n 2 --dist loadscope` (2 xdist workers, tests grouped per-class onto one worker) — **do not modify `addopts`**; it's a deliberate, documented convention (comment at the top of `pytest.ini`).
- `tests/conftest.py` (hardened 2026-07-03): loads `REACT_APP_BACKEND_URL` from `frontend/.env` into `os.environ` if the caller didn't export it, and transparently caches successful `/auth/login` responses on disk (600s TTL) so the many files that each independently log into the same seeded accounts don't collectively trip the production login rate limiter (`rate_limit.py`, 10 attempts/60s/IP). See `CHANGELOG.md` "Session N+3" for the full rationale, and `KNOWN_ISSUES_AND_PENDING_WORK.md` for the one remaining aggregate-fragility caveat (running the *entire* legacy `tests/` folder in one shot).
- Most individual test files each define their own `BASE_URL`/`_login()` helpers rather than sharing a fixture across files — this is pre-existing convention across ~27 files, not something to "clean up" casually; changing it touches every file's collection behavior.

## Known Backend Issues
- A Kubernetes Ingress CORS override issue intermittently affects cross-origin headers, requiring infrastructure-level resolution (logged in memory/SECURITY.md).
- ~93 non-critical React hook dependency warnings remain in the frontend console (cosmetic, deferred per explicit user request on 2026-07-03).