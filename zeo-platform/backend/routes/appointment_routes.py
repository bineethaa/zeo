from booking_integrity import insert_appointment, booking_lock
"""Appointment routes: slot generation, booking, status transitions, calendar."""
from datetime import datetime, timedelta, timezone, time as dtime, date as ddate
from typing import Optional
from fastapi import APIRouter, HTTPException, Depends
from pydantic import BaseModel
from db import db
from models import gen_id, utcnow, AppointmentInput, PublicBookingInput
from auth import get_current_user, require_role, log_audit
from permissions import require_permission
from routes.services_module_routes import get_available_slots, resolve_duration, resolve_price, doctor_has_appointment_conflict, requested_slot_is_available
from integration_engine import NotificationService
from calendar_sync_worker import enqueue_calendar_sync
from routes.online_consultations_routes import revoke_meeting
from clinical_scope import doctor_self_filter
from appointment_policy import is_terminal_appointment, normalize_appointment_status

router = APIRouter(prefix="/api/appointments", tags=["appointments"])


async def _public_booking_resources(clinic_id: str, doctor_id: str, service_id: str):
    """Public booking switches must be checked by APIs, not just the picker."""
    doctor = await db.doctors.find_one(
        {"doctor_id": doctor_id, "clinic_id": clinic_id, "status": "active"}, {"_id": 0})
    service = await db.services.find_one(
        {"service_id": service_id, "clinic_id": clinic_id, "status": "active",
         "online_booking_enabled": True}, {"_id": 0})
    if not doctor or doctor.get("online_booking_enabled", True) is False or not service:
        raise HTTPException(409, "Online booking is unavailable. Contact the clinic for assistance.")
    return doctor, service

def _booking_consultation_mode(service: dict, requested: Optional[str]) -> str:
    configured = service.get("service_mode") or "in_person"
    if configured == "hybrid":
        if requested not in {"in_person", "online"}:
            raise HTTPException(422, "Choose in-person or online consultation for this hybrid service")
        return requested
    if requested and requested != configured:
        raise HTTPException(422, f"This service only supports {configured.replace('_', ' ')} consultation")
    return configured


class PatientAppointmentAction(BaseModel):
    reason: Optional[str] = None


class PatientRescheduleAction(PatientAppointmentAction):
    new_datetime: str


@router.get("/slots")
async def get_slots(
    clinic_id: str,
    doctor_id: str,
    service_id: str,
    date: str,  # YYYY-MM-DD
):
    try:
        d = ddate.fromisoformat(date)
    except Exception:
        raise HTTPException(400, "Invalid date format")
    # strict_assignment=False so manual booking still works when doctor-service
    # row hasn't been created yet (legacy data); the engine still respects schedule,
    # leaves, blocked slots and booked appointments.
    res = await get_available_slots(doctor_id, service_id, d, clinic_id, strict_assignment=False)
    return {"slots": res.get("slots", []), "reason": res.get("reason"),
            "duration_minutes": res.get("duration_minutes")}


@router.get("")
async def list_appointments(
    date: Optional[str] = None,
    doctor_id: Optional[str] = None,
    patient_id: Optional[str] = None,
    user=Depends(get_current_user),
):
    if user["role"] == "super_admin" and not user.get("_impersonated_by"):
        flt = {}
    else:
        flt = {"clinic_id": user.get("clinic_id")}
    flt.update(await doctor_self_filter(db, user, doctor_id))
    if user["role"] == "patient":
        own = await db.patients.find({"user_id": user["user_id"]}, {"_id": 0, "patient_id": 1, "clinic_id": 1}).to_list(1000)
        if patient_id and patient_id not in {p["patient_id"] for p in own}:
            raise HTTPException(403, "Patients can only access their own appointments")
        if not own: return []
        flt = {"$or": [{"patient_id": p["patient_id"], "clinic_id": p["clinic_id"]} for p in own]}
    if patient_id and user["role"] != "patient":
        flt["patient_id"] = patient_id
    if date:
        try:
            d = ddate.fromisoformat(date)
            day_start = datetime.combine(d, dtime(0, 0), tzinfo=timezone.utc).isoformat()
            day_end = (datetime.combine(d, dtime(0, 0), tzinfo=timezone.utc) + timedelta(days=1)).isoformat()
            flt["appointment_datetime"] = {"$gte": day_start, "$lt": day_end}
        except Exception:
            pass
    rows = await db.appointments.find(flt, {"_id": 0}).sort("appointment_datetime", 1).to_list(500)
    # Enrich
    for r in rows:
        row_clinic_id = r.get("clinic_id")
        p = await db.patients.find_one(
            {"patient_id": r.get("patient_id"), "clinic_id": row_clinic_id}, {"_id": 0}) if r.get("patient_id") else None
        d = await db.doctors.find_one(
            {"doctor_id": r.get("doctor_id"), "clinic_id": row_clinic_id}, {"_id": 0}) if r.get("doctor_id") else None
        s = await db.services.find_one(
            {"service_id": r.get("service_id"), "clinic_id": row_clinic_id}, {"_id": 0}) if r.get("service_id") else None
        r["clinic"] = await db.clinics.find_one({"clinic_id": row_clinic_id}, {"_id": 0, "name": 1, "address": 1, "phone": 1})
        r["patient"] = {"name": p["name"], "phone": p.get("phone")} if p else None
        r["doctor"] = {"name": d["name"], "specialization": d.get("specialization")} if d else None
        r["service"] = {"name": s["name"], "price": s.get("price"), "color": s.get("color")} if s else None
    return rows


@router.post("")
async def create_appointment(payload: AppointmentInput, user=Depends(require_permission("appointments.create"))):
    cid = user.get("clinic_id")
    if not cid:
        raise HTTPException(403, "No clinic")
    # patient
    patient_id = payload.patient_id
    if not patient_id and payload.new_patient:
        new = payload.new_patient.model_dump()
        from routes.patients_module_routes import reject_organization_patient_duplicate
        await reject_organization_patient_duplicate(cid, new)
        patient_id = gen_id("pat")
        from organization import tenant_tags
        new_doc = {"patient_id": patient_id, "clinic_id": cid, "created_at": utcnow(),
                   **(await tenant_tags(cid)), **new}
        if new_doc.get("email"):
            new_doc["email"] = new_doc["email"].lower()
        gid = gen_id("gpat")
        new_doc["global_patient_id"] = gid
        await db.global_patients.insert_one({
            "global_patient_id": gid, "canonical_name": new_doc.get("name"),
            "canonical_email": new_doc.get("email"), "canonical_phone": new_doc.get("phone"),
            "verified_user_id": None, "linkage_provenance": "appointment_walk_in",
            "created_at": utcnow(), "updated_at": utcnow(),
        })
        await db.patients.insert_one(new_doc)
    if not patient_id:
        raise HTTPException(400, "Patient required")
    patient = await db.patients.find_one({"patient_id": patient_id, "clinic_id": cid}, {"_id": 0})
    if not patient:
        raise HTTPException(404, "Patient not found in this clinic")
    doctor = await db.doctors.find_one(
        {"doctor_id": payload.doctor_id, "clinic_id": cid, "status": {"$ne": "deleted"}},
        {"_id": 0},
    )
    if not doctor:
        raise HTTPException(404, "Doctor not found in this clinic")
    if user.get("role") == "doctor" and doctor.get("user_id") != user.get("user_id"):
        raise HTTPException(403, "Doctors can only book appointments assigned to themselves")
    service = await db.services.find_one({"service_id": payload.service_id, "clinic_id": cid}, {"_id": 0})
    if not service:
        raise HTTPException(404, "Service not found")
    consultation_mode = _booking_consultation_mode(service, payload.consultation_mode)
    try:
        appointment_dt = datetime.fromisoformat(payload.appointment_datetime.replace("Z", "+00:00"))
        if appointment_dt.tzinfo is None:
            raise ValueError("timezone required")
    except Exception:
        raise HTTPException(400, "Appointment date/time must be a timezone-aware ISO value")
    if appointment_dt <= datetime.now(timezone.utc):
        raise HTTPException(400, "Appointment must be in the future")
    # Slot duration priority: doctor_service.custom > service > doctor default > clinic default > 15
    duration_minutes = await resolve_duration(cid, payload.doctor_id, payload.service_id)
    price = await resolve_price(cid, payload.doctor_id, payload.service_id)
    if not await requested_slot_is_available(payload.doctor_id, payload.service_id, cid, appointment_dt):
        raise HTTPException(409, "Selected appointment slot is no longer available")
    if await doctor_has_appointment_conflict(payload.doctor_id, cid, appointment_dt, duration_minutes):
        raise HTTPException(409, "Doctor is already booked at this or another branch")
    appt_id = gen_id("appt")
    doc = {
        "appointment_id": appt_id,
        "clinic_id": cid,
        "patient_id": patient_id,
        "doctor_id": payload.doctor_id,
        "service_id": payload.service_id,
        "consultation_mode": consultation_mode,
        "appointment_datetime": payload.appointment_datetime,
        "duration_minutes": duration_minutes,
        "price": price["amount"],
        "price_source": price["source"],
        "status": "Confirmed",
        "source": "Receptionist" if user["role"] == "receptionist" else ("Doctor" if user["role"] == "doctor" else "ClinicAdmin"),
        "notes": payload.notes,
        "created_by": user["user_id"],
        "created_at": utcnow(),
    }
    await insert_appointment(db, doc)
    await NotificationService.send_appointment_confirmation(
        clinic_id=cid,
        patient=patient or {},
        appointment_id=appt_id,
        appointment_datetime=payload.appointment_datetime,
        doctor_name=(doctor or {}).get("name"),
        service_name=service.get("name"),
    )
    await enqueue_calendar_sync(appt_id, "create")
    await log_audit(actor_user_id=user["user_id"], action="appointment_create", clinic_id=cid, entity_type="appointment", entity_id=appt_id)
    doc.pop("_id", None)
    return doc


@router.patch("/{appointment_id}/status")
async def update_status(appointment_id: str, status: str, reason: Optional[str] = None, user=Depends(get_current_user)):
    if status == "Rescheduled":
        raise HTTPException(422, "Use reschedule to create a new appointment from an available doctor slot")
    valid = {"Scheduled", "Confirmed", "Checked In", "In Consultation", "Completed", "Cancelled", "No Show", "Rescheduled"}
    if status not in valid:
        raise HTTPException(400, "Invalid status")
    appt = await db.appointments.find_one({"appointment_id": appointment_id}, {"_id": 0})
    if not appt:
        raise HTTPException(404, "Not found")
    if appt.get("status") == "Expired" and status != "No Show":
        raise HTTPException(409, "Expired appointments cannot be changed except to No Show")
    # FIX (SEC-003): tenant isolation + role authorization. Patients cannot
    # mutate appointment status; other roles must belong to the same clinic.
    role = user.get("role")
    if role not in {"super_admin", "clinic_admin", "doctor", "receptionist"}:
        raise HTTPException(403, "You don't have permission to change appointment status")
    is_super = role == "super_admin" and not user.get("_impersonated_by")
    if not is_super and appt.get("clinic_id") != user.get("clinic_id"):
        raise HTTPException(403, "Cross-tenant access denied")
    # Doctors may only update their own appointments
    if role == "doctor":
        prof = await db.doctors.find_one({"user_id": user["user_id"]}, {"_id": 0, "doctor_id": 1})
        if not prof or appt.get("doctor_id") != prof.get("doctor_id"):
            raise HTTPException(403, "You can only update your own appointments")
    if role == "receptionist" and status in {"In Consultation", "Completed"}:
        raise HTTPException(403, "Clinical consultation status can only be changed by the treating doctor")
    if is_terminal_appointment(appt.get("status")) and not (
        normalize_appointment_status(appt.get("status")) == "expired" and status == "No Show"
    ):
        raise HTTPException(409, "A terminal appointment cannot be reopened or changed")
    upd = {"status": status}
    if status == "Checked In":
        upd["checked_in_at"] = utcnow()
        upd["checked_in_by"] = user["user_id"]
    if reason:
        upd["cancellation_reason"] = reason
        
    if status == "Checked In":
        from routes.visit_routes import check_in_with_patient_lock
        result = await check_in_with_patient_lock(appt, user)
        upd["visit_id"] = result["visit"]["visit_id"]
        upd["encounter_id"] = result["encounter_id"]

    if status != "Checked In":
        await db.appointments.update_one({"appointment_id": appointment_id}, {"$set": upd})
    latest = await db.appointments.find_one({"appointment_id": appointment_id}, {"_id": 0})
    patient = await db.patients.find_one({"patient_id": appt.get("patient_id")}, {"_id": 0})
    await NotificationService.send_appointment_update(
        clinic_id=appt["clinic_id"],
        patient=patient or {},
        appointment_id=appointment_id,
        status=status,
        appointment_datetime=latest.get("appointment_datetime") if latest else None,
    )
    if latest:
        await enqueue_calendar_sync(
            appointment_id,
            "cancel" if status in {"Cancelled", "No Show"} else "update",
        )
    await log_audit(actor_user_id=user["user_id"], action=f"appointment_{status}", clinic_id=appt["clinic_id"], entity_type="appointment", entity_id=appointment_id)
    return {"ok": True}


async def _owned_patient_appointment(appointment_id: str, user: dict) -> dict:
    if user.get("role") != "patient":
        raise HTTPException(403, "This action is only available in the patient portal")
    appt = await db.appointments.find_one({"appointment_id": appointment_id}, {"_id": 0})
    if not appt: raise HTTPException(404, "Appointment not found")
    patient = await db.patients.find_one({"user_id": user["user_id"], "patient_id": appt["patient_id"], "clinic_id": appt["clinic_id"]}, {"_id": 0, "patient_id": 1})
    if not patient: raise HTTPException(404, "Appointment not found")
    if appt.get("status") not in {"Scheduled", "Confirmed"}:
        raise HTTPException(409, "This appointment can no longer be changed")
    return appt


@router.post("/{appointment_id}/patient-cancel")
async def patient_cancel(appointment_id: str, payload: PatientAppointmentAction,
                         user=Depends(get_current_user)):
    appt = await _owned_patient_appointment(appointment_id, user)
    service = await db.services.find_one({"service_id": appt.get("service_id")}, {"_id": 0})
    if service and service.get("cancellation_allowed") is False:
        raise HTTPException(409, "Online cancellation is not allowed for this service. Please contact the clinic.")
    await db.appointments.update_one({"appointment_id": appointment_id}, {"$set": {
        "status": "Cancelled", "cancellation_reason": payload.reason,
        "cancelled_at": utcnow(), "cancelled_by": user["user_id"],
    }})
    await enqueue_calendar_sync(appointment_id, "cancel")
    await revoke_meeting(appointment_id,"patient_cancelled",user["user_id"])
    await log_audit(actor_user_id=user["user_id"], action="appointment_patient_cancel",
                    clinic_id=appt["clinic_id"], entity_type="appointment", entity_id=appointment_id)
    return {"ok": True, "status": "Cancelled"}


@router.post("/{appointment_id}/patient-reschedule")
async def patient_reschedule(appointment_id: str, payload: PatientRescheduleAction,
                             user=Depends(get_current_user)):
    appt = await _owned_patient_appointment(appointment_id, user)
    service = await db.services.find_one({"service_id": appt.get("service_id")}, {"_id": 0})
    if service and service.get("reschedule_allowed") is False:
        raise HTTPException(409, "Online rescheduling is not allowed for this service. Please contact the clinic.")
    from appointment_rescheduling import replace_appointment
    return await replace_appointment(db, appt, user, payload.new_datetime, payload.reason)


# ---------- PUBLIC BOOKING ----------
@router.get("/public/clinics")
async def public_clinics():
    """Published clinics remain discoverable even when booking is unavailable."""
    clinics = await db.clinics.find(
        {"status": "active", "slug": {"$exists": True, "$ne": ""}},
        {"_id": 0, "clinic_id": 1, "name": 1, "slug": 1, "city": 1,
         "online_booking_enabled": 1},
    ).sort("name", 1).to_list(500)
    for clinic in clinics:
        bookable_services = 0 if clinic.get("online_booking_enabled", True) is False else await db.services.count_documents({
            "clinic_id": clinic["clinic_id"], "status": "active", "online_booking_enabled": True,
        })
        clinic["online_booking_available"] = bool(bookable_services)
    return clinics


@router.get("/public/clinic/{slug}")
async def public_clinic(slug: str):
    c = await db.clinics.find_one({"slug": slug.lower(), "status": "active"}, {"_id": 0})
    if not c:
        raise HTTPException(404, "Clinic not found")
    services = [] if c.get("online_booking_enabled", True) is False else await db.services.find(
        {"clinic_id": c["clinic_id"], "status": "active", "online_booking_enabled": True},
        {"_id": 0},
    ).to_list(100)
    doctors = await db.doctors.find(
        {"clinic_id": c["clinic_id"], "status": "active"}, {"_id": 0}
    ).to_list(100)
    doctors = [doctor for doctor in doctors if doctor.get("online_booking_enabled", True) is not False]
    assignments = await db.doctor_services.find(
        {"clinic_id": c["clinic_id"], "status": "active"},
        {"_id": 0, "doctor_id": 1, "service_id": 1, "custom_fee": 1},
    ).to_list(200)
    service_prices = {service["service_id"]: float(service.get("price") or 0) for service in services}
    service_ids_by_doctor = {}
    service_fees_by_doctor = {}
    for assignment in assignments:
        service_ids_by_doctor.setdefault(assignment["doctor_id"], []).append(assignment["service_id"])
        service_fees_by_doctor.setdefault(assignment["doctor_id"], {})[assignment["service_id"]] = (
            float(assignment["custom_fee"])
            if assignment.get("custom_fee") is not None
            else service_prices.get(assignment["service_id"], 0)
        )
    for doctor in doctors:
        assigned_service_ids = service_ids_by_doctor.get(doctor["doctor_id"], [])
        merged_service_ids = list(dict.fromkeys([*(doctor.get("services") or []), *assigned_service_ids]))
        doctor["services"] = merged_service_ids
        doctor["service_fees"] = {
            service_id: service_fees_by_doctor.get(doctor["doctor_id"], {}).get(
                service_id, service_prices.get(service_id, 0)
            )
            for service_id in merged_service_ids
        }
    return {"clinic": c, "services": services, "doctors": doctors,
            "online_booking_available": bool(services and doctors)}


@router.get("/public/slots")
async def public_slots(slug: str, doctor_id: str, service_id: str, date: str):
    c = await db.clinics.find_one({"slug": slug.lower(), "status": "active"}, {"_id": 0})
    if not c:
        raise HTTPException(404, "Clinic not found")
    if c.get("online_booking_enabled", True) is False:
        raise HTTPException(409, "Online booking is unavailable. Contact the clinic for assistance.")
    try:
        d = ddate.fromisoformat(date)
    except Exception:
        raise HTTPException(400, "Invalid date")
    await _public_booking_resources(c["clinic_id"], doctor_id, service_id)
    res = await get_available_slots(doctor_id, service_id, d, c["clinic_id"], strict_assignment=False)
    return {"slots": res.get("slots", []), "reason": res.get("reason"),
            "duration_minutes": res.get("duration_minutes")}


async def _public_book_impl(slug: str, payload: PublicBookingInput, verified_user=None):
    if not payload.consent:
        raise HTTPException(400, "Consent required")
    c = await db.clinics.find_one({"slug": slug.lower(), "status": "active"}, {"_id": 0})
    if not c:
        raise HTTPException(404, "Clinic not found")
    if c.get("online_booking_enabled", True) is False:
        raise HTTPException(409, "Online booking is unavailable. Contact the clinic for assistance.")
    cid = c["clinic_id"]
    _, service = await _public_booking_resources(cid, payload.doctor_id, payload.service_id)
    consultation_mode = _booking_consultation_mode(service, payload.consultation_mode)
    duration_minutes = await resolve_duration(cid, payload.doctor_id, payload.service_id)
    price = await resolve_price(cid, payload.doctor_id, payload.service_id)
    try:
        requested_start = datetime.fromisoformat(payload.appointment_datetime.replace("Z", "+00:00"))
        if requested_start.tzinfo is None or requested_start <= datetime.now(timezone.utc):
            raise ValueError
    except ValueError:
        raise HTTPException(400, "Choose a timezone-aware future appointment time")
    if await doctor_has_appointment_conflict(payload.doctor_id, cid, requested_start, duration_minutes):
        raise HTTPException(409, "Doctor is already booked at this or another branch")
    if not await requested_slot_is_available(payload.doctor_id, payload.service_id, cid, requested_start):
        raise HTTPException(409, "Selected appointment slot is no longer available")
    # Validate public availability before creating any patient record.
    if verified_user:
        p = await db.patients.find_one({"clinic_id": cid, "user_id": verified_user["user_id"]}, {"_id": 0})
        if not p:
            existing = await db.patients.find_one({"clinic_id": cid, "phone": payload.patient_phone})
            if existing:
                raise HTTPException(409, "A clinic record already uses this mobile. Contact the clinic to link your verified account.")
    else:
        p = await db.patients.find_one({"clinic_id": cid, "phone": payload.patient_phone}, {"_id": 0})
    if not p:
        p = {
            "patient_id": gen_id("pat"), "clinic_id": cid,
            "name": payload.patient_name, "phone": payload.patient_phone,
            "email": (payload.patient_email or "").lower() or None,
            "gender": payload.patient_gender, "created_at": utcnow(),
        }
        from organization import tenant_tags
        p.update(await tenant_tags(cid))
        p.update(status="Active", deleted_at=None)
        if verified_user: p["user_id"] = verified_user["user_id"]
        await db.patients.insert_one(p)
    appt_id = gen_id("appt")
    appt = {
        "appointment_id": appt_id,
        "clinic_id": cid,
        "patient_id": p["patient_id"],
        "doctor_id": payload.doctor_id,
        "service_id": payload.service_id,
        "consultation_mode": consultation_mode,
        "appointment_datetime": payload.appointment_datetime,
        "duration_minutes": duration_minutes,
        "price": price["amount"],
        "price_source": price["source"],
        "status": "Scheduled",
        "source": "Patient Online",
        "booking_contact": {"name": payload.patient_name, "phone": payload.patient_phone, "email": payload.patient_email},
        "notes": payload.notes,
        "created_at": utcnow(),
    }
    await insert_appointment(db, appt)
    doctor = await db.doctors.find_one({"doctor_id": payload.doctor_id}, {"_id": 0, "name": 1})
    service = await db.services.find_one({"service_id": payload.service_id}, {"_id": 0, "name": 1})
    await NotificationService.send_appointment_confirmation(
        clinic_id=cid,
        patient=p,
        appointment_id=appt_id,
        appointment_datetime=payload.appointment_datetime,
        doctor_name=(doctor or {}).get("name"),
        service_name=(service or {}).get("name"),
    )
    await enqueue_calendar_sync(appt_id, "create")
    # Notification (in-app)
    await db.notifications.insert_one({
        "notification_id": gen_id("ntf"),
        "clinic_id": cid,
        "patient_id": p["patient_id"],
        "type": "appointment_confirmation",
        "channel": "in_app",
        "title": "Appointment booked",
        "message": f"Your appointment is scheduled for {payload.appointment_datetime}",
        "status": "delivered",
        "sent_at": utcnow(),
    })
    return {"appointment_id": appt_id, "patient_id": p["patient_id"], "status": appt["status"]}


@router.post("/public/book")
async def public_book(slug: str, payload: PublicBookingInput):
    from routes.patients_module_routes import _normalized_phone
    clinic = await db.clinics.find_one({"slug": slug.lower(), "status": "active"})
    if not clinic: raise HTTPException(404, "Clinic not found")
    if clinic.get("online_booking_enabled", True) is False: raise HTTPException(409, "Online booking unavailable")
    await _public_booking_resources(clinic["clinic_id"], payload.doctor_id, payload.service_id)
    async with booking_lock(db, f"registration:{slug.lower()}:{_normalized_phone(payload.patient_phone)}"):
        return await _public_book_impl(slug, payload)


@router.post("/patient-book")
async def patient_book(slug: str, payload: PublicBookingInput, user=Depends(get_current_user)):
    if user.get("role") != "patient":
        raise HTTPException(403, "Patient booking only")
    async with booking_lock(db, f"portal-book:{user['user_id']}"):
        return await _public_book_impl(slug, payload, verified_user=user)
