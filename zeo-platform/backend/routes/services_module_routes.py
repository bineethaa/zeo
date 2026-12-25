"""Phase 3 — Services Module + Doctor-Service assignment + shared ScheduleEngine.

Endpoints:
  GET    /api/clinic/services-x                 — enriched services list with filters
  GET    /api/clinic/services-x/{id}/detail     — detail with assigned doctors + stats
  POST   /api/clinic/services-x                 — create service
  PATCH  /api/clinic/services-x/{id}            — update service
  DELETE /api/clinic/services-x/{id}            — soft delete
  POST   /api/clinic/services-x/{id}/restore    — restore
  POST   /api/clinic/services-x/bulk            — bulk activate/deactivate/soft_delete/restore

  GET    /api/clinic/services-x/{id}/doctors    — list doctor-service assignments for a service
  POST   /api/clinic/services-x/{id}/doctors    — assign a doctor (optional custom fee/duration)
  PATCH  /api/clinic/services-x/{id}/doctors/{doctor_id} — update assignment
  DELETE /api/clinic/services-x/{id}/doctors/{doctor_id} — remove assignment

  GET    /api/clinic/doctor-service/{doctor_id}/services — services assigned to a doctor

  GET    /api/clinic/slots/available?doctor_id&service_id&date — shared ScheduleEngine endpoint
"""
from datetime import datetime, timedelta, timezone, date as ddate, time as dtime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from typing import Optional, List
from fastapi import APIRouter, HTTPException, Depends, Query
from pydantic import BaseModel, Field, field_validator
from db import db
from models import gen_id, utcnow, ServiceCategoryInput
from auth import get_current_user, log_audit
from permissions import require_permission

router = APIRouter(prefix="/api/clinic", tags=["services-module"])

# -------------------- CATEGORIES --------------------
UNCATEGORIZED_NAME = "Uncategorized"

def _clean_name(value: str) -> str:
    return " ".join((value or "").strip().split())

async def _ensure_uncategorized(clinic_id: str) -> dict:
    existing = await db.service_categories.find_one(
        {"clinic_id": clinic_id, "normalized_name": "uncategorized"}, {"_id": 0})
    if existing:
        if existing.get("status") != "active":
            await db.service_categories.update_one(
                {"clinic_id": clinic_id, "category_id": existing["category_id"]},
                {"$set": {"status": "active", "updated_at": utcnow()}})
            existing["status"] = "active"
        await db.services.update_many(
            {"clinic_id": clinic_id, "$or": [{"category_id": {"$exists": False}, "category": {"$in": [None, ""]}},
                                               {"category_id": None}]},
            {"$set": {"category_id": existing["category_id"], "category": existing["name"], "updated_at": utcnow()}})
        return existing
    doc = {"category_id": gen_id("cat"), "clinic_id": clinic_id,
           "name": UNCATEGORIZED_NAME, "normalized_name": "uncategorized",
           "description": "Services without an active category", "status": "active",
           "system": True, "created_at": utcnow(), "updated_at": utcnow()}
    await db.service_categories.insert_one(doc.copy())
    await db.services.update_many(
        {"clinic_id": clinic_id, "$or": [{"category_id": {"$exists": False}, "category": {"$in": [None, ""]}},
                                           {"category_id": None}]},
        {"$set": {"category_id": doc["category_id"], "category": doc["name"], "updated_at": utcnow()}})
    return doc

async def _resolve_category(clinic_id: str, category_id: Optional[str], legacy_name: Optional[str] = None) -> dict:
    if category_id:
        row = await db.service_categories.find_one(
            {"clinic_id": clinic_id, "category_id": category_id, "status": "active"}, {"_id": 0})
        if not row:
            raise HTTPException(422, "Category is not active in this branch")
        return row
    name = _clean_name(legacy_name or "")
    if name:
        row = await db.service_categories.find_one(
            {"clinic_id": clinic_id, "normalized_name": name.casefold(), "status": "active"}, {"_id": 0})
        if row:
            return row
    return await _ensure_uncategorized(clinic_id)

@router.get("/service-categories")
async def get_service_categories(include_archived: bool = False,
                                 user=Depends(require_permission("services.view"))):
    flt = {"clinic_id": user.get("clinic_id")}
    if not include_archived:
        flt["status"] = "active"
    return await db.service_categories.find(flt, {"_id": 0}).sort("name", 1).to_list(100)

@router.post("/service-categories/migrate-uncategorized")
async def migrate_uncategorized(user=Depends(require_permission("services.edit"))):
    cid = user.get("clinic_id")
    before = await db.services.count_documents({"clinic_id": cid, "$or": [
        {"category_id": None}, {"category_id": {"$exists": False}, "category": {"$in": [None, ""]}}]})
    category = await _ensure_uncategorized(cid)
    await log_audit(actor_user_id=user["user_id"], action="service_category_uncategorized_migration",
                    clinic_id=cid, entity_type="service_category", entity_id=category["category_id"],
                    metadata={"services_migrated": before})
    return {"ok": True, "category_id": category["category_id"], "services_migrated": before}

@router.post("/service-categories")
async def create_service_category(payload: ServiceCategoryInput, user=Depends(require_permission("services.create"))):
    cid = user.get("clinic_id")
    name = _clean_name(payload.name)
    if not name:
        raise HTTPException(422, "Category name is required")
    if await db.service_categories.find_one({"clinic_id": cid, "normalized_name": name.casefold()}):
        raise HTTPException(409, "A category with this name already exists")
    cat_id = gen_id("cat")
    doc = {
        "category_id": cat_id,
        "clinic_id": cid,
        **payload.model_dump(), "name": name, "normalized_name": name.casefold(), "status": "active",
        "created_at": utcnow(),
        "updated_at": utcnow()
    }
    await db.service_categories.insert_one(doc)
    await log_audit(actor_user_id=user["user_id"], action="service_category_create", clinic_id=cid,
                    entity_type="service_category", entity_id=cat_id, description=f"Created category {name}")
    doc.pop("_id", None)
    return doc

@router.patch("/service-categories/{cat_id}")
async def update_service_category(cat_id: str, payload: dict, user=Depends(require_permission("services.edit"))):
    cid = user.get("clinic_id")
    existing = await db.service_categories.find_one({"clinic_id": cid, "category_id": cat_id}, {"_id": 0})
    if not existing: raise HTTPException(404, "Not found")
    upd = {k: v for k, v in payload.items() if k in ["name", "description"]}
    if "name" in upd:
        name = _clean_name(upd["name"])
        if not name: raise HTTPException(422, "Category name is required")
        if existing.get("system") and name != UNCATEGORIZED_NAME:
            raise HTTPException(400, "The Uncategorized category cannot be renamed")
        duplicate = await db.service_categories.find_one(
            {"clinic_id": cid, "normalized_name": name.casefold(), "category_id": {"$ne": cat_id}})
        if duplicate: raise HTTPException(409, "A category with this name already exists")
        upd.update({"name": name, "normalized_name": name.casefold()})
    if not upd: 
        return {"ok": True}
    upd["updated_at"] = utcnow()
    res = await db.service_categories.update_one({"clinic_id": cid, "category_id": cat_id}, {"$set": upd})
    if res.matched_count == 0: 
        raise HTTPException(404, "Not found")
    await db.services.update_many({"clinic_id": cid, "category_id": cat_id},
                                  {"$set": {"category": upd.get("name", existing.get("name")), "updated_at": utcnow()}})
    await log_audit(actor_user_id=user["user_id"], action="service_category_update", clinic_id=cid,
                    entity_type="service_category", entity_id=cat_id)
    return {"ok": True}

@router.delete("/service-categories/{cat_id}")
async def delete_service_category(cat_id: str, user=Depends(require_permission("services.delete"))):
    cid = user.get("clinic_id")
    existing = await db.service_categories.find_one({"clinic_id": cid, "category_id": cat_id}, {"_id": 0})
    if not existing: raise HTTPException(404, "Not found")
    if existing.get("system"): raise HTTPException(400, "The Uncategorized category cannot be archived")
    uncategorized = await _ensure_uncategorized(cid)
    linked_filter = {"clinic_id": cid, "$or": [{"category_id": cat_id},
                     {"category_id": {"$exists": False}, "category": {
                         "$regex": f"^{__import__('re').escape(existing.get('name') or '')}$", "$options": "i"}}]}
    moved = await db.services.update_many(linked_filter, {"$set": {
        "category_id": uncategorized["category_id"], "category": uncategorized["name"], "updated_at": utcnow()}})
    await db.service_categories.update_one({"clinic_id": cid, "category_id": cat_id},
        {"$set": {"status": "archived", "archived_at": utcnow(), "updated_at": utcnow()}})
    await log_audit(actor_user_id=user["user_id"], action="service_category_archive", clinic_id=cid,
                    entity_type="service_category", entity_id=cat_id, metadata={"services_moved": moved.modified_count})
    return {"ok": True, "services_moved": moved.modified_count}

@router.post("/service-categories/{cat_id}/restore")
async def restore_service_category(cat_id: str, user=Depends(require_permission("services.edit"))):
    cid = user.get("clinic_id")
    existing = await db.service_categories.find_one({"clinic_id": cid, "category_id": cat_id}, {"_id": 0})
    if not existing: raise HTTPException(404, "Not found")
    if existing.get("status") == "active": raise HTTPException(400, "Category is already active")
    await db.service_categories.update_one({"clinic_id": cid, "category_id": cat_id},
        {"$set": {"status": "active", "archived_at": None, "updated_at": utcnow()}})
    await log_audit(actor_user_id=user["user_id"], action="service_category_restore", clinic_id=cid,
                    entity_type="service_category", entity_id=cat_id)
    return {"ok": True}

# -------------------- helpers --------------------
def _scope_filter(user) -> dict:
    cid = user.get("clinic_id")
    if not cid:
        raise HTTPException(400, "User must belong to a clinic")
    return {"clinic_id": cid}


def _parse_time(s: str) -> dtime:
    try:
        parts = s.split(":")
        return dtime(int(parts[0]), int(parts[1]) if len(parts) > 1 else 0)
    except Exception:
        return dtime(9, 0)


# -------------------- SHARED SCHEDULE ENGINE --------------------
async def resolve_duration(clinic_id: str, doctor_id: str, service_id: str) -> int:
    """Slot duration priority:
       1. DoctorService.custom_duration_minutes
       2. Service.duration_minutes
       3. Doctor.default_consultation_duration
       4. Clinic.default_slot_duration
       5. Fallback 15
    """
    ds = await db.doctor_services.find_one(
        {"doctor_id": doctor_id, "service_id": service_id, "clinic_id": clinic_id, "status": "active"},
        {"_id": 0, "custom_duration_minutes": 1},
    )
    if ds and ds.get("custom_duration_minutes"):
        return int(ds["custom_duration_minutes"])
    svc = await db.services.find_one({"service_id": service_id, "clinic_id": clinic_id}, {"_id": 0, "duration_minutes": 1})
    if svc and svc.get("duration_minutes"):
        return int(svc["duration_minutes"])
    doc = await db.doctors.find_one({"doctor_id": doctor_id, "clinic_id": clinic_id},
                                     {"_id": 0, "default_consultation_duration": 1})
    if doc and doc.get("default_consultation_duration"):
        return int(doc["default_consultation_duration"])
    clinic = await db.clinics.find_one({"clinic_id": clinic_id}, {"_id": 0, "default_slot_duration": 1})
    if clinic and clinic.get("default_slot_duration"):
        return int(clinic["default_slot_duration"])
    return 15


async def resolve_price(clinic_id: str, doctor_id: str, service_id: str) -> dict:
    """Resolve the authoritative appointment price.

    A doctor-service custom fee wins when it is explicitly configured;
    otherwise the service price is used.  The returned source is stored on
    the appointment so historical bookings remain auditable.
    """
    assignment = await db.doctor_services.find_one(
        {"doctor_id": doctor_id, "service_id": service_id, "clinic_id": clinic_id,
         "status": "active"},
        {"_id": 0, "custom_fee": 1},
    )
    if assignment and assignment.get("custom_fee") is not None:
        return {"amount": float(assignment["custom_fee"]), "source": "doctor_service_custom_fee"}
    service = await db.services.find_one(
        {"service_id": service_id, "clinic_id": clinic_id}, {"_id": 0, "price": 1}
    )
    return {"amount": float((service or {}).get("price") or 0), "source": "service_price"}


async def doctor_has_appointment_conflict(doctor_id: str, clinic_id: str,
                                          start: datetime, duration_minutes: int,
                                          exclude_appointment_id: Optional[str] = None) -> bool:
    """Check one human doctor's appointments across every branch in the organization."""
    doctor = await db.doctors.find_one({"doctor_id": doctor_id, "clinic_id": clinic_id}, {"_id": 0})
    clinic = await db.clinics.find_one({"clinic_id": clinic_id}, {"_id": 0})
    if not doctor or not clinic:
        return True
    branch_ids = await db.clinics.distinct("clinic_id", {"organization_id": clinic.get("organization_id")})
    doctor_ids = [doctor_id]
    if doctor.get("user_id"):
        doctor_ids = await db.doctors.distinct(
            "doctor_id", {"user_id": doctor["user_id"], "clinic_id": {"$in": branch_ids}}
        ) or [doctor_id]
    if start.tzinfo is None:
        start = start.replace(tzinfo=timezone.utc)
    start = start.astimezone(timezone.utc)
    end = start + timedelta(minutes=duration_minutes)
    flt = {
        "doctor_id": {"$in": doctor_ids},
        "appointment_datetime": {"$gte": (start - timedelta(days=1)).isoformat(), "$lt": end.isoformat()},
        "status": {"$nin": ["Cancelled", "No Show", "Rescheduled", "cancelled", "no_show", "rescheduled"]},
    }
    if exclude_appointment_id:
        flt["appointment_id"] = {"$ne": exclude_appointment_id}
    rows = await db.appointments.find(
        flt, {"_id": 0, "appointment_datetime": 1, "duration_minutes": 1}
    ).to_list(1000)
    for row in rows:
        try:
            existing_start = datetime.fromisoformat(row["appointment_datetime"].replace("Z", "+00:00"))
            if existing_start.tzinfo is None:
                existing_start = existing_start.replace(tzinfo=timezone.utc)
            existing_end = existing_start + timedelta(minutes=int(row.get("duration_minutes") or duration_minutes))
            if start < existing_end.astimezone(timezone.utc) and end > existing_start.astimezone(timezone.utc):
                return True
        except Exception:
            continue
    return False


async def requested_slot_is_available(doctor_id: str, service_id: str, clinic_id: str,
                                      requested: datetime, strict_assignment: bool = False) -> bool:
    """Validate a requested UTC instant through the same engine used by every slot UI."""
    clinic = await db.clinics.find_one({"clinic_id": clinic_id}, {"_id": 0, "timezone": 1}) or {}
    try:
        clinic_tz = ZoneInfo(clinic.get("timezone") or "Asia/Kolkata")
    except ZoneInfoNotFoundError:
        return False
    if requested.tzinfo is None:
        return False
    requested_utc = requested.astimezone(timezone.utc)
    result = await get_available_slots(
        doctor_id, service_id, requested_utc.astimezone(clinic_tz).date(), clinic_id,
        strict_assignment=strict_assignment,
    )
    return any(
        datetime.fromisoformat(slot["start"].replace("Z", "+00:00")).astimezone(timezone.utc) == requested_utc
        for slot in result.get("slots", [])
    )


async def get_available_slots(doctor_id: str, service_id: str, day: ddate, clinic_id: str,
                                strict_assignment: bool = True) -> dict:
    """Generate available slots for a doctor+service on a given date.
    Returns {slots:[{start,end}], reason:None or 'off_day'|'on_leave'|'fully_booked', duration_minutes}.
    If strict_assignment=False, missing doctor_services row is tolerated (public/legacy bookings)."""
    clinic = await db.clinics.find_one(
        {"clinic_id": clinic_id}, {"_id": 0, "timezone": 1, "organization_id": 1}
    ) or {}
    timezone_name = clinic.get("timezone") or "Asia/Kolkata"
    try:
        clinic_tz = ZoneInfo(timezone_name)
    except ZoneInfoNotFoundError:
        clinic_tz = ZoneInfo("Asia/Kolkata")
        timezone_name = "Asia/Kolkata"
    doctor = await db.doctors.find_one({"doctor_id": doctor_id, "clinic_id": clinic_id,
                                          "status": {"$ne": "deleted"}}, {"_id": 0})
    if not doctor:
        return {"slots": [], "reason": "doctor_not_found", "duration_minutes": 0}
    service = await db.services.find_one({"service_id": service_id, "clinic_id": clinic_id,
                                            "status": {"$ne": "deleted"}}, {"_id": 0})
    if not service:
        return {"slots": [], "reason": "service_not_found", "duration_minutes": 0}
    # Validate assignment exists and active
    ds = await db.doctor_services.find_one(
        {"doctor_id": doctor_id, "service_id": service_id, "clinic_id": clinic_id, "status": "active"},
        {"_id": 0},
    )
    if not ds and strict_assignment:
        return {"slots": [], "reason": "doctor_not_assigned", "duration_minutes": 0}

    duration = await resolve_duration(clinic_id, doctor_id, service_id)

    # Doctor schedule for this weekday (with legacy doctor_availability fallback)
    dow = day.weekday()
    sched = await db.doctor_schedules.find_one(
        {"doctor_id": doctor_id, "clinic_id": clinic_id, "day_of_week": dow}, {"_id": 0})
    if not sched:
        legacy = await db.doctor_availability.find_one(
            {"doctor_id": doctor_id, "clinic_id": clinic_id, "day_of_week": dow,
             "is_available": True}, {"_id": 0})
        if legacy:
            sched = {
                "is_working_day": True,
                "start_time": legacy.get("start_time"),
                "end_time": legacy.get("end_time"),
                "break_start_time": legacy.get("break_start"),
                "break_end_time": legacy.get("break_end"),
            }
    if not sched or not sched.get("is_working_day"):
        return {"slots": [], "reason": "off_day", "duration_minutes": duration}

    # Full-day leave check
    day_iso = day.isoformat()
    full_day_leave = await db.doctor_leaves.find_one(
        {"doctor_id": doctor_id, "clinic_id": clinic_id, "leave_date": day_iso, "is_full_day": True,
         "status": {"$ne": "cancelled"}}, {"_id": 0})
    if full_day_leave:
        return {"slots": [], "reason": "on_leave", "duration_minutes": duration}

    # Partial-day leaves
    partial_leaves = await db.doctor_leaves.find(
        {"doctor_id": doctor_id, "clinic_id": clinic_id, "leave_date": day_iso, "is_full_day": False,
         "status": {"$ne": "cancelled"}}, {"_id": 0}).to_list(20)

    # Blocked slots
    local_day_start = datetime.combine(day, dtime.min, tzinfo=clinic_tz)
    local_next_day = datetime.combine(day + timedelta(days=1), dtime.min, tzinfo=clinic_tz)
    day_start_iso = local_day_start.astimezone(timezone.utc).isoformat()
    next_day_iso = local_next_day.astimezone(timezone.utc).isoformat()
    from blocked_periods import overlapping_blocks
    blocked = await overlapping_blocks(db, clinic_id, doctor_id, local_day_start, local_next_day)

    # Build one or more branch-local work periods. Legacy schedules are
    # interpreted as one period, with their optional break retained.
    periods = sched.get("periods") or [{
        "start_time": sched.get("start_time") or "09:00",
        "end_time": sched.get("end_time") or "17:00",
    }]
    bs_t = _parse_time(sched["break_start_time"]) if sched.get("break_start_time") else None
    be_t = _parse_time(sched["break_end_time"]) if sched.get("break_end_time") else None
    buffer_minutes = sched.get("buffer_minutes") or 0

    def to_dt(t):
        return datetime.combine(day, t, tzinfo=clinic_tz)

    candidate = []
    for period in periods:
        cur = to_dt(_parse_time(period["start_time"]))
        end_dt = to_dt(_parse_time(period["end_time"]))
        while cur + timedelta(minutes=duration) <= end_dt:
            slot_start = cur
            slot_end = cur + timedelta(minutes=duration)
            cur = slot_end + timedelta(minutes=buffer_minutes)
            # Skip legacy break, partial-day leave and explicit blocks.
            if bs_t and be_t:
                bs_dt, be_dt = to_dt(bs_t), to_dt(be_t)
                if slot_start < be_dt and slot_end > bs_dt:
                    continue
            overlaps_leave = False
            for lv in partial_leaves:
                try:
                    ls = to_dt(_parse_time(lv["start_time"]))
                    le = to_dt(_parse_time(lv["end_time"]))
                    if slot_start < le and slot_end > ls:
                        overlaps_leave = True; break
                except Exception:
                    pass
            if overlaps_leave:
                continue
            overlaps_blocked = False
            for b in blocked:
                try:
                    bs = datetime.fromisoformat(b["start_datetime"].replace("Z", "+00:00")).astimezone(clinic_tz)
                    be_ = datetime.fromisoformat(b["end_datetime"].replace("Z", "+00:00")).astimezone(clinic_tz)
                    if slot_start < be_ and slot_end > bs:
                        overlaps_blocked = True; break
                except Exception:
                    pass
            if not overlaps_blocked:
                candidate.append((slot_start, slot_end))

    # Subtract booked appointments
    # The same human doctor may have branch-specific doctor profiles. Resolve
    # all profiles inside the organization and subtract every appointment.
    organization_id = clinic.get("organization_id")
    branch_ids = await db.clinics.distinct("clinic_id", {"organization_id": organization_id}) if organization_id else [clinic_id]
    doctor_ids = [doctor_id]
    if doctor.get("user_id"):
        doctor_ids = await db.doctors.distinct(
            "doctor_id", {"user_id": doctor["user_id"], "clinic_id": {"$in": branch_ids},
                          "status": {"$ne": "deleted"}}
        ) or [doctor_id]
    booked = await db.appointments.find({
        "doctor_id": {"$in": doctor_ids},
        "appointment_datetime": {"$gte": day_start_iso, "$lt": next_day_iso},
        "status": {"$nin": ["Cancelled", "No Show", "Rescheduled", "cancelled", "no_show", "rescheduled"]},
    }, {"_id": 0, "appointment_datetime": 1, "duration_minutes": 1, "clinic_id": 1}).to_list(500)
    booked_intervals: list = []
    for b in booked:
        try:
            s = datetime.fromisoformat(b["appointment_datetime"].replace("Z", "+00:00"))
            if s.tzinfo is None:
                s = s.replace(tzinfo=timezone.utc)
            e = s + timedelta(minutes=int(b.get("duration_minutes") or duration))
            travel = int(sched.get("travel_buffer_minutes") or 0) if b.get("clinic_id") != clinic_id else 0
            booked_intervals.append(((s - timedelta(minutes=travel)).astimezone(clinic_tz),
                                     (e + timedelta(minutes=travel)).astimezone(clinic_tz)))
        except Exception:
            pass

    now = datetime.now(timezone.utc).astimezone(clinic_tz)
    available: list = []
    for s, e in candidate:
        if s <= now:
            continue
        overlap = any(s < be_ and e > bs_ for bs_, be_ in booked_intervals)
        if overlap:
            continue
        available.append({
            "start": s.astimezone(timezone.utc).isoformat(),
            "end": e.astimezone(timezone.utc).isoformat(),
            "local_start": s.isoformat(), "local_end": e.isoformat(),
            "timezone": timezone_name,
        })

    # Enforce max appointments per day
    max_day = sched.get("max_appointments_per_day")
    if max_day:
        remaining_today = max(0, int(max_day) - len(booked_intervals))
        available = available[:remaining_today]

    if not available:
        return {"slots": [], "reason": "fully_booked" if booked_intervals or candidate else "no_slots",
                "duration_minutes": duration}
    return {"slots": available, "reason": None, "duration_minutes": duration}


# Public endpoint exposing the engine
@router.get("/slots/available")
async def slots_available(
    doctor_id: str, service_id: str, date: str,
    user=Depends(require_permission("appointments.view")),
):
    try:
        d = ddate.fromisoformat(date)
    except Exception:
        raise HTTPException(400, "Invalid date (YYYY-MM-DD)")
    cid = _scope_filter(user)["clinic_id"]
    return await get_available_slots(doctor_id, service_id, d, cid)


# Next-N-slots helper — used by the Service detail Assigned Doctors tab
@router.get("/services-x/{service_id}/doctors/{doctor_id}/next-slots")
async def next_slots(
    service_id: str, doctor_id: str,
    limit: int = 3, days_ahead: int = 14,
    user=Depends(require_permission("appointments.view")),
):
    """Walk forward day-by-day (up to `days_ahead`) and collect up to `limit` slots."""
    cid = _scope_filter(user)["clinic_id"]
    limit = max(1, min(int(limit), 10))
    days_ahead = max(1, min(int(days_ahead), 30))
    clinic = await db.clinics.find_one({"clinic_id": cid}, {"_id": 0, "timezone": 1}) or {}
    try:
        clinic_tz = ZoneInfo(clinic.get("timezone") or "Asia/Kolkata")
    except ZoneInfoNotFoundError:
        clinic_tz = ZoneInfo("Asia/Kolkata")
    today = datetime.now(clinic_tz).date()
    collected: list = []
    last_reason: Optional[str] = None
    duration = 0
    for offset in range(days_ahead):
        day = today + timedelta(days=offset)
        res = await get_available_slots(doctor_id, service_id, day, cid)
        if res.get("duration_minutes"):
            duration = res["duration_minutes"]
        if res.get("reason") in ("doctor_not_found", "service_not_found", "doctor_not_assigned"):
            return {"slots": [], "reason": res["reason"], "duration_minutes": res.get("duration_minutes", 0)}
        last_reason = res.get("reason")
        for s in res.get("slots", []):
            collected.append(s)
            if len(collected) >= limit:
                return {"slots": collected, "reason": None, "duration_minutes": duration}
    return {"slots": collected, "reason": last_reason if not collected else None,
            "duration_minutes": duration}


# -------------------- SERVICE INPUT MODELS --------------------
class ServiceCreateInput(BaseModel):
    name: str
    category_id: Optional[str] = None
    category: Optional[str] = None
    description: Optional[str] = None
    duration_minutes: int = 30
    price: float = 0
    tax_applicable: bool = False
    tax_rate: Optional[float] = None
    calendar_color: Optional[str] = None
    online_booking_enabled: bool = True
    display_price_publicly: bool = True
    requires_encounter: bool = True
    requires_advance_payment: bool = False
    advance_payment_amount: Optional[float] = None
    cancellation_allowed: bool = True
    reschedule_allowed: bool = True
    buffer_minutes: Optional[int] = None
    max_bookings_per_day: Optional[int] = None
    pre_appointment_instructions: Optional[str] = None
    post_service_instructions: Optional[str] = None
    internal_notes: Optional[str] = None
    service_mode: str = "in_person"

    @field_validator("name")
    @classmethod
    def valid_name(cls, value):
        value = _clean_name(value)
        if not value: raise ValueError("Name is required")
        return value

    @field_validator("duration_minutes")
    @classmethod
    def valid_duration(cls, value):
        if not 5 <= value <= 1440: raise ValueError("Duration must be between 5 and 1440 minutes")
        return value

    @field_validator("price", "tax_rate", "advance_payment_amount")
    @classmethod
    def non_negative_money(cls, value):
        if value is not None and value < 0: raise ValueError("Amount cannot be negative")
        return value


class ServiceUpdateInput(BaseModel):
    name: Optional[str] = None
    category: Optional[str] = None
    category_id: Optional[str] = None
    description: Optional[str] = None
    duration_minutes: Optional[int] = None
    price: Optional[float] = None
    tax_applicable: Optional[bool] = None
    tax_rate: Optional[float] = None
    calendar_color: Optional[str] = None
    online_booking_enabled: Optional[bool] = None
    display_price_publicly: Optional[bool] = None
    requires_encounter: Optional[bool] = None
    requires_advance_payment: Optional[bool] = None
    advance_payment_amount: Optional[float] = None
    cancellation_allowed: Optional[bool] = None
    reschedule_allowed: Optional[bool] = None
    buffer_minutes: Optional[int] = None
    max_bookings_per_day: Optional[int] = None
    pre_appointment_instructions: Optional[str] = None
    post_service_instructions: Optional[str] = None
    internal_notes: Optional[str] = None
    status: Optional[str] = None
    service_mode: Optional[str] = None


class DoctorServiceInput(BaseModel):
    doctor_id: str
    custom_fee: Optional[float] = None
    custom_duration_minutes: Optional[int] = None
    online_booking_enabled: bool = True
    notes: Optional[str] = None

    @field_validator("custom_fee")
    @classmethod
    def valid_fee(cls, value):
        if value is not None and value < 0: raise ValueError("Fee cannot be negative")
        return value

    @field_validator("custom_duration_minutes")
    @classmethod
    def valid_custom_duration(cls, value):
        if value is not None and not 5 <= value <= 1440: raise ValueError("Duration must be between 5 and 1440 minutes")
        return value


class DoctorServiceUpdate(BaseModel):
    custom_fee: Optional[float] = None
    custom_duration_minutes: Optional[int] = None
    online_booking_enabled: Optional[bool] = None
    status: Optional[str] = None
    notes: Optional[str] = None

    @field_validator("custom_fee")
    @classmethod
    def valid_fee(cls, value):
        if value is not None and value < 0: raise ValueError("Fee cannot be negative")
        return value

    @field_validator("custom_duration_minutes")
    @classmethod
    def valid_custom_duration(cls, value):
        if value is not None and not 5 <= value <= 1440: raise ValueError("Duration must be between 5 and 1440 minutes")
        return value


class DoctorServicesReplaceInput(BaseModel):
    service_ids: List[str] = Field(default_factory=list)


class BulkServiceInput(BaseModel):
    service_ids: List[str]
    action: str
    reason: str = "Bulk service action"


# -------------------- SERVICES CRUD --------------------
@router.get("/services-x")
async def list_services(
    user=Depends(require_permission("services.view")),
    q: Optional[str] = None,
    status_filter: Optional[str] = None,
    category: Optional[str] = None,
    online_booking: Optional[str] = None,
    include_deleted: bool = False,
    sort_by: str = "name",
    sort_dir: int = 1,
):
    flt = _scope_filter(user)
    if not include_deleted:
        flt["status"] = {"$ne": "deleted"}
    if status_filter:
        flt["status"] = status_filter
    if category:
        flt["category"] = {"$regex": f"^{category}", "$options": "i"}
    if online_booking in ("true", "false"):
        flt["online_booking_enabled"] = online_booking == "true"
    if q:
        rx = {"$regex": q.strip(), "$options": "i"}
        flt["$or"] = [{"name": rx}, {"category": rx}, {"description": rx}]
    rows = await db.services.find(flt, {"_id": 0}).sort(sort_by, sort_dir).to_list(500)
    for s in rows:
        s["doctors_count"] = await db.doctor_services.count_documents(
            {"service_id": s["service_id"], "clinic_id": flt["clinic_id"], "status": "active"})
        s["appointments_total"] = await db.appointments.count_documents(
            {"service_id": s["service_id"], "clinic_id": flt["clinic_id"]})
    return rows


@router.post("/services-x")
async def create_service(payload: ServiceCreateInput,
                          user=Depends(require_permission("services.create"))):
    cid = _scope_filter(user)["clinic_id"]
    sid = gen_id("svc")
    if payload.service_mode not in {"in_person","online","hybrid"}: raise HTTPException(422,"Invalid service mode")
    category = await _resolve_category(cid, payload.category_id, payload.category)
    data = payload.model_dump()
    data.update({"category_id": category["category_id"], "category": category["name"]})
    if data.get("tax_rate") is not None and data["tax_rate"] > 100: raise HTTPException(422, "Tax rate cannot exceed 100")
    if data.get("advance_payment_amount") is not None and data["advance_payment_amount"] > data["price"]:
        raise HTTPException(422, "Advance payment cannot exceed service price")
    if data.get("buffer_minutes") is not None and not 0 <= data["buffer_minutes"] <= 1440:
        raise HTTPException(422, "Buffer must be between 0 and 1440 minutes")
    if data.get("max_bookings_per_day") is not None and not 1 <= data["max_bookings_per_day"] <= 1000:
        raise HTTPException(422, "Maximum bookings must be between 1 and 1000")
    doc = {"service_id": sid, "clinic_id": cid, **data,
           "status": "active", "created_by": user["user_id"],
           "created_at": utcnow(), "updated_at": utcnow()}
    await db.services.insert_one(doc.copy())
    await log_audit(actor_user_id=user["user_id"], action="service_create",
                    clinic_id=cid, entity_type="service", entity_id=sid,
                    description=f"Created service {payload.name}")
    return doc


@router.get("/services-x/{service_id}/detail")
async def service_detail(service_id: str,
                          user=Depends(require_permission("services.view"))):
    flt = _scope_filter(user)
    s = await db.services.find_one({**flt, "service_id": service_id}, {"_id": 0})
    if not s:
        raise HTTPException(404, "Service not found")
    # Doctor assignments enriched with doctor name + spec
    assignments = await db.doctor_services.find(
        {"service_id": service_id, "clinic_id": flt["clinic_id"]}, {"_id": 0}).to_list(200)
    doctor_ids = [a["doctor_id"] for a in assignments]
    doctors_map = {}
    if doctor_ids:
        async for d in db.doctors.find(
            {"doctor_id": {"$in": doctor_ids}, "clinic_id": flt["clinic_id"]},
            {"_id": 0, "doctor_id": 1, "name": 1, "specialization": 1, "consultation_fee": 1,
             "default_consultation_duration": 1, "profile_image_path": 1, "status": 1},
        ):
            doctors_map[d["doctor_id"]] = d
    for a in assignments:
        a["doctor"] = doctors_map.get(a["doctor_id"])
    # Stats
    stats = {
        "total": await db.appointments.count_documents({"service_id": service_id, "clinic_id": flt["clinic_id"]}),
        "completed": await db.appointments.count_documents({"service_id": service_id, "clinic_id": flt["clinic_id"], "status": {"$in": ["completed", "Completed"]}}),
        "cancelled": await db.appointments.count_documents({"service_id": service_id, "clinic_id": flt["clinic_id"], "status": {"$in": ["cancelled", "Cancelled"]}}),
    }
    # Revenue
    revenue = 0.0
    async for r in db.invoices.aggregate([
        {"$match": {"clinic_id": flt["clinic_id"], "service_ids": service_id}},
        {"$group": {"_id": None, "total": {"$sum": "$paid_amount"}}},
    ]):
        revenue = r.get("total", 0) or 0
    activity = await db.audit_logs.find(
        {"clinic_id": flt["clinic_id"], "entity_type": "service", "entity_id": service_id}, {"_id": 0},
    ).sort("created_at", -1).limit(20).to_list(20)
    return {**s, "assignments": assignments, "appointment_stats": stats,
            "revenue": round(revenue, 2), "activity": activity}


@router.patch("/services-x/{service_id}")
async def update_service(service_id: str, payload: ServiceUpdateInput,
                          user=Depends(require_permission("services.edit"))):
    flt = _scope_filter(user)
    existing = await db.services.find_one({**flt, "service_id": service_id}, {"_id": 0})
    if not existing:
        raise HTTPException(404, "Service not found")
    updates = payload.model_dump(exclude_unset=True)
    if updates.get("service_mode") not in (None,"in_person","online","hybrid"): raise HTTPException(422,"Invalid service mode")
    if "category_id" in updates or "category" in updates:
        category = await _resolve_category(flt["clinic_id"], updates.get("category_id"), updates.get("category"))
        updates.update({"category_id": category["category_id"], "category": category["name"]})
    for key in ("price", "tax_rate", "advance_payment_amount", "buffer_minutes"):
        if updates.get(key) is not None and updates[key] < 0: raise HTTPException(422, f"{key} cannot be negative")
    if updates.get("duration_minutes") is not None and not 5 <= updates["duration_minutes"] <= 1440:
        raise HTTPException(422, "Duration must be between 5 and 1440 minutes")
    if updates.get("tax_rate") is not None and updates["tax_rate"] > 100: raise HTTPException(422, "Tax rate cannot exceed 100")
    effective_price = updates.get("price", existing.get("price", 0))
    effective_advance = updates.get("advance_payment_amount", existing.get("advance_payment_amount"))
    if effective_advance is not None and effective_advance > effective_price:
        raise HTTPException(422, "Advance payment cannot exceed service price")
    if updates.get("max_bookings_per_day") is not None and not 1 <= updates["max_bookings_per_day"] <= 1000:
        raise HTTPException(422, "Maximum bookings must be between 1 and 1000")
    if updates.get("status") not in (None, "active", "inactive"):
        raise HTTPException(422, "Invalid service status")
    if not updates:
        return {"ok": True, "no_changes": True}
    old_values = {k: existing.get(k) for k in updates}
    updates["updated_at"] = utcnow()
    updates["updated_by"] = user["user_id"]
    await db.services.update_one({"service_id": service_id, "clinic_id": flt["clinic_id"]}, {"$set": updates})
    await log_audit(actor_user_id=user["user_id"], action="service_update",
                    clinic_id=existing["clinic_id"], entity_type="service", entity_id=service_id,
                    description=f"Updated service {existing.get('name')}",
                    metadata={"old_values": old_values, "new_values": {k: v for k, v in updates.items() if k not in ("updated_at", "updated_by")}})
    return {"ok": True}


@router.delete("/services-x/{service_id}")
async def delete_service(service_id: str,
                          user=Depends(require_permission("services.delete"))):
    flt = _scope_filter(user)
    existing = await db.services.find_one({**flt, "service_id": service_id}, {"_id": 0})
    if not existing:
        raise HTTPException(404, "Service not found")
    if existing.get("status") == "deleted":
        raise HTTPException(400, "Already deleted")
    await db.services.update_one(
        {"service_id": service_id, "clinic_id": flt["clinic_id"]},
        {"$set": {"status": "deleted", "deleted_at": utcnow(),
                  "previous_status": existing.get("status"), "updated_at": utcnow()}},
    )
    await log_audit(actor_user_id=user["user_id"], action="service_delete",
                    clinic_id=existing["clinic_id"], entity_type="service", entity_id=service_id)
    return {"ok": True}


@router.post("/services-x/{service_id}/restore")
async def restore_service(service_id: str,
                           user=Depends(require_permission("services.restore"))):
    flt = _scope_filter(user)
    existing = await db.services.find_one({**flt, "service_id": service_id}, {"_id": 0})
    if not existing or existing.get("status") != "deleted":
        raise HTTPException(400, "Service not deleted")
    restore_to = existing.get("previous_status") or "active"
    await db.services.update_one({"service_id": service_id, "clinic_id": flt["clinic_id"]},
                                  {"$set": {"status": restore_to, "deleted_at": None, "updated_at": utcnow()}})
    await log_audit(actor_user_id=user["user_id"], action="service_restore",
                    clinic_id=existing["clinic_id"], entity_type="service", entity_id=service_id)
    return {"ok": True}


@router.post("/services-x/bulk")
async def bulk_service_action(payload: BulkServiceInput,
                                user=Depends(require_permission("services.bulk_actions"))):
    if payload.action not in ("activate", "deactivate", "soft_delete", "restore"):
        raise HTTPException(400, "Invalid action")
    if not payload.service_ids or len(payload.service_ids) > 200:
        raise HTTPException(400, "Invalid count")
    flt = _scope_filter(user)
    results: dict = {"ok": [], "failed": []}
    for sid in payload.service_ids:
        try:
            s = await db.services.find_one({**flt, "service_id": sid}, {"_id": 0})
            if not s:
                results["failed"].append({"service_id": sid, "error": "not_found"})
                continue
            new_status = {"activate": "active", "deactivate": "inactive",
                          "soft_delete": "deleted", "restore": s.get("previous_status") or "active"}[payload.action]
            extra = {}
            if payload.action == "soft_delete":
                extra = {"deleted_at": utcnow(), "previous_status": s.get("status")}
            elif payload.action == "restore":
                extra = {"deleted_at": None}
            await db.services.update_one({"service_id": sid, "clinic_id": flt["clinic_id"]},
                                          {"$set": {"status": new_status, "updated_at": utcnow(), **extra}})
            await log_audit(actor_user_id=user["user_id"], action=f"service_bulk_{payload.action}",
                            clinic_id=s["clinic_id"], entity_type="service", entity_id=sid,
                            metadata={"bulk": True, "reason": payload.reason})
            results["ok"].append(sid)
        except Exception as e:  # noqa: BLE001
            results["failed"].append({"service_id": sid, "error": str(e)})
    return results


# -------------------- DOCTOR-SERVICE ASSIGNMENTS --------------------
@router.get("/services-x/{service_id}/doctors")
async def list_service_doctors(service_id: str,
                                user=Depends(require_permission("doctor_services.view"))):
    flt = _scope_filter(user)
    rows = await db.doctor_services.find(
        {**flt, "service_id": service_id}, {"_id": 0}).to_list(200)
    doctor_ids = [a["doctor_id"] for a in rows]
    doctors_map = {}
    if doctor_ids:
        async for d in db.doctors.find(
            {"doctor_id": {"$in": doctor_ids}, "clinic_id": flt["clinic_id"]},
            {"_id": 0, "doctor_id": 1, "name": 1, "specialization": 1, "consultation_fee": 1,
             "default_consultation_duration": 1, "profile_image_path": 1, "status": 1},
        ):
            doctors_map[d["doctor_id"]] = d
    for r in rows:
        r["doctor"] = doctors_map.get(r["doctor_id"])
    return rows


@router.post("/services-x/{service_id}/doctors")
async def assign_doctor(service_id: str, payload: DoctorServiceInput,
                         user=Depends(require_permission("doctor_services.assign"))):
    flt = _scope_filter(user)
    svc = await db.services.find_one({**flt, "service_id": service_id}, {"_id": 0})
    if not svc:
        raise HTTPException(404, "Service not found")
    doc = await db.doctors.find_one({**flt, "doctor_id": payload.doctor_id, "status": {"$ne": "deleted"}}, {"_id": 0})
    if not doc:
        raise HTTPException(404, "Doctor not found")
    existing = await db.doctor_services.find_one(
        {"service_id": service_id, "doctor_id": payload.doctor_id, "clinic_id": flt["clinic_id"]}, {"_id": 0})
    if existing:
        raise HTTPException(400, "Doctor already assigned to this service")
    rid = gen_id("ds")
    rec = {
        "doctor_service_id": rid,
        "clinic_id": flt["clinic_id"], "service_id": service_id, "doctor_id": payload.doctor_id,
        "custom_fee": payload.custom_fee, "custom_duration_minutes": payload.custom_duration_minutes,
        "online_booking_enabled": payload.online_booking_enabled,
        "notes": payload.notes, "status": "active",
        "created_at": utcnow(), "updated_at": utcnow(),
    }
    await db.doctor_services.insert_one(rec.copy())
    await log_audit(actor_user_id=user["user_id"], action="doctor_service_assign",
                    clinic_id=flt["clinic_id"], entity_type="doctor_service", entity_id=rid,
                    description=f"Assigned {doc['name']} to {svc['name']}",
                    metadata={"doctor_id": payload.doctor_id, "service_id": service_id,
                              "custom_fee": payload.custom_fee,
                              "custom_duration_minutes": payload.custom_duration_minutes})
    return rec


@router.patch("/services-x/{service_id}/doctors/{doctor_id}")
async def update_assignment(service_id: str, doctor_id: str, payload: DoctorServiceUpdate,
                             user=Depends(require_permission("doctor_services.edit"))):
    flt = _scope_filter(user)
    existing = await db.doctor_services.find_one(
        {**flt, "service_id": service_id, "doctor_id": doctor_id}, {"_id": 0})
    if not existing:
        raise HTTPException(404, "Assignment not found")
    updates = payload.model_dump(exclude_unset=True)
    if not updates:
        return {"ok": True}
    updates["updated_at"] = utcnow()
    await db.doctor_services.update_one(
        {"doctor_service_id": existing["doctor_service_id"], "clinic_id": flt["clinic_id"]}, {"$set": updates})
    await log_audit(actor_user_id=user["user_id"], action="doctor_service_update",
                    clinic_id=flt["clinic_id"], entity_type="doctor_service",
                    entity_id=existing["doctor_service_id"],
                    metadata={"new_values": updates})
    return {"ok": True}


@router.delete("/services-x/{service_id}/doctors/{doctor_id}")
async def remove_assignment(service_id: str, doctor_id: str,
                             user=Depends(require_permission("doctor_services.remove"))):
    flt = _scope_filter(user)
    r = await db.doctor_services.delete_one(
        {**flt, "service_id": service_id, "doctor_id": doctor_id})
    if r.deleted_count == 0:
        raise HTTPException(404, "Assignment not found")
    await log_audit(actor_user_id=user["user_id"], action="doctor_service_remove",
                    clinic_id=flt["clinic_id"], entity_type="doctor_service",
                    description=f"Removed doctor {doctor_id} from service {service_id}")
    return {"ok": True}


@router.get("/doctor-service/{doctor_id}/services")
async def list_doctor_services(doctor_id: str,
                                user=Depends(require_permission("doctor_services.view"))):
    flt = _scope_filter(user)
    rows = await db.doctor_services.find({**flt, "doctor_id": doctor_id}, {"_id": 0}).to_list(200)
    sids = [r["service_id"] for r in rows]
    svc_map = {}
    if sids:
        async for s in db.services.find(
            {"service_id": {"$in": sids}, "clinic_id": flt["clinic_id"]},
            {"_id": 0, "service_id": 1, "name": 1, "category": 1,
             "duration_minutes": 1, "price": 1, "status": 1, "service_mode": 1},
        ):
            svc_map[s["service_id"]] = s
    for r in rows:
        r["service"] = svc_map.get(r["service_id"])
    return rows

@router.put("/doctor-service/{doctor_id}/services")
async def replace_doctor_services(doctor_id: str, payload: DoctorServicesReplaceInput,
                                  user=Depends(require_permission("doctor_services.assign"))):
    """Replace a doctor's service assignments while preserving existing overrides."""
    flt = _scope_filter(user)
    doctor = await db.doctors.find_one({**flt, "doctor_id": doctor_id, "status": {"$ne": "deleted"}}, {"_id": 0, "name": 1})
    if not doctor:
        raise HTTPException(404, "Doctor not found")
    wanted = list(dict.fromkeys(payload.service_ids))
    valid = await db.services.find({**flt, "service_id": {"$in": wanted}, "status": {"$ne": "deleted"}}, {"_id": 0, "service_id": 1, "name": 1}).to_list(500)
    valid_ids = {s["service_id"] for s in valid}
    invalid = [sid for sid in wanted if sid not in valid_ids]
    if invalid:
        raise HTTPException(422, f"Service not found: {invalid[0]}")
    existing = await db.doctor_services.find({**flt, "doctor_id": doctor_id}, {"_id": 0}).to_list(500)
    existing_by_service = {r["service_id"]: r for r in existing}
    for sid in wanted:
        if sid in existing_by_service:
            continue
        rid = gen_id("ds")
        await db.doctor_services.insert_one({
            "doctor_service_id": rid, "clinic_id": flt["clinic_id"], "service_id": sid,
            "doctor_id": doctor_id, "custom_fee": None, "custom_duration_minutes": None,
            "online_booking_enabled": True, "notes": None, "status": "active",
            "created_at": utcnow(), "updated_at": utcnow(),
        })
        await log_audit(actor_user_id=user["user_id"], action="doctor_service_assign",
                        clinic_id=flt["clinic_id"], entity_type="doctor_service", entity_id=rid,
                        description=f"Assigned service {sid} to {doctor.get('name', doctor_id)}",
                        metadata={"doctor_id": doctor_id, "service_id": sid, "bulk": True})
    removed = [r for sid, r in existing_by_service.items() if sid not in valid_ids.intersection(set(wanted))]
    if removed:
        await db.doctor_services.delete_many({"clinic_id": flt["clinic_id"], "doctor_id": doctor_id,
                                              "service_id": {"$in": [r["service_id"] for r in removed]}})
        for r in removed:
            await log_audit(actor_user_id=user["user_id"], action="doctor_service_remove",
                            clinic_id=flt["clinic_id"], entity_type="doctor_service",
                            entity_id=r["doctor_service_id"], metadata={"doctor_id": doctor_id, "service_id": r["service_id"], "bulk": True})
    return {"ok": True, "service_ids": wanted}
