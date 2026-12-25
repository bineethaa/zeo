from booking_integrity import insert_appointment
"""Phase 4 — Follow-Ups Module.

Endpoints (prefix `/api/clinic/followups-x` to avoid clashing with the legacy
`/api/followups` surface preserved in `encounter_routes.py`):
  GET    /api/clinic/followups-x                     — enriched list with filters/search/sort
  GET    /api/clinic/followups-x/{id}/detail         — full record + patient + doctor + contacts[] + source encounter
  POST   /api/clinic/followups-x                     — create follow-up
  PATCH  /api/clinic/followups-x/{id}                — update fields
  DELETE /api/clinic/followups-x/{id}                — soft delete
  POST   /api/clinic/followups-x/{id}/restore        — restore
  POST   /api/clinic/followups-x/{id}/assign         — assign staff
  POST   /api/clinic/followups-x/{id}/contact        — log contact attempt
  GET    /api/clinic/followups-x/{id}/contacts       — list contact attempts
  PATCH  /api/clinic/followups-x/{id}/contacts/{cid} — edit contact attempt
  DELETE /api/clinic/followups-x/{id}/contacts/{cid} — delete contact attempt
  POST   /api/clinic/followups-x/{id}/complete       — mark completed
  POST   /api/clinic/followups-x/{id}/miss           — mark missed
  POST   /api/clinic/followups-x/{id}/cancel         — cancel
  POST   /api/clinic/followups-x/{id}/convert        — convert to appointment
  POST   /api/clinic/followups-x/bulk                — bulk action
"""
from datetime import date as date_value, datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from typing import Optional, List
from fastapi import APIRouter, HTTPException, Depends, Query
from pydantic import BaseModel
from db import db
from models import gen_id, utcnow
from auth import log_audit
from permissions import require_permission
from clinical_scope import doctor_self_filter
from calendar_sync_worker import enqueue_calendar_sync
from routes.services_module_routes import resolve_duration, resolve_price, requested_slot_is_available, doctor_has_appointment_conflict

router = APIRouter(prefix="/api/clinic/followups-x", tags=["followups-module"])


# Internal status enum (case-insensitive — also tolerates legacy Pending/Scheduled/Completed/Missed)
ALLOWED_STATUSES = {"pending", "contacted", "confirmed_pending_booking", "completed", "missed", "cancelled", "converted_to_appointment", "deleted"}
ALLOWED_PRIORITIES = {"low", "normal", "high", "urgent"}
ALLOWED_CHANNELS = {"phone", "sms", "whatsapp", "email", "in_person", "other"}
ALLOWED_OUTCOMES = {"reached", "no_answer", "voicemail", "wrong_number", "declined", "rescheduled", "other"}


def _scope_filter(user) -> dict:
    cid = user.get("clinic_id")
    if not cid:
        raise HTTPException(400, "User must belong to a clinic")
    return {"clinic_id": cid}


def _norm_status(s: Optional[str]) -> str:
    """Normalize legacy capitalized statuses to lowercase enum."""
    if not s:
        return "pending"
    s = s.lower()
    if s == "scheduled":
        return "converted_to_appointment"
    return s if s in ALLOWED_STATUSES else "pending"


async def _log_source_encounter(followup: dict, actor_user_id: str, action: str,
                                metadata: Optional[dict] = None) -> None:
    encounter_id = followup.get("source_encounter_id") or followup.get("previous_encounter_id")
    if encounter_id:
        await log_audit(actor_user_id=actor_user_id, action=action,
                        clinic_id=followup.get("clinic_id"), entity_type="encounter",
                        entity_id=encounter_id,
                        metadata={"followup_id": followup.get("followup_id"), **(metadata or {})})


async def _validate_target_date(value: str, clinic_id: str) -> str:
    try:
        target = date_value.fromisoformat(value)
    except (TypeError, ValueError):
        raise HTTPException(422, "Target date must use YYYY-MM-DD")
    clinic = await db.clinics.find_one({"clinic_id": clinic_id}, {"_id": 0, "timezone": 1}) or {}
    try:
        local_today = datetime.now(ZoneInfo(clinic.get("timezone") or "Asia/Kolkata")).date()
    except ZoneInfoNotFoundError:
        local_today = datetime.now(ZoneInfo("Asia/Kolkata")).date()
    if target < local_today:
        raise HTTPException(422, "Target date cannot be in the past")
    return target.isoformat()


# -------------------- INPUT MODELS --------------------
class FollowUpCreate(BaseModel):
    patient_id: str
    doctor_id: str
    due_date: Optional[str] = None  # derived from the selected branch-local slot
    reason: str
    priority: str = "normal"
    notes: Optional[str] = None
    assigned_to: Optional[str] = None  # user_id of staff handling this
    source_encounter_id: Optional[str] = None
    source_appointment_id: Optional[str] = None
    treatment_chain_id: Optional[str] = None
    service_id: Optional[str] = None
    appointment_datetime: Optional[str] = None
    consultation_mode: Optional[str] = None
    patient_confirmed: bool = False
    confirmation_channel: str = "in_person"


class FollowUpUpdate(BaseModel):
    due_date: Optional[str] = None
    reason: Optional[str] = None
    priority: Optional[str] = None
    notes: Optional[str] = None
    assigned_to: Optional[str] = None
    doctor_id: Optional[str] = None


class AssignInput(BaseModel):
    assigned_to: str


class ContactInput(BaseModel):
    channel: str  # phone/sms/whatsapp/email/in_person/other
    outcome: str  # reached/no_answer/voicemail/wrong_number/declined/rescheduled/other
    notes: Optional[str] = None
    attempted_at: Optional[str] = None  # ISO; defaults to now


class ContactUpdate(BaseModel):
    channel: Optional[str] = None
    outcome: Optional[str] = None
    notes: Optional[str] = None


class StatusActionInput(BaseModel):
    reason: Optional[str] = None


class ConvertInput(BaseModel):
    appointment_datetime: str  # ISO
    service_id: str
    notes: Optional[str] = None
    consultation_mode: Optional[str] = None


class ConfirmInput(BaseModel):
    channel: str = "phone"
    notes: Optional[str] = None


class BulkInput(BaseModel):
    followup_ids: List[str]
    action: str  # mark_completed | mark_missed | cancel | restore | soft_delete | assign
    reason: str = "Bulk follow-up action"
    assigned_to: Optional[str] = None  # for assign action


# -------------------- HOOK (called from encounter close) --------------------
async def create_followup_from_encounter(encounter: dict, due_in_days: int, reason: str,
                                          priority: str = "normal", assigned_to: Optional[str] = None,
                                          actor_user_id: Optional[str] = None) -> Optional[str]:
    """Helper used by the encounter close flow to auto-create a follow-up.
    Returns the new followup_id or None on validation failure."""
    if not encounter:
        return None
    clinic = await db.clinics.find_one({"clinic_id": encounter["clinic_id"]}, {"_id": 0, "timezone": 1}) or {}
    try:
        local_today = datetime.now(ZoneInfo(clinic.get("timezone") or "Asia/Kolkata")).date()
    except ZoneInfoNotFoundError:
        local_today = datetime.now(ZoneInfo("Asia/Kolkata")).date()
    try:
        due = (local_today + timedelta(days=int(due_in_days or 7))).isoformat()
    except Exception:
        due = (local_today + timedelta(days=7)).isoformat()
    fid = gen_id("fu")
    doc = {
        "followup_id": fid,
        "clinic_id": encounter["clinic_id"],
        "patient_id": encounter["patient_id"],
        "doctor_id": encounter["doctor_id"],
        "due_date": due,
        "recommended_date": due,  # legacy field for old callers
        "reason": reason or "Routine follow-up",
        "priority": priority if priority in ALLOWED_PRIORITIES else "normal",
        "notes": None,
        "assigned_to": assigned_to,
        "source_encounter_id": encounter.get("encounter_id"),
        "treatment_chain_id": encounter.get("treatment_chain_id"),
        "status": "pending",
        "contact_attempts_count": 0,
        "created_at": utcnow(),
        "updated_at": utcnow(),
        "created_by": actor_user_id or "system",
        "auto_created": True,
    }
    await db.followups.insert_one(doc.copy())
    await log_audit(actor_user_id=actor_user_id or "system", action="followup_auto_create",
                    clinic_id=encounter["clinic_id"], entity_type="followup", entity_id=fid,
                    description=f"Auto-created follow-up from encounter {encounter.get('encounter_id')}",
                    metadata={"due_date": due, "reason": reason})
    await _log_source_encounter(doc, actor_user_id or "system", "followup_auto_create",
                                {"target_date": due})
    return fid


# -------------------- LIST --------------------
@router.get("/my-today")
async def my_today(
    limit: int = 5,
    user=Depends(require_permission("followups.view")),
):
    """Top-N pending/contacted follow-ups for the requesting user (doctor or clinic_admin).
    Doctor: scoped to their own doctor_id. Clinic admin: all clinic follow-ups.
    Sorted: overdue first → priority (urgent>high>normal>low) → due_date asc."""
    flt = _scope_filter(user)
    flt["status"] = {"$in": ["pending", "contacted", "Pending"]}
    if user.get("role") == "doctor":
        prof = await db.doctors.find_one({"user_id": user["user_id"]}, {"_id": 0, "doctor_id": 1})
        if not prof:
            return []
        flt["doctor_id"] = prof["doctor_id"]
    today = datetime.now(timezone.utc).date().isoformat()
    prio_weight = {"urgent": 0, "high": 1, "normal": 2, "low": 3}
    rows = await db.followups.find(flt, {"_id": 0}).to_list(500)
    # Sort in Python (overdue first, then priority, then due_date)
    def keyf(r):
        due = r.get("due_date") or r.get("recommended_date") or "9999-12-31"
        return (0 if due < today else 1, prio_weight.get(r.get("priority", "normal"), 2), due)
    rows.sort(key=keyf)
    rows = rows[:max(1, min(int(limit), 20))]
    # Enrich
    pids = list({r.get("patient_id") for r in rows if r.get("patient_id")})
    pmap = {}
    if pids:
        async for p in db.patients.find({"patient_id": {"$in": pids}},
                                          {"_id": 0, "patient_id": 1, "name": 1, "phone": 1}):
            pmap[p["patient_id"]] = p
    for r in rows:
        r["status"] = _norm_status(r.get("status"))
        if not r.get("due_date") and r.get("recommended_date"):
            r["due_date"] = r["recommended_date"]
        r["patient"] = pmap.get(r.get("patient_id"))
        r["is_overdue"] = bool(r.get("due_date") and r["due_date"] < today)
    return rows


# -------------------- LIST --------------------
@router.get("")
async def list_followups(
    user=Depends(require_permission("followups.view")),
    q: Optional[str] = None,
    status_filter: Optional[str] = None,
    priority: Optional[str] = None,
    patient_id: Optional[str] = None,
    doctor_id: Optional[str] = None,
    assigned_to: Optional[str] = None,
    due_window: Optional[str] = None,  # overdue | today | week | month
    include_deleted: bool = False,
    sort_by: str = "due_date",
    sort_dir: int = 1,
    limit: int = 500,
):
    flt = _scope_filter(user)
    status_clauses: list = []
    if not include_deleted:
        status_clauses.append({"status": {"$nin": ["deleted"]}})
    if status_filter:
        status_clauses.append({"status": _norm_status(status_filter)})
    if priority:
        flt["priority"] = priority
    if patient_id:
        flt["patient_id"] = patient_id
    if doctor_id:
        flt["doctor_id"] = doctor_id
    if assigned_to:
        flt["assigned_to"] = assigned_to

    today = datetime.now(timezone.utc).date().isoformat()
    if due_window == "overdue":
        flt["due_date"] = {"$lt": today}
        status_clauses.append({"status": {"$in": ["pending", "contacted"]}})
    elif due_window == "today":
        flt["due_date"] = today
    elif due_window == "week":
        wk = (datetime.now(timezone.utc).date() + timedelta(days=7)).isoformat()
        flt["due_date"] = {"$gte": today, "$lte": wk}
    elif due_window == "month":
        mo = (datetime.now(timezone.utc).date() + timedelta(days=30)).isoformat()
        flt["due_date"] = {"$gte": today, "$lte": mo}

    if status_clauses:
        flt["$and"] = status_clauses

    if q:
        import re as _re
        rx = {"$regex": _re.escape(q.strip())[:200], "$options": "i"}
        flt["$or"] = [{"reason": rx}, {"notes": rx}]

    allowed_sort = {"due_date", "priority", "status", "created_at", "updated_at"}
    sf = sort_by if sort_by in allowed_sort else "due_date"
    rows = await db.followups.find(flt, {"_id": 0}).sort(sf, sort_dir).limit(limit).to_list(limit)

    # Enrich with patient + doctor + last contact
    pids = list({r.get("patient_id") for r in rows if r.get("patient_id")})
    dids = list({r.get("doctor_id") for r in rows if r.get("doctor_id")})
    pmap, dmap = {}, {}
    if pids:
        async for p in db.patients.find({"patient_id": {"$in": pids}},
                                          {"_id": 0, "patient_id": 1, "name": 1, "phone": 1, "email": 1}):
            pmap[p["patient_id"]] = p
    if dids:
        async for d in db.doctors.find({"doctor_id": {"$in": dids}},
                                         {"_id": 0, "doctor_id": 1, "name": 1, "specialization": 1}):
            dmap[d["doctor_id"]] = d
    for r in rows:
        r["status"] = _norm_status(r.get("status"))
        r["patient"] = pmap.get(r.get("patient_id"))
        r["doctor"] = dmap.get(r.get("doctor_id"))
        if not r.get("due_date") and r.get("recommended_date"):
            r["due_date"] = r["recommended_date"]
        # last contact attempt
        last = await db.followup_contact_attempts.find_one(
            {"followup_id": r["followup_id"]}, {"_id": 0},
            sort=[("attempted_at", -1)],
        )
        r["last_contact"] = last
    return rows


# -------------------- CREATE --------------------
@router.post("")
async def create_followup(payload: FollowUpCreate,
                           user=Depends(require_permission("followups.create"))):
    cid = _scope_filter(user)["clinic_id"]
    await doctor_self_filter(db, user, payload.doctor_id)
    if payload.patient_confirmed and (not payload.service_id or not payload.appointment_datetime):
        raise HTTPException(422, "Select a service and an available doctor slot to schedule the follow-up")
    if payload.confirmation_channel not in ALLOWED_CHANNELS:
        raise HTTPException(422, "Invalid confirmation channel")
    # Validate patient + doctor scope
    p = await db.patients.find_one({"patient_id": payload.patient_id, "clinic_id": cid}, {"_id": 0})
    if not p:
        raise HTTPException(404, "Patient not found")
    d = await db.doctors.find_one({"doctor_id": payload.doctor_id, "clinic_id": cid}, {"_id": 0})
    if not d:
        raise HTTPException(404, "Doctor not found")
    if payload.priority not in ALLOWED_PRIORITIES:
        raise HTTPException(400, "Invalid priority")
    requested = None
    if payload.patient_confirmed:
        try:
            requested = datetime.fromisoformat(payload.appointment_datetime.replace("Z", "+00:00"))
            if requested.tzinfo is None or requested <= datetime.now(timezone.utc):
                raise ValueError
        except ValueError:
            raise HTTPException(422, "Choose a future doctor availability slot with a timezone")
        if not await requested_slot_is_available(payload.doctor_id, payload.service_id, cid, requested, strict_assignment=True):
            raise HTTPException(409, "Selected appointment slot is no longer available")
    elif payload.appointment_datetime:
        raise HTTPException(422, "Unconfirmed reminders use a due date, not an appointment slot")
    if payload.source_encounter_id:
        encounter = await db.encounters.find_one({"encounter_id": payload.source_encounter_id,
            "clinic_id": cid, "patient_id": payload.patient_id}, {"_id": 0})
        if not encounter:
            raise HTTPException(404, "Source encounter not found for this patient")
    if payload.treatment_chain_id:
        # Preserve same-organization continuity across branch patient records.
        from identity import patient_ids_for_identity
        identity, patient_ids = await patient_ids_for_identity(payload.patient_id)
        branch = await db.clinics.find_one({"clinic_id": cid}, {"_id": 0}) or {}
        scope = [{"clinic_id": cid}]
        if branch.get("organization_id"):
            scope.append({"organization_id": branch["organization_id"]})
        identities = [{"patient_id": {"$in": patient_ids}}]
        if identity.get("global_patient_id"):
            identities.append({"global_patient_id": identity["global_patient_id"]})
        chain = await db.treatment_chains.find_one({"chain_id": payload.treatment_chain_id,
            "$and": [{"$or": scope}, {"$or": identities}]}, {"_id": 0})
        if not chain:
            raise HTTPException(404, "Treatment chain not found for this patient")
    clinic = await db.clinics.find_one({"clinic_id": cid}, {"_id": 0, "timezone": 1}) or {}
    try:
        tz = ZoneInfo(clinic.get("timezone") or "Asia/Kolkata")
    except ZoneInfoNotFoundError:
        tz = ZoneInfo("Asia/Kolkata")
    if requested:
        due_date = requested.astimezone(tz).date().isoformat()
    else:
        try:
            due = datetime.strptime(payload.due_date or "", "%Y-%m-%d").date()
            if due < datetime.now(tz).date(): raise ValueError
            due_date = due.isoformat()
        except ValueError:
            raise HTTPException(422, "Choose a reminder date today or later")
    fid = gen_id("fu")
    doc = {
        "followup_id": fid,
        "clinic_id": cid,
        "patient_id": payload.patient_id,
        "doctor_id": payload.doctor_id,
        "due_date": due_date,
        "recommended_date": due_date,  # legacy mirror
        "reason": payload.reason,
        "priority": payload.priority,
        "notes": payload.notes,
        "assigned_to": payload.assigned_to,
        "source_encounter_id": payload.source_encounter_id,
        "source_appointment_id": payload.source_appointment_id,
        "treatment_chain_id": payload.treatment_chain_id,
        "status": "confirmed_pending_booking" if requested else "pending",
        "confirmed_at": utcnow() if requested else None, "confirmed_by": user["user_id"] if requested else None,
        "confirmation_channel": payload.confirmation_channel if requested else None,
        "appointment_datetime": requested.isoformat() if requested else None, "service_id": payload.service_id,
        "contact_attempts_count": 0,
        "auto_created": False,
        "created_by": user["user_id"],
        "created_at": utcnow(),
        "updated_at": utcnow(),
    }
    await db.followups.insert_one(doc.copy())
    if not requested:
        await log_audit(actor_user_id=user["user_id"], action="followup_create", clinic_id=cid,
                        entity_type="followup", entity_id=fid, description="Unconfirmed follow-up reminder created; no slot reserved")
        await _log_source_encounter(doc, user["user_id"], "followup_create", {"target_date": due_date})
        return doc
    try:
        booked = await convert_to_appointment(fid, ConvertInput(
            appointment_datetime=requested.isoformat(), service_id=payload.service_id,
            notes=payload.notes, consultation_mode=payload.consultation_mode), user)
    except Exception:
        # Remove only this unbooked new draft. Never delete a booked follow-up.
        await db.followups.delete_one({"followup_id": fid, "clinic_id": cid, "status": "confirmed_pending_booking"})
        raise
    await log_audit(actor_user_id=user["user_id"], action="followup_create",
                    clinic_id=cid, entity_type="followup", entity_id=fid,
                    description=f"Scheduled follow-up for {p['name']} (due {due_date})")
    await _log_source_encounter(doc, user["user_id"], "followup_create", {"target_date": due_date})
    return {**doc, "status": "converted_to_appointment", "appointment_id": booked["appointment_id"],
            "converted_to_appointment_id": booked["appointment_id"]}


# -------------------- DETAIL --------------------
@router.get("/{followup_id}/detail")
async def followup_detail(followup_id: str,
                           user=Depends(require_permission("followups.view"))):
    flt = _scope_filter(user)
    fu = await db.followups.find_one({**flt, "followup_id": followup_id}, {"_id": 0})
    if not fu:
        raise HTTPException(404, "Follow-up not found")
    fu["status"] = _norm_status(fu.get("status"))
    if not fu.get("due_date") and fu.get("recommended_date"):
        fu["due_date"] = fu["recommended_date"]
    patient = await db.patients.find_one({"patient_id": fu["patient_id"]}, {"_id": 0})
    doctor = await db.doctors.find_one({"doctor_id": fu["doctor_id"]}, {"_id": 0})
    encounter = None
    if fu.get("source_encounter_id"):
        encounter = await db.encounters.find_one({"encounter_id": fu["source_encounter_id"]}, {"_id": 0})
    appointment = None
    if fu.get("appointment_id") or fu.get("converted_to_appointment_id"):
        aid = fu.get("converted_to_appointment_id") or fu.get("appointment_id")
        appointment = await db.appointments.find_one({"appointment_id": aid}, {"_id": 0})
    contacts = await db.followup_contact_attempts.find(
        {"followup_id": followup_id}, {"_id": 0}).sort("attempted_at", -1).to_list(200)
    activity = await db.audit_logs.find(
        {"entity_type": "followup", "entity_id": followup_id}, {"_id": 0},
    ).sort("created_at", -1).limit(20).to_list(20)
    return {**fu, "patient": patient, "doctor": doctor,
            "encounter": encounter, "appointment": appointment,
            "contacts": contacts, "activity": activity}


# -------------------- UPDATE --------------------
@router.patch("/{followup_id}")
async def update_followup(followup_id: str, payload: FollowUpUpdate,
                           user=Depends(require_permission("followups.edit"))):
    flt = _scope_filter(user)
    existing = await db.followups.find_one({**flt, "followup_id": followup_id}, {"_id": 0})
    if not existing:
        raise HTTPException(404, "Not found")
    updates = payload.model_dump(exclude_unset=True)
    if existing.get("appointment_id") or existing.get("converted_to_appointment_id"):
        if any(key in updates and updates[key] != existing.get(key) for key in ("due_date", "doctor_id")):
            raise HTTPException(409, "Reschedule the linked appointment using an available doctor slot; do not edit its date directly")
    if not updates:
        return {"ok": True, "no_changes": True}
    if "priority" in updates and updates["priority"] not in ALLOWED_PRIORITIES:
        raise HTTPException(400, "Invalid priority")
    if "due_date" in updates:
        updates["due_date"] = await _validate_target_date(updates["due_date"], flt["clinic_id"])
        updates["recommended_date"] = updates["due_date"]  # keep legacy in sync
    updates["updated_at"] = utcnow()
    updates["updated_by"] = user["user_id"]
    await db.followups.update_one({"followup_id": followup_id}, {"$set": updates})
    await log_audit(actor_user_id=user["user_id"], action="followup_update",
                    clinic_id=existing["clinic_id"], entity_type="followup", entity_id=followup_id,
                    metadata={"new_values": updates})
    return {"ok": True}


# -------------------- SOFT DELETE + RESTORE --------------------
@router.delete("/{followup_id}")
async def soft_delete(followup_id: str,
                       user=Depends(require_permission("followups.delete"))):
    flt = _scope_filter(user)
    existing = await db.followups.find_one({**flt, "followup_id": followup_id}, {"_id": 0})
    if not existing:
        raise HTTPException(404, "Not found")
    if existing.get("status") == "deleted":
        raise HTTPException(400, "Already deleted")
    await db.followups.update_one(
        {"followup_id": followup_id},
        {"$set": {"status": "deleted", "previous_status": _norm_status(existing.get("status")),
                  "deleted_at": utcnow(), "updated_at": utcnow()}},
    )
    await log_audit(actor_user_id=user["user_id"], action="followup_delete",
                    clinic_id=existing["clinic_id"], entity_type="followup", entity_id=followup_id)
    return {"ok": True}


@router.post("/{followup_id}/restore")
async def restore(followup_id: str,
                   user=Depends(require_permission("followups.restore"))):
    flt = _scope_filter(user)
    existing = await db.followups.find_one({**flt, "followup_id": followup_id}, {"_id": 0})
    if not existing or existing.get("status") != "deleted":
        raise HTTPException(400, "Not deleted")
    restore_to = existing.get("previous_status") or "pending"
    await db.followups.update_one({"followup_id": followup_id},
                                    {"$set": {"status": restore_to, "deleted_at": None,
                                              "updated_at": utcnow()}})
    await log_audit(actor_user_id=user["user_id"], action="followup_restore",
                    clinic_id=existing["clinic_id"], entity_type="followup", entity_id=followup_id)
    return {"ok": True}


# -------------------- ASSIGN --------------------
@router.post("/{followup_id}/assign")
async def assign(followup_id: str, payload: AssignInput,
                  user=Depends(require_permission("followups.assign_staff"))):
    flt = _scope_filter(user)
    existing = await db.followups.find_one({**flt, "followup_id": followup_id}, {"_id": 0})
    if not existing:
        raise HTTPException(404, "Not found")
    # Validate assignee exists in same clinic
    u = await db.users.find_one({"user_id": payload.assigned_to, "clinic_id": flt["clinic_id"]}, {"_id": 0})
    if not u:
        raise HTTPException(404, "Assignee not found in clinic")
    await db.followups.update_one(
        {"followup_id": followup_id},
        {"$set": {"assigned_to": payload.assigned_to, "updated_at": utcnow()}},
    )
    await log_audit(actor_user_id=user["user_id"], action="followup_assign",
                    clinic_id=existing["clinic_id"], entity_type="followup", entity_id=followup_id,
                    metadata={"assigned_to": payload.assigned_to, "assignee_name": u.get("name")})
    return {"ok": True}


# -------------------- CONTACT ATTEMPTS --------------------
@router.get("/{followup_id}/contacts")
async def list_contacts(followup_id: str,
                          user=Depends(require_permission("followup_contacts.view"))):
    flt = _scope_filter(user)
    fu = await db.followups.find_one({**flt, "followup_id": followup_id}, {"_id": 0})
    if not fu:
        raise HTTPException(404, "Not found")
    await doctor_self_filter(db, user, fu["doctor_id"])
    rows = await db.followup_contact_attempts.find(
        {"followup_id": followup_id}, {"_id": 0}).sort("attempted_at", -1).to_list(200)
    return rows


@router.post("/{followup_id}/contact")
async def log_contact(followup_id: str, payload: ContactInput,
                       user=Depends(require_permission("followups.contact_patient"))):
    flt = _scope_filter(user)
    fu = await db.followups.find_one({**flt, "followup_id": followup_id}, {"_id": 0})
    if not fu:
        raise HTTPException(404, "Not found")
    if payload.channel not in ALLOWED_CHANNELS:
        raise HTTPException(400, "Invalid channel")
    if payload.outcome not in ALLOWED_OUTCOMES:
        raise HTTPException(400, "Invalid outcome")
    cid = gen_id("fuc")
    attempted = payload.attempted_at or utcnow()
    rec = {
        "contact_id": cid, "followup_id": followup_id, "clinic_id": flt["clinic_id"],
        "channel": payload.channel, "outcome": payload.outcome, "notes": payload.notes,
        "attempted_at": attempted, "attempted_by": user["user_id"], "created_at": utcnow(),
    }
    await db.followup_contact_attempts.insert_one(rec.copy())
    # Bump count + bump status to "contacted" if it was "pending"
    upd: dict = {"$inc": {"contact_attempts_count": 1},
                 "$set": {"last_contact_at": attempted, "last_contact_outcome": payload.outcome,
                          "updated_at": utcnow()}}
    if _norm_status(fu.get("status")) == "pending":
        upd["$set"]["status"] = "contacted"
    await db.followups.update_one({"followup_id": followup_id}, upd)
    await log_audit(actor_user_id=user["user_id"], action="followup_contact",
                    clinic_id=flt["clinic_id"], entity_type="followup", entity_id=followup_id,
                    metadata={"channel": payload.channel, "outcome": payload.outcome,
                              "contact_id": cid})
    await _log_source_encounter(fu, user["user_id"], "followup_contact",
                                {"channel": payload.channel, "outcome": payload.outcome})
    return rec


@router.patch("/{followup_id}/contacts/{contact_id}")
async def update_contact(followup_id: str, contact_id: str, payload: ContactUpdate,
                          user=Depends(require_permission("followup_contacts.edit"))):
    flt = _scope_filter(user)
    existing = await db.followup_contact_attempts.find_one(
        {"contact_id": contact_id, "followup_id": followup_id, "clinic_id": flt["clinic_id"]},
        {"_id": 0})
    if not existing:
        raise HTTPException(404, "Contact attempt not found")
    updates = payload.model_dump(exclude_unset=True)
    if "channel" in updates and updates["channel"] not in ALLOWED_CHANNELS:
        raise HTTPException(400, "Invalid channel")
    if "outcome" in updates and updates["outcome"] not in ALLOWED_OUTCOMES:
        raise HTTPException(400, "Invalid outcome")
    updates["updated_at"] = utcnow()
    await db.followup_contact_attempts.update_one({"contact_id": contact_id}, {"$set": updates})
    return {"ok": True}


@router.delete("/{followup_id}/contacts/{contact_id}")
async def delete_contact(followup_id: str, contact_id: str,
                          user=Depends(require_permission("followup_contacts.delete"))):
    flt = _scope_filter(user)
    r = await db.followup_contact_attempts.delete_one(
        {"contact_id": contact_id, "followup_id": followup_id, "clinic_id": flt["clinic_id"]})
    if r.deleted_count == 0:
        raise HTTPException(404, "Not found")
    await db.followups.update_one(
        {"followup_id": followup_id, "contact_attempts_count": {"$gt": 0}},
        {"$inc": {"contact_attempts_count": -1}, "$set": {"updated_at": utcnow()}},
    )
    return {"ok": True}


# -------------------- STATUS TRANSITIONS --------------------
async def _set_status(followup_id: str, user: dict, new_status: str, audit_action: str,
                       extra: Optional[dict] = None, reason: Optional[str] = None):
    flt = _scope_filter(user)
    existing = await db.followups.find_one({**flt, "followup_id": followup_id}, {"_id": 0})
    if not existing:
        raise HTTPException(404, "Not found")
    set_doc = {"status": new_status, "updated_at": utcnow(), **(extra or {})}
    if new_status == "completed":
        set_doc["completed_at"] = utcnow()
    elif new_status == "missed":
        set_doc["missed_at"] = utcnow()
    elif new_status == "cancelled":
        set_doc["cancelled_at"] = utcnow()
        if reason:
            set_doc["cancellation_reason"] = reason
    await db.followups.update_one({"followup_id": followup_id}, {"$set": set_doc})
    await log_audit(actor_user_id=user["user_id"], action=audit_action,
                    clinic_id=existing["clinic_id"], entity_type="followup",
                    entity_id=followup_id, metadata={"reason": reason} if reason else None)
    await _log_source_encounter(existing, user["user_id"], audit_action,
                                {"status": new_status})
    return {"ok": True}


@router.post("/{followup_id}/complete")
async def mark_completed(followup_id: str, payload: StatusActionInput = None,
                          user=Depends(require_permission("followups.mark_completed"))):
    return await _set_status(followup_id, user, "completed", "followup_complete",
                              reason=(payload.reason if payload else None))


@router.post("/{followup_id}/miss")
async def mark_missed(followup_id: str, payload: StatusActionInput = None,
                       user=Depends(require_permission("followups.mark_missed"))):
    return await _set_status(followup_id, user, "missed", "followup_miss",
                              reason=(payload.reason if payload else None))


@router.post("/{followup_id}/cancel")
async def cancel_followup(followup_id: str, payload: StatusActionInput = None,
                           user=Depends(require_permission("followups.cancel"))):
    return await _set_status(followup_id, user, "cancelled", "followup_cancel",
                              reason=(payload.reason if payload else None))


@router.post("/{followup_id}/confirm")
async def confirm_with_patient(followup_id: str, payload: ConfirmInput,
                               user=Depends(require_permission("followups.contact_patient"))):
    flt = _scope_filter(user)
    fu = await db.followups.find_one({**flt, "followup_id": followup_id}, {"_id": 0})
    if not fu:
        raise HTTPException(404, "Follow-up not found")
    if payload.channel not in ALLOWED_CHANNELS:
        raise HTTPException(422, "Invalid confirmation channel")
    if _norm_status(fu.get("status")) in {"converted_to_appointment", "completed", "cancelled", "missed", "deleted"}:
        raise HTTPException(409, "Follow-up is already closed")
    now = utcnow()
    await db.followups.update_one(
        {"followup_id": followup_id, "clinic_id": flt["clinic_id"]},
        {"$set": {"status": "confirmed_pending_booking", "patient_confirmed_at": now,
                  "patient_confirmed_by": user["user_id"], "confirmation_channel": payload.channel,
                  "confirmation_notes": payload.notes, "updated_at": now}},
    )
    await log_audit(actor_user_id=user["user_id"], action="followup_patient_confirmed",
                    clinic_id=flt["clinic_id"], entity_type="followup", entity_id=followup_id,
                    metadata={"channel": payload.channel})
    await _log_source_encounter(fu, user["user_id"], "followup_patient_confirmed",
                                {"channel": payload.channel})
    return {"ok": True, "status": "confirmed_pending_booking"}


# -------------------- CONVERT TO APPOINTMENT --------------------
@router.post("/{followup_id}/convert")
async def convert_to_appointment(followup_id: str, payload: ConvertInput,
                                   user=Depends(require_permission("followups.convert_to_appointment"))):
    flt = _scope_filter(user)
    fu = await db.followups.find_one({**flt, "followup_id": followup_id}, {"_id": 0})
    if not fu:
        raise HTTPException(404, "Not found")
    await doctor_self_filter(db, user, fu["doctor_id"])
    if _norm_status(fu.get("status")) in ("converted_to_appointment", "completed", "cancelled", "missed", "deleted"):
        raise HTTPException(400, f"Follow-up is already {_norm_status(fu.get('status'))}")
    if _norm_status(fu.get("status")) != "confirmed_pending_booking":
        raise HTTPException(409, "Confirm the appointment with the patient before selecting a slot")
    service = await db.services.find_one({"service_id": payload.service_id, "clinic_id": flt["clinic_id"]},
                                            {"_id": 0})
    if not service:
        raise HTTPException(404, "Service not found")
    from routes.appointment_routes import _booking_consultation_mode
    consultation_mode = _booking_consultation_mode(service, payload.consultation_mode)
    duration = await resolve_duration(flt["clinic_id"], fu["doctor_id"], payload.service_id)
    price = await resolve_price(flt["clinic_id"], fu["doctor_id"], payload.service_id)
    try:
        requested = datetime.fromisoformat(payload.appointment_datetime.replace("Z", "+00:00"))
        if requested.tzinfo is None:
            raise ValueError
    except ValueError:
        raise HTTPException(400, "Appointment datetime must include a timezone")
    if requested <= datetime.now(timezone.utc):
        raise HTTPException(422, "Choose a future available slot")
    clinic = await db.clinics.find_one({"clinic_id": flt["clinic_id"]}, {"_id": 0, "timezone": 1}) or {}
    try:
        clinic_tz = ZoneInfo(clinic.get("timezone") or "Asia/Kolkata")
    except ZoneInfoNotFoundError:
        clinic_tz = ZoneInfo("Asia/Kolkata")
    booked_date = requested.astimezone(clinic_tz).date().isoformat()
    if not await requested_slot_is_available(fu["doctor_id"], payload.service_id, flt["clinic_id"], requested, strict_assignment=True):
        raise HTTPException(409, "Selected appointment slot is no longer available")
    if await doctor_has_appointment_conflict(fu["doctor_id"], flt["clinic_id"], requested, duration):
        raise HTTPException(409, "Doctor is already booked at this or another branch")
    claim = await db.followups.update_one(
        {"followup_id": followup_id, "clinic_id": flt["clinic_id"], "status": "confirmed_pending_booking"},
        {"$set": {"status": "booking_in_progress", "booking_claimed_at": utcnow(),
                  "booking_claimed_by": user["user_id"], "updated_at": utcnow()}},
    )
    if claim.modified_count != 1:
        raise HTTPException(409, "This follow-up is already being booked or has been converted")
    appt_id = gen_id("appt")
    appt = {
        "appointment_id": appt_id,
        "clinic_id": flt["clinic_id"],
        "patient_id": fu["patient_id"],
        "doctor_id": fu["doctor_id"],
        "service_id": payload.service_id,
        "consultation_mode": consultation_mode,
        "appointment_datetime": payload.appointment_datetime,
        "duration_minutes": duration,
        "price": price["amount"],
        "price_source": price["source"],
        "status": "Scheduled",
        "source": "followup",
        "notes": payload.notes or f"Converted from follow-up {followup_id}",
        "followup_id": followup_id,
        "treatment_chain_id": fu.get("treatment_chain_id"),
        "created_by": user["user_id"],
        "created_at": utcnow(),
    }
    try:
        await insert_appointment(db, appt)
        finalized = await db.followups.update_one(
            {"followup_id": followup_id, "clinic_id": flt["clinic_id"], "status": "booking_in_progress",
             "booking_claimed_by": user["user_id"]},
            {"$set": {"status": "converted_to_appointment",
                      "converted_to_appointment_id": appt_id,
                      "appointment_id": appt_id,  # legacy mirror
                      "appointment_datetime": requested.isoformat(), "service_id": payload.service_id,
                      "due_date": booked_date, "recommended_date": booked_date,
                      "converted_at": utcnow(), "updated_at": utcnow()},
             "$unset": {"booking_claimed_at": "", "booking_claimed_by": ""}},
        )
        if finalized.modified_count != 1:
            await db.appointments.delete_one({"appointment_id": appt_id, "created_by": user["user_id"]})
            raise HTTPException(409, "Follow-up changed while the appointment was being booked")
    except HTTPException:
        await db.followups.update_one(
            {"followup_id": followup_id, "status": "booking_in_progress", "booking_claimed_by": user["user_id"]},
            {"$set": {"status": "confirmed_pending_booking", "updated_at": utcnow()},
             "$unset": {"booking_claimed_at": "", "booking_claimed_by": ""}},
        )
        raise
    except Exception:
        await db.followups.update_one(
            {"followup_id": followup_id, "status": "booking_in_progress", "booking_claimed_by": user["user_id"]},
            {"$set": {"status": "confirmed_pending_booking", "updated_at": utcnow()},
             "$unset": {"booking_claimed_at": "", "booking_claimed_by": ""}},
        )
        raise
    await log_audit(actor_user_id=user["user_id"], action="followup_convert",
                    clinic_id=flt["clinic_id"], entity_type="followup",
                    entity_id=followup_id,
                    metadata={"appointment_id": appt_id, "service_id": payload.service_id,
                              "appointment_datetime": payload.appointment_datetime})
    await _log_source_encounter(fu, user["user_id"], "followup_convert",
                                {"appointment_id": appt_id})
    await enqueue_calendar_sync(appt_id, "create")
    return {"ok": True, "appointment_id": appt_id, "duration_minutes": duration}


# -------------------- BULK --------------------
@router.post("/bulk")
async def bulk_action(payload: BulkInput,
                       user=Depends(require_permission("followups.bulk_actions"))):
    valid_actions = {"mark_completed", "mark_missed", "cancel", "restore", "soft_delete", "assign"}
    if payload.action not in valid_actions:
        raise HTTPException(400, "Invalid action")
    if not payload.followup_ids or len(payload.followup_ids) > 200:
        raise HTTPException(400, "Invalid count")
    if payload.action == "assign" and not payload.assigned_to:
        raise HTTPException(400, "assigned_to required for assign action")
    flt = _scope_filter(user)
    results: dict = {"ok": [], "failed": []}
    for fid in payload.followup_ids:
        try:
            fu = await db.followups.find_one({**flt, "followup_id": fid}, {"_id": 0})
            if not fu:
                results["failed"].append({"followup_id": fid, "error": "not_found"})
                continue
            if payload.action == "mark_completed":
                await _set_status(fid, user, "completed", "followup_bulk_complete", reason=payload.reason)
            elif payload.action == "mark_missed":
                await _set_status(fid, user, "missed", "followup_bulk_miss", reason=payload.reason)
            elif payload.action == "cancel":
                await _set_status(fid, user, "cancelled", "followup_bulk_cancel", reason=payload.reason)
            elif payload.action == "soft_delete":
                if fu.get("status") == "deleted":
                    results["failed"].append({"followup_id": fid, "error": "already_deleted"})
                    continue
                await db.followups.update_one(
                    {"followup_id": fid},
                    {"$set": {"status": "deleted",
                              "previous_status": _norm_status(fu.get("status")),
                              "deleted_at": utcnow(), "updated_at": utcnow()}},
                )
                await log_audit(actor_user_id=user["user_id"], action="followup_bulk_delete",
                                clinic_id=fu["clinic_id"], entity_type="followup", entity_id=fid,
                                metadata={"bulk": True, "reason": payload.reason})
            elif payload.action == "restore":
                if fu.get("status") != "deleted":
                    results["failed"].append({"followup_id": fid, "error": "not_deleted"})
                    continue
                restore_to = fu.get("previous_status") or "pending"
                await db.followups.update_one(
                    {"followup_id": fid},
                    {"$set": {"status": restore_to, "deleted_at": None, "updated_at": utcnow()}},
                )
                await log_audit(actor_user_id=user["user_id"], action="followup_bulk_restore",
                                clinic_id=fu["clinic_id"], entity_type="followup", entity_id=fid)
            elif payload.action == "assign":
                await db.followups.update_one(
                    {"followup_id": fid},
                    {"$set": {"assigned_to": payload.assigned_to, "updated_at": utcnow()}},
                )
                await log_audit(actor_user_id=user["user_id"], action="followup_bulk_assign",
                                clinic_id=fu["clinic_id"], entity_type="followup", entity_id=fid,
                                metadata={"assigned_to": payload.assigned_to})
            results["ok"].append(fid)
        except HTTPException as e:
            results["failed"].append({"followup_id": fid, "error": e.detail})
        except Exception as e:  # noqa: BLE001
            results["failed"].append({"followup_id": fid, "error": str(e)})
    return results
