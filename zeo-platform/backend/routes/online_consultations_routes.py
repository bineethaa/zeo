"""Phase 8 secure online-consultation lifecycle and audited join release."""
from datetime import datetime, timedelta, timezone
from typing import Literal, Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, HttpUrl
from auth import get_current_user, log_audit
from permissions import require_permission
from db import db
from models import gen_id, utcnow
from field_encryption import encrypt_field, decrypt_field

router=APIRouter(prefix="/api/consultations",tags=["online-consultations"])
TERMINAL={"cancelled","canceled","no show","no_show","rescheduled","expired"}

class MeetingInput(BaseModel):
    provider: Literal["manual"]="manual"
    join_url: HttpUrl
    host_url: Optional[HttpUrl]=None
    early_join_minutes: int=Field(default=15,ge=0,le=240)
    late_join_minutes: int=Field(default=30,ge=0,le=480)
    instructions: Optional[str]=Field(default=None,max_length=1000)

def parse_dt(value):
    try:
        result=datetime.fromisoformat(str(value).replace("Z","+00:00"))
        if not result.tzinfo: raise ValueError()
        return result.astimezone(timezone.utc)
    except Exception: raise HTTPException(409,"Appointment time is invalid")

async def appointment_mode(appt):
    if appt.get("consultation_mode"): return appt["consultation_mode"]
    service=await db.services.find_one({"service_id":appt.get("service_id"),"clinic_id":appt.get("clinic_id")},{"_id":0,"service_mode":1})
    return (service or {}).get("service_mode","in_person")

async def authorize(appt,user,allow_reception=True):
    role=user.get("role")
    if role=="patient":
        patient=await db.patients.find_one({"patient_id":appt["patient_id"],"user_id":user["user_id"]},{"_id":0,"patient_id":1})
        if not patient: raise HTTPException(403,"This consultation does not belong to you")
        return "patient"
    if role=="doctor":
        doctor=await db.doctors.find_one({"doctor_id":appt["doctor_id"],"user_id":user["user_id"],"clinic_id":appt["clinic_id"]},{"_id":0})
        if not doctor: raise HTTPException(403,"Only the treating doctor can join")
        return "doctor"
    if role=="super_admin" and not user.get("clinic_id"):
        raise HTTPException(403,"Select or impersonate a clinic before accessing consultation secrets")
    if role not in ({"clinic_admin","receptionist","super_admin"} if allow_reception else {"clinic_admin","super_admin"}): raise HTTPException(403,"Role cannot access this consultation")
    if user.get("clinic_id")!=appt.get("clinic_id"): raise HTTPException(403,"Cross-tenant access denied")
    return role

async def revoke_meeting(appointment_id:str,reason:str,actor_user_id:str):
    await db.consultation_meetings.update_one({"appointment_id":appointment_id,"status":"active"},{"$set":{"status":"revoked","revoked_at":utcnow(),"revocation_reason":reason,"revoked_by":actor_user_id}})
    await db.notifications.update_many({"appointment_id":appointment_id,"type":"consultation_reminder","status":{"$ne":"cancelled"}},{"$set":{"status":"cancelled","cancelled_at":utcnow(),"cancellation_reason":reason}})

@router.put("/{appointment_id}/meeting")
async def configure_meeting(appointment_id:str,payload:MeetingInput,user=Depends(require_permission("appointments.edit"))):
    appt=await db.appointments.find_one({"appointment_id":appointment_id,"clinic_id":user.get("clinic_id")},{"_id":0})
    if not appt: raise HTTPException(404,"Appointment not found")
    mode=await appointment_mode(appt)
    if mode not in {"online","hybrid"}: raise HTTPException(409,"This appointment is in-person only")
    meeting_id=gen_id("meet"); now=utcnow()
    doc={"meeting_id":meeting_id,"appointment_id":appointment_id,"clinic_id":appt["clinic_id"],"provider":payload.provider,
         "join_url":encrypt_field(str(payload.join_url)),"host_url":encrypt_field(str(payload.host_url)) if payload.host_url else None,
         "early_join_minutes":payload.early_join_minutes,"late_join_minutes":payload.late_join_minutes,"instructions":payload.instructions,
         "status":"active","provider_capabilities":{"automatic_creation":False,"automatic_cancellation":False,"attendance_webhook":False},
         "created_at":now,"created_by":user["user_id"],"updated_at":now}
    await db.consultation_meetings.update_one({"appointment_id":appointment_id},{"$set":doc},upsert=True)
    await log_audit(actor_user_id=user["user_id"],action="consultation_meeting_configured",clinic_id=appt["clinic_id"],entity_type="appointment",entity_id=appointment_id,metadata={"provider":"manual","url_exposed":False})
    return {"appointment_id":appointment_id,"meeting_configured":True,"provider":"manual","limitations":doc["provider_capabilities"]}

@router.get("/{appointment_id}/status")
async def consultation_status(appointment_id:str,user=Depends(get_current_user)):
    appt=await db.appointments.find_one({"appointment_id":appointment_id},{"_id":0})
    if not appt: raise HTTPException(404,"Appointment not found")
    actor=await authorize(appt,user); mode=await appointment_mode(appt)
    meeting=await db.consultation_meetings.find_one({"appointment_id":appointment_id,"status":"active"},{"_id":0,"join_url":0,"host_url":0})
    start=parse_dt(appt["appointment_datetime"]); clinic=await db.clinics.find_one({"clinic_id":appt["clinic_id"]},{"_id":0,"timezone":1}) or {}
    tz_name=clinic.get("timezone") or "Asia/Kolkata"
    try: local=start.astimezone(ZoneInfo(tz_name))
    except ZoneInfoNotFoundError: tz_name="Asia/Kolkata"; local=start.astimezone(ZoneInfo(tz_name))
    early=(meeting or {}).get("early_join_minutes",15); late=(meeting or {}).get("late_join_minutes",30); duration=appt.get("duration_minutes",30)
    now=datetime.now(timezone.utc); can_join=bool(meeting and mode in {"online","hybrid"} and str(appt.get("status","")).lower() not in TERMINAL and start-timedelta(minutes=early)<=now<=start+timedelta(minutes=duration+late))
    return {"appointment_id":appointment_id,"mode":mode,"meeting_configured":bool(meeting),"can_join":can_join,"actor_role":actor,
            "appointment_local":local.isoformat(),"timezone":tz_name,"join_window":{"opens_at":(start-timedelta(minutes=early)).isoformat(),"closes_at":(start+timedelta(minutes=duration+late)).isoformat()}}

@router.post("/{appointment_id}/join")
async def join_consultation(appointment_id:str,user=Depends(get_current_user)):
    appt=await db.appointments.find_one({"appointment_id":appointment_id},{"_id":0})
    if not appt: raise HTTPException(404,"Appointment not found")
    actor=await authorize(appt,user); mode=await appointment_mode(appt)
    if mode not in {"online","hybrid"}: raise HTTPException(409,"Appointment is in-person")
    if str(appt.get("status","")).lower() in TERMINAL: raise HTTPException(409,"Consultation is no longer available")
    meeting=await db.consultation_meetings.find_one({"appointment_id":appointment_id,"clinic_id":appt["clinic_id"],"status":"active"},{"_id":0})
    if not meeting: raise HTTPException(404,"Meeting has not been configured")
    start=parse_dt(appt["appointment_datetime"]); now=datetime.now(timezone.utc); duration=appt.get("duration_minutes",30)
    opens=start-timedelta(minutes=meeting.get("early_join_minutes",15)); closes=start+timedelta(minutes=duration+meeting.get("late_join_minutes",30))
    if now<opens: raise HTTPException(425,"Meeting is not open yet")
    if now>closes: raise HTTPException(410,"Meeting join window has closed")
    await log_audit(actor_user_id=user["user_id"],action="consultation_join_link_released",clinic_id=appt["clinic_id"],entity_type="appointment",entity_id=appointment_id,metadata={"actor_role":actor,"provider":meeting["provider"]})
    ciphertext=meeting.get("host_url") if actor=="doctor" and meeting.get("host_url") else meeting["join_url"]
    try:url=decrypt_field(ciphertext)
    except (ValueError,RuntimeError): raise HTTPException(503,"Meeting secret is unavailable")
    return {"join_url":url,"provider":meeting["provider"],"instructions":meeting.get("instructions"),"expires_at":closes.isoformat(),"limitation":"Manual link: MediGenie cannot create, cancel, or verify attendance with the provider."}

@router.post("/reminders/run")
async def consultation_reminders(user=Depends(require_permission("appointments.edit"))):
    from integration_engine import NotificationService
    now=datetime.now(timezone.utc); until=now+timedelta(hours=24); created=0; delivery=[]
    async for appt in db.appointments.find({"clinic_id":user.get("clinic_id"),"consultation_mode":{"$in":["online","hybrid"]},"appointment_datetime":{"$gte":now.isoformat(),"$lte":until.isoformat()},"status":{"$nin":["Cancelled","No Show","Rescheduled","Expired"]}},{"_id":0}):
        key=f'consultation:{appt["appointment_id"]}:24h'
        result=await db.notifications.update_one({"idempotency_key":key},{"$setOnInsert":{"notification_id":gen_id("ntf"),"idempotency_key":key,"clinic_id":appt["clinic_id"],"patient_id":appt["patient_id"],"type":"consultation_reminder","appointment_id":appt["appointment_id"],"message":"Online consultation upcoming. Sign in to view join availability.","created_at":utcnow()}},upsert=True)
        inserted=bool(result.upserted_id); created+=int(inserted)
        if inserted:
            patient=await db.patients.find_one({"patient_id":appt["patient_id"],"clinic_id":appt["clinic_id"]},{"_id":0})
            outcome=await NotificationService.send_appointment_update(
                clinic_id=appt["clinic_id"], patient=patient or {}, appointment_id=appt["appointment_id"],
                status="Online consultation reminder", appointment_datetime=appt["appointment_datetime"])
            delivery.append({"appointment_id":appt["appointment_id"],"status":outcome.get("status"),
                             "reason":outcome.get("reason")})
            await db.notifications.update_one({"idempotency_key":key},{"$set":{
                "status":"processed", "delivery_status":outcome.get("status"),
                "delivery_reason":outcome.get("reason"), "processed_at":utcnow(), "contains_link":False}})
    await log_audit(actor_user_id=user["user_id"],action="consultation_reminders_run",clinic_id=user.get("clinic_id"),entity_type="consultation_job",entity_id=now.date().isoformat(),metadata={"created":created,"contains_link":False})
    return {"created":created,"delivery":delivery,"contains_link":False}

async def ensure_consultation_indexes():
    await db.consultation_meetings.create_index("appointment_id",unique=True)
    await db.notifications.create_index("idempotency_key",unique=True,sparse=True)
