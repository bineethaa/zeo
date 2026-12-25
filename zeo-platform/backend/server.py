"""MediGenie FastAPI server."""
import logging
import os
from pathlib import Path
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from dotenv import load_dotenv
from starlette.middleware.cors import CORSMiddleware

from db import client, db
from routes.auth_routes import router as auth_router
from routes.admin_routes import router as admin_router, ensure_impersonation_indexes
from routes.clinic_routes import router as clinic_router
from routes.appointment_routes import router as appt_router
from routes.encounter_routes import router as enc_router, ensure_clinical_indexes
from routes.billing_routes import router as billing_router, ensure_billing_indexes
from routes.assistant_routes import router as assistant_router
from routes.dashboard_routes import router as dashboard_router
from routes.checklist_routes import router as checklist_router
from routes.rbac_routes import router as rbac_router
from routes.export_routes import router as export_router
from routes.assistant_chat import router as assistant_chat_router
from routes.plans_routes import router as plans_router
from routes.subscriptions_routes import router as subscriptions_router
from routes.integrations_routes import router as integrations_router
from routes.webhooks_routes import router as webhooks_router
from routes.admin_reports_routes import router as admin_reports_router
from routes.admin_patients_routes import router as admin_patients_router
from routes.doctor_module_routes import router as doctor_module_router
from routes.services_module_routes import router as services_module_router
from routes.followups_module_routes import router as followups_module_router
from routes.appointments_module_routes import router as appointments_module_router
from routes.patients_module_routes import router as patients_module_router
from routes.clinic_applications_routes import router as clinic_applications_router
from routes.platform_billing_routes import router as platform_billing_router, ensure_platform_billing_indexes
from routes.online_consultations_routes import router as online_consultations_router, ensure_consultation_indexes
from routes.organization_routes import router as organization_router
from routes.profile_routes import router as profile_router, ensure_profile_indexes
from routes.clinic_reports_routes import router as clinic_reports_router
from routes.visit_routes import router as visit_router, ensure_visit_indexes
from rate_limit import rate_limit_middleware

ROOT_DIR = Path(__file__).parent
load_dotenv(ROOT_DIR / ".env")

app = FastAPI(title="MediGenie", docs_url=None, redoc_url=None, openapi_url=None)

from routes.zeo_routes import router as zeo_router, ensure_zeo_indexes
app.include_router(zeo_router)

# Routers
app.include_router(auth_router)
app.include_router(admin_router)
app.include_router(clinic_router)
app.include_router(appt_router)
app.include_router(enc_router)
app.include_router(billing_router)

from routes.clinic_website_routes import router as website_admin_router
from routes.public_website_routes import router as website_public_router
from routes.public_directory_routes import router as public_directory_router, ensure_public_directory_indexes
from appointment_lifecycle import appointment_expiry_loop
app.include_router(website_admin_router)
app.include_router(website_public_router)
app.include_router(public_directory_router)
app.include_router(assistant_router)
app.include_router(dashboard_router)
app.include_router(checklist_router)
app.include_router(rbac_router)
app.include_router(export_router)
app.include_router(assistant_chat_router)
app.include_router(plans_router)
app.include_router(subscriptions_router)
app.include_router(integrations_router)
app.include_router(webhooks_router)
app.include_router(admin_reports_router)
app.include_router(admin_patients_router)
app.include_router(doctor_module_router)
app.include_router(services_module_router)
app.include_router(followups_module_router)
app.include_router(appointments_module_router)
app.include_router(patients_module_router)
app.include_router(clinic_applications_router)
app.include_router(platform_billing_router)
app.include_router(online_consultations_router)
app.include_router(organization_router)
app.include_router(profile_router)
app.include_router(clinic_reports_router)
app.include_router(visit_router)

# Static files (doctor avatars, website gallery)
from fastapi.staticfiles import StaticFiles
STATIC_DIR = ROOT_DIR / "static"
(STATIC_DIR / "doctor_avatars").mkdir(parents=True, exist_ok=True)
(STATIC_DIR / "website_gallery").mkdir(parents=True, exist_ok=True)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.on_event("startup")
async def seed_pricing_on_boot():
    """Auto-seed default pricing plans + migrate any legacy clinic without a
    subscription record. Idempotent — runs cheaply on every boot."""
    try:
        from seed_plans import seed_default_plans, migrate_existing_clinics_to_legacy
        from seed_rbac import seed_default_roles, assign_default_roles_to_users
        await seed_default_plans()
        await migrate_existing_clinics_to_legacy()
        await seed_default_roles()
        await assign_default_roles_to_users()
        from identity import backfill_identity_models
        await backfill_identity_models()
        from organization import backfill_organizations
        await backfill_organizations()
        from availability_migrations import migrate_schedule_periods
        await migrate_schedule_periods()
        # Phase 5 backward compatibility and application uniqueness.
        await db.clinics.update_many({"status": {"$exists": False}}, {"$set": {"status": "active"}})
        await db.clinic_applications.create_index("application_id", unique=True)
        await db.clinic_applications.create_index("activation_token_hash", unique=True, sparse=True)
        await ensure_platform_billing_indexes()
        await ensure_public_directory_indexes()
        await ensure_profile_indexes()
        await ensure_zeo_indexes()
        await ensure_consultation_indexes()
        await ensure_billing_indexes()
        await ensure_clinical_indexes()
        await ensure_impersonation_indexes()
        await ensure_visit_indexes()
        await db.subscription_offline_payments.create_index("reference_key", unique=True)
        # Expired idle-session records are disposable; authorization checks the
        # deadline itself and never relies on Mongo's asynchronous TTL cleanup.
        await db.staff_idle_sessions.create_index("deadline", expireAfterSeconds=0)
        from deployment_migrations import encrypt_consultation_urls
        await encrypt_consultation_urls()
    except Exception as e:
        logging.exception(f"Pricing/RBAC startup seed failed: {e}")
        if os.environ.get("APP_ENV","").lower() in {"production","prod"}: raise


@app.on_event("startup")
async def start_calendar_sync_worker():
    """Launch the background retry sweep for calendar sync jobs."""
    import asyncio
    from calendar_sync_worker import retry_sweep_loop
    asyncio.create_task(retry_sweep_loop())
    asyncio.create_task(appointment_expiry_loop())


@app.get("/api/")
async def root():
    return {"message": "MediGenie API running"}


@app.get("/api/health")
async def health():
    return {"status": "ok"}

@app.get("/api/readiness")
async def readiness():
    try:
        await db.command("ping")
        from field_encryption import _keys
        from deployment_migrations import consultation_encryption_integrity
        if not _keys(): return {"status":"not_ready","checks":{"database":True,"field_encryption":False}}
        integrity=await consultation_encryption_integrity()
        if not integrity["ok"]: return JSONResponse({"status":"not_ready","checks":{"database":True,"field_encryption":False},"encryption_integrity":integrity},status_code=503)
        return {"status":"ready","checks":{"database":True,"field_encryption":True},"encryption_integrity":integrity}
    except Exception:
        return JSONResponse({"status":"not_ready"},status_code=503)


# FIX (SEC-002): CORS — explicit allow-list from env, no wildcard reflection
# with credentials. Origins in CORS_ORIGINS must be comma-separated full URLs.
_cors_origins = [o.strip() for o in os.environ.get("CORS_ORIGINS", "").split(",") if o.strip()]
if not _cors_origins:
    raise RuntimeError(
        "CORS_ORIGINS environment variable must list at least one allowed origin "
        "(e.g. https://app.medigenie.in). Wildcards are not allowed with credentials."
    )
app.add_middleware(
    CORSMiddleware,
    allow_credentials=True,
    allow_origins=_cors_origins,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Requested-With", "X-Branch-ID"],
)

# P3 hardening — per-IP rate limit on login + assistant chat
app.middleware("http")(rate_limit_middleware)

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s")
logger = logging.getLogger(__name__)


@app.on_event("shutdown")
async def shutdown_db_client():
    client.close()
