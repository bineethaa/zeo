import os
from typing import Optional
from pathlib import Path
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel
from db import db
from auth import get_current_user, log_audit
from identity import patient_ids_for_identity

router = APIRouter(prefix="/api/admin/patients", tags=["super-admin-patients"])

def require_super_admin(user=Depends(get_current_user)):
    if user.get("role") != "super_admin":
        raise HTTPException(403, "Super Admin only")
    return user

@router.post("/identity/backfill")
async def run_identity_backfill(user=Depends(require_super_admin)):
    from identity import backfill_identity_models
    result = await backfill_identity_models()
    await log_audit(actor_user_id=user["user_id"], action="identity_backfill_run",
                    entity_type="identity_migration", metadata=result)
    return result

async def _audited_identity_scope(patient_id: str, user: dict, area: str):
    patient, patient_ids = await patient_ids_for_identity(patient_id)
    if not patient:
        raise HTTPException(404, "Patient not found")
    await log_audit(actor_user_id=user["user_id"], action="platform_patient_phi_view",
                    entity_type="global_patient", entity_id=patient.get("global_patient_id") or patient_id,
                    metadata={"area": area, "patient_ids": patient_ids})
    return patient, patient_ids

@router.get("")
async def list_all_patients(q: str = "", tag_ids: str = "", user=Depends(require_super_admin)):
    query = {"deleted_at": None}
    if q:
        query["$or"] = [
            {"name": {"$regex": q, "$options": "i"}},
            {"phone": {"$regex": q, "$options": "i"}},
            {"email": {"$regex": q, "$options": "i"}},
        ]
    selected_tag_ids = list(dict.fromkeys(filter(None, tag_ids.split(","))))
    if selected_tag_ids:
        query["tag_ids"] = {"$all": selected_tag_ids}
    patients = await db.patients.find(query, {"_id": 0}).sort("created_at", -1).to_list(300)
    
    # attach clinic names
    cids = list(set([p.get("clinic_id") for p in patients if p.get("clinic_id")]))
    clinics = await db.clinics.find({"clinic_id": {"$in": cids}}, {"_id": 0, "clinic_id": 1, "name": 1}).to_list(None)
    cmap = {c["clinic_id"]: c["name"] for c in clinics}
    for p in patients:
        p["clinic_name"] = cmap.get(p.get("clinic_id"), "Unknown")
    all_tag_ids = {tag_id for p in patients for tag_id in p.get("tag_ids", [])}
    tags = await db.patient_tags.find({"tag_id": {"$in": list(all_tag_ids)}}, {"_id": 0}).to_list(500)
    tag_map = {tag["tag_id"]: tag for tag in tags}
    for p in patients:
        p["tags"] = [tag_map[tag_id] for tag_id in p.get("tag_ids", []) if tag_id in tag_map]
        
    return patients


@router.get("/tags/catalog")
async def list_global_patient_tags(user=Depends(require_super_admin)):
    tags = await db.patient_tags.find({"active": True}, {"_id": 0}).sort("display_name", 1).to_list(1000)
    organization_ids = list({tag.get("organization_id") for tag in tags if tag.get("organization_id")})
    clinics = await db.clinics.find(
        {"organization_id": {"$in": organization_ids}}, {"_id": 0, "organization_id": 1, "name": 1}
    ).to_list(2000)
    organization_names = {}
    for clinic in clinics:
        organization_names.setdefault(clinic.get("organization_id"), clinic.get("name"))
    for tag in tags:
        tag["organization_name"] = organization_names.get(tag.get("organization_id"), "Unknown organization")
    return tags

@router.get("/{patient_id}")
async def get_admin_patient_360(patient_id: str, user=Depends(require_super_admin)):
    p, patient_ids = await patient_ids_for_identity(patient_id)
    if not p:
        raise HTTPException(404, "Patient not found")
        
    # Stats
    stats = {}
    stats["total_appointments"] = await db.appointments.count_documents({"patient_id": {"$in": patient_ids}})
    stats["total_encounters"] = await db.encounters.count_documents({"patient_id": {"$in": patient_ids}})
    stats["pending_followups"] = await db.followups.count_documents({"patient_id": {"$in": patient_ids}, "status": "Pending"})
    
    pipeline = [
        {"$match": {"patient_id": {"$in": patient_ids}, "status": {"$ne": "Cancelled"}}},
        {"$group": {"_id": None, "total_billed": {"$sum": "$total"}, "total_paid": {"$sum": "$paid_amount"}}}
    ]
    res = await db.invoices.aggregate(pipeline).to_list(1)
    if res:
        stats["total_billed"] = res[0].get("total_billed", 0)
        stats["total_paid"] = res[0].get("total_paid", 0)
        stats["pending_amount"] = stats["total_billed"] - stats["total_paid"]
    else:
        stats["total_billed"] = 0
        stats["total_paid"] = 0
        stats["pending_amount"] = 0
        
    p["stats"] = stats
    
    # clinic name
    c = await db.clinics.find_one({"clinic_id": p.get("clinic_id")}, {"_id": 0, "name": 1})
    p["clinic_name"] = c["name"] if c else "Unknown"
    
    records = await db.patients.find({"patient_id": {"$in": patient_ids}}, {"_id": 0, "patient_id": 1, "clinic_id": 1}).to_list(100)
    p["clinic_records"] = records
    p["global_patient_id"] = p.get("global_patient_id") or patient_id
    await log_audit(actor_user_id=user["user_id"], action="platform_patient360_view", entity_type="global_patient", entity_id=p["global_patient_id"], metadata={"patient_ids": patient_ids})
    return p

@router.patch("/{patient_id}")
async def update_admin_patient(patient_id: str, payload: dict, user=Depends(require_super_admin)):
    payload.pop("patient_id", None)
    payload.pop("clinic_id", None)
    payload.pop("_id", None)
    
    res = await db.patients.update_one({"patient_id": patient_id}, {"$set": payload})
    if res.matched_count == 0:
        raise HTTPException(404, "Patient not found")
    return {"success": True}

# Tab routes
@router.get("/{patient_id}/appointments")
async def get_patient_appointments(patient_id: str, user=Depends(require_super_admin)):
    _, patient_ids = await _audited_identity_scope(patient_id, user, "appointments")
    appts = await db.appointments.find({"patient_id": {"$in": patient_ids}}, {"_id": 0}).sort("appointment_datetime", -1).to_list(100)
    for a in appts:
        doc = await db.users.find_one({"user_id": a.get("doctor_id")}, {"_id": 0, "name": 1})
        svc = await db.services.find_one({"service_id": a.get("service_id")}, {"_id": 0, "name": 1, "color": 1})
        c = await db.clinics.find_one({"clinic_id": a.get("clinic_id")}, {"_id": 0, "name": 1})
        a["doctor_name"] = doc["name"] if doc else "Unknown"
        a["service_name"] = svc["name"] if svc else "Unknown Service"
        a["service_color"] = svc["color"] if svc else "#ccc"
        a["clinic_name"] = c["name"] if c else "Unknown"
    return appts

@router.get("/{patient_id}/encounters")
async def get_patient_encounters(patient_id: str, user=Depends(require_super_admin)):
    _, patient_ids = await _audited_identity_scope(patient_id, user, "encounters")
    encs = await db.encounters.find({"patient_id": {"$in": patient_ids}}, {"_id": 0}).sort("encounter_datetime", -1).to_list(100)
    for e in encs:
        doc = await db.users.find_one({"user_id": e.get("doctor_id")}, {"_id": 0, "name": 1})
        c = await db.clinics.find_one({"clinic_id": e.get("clinic_id")}, {"_id": 0, "name": 1})
        e["doctor_name"] = doc["name"] if doc else "Unknown"
        e["clinic_name"] = c["name"] if c else "Unknown"
    return encs

@router.get("/{patient_id}/prescriptions")
async def get_patient_prescriptions(patient_id: str, user=Depends(require_super_admin)):
    _, patient_ids = await _audited_identity_scope(patient_id, user, "prescriptions")
    rx = await db.prescriptions.find({"patient_id": {"$in": patient_ids}}, {"_id": 0}).sort("created_at", -1).to_list(100)
    for r in rx:
        doc = await db.users.find_one({"user_id": r.get("doctor_id")}, {"_id": 0, "name": 1})
        c = await db.clinics.find_one({"clinic_id": r.get("clinic_id")}, {"_id": 0, "name": 1})
        r["doctor_name"] = doc["name"] if doc else "Unknown"
        r["clinic_name"] = c["name"] if c else "Unknown"
    return rx

@router.get("/{patient_id}/followups")
async def get_patient_followups(patient_id: str, user=Depends(require_super_admin)):
    _, patient_ids = await _audited_identity_scope(patient_id, user, "followups")
    fups = await db.followups.find({"patient_id": {"$in": patient_ids}}, {"_id": 0}).sort("recommended_date", -1).to_list(100)
    for f in fups:
        doc = await db.users.find_one({"user_id": f.get("doctor_id")}, {"_id": 0, "name": 1})
        c = await db.clinics.find_one({"clinic_id": f.get("clinic_id")}, {"_id": 0, "name": 1})
        f["doctor_name"] = doc["name"] if doc else "Unknown"
        f["clinic_name"] = c["name"] if c else "Unknown"
    return fups

@router.get("/{patient_id}/invoices")
async def get_patient_invoices(patient_id: str, user=Depends(require_super_admin)):
    _, patient_ids = await _audited_identity_scope(patient_id, user, "invoices")
    invs = await db.invoices.find({"patient_id": {"$in": patient_ids}}, {"_id": 0}).sort("invoice_date", -1).to_list(100)
    for i in invs:
        c = await db.clinics.find_one({"clinic_id": i.get("clinic_id")}, {"_id": 0, "name": 1})
        i["clinic_name"] = c["name"] if c else "Unknown"
    return invs

@router.get("/{patient_id}/documents")
async def get_patient_documents(patient_id: str, user=Depends(require_super_admin)):
    _, patient_ids = await _audited_identity_scope(patient_id, user, "documents")
    docs = await db.patient_documents.find({"patient_id": {"$in": patient_ids}, "deleted_at": None}, {"_id": 0, "file_path": 0}).sort("uploaded_at", -1).to_list(100)
    return docs

@router.get("/{patient_id}/documents/{document_id}/download")
async def download_patient_document(patient_id: str, document_id: str, user=Depends(require_super_admin)):
    from routes.patients_module_routes import DOCUMENT_ROOT, _safe_download_name
    _, patient_ids = await _audited_identity_scope(patient_id, user, "document_download")
    document = await db.patient_documents.find_one({"id": document_id, "patient_id": {"$in": patient_ids}, "deleted_at": None}, {"_id": 0})
    if not document:
        raise HTTPException(404, "Document not found")
    stored_path = Path(document["file_path"])
    try:
        stored_path.resolve().relative_to(DOCUMENT_ROOT.resolve())
    except (ValueError, OSError):
        raise HTTPException(404, "Document file not found")
    if not stored_path.is_file():
        raise HTTPException(404, "Document file not found")
    return FileResponse(stored_path, media_type=document.get("mime_type", "application/octet-stream"), filename=_safe_download_name(document.get("original_filename", "document")))

@router.get("/{patient_id}/vitals")
async def get_patient_vitals(patient_id: str, user=Depends(require_super_admin)):
    _, patient_ids = await _audited_identity_scope(patient_id, user, "vitals")
    vitals = await db.patient_vitals.find({"patient_id": {"$in": patient_ids}}, {"_id": 0}).sort("recorded_at", -1).to_list(100)
    return vitals

@router.get("/{patient_id}/notes")
async def get_patient_notes(patient_id: str, user=Depends(require_super_admin)):
    _, patient_ids = await _audited_identity_scope(patient_id, user, "notes")
    notes = await db.patient_notes.find({"patient_id": {"$in": patient_ids}, "deleted_at": None}, {"_id": 0}).sort("created_at", -1).to_list(100)
    for n in notes:
        u = await db.users.find_one({"user_id": n.get("created_by")}, {"_id": 0, "name": 1})
        n["created_by_name"] = u["name"] if u else "System"
    return notes

@router.get("/{patient_id}/timeline")
async def get_patient_timeline(patient_id: str, user=Depends(require_super_admin)):
    _, patient_ids = await _audited_identity_scope(patient_id, user, "timeline")
    events = []
    appts = await db.appointments.find({"patient_id": {"$in": patient_ids}}, {"_id": 0}).to_list(None)
    for a in appts:
        c = await db.clinics.find_one({"clinic_id": a.get("clinic_id")}, {"_id": 0, "name": 1})
        c_name = c["name"] if c else "Unknown"
        events.append({
            "type": "appointment", "date": a.get("created_at"),
            "title": "Appointment Booked",
            "desc": f"Clinic: {c_name} | Status: {a.get('status')} | Date: {a.get('appointment_datetime')}",
            "data": a
        })
        
    encs = await db.encounters.find({"patient_id": {"$in": patient_ids}}, {"_id": 0}).to_list(None)
    for e in encs:
        c = await db.clinics.find_one({"clinic_id": e.get("clinic_id")}, {"_id": 0, "name": 1})
        c_name = c["name"] if c else "Unknown"
        events.append({
            "type": "encounter", "date": e.get("created_at"),
            "title": "Encounter Started",
            "desc": f"Clinic: {c_name} | Status: {e.get('status')}",
            "data": e
        })
        
    rx = await db.prescriptions.find({"patient_id": {"$in": patient_ids}}, {"_id": 0}).to_list(None)
    for r in rx:
        c = await db.clinics.find_one({"clinic_id": r.get("clinic_id")}, {"_id": 0, "name": 1})
        c_name = c["name"] if c else "Unknown"
        events.append({
            "type": "prescription", "date": r.get("created_at"),
            "title": "Prescription Issued",
            "desc": f"Clinic: {c_name} | Medicines: {len(r.get('medicines', []))}",
            "data": r
        })
        
    invs = await db.invoices.find({"patient_id": {"$in": patient_ids}}, {"_id": 0}).to_list(None)
    for i in invs:
        c = await db.clinics.find_one({"clinic_id": i.get("clinic_id")}, {"_id": 0, "name": 1})
        c_name = c["name"] if c else "Unknown"
        events.append({
            "type": "invoice", "date": i.get("created_at"),
            "title": "Invoice Created",
            "desc": f"Clinic: {c_name} | Total: {i.get('total')} | Status: {i.get('status')}",
            "data": i
        })
        
    # Legacy clinical and billing rows may have no created_at value, or may use
    # a BSON datetime while newer rows use an ISO string.  Normalize the sort
    # key so one incomplete historical row cannot break the whole timeline.
    events.sort(key=lambda x: str(x.get("date") or ""), reverse=True)
    return events
