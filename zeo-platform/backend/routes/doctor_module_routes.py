"""Doctor Module — Phase 2 of Master Clinic Sprint.

Endpoints (all under /api/clinic/doctors-x to avoid clashing with legacy /clinic/doctors):
  GET    /api/clinic/doctors-x                   — enriched list with filters/search/sort
  GET    /api/clinic/doctors-x/{id}/detail       — full aggregate
  POST   /api/clinic/doctors-x                   — create doctor + user
  PATCH  /api/clinic/doctors-x/{id}              — update full profile (extended fields)
  DELETE /api/clinic/doctors-x/{id}              — soft delete
  POST   /api/clinic/doctors-x/{id}/restore      — restore
  POST   /api/clinic/doctors-x/bulk              — bulk activate/deactivate/soft_delete/restore
  POST   /api/clinic/doctors-x/{id}/avatar       — upload avatar (base64 data URL)

  GET    /api/clinic/doctors-x/{id}/schedule     — list 7-day weekly schedule
  PUT    /api/clinic/doctors-x/{id}/schedule     — replace 7-day weekly schedule

  GET    /api/clinic/doctors-x/{id}/leaves       — list upcoming leaves
  POST   /api/clinic/doctors-x/{id}/leaves       — add leave
  PATCH  /api/clinic/doctors-x/{id}/leaves/{lid} — edit leave
  DELETE /api/clinic/doctors-x/{id}/leaves/{lid} — cancel leave

  GET    /api/clinic/doctors-x/{id}/blocked-slots — list blocked slots
  POST   /api/clinic/doctors-x/{id}/blocked-slots — add blocked slot
  DELETE /api/clinic/doctors-x/{id}/blocked-slots/{bid} — remove
"""
import base64
from pathlib import Path
from uuid import uuid4
from datetime import datetime, timezone, timedelta
from typing import Optional, List, Literal
from fastapi import APIRouter, HTTPException, Depends, Query
from pydantic import BaseModel, EmailStr, Field
from booking_integrity import booking_lock, interval
from blocked_periods import overlapping_blocks
from appointment_policy import is_terminal_appointment
from db import db
from models import gen_id, utcnow
from auth import log_audit, hash_password, get_current_user
from permissions import require_permission

router = APIRouter(prefix="/api/clinic/doctors-x", tags=["doctor-module"])

BACKEND_DIR = Path(__file__).resolve().parents[1]
AVATAR_DIR = BACKEND_DIR / "static" / "doctor_avatars"
AVATAR_DIR.mkdir(parents=True, exist_ok=True)


def _ensure_clinic(user) -> str:
    cid = user.get("clinic_id")
    if not cid:
        raise HTTPException(400, "User must belong to a clinic")
    return cid


def _scope_filter(user) -> dict:
    """Tenant scope: super_admin can pass clinic_id query; everyone else is scoped."""
    if user.get("role") == "super_admin" and user.get("clinic_id"):
        return {"clinic_id": user["clinic_id"]}
    return {"clinic_id": _ensure_clinic(user)}


async def _own_doctor_profile(user: dict) -> dict:
    """Resolve the signed-in doctor's clinic profile without accepting a target ID."""
    if user.get("role") != "doctor":
        raise HTTPException(403, "Doctor self-service is available only to doctors")
    profile = await db.doctors.find_one(
        {"user_id": user["user_id"], "clinic_id": _ensure_clinic(user),
         "status": {"$ne": "deleted"}}, {"_id": 0},
    )
    if not profile:
        raise HTTPException(404, "Doctor profile not found")
    return profile


# -------------------- INPUT MODELS --------------------
class DoctorCreateInput(BaseModel):
    salutation: str = "Dr."
    name: str
    email: EmailStr
    phone: Optional[str] = None
    password: Optional[str] = None
    gender: Optional[str] = None
    date_of_birth: Optional[str] = None
    specialization: Optional[str] = None
    sub_specialization: Optional[str] = None
    qualification: Optional[str] = None
    registration_number: Optional[str] = None
    registration_council: Optional[str] = None
    department: Optional[str] = None
    designation: Optional[str] = None
    years_of_experience: Optional[int] = None
    bio: Optional[str] = None
    languages: Optional[List[str]] = None
    consultation_fee: float = 0
    followup_fee: Optional[float] = None
    default_consultation_duration: int = 15
    online_booking_enabled: bool = True
    public_directory_enabled: bool = False
    calendar_sync_enabled: bool = False
    internal_notes: Optional[str] = None


class DoctorUpdateInput(BaseModel):
    salutation: Optional[str] = None
    name: Optional[str] = None
    email: Optional[EmailStr] = None
    phone: Optional[str] = None
    gender: Optional[str] = None
    date_of_birth: Optional[str] = None
    specialization: Optional[str] = None
    sub_specialization: Optional[str] = None
    qualification: Optional[str] = None
    registration_number: Optional[str] = None
    registration_council: Optional[str] = None
    department: Optional[str] = None
    designation: Optional[str] = None
    years_of_experience: Optional[int] = None
    bio: Optional[str] = None
    languages: Optional[List[str]] = None
    consultation_fee: Optional[float] = None
    followup_fee: Optional[float] = None
    default_consultation_duration: Optional[int] = None
    online_booking_enabled: Optional[bool] = None
    public_directory_enabled: Optional[bool] = None
    calendar_sync_enabled: Optional[bool] = None
    internal_notes: Optional[str] = None
    status: Optional[str] = None


class SchedulePeriodInput(BaseModel):
    start_time: str
    end_time: str


class ScheduleDayInput(BaseModel):
    day_of_week: int  # 0=Mon..6=Sun
    is_working_day: bool = True
    start_time: Optional[str] = None
    end_time: Optional[str] = None
    break_start_time: Optional[str] = None
    break_end_time: Optional[str] = None
    default_slot_duration: Optional[int] = None
    max_appointments_per_day: Optional[int] = None
    max_appointments_per_slot: int = 1
    buffer_minutes: Optional[int] = None
    travel_buffer_minutes: Optional[int] = None
    online_booking_enabled: bool = True
    periods: Optional[List[SchedulePeriodInput]] = None


class LeaveInput(BaseModel):
    leave_date: str  # ISO date YYYY-MM-DD
    is_full_day: bool = True
    start_time: Optional[str] = None
    end_time: Optional[str] = None
    reason: str
    leave_type: str = "personal"


class BlockedSlotInput(BaseModel):
    start_datetime: str  # ISO
    end_datetime: str
    reason: str = Field(default="", max_length=1000)
    event_type: Literal["surgery", "meeting", "leave", "emergency", "other"] = "other"
    keep_existing: bool = False
    acknowledged_appointment_ids: List[str] = Field(default_factory=list)


class BlockCancellationInput(BlockedSlotInput):
    appointment_id: str


class AvatarInput(BaseModel):
    data_url: str  # data:image/png;base64,...


class BulkDoctorInput(BaseModel):
    doctor_ids: List[str]
    action: str  # activate | deactivate | soft_delete | restore
    reason: str = "Bulk doctor action"


# -------------------- LIST + FILTERS --------------------
@router.get("")
async def list_doctors(
    user=Depends(require_permission("doctors.view")),
    q: Optional[str] = None,
    status_filter: Optional[str] = None,
    specialization: Optional[str] = None,
    qualification: Optional[str] = None,
    online_booking: Optional[str] = None,  # "true" or "false"
    include_deleted: bool = False,
    sort_by: str = "name",
    sort_dir: int = 1,
    limit: int = 500,
):
    flt = _scope_filter(user)
    if not include_deleted:
        flt["status"] = {"$ne": "deleted"}
    if status_filter:
        flt["status"] = status_filter
    if specialization:
        flt["specialization"] = {"$regex": f"^{specialization}", "$options": "i"}
    if qualification:
        flt["qualification"] = {"$regex": qualification, "$options": "i"}
    if online_booking in ("true", "false"):
        flt["online_booking_enabled"] = online_booking == "true"
    if q:
        rx = {"$regex": q.strip(), "$options": "i"}
        flt["$or"] = [
            {"name": rx}, {"email": rx}, {"phone": rx},
            {"specialization": rx}, {"qualification": rx},
            {"registration_number": rx},
        ]
    allowed_sort = {"name", "specialization", "consultation_fee", "created_at", "status"}
    sf = sort_by if sort_by in allowed_sort else "name"
    rows = await db.doctors.find(flt, {"_id": 0}).sort(sf, sort_dir).limit(limit).to_list(limit)
    now = datetime.now(timezone.utc)
    today_iso = now.date().isoformat()
    today_start = today_iso + "T00:00:00+00:00"
    today_end = today_iso + "T23:59:59+00:00"
    out = []
    for d in rows:
        d["appointments_today"] = await db.appointments.count_documents(
            {"doctor_id": d["doctor_id"], "appointment_datetime": {"$gte": today_start, "$lte": today_end}})
        d["upcoming_appointments"] = await db.appointments.count_documents(
            {"doctor_id": d["doctor_id"], "appointment_datetime": {"$gte": now.isoformat()},
             "status": {"$nin": ["cancelled", "no_show"]}})
        # Availability today: do we have a schedule entry for the weekday?
        wd = now.weekday()
        sched = await db.doctor_schedules.find_one(
            {"doctor_id": d["doctor_id"], "day_of_week": wd}, {"_id": 0})
        d["available_today"] = bool(sched and sched.get("is_working_day"))
        out.append(d)
    return out


# -------------------- DETAIL --------------------
@router.get("/{doctor_id}/detail")
async def doctor_detail(doctor_id: str, user=Depends(require_permission("doctors.view_details"))):
    flt = _scope_filter(user)
    doc = await db.doctors.find_one({**flt, "doctor_id": doctor_id}, {"_id": 0})
    if not doc:
        raise HTTPException(404, "Doctor not found")
    schedule = await db.doctor_schedules.find(
        {"doctor_id": doctor_id}, {"_id": 0}).sort("day_of_week", 1).to_list(7)
    leaves = await db.doctor_leaves.find(
        {"doctor_id": doctor_id, "status": {"$ne": "cancelled"}},
        {"_id": 0}).sort("leave_date", 1).limit(50).to_list(50)
    blocked = await db.doctor_blocked_slots.find(
        {"doctor_id": doctor_id}, {"_id": 0}).sort("start_datetime", 1).limit(50).to_list(50)
    services = await db.services.find(
        {"clinic_id": doc["clinic_id"], "status": {"$ne": "deleted"}},
        {"_id": 0, "service_id": 1, "name": 1, "duration_minutes": 1, "price": 1}).to_list(200)
    # Appointment stats
    now = datetime.now(timezone.utc).isoformat()
    appt_total = await db.appointments.count_documents({"doctor_id": doctor_id})
    appt_upcoming = await db.appointments.count_documents(
        {"doctor_id": doctor_id, "appointment_datetime": {"$gte": now},
         "status": {"$nin": ["cancelled", "no_show"]}})
    appt_completed = await db.appointments.count_documents(
        {"doctor_id": doctor_id, "status": "completed"})
    appt_cancelled = await db.appointments.count_documents(
        {"doctor_id": doctor_id, "status": "cancelled"})
    appt_no_show = await db.appointments.count_documents(
        {"doctor_id": doctor_id, "status": "no_show"})
    encounters_active = await db.encounters.count_documents(
        {"doctor_id": doctor_id, "status": "active"})
    followups_pending = await db.followups.count_documents(
        {"doctor_id": doctor_id, "status": {"$in": ["Pending", "pending", "contacted"]}})
    # Revenue (gated, but always compute — frontend handles display)
    revenue_total = 0.0
    async for r in db.invoices.aggregate([
        {"$match": {"doctor_id": doctor_id}},
        {"$group": {"_id": None, "total": {"$sum": "$paid_amount"}}},
    ]):
        revenue_total = r.get("total", 0) or 0
    # Activity
    activity = await db.audit_logs.find(
        {"entity_type": "doctor", "entity_id": doctor_id}, {"_id": 0},
    ).sort("created_at", -1).limit(20).to_list(20)
    return {
        **doc,
        "schedule": schedule,
        "leaves": leaves,
        "blocked_slots": blocked,
        "all_services": services,
        "appointment_stats": {
            "total": appt_total, "upcoming": appt_upcoming,
            "completed": appt_completed, "cancelled": appt_cancelled,
            "no_show": appt_no_show,
        },
        "encounters_active": encounters_active,
        "followups_pending": followups_pending,
        "revenue_total": round(revenue_total, 2),
        "activity": activity,
    }


# -------------------- CREATE --------------------
@router.post("")
async def create_doctor(payload: DoctorCreateInput,
                        user=Depends(require_permission("doctors.create"))):
    cid = _ensure_clinic(user)
    if await db.users.find_one({"email": payload.email.lower()}):
        raise HTTPException(400, "Email already in use")
    import secrets
    pw = payload.password or ("Mg" + secrets.token_urlsafe(12) + "!")
    user_id = gen_id("user")
    user_doc = {
        "user_id": user_id,
        "name": payload.name,
        "email": payload.email.lower(),
        "phone": payload.phone,
        "role": "doctor",
        "clinic_id": cid,
        "status": "active",
        "password_hash": hash_password(pw),
        "must_change_password": True,
        "created_at": utcnow(),
    }
    doctor_id = gen_id("doc")
    doc = {
        "doctor_id": doctor_id, "user_id": user_id, "clinic_id": cid,
        "salutation": payload.salutation,
        "name": payload.name, "email": payload.email.lower(), "phone": payload.phone,
        "gender": payload.gender, "date_of_birth": payload.date_of_birth,
        "specialization": payload.specialization, "sub_specialization": payload.sub_specialization,
        "qualification": payload.qualification, "registration_number": payload.registration_number,
        "registration_council": payload.registration_council,
        "department": payload.department, "designation": payload.designation,
        "years_of_experience": payload.years_of_experience, "bio": payload.bio,
        "languages": payload.languages or [],
        "consultation_fee": payload.consultation_fee,
        "followup_fee": payload.followup_fee,
        "default_consultation_duration": payload.default_consultation_duration,
        "online_booking_enabled": payload.online_booking_enabled,
        "public_directory_enabled": payload.public_directory_enabled,
        "calendar_sync_enabled": payload.calendar_sync_enabled,
        "internal_notes": payload.internal_notes,
        "profile_image_path": None,
        "services": [],
        "status": "active",
        "created_at": utcnow(),
        "updated_at": utcnow(),
        "created_by": user["user_id"],
    }
    # Production Mongo may run without replica-set transactions. Compensate
    # every write so a failed doctor creation cannot leave an orphan login or
    # role assignment while the UI reports that the doctor was not added.
    try:
        await db.users.insert_one(user_doc.copy())
        from permissions import ensure_default_role_assignment
        await ensure_default_role_assignment(user_id, "doctor", cid, user["user_id"])
        await db.doctors.insert_one(doc.copy())
    except Exception:
        await db.doctors.delete_many({"doctor_id": doctor_id, "clinic_id": cid})
        await db.user_roles.delete_many({"user_id": user_id, "clinic_id": cid})
        await db.users.delete_many({"user_id": user_id, "clinic_id": cid})
        raise
    await log_audit(
        actor_user_id=user["user_id"], action="doctor_create",
        clinic_id=cid, entity_type="doctor", entity_id=doctor_id,
        description=f"Created doctor {payload.name}",
        metadata={"user_id": user_id, "temp_password_generated": not payload.password},
    )
    return {**doc, "temp_password": pw if not payload.password else None}


# -------------------- UPDATE --------------------
@router.patch("/{doctor_id}")
async def update_doctor(doctor_id: str, payload: DoctorUpdateInput,
                        user=Depends(require_permission("doctors.edit"))):
    flt = _scope_filter(user)
    existing = await db.doctors.find_one({**flt, "doctor_id": doctor_id}, {"_id": 0})
    if not existing:
        raise HTTPException(404, "Doctor not found")
    updates = payload.model_dump(exclude_unset=True)
    if not updates:
        return {"ok": True, "no_changes": True}
    if "email" in updates and updates["email"] and updates["email"] != existing.get("email"):
        if await db.users.find_one({"email": updates["email"].lower(),
                                      "user_id": {"$ne": existing["user_id"]}}):
            raise HTTPException(400, "Email already in use")
        updates["email"] = updates["email"].lower()
        await db.users.update_one(
            {"user_id": existing["user_id"]},
            {"$set": {"email": updates["email"]}},
        )
    old_values = {k: existing.get(k) for k in updates}
    updates["updated_at"] = utcnow()
    updates["updated_by"] = user["user_id"]
    await db.doctors.update_one({"doctor_id": doctor_id}, {"$set": updates})
    if "name" in updates or "phone" in updates:
        u_upd = {k: v for k, v in updates.items() if k in ("name", "phone")}
        await db.users.update_one({"user_id": existing["user_id"]}, {"$set": u_upd})
    await log_audit(
        actor_user_id=user["user_id"], action="doctor_update",
        clinic_id=existing["clinic_id"], entity_type="doctor", entity_id=doctor_id,
        description=f"Updated doctor {existing.get('name')}",
        metadata={"old_values": old_values,
                  "new_values": {k: v for k, v in updates.items() if k not in ("updated_at", "updated_by")}},
    )
    return {"ok": True}


# -------------------- SOFT DELETE + RESTORE --------------------
@router.delete("/{doctor_id}")
async def soft_delete_doctor(doctor_id: str,
                              user=Depends(require_permission("doctors.delete"))):
    flt = _scope_filter(user)
    existing = await db.doctors.find_one({**flt, "doctor_id": doctor_id}, {"_id": 0})
    if not existing:
        raise HTTPException(404, "Doctor not found")
    if existing.get("status") == "deleted":
        raise HTTPException(400, "Doctor already deleted")
    prev = existing.get("status")
    await db.doctors.update_one(
        {"doctor_id": doctor_id},
        {"$set": {"status": "deleted", "deleted_at": utcnow(),
                  "previous_status": prev, "updated_at": utcnow()}},
    )
    await log_audit(
        actor_user_id=user["user_id"], action="doctor_soft_delete",
        clinic_id=existing["clinic_id"], entity_type="doctor", entity_id=doctor_id,
        description=f"Soft-deleted doctor {existing.get('name')}",
        metadata={"previous_status": prev},
    )
    return {"ok": True}


@router.post("/{doctor_id}/restore")
async def restore_doctor(doctor_id: str,
                          user=Depends(require_permission("doctors.restore"))):
    flt = _scope_filter(user)
    existing = await db.doctors.find_one({**flt, "doctor_id": doctor_id}, {"_id": 0})
    if not existing:
        raise HTTPException(404, "Doctor not found")
    if existing.get("status") != "deleted":
        raise HTTPException(400, "Doctor is not deleted")
    restore_to = existing.get("previous_status") or "active"
    await db.doctors.update_one(
        {"doctor_id": doctor_id},
        {"$set": {"status": restore_to, "deleted_at": None, "updated_at": utcnow()}},
    )
    await log_audit(
        actor_user_id=user["user_id"], action="doctor_restore",
        clinic_id=existing["clinic_id"], entity_type="doctor", entity_id=doctor_id,
        description=f"Restored doctor {existing.get('name')} to {restore_to}",
    )
    return {"ok": True, "status": restore_to}


# -------------------- BULK --------------------
@router.post("/bulk")
async def bulk_doctor_action(payload: BulkDoctorInput,
                              user=Depends(require_permission("doctors.bulk_actions"))):
    if payload.action not in ("activate", "deactivate", "soft_delete", "restore"):
        raise HTTPException(400, "Invalid action")
    if not payload.doctor_ids or len(payload.doctor_ids) > 200:
        raise HTTPException(400, "Invalid doctor_ids count")
    flt = _scope_filter(user)
    results: dict = {"ok": [], "failed": []}
    for did in payload.doctor_ids:
        try:
            d = await db.doctors.find_one({**flt, "doctor_id": did}, {"_id": 0})
            if not d:
                results["failed"].append({"doctor_id": did, "error": "not_found"})
                continue
            if payload.action == "soft_delete":
                if d.get("status") == "deleted":
                    results["failed"].append({"doctor_id": did, "error": "already_deleted"})
                    continue
                await db.doctors.update_one(
                    {"doctor_id": did},
                    {"$set": {"status": "deleted", "deleted_at": utcnow(),
                              "previous_status": d.get("status"), "updated_at": utcnow()}},
                )
            elif payload.action == "restore":
                if d.get("status") != "deleted":
                    results["failed"].append({"doctor_id": did, "error": "not_deleted"})
                    continue
                await db.doctors.update_one(
                    {"doctor_id": did},
                    {"$set": {"status": d.get("previous_status") or "active",
                              "deleted_at": None, "updated_at": utcnow()}},
                )
            elif payload.action == "activate":
                await db.doctors.update_one(
                    {"doctor_id": did}, {"$set": {"status": "active", "updated_at": utcnow()}})
            elif payload.action == "deactivate":
                await db.doctors.update_one(
                    {"doctor_id": did}, {"$set": {"status": "inactive", "updated_at": utcnow()}})
            await log_audit(
                actor_user_id=user["user_id"], action=f"doctor_bulk_{payload.action}",
                clinic_id=d["clinic_id"], entity_type="doctor", entity_id=did,
                description=f"Bulk {payload.action}: {d.get('name')}",
                metadata={"bulk": True, "reason": payload.reason},
            )
            results["ok"].append(did)
        except Exception as e:  # noqa: BLE001
            results["failed"].append({"doctor_id": did, "error": str(e)})
    return results


# -------------------- AVATAR UPLOAD --------------------
@router.post("/{doctor_id}/avatar")
async def upload_avatar(doctor_id: str, payload: AvatarInput,
                         user=Depends(require_permission("doctors.upload_image"))):
    flt = _scope_filter(user)
    doc = await db.doctors.find_one({**flt, "doctor_id": doctor_id}, {"_id": 0})
    if not doc:
        raise HTTPException(404, "Doctor not found")
    if not payload.data_url.startswith("data:image/"):
        raise HTTPException(400, "Invalid image data URL")
    try:
        header, b64 = payload.data_url.split(",", 1)
        ext = "png"
        if "image/jpeg" in header or "image/jpg" in header:
            ext = "jpg"
        elif "image/webp" in header:
            ext = "webp"
        data = base64.b64decode(b64, validate=True)
    except Exception:
        raise HTTPException(400, "Invalid base64 image")
    if len(data) > 3 * 1024 * 1024:
        raise HTTPException(400, "Image too large (max 3MB)")
    fname = f"{doctor_id}.{ext}"
    path = AVATAR_DIR / fname
    with open(path, "wb") as f:
        f.write(data)
    rel = f"/static/doctor_avatars/{fname}"
    await db.doctors.update_one(
        {"doctor_id": doctor_id},
        {"$set": {"profile_image_path": rel, "updated_at": utcnow()}},
    )
    await log_audit(
        actor_user_id=user["user_id"], action="doctor_avatar_upload",
        clinic_id=doc["clinic_id"], entity_type="doctor", entity_id=doctor_id,
        description=f"Avatar updated for {doc.get('name')}",
    )
    return {"ok": True, "profile_image_path": rel}


@router.delete("/{doctor_id}/avatar")
async def remove_avatar(doctor_id: str,
                         user=Depends(require_permission("doctors.upload_image"))):
    flt = _scope_filter(user)
    doc = await db.doctors.find_one({**flt, "doctor_id": doctor_id}, {"_id": 0})
    if not doc:
        raise HTTPException(404, "Doctor not found")
    p = doc.get("profile_image_path")
    if p:
        try:
            (BACKEND_DIR / p.lstrip("/")).unlink()
        except Exception:
            pass
    await db.doctors.update_one(
        {"doctor_id": doctor_id},
        {"$set": {"profile_image_path": None, "updated_at": utcnow()}},
    )
    await log_audit(
        actor_user_id=user["user_id"], action="doctor_avatar_remove",
        clinic_id=doc["clinic_id"], entity_type="doctor", entity_id=doctor_id,
    )
    return {"ok": True}


# -------------------- iCAL CALENDAR SUBSCRIPTION --------------------
async def _authorize_doctor_self_or_staff(doctor_id: str, user) -> dict:
    """A doctor may manage their own calendar token; clinic staff with
    doctors.view can manage any doctor's on their behalf."""
    from permissions import get_effective_permissions
    doc = await db.doctors.find_one({"doctor_id": doctor_id}, {"_id": 0})
    if not doc:
        raise HTTPException(404, "Doctor not found")
    is_self = user.get("role") == "doctor" and doc.get("user_id") == user.get("user_id")
    if not is_self:
        eff = await get_effective_permissions(user)
        if "doctors.view" not in eff or doc.get("clinic_id") != user.get("clinic_id"):
            raise HTTPException(403, "Forbidden")
    return doc


@router.get("/{doctor_id}/ical-token")
async def get_ical_subscription(doctor_id: str, user=Depends(get_current_user)):
    doc = await _authorize_doctor_self_or_staff(doctor_id, user)
    token = doc.get("ical_token")
    if not token:
        token = uuid4().hex
        await db.doctors.update_one({"doctor_id": doctor_id}, {"$set": {"ical_token": token, "updated_at": utcnow()}})
    return {"ical_token": token, "feed_path": f"/api/public/calendar/{doctor_id}/{token}.ics"}


@router.post("/{doctor_id}/ical-token/regenerate")
async def regenerate_ical_subscription(doctor_id: str, user=Depends(get_current_user)):
    doc = await _authorize_doctor_self_or_staff(doctor_id, user)
    token = uuid4().hex
    await db.doctors.update_one({"doctor_id": doctor_id}, {"$set": {"ical_token": token, "updated_at": utcnow()}})
    await log_audit(
        actor_user_id=user["user_id"], action="doctor_ical_token_regenerate",
        clinic_id=doc["clinic_id"], entity_type="doctor", entity_id=doctor_id,
    )
    return {"ical_token": token, "feed_path": f"/api/public/calendar/{doctor_id}/{token}.ics"}


# -------------------- DOCTOR SELF-SERVICE AVAILABILITY --------------------
@router.get("/me/availability")
async def my_availability(user=Depends(get_current_user)):
    profile = await _own_doctor_profile(user)
    doctor_id, clinic_id = profile["doctor_id"], profile["clinic_id"]
    schedule = await db.doctor_schedules.find(
        {"doctor_id": doctor_id, "clinic_id": clinic_id}, {"_id": 0}
    ).sort("day_of_week", 1).to_list(7)
    leaves = await db.doctor_leaves.find(
        {"doctor_id": doctor_id, "clinic_id": clinic_id}, {"_id": 0}
    ).sort("leave_date", -1).to_list(200)
    blocked = await db.doctor_blocked_slots.find(
        {"doctor_id": doctor_id, "clinic_id": clinic_id}, {"_id": 0}
    ).sort("start_datetime", -1).to_list(200)
    clinic = await db.clinics.find_one(
        {"clinic_id": clinic_id}, {"_id": 0, "timezone": 1}
    ) or {}
    return {"doctor_id": doctor_id, "doctor_name": profile.get("name"),
            "timezone": clinic.get("timezone") or "Asia/Kolkata",
            "schedule": schedule, "leaves": leaves, "blocked_slots": blocked}


@router.put("/me/schedule")
async def set_my_schedule(payload: List[ScheduleDayInput], user=Depends(get_current_user)):
    profile = await _own_doctor_profile(user)
    return await set_schedule(profile["doctor_id"], payload, user)


@router.post("/me/leaves")
async def add_my_leave(payload: LeaveInput, user=Depends(get_current_user)):
    profile = await _own_doctor_profile(user)
    return await add_leave(profile["doctor_id"], payload, user)


@router.patch("/me/leaves/{leave_id}")
async def update_my_leave(leave_id: str, payload: dict, user=Depends(get_current_user)):
    profile = await _own_doctor_profile(user)
    return await update_leave(profile["doctor_id"], leave_id, payload, user)


@router.delete("/me/leaves/{leave_id}")
async def delete_my_leave(leave_id: str, user=Depends(get_current_user)):
    profile = await _own_doctor_profile(user)
    return await cancel_leave(profile["doctor_id"], leave_id, user)


@router.post("/me/blocked-slots")
async def add_my_blocked_slot(payload: BlockedSlotInput, user=Depends(get_current_user)):
    profile = await _own_doctor_profile(user)
    return await add_blocked_slot(profile["doctor_id"], payload, user)


@router.post("/me/blocked-slots/preview")
async def preview_my_block(payload: BlockedSlotInput, user=Depends(get_current_user)):
    profile = await _own_doctor_profile(user)
    return await preview_block(profile["doctor_id"], payload, user)


@router.post("/me/blocked-slots/cancel-appointment")
async def cancel_my_block_appointment(payload: BlockCancellationInput, user=Depends(get_current_user)):
    profile = await _own_doctor_profile(user)
    async with booking_lock(db, f"doctor:{profile['doctor_id']}"):
        _, _, _, affected = await _block_review(profile["doctor_id"], payload, user)
        target = next((row for row in affected if row["appointment_id"] == payload.appointment_id), None)
        if not target or str(target["status"]).lower() not in {"scheduled", "confirmed"}:
            raise HTTPException(409, "Only an unattended appointment affected by this block can be cancelled here")
        from routes.appointments_module_routes import cancel, StatusActionInput
        return await cancel(payload.appointment_id, StatusActionInput(reason=payload.reason or f"Doctor unavailable: {payload.event_type}"), user)


@router.delete("/me/blocked-slots/{block_id}")
async def delete_my_blocked_slot(block_id: str, user=Depends(get_current_user)):
    profile = await _own_doctor_profile(user)
    return await remove_blocked_slot(profile["doctor_id"], block_id, user)


# -------------------- SCHEDULE --------------------
@router.get("/{doctor_id}/schedule")
async def get_schedule(doctor_id: str,
                        user=Depends(require_permission("doctor_schedules.view"))):
    flt = _scope_filter(user)
    if not await db.doctors.find_one({**flt, "doctor_id": doctor_id}, {"_id": 0}):
        raise HTTPException(404, "Doctor not found")
    rows = await db.doctor_schedules.find(
        {"doctor_id": doctor_id, "clinic_id": flt["clinic_id"]}, {"_id": 0}).sort("day_of_week", 1).to_list(7)
    return rows


@router.put("/{doctor_id}/schedule")
async def set_schedule(doctor_id: str, payload: List[ScheduleDayInput],
                        user=Depends(require_permission("doctors.manage_schedule"))):
    flt = _scope_filter(user)
    doc = await db.doctors.find_one({**flt, "doctor_id": doctor_id}, {"_id": 0})
    if not doc:
        raise HTTPException(404, "Doctor not found")
    if not payload:
        raise HTTPException(400, "Empty schedule")
    seen_days = set()
    for day in payload:
        if day.day_of_week in seen_days:
            raise HTTPException(400, f"Duplicate day_of_week={day.day_of_week}")
        if not (0 <= day.day_of_week <= 6):
            raise HTTPException(400, "day_of_week must be 0-6")
        seen_days.add(day.day_of_week)
        periods = [p.model_dump() for p in (day.periods or [])]
        if day.is_working_day and not periods:
            if not day.start_time or not day.end_time:
                raise HTTPException(400, f"Working day {day.day_of_week} needs at least one period")
            periods = [{"start_time": day.start_time, "end_time": day.end_time}]
        periods.sort(key=lambda p: p["start_time"])
        for index, period in enumerate(periods):
            if period["start_time"] >= period["end_time"]:
                raise HTTPException(400, f"Day {day.day_of_week} period start must be before end")
            if index and periods[index - 1]["end_time"] > period["start_time"]:
                raise HTTPException(400, f"Day {day.day_of_week} periods cannot overlap")
        if (day.buffer_minutes or 0) < 0 or (day.travel_buffer_minutes or 0) < 0:
            raise HTTPException(400, "Buffer minutes cannot be negative")
        if bool(day.break_start_time) != bool(day.break_end_time):
            raise HTTPException(400, f"Working day {day.day_of_week} needs both break times")
        if day.break_start_time and not (day.start_time and day.end_time and day.start_time < day.break_start_time < day.break_end_time < day.end_time):
            raise HTTPException(400, f"Working day {day.day_of_week} break must be inside working hours")
    await db.doctor_schedules.delete_many({"doctor_id": doctor_id, "clinic_id": doc["clinic_id"]})
    docs = []
    for day in payload:
        payload_doc = day.model_dump()
        periods = payload_doc.get("periods") or ([] if not day.is_working_day else [{
            "start_time": day.start_time, "end_time": day.end_time,
        }])
        payload_doc["periods"] = periods
        if periods:
            payload_doc["start_time"] = periods[0]["start_time"]
            payload_doc["end_time"] = periods[-1]["end_time"]
        d = {
            "schedule_id": gen_id("sch"),
            "doctor_id": doctor_id, "clinic_id": doc["clinic_id"],
            **payload_doc,
            "created_at": utcnow(), "updated_at": utcnow(),
        }
        docs.append(d)
    if docs:
        await db.doctor_schedules.insert_many(docs)
    await log_audit(
        actor_user_id=user["user_id"], action="doctor_schedule_update",
        clinic_id=doc["clinic_id"], entity_type="doctor_schedule", entity_id=doctor_id,
        description=f"Updated weekly schedule for {doc.get('name')}",
        metadata={"days": [d["day_of_week"] for d in docs]},
    )
    return {"ok": True, "days": len(docs)}


# -------------------- LEAVES --------------------
@router.get("/{doctor_id}/leaves")
async def list_leaves(doctor_id: str,
                       user=Depends(require_permission("doctor_leaves.view"))):
    flt = _scope_filter(user)
    if not await db.doctors.find_one({**flt, "doctor_id": doctor_id}, {"_id": 0}):
        raise HTTPException(404, "Doctor not found")
    rows = await db.doctor_leaves.find(
        {"doctor_id": doctor_id, "clinic_id": flt["clinic_id"]}, {"_id": 0}).sort("leave_date", -1).to_list(200)
    return rows


@router.post("/{doctor_id}/leaves")
async def add_leave(doctor_id: str, payload: LeaveInput,
                     user=Depends(require_permission("doctor_leaves.create"))):
    flt = _scope_filter(user)
    doc = await db.doctors.find_one({**flt, "doctor_id": doctor_id}, {"_id": 0})
    if not doc:
        raise HTTPException(404, "Doctor not found")
    if not payload.is_full_day and (not payload.start_time or not payload.end_time):
        raise HTTPException(400, "Partial-day leave requires start_time and end_time")
    if not payload.is_full_day and payload.start_time >= payload.end_time:
        raise HTTPException(400, "Partial-day leave start must be before end")
    lid = gen_id("leave")
    lv = {
        "leave_id": lid, "doctor_id": doctor_id, "clinic_id": doc["clinic_id"],
        **payload.model_dump(),
        "status": "active",
        "created_by": user["user_id"],
        "created_at": utcnow(), "updated_at": utcnow(),
    }
    await db.doctor_leaves.insert_one(lv.copy())
    await log_audit(
        actor_user_id=user["user_id"], action="doctor_leave_create",
        clinic_id=doc["clinic_id"], entity_type="doctor_leave", entity_id=lid,
        description=f"Leave added for {doc.get('name')} on {payload.leave_date}",
        metadata={"doctor_id": doctor_id, **payload.model_dump()},
    )
    return lv


@router.patch("/{doctor_id}/leaves/{leave_id}")
async def update_leave(doctor_id: str, leave_id: str, payload: dict,
                        user=Depends(require_permission("doctor_leaves.edit"))):
    flt = _scope_filter(user)
    doc = await db.doctors.find_one({**flt, "doctor_id": doctor_id}, {"_id": 0})
    if not doc:
        raise HTTPException(404, "Doctor not found")
    allowed = {"leave_date", "is_full_day", "start_time", "end_time", "reason", "leave_type"}
    upd = {k: v for k, v in payload.items() if k in allowed}
    if not upd:
        raise HTTPException(400, "Nothing to update")
    upd["updated_at"] = utcnow()
    r = await db.doctor_leaves.update_one(
        {"leave_id": leave_id, "doctor_id": doctor_id, "clinic_id": doc["clinic_id"]}, {"$set": upd})
    if r.matched_count == 0:
        raise HTTPException(404, "Leave not found")
    await log_audit(
        actor_user_id=user["user_id"], action="doctor_leave_update",
        clinic_id=doc["clinic_id"], entity_type="doctor_leave", entity_id=leave_id,
        description=f"Leave updated for {doc.get('name')}",
        metadata={"new_values": upd},
    )
    return {"ok": True}


@router.delete("/{doctor_id}/leaves/{leave_id}")
async def cancel_leave(doctor_id: str, leave_id: str,
                        user=Depends(require_permission("doctor_leaves.delete"))):
    flt = _scope_filter(user)
    doc = await db.doctors.find_one({**flt, "doctor_id": doctor_id}, {"_id": 0})
    if not doc:
        raise HTTPException(404, "Doctor not found")
    r = await db.doctor_leaves.delete_one({"leave_id": leave_id, "doctor_id": doctor_id, "clinic_id": doc["clinic_id"]})
    if r.deleted_count == 0:
        raise HTTPException(404, "Leave not found")
    await log_audit(
        actor_user_id=user["user_id"], action="doctor_leave_delete",
        clinic_id=doc["clinic_id"], entity_type="doctor_leave", entity_id=leave_id,
        description=f"Leave cancelled for {doc.get('name')}",
    )
    return {"ok": True}


# -------------------- BLOCKED SLOTS --------------------
@router.get("/{doctor_id}/blocked-slots")
async def list_blocked_slots(doctor_id: str,
                              user=Depends(require_permission("doctors.manage_blocked_slots"))):
    flt = _scope_filter(user)
    if not await db.doctors.find_one({**flt, "doctor_id": doctor_id}, {"_id": 0}):
        raise HTTPException(404, "Doctor not found")
    rows = await db.doctor_blocked_slots.find(
        {"doctor_id": doctor_id, "clinic_id": flt["clinic_id"]}, {"_id": 0}).sort("start_datetime", -1).to_list(200)
    return rows


def _block_times(payload):
    try:
        start = datetime.fromisoformat(payload.start_datetime.replace("Z", "+00:00"))
        end = datetime.fromisoformat(payload.end_datetime.replace("Z", "+00:00"))
        if start.tzinfo is None or end.tzinfo is None or start >= end or end <= datetime.now(timezone.utc):
            raise ValueError
        return start.astimezone(timezone.utc), end.astimezone(timezone.utc)
    except ValueError:
        raise HTTPException(400, "Choose timezone-aware start and end times, with end after start and in the future")


async def _block_review(doctor_id, payload, user):
    doc = await db.doctors.find_one({**_scope_filter(user), "doctor_id": doctor_id}, {"_id": 0})
    if not doc:
        raise HTTPException(404, "Doctor not found")
    start, end = _block_times(payload)
    blocks = await overlapping_blocks(db, doc["clinic_id"], doctor_id, start, end)
    if blocks:
        raise HTTPException(409, "This period overlaps an existing block. Remove or adjust that block first.")
    rows = await db.appointments.find({"clinic_id": doc["clinic_id"], "doctor_id": doctor_id}, {"_id": 0}).to_list(None)
    affected = []
    for row in rows:
        if is_terminal_appointment(row.get("status")):
            continue
        a, b = interval(row)
        if start < b and a < end:
            patient = await db.patients.find_one({"clinic_id": doc["clinic_id"], "patient_id": row["patient_id"]}, {"_id": 0, "name": 1})
            affected.append({key: row.get(key) for key in ("appointment_id", "clinic_id", "doctor_id", "service_id", "appointment_datetime", "duration_minutes", "status")})
            affected[-1]["patient_name"] = (patient or {}).get("name", "Patient")
    affected.sort(key=lambda row: interval(row)[0])
    return doc, start, end, affected


@router.post("/{doctor_id}/blocked-slots/preview")
async def preview_block(doctor_id: str, payload: BlockedSlotInput,
                        user=Depends(require_permission("doctors.manage_blocked_slots"))):
    _, start, end, affected = await _block_review(doctor_id, payload, user)
    return {"start_datetime": start.isoformat(), "end_datetime": end.isoformat(), "appointments": affected}


@router.post("/{doctor_id}/blocked-slots")
async def add_blocked_slot(doctor_id: str, payload: BlockedSlotInput,
                            user=Depends(require_permission("doctors.manage_blocked_slots"))):
    async with booking_lock(db, f"doctor:{doctor_id}"):
        doc, start, end, affected = await _block_review(doctor_id, payload, user)
        ids = {row["appointment_id"] for row in affected}
        if ids and (not payload.keep_existing or ids != set(payload.acknowledged_appointment_ids)):
            raise HTTPException(409, {"message": "Review the affected appointments before saving this block.", "appointments": affected})
        bid = gen_id("blk")
        blk = {"block_id": bid, "doctor_id": doctor_id, "clinic_id": doc["clinic_id"],
               "start_datetime": start.isoformat(), "end_datetime": end.isoformat(),
               "reason": payload.reason.strip(), "event_type": payload.event_type,
               "kept_appointment_ids": sorted(ids), "created_by": user["user_id"],
               "created_at": utcnow(), "updated_at": utcnow()}
        await db.doctor_blocked_slots.insert_one(blk.copy())
        await log_audit(actor_user_id=user["user_id"], action="doctor_block_slot_add",
                        clinic_id=doc["clinic_id"], entity_type="doctor_blocked_slot", entity_id=bid,
                        description=f"Blocked time for {doc.get('name')}", metadata=blk.copy())
    return blk


@router.delete("/{doctor_id}/blocked-slots/{block_id}")
async def remove_blocked_slot(doctor_id: str, block_id: str,
                               user=Depends(require_permission("doctors.manage_blocked_slots"))):
    flt = _scope_filter(user)
    doc = await db.doctors.find_one({**flt, "doctor_id": doctor_id}, {"_id": 0})
    if not doc:
        raise HTTPException(404, "Doctor not found")
    snapshot = await db.doctor_blocked_slots.find_one(
        {"block_id": block_id, "doctor_id": doctor_id, "clinic_id": doc["clinic_id"]}, {"_id": 0})
    r = await db.doctor_blocked_slots.delete_one(
        {"block_id": block_id, "doctor_id": doctor_id, "clinic_id": doc["clinic_id"]})
    if r.deleted_count == 0:
        raise HTTPException(404, "Blocked slot not found")
    await log_audit(
        actor_user_id=user["user_id"], action="doctor_block_slot_remove",
        clinic_id=doc["clinic_id"], entity_type="doctor_blocked_slot", entity_id=block_id, metadata=snapshot,
    )
    return {"ok": True}
