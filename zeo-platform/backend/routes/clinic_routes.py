"""Clinic Admin / staff routes: services, doctors, receptionists, patients, settings."""
from fastapi import APIRouter, HTTPException, Depends
from fastapi.responses import FileResponse
from pathlib import Path
import base64, re
from pydantic import BaseModel
from typing import Optional
from db import db
from models import (
    gen_id,
    utcnow,
    ServiceInput,
    DoctorInput,
    StaffInput,
    PatientInput,
    AvailabilityInput,
)
from auth import get_current_user, require_role, hash_password, log_audit, generate_temp_password
from permissions import ensure_default_role_assignment
from permissions import require_permission, get_effective_permissions
from field_encryption import encrypt_field, decrypt_field

SUPPORTED_TIMEZONES = [
    "Asia/Kolkata", "Asia/Dubai", "Asia/Singapore", "Asia/Kuala_Lumpur",
    "Europe/London", "Europe/Paris", "America/New_York", "America/Chicago",
    "America/Denver", "America/Los_Angeles", "Australia/Sydney", "Pacific/Auckland", "UTC",
]
CLINIC_LOGO_DIR = Path(__file__).resolve().parents[1] / "static" / "clinic_logos"
CLINIC_LOGO_DIR.mkdir(parents=True, exist_ok=True)


class ClinicLogoUploadInput(BaseModel):
    data_url: str

router = APIRouter(prefix="/api/clinic", tags=["clinic"])


def _ensure_clinic_id(user: dict) -> str:
    cid = user.get("clinic_id")
    if not cid:
        raise HTTPException(403, "User has no clinic_id")
    return cid


# ---------- SERVICES ----------
@router.get("/services")
async def list_services(user=Depends(get_current_user)):
    cid = _ensure_clinic_id(user)
    return await db.services.find({"clinic_id": cid}, {"_id": 0}).to_list(500)


@router.get("/services/{service_id}")
async def get_service(service_id: str, user=Depends(get_current_user)):
    cid = _ensure_clinic_id(user)
    svc = await db.services.find_one({"service_id": service_id, "clinic_id": cid}, {"_id": 0})
    if not svc:
        raise HTTPException(404, "Not found")
    return svc


@router.post("/services")
async def create_service(payload: ServiceInput, user=Depends(require_role("clinic_admin"))):
    cid = _ensure_clinic_id(user)
    doc = {"service_id": gen_id("svc"), "clinic_id": cid, "status": "active", **payload.model_dump()}
    await db.services.insert_one(doc)
    await log_audit(actor_user_id=user["user_id"], action="service_create", clinic_id=cid, entity_type="service", entity_id=doc["service_id"])
    doc.pop("_id", None)
    return doc


@router.patch("/services/{service_id}")
async def update_service(service_id: str, payload: ServiceInput, user=Depends(require_role("clinic_admin"))):
    cid = _ensure_clinic_id(user)
    await db.services.update_one(
        {"service_id": service_id, "clinic_id": cid},
        {"$set": payload.model_dump()},
    )
    return {"ok": True}


@router.delete("/services/{service_id}")
async def delete_service(service_id: str, user=Depends(require_role("clinic_admin"))):
    cid = _ensure_clinic_id(user)
    await db.services.update_one(
        {"service_id": service_id, "clinic_id": cid},
        {"$set": {"status": "inactive"}},
    )
    return {"ok": True}


# ---------- DOCTORS ----------
@router.get("/doctors")
async def list_doctors(user=Depends(get_current_user)):
    if user.get("role") == "patient":
        raise HTTPException(403, "Staff doctor records are not available in the patient portal")
    cid = _ensure_clinic_id(user)
    return await db.doctors.find({"clinic_id": cid}, {"_id": 0}).to_list(500)


@router.get("/doctors/{doctor_id}")
async def get_doctor(doctor_id: str, user=Depends(get_current_user)):
    if user.get("role") == "patient":
        raise HTTPException(403, "Staff doctor records are not available in the patient portal")
    cid = _ensure_clinic_id(user)
    doc = await db.doctors.find_one({"doctor_id": doctor_id, "clinic_id": cid}, {"_id": 0})
    if not doc:
        raise HTTPException(404, "Not found")
    return doc


@router.post("/doctors")
async def create_doctor(payload: DoctorInput, user=Depends(require_role("clinic_admin"))):
    cid = _ensure_clinic_id(user)
    if await db.users.find_one({"email": payload.email.lower()}):
        raise HTTPException(400, "Email already in use")
    user_id = gen_id("user")
    raw_password = payload.password or generate_temp_password()
    await db.users.insert_one({
        "user_id": user_id,
        "name": payload.name,
        "email": payload.email.lower(),
        "phone": payload.phone,
        "role": "doctor",
        "clinic_id": cid,
        "status": "active",
        "password_hash": hash_password(raw_password),
        "must_change_password": not bool(payload.password),
        "created_at": utcnow(),
    })
    await ensure_default_role_assignment(user_id, "doctor", cid, user["user_id"])
    doctor_id = gen_id("doc")
    doc = {
        "doctor_id": doctor_id,
        "user_id": user_id,
        "clinic_id": cid,
        "salutation": payload.salutation,
        "name": payload.name,
        "email": payload.email.lower(),
        "phone": payload.phone,
        "specialization": payload.specialization,
        "qualification": payload.qualification,
        "registration_number": payload.registration_number,
        "consultation_fee": payload.consultation_fee,
        "bio": payload.bio,
        "services": [],
        "calendar_connected": False,
        "status": "active",
    }
    await db.doctors.insert_one(doc)
    await log_audit(actor_user_id=user["user_id"], action="doctor_create", clinic_id=cid, entity_type="doctor", entity_id=doctor_id)
    doc.pop("_id", None)
    return {**doc, "temp_password": raw_password if not payload.password else None}


@router.patch("/doctors/{doctor_id}")
async def update_doctor(doctor_id: str, payload: dict, user=Depends(require_role("clinic_admin"))):
    cid = _ensure_clinic_id(user)
    allowed = {"specialization", "qualification", "registration_number", "consultation_fee", "bio", "services", "status"}
    upd = {k: v for k, v in payload.items() if k in allowed}
    await db.doctors.update_one({"doctor_id": doctor_id, "clinic_id": cid}, {"$set": upd})
    return {"ok": True}


# ---------- DOCTOR AVAILABILITY ----------
@router.get("/doctors/{doctor_id}/availability")
async def get_availability(doctor_id: str, user=Depends(get_current_user)):
    cid = _ensure_clinic_id(user)
    return await db.doctor_availability.find(
        {"doctor_id": doctor_id, "clinic_id": cid}, {"_id": 0}
    ).to_list(50)


@router.put("/doctors/{doctor_id}/availability")
async def set_availability(
    doctor_id: str,
    payload: list[AvailabilityInput],
    user=Depends(require_role("clinic_admin", "doctor")),
):
    cid = _ensure_clinic_id(user)
    if user["role"] == "doctor":
        # Ensure self
        doc = await db.doctors.find_one({"doctor_id": doctor_id}, {"_id": 0})
        if not doc or doc["user_id"] != user["user_id"]:
            raise HTTPException(403, "Doctors can only edit own availability")
    await db.doctor_availability.delete_many({"doctor_id": doctor_id, "clinic_id": cid})
    docs = []
    for slot in payload:
        d = {"availability_id": gen_id("av"), "doctor_id": doctor_id, "clinic_id": cid, **slot.model_dump()}
        docs.append(d)
    if docs:
        await db.doctor_availability.insert_many(docs)
    return {"ok": True, "count": len(docs)}


# ---------- STAFF (RECEPTIONIST) ----------
@router.get("/staff")
async def list_staff(user=Depends(require_permission("staff.view"))):
    cid = _ensure_clinic_id(user)
    member_ids=await db.user_clinic_memberships.distinct("user_id",{"clinic_id":cid,"status":{"$in":["active","archived"]},"legacy_role_slug":{"$in":list(STAFF_ROLES)}})
    rows = await db.users.find(
        {"$or":[{"user_id":{"$in":member_ids}},{"clinic_id":cid,"role":{"$in":list(STAFF_ROLES)}}]},
        {"_id":0,"user_id":1,"name":1,"email":1,"phone":1,"role":1,"status":1,"created_at":1},
    ).to_list(200)
    states={m["user_id"]:m.get("status","active") for m in await db.user_clinic_memberships.find({"clinic_id":cid,"user_id":{"$in":[r["user_id"] for r in rows]}},{"_id":0,"user_id":1,"status":1}).to_list(500)}
    for row in rows: row["branch_status"]=states.get(row["user_id"],row.get("status","active"))
    return rows

def _masked(value):
    if not value: return None
    try: raw=decrypt_field(value)
    except Exception: return None
    return ("*" * max(0,len(raw)-4)) + raw[-4:]

STAFF_ROLES={"receptionist","nurse","billing_staff","lab_staff","support_staff"}
EMPLOYMENT_DIR=Path(__file__).resolve().parent.parent/"protected_uploads"/"employment"
EMPLOYMENT_DIR.mkdir(parents=True,exist_ok=True)

async def _staff_user(staff_id,cid):
    member=await db.user_clinic_memberships.find_one({"user_id":staff_id,"clinic_id":cid,"legacy_role_slug":{"$in":list(STAFF_ROLES)}})
    user=await db.users.find_one({"user_id":staff_id},{"_id":0})
    if not user or (not member and not (user.get("clinic_id")==cid and user.get("role") in STAFF_ROLES)): return None
    return user

@router.get("/staff/{staff_id}")
async def get_staff(staff_id:str,user=Depends(require_permission("staff.view"))):
    cid=_ensure_clinic_id(user)
    membership=await db.user_clinic_memberships.find_one({"user_id":staff_id,"clinic_id":cid,"legacy_role_slug":{"$in":list(STAFF_ROLES)}})
    row=await db.users.find_one({"user_id":staff_id,"$or":[{"clinic_id":cid,"role":{"$in":list(STAFF_ROLES)}},{"user_id":staff_id if membership else "__none__"}]}, {"_id":0,"password_hash":0,"token_version":0})
    if not row: raise HTTPException(404,"Staff member not found")
    private=await db.staff_private_profiles.find_one({"user_id":staff_id,"clinic_id":cid},{"_id":0}) or {}
    row["employment"]={k:private.get(k) for k in ("employment_start_date","employment_end_date","employment_type")}
    row["financial"]={f"{key}_masked":_masked(private.get(key)) for key in ("account_holder_name","bank_name","bank_branch","account_number","ifsc","swift","iban","pan_tax_id","salary")}; row["financial"]["country"]=private.get("country")
    clinic=await db.clinics.find_one({"clinic_id":cid},{"_id":0}); branch_ids=await db.clinics.distinct("clinic_id",{"organization_id":clinic.get("organization_id")}) if clinic and clinic.get("organization_id") else [cid]
    row["branch_assignments"]=await db.user_clinic_memberships.find({"user_id":staff_id,"status":"active","clinic_id":{"$in":branch_ids}},{"_id":0,"clinic_id":1,"branch_id":1,"is_primary":1}).to_list(100)
    return row

@router.patch("/staff/{staff_id}")
async def update_staff(staff_id:str,payload:dict,user=Depends(require_permission("staff.edit"))):
    cid=_ensure_clinic_id(user)
    target=await _staff_user(staff_id,cid)
    if not target: raise HTTPException(404,"Staff member not found")
    public={k:v for k,v in payload.items() if k in {"name","phone"}}
    if public: await db.users.update_one({"user_id":staff_id},{"$set":{**public,"updated_at":utcnow()}})
    private={k:v for k,v in payload.items() if k in {"employment_start_date","employment_end_date","employment_type","country"}}
    for key in ("account_holder_name","bank_name","bank_branch","account_number","ifsc","swift","iban","pan_tax_id","salary"):
        if key in payload: private[key]=encrypt_field(payload[key]) if payload[key] not in (None,"") else None
    if any(k in payload for k in ("account_holder_name","bank_name","bank_branch","account_number","ifsc","swift","iban","pan_tax_id","salary")):
        perms=await get_effective_permissions(user)
        if "*" not in perms and "staff.manage_financial" not in perms: raise HTTPException(403,"Missing permission: staff.manage_financial")
    if private: await db.staff_private_profiles.update_one({"user_id":staff_id,"clinic_id":cid},{"$set":{**private,"updated_at":utcnow()},"$setOnInsert":{"created_at":utcnow()}},upsert=True)
    await log_audit(actor_user_id=user["user_id"],action="staff_profile_update",clinic_id=cid,entity_type="user",entity_id=staff_id,description="Staff profile updated",metadata={"changed_fields":sorted(set(public)|set(private))})
    return {"ok":True}

@router.get("/staff/{staff_id}/financial")
async def reveal_staff_financial(staff_id:str,user=Depends(require_permission("staff.view_financial"))):
    cid=_ensure_clinic_id(user); target=await _staff_user(staff_id,cid)
    if not target: raise HTTPException(404,"Staff member not found")
    private=await db.staff_private_profiles.find_one({"user_id":staff_id,"clinic_id":cid},{"_id":0}) or {}
    result={key:(decrypt_field(private[key]) if private.get(key) else None) for key in ("account_holder_name","bank_name","bank_branch","account_number","ifsc","swift","iban","pan_tax_id","salary")}; result["country"]=private.get("country")
    await log_audit(actor_user_id=user["user_id"],action="staff_financial_reveal",clinic_id=cid,entity_type="user",entity_id=staff_id,description="Protected staff financial data revealed")
    return result

@router.put("/staff/{staff_id}/branches")
async def set_staff_branches(staff_id:str,payload:dict,user=Depends(require_permission("staff.edit"))):
    cid=_ensure_clinic_id(user); clinic=await db.clinics.find_one({"clinic_id":cid},{"_id":0})
    org_id=clinic.get("organization_id") if clinic else None
    allowed=set(await db.clinics.distinct("clinic_id",{"organization_id":org_id,"status":"active"})) if org_id else {cid}
    requested=set(payload.get("branch_ids") or [])
    if not requested or not requested.issubset(allowed): raise HTTPException(422,"Every assignment must be an active branch in this organization")
    target=await db.users.find_one({"user_id":staff_id},{"_id":0})
    existing=await db.user_clinic_memberships.find_one({"user_id":staff_id,"clinic_id":cid},{"_id":0})
    org_member=await db.user_clinic_memberships.find_one({"user_id":staff_id,"clinic_id":{"$in":list(allowed)}})
    if not org_member and (not target or target.get("clinic_id") not in allowed): raise HTTPException(404,"Staff member not found in this organization")
    role=(existing or {}).get("legacy_role_slug") or (target or {}).get("role")
    if not target or role not in STAFF_ROLES: raise HTTPException(404,"Staff member not found")
    for branch_id in allowed:
        if branch_id in requested:
            await db.user_clinic_memberships.update_one({"user_id":staff_id,"clinic_id":branch_id},{"$set":{"status":"active","legacy_role_slug":role,"branch_id":branch_id,"organization_id":org_id,"updated_at":utcnow()},"$setOnInsert":{"membership_id":gen_id("mem"),"created_at":utcnow()}},upsert=True)
        else:
            await db.user_clinic_memberships.update_one({"user_id":staff_id,"clinic_id":branch_id},{"$set":{"status":"inactive","updated_at":utcnow()}})
    await log_audit(actor_user_id=user["user_id"],action="staff_branch_assignments_update",clinic_id=cid,entity_type="user",entity_id=staff_id,metadata={"branch_ids":sorted(requested)})
    return {"ok":True,"branch_ids":sorted(requested)}

@router.post("/staff/{staff_id}/documents")
async def upload_staff_document(staff_id:str,payload:dict,user=Depends(require_permission("staff.manage_documents"))):
    cid=_ensure_clinic_id(user); target=await _staff_user(staff_id,cid)
    if not target: raise HTTPException(404,"Staff member not found")
    name=re.sub(r"[^A-Za-z0-9._-]","_",str(payload.get("filename") or "document"))[:120]
    try: data=base64.b64decode(payload.get("base64_data","") or "",validate=True)
    except Exception: raise HTTPException(400,"Invalid document data")
    if not data or len(data)>5*1024*1024: raise HTTPException(422,"Document must be between 1 byte and 5 MB")
    signatures=((b"%PDF-","application/pdf",".pdf"),(b"\x89PNG\r\n\x1a\n","image/png",".png"),(b"\xff\xd8\xff","image/jpeg",".jpg"))
    detected=next(((mime,ext) for sig,mime,ext in signatures if data.startswith(sig)),None)
    if not detected: raise HTTPException(422,"Only genuine PDF, PNG and JPEG documents are allowed")
    if str(payload.get("mime_type") or "") not in {detected[0],""}: raise HTTPException(422,"Document type does not match its content")
    did=gen_id("sdoc"); path=EMPLOYMENT_DIR/f"{did}.bin"; path.write_bytes(data)
    await db.staff_documents.insert_one({"document_id":did,"user_id":staff_id,"clinic_id":cid,"filename":name,"mime_type":detected[0],"file_path":str(path),"uploaded_at":utcnow(),"uploaded_by":user["user_id"],"deleted_at":None})
    await log_audit(actor_user_id=user["user_id"],action="staff_document_upload",clinic_id=cid,entity_type="staff_document",entity_id=did)
    return {"document_id":did,"filename":name}

@router.get("/staff/{staff_id}/documents")
async def list_staff_documents(staff_id:str,user=Depends(require_permission("staff.manage_documents"))):
    cid=_ensure_clinic_id(user)
    return await db.staff_documents.find({"user_id":staff_id,"clinic_id":cid,"deleted_at":None},{"_id":0,"file_path":0}).to_list(100)

@router.get("/staff/{staff_id}/documents/{document_id}")
async def download_staff_document(staff_id:str,document_id:str,user=Depends(require_permission("staff.manage_documents"))):
    cid=_ensure_clinic_id(user); doc=await db.staff_documents.find_one({"document_id":document_id,"user_id":staff_id,"clinic_id":cid,"deleted_at":None})
    if not doc or not Path(doc["file_path"]).is_file(): raise HTTPException(404,"Document not found")
    await log_audit(actor_user_id=user["user_id"],action="staff_document_download",clinic_id=cid,entity_type="staff_document",entity_id=document_id)
    return FileResponse(doc["file_path"],media_type=doc["mime_type"],filename=doc["filename"])

@router.delete("/staff/{staff_id}/documents/{document_id}")
async def delete_staff_document(staff_id:str,document_id:str,user=Depends(require_permission("staff.manage_documents"))):
    cid=_ensure_clinic_id(user); result=await db.staff_documents.update_one({"document_id":document_id,"user_id":staff_id,"clinic_id":cid,"deleted_at":None},{"$set":{"deleted_at":utcnow(),"deleted_by":user["user_id"]}})
    if not result.modified_count: raise HTTPException(404,"Document not found")
    await log_audit(actor_user_id=user["user_id"],action="staff_document_delete",clinic_id=cid,entity_type="staff_document",entity_id=document_id)
    return {"ok":True}

@router.post("/staff/{staff_id}/archive")
async def archive_staff(staff_id:str,user=Depends(require_permission("staff.edit"))):
    cid=_ensure_clinic_id(user)
    result=await db.user_clinic_memberships.update_one({"user_id":staff_id,"clinic_id":cid,"legacy_role_slug":{"$in":list(STAFF_ROLES)},"status":"active"},{"$set":{"status":"archived","archived_at":utcnow()}})
    if not result.matched_count: raise HTTPException(404,"Staff member not found or protected")
    if not await db.user_clinic_memberships.find_one({"user_id":staff_id,"status":"active"}):
        await db.users.update_one({"user_id":staff_id},{"$set":{"status":"archived"}})
    await log_audit(actor_user_id=user["user_id"],action="staff_archive",clinic_id=cid,entity_type="user",entity_id=staff_id)
    return {"ok":True}

@router.post("/staff/{staff_id}/restore")
async def restore_staff(staff_id:str,user=Depends(require_permission("staff.edit"))):
    cid=_ensure_clinic_id(user); result=await db.user_clinic_memberships.update_one({"user_id":staff_id,"clinic_id":cid,"legacy_role_slug":{"$in":list(STAFF_ROLES)},"status":"archived"},{"$set":{"status":"active"},"$unset":{"archived_at":""}})
    if not result.matched_count: raise HTTPException(404,"Archived staff member not found")
    await db.users.update_one({"user_id":staff_id},{"$set":{"status":"active"}})
    await log_audit(actor_user_id=user["user_id"],action="staff_restore",clinic_id=cid,entity_type="user",entity_id=staff_id)
    return {"ok":True}


@router.post("/staff")
async def create_staff(payload: StaffInput, user=Depends(require_role("clinic_admin"))):
    cid = _ensure_clinic_id(user)
    if await db.users.find_one({"email": payload.email.lower()}):
        raise HTTPException(400, "Email already in use")
    user_id = gen_id("user")
    raw_password = payload.password or generate_temp_password()
    doc = {
        "user_id": user_id,
        "name": payload.name,
        "email": payload.email.lower(),
        "phone": payload.phone,
        "role": "receptionist",
        "clinic_id": cid,
        "status": "active",
        "password_hash": hash_password(raw_password),
        "must_change_password": not bool(payload.password),
        "created_at": utcnow(),
    }
    await db.users.insert_one(doc)
    await ensure_default_role_assignment(user_id, "receptionist", cid, user["user_id"])
    doc.pop("password_hash", None)
    doc.pop("_id", None)
    return {**doc, "temp_password": raw_password if not payload.password else None}


# ---------- PATIENTS ----------
@router.get("/patients")
async def list_patients(q: str = "", include_deleted: bool = False, user=Depends(get_current_user)):
    cid = _ensure_clinic_id(user)
    flt = {"clinic_id": cid}
    if not include_deleted:
        flt["deleted_at"] = {"$exists": False}
    if q:
        # FIX (P3): escape regex specials in user-supplied search
        import re as _re
        q_safe = _re.escape(q)[:200]
        flt["$or"] = [
            {"name": {"$regex": q_safe, "$options": "i"}},
            {"phone": {"$regex": q_safe, "$options": "i"}},
            {"email": {"$regex": q_safe, "$options": "i"}},
        ]
    return await db.patients.find(flt, {"_id": 0}).sort("created_at", -1).to_list(500)


@router.post("/patients")
async def create_patient(
    payload: PatientInput, user=Depends(require_role("clinic_admin", "receptionist", "doctor"))
):
    cid = _ensure_clinic_id(user)
    patient_id = gen_id("pat")
    doc = {
        "patient_id": patient_id,
        "clinic_id": cid,
        "created_at": utcnow(),
        **payload.model_dump(),
    }
    from organization import tenant_tags
    doc.update(await tenant_tags(cid))
    if doc.get("email"):
        doc["email"] = doc["email"].lower()
    await db.patients.insert_one(doc.copy())
    return doc


@router.get("/patients/{patient_id}")
async def get_patient(patient_id: str, user=Depends(get_current_user)):
    cid = _ensure_clinic_id(user)
    p = await db.patients.find_one({"patient_id": patient_id, "clinic_id": cid}, {"_id": 0})
    if not p:
        raise HTTPException(404, "Not found")
    return p


@router.patch("/patients/{patient_id}")
async def update_patient(patient_id: str, payload: PatientInput, user=Depends(require_role("clinic_admin", "receptionist", "doctor"))):
    cid = _ensure_clinic_id(user)
    data = payload.model_dump(exclude_unset=True)
    if data.get("email"):
        data["email"] = data["email"].lower()
    await db.patients.update_one({"patient_id": patient_id, "clinic_id": cid}, {"$set": data})
    return {"ok": True}


@router.delete("/patients/{patient_id}")
async def delete_patient(patient_id: str, user=Depends(require_role("clinic_admin"))):
    cid = _ensure_clinic_id(user)
    res = await db.patients.update_one(
        {"patient_id": patient_id, "clinic_id": cid},
        {"$set": {"deleted_at": utcnow(), "status": "deleted"}},
    )
    if not res.matched_count:
        raise HTTPException(404, "Not found")
    await log_audit(actor_user_id=user["user_id"], action="patient_delete", clinic_id=cid, entity_type="patient", entity_id=patient_id)
    return {"ok": True}


@router.post("/patients/{patient_id}/restore")
async def restore_patient(patient_id: str, user=Depends(require_role("clinic_admin"))):
    cid = _ensure_clinic_id(user)
    await db.patients.update_one(
        {"patient_id": patient_id, "clinic_id": cid},
        {"$unset": {"deleted_at": ""}, "$set": {"status": "active"}},
    )
    await log_audit(actor_user_id=user["user_id"], action="patient_restore", clinic_id=cid, entity_type="patient", entity_id=patient_id)
    return {"ok": True}


# ---------- CLINIC PROFILE ----------
@router.get("/profile")
async def get_profile(user=Depends(get_current_user)):
    cid = _ensure_clinic_id(user)
    return await db.clinics.find_one({"clinic_id": cid}, {"_id": 0})


@router.get("/timezones")
async def list_timezones(user=Depends(get_current_user)):
    _ensure_clinic_id(user)
    return {"timezones": SUPPORTED_TIMEZONES}


@router.patch("/profile")
async def update_profile(payload: dict, user=Depends(require_role("clinic_admin"))):
    cid = _ensure_clinic_id(user)
    allowed = {"name", "logo_url", "address", "phone", "email", "website", "description", "timezone",
               "state", "district", "city", "locality", "postal_code", "landmark",
               "latitude", "longitude", "public_directory_enabled", "departments"}
    upd = {k: v for k, v in payload.items() if k in allowed}
    if "departments" in upd:
        if not isinstance(upd["departments"], list) or any(not isinstance(value, str) for value in upd["departments"]):
            raise HTTPException(422, "Departments must be a list")
        upd["departments"] = list(dict.fromkeys(value.strip() for value in upd["departments"] if value.strip()))
    if "timezone" in upd and upd["timezone"] not in SUPPORTED_TIMEZONES:
        raise HTTPException(422, "Unsupported IANA timezone")
    existing = await db.clinics.find_one({"clinic_id": cid}, {"_id": 0}) or {}
    latitude = upd.get("latitude", existing.get("latitude"))
    longitude = upd.get("longitude", existing.get("longitude"))
    if (latitude is None) != (longitude is None):
        raise HTTPException(422, "Latitude and longitude must be provided together")
    if latitude is not None:
        try:
            latitude, longitude = float(latitude), float(longitude)
        except (TypeError, ValueError):
            raise HTTPException(422, "Latitude and longitude must be numeric")
        if not -90 <= latitude <= 90 or not -180 <= longitude <= 180:
            raise HTTPException(422, "Clinic coordinates are outside the valid range")
        upd.update({"latitude": latitude, "longitude": longitude,
                    "location": {"type": "Point", "coordinates": [longitude, latitude]},
                    "location_confirmed_at": utcnow(), "location_confirmed_by": user["user_id"]})
    if upd.get("public_directory_enabled") is True and (latitude is None or longitude is None):
        raise HTTPException(422, "Confirm the clinic map location before publishing it")
    upd["updated_at"] = utcnow()
    await db.clinics.update_one({"clinic_id": cid}, {"$set": upd})
    await log_audit(actor_user_id=user["user_id"], action="clinic_profile_update", clinic_id=cid,
                    entity_type="clinic", entity_id=cid,
                    metadata={"fields": sorted(k for k in upd if k not in {"updated_at", "location"}),
                              "location_changed": "location" in upd})
    return {"ok": True}


@router.post("/profile/logo")
async def upload_profile_logo(payload: ClinicLogoUploadInput, user=Depends(require_role("clinic_admin"))):
    cid = _ensure_clinic_id(user)
    match = re.match(r"^data:image/(png|jpeg|webp);base64,(.+)$", payload.data_url, re.I | re.S)
    if not match:
        raise HTTPException(422, "Logo must be a PNG, JPEG or WebP image")
    try:
        content = base64.b64decode(match.group(2), validate=True)
    except Exception:
        raise HTTPException(422, "Invalid logo image data")
    if not content or len(content) > 2 * 1024 * 1024:
        raise HTTPException(422, "Logo must be no larger than 2 MB")
    extension = "jpg" if match.group(1).lower() == "jpeg" else match.group(1).lower()
    path = CLINIC_LOGO_DIR / f"{cid}.{extension}"
    path.write_bytes(content)
    logo_url = f"/static/clinic_logos/{path.name}"
    await db.clinics.update_one({"clinic_id": cid}, {"$set": {"logo_url": logo_url, "updated_at": utcnow()}})
    await log_audit(actor_user_id=user["user_id"], action="clinic_logo_upload", clinic_id=cid,
                    entity_type="clinic", entity_id=cid)
    return {"logo_url": logo_url}
