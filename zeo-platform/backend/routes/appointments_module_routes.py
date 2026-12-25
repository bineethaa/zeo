"""Phase 5 — Appointments rebuild + Common Calendar feed.

`/api/clinic/appointments-x`:
  GET ""                           — rich list with 18 filters + search + sort + pagination
  GET "/{id}/detail"               — enriched record + linked encounter/invoice/followup
  GET "/calendar"                  — events feed for the common calendar (any role with perm)
  PATCH "/{id}"                    — update arbitrary fields (notes, doctor reassign, etc.)
  POST "/{id}/cancel"              — cancel
  POST "/{id}/no-show"             — mark no-show
  POST "/{id}/check-in"            — mark checked in
  POST "/{id}/complete"            — mark completed
  POST "/{id}/reschedule"          — reschedule to new datetime
  POST "/bulk"                     — bulk status / soft-delete actions
"""
from datetime import datetime, timedelta, timezone, date as ddate
from typing import Optional, List
from fastapi import APIRouter, HTTPException, Depends
from pydantic import BaseModel
from db import db
from models import gen_id, utcnow
from auth import log_audit
from permissions import require_permission
from routes.services_module_routes import resolve_duration, resolve_price, doctor_has_appointment_conflict, requested_slot_is_available
from integration_engine import NotificationService
from calendar_sync_worker import enqueue_calendar_sync
from routes.online_consultations_routes import revoke_meeting
from clinical_scope import doctor_self_filter
from appointment_policy import is_terminal_appointment, normalize_appointment_status
from clinic_workspace_scope import clinic_workspace_scope

router = APIRouter(prefix="/api/clinic/appointments-x", tags=["appointments-module"])

ALLOWED_STATUSES = {
    "Scheduled", "Confirmed", "Checked In", "In Consultation",
    "Completed", "Cancelled", "No Show", "Rescheduled", "Expired",
}
TERMINAL = {"Cancelled", "No Show", "Completed", "Rescheduled", "Expired"}


def _scope_filter(user) -> dict:
    return clinic_workspace_scope(user)


async def _doctor_self_filter(user) -> dict:
    """Doctors are scoped to their own doctor_id."""
    return await doctor_self_filter(db, user)


# -------------------- INPUT MODELS --------------------
class ApptUpdate(BaseModel):
    notes: Optional[str] = None
    doctor_id: Optional[str] = None
    service_id: Optional[str] = None
    appointment_datetime: Optional[str] = None
    status: Optional[str] = None
    duration_minutes: Optional[int] = None
    priority: Optional[str] = None
    internal_notes: Optional[str] = None


class StatusActionInput(BaseModel):
    reason: Optional[str] = None


class RescheduleInput(BaseModel):
    new_datetime: str
    reason: Optional[str] = None


class BulkInput(BaseModel):
    appointment_ids: List[str]
    action: str  # cancel | mark_completed | mark_no_show | check_in | soft_delete
    reason: str = "Bulk action"


# -------------------- LIST --------------------
@router.get("")
async def list_appointments(
    user=Depends(require_permission("appointments.view")),
    q: Optional[str] = None,                  # search patient name / phone
    status_filter: Optional[str] = None,
    source: Optional[str] = None,             # online | manual | followup | assistant | public
    doctor_id: Optional[str] = None,
    service_id: Optional[str] = None,
    patient_id: Optional[str] = None,
    date_from: Optional[str] = None,          # YYYY-MM-DD
    date_to: Optional[str] = None,            # YYYY-MM-DD
    payment_status: Optional[str] = None,     # paid | partial | pending | refunded
    has_encounter: Optional[bool] = None,
    is_followup: Optional[bool] = None,       # has followup_id
    slot_window: Optional[str] = None,        # morning | afternoon | evening
    created_by: Optional[str] = None,
    priority: Optional[str] = None,
    include_deleted: bool = False,
    sort_by: str = "appointment_datetime",
    sort_dir: int = 1,
    limit: int = 500,
):
    flt = _scope_filter(user)
    flt.update(await _doctor_self_filter(user))
    status_clauses: list = []
    if not include_deleted:
        status_clauses.append({"status": {"$ne": "Deleted"}})
    if status_filter:
        status_clauses.append({"status": status_filter})
    if source:
        flt["source"] = source
    if doctor_id and user.get("role") != "doctor":
        flt["doctor_id"] = doctor_id
    if service_id:
        flt["service_id"] = service_id
    if patient_id:
        flt["patient_id"] = patient_id
    if priority:
        flt["priority"] = priority
    if created_by:
        flt["created_by"] = created_by
    if is_followup is True:
        flt["followup_id"] = {"$exists": True, "$ne": None}
    elif is_followup is False:
        flt["$or"] = [{"followup_id": {"$exists": False}}, {"followup_id": None}]

    # Date range
    if date_from or date_to:
        rng: dict = {}
        if date_from:
            rng["$gte"] = date_from + "T00:00:00+00:00"
        if date_to:
            rng["$lte"] = date_to + "T23:59:59+00:00"
        flt["appointment_datetime"] = rng

    if status_clauses:
        flt["$and"] = status_clauses

    rows = await db.appointments.find(flt, {"_id": 0}).sort(
        sort_by if sort_by in {"appointment_datetime", "created_at", "status", "duration_minutes"} else "appointment_datetime",
        sort_dir,
    ).limit(limit).to_list(limit)

    # Filter slot_window in Python (hour-based)
    if slot_window:
        def in_window(iso):
            try:
                h = datetime.fromisoformat(iso).astimezone(timezone.utc).hour
            except Exception:
                return False
            return ((slot_window == "morning" and 6 <= h < 12)
                    or (slot_window == "afternoon" and 12 <= h < 17)
                    or (slot_window == "evening" and 17 <= h < 22))
        rows = [r for r in rows if in_window(r.get("appointment_datetime", ""))]

    # Enrich (single round-trip per collection)
    pids = list({r["patient_id"] for r in rows if r.get("patient_id")})
    dids = list({r["doctor_id"] for r in rows if r.get("doctor_id")})
    sids = list({r["service_id"] for r in rows if r.get("service_id")})
    aids = [r["appointment_id"] for r in rows]

    pmap, dmap, smap = {}, {}, {}
    if pids:
        async for p in db.patients.find({"patient_id": {"$in": pids}},
                                          {"_id": 0, "patient_id": 1, "name": 1, "phone": 1, "email": 1}):
            pmap[p["patient_id"]] = p
    if dids:
        async for d in db.doctors.find({"doctor_id": {"$in": dids}},
                                         {"_id": 0, "doctor_id": 1, "name": 1, "specialization": 1}):
            dmap[d["doctor_id"]] = d
    if sids:
        async for s in db.services.find({"service_id": {"$in": sids}},
                                          {"_id": 0, "service_id": 1, "name": 1, "price": 1,
                                           "calendar_color": 1, "color": 1}):
            smap[s["service_id"]] = s

    # Encounter + invoice presence + payment status (batch)
    enc_set = set()
    if aids:
        async for e in db.encounters.find({"appointment_id": {"$in": aids}}, {"_id": 0, "appointment_id": 1}):
            enc_set.add(e["appointment_id"])
    inv_map: dict = {}
    if aids:
        async for i in db.invoices.find({"appointment_id": {"$in": aids}},
                                          {"_id": 0, "appointment_id": 1, "status": 1, "amount": 1, "paid_amount": 1}):
            inv_map[i["appointment_id"]] = i

    out = []
    for r in rows:
        r["patient"] = pmap.get(r.get("patient_id"))
        r["doctor"] = dmap.get(r.get("doctor_id"))
        r["service"] = smap.get(r.get("service_id"))
        r["has_encounter"] = r["appointment_id"] in enc_set
        inv = inv_map.get(r["appointment_id"])
        r["invoice"] = inv
        r["payment_status"] = (inv.get("status").lower() if inv else "none")
        # Apply derived filters
        if has_encounter is True and not r["has_encounter"]:
            continue
        if has_encounter is False and r["has_encounter"]:
            continue
        if payment_status and r["payment_status"] != payment_status.lower():
            continue
        if q:
            ql = q.lower().strip()
            name = (r["patient"] or {}).get("name", "").lower()
            phone = (r["patient"] or {}).get("phone", "")
            if ql not in name and ql not in (phone or ""):
                continue
        out.append(r)
    return out


# -------------------- DETAIL --------------------
@router.get("/{appointment_id}/detail")
async def appointment_detail(appointment_id: str,
                              user=Depends(require_permission("appointments.view"))):
    flt = _scope_filter(user)
    flt.update(await _doctor_self_filter(user))
    appt = await db.appointments.find_one({**flt, "appointment_id": appointment_id}, {"_id": 0})
    if not appt:
        raise HTTPException(404, "Appointment not found")
    patient = await db.patients.find_one({"patient_id": appt["patient_id"]}, {"_id": 0})
    doctor = await db.doctors.find_one({"doctor_id": appt["doctor_id"]}, {"_id": 0})
    service = await db.services.find_one({"service_id": appt["service_id"]}, {"_id": 0})
    encounter = await db.encounters.find_one({"appointment_id": appointment_id}, {"_id": 0})
    invoice = await db.invoices.find_one({"appointment_id": appointment_id}, {"_id": 0})
    followup = None
    if appt.get("followup_id"):
        followup = await db.followups.find_one({"followup_id": appt["followup_id"]}, {"_id": 0})
    activity = await db.audit_logs.find(
        {"entity_type": "appointment", "entity_id": appointment_id}, {"_id": 0},
    ).sort("created_at", -1).limit(20).to_list(20)
    return {**appt, "patient": patient, "doctor": doctor, "service": service,
            "encounter": encounter, "invoice": invoice, "followup": followup,
            "activity": activity}


# -------------------- CALENDAR FEED --------------------
@router.get("/calendar")
async def calendar_feed(
    user=Depends(require_permission("appointments.view_calendar")),
    date_from: Optional[str] = None,  # YYYY-MM-DD
    date_to: Optional[str] = None,
    doctor_id: Optional[str] = None,
    status_filter: Optional[str] = None,
):
    flt = _scope_filter(user)
    flt.update(await _doctor_self_filter(user))
    flt["status"] = {"$ne": "Deleted"}
    if doctor_id and user.get("role") != "doctor":
        flt["doctor_id"] = doctor_id
    if status_filter:
        flt["status"] = status_filter
    if date_from or date_to:
        rng: dict = {}
        if date_from:
            rng["$gte"] = date_from + "T00:00:00+00:00"
        if date_to:
            rng["$lte"] = date_to + "T23:59:59+00:00"
        flt["appointment_datetime"] = rng
    rows = await db.appointments.find(flt, {"_id": 0}).sort("appointment_datetime", 1).to_list(2000)

    # Enrich in batch
    pids = list({r["patient_id"] for r in rows if r.get("patient_id")})
    dids = list({r["doctor_id"] for r in rows if r.get("doctor_id")})
    sids = list({r["service_id"] for r in rows if r.get("service_id")})
    pmap, dmap, smap = {}, {}, {}
    if pids:
        async for p in db.patients.find({"patient_id": {"$in": pids}},
                                          {"_id": 0, "patient_id": 1, "name": 1}):
            pmap[p["patient_id"]] = p
    if dids:
        async for d in db.doctors.find({"doctor_id": {"$in": dids}},
                                         {"_id": 0, "doctor_id": 1, "name": 1, "avatar_color": 1}):
            dmap[d["doctor_id"]] = d
    if sids:
        async for s in db.services.find({"service_id": {"$in": sids}},
                                          {"_id": 0, "service_id": 1, "name": 1, "calendar_color": 1}):
            smap[s["service_id"]] = s
    events = []
    for r in rows:
        s = smap.get(r.get("service_id"))
        d = dmap.get(r.get("doctor_id"))
        p = pmap.get(r.get("patient_id"))
        events.append({
            "id": r["appointment_id"],
            "start": r["appointment_datetime"],
            "duration_minutes": r.get("duration_minutes", 30),
            "title": (p or {}).get("name", "Unknown"),
            "subtitle": (s or {}).get("name", ""),
            "doctor_id": r.get("doctor_id"),
            "doctor_name": (d or {}).get("name", ""),
            "color": (s or {}).get("calendar_color") or "#2090CF",
            "status": r.get("status", "Scheduled"),
            "source": r.get("source"),
        })
    return events


# -------------------- UPDATE --------------------
@router.patch("/{appointment_id}")
async def update_appointment(appointment_id: str, payload: ApptUpdate,
                              user=Depends(require_permission("appointments.edit"))):
    flt = _scope_filter(user)
    flt.update(await _doctor_self_filter(user))
    existing = await db.appointments.find_one({**flt, "appointment_id": appointment_id}, {"_id": 0})
    if not existing:
        raise HTTPException(404, "Not found")
    updates = payload.model_dump(exclude_unset=True)
    if not updates:
        return {"ok": True, "no_changes": True}
    if updates.get("status") == "Rescheduled":
        raise HTTPException(422, "Use reschedule to create a new appointment from an available doctor slot")
    if "appointment_datetime" in updates and updates["appointment_datetime"] != existing.get("appointment_datetime"):
        raise HTTPException(422, "Use reschedule to change the appointment time and preserve its history")
    if user.get("role") == "doctor" and updates.get("doctor_id"):
        await doctor_self_filter(db, user, updates["doctor_id"])
    if is_terminal_appointment(existing.get("status")):
        changing_status = "status" in updates and updates["status"] != existing.get("status")
        allowed_no_show = normalize_appointment_status(existing.get("status")) == "expired" and updates.get("status") == "No Show"
        if (changing_status and not allowed_no_show) or any(key in updates for key in ("doctor_id", "service_id", "appointment_datetime", "duration_minutes")):
            raise HTTPException(409, "A terminal appointment cannot be reopened or rebooked")
    if "status" in updates:
        if updates["status"] not in ALLOWED_STATUSES:
            raise HTTPException(422, "Invalid appointment status")
        if updates["status"] == "Expired" and existing.get("status") != "Expired":
            raise HTTPException(422, "Expired status is applied automatically after the clinic day ends")
        if existing.get("status") == "Expired" and updates["status"] not in {"Expired", "No Show"}:
            raise HTTPException(409, "Expired appointments can only be changed to No Show")
    # If doctor or service changed, recompute duration via priority rule
    if "doctor_id" in updates or "service_id" in updates:
        new_doc_id = updates.get("doctor_id", existing["doctor_id"])
        new_svc_id = updates.get("service_id", existing["service_id"])
        if "duration_minutes" not in updates:
            updates["duration_minutes"] = await resolve_duration(flt["clinic_id"], new_doc_id, new_svc_id)
        price = await resolve_price(flt["clinic_id"], new_doc_id, new_svc_id)
        updates["price"] = price["amount"]
        updates["price_source"] = price["source"]
    if "appointment_datetime" in updates or "doctor_id" in updates or "duration_minutes" in updates:
        try:
            candidate = datetime.fromisoformat(updates.get("appointment_datetime", existing["appointment_datetime"]).replace("Z", "+00:00"))
            if candidate.tzinfo is None:
                raise ValueError
        except Exception:
            raise HTTPException(400, "Invalid timezone-aware appointment datetime")
        if await doctor_has_appointment_conflict(
            updates.get("doctor_id", existing["doctor_id"]), flt["clinic_id"], candidate,
            int(updates.get("duration_minutes", existing.get("duration_minutes") or 30)), appointment_id,
        ):
            raise HTTPException(409, "Doctor is already booked at this or another branch")
    updates["updated_at"] = utcnow()
    updates["updated_by"] = user["user_id"]
    await db.appointments.update_one({"appointment_id": appointment_id}, {"$set": updates})
    latest = await db.appointments.find_one({"appointment_id": appointment_id}, {"_id": 0})
    if latest:
        await enqueue_calendar_sync(appointment_id, "update")
    await log_audit(actor_user_id=user["user_id"], action="appointment_update",
                    clinic_id=existing["clinic_id"], entity_type="appointment",
                    entity_id=appointment_id, metadata={"new_values": updates})
    return {"ok": True}


# -------------------- STATUS TRANSITIONS --------------------
async def _transition(appointment_id: str, user, new_status: str, audit_action: str,
                       reason: Optional[str] = None, extra: Optional[dict] = None):
    flt = _scope_filter(user)
    flt.update(await _doctor_self_filter(user))
    existing = await db.appointments.find_one({**flt, "appointment_id": appointment_id}, {"_id": 0})
    if not existing:
        raise HTTPException(404, "Not found")
    if is_terminal_appointment(existing.get("status")) and not (
        normalize_appointment_status(existing.get("status")) == "expired" and new_status == "No Show"
    ):
        raise HTTPException(400, f"Cannot transition from {existing['status']} → {new_status}")
    set_doc = {"status": new_status, "updated_at": utcnow(), **(extra or {})}
    if reason:
        set_doc[f"{new_status.lower().replace(' ', '_')}_reason"] = reason
    if new_status == "Cancelled":
        set_doc["cancelled_at"] = utcnow()
        set_doc["cancelled_by"] = user["user_id"]
    elif new_status == "No Show":
        set_doc["no_show_at"] = utcnow()
    elif new_status == "Checked In":
        set_doc["checked_in_at"] = utcnow()
        if "checked_in_by" not in set_doc and "checked_in_by" in (extra or {}):
             pass # Already in extra
    elif new_status == "Completed":
        set_doc["completed_at"] = utcnow()
    await db.appointments.update_one({"appointment_id": appointment_id}, {"$set": set_doc})
    latest = await db.appointments.find_one({"appointment_id": appointment_id}, {"_id": 0})
    patient = await db.patients.find_one({"patient_id": existing.get("patient_id")}, {"_id": 0})
    await NotificationService.send_appointment_update(
        clinic_id=existing["clinic_id"],
        patient=patient or {},
        appointment_id=appointment_id,
        status=new_status,
        appointment_datetime=(latest or {}).get("appointment_datetime"),
    )
    if latest:
        await enqueue_calendar_sync(
            appointment_id,
            "cancel" if new_status in {"Cancelled", "No Show"} else "update",
        )
    await log_audit(actor_user_id=user["user_id"], action=audit_action,
                    clinic_id=existing["clinic_id"], entity_type="appointment",
                    entity_id=appointment_id, metadata={"reason": reason} if reason else None)
    return {"ok": True, "status": new_status}


@router.post("/{appointment_id}/cancel")
async def cancel(appointment_id: str, payload: StatusActionInput = None,
                  user=Depends(require_permission("appointments.cancel"))):
    result=await _transition(appointment_id, user, "Cancelled", "appointment_cancel",reason=(payload.reason if payload else None))
    await revoke_meeting(appointment_id,"cancelled",user["user_id"]); return result


@router.post("/{appointment_id}/no-show")
async def no_show(appointment_id: str, payload: StatusActionInput = None,
                   user=Depends(require_permission("appointments.edit"))):
    return await _transition(appointment_id, user, "No Show", "appointment_no_show",
                              reason=(payload.reason if payload else None))


@router.post("/{appointment_id}/check-in")
async def check_in(appointment_id: str,
                    user=Depends(require_permission("appointments.check_in", "reception.checkin"))):
    extra = {
        "checked_in_by": user["user_id"]
    }
    # Check if encounter already exists for this appointment
    flt = _scope_filter(user)
    flt.update(await _doctor_self_filter(user))
    existing = await db.appointments.find_one({**flt, "appointment_id": appointment_id}, {"_id": 0})
    if not existing:
        raise HTTPException(404, "Not found")
    if is_terminal_appointment(existing.get("status")):
        raise HTTPException(409, "This appointment cannot be checked in")

    enc = await db.encounters.find_one({"appointment_id": appointment_id})
    encounter_id = None
    if not enc:
        from uuid import uuid4
        encounter_id = f"enc_{uuid4().hex[:12]}"
        new_enc = {
            "encounter_id": encounter_id,
            "clinic_id": existing["clinic_id"],
            "patient_id": existing["patient_id"],
            "doctor_id": existing["doctor_id"],
            "service_id": existing.get("service_id"),
            "appointment_id": appointment_id,
            "status": "waiting_for_doctor",
            "vitals": {},
            "problems": [],
            "observations_list": [],
            "encounter_datetime": utcnow(),
            "created_at": utcnow(),
            "updated_at": utcnow()
        }
        await db.encounters.insert_one(new_enc)
        extra["encounter_id"] = encounter_id

    return await _transition(appointment_id, user, "Checked In", "appointment_check_in", extra=extra)


@router.post("/{appointment_id}/complete")
async def complete(appointment_id: str, payload: StatusActionInput = None,
                    user=Depends(require_permission("appointments.edit"))):
    return await _transition(appointment_id, user, "Completed", "appointment_complete",
                              reason=(payload.reason if payload else None))


@router.post("/{appointment_id}/reschedule")
async def reschedule(appointment_id: str, payload: RescheduleInput,
                      user=Depends(require_permission("appointments.reschedule"))):
    flt = _scope_filter(user)
    flt.update(await _doctor_self_filter(user))
    existing = await db.appointments.find_one({**flt, "appointment_id": appointment_id}, {"_id": 0})
    if not existing:
        raise HTTPException(404, "Not found")
    if is_terminal_appointment(existing.get("status")):
        raise HTTPException(409, "A terminal appointment cannot be rescheduled")
    from appointment_rescheduling import replace_appointment
    return await replace_appointment(db, existing, user, payload.new_datetime, payload.reason)


# -------------------- BULK --------------------
@router.post("/bulk")
async def bulk(payload: BulkInput,
                user=Depends(require_permission("appointments.bulk_actions"))):
    valid = {"cancel": "Cancelled", "mark_completed": "Completed",
             "mark_no_show": "No Show", "check_in": "Checked In", "soft_delete": "Deleted"}
    if payload.action not in valid:
        raise HTTPException(400, "Invalid action")
    if not payload.appointment_ids or len(payload.appointment_ids) > 200:
        raise HTTPException(400, "Invalid count")
    target_status = valid[payload.action]
    flt = _scope_filter(user)
    results: dict = {"ok": [], "failed": []}
    for aid in payload.appointment_ids:
        try:
            existing = await db.appointments.find_one({**flt, "appointment_id": aid}, {"_id": 0})
            if not existing:
                results["failed"].append({"appointment_id": aid, "error": "not_found"})
                continue
            expired_to_no_show = existing.get("status") == "Expired" and target_status == "No Show"
            if existing.get("status") in TERMINAL and target_status != "Deleted" and not expired_to_no_show:
                results["failed"].append({"appointment_id": aid, "error": f"already_{existing['status']}"})
                continue
            set_doc = {"status": target_status, "updated_at": utcnow()}
            if target_status == "No Show":
                set_doc["no_show_at"] = utcnow()
            if target_status == "Deleted":
                set_doc["previous_status"] = existing.get("status")
                set_doc["deleted_at"] = utcnow()
            await db.appointments.update_one({"appointment_id": aid}, {"$set": set_doc})
            await log_audit(actor_user_id=user["user_id"],
                            action=f"appointment_bulk_{payload.action}",
                            clinic_id=existing["clinic_id"], entity_type="appointment",
                            entity_id=aid, metadata={"reason": payload.reason, "bulk": True})
            results["ok"].append(aid)
        except HTTPException as e:
            results["failed"].append({"appointment_id": aid, "error": e.detail})
        except Exception as e:  # noqa: BLE001
            results["failed"].append({"appointment_id": aid, "error": str(e)})
    return results
