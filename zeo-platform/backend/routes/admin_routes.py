"""Super Admin routes: clinics, plans, impersonation, audit logs."""
from datetime import datetime, timezone, timedelta
import base64
import json
from io import BytesIO
from pathlib import Path
from uuid import uuid4
from fastapi import APIRouter, HTTPException, Depends, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from typing import Optional, List
from db import db
from models import gen_id, utcnow, ImpersonationStart, PlatformInvoiceInput
from auth import require_role, log_audit, hash_password, get_current_user, decode_jwt
from permissions import require_permission, ensure_default_role_assignment
from billing_engine import (
    get_active_subscription, get_latest_subscription, trial_remaining_days,
)
from api_documentation_export import build_docx, build_pdf

router = APIRouter(prefix="/api/admin", tags=["super-admin"])
CLINIC_LOGO_DIR = Path(__file__).resolve().parents[1] / "static" / "clinic_logos"
CLINIC_LOGO_DIR.mkdir(parents=True, exist_ok=True)

IMPERSONATION_ROLES = {
    "clinic_admin", "doctor", "receptionist", "nurse", "billing_staff",
    "lab_staff", "support_staff",
}
IMPERSONATION_TTL_MINUTES = 30


async def ensure_impersonation_indexes():
    """Enforce one live support session per Super Admin, including under races."""
    await db.impersonation_sessions.create_index("impersonation_id", unique=True)
    await db.impersonation_sessions.create_index(
        "super_admin_id",
        unique=True,
        partialFilterExpression={"status": "active"},
        name="one_active_impersonation_per_admin",
    )


@router.get("/api-documentation/download/{file_format}")
async def download_api_documentation(file_format: str, request: Request,
                                     user=Depends(require_role("super_admin"))):
    """Export the live, authenticated OpenAPI reference without exposing docs publicly."""
    if file_format not in {"pdf", "docx", "json"}:
        raise HTTPException(404, "Supported documentation formats are PDF, Word and OpenAPI JSON")
    spec = request.app.openapi()
    content = build_pdf(spec) if file_format == "pdf" else build_docx(spec) if file_format == "docx" else json.dumps(spec, indent=2).encode()
    media_type = "application/pdf" if file_format == "pdf" else "application/vnd.openxmlformats-officedocument.wordprocessingml.document" if file_format == "docx" else "application/json"
    filename = f"MediGenie-API-Documentation.{file_format}"
    await log_audit(actor_user_id=user["user_id"], action="api_documentation_download",
                    entity_type="api_documentation", entity_id=file_format,
                    metadata={"format": file_format, "endpoint_count": len(request.app.openapi().get("paths", {}))})
    return StreamingResponse(BytesIO(content), media_type=media_type,
                             headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@router.get("/api-documentation/spec")
async def api_documentation_spec(request: Request, user=Depends(require_role("super_admin"))):
    return request.app.openapi()


class CreateClinicInput(BaseModel):
    name: str
    slug: str
    admin_name: str
    admin_email: str
    admin_password: str = Field(min_length=12)
    plan_id: Optional[str] = None
    phone: Optional[str] = None
    address: Optional[str] = None
    email: Optional[str] = None
    website: Optional[str] = None
    description: Optional[str] = None
    departments: List[str] = Field(default_factory=list)


class UpdateClinicInput(BaseModel):
    name: Optional[str] = None
    slug: Optional[str] = None
    phone: Optional[str] = None
    address: Optional[str] = None
    email: Optional[str] = None
    website: Optional[str] = None
    description: Optional[str] = None
    logo_url: Optional[str] = None
    online_booking_enabled: Optional[bool] = None
    patient_portal_enabled: Optional[bool] = None
    state: Optional[str] = None
    district: Optional[str] = None
    city: Optional[str] = None
    locality: Optional[str] = None
    postal_code: Optional[str] = None
    landmark: Optional[str] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    public_directory_enabled: Optional[bool] = None
    departments: Optional[List[str]] = None

class AdminClinicLogoInput(BaseModel):
    data_url: str


class ClinicNoteInput(BaseModel):
    note: str
    category: str = "support"  # support | billing | onboarding | risk | other


class BulkClinicActionInput(BaseModel):
    clinic_ids: List[str]
    action: str  # suspend | disable | reactivate | restore | soft_delete | export
    reason: str = "Bulk admin action"
    notes: Optional[str] = None


class PlanInput(BaseModel):
    name: str
    price: float
    billing_cycle: str = "monthly"
    features: List[str] = []
    limits: dict = {}


@router.get("/overview")
async def overview(user=Depends(require_role("super_admin"))):
    clinics_total = await db.clinics.count_documents({})
    clinics_active = await db.clinics.count_documents({"status": "active"})
    appts_total = await db.appointments.count_documents({})
    # SaaS revenue (subscriptions paid by clinics — placeholder using plans)
    pipeline = [
        {"$group": {"_id": None, "total": {"$sum": "$paid_amount"}}}
    ]
    inv_cursor = db.invoices.aggregate(pipeline)
    total_payments = 0.0
    async for row in inv_cursor:
        total_payments = row.get("total", 0)
    # SaaS revenue from active subscriptions (count * plan price)
    plans = {}
    async for p in db.plans.find({}, {"_id": 0}):
        plans[p["plan_id"]] = p
    saas_revenue = 0.0
    trial_clinics = 0
    async for c in db.clinics.find({}, {"_id": 0}):
        plan = plans.get(c.get("plan_id"))
        if c.get("status") == "active" and plan:
            saas_revenue += plan.get("price", 0)
        trial_ends = c.get("trial_ends_at")
        if trial_ends:
            try:
                te = datetime.fromisoformat(trial_ends)
                if te.tzinfo is None:
                    te = te.replace(tzinfo=timezone.utc)
                if te > datetime.now(timezone.utc):
                    trial_clinics += 1
            except Exception:
                pass

    return {
        "clinics_total": clinics_total,
        "clinics_active": clinics_active,
        "trial_clinics": trial_clinics,
        "saas_monthly_revenue": round(saas_revenue, 2),
        "total_clinic_payment_volume": round(total_payments, 2),
        "appointments_total": appts_total,
    }


def _parse_iso(value):
    if not value:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, str):
        try:
            dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except Exception:
            return None
    return None


def _days_between(target):
    if not target:
        return None
    dt = _parse_iso(target)
    if not dt:
        return None
    return (dt - datetime.now(timezone.utc)).days


async def _enrich_clinic(clinic: dict, include_counts: bool = True) -> dict:
    """Add subscription, plan, renewal, and aggregate counts to a clinic dict."""
    cid = clinic["clinic_id"]
    sub = await get_latest_subscription(cid)
    plan = None
    if sub:
        plan = await db.plans.find_one({"plan_id": sub["plan_id"]}, {"_id": 0})
    elif clinic.get("plan_id"):
        plan = await db.plans.find_one({"plan_id": clinic["plan_id"]}, {"_id": 0})
    admin = await db.users.find_one(
        {"clinic_id": cid, "role": "clinic_admin", "status": {"$ne": "deleted"}},
        {"_id": 0, "password_hash": 0},
    )
    enriched = dict(clinic)
    enriched["admin"] = (
        {"user_id": admin["user_id"], "name": admin["name"], "email": admin["email"],
         "phone": admin.get("phone"), "status": admin.get("status")}
        if admin else None
    )
    enriched["plan"] = (
        {"plan_id": plan["plan_id"], "name": plan["name"],
         "visibility": plan.get("visibility"),
         "monthly_price": plan.get("monthly_price") or plan.get("price", 0),
         "billing_cycle": plan.get("billing_cycle", "monthly"),
         "currency": plan.get("currency", "INR")}
        if plan else None
    )
    if sub:
        enriched["subscription_status"] = sub.get("status")
        enriched["is_trial"] = bool(sub.get("is_trial"))
        enriched["trial_ends_at"] = sub.get("trial_ends_at")
        enriched["trial_status"] = sub.get("trial_status")
        enriched["trial_remaining_days"] = trial_remaining_days(sub)
        enriched["next_renewal_date"] = sub.get("current_period_end")
        enriched["renewal_days_remaining"] = _days_between(sub.get("current_period_end"))
        enriched["last_payment_date"] = sub.get("last_payment_at")
        enriched["payment_status"] = sub.get("payment_status")
        enriched["amount"] = sub.get("amount")
        enriched["currency"] = sub.get("currency", "INR")
        enriched["billing_cycle"] = sub.get("billing_cycle", "monthly")
    else:
        enriched["subscription_status"] = clinic.get("status", "active")
        enriched["is_trial"] = False
        enriched["trial_ends_at"] = clinic.get("trial_ends_at")
        enriched["trial_remaining_days"] = _days_between(clinic.get("trial_ends_at"))
        enriched["next_renewal_date"] = None
        enriched["renewal_days_remaining"] = None
        enriched["payment_status"] = None
        enriched["amount"] = None
        enriched["currency"] = "INR"

    if include_counts:
        # Counts in parallel-ish (sequential await is fine; Mongo is fast on local)
        now = datetime.now(timezone.utc)
        month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0).isoformat()
        enriched["users_count"] = await db.users.count_documents(
            {"clinic_id": cid, "status": {"$ne": "deleted"}})
        enriched["doctors_count"] = await db.users.count_documents(
            {"clinic_id": cid, "role": "doctor", "status": {"$ne": "deleted"}})
        enriched["staff_count"] = await db.users.count_documents(
            {"clinic_id": cid, "role": {"$in": ["receptionist", "nurse", "billing_staff"]},
             "status": {"$ne": "deleted"}})
        enriched["patients_count"] = await db.patients.count_documents(
            {"clinic_id": cid, "status": {"$ne": "deleted"}})
        enriched["appointments_count"] = await db.appointments.count_documents({"clinic_id": cid})
        enriched["appointments_this_month"] = await db.appointments.count_documents(
            {"clinic_id": cid, "created_at": {"$gte": month_start}})
        # Revenue total + this month
        total_rev = 0.0
        month_rev = 0.0
        async for r in db.invoices.aggregate([
            {"$match": {"clinic_id": cid}},
            {"$group": {"_id": None, "total": {"$sum": "$paid_amount"}}},
        ]):
            total_rev = r.get("total", 0) or 0
        async for r in db.invoices.aggregate([
            {"$match": {"clinic_id": cid, "created_at": {"$gte": month_start}}},
            {"$group": {"_id": None, "total": {"$sum": "$paid_amount"}}},
        ]):
            month_rev = r.get("total", 0) or 0
        enriched["revenue"] = round(total_rev, 2)
        enriched["revenue_this_month"] = round(month_rev, 2)
    return enriched


@router.get("/clinics")
async def list_clinics(
    user=Depends(require_role("super_admin")),
    q: Optional[str] = None,
    status_filter: Optional[str] = None,   # active | trial | suspended | disabled | cancelled | deleted
    plan_id: Optional[str] = None,
    trial_status: Optional[str] = None,    # active | ending_soon | expired | none
    renewal_due: Optional[str] = None,     # 7 | 15 | 30 | overdue
    payment_status: Optional[str] = None,  # paid | pending | overdue | trial
    include_deleted: bool = False,
    sort_by: str = "created_at",
    sort_dir: int = -1,
    limit: int = 200,
):
    """Enriched list with search/filter/sort. Each row includes admin, plan,
    subscription, renewal, counts, and revenue."""
    flt: dict = {}
    if not include_deleted:
        flt["status"] = {"$ne": "deleted"}
    if status_filter:
        # `deleted` maps to clinics.status==deleted; subscription statuses come from sub doc, filter post-enrich
        if status_filter == "deleted":
            flt["status"] = "deleted"
        elif status_filter in ("active", "suspended", "disabled"):
            flt["status"] = status_filter
    if q:
        rx = {"$regex": q.strip(), "$options": "i"}
        flt["$or"] = [{"name": rx}, {"slug": rx}, {"phone": rx}, {"email": rx}]
    allowed_sort = {"created_at", "name", "updated_at", "status", "slug"}
    sort_field = sort_by if sort_by in allowed_sort else "created_at"

    rows = await db.clinics.find(flt, {"_id": 0}).sort(sort_field, sort_dir).limit(limit).to_list(limit)
    out = []
    for c in rows:
        e = await _enrich_clinic(c)
        # Post-filter by enriched fields
        if plan_id and (e.get("plan") or {}).get("plan_id") != plan_id:
            continue
        if status_filter in ("trial", "cancelled") and e.get("subscription_status") != status_filter:
            continue
        if trial_status:
            tr = e.get("trial_remaining_days")
            if trial_status == "active" and not (e.get("is_trial") and (tr or 0) > 7):
                continue
            if trial_status == "ending_soon" and not (e.get("is_trial") and 0 <= (tr or -1) <= 7):
                continue
            if trial_status == "expired" and not (e.get("is_trial") and (tr or 1) < 0):
                continue
            if trial_status == "none" and e.get("is_trial"):
                continue
        if renewal_due:
            rd = e.get("renewal_days_remaining")
            if renewal_due == "overdue" and (rd is None or rd >= 0):
                continue
            elif renewal_due in ("7", "15", "30"):
                window = int(renewal_due)
                if rd is None or rd < 0 or rd > window:
                    continue
        if payment_status and e.get("payment_status") != payment_status:
            continue
        out.append(e)
    return out


@router.post("/clinics")
async def create_clinic(payload: CreateClinicInput, user=Depends(require_role("super_admin"))):
    if await db.clinics.find_one({"slug": payload.slug.lower()}):
        raise HTTPException(400, "Slug already taken")
    if await db.users.find_one({"email": payload.admin_email.lower()}):
        raise HTTPException(400, "Email already in use")
    clinic_id = gen_id("clinic")
    plan = None
    if payload.plan_id:
        plan = await db.plans.find_one({"plan_id": payload.plan_id}, {"_id": 0})
    if not plan:
        plan = await db.plans.find_one({"name": "Starter"}, {"_id": 0})
    clinic_doc = {
        "clinic_id": clinic_id,
        "name": payload.name,
        "slug": payload.slug.lower(),
        "phone": payload.phone,
        "address": payload.address,
        "email": payload.email,
        "website": payload.website,
        "description": payload.description,
        "departments": list(dict.fromkeys(value.strip() for value in payload.departments if value.strip())),
        "status": "active",
        "plan_id": plan["plan_id"] if plan else None,
        "trial_ends_at": (datetime.now(timezone.utc) + timedelta(days=14)).isoformat(),
        "created_at": utcnow(),
        "updated_at": utcnow(),
        "created_by": user["user_id"],
    }
    await db.clinics.insert_one(clinic_doc.copy())
    admin_id = gen_id("user")
    await db.users.insert_one({
        "user_id": admin_id,
        "name": payload.admin_name,
        "email": payload.admin_email.lower(),
        "role": "clinic_admin",
        "clinic_id": clinic_id,
        "status": "active",
        "password_hash": hash_password(payload.admin_password),
        "created_at": utcnow(),
    })
    await ensure_default_role_assignment(admin_id, "clinic_admin", clinic_id, user["user_id"])
    # Seed a trial subscription so suspend/disable/reactivate work out of the box
    if plan:
        trial_days = int(plan.get("trial_days") or 14)
        trial_start = utcnow()
        trial_end_dt = datetime.now(timezone.utc) + timedelta(days=trial_days)
        sub_doc = {
            "subscription_id": gen_id("sub"),
            "clinic_id": clinic_id,
            "plan_id": plan["plan_id"],
            "status": "trial",
            "is_trial": True,
            "trial_started_at": trial_start,
            "trial_ends_at": trial_end_dt.isoformat(),
            "trial_status": "active",
            "started_at": trial_start,
            "current_period_start": trial_start,
            "current_period_end": trial_end_dt.isoformat(),
            "cancelled_at": None, "suspended_at": None,
            "disabled_at": None, "reactivated_at": None,
            "payment_status": "trial",
            "amount": plan.get("monthly_price") or plan.get("price") or 0,
            "currency": plan.get("currency", "INR"),
            "billing_cycle": plan.get("billing_cycle", "monthly"),
            "notes": "Auto-seeded on clinic creation",
            "created_at": utcnow(),
            "updated_at": utcnow(),
        }
        await db.clinic_subscriptions.insert_one(sub_doc.copy())
    await log_audit(
        actor_user_id=user["user_id"], action="clinic_create",
        clinic_id=clinic_id, entity_type="clinic", entity_id=clinic_id,
        description=f"Created clinic {payload.name}",
        metadata={"admin_user_id": admin_id, "plan_id": clinic_doc["plan_id"]},
    )
    return {"clinic_id": clinic_id, "admin_user_id": admin_id, "slug": clinic_doc["slug"]}


@router.get("/clinics/{clinic_id}/detail")
async def clinic_detail(clinic_id: str, user=Depends(require_role("super_admin"))):
    c = await db.clinics.find_one({"clinic_id": clinic_id}, {"_id": 0})
    if not c:
        raise HTTPException(404, "Clinic not found")
    enriched = await _enrich_clinic(c)
    # Users breakdown
    users = await db.users.find(
        {"clinic_id": clinic_id, "status": {"$ne": "deleted"}},
        {"_id": 0, "password_hash": 0},
    ).sort("created_at", -1).to_list(500)
    # Doctors list
    doctors = [u for u in users if u.get("role") == "doctor"]
    # Recent activity (last 20 audit logs)
    activity = await db.audit_logs.find(
        {"clinic_id": clinic_id}, {"_id": 0},
    ).sort("created_at", -1).limit(20).to_list(20)
    # Internal notes
    notes = await db.clinic_notes.find(
        {"clinic_id": clinic_id}, {"_id": 0},
    ).sort("created_at", -1).limit(100).to_list(100)
    # Subscription history
    history = await db.subscription_plan_changes.find(
        {"clinic_id": clinic_id}, {"_id": 0},
    ).sort("created_at", -1).limit(50).to_list(50)
    # Payment history (clinic SaaS invoices — not implemented yet, return [])
    payment_history: list = []
    # Patient stats
    now = datetime.now(timezone.utc)
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0).isoformat()
    patients_new_this_month = await db.patients.count_documents(
        {"clinic_id": clinic_id, "created_at": {"$gte": month_start},
         "status": {"$ne": "deleted"}})
    # Appointment breakdown
    appt_pipeline = [
        {"$match": {"clinic_id": clinic_id}},
        {"$group": {"_id": "$status", "count": {"$sum": 1}}},
    ]
    appt_breakdown: dict = {}
    async for row in db.appointments.aggregate(appt_pipeline):
        appt_breakdown[row["_id"] or "unknown"] = row["count"]
    # Last active = latest login or activity
    last_login = await db.users.find_one(
        {"clinic_id": clinic_id, "last_login_at": {"$exists": True, "$ne": None}},
        {"_id": 0, "last_login_at": 1}, sort=[("last_login_at", -1)],
    )
    enriched["last_active_at"] = last_login.get("last_login_at") if last_login else None
    enriched["patients_new_this_month"] = patients_new_this_month
    enriched["appointments_breakdown"] = appt_breakdown
    enriched["users"] = users
    enriched["doctors"] = doctors
    enriched["activity"] = activity
    enriched["notes"] = notes
    enriched["plan_change_history"] = history
    enriched["payment_history"] = payment_history
    return enriched


@router.patch("/clinics/{clinic_id}")
async def update_clinic(clinic_id: str, payload: UpdateClinicInput,
                        user=Depends(require_role("super_admin"))):
    existing = await db.clinics.find_one({"clinic_id": clinic_id}, {"_id": 0})
    if not existing:
        raise HTTPException(404, "Clinic not found")
    updates = {k: v for k, v in payload.model_dump().items() if v is not None}
    latitude = updates.get("latitude", existing.get("latitude"))
    longitude = updates.get("longitude", existing.get("longitude"))
    if (latitude is not None or longitude is not None):
        if latitude is None or longitude is None: raise HTTPException(422, "Latitude and longitude must be provided together")
        if not -90 <= float(latitude) <= 90 or not -180 <= float(longitude) <= 180: raise HTTPException(422, "Invalid coordinates")
        updates["latitude"], updates["longitude"] = float(latitude), float(longitude)
        updates["location"] = {"type": "Point", "coordinates": [float(longitude), float(latitude)]}
    if updates.get("public_directory_enabled") and (latitude is None or longitude is None):
        raise HTTPException(422, "Confirm the clinic map location before publishing")
    if "slug" in updates and updates["slug"] != existing.get("slug"):
        existing_slug = await db.clinics.find_one(
            {"slug": updates["slug"].lower(), "clinic_id": {"$ne": clinic_id}}, {"_id": 0})
        if existing_slug:
            raise HTTPException(400, "Slug already taken")
        updates["slug"] = updates["slug"].lower()
    if not updates:
        return {"ok": True, "no_changes": True}
    old_values = {k: existing.get(k) for k in updates}
    updates["updated_at"] = utcnow()
    updates["updated_by"] = user["user_id"]
    await db.clinics.update_one({"clinic_id": clinic_id}, {"$set": updates})
    await log_audit(
        actor_user_id=user["user_id"], action="clinic_update",
        clinic_id=clinic_id, entity_type="clinic", entity_id=clinic_id,
        description=f"Updated clinic {existing.get('name')}",
        metadata={"old_values": old_values, "new_values": {k: v for k, v in updates.items() if k not in ("updated_at", "updated_by")}},
    )
    return {"ok": True}


@router.post("/clinics/{clinic_id}/logo")
async def upload_clinic_logo(clinic_id: str, payload: AdminClinicLogoInput, user=Depends(require_role("super_admin"))):
    if not await db.clinics.find_one({"clinic_id": clinic_id}, {"_id": 1}): raise HTTPException(404, "Clinic not found")
    try: header, encoded = payload.data_url.split(",", 1); raw = base64.b64decode(encoded, validate=True)
    except Exception: raise HTTPException(422, "Invalid image data")
    content_types = {"data:image/png;base64": ".png", "data:image/jpeg;base64": ".jpg", "data:image/webp;base64": ".webp"}
    extension = content_types.get(header.lower())
    if not extension: raise HTTPException(422, "Logo must be PNG, JPEG or WebP")
    if len(raw) > 2 * 1024 * 1024: raise HTTPException(422, "Logo must be 2 MB or smaller")
    filename = f"{clinic_id}-{uuid4().hex}{extension}"; (CLINIC_LOGO_DIR / filename).write_bytes(raw)
    logo_url = f"/static/clinic_logos/{filename}"
    await db.clinics.update_one({"clinic_id": clinic_id}, {"$set": {"logo_url": logo_url, "updated_at": utcnow(), "updated_by": user["user_id"]}})
    await log_audit(actor_user_id=user["user_id"], action="clinic_logo_update", clinic_id=clinic_id, entity_type="clinic", entity_id=clinic_id)
    return {"logo_url": logo_url}


@router.delete("/clinics/{clinic_id}")
async def soft_delete_clinic(clinic_id: str, user=Depends(require_role("super_admin"))):
    existing = await db.clinics.find_one({"clinic_id": clinic_id}, {"_id": 0})
    if not existing:
        raise HTTPException(404, "Clinic not found")
    if existing.get("status") == "deleted":
        raise HTTPException(400, "Clinic already deleted")
    prev_status = existing.get("status")
    await db.clinics.update_one(
        {"clinic_id": clinic_id},
        {"$set": {"status": "deleted", "deleted_at": utcnow(),
                  "previous_status": prev_status, "updated_at": utcnow()}},
    )
    await log_audit(
        actor_user_id=user["user_id"], action="clinic_soft_delete",
        clinic_id=clinic_id, entity_type="clinic", entity_id=clinic_id,
        description=f"Soft-deleted clinic {existing.get('name')}",
        metadata={"previous_status": prev_status},
    )
    return {"ok": True}


@router.post("/clinics/{clinic_id}/restore")
async def restore_clinic(clinic_id: str, user=Depends(require_role("super_admin"))):
    existing = await db.clinics.find_one({"clinic_id": clinic_id}, {"_id": 0})
    if not existing:
        raise HTTPException(404, "Clinic not found")
    if existing.get("status") != "deleted":
        raise HTTPException(400, "Clinic is not deleted")
    restore_to = existing.get("previous_status") or "active"
    await db.clinics.update_one(
        {"clinic_id": clinic_id},
        {"$set": {"status": restore_to, "deleted_at": None, "updated_at": utcnow()}},
    )
    await log_audit(
        actor_user_id=user["user_id"], action="clinic_restore",
        clinic_id=clinic_id, entity_type="clinic", entity_id=clinic_id,
        description=f"Restored clinic {existing.get('name')} to {restore_to}",
    )
    return {"ok": True, "status": restore_to}


# ---------- INTERNAL NOTES ----------
@router.get("/clinics/{clinic_id}/notes")
async def list_clinic_notes(clinic_id: str, user=Depends(require_role("super_admin"))):
    rows = await db.clinic_notes.find(
        {"clinic_id": clinic_id}, {"_id": 0},
    ).sort("created_at", -1).limit(200).to_list(200)
    return rows


@router.post("/clinics/{clinic_id}/notes")
async def create_clinic_note(clinic_id: str, payload: ClinicNoteInput,
                              user=Depends(require_role("super_admin"))):
    if not payload.note.strip():
        raise HTTPException(400, "Note cannot be empty")
    if payload.category not in ("support", "billing", "onboarding", "risk", "other"):
        raise HTTPException(400, "Invalid category")
    if not await db.clinics.find_one({"clinic_id": clinic_id}, {"_id": 0}):
        raise HTTPException(404, "Clinic not found")
    doc = {
        "note_id": gen_id("note"),
        "clinic_id": clinic_id,
        "category": payload.category,
        "note": payload.note.strip(),
        "created_by": user["user_id"],
        "created_by_name": user.get("name"),
        "created_at": utcnow(),
    }
    await db.clinic_notes.insert_one(doc.copy())
    await log_audit(
        actor_user_id=user["user_id"], action="clinic_note_create",
        clinic_id=clinic_id, entity_type="clinic_note", entity_id=doc["note_id"],
        description=f"Added {payload.category} note",
    )
    return doc


@router.delete("/clinics/{clinic_id}/notes/{note_id}")
async def delete_clinic_note(clinic_id: str, note_id: str,
                              user=Depends(require_role("super_admin"))):
    existing = await db.clinic_notes.find_one(
        {"note_id": note_id, "clinic_id": clinic_id}, {"_id": 0})
    if not existing:
        raise HTTPException(404, "Note not found")
    await db.clinic_notes.delete_one({"note_id": note_id})
    await log_audit(
        actor_user_id=user["user_id"], action="clinic_note_delete",
        clinic_id=clinic_id, entity_type="clinic_note", entity_id=note_id,
        description="Deleted internal note",
    )
    return {"ok": True}


# ---------- BULK ACTIONS ----------
@router.post("/clinics/bulk")
async def bulk_clinic_action(payload: BulkClinicActionInput,
                              user=Depends(require_role("super_admin"))):
    if payload.action not in ("suspend", "disable", "reactivate", "restore", "soft_delete"):
        raise HTTPException(400, "Invalid bulk action")
    if not payload.clinic_ids:
        raise HTTPException(400, "No clinic_ids provided")
    if len(payload.clinic_ids) > 200:
        raise HTTPException(400, "Cannot bulk-act on more than 200 clinics in one call")
    results = {"ok": [], "failed": []}
    for cid in payload.clinic_ids:
        try:
            c = await db.clinics.find_one({"clinic_id": cid}, {"_id": 0})
            if not c:
                results["failed"].append({"clinic_id": cid, "error": "not_found"})
                continue
            if payload.action == "soft_delete":
                if c.get("status") == "deleted":
                    results["failed"].append({"clinic_id": cid, "error": "already_deleted"})
                    continue
                prev_status = c.get("status")
                await db.clinics.update_one(
                    {"clinic_id": cid},
                    {"$set": {"status": "deleted", "deleted_at": utcnow(),
                              "previous_status": prev_status, "updated_at": utcnow()}},
                )
                await log_audit(actor_user_id=user["user_id"], action="clinic_soft_delete",
                                clinic_id=cid, entity_type="clinic", entity_id=cid,
                                description=f"Bulk soft-delete: {c.get('name')}",
                                metadata={"previous_status": prev_status, "bulk": True, "reason": payload.reason})
            elif payload.action == "restore":
                if c.get("status") != "deleted":
                    results["failed"].append({"clinic_id": cid, "error": "not_deleted"})
                    continue
                restore_to = c.get("previous_status") or "active"
                await db.clinics.update_one(
                    {"clinic_id": cid},
                    {"$set": {"status": restore_to, "deleted_at": None, "updated_at": utcnow()}},
                )
                await log_audit(actor_user_id=user["user_id"], action="clinic_restore",
                                clinic_id=cid, entity_type="clinic", entity_id=cid,
                                description=f"Bulk restore: {c.get('name')} → {restore_to}",
                                metadata={"bulk": True, "reason": payload.reason})
            else:
                # suspend / disable / reactivate: drive via subscription helper.
                # If no subscription exists for the clinic, fall back to setting
                # clinics.status directly so legacy/unsubscribed clinics aren't stuck.
                from routes.subscriptions_routes import _update_status, StatusChangeInput
                target_status = {"suspend": "suspended", "disable": "disabled",
                                  "reactivate": "active"}[payload.action]
                sci = StatusChangeInput(reason=payload.reason, notes=payload.notes)
                existing_sub = await get_active_subscription(cid)
                if existing_sub:
                    try:
                        await _update_status(cid, target_status, sci, user["user_id"],
                                              f"clinic_bulk_{payload.action}")
                    except HTTPException as he:
                        results["failed"].append({"clinic_id": cid, "error": he.detail})
                        continue
                else:
                    await db.clinics.update_one(
                        {"clinic_id": cid},
                        {"$set": {"status": target_status, "updated_at": utcnow()}},
                    )
                    await log_audit(
                        actor_user_id=user["user_id"], action=f"clinic_bulk_{payload.action}",
                        clinic_id=cid, entity_type="clinic", entity_id=cid,
                        description=f"Bulk {payload.action} (no sub): {c.get('name')}",
                        metadata={"bulk": True, "reason": payload.reason, "fallback": "clinic.status"},
                    )
            results["ok"].append(cid)
        except Exception as e:  # noqa: BLE001
            results["failed"].append({"clinic_id": cid, "error": str(e)})
    await log_audit(actor_user_id=user["user_id"], action=f"clinic_bulk_{payload.action}",
                    description=f"Bulk {payload.action}: {len(results['ok'])} ok / {len(results['failed'])} failed",
                    metadata={"clinic_ids": payload.clinic_ids, "reason": payload.reason,
                              "results": results})
    return results


@router.patch("/clinics/{clinic_id}/status")
async def toggle_clinic_status(
    clinic_id: str, status: str, user=Depends(require_role("super_admin"))
):
    if status not in ("active", "suspended"):
        raise HTTPException(400, "Invalid status")
    await db.clinics.update_one({"clinic_id": clinic_id}, {"$set": {"status": status, "updated_at": utcnow()}})
    await log_audit(
        actor_user_id=user["user_id"],
        action=f"clinic_{status}",
        clinic_id=clinic_id,
        entity_type="clinic",
        entity_id=clinic_id,
    )
    return {"ok": True}


@router.get("/plans")
async def list_plans(user=Depends(require_role("super_admin"))):
    return await db.plans.find({}, {"_id": 0}).to_list(100)


@router.post("/plans")
async def create_plan(payload: PlanInput, user=Depends(require_role("super_admin"))):
    plan_id = gen_id("plan")
    doc = {"plan_id": plan_id, **payload.model_dump(), "status": "active"}
    await db.plans.insert_one(doc.copy())
    return doc


# ---------- IMPERSONATION ----------
@router.post("/impersonate/start")
async def start_impersonation(
    payload: ImpersonationStart, user=Depends(require_role("super_admin"))
):
    reason = payload.reason.strip()
    if len(reason) < 5:
        raise HTTPException(422, "A meaningful support reason is required")
    target = await db.users.find_one(
        {"user_id": payload.impersonated_user_id}, {"_id": 0, "password_hash": 0}
    )
    if not target:
        raise HTTPException(404, "Target user not found")
    if target.get("role") not in IMPERSONATION_ROLES or not target.get("clinic_id"):
        raise HTTPException(400, "Only active clinic staff can be impersonated")
    if target.get("status", "active") != "active" or target.get("deleted_at"):
        raise HTTPException(400, "Only active clinic staff can be impersonated")
    clinic = await db.clinics.find_one(
        {"clinic_id": target["clinic_id"], "status": "active", "deleted_at": None},
        {"_id": 0, "clinic_id": 1},
    )
    if not clinic:
        raise HTTPException(400, "The target clinic is not active")
    # End any existing
    now = datetime.now(timezone.utc)
    await db.impersonation_sessions.update_many(
        {"super_admin_id": user["user_id"], "status": "active"},
        {"$set": {"status": "ended", "ended_at": now.isoformat(), "end_reason": "replaced"}},
    )
    imp_id = gen_id("imp")
    doc = {
        "impersonation_id": imp_id,
        "super_admin_id": user["user_id"],
        "impersonated_user_id": target["user_id"],
        "clinic_id": target.get("clinic_id"),
        "reason": reason,
        "started_at": now.isoformat(),
        "expires_at": (now + timedelta(minutes=IMPERSONATION_TTL_MINUTES)).isoformat(),
        "ended_at": None,
        "status": "active",
    }
    await db.impersonation_sessions.insert_one(doc)
    await log_audit(
        actor_user_id=user["user_id"],
        action="impersonation_start",
        clinic_id=target.get("clinic_id"),
        target_user_id=target["user_id"],
        description=f"Reason: {reason}",
        metadata={"impersonation_id": imp_id, "target_role": target["role"],
                  "expires_at": doc["expires_at"]},
    )
    return {"impersonation_id": imp_id, "target": {
        "user_id": target["user_id"], "name": target["name"],
        "email": target["email"], "clinic_id": target.get("clinic_id"),
        "role": target["role"], "expires_at": doc["expires_at"],
    }}


@router.post("/impersonate/stop")
async def stop_impersonation(user=Depends(get_current_user)):
    # When impersonating, user.role == clinic_admin but _impersonated_by is set.
    # When NOT impersonating, only super_admin can call this (no-op).
    super_admin_id = user.get("_impersonated_by") or user["user_id"]
    if not user.get("_impersonated_by"):
        # Confirm caller is a super_admin (defensive — no impersonation active)
        if user.get("role") != "super_admin":
            raise HTTPException(403, "Only super_admin can stop impersonation")
    res = await db.impersonation_sessions.update_many(
        {"super_admin_id": super_admin_id, "status": "active"},
        {"$set": {"status": "ended", "ended_at": utcnow(), "end_reason": "operator_exit"}},
    )
    await log_audit(
        actor_user_id=super_admin_id,
        action="impersonation_end",
        description="Exited impersonation",
    )
    return {"ok": True, "ended_count": res.modified_count}


@router.get("/auth/diagnostics")
async def auth_diagnostics(request: Request, user=Depends(require_role("super_admin"))):
    """Basic, read-only auth/session diagnostics for super admins."""
    now = datetime.now(timezone.utc)
    auth_header = request.headers.get("Authorization", "")
    bearer_token = auth_header[7:] if auth_header.startswith("Bearer ") else None
    bearer_user_id = decode_jwt(bearer_token) if bearer_token else None

    session_token = request.cookies.get("session_token")
    session_user_id = None
    session_expires_at = None
    session_valid = False
    if session_token:
        sess = await db.user_sessions.find_one(
            {"session_token": session_token},
            {"_id": 0, "user_id": 1, "expires_at": 1},
        )
        if sess:
            session_user_id = sess.get("user_id")
            session_expires_at = sess.get("expires_at")
            exp_dt = _parse_iso(session_expires_at)
            session_valid = bool(exp_dt and exp_dt > now)

    event_actions = ["login", "logout", "impersonation_start", "impersonation_end"]
    events = await db.audit_logs.find(
        {"action": {"$in": event_actions}},
        {"_id": 0},
    ).sort("created_at", -1).limit(30).to_list(30)

    actor_ids = list({e.get("actor_user_id") for e in events if e.get("actor_user_id")})
    actors = await db.users.find(
        {"user_id": {"$in": actor_ids}},
        {"_id": 0, "user_id": 1, "name": 1, "email": 1, "role": 1},
    ).to_list(len(actor_ids) + 1)
    actor_map = {a["user_id"]: a for a in actors}

    recent_auth_events = []
    for e in events:
        recent_auth_events.append({
            "log_id": e.get("log_id"),
            "created_at": e.get("created_at"),
            "action": e.get("action"),
            "description": e.get("description"),
            "actor_user_id": e.get("actor_user_id"),
            "actor": actor_map.get(e.get("actor_user_id")),
            "clinic_id": e.get("clinic_id"),
            "entity_type": e.get("entity_type"),
            "entity_id": e.get("entity_id"),
            "ip_address": e.get("ip_address"),
        })

    overall = "healthy"
    if (bearer_token and not bearer_user_id) or (session_token and not session_valid):
        overall = "warning"

    return {
        "checked_at": utcnow(),
        "overall_status": overall,
        "token_health": {
            "bearer_present": bool(bearer_token),
            "bearer_valid": bool(bearer_user_id),
            "bearer_user_id": bearer_user_id,
            "cookie_present": bool(session_token),
            "cookie_valid": session_valid,
            "cookie_user_id": session_user_id,
            "cookie_expires_at": session_expires_at,
            "transport_detected": (
                "bearer" if bearer_token else ("cookie" if session_token else "none")
            ),
        },
        "me_snapshot": {
            "user_id": user.get("user_id"),
            "email": user.get("email"),
            "role": user.get("role"),
            "clinic_id": user.get("clinic_id"),
        },
        "recent_auth_events": recent_auth_events,
    }


@router.get("/audit-logs")
async def audit_logs(
    user=Depends(require_role("super_admin")),
    limit: int = 200,
    skip: int = 0,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    actor_user_id: Optional[str] = None,
    target_user_id: Optional[str] = None,
    clinic_id: Optional[str] = None,
    entity_type: Optional[str] = None,
    entity_id: Optional[str] = None,
    action: Optional[str] = None,
    module: Optional[str] = None,
    severity: Optional[str] = None,
    ip_address: Optional[str] = None,
    status: Optional[str] = None,
    q: Optional[str] = None,
    sort_dir: int = -1,
):
    """Advanced filterable audit log query."""
    flt: dict = {}
    if date_from or date_to:
        dr: dict = {}
        if date_from:
            dr["$gte"] = date_from
        if date_to:
            dr["$lte"] = date_to
        flt["created_at"] = dr
    if actor_user_id:
        flt["actor_user_id"] = actor_user_id
    if target_user_id:
        flt["target_user_id"] = target_user_id
    if clinic_id:
        flt["clinic_id"] = clinic_id
    if entity_type:
        flt["entity_type"] = entity_type
    if entity_id:
        flt["entity_id"] = entity_id
    if action:
        flt["action"] = {"$regex": f"^{action}", "$options": "i"}
    if module:
        # module derived from action prefix e.g. clinic_*, user_*, plan_*
        flt["action"] = {"$regex": f"^{module}", "$options": "i"}
    if severity:
        flt["severity"] = severity
    if ip_address:
        flt["ip_address"] = ip_address
    if status:
        flt["status"] = status
    if q:
        import re
        q_safe = re.escape(q)[:200]
        rx = {"$regex": q_safe, "$options": "i"}
        flt.setdefault("$or", []).extend(
            [{"description": rx}, {"action": rx}, {"entity_type": rx}]
        )
    total = await db.audit_logs.count_documents(flt)
    rows = await db.audit_logs.find(flt, {"_id": 0}).sort("created_at", sort_dir).skip(max(skip, 0)).limit(min(limit, 1000)).to_list(min(limit, 1000))
    # Enrich actor name + clinic name in one batch
    actor_ids = list({r.get("actor_user_id") for r in rows if r.get("actor_user_id")})
    clinic_ids = list({r.get("clinic_id") for r in rows if r.get("clinic_id")})
    actors = {}
    if actor_ids:
        async for u in db.users.find(
            {"user_id": {"$in": actor_ids}}, {"_id": 0, "user_id": 1, "name": 1, "email": 1, "role": 1},
        ):
            actors[u["user_id"]] = u
    clinics_map = {}
    if clinic_ids:
        async for c in db.clinics.find(
            {"clinic_id": {"$in": clinic_ids}}, {"_id": 0, "clinic_id": 1, "name": 1, "slug": 1},
        ):
            clinics_map[c["clinic_id"]] = c
    for r in rows:
        r["actor"] = actors.get(r.get("actor_user_id"))
        r["clinic"] = clinics_map.get(r.get("clinic_id"))
    return {"rows": rows, "total": total, "limit": limit, "skip": skip}


@router.get("/audit-logs/{log_id}")
async def audit_log_detail(log_id: str, user=Depends(require_role("super_admin"))):
    r = await db.audit_logs.find_one({"log_id": log_id}, {"_id": 0})
    if not r:
        raise HTTPException(404, "Not found")
    if r.get("actor_user_id"):
        r["actor"] = await db.users.find_one(
            {"user_id": r["actor_user_id"]},
            {"_id": 0, "user_id": 1, "name": 1, "email": 1, "role": 1},
        )
    if r.get("clinic_id"):
        r["clinic"] = await db.clinics.find_one(
            {"clinic_id": r["clinic_id"]},
            {"_id": 0, "clinic_id": 1, "name": 1, "slug": 1},
        )
    return r


@router.get("/audit-logs/meta/filters")
async def audit_log_filters_meta(user=Depends(require_role("super_admin"))):
    """Distinct values to populate filter dropdowns."""
    actions = await db.audit_logs.distinct("action") or []
    entity_types = await db.audit_logs.distinct("entity_type") or []
    modules = sorted({(a or "").split("_")[0] for a in actions if a})
    return {
        "actions": sorted([a for a in actions if a]),
        "entity_types": sorted([e for e in entity_types if e]),
        "modules": modules,
    }

@router.get("/encounters")
async def admin_get_encounters(clinic_id: str, user=Depends(require_permission("platform_encounters.view_by_clinic", "platform_encounters.view_clinical_details"))):
    if not clinic_id:
        raise HTTPException(400, "clinic_id is required")
    rows = await db.encounters.find({"clinic_id": clinic_id}, {"_id": 0}).sort("encounter_datetime", -1).to_list(200)
    for r in rows:
        p = await db.patients.find_one({"patient_id": r["patient_id"]}, {"_id": 0})
        d = await db.doctors.find_one({"doctor_id": r["doctor_id"]}, {"_id": 0})
        r["patient"] = {"name": p["name"]} if p else None
        r["doctor"] = {"name": d["name"]} if d else None
    return rows

# -------------------- PLATFORM INVOICING --------------------
async def _next_platform_invoice_number() -> str:
    n = await db.platform_invoices.count_documents({})
    return f"PINV-{(n+1):05d}"

@router.get("/invoices")
async def list_platform_invoices(clinic_id: Optional[str] = None, user=Depends(require_role("super_admin"))):
    flt = {}
    if clinic_id:
        flt["clinic_id"] = clinic_id
    rows = await db.platform_invoices.find(flt, {"_id": 0}).sort("created_at", -1).to_list(200)
    for r in rows:
        clinic = await db.clinics.find_one({"clinic_id": r["clinic_id"]}, {"_id": 0, "name": 1})
        r["clinic"] = clinic
    return rows

@router.post("/invoices")
async def create_platform_invoice(payload: PlatformInvoiceInput, user=Depends(require_role("super_admin"))):
    subtotal = 0.0
    tax_amount = 0.0
    items = []
    for it in payload.items:
        line_total = float(it.quantity) * float(it.unit_price)
        tax = line_total * (float(it.tax_rate) / 100.0)
        items.append({
            "description": it.description,
            "quantity": it.quantity,
            "unit_price": it.unit_price,
            "tax_rate": it.tax_rate,
            "total": round(line_total + tax, 2),
        })
        subtotal += line_total
        tax_amount += tax
    
    total = subtotal + tax_amount - float(payload.discount or 0)
    inv_id = gen_id("pinv")
    doc = {
        "invoice_id": inv_id,
        "clinic_id": payload.clinic_id,
        "invoice_number": await _next_platform_invoice_number(),
        "items": items,
        "subtotal": round(subtotal, 2),
        "discount": round(float(payload.discount or 0), 2),
        "tax_amount": round(tax_amount, 2),
        "total": round(total, 2),
        "paid_amount": 0,
        "balance_amount": round(total, 2),
        "status": "Pending",
        "invoice_date": utcnow(),
        "due_date": payload.due_date,
        "notes": payload.notes,
        "created_by": user["user_id"],
        "created_at": utcnow(),
        "updated_at": utcnow()
    }
    await db.platform_invoices.insert_one(doc.copy())
    doc.pop("_id", None)
    return doc

@router.patch("/invoices/{invoice_id}")
async def update_platform_invoice(invoice_id: str, payload: dict, user=Depends(require_role("super_admin"))):
    upd = {k: v for k, v in payload.items() if k in ["status", "paid_amount", "notes", "due_date"]}
    if "paid_amount" in upd:
        inv = await db.platform_invoices.find_one({"invoice_id": invoice_id})
        if not inv: 
            raise HTTPException(404, "Not found")
        new_paid = float(upd["paid_amount"])
        new_bal = max(0, inv["total"] - new_paid)
        upd["paid_amount"] = new_paid
        upd["balance_amount"] = new_bal
        if "status" not in upd:
            if new_bal <= 0: 
                upd["status"] = "Paid"
            elif new_paid > 0: 
                upd["status"] = "Partial"
            else: 
                upd["status"] = "Pending"
    upd["updated_at"] = utcnow()
    await db.platform_invoices.update_one({"invoice_id": invoice_id}, {"$set": upd})
    return {"ok": True}



# ---------------- WEBHOOK EVENTS (inspection + replay) ----------------
@router.get("/webhooks/events")
async def list_webhook_events(
    provider: Optional[str] = None,
    status: Optional[str] = None,
    limit: int = 100,
    user=Depends(require_role("super_admin")),
):
    flt = {}
    if provider:
        flt["provider"] = provider
    if status:
        flt["status"] = status
    rows = await db.webhook_events.find(flt, {"_id": 0}).sort("created_at", -1).to_list(min(limit, 300))
    return rows


@router.post("/webhooks/events/{webhook_event_id}/replay")
async def replay_webhook_event_route(webhook_event_id: str, user=Depends(require_role("super_admin"))):
    from integration_engine import replay_webhook_event
    try:
        result = await replay_webhook_event(webhook_event_id)
    except ValueError as e:
        code = 404 if str(e) == "not_found" else 400
        raise HTTPException(code, str(e).replace("_", " "))
    await log_audit(
        actor_user_id=user["user_id"], action="webhook_event_replay",
        entity_type="webhook_event", entity_id=webhook_event_id,
        metadata={"result_status": result.get("status")},
    )
    return result
