# Project Structure

```text
/app
 ├── backend/                   # FastAPI Python Application
 │    ├── models.py             # Pydantic schemas (Database & API validation)
 │    ├── db.py                 # MongoDB motor client setup
 │    ├── server.py             # App entry point, CORS, Router registration
 │    ├── auth.py               # JWT generation and validation
 │    ├── permissions.py        # RBAC definitions and validation hooks
 │    ├── integration_engine.py # Core engine for 3rd party APIs (Stripe, Twilio, etc)
 │    ├── crypto_helper.py      # Symmetric encryption utility for API keys
 │    ├── routes/               # API endpoint controllers
 │    │    ├── admin_routes.py  # Super admin operations
 │    │    ├── auth_routes.py   # Login logic
 │    │    ├── billing_routes.py# Invoicing and payments
 │    │    ├── clinic_routes.py # Clinic admin operations
 │    │    ├── encounter_routes.py # Clinical flows (EHR)
 │    │    ├── subscriptions_routes.py # Plan catalog + self-upgrade (tenant-gated)
 │    │    ├── doctor_module_routes.py # Doctor profile, schedule, iCal subscription tokens
 │    │    └── ...
 │    ├── calendar_sync_worker.py # Async retry queue for Google Calendar sync
 │    ├── seed*.py              # Database seeding scripts
 │    ├── requirements.txt      # Python dependencies
 │    └── .env                  # Backend environment variables (DB, JWT secret)
 │
 ├── frontend/                  # React Application
 │    ├── src/
 │    │    ├── App.js           # Route definitions and Auth/RBAC wrappers
 │    │    ├── index.js         # React DOM mount
 │    │    ├── lib/             # Core utilities (api.js interceptors, auth.jsx context)
 │    │    ├── components/      # Shared components (Modals, StatCards, Layouts)
 │    │    └── pages/           # Domain-driven page modules
 │    │         ├── clinical/   # Doctor encounter interfaces
 │    │         ├── reception/  # Front desk queue interfaces
 │    │         ├── patient360/ # Unified patient history views
 │    │         ├── superadmin/ # Platform dashboards (includes WebhookEventsPage.jsx)
 │    │         ├── clinicadmin/ # Includes ClinicWebsiteCMS.jsx, ClinicBillingPage.jsx (self-upgrade)
 │    │         └── ...
 │    ├── package.json          # Node dependencies
 │    └── .env                  # Frontend environment variables (API URL)
 │
 ├── docs/                      # Technical Documentation (You are here)
 └── test_reports/              # Automated QA reports
```