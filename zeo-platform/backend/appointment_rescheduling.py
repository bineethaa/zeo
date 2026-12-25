from booking_integrity import insert_appointment
"""Reschedule by retaining history and creating a fresh, bookable appointment."""
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from fastapi import HTTPException
from models import gen_id, utcnow
from appointment_policy import normalize_appointment_status
from routes.services_module_routes import requested_slot_is_available, doctor_has_appointment_conflict
from calendar_sync_worker import enqueue_calendar_sync
from integration_engine import NotificationService
from auth import log_audit
from routes.online_consultations_routes import revoke_meeting


async def replace_appointment(database, existing, user, new_datetime, reason=None):
    if normalize_appointment_status(existing.get("status")) not in {"scheduled", "confirmed"}:
        raise HTTPException(409, "Only unattended Scheduled or Confirmed appointments can be rescheduled")
    try:
        requested = datetime.fromisoformat(new_datetime.replace("Z", "+00:00"))
        if requested.tzinfo is None or requested <= datetime.now(timezone.utc):
            raise ValueError
    except (ValueError, TypeError):
        raise HTTPException(400, "Choose a valid future doctor availability slot")
    cid, aid = existing["clinic_id"], existing["appointment_id"]
    if not await requested_slot_is_available(existing["doctor_id"], existing["service_id"], cid, requested, strict_assignment=True):
        raise HTTPException(409, "Selected appointment slot is no longer available")
    if await doctor_has_appointment_conflict(existing["doctor_id"], cid, requested,
                                            int(existing.get("duration_minutes") or 30), aid):
        raise HTTPException(409, "Doctor is already booked at this or another branch")
    new_id, claim_id = gen_id("appt"), gen_id("reschedule")
    claimed = await database.appointments.update_one(
        {"appointment_id": aid, "clinic_id": cid, "status": existing["status"],
         "replacement_appointment_id": {"$exists": False}, "reschedule_claim_id": {"$exists": False}},
        {"$set": {"reschedule_claim_id": claim_id}},
    )
    if claimed.modified_count != 1:
        raise HTTPException(409, "This appointment changed or is already being rescheduled; refresh the list")
    # Whitelist only booking context; never copy encounters, invoices, payments,
    # check-in state, meeting links or terminal-state timestamps.
    new = {key: existing[key] for key in (
        "clinic_id", "branch_id", "organization_id", "patient_id", "doctor_id", "service_id",
        "consultation_mode", "duration_minutes", "price", "price_source", "source", "notes",
        "priority", "followup_id", "treatment_chain_id",
    ) if key in existing}
    new.update(appointment_id=new_id, appointment_datetime=requested.isoformat(), status="Scheduled",
               rescheduled_from_appointment_id=aid,
               reschedule_root_appointment_id=existing.get("reschedule_root_appointment_id", aid),
               created_at=utcnow(), updated_at=utcnow(), created_by=user["user_id"])
    inserted = False
    try:
        await insert_appointment(database, new.copy(), exclude=aid)
        inserted = True
        result = await database.appointments.update_one(
            {"appointment_id": aid, "clinic_id": cid, "status": existing["status"], "reschedule_claim_id": claim_id},
            {"$set": {"status": "Rescheduled", "replacement_appointment_id": new_id,
                      "rescheduled_at": utcnow(), "rescheduled_by": user["user_id"],
                      "reschedule_reason": reason, "updated_at": utcnow()},
             "$unset": {"reschedule_claim_id": ""}},
        )
        if result.modified_count != 1:
            raise HTTPException(409, "Appointment changed while rescheduling; select the slot again")
    except Exception:
        if inserted:
            await database.appointments.delete_one({"appointment_id": new_id, "rescheduled_from_appointment_id": aid})
        await database.appointments.update_one(
            {"appointment_id": aid, "reschedule_claim_id": claim_id}, {"$unset": {"reschedule_claim_id": ""}},
        )
        raise
    if existing.get("followup_id"):
        clinic = await database.clinics.find_one({"clinic_id": cid}, {"_id": 0, "timezone": 1}) or {}
        try:
            tz = ZoneInfo(clinic.get("timezone") or "Asia/Kolkata")
        except Exception:
            tz = ZoneInfo("Asia/Kolkata")
        due = requested.astimezone(tz).date().isoformat()
        await database.followups.update_one(
            {"followup_id": existing["followup_id"], "clinic_id": cid,
             "$or": [{"appointment_id": aid}, {"converted_to_appointment_id": aid}]},
            {"$set": {"appointment_id": new_id, "converted_to_appointment_id": new_id,
                      "appointment_datetime": requested.isoformat(), "due_date": due,
                      "recommended_date": due, "updated_at": utcnow()}},
        )
    await enqueue_calendar_sync(aid, "cancel")
    await enqueue_calendar_sync(new_id, "create")
    await revoke_meeting(aid, "rescheduled_requires_new_link", user["user_id"])
    await log_audit(actor_user_id=user["user_id"], action="appointment_reschedule", clinic_id=cid,
                    entity_type="appointment", entity_id=aid,
                    metadata={"old": existing["appointment_datetime"], "new": requested.isoformat(),
                              "replacement_appointment_id": new_id, "reason": reason})
    patient = await database.patients.find_one({"patient_id": existing["patient_id"], "clinic_id": cid}, {"_id": 0})
    await NotificationService.send_appointment_update(clinic_id=cid, patient=patient or {},
        appointment_id=new_id, status="Scheduled", appointment_datetime=requested.isoformat())
    return {"ok": True, "status": "Scheduled", "appointment_id": new_id,
            "original_appointment_id": aid, "original_status": "Rescheduled"}
