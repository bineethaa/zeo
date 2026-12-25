# Database Schema and Seeding

MongoDB is a schemaless database, but MediGenie enforces strict schema definitions at the application layer using Pydantic.

## Database Schema Reference
The single source of truth for the database schema is located at:
`/app/backend/models.py`

This file contains all data models, field types, default values, and relationships. When writing new queries or routes, always refer to `models.py` to ensure you are referencing the correct fields.

## Database Seeding
To ensure a consistent development and testing environment, several seed scripts are provided in the `/app/backend` directory.

### 1. `seed_manual_testing_env.py`
**Purpose**: Creates a complete, sanitized dataset for manual QA testing.
- Wipes the database cleanly.
- Seeds base Platform configurations (Plans, Roles).
- Generates 2 Clinics.
- Generates Users (Super Admin, Clinic Admins, Doctors, Receptionists, Nurses).
- Generates Patients and historical Encounters/Appointments.
**Usage**: `python seed_manual_testing_env.py`

### 2. `seed_rbac.py`
**Purpose**: Generates default roles and permission sets in the database.

### 3. `seed_plans.py`
**Purpose**: Generates the default SaaS subscription plans (Basic, Pro, Enterprise).

## Safe Database Export / Backup
Because this is an active platform, no raw database dump containing real user data is included in the file system. 

To recreate the exact sanitized structure:
1. Ensure your local MongoDB is running.
2. Execute `/app/backend/seed_manual_testing_env.py`.
3. You now have a complete, safe representation of the database locally.

If a raw BSON/JSON export of the sanitized data is required for external systems, you can generate it using the standard MongoDB tools against your local instance *after* running the seed script:
```bash
mongoexport --uri="mongodb://localhost:27017" --db=medigenie_local --out=medigenie_export.json
```