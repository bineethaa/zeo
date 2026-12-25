import os
import io
import uuid
import re
from pathlib import Path
from typing import Optional, List, Tuple
from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException, File, UploadFile, Form
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from db import db
from auth import get_current_user
from permissions import require_permission, has_permission
from models import gen_id, utcnow, Patient, PatientInput, PatientVital, PatientDocument, PatientNote

router = APIRouter(prefix="/api/clinic/patients-x", tags=["patients-module"])

DOCUMENT_ROOT = Path(os.environ.get("PATIENT_DOCUMENTS_DIR", Path(__file__).resolve().parents[1] / "storage" / "patient_documents"))
DOCUMENT_ROOT.mkdir(parents=True, exist_ok=True)
MAX_DOCUMENT_BYTES = 10 * 1024 * 1024
ALLOWED_DOCUMENTS = {
    ".pdf": "application/pdf", ".png": "image/png", ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg", ".webp": "image/webp", ".txt": "text/plain",
    ".csv": "text/csv", ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}

# Follow-ups that still require care-team action.  Keep this shared by the
# Patient 360 record and its clinical summary so both cards report the same
# scope, including legacy records whose status was stored with different case.
ACTIONABLE_FOLLOWUP_STATUSES = [
    "Pending", "pending", "Contacted", "contacted",
    "Due", "due", "Overdue", "overdue",
]


def _normalized_phone(value: Optional[str]) -> str:
    return re.sub(r"\D", "", str(value or ""))


def _normalized_tag_name(value: str) -> str:
    return " ".join(str(value or "").strip().lower().split())


async def _tag_organization_id(clinic_id: str) -> str:
    clinic = await db.clinics.find_one({"clinic_id": clinic_id}, {"_id": 0, "organization_id": 1}) or {}
    return clinic.get("organization_id") or clinic_id


async def ensure_patient_tag_indexes() -> None:
    await db.patient_tags.create_index(
        [("organization_id", 1), ("normalized_name", 1)], unique=True,
        name="uq_patient_tag_org_name",
    )
    await db.patient_tags.create_index(
        [("organization_id", 1), ("active", 1), ("display_name", 1)],
        name="ix_patient_tag_org_active_name",
    )
    await db.patient_tag_assignments.create_index(
        [("organization_id", 1), ("patient_id", 1), ("tag_id", 1)], unique=True,
        name="uq_patient_tag_assignment",
    )
    await db.patient_tag_assignments.create_index(
        [("organization_id", 1), ("tag_id", 1), ("patient_id", 1)],
        name="ix_patient_tag_filter",
    )


class PatientTagInput(BaseModel):
    name: str = Field(min_length=1, max_length=50)
    color: str = Field(default="#2563eb", pattern=r"^#[0-9A-Fa-f]{6}$")


class PatientTagAssignmentInput(BaseModel):
    tag_ids: List[str] = Field(default_factory=list, max_length=25)
    source: str = "patient_edit"


async def organization_duplicate_candidates(clinic_id: str, *, name: Optional[str] = None,
                                            phone: Optional[str] = None, email: Optional[str] = None,
                                            date_of_birth: Optional[str] = None) -> list[dict]:
    clinic = await db.clinics.find_one({"clinic_id": clinic_id}, {"_id": 0, "organization_id": 1}) or {}
    organization_id = clinic.get("organization_id")
    if not organization_id:
        return []
    branch_rows = await db.clinics.find(
        {"organization_id": organization_id}, {"_id": 0, "clinic_id": 1, "name": 1}
    ).to_list(100)
    branch_names = {row["clinic_id"]: row.get("name") for row in branch_rows}
    requested_email = str(email or "").strip().lower()
    requested_phone = _normalized_phone(phone)
    requested_name = " ".join(str(name or "").lower().split())
    matches = []
    async for patient in db.patients.find(
        {"organization_id": organization_id, "deleted_at": None},
        {"_id": 0, "patient_id": 1, "global_patient_id": 1, "clinic_id": 1,
         "name": 1, "phone": 1, "email": 1, "date_of_birth": 1},
    ):
        reasons = []
        if requested_email and requested_email == str(patient.get("email") or "").strip().lower():
            reasons.append("email")
        if requested_phone and requested_phone == _normalized_phone(patient.get("phone")):
            reasons.append("phone")
        existing_name = " ".join(str(patient.get("name") or "").lower().split())
        if requested_name and date_of_birth and requested_name == existing_name and date_of_birth == patient.get("date_of_birth"):
            reasons.append("name_and_date_of_birth")
        if reasons:
            matches.append({**patient, "branch_name": branch_names.get(patient.get("clinic_id"), "Unknown branch"),
                            "match_reasons": reasons, "is_current_branch": patient.get("clinic_id") == clinic_id})
    return matches[:20]


async def reject_organization_patient_duplicate(clinic_id: str, payload: dict) -> None:
    matches = await organization_duplicate_candidates(
        clinic_id, name=payload.get("name"), phone=payload.get("phone"), email=payload.get("email"),
        date_of_birth=payload.get("date_of_birth"),
    )
    if matches:
        raise HTTPException(409, detail={
            "message": "A possible patient match already exists in this organization. Review and use the existing record.",
            "duplicates": matches,
        })


def _safe_download_name(value: str) -> str:
    value = re.sub(r"[^A-Za-z0-9._ -]", "_", Path(value or "document").name).strip(" .")
    return value[:150] or "document"


def _validate_document(content: bytes, extension: str) -> str:
    if not content:
        raise HTTPException(422, "The selected file is empty")
    if len(content) > MAX_DOCUMENT_BYTES:
        raise HTTPException(413, "Documents must be 10 MB or smaller")
    mime = ALLOWED_DOCUMENTS.get(extension)
    if not mime:
        raise HTTPException(415, "Supported files: PDF, PNG, JPG, WEBP, TXT, CSV, DOCX and XLSX")
    signatures = {
        ".pdf": content.startswith(b"%PDF-"),
        ".png": content.startswith(b"\x89PNG\r\n\x1a\n"),
        ".jpg": content.startswith(b"\xff\xd8\xff"),
        ".jpeg": content.startswith(b"\xff\xd8\xff"),
        ".webp": len(content) >= 12 and content[:4] == b"RIFF" and content[8:12] == b"WEBP",
        ".docx": content.startswith(b"PK\x03\x04"),
        ".xlsx": content.startswith(b"PK\x03\x04"),
    }
    if extension in signatures and not signatures[extension]:
        raise HTTPException(415, "File contents do not match the selected file type")
    if extension in {".txt", ".csv"}:
        if b"\x00" in content:
            raise HTTPException(415, "Text documents cannot contain binary data")
        try:
            content.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise HTTPException(415, "Text documents must use UTF-8 encoding")
    return mime

class VitalsInput(BaseModel):
    encounter_id: Optional[str] = None
    appointment_id: Optional[str] = None
    height: Optional[float] = None
    weight: Optional[float] = None
    bmi: Optional[float] = None
    temperature: Optional[float] = None
    blood_pressure: Optional[str] = None
    pulse: Optional[int] = None
    spo2: Optional[float] = None
    respiratory_rate: Optional[int] = None
    blood_sugar: Optional[str] = None
    pain_score: Optional[int] = None
    notes: Optional[str] = None

class NoteInput(BaseModel):
    note_type: str
    note_content: str
    visibility: str = "internal"
    linked_entity_type: Optional[str] = None
    linked_entity_id: Optional[str] = None


async def resolve_patient_id(patient_id: str, user: dict) -> str:
    if patient_id == "me":
        if user.get("role") != "patient":
            raise HTTPException(400, "'me' only available for patient users")
        pdoc = await db.patients.find_one({"user_id": user["user_id"]}, {"_id": 0})
        if not pdoc:
            raise HTTPException(404, "Patient profile not found")
        return pdoc["patient_id"]
        
    if user.get("role") == "patient":
        pdoc = await db.patients.find_one({"user_id": user["user_id"]}, {"_id": 0})
        if not pdoc or pdoc["patient_id"] != patient_id:
            raise HTTPException(403, "Cannot view other patients")
            
    return patient_id


async def resolve_patient_scope(patient_id: str, user: dict) -> Tuple[str, str]:
    resolved_patient_id = await resolve_patient_id(patient_id, user)
    clinic_id = user.get("clinic_id")
    if clinic_id:
        return resolved_patient_id, clinic_id

    if user.get("role") == "patient":
        pdoc = await db.patients.find_one(
            {"patient_id": resolved_patient_id, "deleted_at": None},
            {"_id": 0, "clinic_id": 1}
        )
        if pdoc and pdoc.get("clinic_id"):
            return resolved_patient_id, pdoc["clinic_id"]

    raise HTTPException(400, "No clinic context")


async def resolve_patient_read_scope(patient_id: str, user: dict) -> Tuple[str, str, dict]:
    """Keep staff reads branch-scoped and combine a patient's linked clinics."""
    resolved_patient_id, clinic_id = await resolve_patient_scope(patient_id, user)
    if user.get("role") != "patient":
        return resolved_patient_id, clinic_id, {
            "patient_id": resolved_patient_id, "clinic_id": clinic_id,
        }
    records = await db.patients.find(
        {"user_id": user["user_id"], "deleted_at": None},
        {"_id": 0, "patient_id": 1, "clinic_id": 1},
    ).to_list(500)
    pairs = [
        {"patient_id": row["patient_id"], "clinic_id": row["clinic_id"]}
        for row in records if row.get("patient_id") and row.get("clinic_id")
    ] or [{"patient_id": resolved_patient_id, "clinic_id": clinic_id}]
    return resolved_patient_id, clinic_id, {"$or": pairs}


def _with_scope(scope: dict, **conditions) -> dict:
    return {**scope, **conditions}


@router.get("/duplicate-check")
async def duplicate_check(name: Optional[str] = None, phone: Optional[str] = None,
                          email: Optional[str] = None, date_of_birth: Optional[str] = None,
                          user=Depends(require_permission("patients.view"))):
    if not any([phone, email, name and date_of_birth]):
        return {"matches": []}
    matches = await organization_duplicate_candidates(
        user.get("clinic_id"), name=name, phone=phone, email=email, date_of_birth=date_of_birth,
    )
    return {"matches": matches}


@router.get("/tags")
async def list_patient_tags(
    q: Optional[str] = None,
    include_archived: bool = False,
    user=Depends(require_permission("patients.view")),
):
    """Return the reusable tag catalog for the user's organization."""
    await ensure_patient_tag_indexes()
    organization_id = await _tag_organization_id(user.get("clinic_id"))
    query = {"organization_id": organization_id}
    if not include_archived:
        query["active"] = True
    if q:
        query["normalized_name"] = {"$regex": f"^{re.escape(_normalized_tag_name(q))}"}
    return await db.patient_tags.find(query, {"_id": 0}).sort("display_name", 1).to_list(200)


@router.post("/tags", status_code=201)
async def create_patient_tag(payload: PatientTagInput, user=Depends(require_permission("patients.edit"))):
    await ensure_patient_tag_indexes()
    organization_id = await _tag_organization_id(user.get("clinic_id"))
    normalized_name = _normalized_tag_name(payload.name)
    if not normalized_name:
        raise HTTPException(422, "Tag name is required")
    existing = await db.patient_tags.find_one(
        {"organization_id": organization_id, "normalized_name": normalized_name}, {"_id": 0}
    )
    if existing:
        if not existing.get("active", True):
            await db.patient_tags.update_one(
                {"tag_id": existing["tag_id"], "organization_id": organization_id},
                {"$set": {"active": True, "color": payload.color, "updated_at": utcnow()}},
            )
            existing.update({"active": True, "color": payload.color, "updated_at": utcnow()})
        return existing
    now = utcnow()
    tag = {
        "tag_id": gen_id("ptag"), "organization_id": organization_id,
        "display_name": " ".join(payload.name.strip().split()), "normalized_name": normalized_name,
        "color": payload.color, "active": True, "created_by": user.get("user_id"),
        "created_at": now, "updated_at": now,
    }
    await db.patient_tags.insert_one(tag.copy())
    return tag


@router.patch("/tags/{tag_id}")
async def update_patient_tag(tag_id: str, payload: PatientTagInput, user=Depends(require_permission("patients.edit"))):
    organization_id = await _tag_organization_id(user.get("clinic_id"))
    normalized_name = _normalized_tag_name(payload.name)
    result = await db.patient_tags.update_one(
        {"tag_id": tag_id, "organization_id": organization_id},
        {"$set": {"display_name": " ".join(payload.name.strip().split()),
                  "normalized_name": normalized_name, "color": payload.color, "updated_at": utcnow()}},
    )
    if not result.matched_count:
        raise HTTPException(404, "Patient tag not found")
    return await db.patient_tags.find_one({"tag_id": tag_id, "organization_id": organization_id}, {"_id": 0})


@router.delete("/tags/{tag_id}")
async def archive_patient_tag(tag_id: str, user=Depends(require_permission("patients.edit"))):
    organization_id = await _tag_organization_id(user.get("clinic_id"))
    result = await db.patient_tags.update_one(
        {"tag_id": tag_id, "organization_id": organization_id},
        {"$set": {"active": False, "updated_at": utcnow()}},
    )
    if not result.matched_count:
        raise HTTPException(404, "Patient tag not found")
    return {"success": True}


@router.put("/tag-assignments/{patient_id}")
async def replace_patient_tags(
    patient_id: str,
    payload: PatientTagAssignmentInput,
    user=Depends(require_permission("patients.edit", "encounters.edit")),
):
    """Atomically replace a patient's tags within the caller's organization."""
    if payload.source != "encounter" and not await has_permission(user, "patients.edit"):
        raise HTTPException(403, "Patient-profile tag changes require patients.edit")
    await ensure_patient_tag_indexes()
    patient_id, clinic_id = await resolve_patient_scope(patient_id, user)
    patient = await db.patients.find_one(
        {"patient_id": patient_id, "clinic_id": clinic_id, "deleted_at": None}, {"_id": 0}
    )
    if not patient:
        raise HTTPException(404, "Patient not found")
    organization_id = await _tag_organization_id(clinic_id)
    tag_ids = list(dict.fromkeys(payload.tag_ids))
    if payload.source not in {"patient_create", "patient_edit", "encounter"}:
        raise HTTPException(422, "Invalid tag assignment source")
    tags = await db.patient_tags.find(
        {"organization_id": organization_id, "tag_id": {"$in": tag_ids}, "active": True}, {"_id": 0}
    ).to_list(25)
    if len(tags) != len(tag_ids):
        raise HTTPException(422, "One or more tags are invalid for this organization")
    now = utcnow()
    await db.patient_tag_assignments.delete_many(
        {"organization_id": organization_id, "patient_id": patient_id, "tag_id": {"$nin": tag_ids}}
    )
    for tag_id in tag_ids:
        await db.patient_tag_assignments.update_one(
            {"organization_id": organization_id, "patient_id": patient_id, "tag_id": tag_id},
            {"$set": {"clinic_id": clinic_id, "global_patient_id": patient.get("global_patient_id"),
                      "source": payload.source, "assigned_by": user.get("user_id"), "updated_at": now},
             "$setOnInsert": {"assignment_id": gen_id("pta"), "created_at": now}},
            upsert=True,
        )
    await db.patients.update_one(
        {"patient_id": patient_id, "clinic_id": clinic_id},
        {"$set": {"tag_ids": tag_ids, "tags_updated_at": now}},
    )
    return {"patient_id": patient_id, "tags": tags}


async def _attach_patient_tags(rows: list[dict], organization_id: str) -> None:
    tag_ids = {tag_id for row in rows for tag_id in row.get("tag_ids", [])}
    if not tag_ids:
        for row in rows:
            row["tags"] = []
        return
    tags = await db.patient_tags.find(
        {"organization_id": organization_id, "tag_id": {"$in": list(tag_ids)}}, {"_id": 0}
    ).to_list(500)
    tag_map = {tag["tag_id"]: tag for tag in tags}
    for row in rows:
        row["tags"] = [tag_map[tag_id] for tag_id in row.get("tag_ids", []) if tag_id in tag_map]


@router.get("/{patient_id}")
async def get_patient_360(patient_id: str, user=Depends(require_permission("patients.view", "patients.view_details", "patient_portal.view_profile"))):
    patient_id, cid, read_scope = await resolve_patient_read_scope(patient_id, user)

    p = await db.patients.find_one({"patient_id": patient_id, "clinic_id": cid, "deleted_at": None}, {"_id": 0})
    if not p:
        raise HTTPException(404, "Patient not found")

    # Older portal-linked patient records may keep the login email only on the
    # user document. Surface it consistently so editing the patient profile
    # never presents an unexpectedly blank email field.
    if not p.get("email") and p.get("user_id"):
        linked_user = await db.users.find_one(
            {"user_id": p["user_id"]}, {"_id": 0, "email": 1}
        )
        if linked_user and linked_user.get("email"):
            p["email"] = linked_user["email"]

    can_view_medical = await has_permission(user, "patients.view_medical_history")
    can_view_billing = await has_permission(user, "billing.view") or user.get("role") == "patient"
    

    # Fetch stats
    stats = {}
    stats["total_appointments"] = await db.appointments.count_documents(read_scope)
    stats["total_encounters"] = await db.encounters.count_documents(
        _with_scope(read_scope, status={"$in": ["Completed", "completed", "Closed", "closed"]})
    )
    
    pending_followups = await db.followups.count_documents({
        **read_scope,
        "deleted_at": None,
        "status": {"$in": ACTIONABLE_FOLLOWUP_STATUSES},
    })
    stats["pending_followups"] = pending_followups

    if can_view_billing:
        from routes.billing_routes import _money_fields
        invoices = await db.invoices.find(
            _with_scope(read_scope, status={"$nin": ["Draft", "Cancelled"]}),
            {"_id": 0},
        ).to_list(1000)
        converted = [_money_fields(row) for row in invoices]
        stats["total_billed"] = sum(row.get("total", 0) for row in converted)
        stats["total_paid"] = sum(row.get("paid_amount", 0) for row in converted)
        stats["pending_amount"] = sum(row.get("balance_amount", 0) for row in converted)

    p["stats"] = stats
    
    # Redact sensitive info if missing permission
    if not can_view_medical and user.get("role") != "patient":
        p.pop("allergies", None)
        p.pop("allergies_json", None)
        p.pop("medical_history", None)
        p.pop("medical_history_text", None)
        p.pop("chronic_conditions_json", None)
        p.pop("current_medications_json", None)
        p.pop("risk_flags_json", None)

    # Tags are internal clinic workflow metadata and never exposed to patient accounts.
    if user.get("role") == "patient":
        p.pop("tag_ids", None)
        p.pop("tags", None)
    else:
        await _attach_patient_tags([p], await _tag_organization_id(cid))

    return p


@router.get("/{patient_id}/clinical-summary")
async def get_patient_clinical_summary(
    patient_id: str,
    user=Depends(require_permission("patients.view", "patients.view_details", "patient_portal.view_profile")),
):
    """Permission-aware summary for the Patient 360 overview."""
    patient_id, cid, read_scope = await resolve_patient_read_scope(patient_id, user)
    patient = await db.patients.find_one(
        {"patient_id": patient_id, "clinic_id": cid, "deleted_at": None},
        {"_id": 0, "patient_id": 1},
    )
    if not patient:
        raise HTTPException(404, "Patient not found")

    now = utcnow()
    next_appointment = await db.appointments.find_one(
        _with_scope(read_scope, appointment_datetime={"$gte": now},
                    status={"$regex": r"^\s*(scheduled|confirmed)\s*$", "$options": "i"}),
        {"_id": 0}, sort=[("appointment_datetime", 1)],
    )
    pending_followup_filter = {
        **read_scope,
        "deleted_at": None,
        "status": {"$in": ACTIONABLE_FOLLOWUP_STATUSES},
    }
    pending_followups_count = await db.followups.count_documents(pending_followup_filter)
    pending_followups = await db.followups.find(
        pending_followup_filter,
        {"_id": 0},
    ).sort("recommended_date", 1).limit(10).to_list(10)
    last_visit = await db.visits.find_one(
        read_scope, {"_id": 0},
        sort=[("checked_in_at", -1), ("created_at", -1)],
    )
    operational = {
        "next_appointment": next_appointment,
        "pending_followups": pending_followups,
        "pending_followups_count": pending_followups_count,
        "last_visit": last_visit,
    }

    can_view_medical = user.get("role") in {"doctor", "patient"} or await has_permission(
        user, "patients.view_medical_history"
    ) or await has_permission(user, "patients.view_clinical_summary")
    if not can_view_medical:
        return {"clinical_access": False, **operational}

    active_chains = await db.treatment_chains.find(
        _with_scope(read_scope, status={"$in": ["Active", "active", "Open", "open"]}),
        {"_id": 0},
    ).sort("start_date", -1).limit(10).to_list(10)
    last_encounter = await db.encounters.find_one(
        _with_scope(read_scope, status={"$in": ["Completed", "completed", "Closed", "closed"]}),
        {"_id": 0, "internal_notes": 0},
        sort=[("closed_at", -1), ("encounter_datetime", -1)],
    )
    vital_history = await patient_vital_history(patient_id, cid, read_scope=read_scope)
    latest_vitals = vital_history[0] if vital_history else None
    recent_prescriptions = await db.prescriptions.find(
        read_scope, {"_id": 0},
    ).sort("created_at", -1).limit(5).to_list(5)
    current_medications = []
    seen_medications = set()
    for prescription in recent_prescriptions:
        for item in prescription.get("items") or prescription.get("medicines") or []:
            name = str(item.get("medicine_name") or item.get("name") or "").strip()
            key = name.lower()
            if name and key not in seen_medications:
                seen_medications.add(key)
                current_medications.append({**item, "prescribed_at": prescription.get("created_at")})

    recent_documents = []
    if user.get("role") != "patient" and await has_permission(user, "patients.view_documents"):
        recent_documents = await db.patient_documents.find(
            _with_scope(read_scope, deleted_at=None),
            {"_id": 0, "file_path": 0},
        ).sort("uploaded_at", -1).limit(5).to_list(5)
    elif user.get("role") == "patient" and await has_permission(user, "patient_portal.view_documents"):
        recent_documents = await db.patient_documents.find(
            _with_scope(read_scope, deleted_at=None, visibility="patient_visible"),
            {"_id": 0, "file_path": 0},
        ).sort("uploaded_at", -1).limit(5).to_list(5)

    return {
        "clinical_access": True,
        **operational,
        "active_chains": active_chains,
        "last_encounter": last_encounter,
        "latest_vitals": latest_vitals,
        "current_medications": current_medications[:10],
        "recent_documents": recent_documents,
    }

@router.get("/{patient_id}/appointments")
async def get_patient_appointments(patient_id: str, user=Depends(require_permission("appointments.view", "patient_portal.view_appointments"))):
    if user.get("role") == "patient" and patient_id == "me":
        from routes.appointment_routes import list_appointments
        rows = await list_appointments(user=user)
        for row in rows:
            row["doctor_name"] = (row.get("doctor") or {}).get("name")
            row["clinic_name"] = (row.get("clinic") or {}).get("name")
            row["service_name"] = (row.get("service") or {}).get("name")
        return rows
    patient_id, cid = await resolve_patient_scope(patient_id, user)
    
    appts = await db.appointments.find({"patient_id": patient_id, "clinic_id": cid}, {"_id": 0}).sort("appointment_datetime", -1).to_list(100)
    
    for a in appts:
        doc = await db.doctors.find_one({"doctor_id": a.get("doctor_id"), "clinic_id": cid}, {"_id": 0, "name": 1})
        svc = await db.services.find_one({"service_id": a.get("service_id"), "clinic_id": cid}, {"_id": 0, "name": 1, "color": 1})
        a["clinic"] = await db.clinics.find_one({"clinic_id": cid}, {"_id": 0, "name": 1, "address": 1})
        a["clinic_name"] = (a["clinic"] or {}).get("name")
        a["doctor_name"] = doc["name"] if doc else "Unknown"
        a["service_name"] = svc["name"] if svc else "Unknown Service"
        a["service_color"] = svc["color"] if svc else "#ccc"
        
    return appts

@router.get("/{patient_id}/encounters")
async def get_patient_encounters(patient_id: str, user=Depends(require_permission("encounters.view", "patient_portal.view_encounter_summaries"))):
    patient_id, cid, read_scope = await resolve_patient_read_scope(patient_id, user)
    
    encs = await db.encounters.find(read_scope, {"_id": 0}).sort("encounter_date", -1).to_list(100)
    
    for e in encs:
        doc = await db.doctors.find_one({"doctor_id": e.get("doctor_id")}, {"_id": 0, "name": 1})
        e["doctor_name"] = doc["name"] if doc else "Unknown"
        e["doctor"] = {"name": doc["name"]} if doc else None
        if user.get("role") == "patient" or not await has_permission(user, "encounters.view_internal_notes"):
            e.pop("internal_notes", None)
            
    return encs

@router.get("/{patient_id}/prescriptions")
async def get_patient_prescriptions(patient_id: str, user=Depends(require_permission("prescriptions.view", "patient_portal.view_prescriptions"))):
    patient_id, cid, read_scope = await resolve_patient_read_scope(patient_id, user)
    
    rx = await db.prescriptions.find(read_scope, {"_id": 0}).sort("created_at", -1).to_list(100)
    for r in rx:
        doc = await db.doctors.find_one({"doctor_id": r.get("doctor_id")}, {"_id": 0, "name": 1})
        r["doctor_name"] = doc["name"] if doc else "Unknown"
    return rx

@router.get("/{patient_id}/followups")
async def get_patient_followups(patient_id: str, user=Depends(require_permission("followups.view", "patient_portal.view_followups"))):
    patient_id, cid, read_scope = await resolve_patient_read_scope(patient_id, user)
    
    fups = await db.followups.find(_with_scope(read_scope, deleted_at=None), {"_id": 0}).sort("recommended_date", -1).to_list(100)
    for f in fups:
        doc = await db.doctors.find_one({"doctor_id": f.get("doctor_id")}, {"_id": 0, "name": 1})
        f["doctor_name"] = doc["name"] if doc else "Unknown"
    return fups

@router.get("/{patient_id}/invoices")
async def get_patient_invoices(patient_id: str, user=Depends(require_permission("billing.view", "patient_portal.view_invoices"))):
    patient_id, cid, read_scope = await resolve_patient_read_scope(patient_id, user)
    
    invs = await db.invoices.find(read_scope, {"_id": 0}).sort("invoice_date", -1).to_list(100)
    from routes.billing_routes import _money_fields, _enrich_invoice_display
    if user.get("role") == "patient":
        invs = [row for row in invs if row.get("status") not in {"Draft", "Cancelled"}]
    await _enrich_invoice_display(invs)
    return [_money_fields(row) for row in invs]

@router.get("/{patient_id}/payments")
async def get_patient_payments(patient_id: str, user=Depends(require_permission("billing.view", "patient_portal.view_invoices"))):
    patient_id, cid, read_scope = await resolve_patient_read_scope(patient_id, user)
    
    pmts = await db.payments.find(read_scope, {"_id": 0}).sort("payment_date", -1).to_list(100)
    return pmts

@router.get("/{patient_id}/documents")
async def get_patient_documents(patient_id: str, user=Depends(require_permission("patients.view_documents", "patient_portal.view_documents"))):
    patient_id, cid, read_scope = await resolve_patient_read_scope(patient_id, user)
        
    query = _with_scope(read_scope, deleted_at=None)
    if user.get("role") == "patient":
        query["visibility"] = "patient_visible"
        
    docs = await db.patient_documents.find(query, {"_id": 0, "file_path": 0}).sort("uploaded_at", -1).to_list(100)
    uploader_ids = list({d.get("uploaded_by") for d in docs if d.get("uploaded_by")})
    uploaders = await db.users.find({"user_id": {"$in": uploader_ids}}, {"_id": 0, "user_id": 1, "name": 1}).to_list(None) if uploader_ids else []
    uploader_names = {u["user_id"]: u.get("name", "Unknown") for u in uploaders}
    for document in docs:
        document["uploaded_by_name"] = uploader_names.get(document.get("uploaded_by"), "Unknown")
    return docs


@router.post("/{patient_id}/documents", status_code=201)
async def upload_patient_document(
    patient_id: str,
    file: UploadFile = File(...),
    title: str = Form(...),
    document_type: str = Form("other"),
    visibility: str = Form("internal"),
    notes: Optional[str] = Form(None),
    encounter_id: Optional[str] = Form(None),
    user=Depends(require_permission("patients.upload_documents")),
):
    patient_id, cid = await resolve_patient_scope(patient_id, user)
    if not await db.patients.find_one({"patient_id": patient_id, "clinic_id": cid, "deleted_at": None}):
        raise HTTPException(404, "Patient not found")
    clean_title = title.strip()
    if not clean_title or len(clean_title) > 120:
        raise HTTPException(422, "Title is required and must be 120 characters or fewer")
    if visibility not in {"internal", "clinical", "patient_visible"}:
        raise HTTPException(422, "Invalid document visibility")
    if document_type not in {"lab_report", "imaging", "prescription", "referral", "consent", "insurance", "other"}:
        raise HTTPException(422, "Invalid document type")
    if encounter_id and not await db.encounters.find_one({"encounter_id": encounter_id, "patient_id": patient_id, "clinic_id": cid}):
        raise HTTPException(422, "Encounter does not belong to this patient")

    original_name = _safe_download_name(file.filename or "document")
    extension = Path(original_name).suffix.lower()
    content = await file.read(MAX_DOCUMENT_BYTES + 1)
    mime_type = _validate_document(content, extension)
    document_id = str(uuid.uuid4())
    clinic_dir = DOCUMENT_ROOT / cid
    clinic_dir.mkdir(parents=True, exist_ok=True)
    stored_path = clinic_dir / f"{document_id}{extension}"
    stored_path.write_bytes(content)

    document = PatientDocument(
        id=document_id, clinic_id=cid, patient_id=patient_id, encounter_id=encounter_id,
        title=clean_title, document_type=document_type, file_path=str(stored_path),
        notes=notes.strip()[:1000] if notes else None, visibility=visibility,
        uploaded_by=user["user_id"],
    ).model_dump()
    document.update({"original_filename": original_name, "mime_type": mime_type, "size_bytes": len(content)})
    try:
        await db.patient_documents.insert_one(document.copy())
    except Exception:
        stored_path.unlink(missing_ok=True)
        raise
    from auth import log_audit
    await log_audit(actor_user_id=user["user_id"], action="patient_document_upload", clinic_id=cid, entity_type="patient_document", entity_id=document_id)
    document.pop("file_path", None)
    return document


async def _accessible_document(patient_id: str, document_id: str, user: dict) -> dict:
    patient_id, cid, read_scope = await resolve_patient_read_scope(patient_id, user)
    query = _with_scope(read_scope, id=document_id, deleted_at=None)
    if user.get("role") == "patient":
        query["visibility"] = "patient_visible"
    document = await db.patient_documents.find_one(query, {"_id": 0})
    if not document:
        raise HTTPException(404, "Document not found")
    return document


@router.get("/{patient_id}/documents/{document_id}/download")
async def download_patient_document(patient_id: str, document_id: str, user=Depends(require_permission("patients.view_documents", "patient_portal.download_documents"))):
    document = await _accessible_document(patient_id, document_id, user)
    stored_path = Path(document["file_path"])
    try:
        stored_path.resolve().relative_to(DOCUMENT_ROOT.resolve())
    except (ValueError, OSError):
        raise HTTPException(404, "Document file not found")
    if not stored_path.is_file():
        raise HTTPException(404, "Document file not found")
    return FileResponse(stored_path, media_type=document.get("mime_type", "application/octet-stream"), filename=_safe_download_name(document.get("original_filename", "document")))


@router.delete("/{patient_id}/documents/{document_id}")
async def delete_patient_document(patient_id: str, document_id: str, user=Depends(require_permission("patients.delete_documents"))):
    patient_id, cid = await resolve_patient_scope(patient_id, user)
    result = await db.patient_documents.update_one(
        {"id": document_id, "patient_id": patient_id, "clinic_id": cid, "deleted_at": None},
        {"$set": {"deleted_at": utcnow(), "deleted_by": user["user_id"], "updated_at": utcnow()}},
    )
    if result.matched_count == 0:
        raise HTTPException(404, "Document not found")
    from auth import log_audit
    await log_audit(actor_user_id=user["user_id"], action="patient_document_delete", clinic_id=cid, entity_type="patient_document", entity_id=document_id)
    return {"success": True}

async def patient_vital_history(patient_id, cid, read_scope=None):
    scope = read_scope or {"patient_id": patient_id, "clinic_id": cid}
    manual = await db.patient_vitals.find(scope, {"_id": 0}).sort("recorded_at", -1).to_list(100)
    encounters = await db.encounters.find(_with_scope(scope, vitals={"$exists": True}),
        {"_id": 0, "encounter_id": 1, "encounter_datetime": 1, "updated_at": 1, "created_at": 1, "vitals": 1}).to_list(1000)
    by_encounter = {row.get("encounter_id"): row for row in manual if row.get("encounter_id")}
    for enc in encounters:
        values = enc.get("vitals") or {}
        if not values: continue
        row = by_encounter.get(enc["encounter_id"], {"id": enc["encounter_id"], "encounter_id": enc["encounter_id"]})
        for target, aliases in {"blood_pressure": ["bp", "blood_pressure"], "temperature": ["temp", "temperature"],
                "respiratory_rate": ["respiration", "respiratory_rate"], "pulse": ["pulse", "heart_rate"],
                "spo2": ["spo2"], "weight": ["weight"], "height": ["height"]}.items():
            for key in aliases:
                if key in values: row[target] = values[key]; break
        row["recorded_at"] = enc.get("encounter_datetime") or enc.get("created_at") or enc.get("updated_at")
        if enc["encounter_id"] not in by_encounter: manual.append(row)
    return sorted(manual, key=lambda row: str(row.get("recorded_at") or ""), reverse=True)[:100]


@router.get("/{patient_id}/vitals")
async def get_patient_vitals(patient_id: str, user=Depends(require_permission("vitals.view", "patients.view_clinical_summary"))):
    patient_id, cid = await resolve_patient_scope(patient_id, user)
    if user.get("role") == "patient":
        raise HTTPException(403, "Patients cannot view internal vitals directly")
        
    return await patient_vital_history(patient_id, cid)

@router.post("/{patient_id}/vitals")
async def add_patient_vitals(patient_id: str, payload: VitalsInput, user=Depends(require_permission("patients.add_vitals"))):
    patient_id, cid = await resolve_patient_scope(patient_id, user)
    doc = PatientVital(
        clinic_id=cid,
        patient_id=patient_id,
        recorded_by=user.get("user_id"),
        **payload.model_dump(exclude_unset=True)
    ).model_dump()
    await db.patient_vitals.insert_one(doc.copy())
    return doc

@router.get("/{patient_id}/notes")
async def get_patient_notes(patient_id: str, user=Depends(require_permission("patients.view_notes"))):
    patient_id, cid = await resolve_patient_scope(patient_id, user)
    if user.get("role") == "patient":
        raise HTTPException(403, "Access denied")
        
    query = {"patient_id": patient_id, "clinic_id": cid, "deleted_at": None}
    if not await has_permission(user, "patients.view_internal_notes"):
        query["visibility"] = {"$ne": "internal"}
        
    notes = await db.patient_notes.find(query, {"_id": 0}).sort("created_at", -1).to_list(100)
    for n in notes:
        u = await db.users.find_one({"user_id": n.get("created_by")}, {"_id": 0, "name": 1})
        n["created_by_name"] = u["name"] if u else "System"
    return notes

@router.post("/{patient_id}/notes")
async def add_patient_note(patient_id: str, payload: NoteInput, user=Depends(require_permission("patients.add_notes"))):
    doc = PatientNote(
        clinic_id=user.get("clinic_id"),
        patient_id=patient_id,
        created_by=user.get("user_id"),
        **payload.model_dump()
    ).model_dump()
    await db.patient_notes.insert_one(doc.copy())
    return doc

@router.get("/{patient_id}/timeline")
async def get_patient_timeline(patient_id: str, user=Depends(require_permission("patients.view_timeline", "patient_portal.view_encounter_summaries"))):
    patient_id, cid, read_scope = await resolve_patient_read_scope(patient_id, user)
    is_patient = user.get("role") == "patient"

    events = []
    
    # Collect from appointments
    appts = await db.appointments.find(read_scope, {"_id": 0}).to_list(None)
    for a in appts:
        events.append({
            "type": "appointment",
            "date": a.get("created_at"),
            "title": "Appointment Booked",
            "desc": f"Status: {a.get('status')} | Date: {a.get('appointment_datetime')}",
            "data": ({k: a.get(k) for k in ("appointment_id", "appointment_datetime", "status", "consultation_mode")} if is_patient else a)
        })
        
    # Collect from encounters
    encs = await db.encounters.find(read_scope, {"_id": 0}).to_list(None)
    for e in encs:
        events.append({
            "type": "encounter",
            "date": e.get("created_at"),
            "title": "Encounter Started",
            "desc": f"Status: {e.get('status')}",
            "data": ({k: e.get(k) for k in ("encounter_id", "encounter_datetime", "status", "chief_complaint", "diagnosis", "clinical_notes", "doctor_comments")} if is_patient else e)
        })
        
    # Collect from rx
    rx = await db.prescriptions.find(read_scope, {"_id": 0}).to_list(None)
    for r in rx:
        events.append({
            "type": "prescription",
            "date": r.get("created_at"),
            "title": "Prescription Issued",
            "desc": f"Medicines: {len(r.get('items', r.get('medicines', [])))}",
            "data": ({k: r.get(k) for k in ("prescription_id", "encounter_id", "items", "notes", "prescription_notes", "created_at")} if is_patient else r)
        })
        
    # Collect from invoices
    invoice_query = dict(read_scope)
    if is_patient:
        invoice_query["status"] = {"$nin": ["Draft", "Cancelled"]}
    invs = await db.invoices.find(invoice_query, {"_id": 0}).to_list(None)
    for i in invs:
        events.append({
            "type": "invoice",
            "date": i.get("created_at"),
            "title": "Invoice Created",
            "desc": f"Total: {i.get('total')} | Status: {i.get('status')}",
            "data": ({k: i.get(k) for k in ("invoice_id", "invoice_number", "invoice_date", "status", "total", "total_minor", "currency")} if is_patient else i)
        })
        
    # Sort timeline desc
    events.sort(key=lambda x: str(x.get("date") or ""), reverse=True)
    return events

@router.patch("/{patient_id}")
async def update_patient_profile(patient_id: str, payload: dict, user=Depends(require_permission("patients.edit"))):
    patient_id, cid = await resolve_patient_scope(patient_id, user)
    payload.pop("patient_id", None)
    payload.pop("clinic_id", None)
    payload.pop("_id", None)
    payload.pop("tag_ids", None)
    payload.pop("tags", None)
    payload.pop("organization_id", None)
    
    res = await db.patients.update_one({"patient_id": patient_id, "clinic_id": cid}, {"$set": payload})
    if res.matched_count == 0:
        raise HTTPException(404, "Patient not found")
    return {"success": True}
from fastapi import Request
from pydantic import BaseModel


class BulkPatientAction(BaseModel):
    patient_ids: List[str]
    action: str # activate, deactivate, delete, restore

@router.get("")
async def list_patients_x(
    q: Optional[str] = None,
    status: Optional[str] = None,
    gender: Optional[str] = None,
    include_deleted: bool = False,
    tag_ids: Optional[str] = None,
    user=Depends(require_permission("patients.view"))
):
    cid = user.get("clinic_id")
    query = {"clinic_id": cid}
    
    if not include_deleted:
        query["deleted_at"] = None
        
    if status:
        query["status"] = status
        
    if gender:
        query["gender"] = gender

    selected_tag_ids = list(dict.fromkeys(filter(None, (tag_ids or "").split(","))))
    if selected_tag_ids:
        organization_id = await _tag_organization_id(cid)
        valid_count = await db.patient_tags.count_documents({
            "organization_id": organization_id, "tag_id": {"$in": selected_tag_ids}, "active": True,
        })
        if valid_count != len(selected_tag_ids):
            raise HTTPException(422, "One or more tag filters are invalid for this organization")
        query["tag_ids"] = {"$all": selected_tag_ids}
        
    if q:
        query["$or"] = [
            {"name": {"$regex": q, "$options": "i"}},
            {"phone": {"$regex": q, "$options": "i"}},
            {"email": {"$regex": q, "$options": "i"}},
            {"patient_id": {"$regex": q, "$options": "i"}}
        ]
        
    pts = await db.patients.find(query, {"_id": 0}).sort("created_at", -1).to_list(500)
    await _attach_patient_tags(pts, await _tag_organization_id(cid))
    
    # attach assigned doctors
    doc_ids = list(set([p.get("assigned_doctor_id") for p in pts if p.get("assigned_doctor_id")]))
    if doc_ids:
        docs = await db.users.find({"user_id": {"$in": doc_ids}}, {"_id": 0, "user_id": 1, "name": 1}).to_list(None)
        dmap = {d["user_id"]: d["name"] for d in docs}
        for p in pts:
            p["assigned_doctor_name"] = dmap.get(p.get("assigned_doctor_id"))
            
    return pts

@router.post("/{patient_id}/link-to-current-branch")
async def link_patient_to_current_branch(patient_id: str,
                                         user=Depends(require_permission("patients.create"))):
    cid = user.get("clinic_id")
    target_clinic = await db.clinics.find_one({"clinic_id": cid}, {"_id": 0, "organization_id": 1}) or {}
    source = await db.patients.find_one({"patient_id": patient_id, "deleted_at": None}, {"_id": 0})
    if not source or not target_clinic.get("organization_id") or source.get("organization_id") != target_clinic.get("organization_id"):
        raise HTTPException(404, "Patient is not available in this organization")
    existing = await db.patients.find_one(
        {"clinic_id": cid, "global_patient_id": source.get("global_patient_id"), "deleted_at": None}, {"_id": 0}
    )
    if existing:
        return existing
    copied_fields = {key: source.get(key) for key in PatientInput.model_fields if source.get(key) is not None}
    local = Patient(patient_id=gen_id("pat"), clinic_id=cid, created_by=user.get("user_id"), **copied_fields).model_dump()
    local.update({"organization_id": target_clinic["organization_id"], "branch_id": cid,
                  "global_patient_id": source.get("global_patient_id"), "linked_from_patient_id": patient_id})
    await db.patients.insert_one(local.copy())
    from auth import log_audit
    await log_audit(actor_user_id=user["user_id"], action="patient_link_to_branch", clinic_id=cid,
                    entity_type="patient", entity_id=local["patient_id"],
                    metadata={"source_patient_id": patient_id, "global_patient_id": source.get("global_patient_id")})
    return local


@router.post("")
async def create_patient_x(payload: PatientInput, user=Depends(require_permission("patients.create"))):
    cid = user.get("clinic_id")
    await reject_organization_patient_duplicate(cid, payload.model_dump())
            
    pid = gen_id("pat")
    doc = Patient(
        patient_id=pid,
        clinic_id=cid,
        created_by=user.get("user_id"),
        **payload.model_dump(exclude_unset=True)
    ).model_dump()
    from organization import tenant_tags
    doc.update(await tenant_tags(cid))
    gid = gen_id("gpat")
    doc["global_patient_id"] = gid
    await db.global_patients.insert_one({
        "global_patient_id": gid, "canonical_name": doc.get("name"),
        "canonical_email": str(doc.get("email") or "").lower() or None,
        "canonical_phone": doc.get("phone"), "verified_user_id": doc.get("user_id"),
        "linkage_provenance": "clinic_record_creation", "created_at": utcnow(), "updated_at": utcnow(),
    })
    
    await db.patients.insert_one(doc.copy())
    
    from auth import log_audit
    await log_audit(actor_user_id=user["user_id"], action="patient_create", clinic_id=cid, entity_type="patient", entity_id=pid)
    
    return doc

@router.delete("/{patient_id}")
async def soft_delete_patient_x(patient_id: str, user=Depends(require_permission("patients.delete"))):
    patient_id, cid = await resolve_patient_scope(patient_id, user)
    existing = await db.patients.find_one(
        {"patient_id": patient_id, "clinic_id": cid}, {"_id": 0, "patient_id": 1, "deleted_at": 1}
    )
    if existing is None:
        raise HTTPException(404, "Patient not found")
    if existing.get("deleted_at"):
        return {"success": True, "message": "Patient is already archived."}

    # Patient identities are never hard-deleted through the operational UI.
    # Even an apparently unused record may be referenced by an audit event or
    # external message, and the accepted workflow promises restoration.
    archived_at = utcnow()
    await db.patients.update_one(
        {"patient_id": patient_id, "clinic_id": cid, "deleted_at": None},
        {"$set": {"deleted_at": archived_at, "status": "Deleted",
                  "updated_at": archived_at, "updated_by": user["user_id"]}},
    )
    msg = "Patient archived. Clinical and audit history was retained."
        
    from auth import log_audit
    await log_audit(actor_user_id=user["user_id"], action="patient_delete", clinic_id=cid, entity_type="patient", entity_id=patient_id)
    return {"success": True, "message": msg}

@router.post("/{patient_id}/restore")
async def restore_patient_x(patient_id: str, user=Depends(require_permission("patients.restore"))):
    patient_id, cid = await resolve_patient_scope(patient_id, user)
    
    res = await db.patients.update_one(
        {"patient_id": patient_id, "clinic_id": cid},
        {"$set": {"deleted_at": None, "status": "Active", "updated_at": utcnow(),
                  "updated_by": user["user_id"]}}
    )
    if res.matched_count == 0:
        raise HTTPException(404, "Patient not found")
        
    from auth import log_audit
    await log_audit(actor_user_id=user["user_id"], action="patient_restore", clinic_id=cid, entity_type="patient", entity_id=patient_id)
    return {"success": True}

@router.post("/bulk")
async def bulk_patients_action(payload: BulkPatientAction, user=Depends(require_permission("patients.bulk_actions", "patients.delete", "patients.edit"))):
    cid = user.get("clinic_id")
    action = payload.action
    ids = payload.patient_ids
    
    if action == "activate":
        await db.patients.update_many({"patient_id": {"$in": ids}, "clinic_id": cid}, {"$set": {"status": "Active"}})
    elif action == "deactivate":
        await db.patients.update_many({"patient_id": {"$in": ids}, "clinic_id": cid}, {"$set": {"status": "Inactive"}})
    elif action == "delete":
        # Check permissions for delete
        if not await has_permission(user, "patients.delete"):
            raise HTTPException(403, "Missing patients.delete permission")
        await db.patients.update_many({"patient_id": {"$in": ids}, "clinic_id": cid}, {"$set": {"deleted_at": utcnow(), "status": "Deleted"}})
    elif action == "restore":
        if not await has_permission(user, "patients.restore"):
            raise HTTPException(403, "Missing patients.restore permission")
        await db.patients.update_many({"patient_id": {"$in": ids}, "clinic_id": cid}, {"$set": {"deleted_at": None, "status": "Active"}})
    else:
        raise HTTPException(400, "Invalid bulk action")
        
    from auth import log_audit
    await log_audit(actor_user_id=user["user_id"], action=f"patient_bulk_{action}", clinic_id=cid, entity_type="patient", entity_id="bulk")
    
    return {"success": True, "count": len(ids)}

