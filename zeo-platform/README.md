# MediGenie - Healthcare SaaS Platform

Welcome to the source code of **MediGenie**. This repository contains a fully functional, multi-tenant healthcare SaaS platform built with React, FastAPI, and MongoDB.

This project was initially developed using the Emergent AI platform and is structured cleanly for a hand-off to manual development or external AI coding tools like Codex/Copilot.

## 📚 Complete Technical Documentation

We have prepared a comprehensive, highly-detailed documentation suite located in the `/docs` folder. 

**Start here:**
1. 📖 [Handover Guide](./docs/HANDOVER.md) - Crucial first steps for the new developer.
2. 📝 [Changelog](./docs/CHANGELOG.md) - Session-by-session record of every feature-level change, why, and which files were touched. Read this before touching RBAC, the Website CMS, subscriptions, or the async calendar/webhook infra.
3. 🐞 [Known Issues & Pending Work](./docs/KNOWN_ISSUES_AND_PENDING_WORK.md) - What's still open, what's resolved, and what's explicitly deferred/out of scope.
4. 🏗️ [Architecture & Data Flow](./docs/ARCHITECTURE_AND_DATA_FLOW.md) - System architecture, flowcharts, and ERDs.
5. 🗺️ [Project Overview](./docs/PROJECT_OVERVIEW.md) - High-level system goals and current app status.
6. ⚙️ [Backend Architecture](./docs/BACKEND_ARCHITECTURE.md) - FastAPI routing and middleware.
7. 🎨 [Frontend Architecture](./docs/FRONTEND_ARCHITECTURE.md) - React structuring and Tailwind setup.
8. 🗄️ [Database Schema & Seeding](./docs/DATABASE_SCHEMA_AND_SEEDING.md) - How to safely export and seed MongoDB.
9. 🚀 [Setup & Deployment](./docs/SETUP_AND_DEPLOYMENT.md) - Instructions to run locally and deploy to production.
10. ✅ [Testing Report](./docs/TESTING_REPORT.md) - What's been verified, by which testing pass, and the regression suite to run before touching recently-changed areas.
11. 🎯 [UI, Branding & Scheduling Update](./docs/UI_BRANDING_AND_SCHEDULING_UPDATE_2026-08-15.md) - Approved mascot rollout, public-page UX changes, pricing branch limits, multi-block doctor schedules, and booking verification.

Also see `/app/memory/PRD.md` (living product requirements + prioritized backlog), `/app/memory/SECURITY.md` (security audit history), and `/app/memory/test_credentials.md` (seeded test account credentials).

## 🛠 Tech Stack
- **Frontend**: React 18, React Router v6, Tailwind CSS, Framer Motion, Shadcn UI.
- **Backend**: Python 3.11, FastAPI, Uvicorn, Motor (Async MongoDB), Pydantic v2.
- **Database**: MongoDB.
- **Security**: JWT Authentication, Fernet Symmetric Encryption (for 3rd party keys).

## 🚀 Quick Start (Local)

1. Clone the repository.
2. Refer to `/.env.example` to set up your environment variables.
3. Run the backend:
   ```bash
   cd backend
   pip install -r requirements.txt
   python seed_manual_testing_env.py
   uvicorn server:app --reload --port 8001
   ```
4. Run the frontend:
   ```bash
   cd frontend
   yarn install
   yarn start
   ```
