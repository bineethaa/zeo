"""Encounter, Prescription, Follow-up, Treatment chain routes."""
from fastapi import APIRouter, HTTPException, Depends
from typing import Optional
from pydantic import BaseModel
import re
from db import db
from models import (
    gen_id,
    utcnow,
    EncounterUpdate,
    PrescriptionInput,
    FollowUpInput,
)
from auth import get_current_user, require_role, log_audit
from permissions import require_permission
from clinical_scope import doctor_self_filter
from appointment_policy import is_terminal_appointment

router = APIRouter(prefix="/api", tags=["clinical"])
from routes.doctor_chain_routes import router as doctor_chain_router
router.include_router(doctor_chain_router)


def _normalize_medication_name(value: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9]+", " ", (value or "").lower())).strip()


async def ensure_clinical_indexes():
    await db.medication_catalog.create_index([("clinic_id", 1), ("normalized_name", 1)], unique=True)
    await db.medication_catalog.create_index([("clinic_id", 1), ("normalized_aliases", 1)])
    await db.body_charts.create_index([("encounter_id", 1), ("created_at", -1)])
    async for chart in db.body_charts.find({}, {"_id": 1, "figure_gender": 1, "regions": 1, "schema_version": 1}):
        if chart.get("schema_version") == 2:
            continue
        await db.body_charts.update_one({"_id": chart["_id"]}, {"$set": {
            "schema_version": 2,
            "figure_gender": chart.get("figure_gender") if chart.get("figure_gender") in {"female", "male", "unspecified"} else "unspecified",
            "regions": _normalize_body_regions(chart.get("regions") or []),
            "migrated_at": utcnow(),
        }})


class MedicationCatalogInput(BaseModel):
    name: str
    aliases: list[str] = []
    default_strength: Optional[str] = None
    default_dosage: Optional[str] = None
    default_frequency: Optional[str] = None
    default_duration: Optional[str] = None
    default_instructions: Optional[str] = None


def _serialize_medication(row: dict) -> dict:
    row = {k: v for k, v in row.items() if k != "_id"}
    row.pop("normalized_name", None)
    row.pop("normalized_aliases", None)
    return row


async def _learn_prescription_items(clinic_id: str, items: list[dict], actor_id: str):
    for item in items:
        name = str(item.get("medicine_name") or "").strip()
        normalized = _normalize_medication_name(name)
        if not normalized:
            continue
        now = utcnow()
        await db.medication_catalog.update_one(
            {"clinic_id": clinic_id, "normalized_name": normalized},
            {
                "$setOnInsert": {
                    "medication_id": gen_id("med"), "clinic_id": clinic_id,
                    "name": name, "normalized_name": normalized, "aliases": [],
                    "normalized_aliases": [], "source": "confirmed_prescription",
                    "inventory_product_id": None, "location_inventory_enabled": False,
                    "created_by": actor_id, "created_at": now,
                },
                "$set": {
                    "default_strength": item.get("strength"), "default_dosage": item.get("dosage"),
                    "default_frequency": item.get("frequency"), "default_duration": item.get("duration"),
                    "default_instructions": item.get("instructions"), "updated_by": actor_id, "updated_at": now,
                },
                "$inc": {"usage_count": 1},
            },
            upsert=True,
        )


@router.get("/medications")
async def search_medications(q: str = "", limit: int = 20,
                             user=Depends(require_permission("prescriptions.create"))):
    clinic_id = user.get("clinic_id")
    if not clinic_id:
        raise HTTPException(403, "No clinic context")
    normalized = _normalize_medication_name(q)
    flt: dict = {"clinic_id": clinic_id}
    if normalized:
        safe = re.escape(normalized)
        flt["$or"] = [
            {"normalized_name": {"$regex": f"^{safe}"}},
            {"normalized_aliases": {"$regex": f"^{safe}"}},
        ]
    rows = await db.medication_catalog.find(flt, {"_id": 0}).sort(
        [("usage_count", -1), ("name", 1)]
    ).to_list(max(1, min(limit, 50)))
    return [_serialize_medication(row) for row in rows]


@router.post("/medications")
async def create_medication(payload: MedicationCatalogInput,
                            user=Depends(require_permission("prescriptions.create"))):
    clinic_id = user.get("clinic_id")
    name = payload.name.strip()
    normalized = _normalize_medication_name(name)
    if not clinic_id or not normalized:
        raise HTTPException(422, "Medication name is required")
    aliases = [value.strip() for value in payload.aliases if value.strip()]
    doc = {
        "medication_id": gen_id("med"), "clinic_id": clinic_id, "name": name,
        "normalized_name": normalized, "aliases": aliases,
        "normalized_aliases": list({_normalize_medication_name(value) for value in aliases if _normalize_medication_name(value)}),
        "source": "clinic_catalog", "usage_count": 0, "inventory_product_id": None,
        "location_inventory_enabled": False, "created_by": user["user_id"], "created_at": utcnow(),
        "updated_by": user["user_id"], "updated_at": utcnow(),
        **{key: value for key, value in payload.model_dump().items() if key.startswith("default_")},
    }
    try:
        await db.medication_catalog.insert_one(doc.copy())
    except Exception as exc:
        if "duplicate" in str(exc).lower() or "E11000" in str(exc):
            raise HTTPException(409, "Medication already exists in this clinic")
        raise
    await log_audit(actor_user_id=user["user_id"], action="medication_catalog_create",
                    clinic_id=clinic_id, entity_type="medication", entity_id=doc["medication_id"])
    return _serialize_medication(doc)


class ChainInput(BaseModel):
    patient_id: str
    primary_doctor_id: str
    title: str
    main_problem: Optional[str] = None


class StartEncounterInput(BaseModel):
    appointment_id: Optional[str] = None
    patient_id: str
    doctor_id: str
    treatment_chain_id: Optional[str] = None
    chief_complaint: Optional[str] = None
    chain_decision: Optional[str] = None  # continue | start_new | no_chain
    chain_title: Optional[str] = None
    chain_main_problem: Optional[str] = None


class EncounterAmendmentInput(BaseModel):
    reason: str
    note: str


async def _branch_context(clinic_id: str) -> tuple[dict, dict]:
    clinic = await db.clinics.find_one({"clinic_id": clinic_id}, {"_id": 0}) or {}
    organization = await db.organizations.find_one(
        {"organization_id": clinic.get("organization_id")}, {"_id": 0}
    ) or {}
    return clinic, organization


async def _patient_identity(patient_id: str) -> tuple[dict, list[str]]:
    from identity import patient_ids_for_identity
    return await patient_ids_for_identity(patient_id)


async def _chain_options(patient_id: str, clinic_id: str, appointment_id: Optional[str] = None) -> dict:
    patient, patient_ids = await _patient_identity(patient_id)
    clinic, _ = await _branch_context(clinic_id)
    organization_id = clinic.get("organization_id")
    chain_filter = {"status": {"$regex": "^active$", "$options": "i"}}
    if patient.get("global_patient_id"):
        chain_filter["$or"] = [
            {"global_patient_id": patient["global_patient_id"]},
            {"patient_id": {"$in": patient_ids}},
        ]
    else:
        chain_filter["patient_id"] = {"$in": patient_ids}
    if organization_id:
        chain_filter["$and"] = [{"$or": [{"organization_id": organization_id}, {"clinic_id": clinic_id}]}]
    chains = await db.treatment_chains.find(chain_filter, {"_id": 0}).sort("start_date", -1).to_list(100)
    suggested = None
    if appointment_id:
        appointment = await db.appointments.find_one(
            {"appointment_id": appointment_id, "clinic_id": clinic_id}, {"_id": 0}
        ) or {}
        suggested = appointment.get("treatment_chain_id")
        if not suggested and appointment.get("followup_id"):
            followup = await db.followups.find_one(
                {"followup_id": appointment["followup_id"]}, {"_id": 0, "treatment_chain_id": 1}
            ) or {}
            suggested = followup.get("treatment_chain_id")
    branch_ids = list({c.get("clinic_id") for c in chains if c.get("clinic_id")})
    branches = await db.clinics.find({"clinic_id": {"$in": branch_ids}}, {"_id": 0, "clinic_id": 1, "name": 1}).to_list(100)
    names = {b["clinic_id"]: b.get("name") for b in branches}
    for chain in chains:
        chain["branch_name"] = names.get(chain.get("clinic_id"), "Unknown branch")
        chain["suggested"] = chain.get("chain_id") == suggested
    return {"chains": chains, "suggested_chain_id": suggested, "requires_decision": bool(chains)}


@router.get("/encounters/chain-options/{patient_id}")
async def encounter_chain_options(patient_id: str, appointment_id: Optional[str] = None,
                                  user=Depends(require_permission("encounters.create"))):
    patient = await db.patients.find_one(
        {"patient_id": patient_id, "clinic_id": user.get("clinic_id"), "deleted_at": None}, {"_id": 0}
    )
    if not patient:
        raise HTTPException(404, "Patient not found in this branch")
    return await _chain_options(patient_id, user.get("clinic_id"), appointment_id)


# ---------- ENCOUNTERS ----------
@router.post("/encounters")
async def start_encounter(payload: StartEncounterInput, user=Depends(require_permission("encounters.create"))):
    cid = user.get("clinic_id")

    patient = await db.patients.find_one({
        "patient_id": payload.patient_id, "clinic_id": cid,
        # Patient records created by the current patient module persist
        # ``deleted_at: None``.  Older records may omit the field entirely, so
        # treating only a missing field as active breaks the receptionist ->
        # walk-in -> doctor encounter flow for every newly registered patient.
        "deleted_at": None,
        "status": {"$nin": ["deleted", "inactive"]},
    }, {"_id": 0, "patient_id": 1})
    if not patient:
        raise HTTPException(404, "Active patient not found in this clinic")
    doctor = await db.doctors.find_one({
        "doctor_id": payload.doctor_id, "clinic_id": cid,
        "status": {"$nin": ["deleted", "inactive", "suspended"]},
    }, {"_id": 0, "doctor_id": 1, "user_id": 1})
    if not doctor:
        raise HTTPException(404, "Active doctor not found in this clinic")
    if user.get("role") == "doctor" and doctor.get("user_id") != user.get("user_id"):
        raise HTTPException(403, "Doctors can only start encounters assigned to themselves")

    # Validate the appointment before any resume, chain creation or clinical write.
    if payload.appointment_id:
        appointment = await db.appointments.find_one(
            {"appointment_id": payload.appointment_id, "clinic_id": cid}, {"_id": 0}
        )
        if not appointment:
            raise HTTPException(404, "Appointment not found")
        if appointment.get("patient_id") != payload.patient_id or appointment.get("doctor_id") != payload.doctor_id:
            raise HTTPException(409, "Appointment patient and doctor must match the encounter")
        if is_terminal_appointment(appointment.get("status")):
            raise HTTPException(409, "A terminal appointment cannot start or reopen an encounter")

    # An encounter that is already in progress can be resumed immediately. A
    # check-in placeholder must still pass through the treatment-chain choice.
    if payload.appointment_id:
        open_existing = await db.encounters.find_one(
            {"appointment_id": payload.appointment_id, "clinic_id": cid}, {"_id": 0}
        )
        if open_existing and str(open_existing.get("status", "")).lower() in {"in_consultation", "open"} and not open_existing.get("closed_at"):
            await db.encounters.update_one(
                {"encounter_id": open_existing["encounter_id"]},
                {"$set": {"status": "in_consultation", "started_at": open_existing.get("started_at") or utcnow()}},
            )
            await db.appointments.update_one(
                {"appointment_id": payload.appointment_id, "clinic_id": cid},
                {"$set": {"status": "In Consultation"}},
            )
            await log_audit(actor_user_id=user["user_id"], action="encounter_resume", clinic_id=cid,
                            entity_type="encounter", entity_id=open_existing["encounter_id"])
            return await db.encounters.find_one({"encounter_id": open_existing["encounter_id"]}, {"_id": 0})

    options = await _chain_options(payload.patient_id, cid, payload.appointment_id)
    decision = (payload.chain_decision or "").strip().lower()
    chain_id = payload.treatment_chain_id
    if options["requires_decision"] and decision not in {"continue", "start_new"}:
        raise HTTPException(409, detail={
            "message": "Choose whether to continue an existing treatment chain or start a new one",
            "code": "treatment_chain_decision_required",
            "suggested_chain_id": options.get("suggested_chain_id"),
        })
    if decision == "continue":
        valid_ids = {row["chain_id"] for row in options["chains"]}
        if not chain_id or chain_id not in valid_ids:
            raise HTTPException(422, "Select an active treatment chain for this patient")
    elif decision == "start_new":
        title = str(payload.chain_title or "").strip()
        if not title:
            raise HTTPException(422, "A title is required for the new treatment chain")
        clinic, _ = await _branch_context(cid)
        chain_id = gen_id("chain")
        chain_doc = {
            "chain_id": chain_id, "clinic_id": cid, "branch_id": cid,
            "organization_id": clinic.get("organization_id"),
            "global_patient_id": (await _patient_identity(payload.patient_id))[0].get("global_patient_id"),
            "patient_id": payload.patient_id, "primary_doctor_id": payload.doctor_id,
            "title": title, "main_problem": payload.chain_main_problem or payload.chief_complaint,
            "status": "Active", "start_date": utcnow(), "created_by": user["user_id"],
        }
        await db.treatment_chains.insert_one(chain_doc.copy())
        await log_audit(actor_user_id=user["user_id"], action="treatment_chain_create",
                        clinic_id=cid, entity_type="treatment_chain", entity_id=chain_id,
                        metadata={"patient_id": payload.patient_id, "source": "encounter_start"})
    elif decision == "no_chain" and options["requires_decision"]:
        raise HTTPException(409, "An active treatment chain exists; explicitly continue it or start a new chain")
    elif not decision and options.get("suggested_chain_id"):
        raise HTTPException(409, detail={"message": "Confirm the suggested treatment chain before starting",
                                         "code": "treatment_chain_decision_required",
                                         "suggested_chain_id": options["suggested_chain_id"]})

    if payload.appointment_id:
        appointment = await db.appointments.find_one(
            {"appointment_id": payload.appointment_id, "clinic_id": cid}, {"_id": 0}
        )
        if not appointment:
            raise HTTPException(404, "Appointment not found")
        if is_terminal_appointment(appointment.get("status")):
            raise HTTPException(409, "A terminal appointment cannot start or reopen an encounter")
        existing = await db.encounters.find_one(
            {"appointment_id": payload.appointment_id, "clinic_id": cid}, {"_id": 0}
        )
        if existing:
            if str(existing.get("status", "")).lower() in {"completed", "closed"} or existing.get("closed_at"):
                raise HTTPException(409, "A completed encounter cannot be reopened; create an audited amendment instead")
            await db.encounters.update_one(
                {"encounter_id": existing["encounter_id"]},
                {"$set": {
                    "status": "in_consultation",
                    "started_at": existing.get("started_at") or utcnow(),
                    "updated_at": utcnow(),
                    "treatment_chain_id": chain_id,
                    "chain_decision": decision or "no_chain",
                    "chief_complaint": payload.chief_complaint or existing.get("chief_complaint"),
                }}
            )
            await db.appointments.update_one(
                {"appointment_id": payload.appointment_id},
                {"$set": {"status": "In Consultation"}}
            )
            await log_audit(actor_user_id=user["user_id"], action="encounter_resume", clinic_id=cid,
                            entity_type="encounter", entity_id=existing["encounter_id"])
            return await db.encounters.find_one({"encounter_id": existing["encounter_id"]}, {"_id": 0})

    enc_id = gen_id("enc")
    clinic_context, _ = await _branch_context(cid)
    doc = {
        "encounter_id": enc_id,
        "clinic_id": cid,
        "branch_id": cid,
        "organization_id": clinic_context.get("organization_id"),
        "patient_id": payload.patient_id,
        "doctor_id": payload.doctor_id,
        "appointment_id": payload.appointment_id,
        "treatment_chain_id": chain_id,
        "chain_decision": decision or "no_chain",
        "encounter_datetime": utcnow(),
        "chief_complaint": payload.chief_complaint,
        "symptoms": None,
        "vitals": {},
        "observations_list": [],
        "observations": None,
        "diagnosis": None,
        "clinical_notes": None,
        "doctor_comments": None,
        "internal_notes": None,
        "status": "in_consultation",
        "started_at": utcnow(),
        "created_at": utcnow(),
        "updated_at": utcnow(),
    }
    await db.encounters.insert_one(doc.copy())
    if payload.appointment_id:
        await db.appointments.update_one(
            {"appointment_id": payload.appointment_id},
            {"$set": {"status": "In Consultation", "encounter_id": enc_id}}
        )
    await log_audit(actor_user_id=user["user_id"], action="encounter_start", clinic_id=cid, entity_type="encounter", entity_id=enc_id,
                    metadata={"appointment_id": payload.appointment_id, "treatment_chain_id": chain_id,
                              "chain_decision": decision or "no_chain"})
    return doc


@router.get("/encounters")
async def list_encounters(
    patient_id: Optional[str] = None,
    doctor_id: Optional[str] = None,
    status: Optional[str] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    user=Depends(require_permission("encounters.view", "reception.view_encounter_summary", "patient_portal.view_encounter_summaries")),
):
    flt = {"clinic_id": user.get("clinic_id")}
    flt.update(await doctor_self_filter(db, user, doctor_id))
    if patient_id:
        flt["patient_id"] = patient_id
    if status:
        if status.lower() == "active":
            flt["status"] = {"$nin": ["Completed", "completed", "Closed", "closed", "Cancelled", "cancelled"]}
        else:
            flt["status"] = {"$regex": f"^{status}$", "$options": "i"}
    if date_from or date_to:
        flt["encounter_datetime"] = {}
        if date_from:
            flt["encounter_datetime"]["$gte"] = date_from + "T00:00:00+00:00"
        if date_to:
            flt["encounter_datetime"]["$lte"] = date_to + "T23:59:59+00:00"
    if user["role"] == "patient":
        p = await db.patients.find_one({"user_id": user["user_id"]}, {"_id": 0})
        if not p:
            return []
        _, patient_ids = await _patient_identity(p["patient_id"])
        clinic, _ = await _branch_context(p["clinic_id"])
        branch_ids = await db.clinics.distinct("clinic_id", {"organization_id": clinic.get("organization_id")})
        flt = {"clinic_id": {"$in": branch_ids or [p["clinic_id"]]}, "patient_id": {"$in": patient_ids}}
    rows = await db.encounters.find(flt, {"_id": 0}).sort("encounter_datetime", -1).to_list(500)
    appointment_ids = list({r.get("appointment_id") for r in rows if r.get("appointment_id")})
    encounter_ids = [r["encounter_id"] for r in rows if r.get("encounter_id")]
    appointments = await db.appointments.find(
        {"appointment_id": {"$in": appointment_ids}}, {"_id": 0, "appointment_id": 1, "service_id": 1}
    ).to_list(500) if appointment_ids else []
    visits = await db.visits.find(
        {"encounter_id": {"$in": encounter_ids}}, {"_id": 0, "encounter_id": 1, "service_id": 1}
    ).to_list(500) if encounter_ids else []
    appointment_service = {row["appointment_id"]: row.get("service_id") for row in appointments}
    visit_service = {row["encounter_id"]: row.get("service_id") for row in visits}
    service_ids = list({
        r.get("service_id") or appointment_service.get(r.get("appointment_id")) or visit_service.get(r.get("encounter_id"))
        for r in rows
        if r.get("service_id") or appointment_service.get(r.get("appointment_id")) or visit_service.get(r.get("encounter_id"))
    })
    services = await db.services.find(
        {"service_id": {"$in": service_ids}}, {"_id": 0, "service_id": 1, "name": 1, "price": 1}
    ).to_list(500) if service_ids else []
    service_map = {row["service_id"]: row for row in services}
    for r in rows:
        p = await db.patients.find_one({"patient_id": r["patient_id"]}, {"_id": 0})
        d = await db.doctors.find_one({"doctor_id": r["doctor_id"]}, {"_id": 0})
        r["patient"] = {"name": p["name"], "phone": p.get("phone")} if p else None
        r["doctor"] = {"name": d["name"]} if d else None
        service_id = r.get("service_id") or appointment_service.get(r.get("appointment_id")) or visit_service.get(r.get("encounter_id"))
        r["service_id"] = service_id
        r["service"] = service_map.get(service_id)
        branch = await db.clinics.find_one({"clinic_id": r.get("clinic_id")}, {"_id": 0, "name": 1, "timezone": 1})
        r["branch_name"] = branch.get("name") if branch else "Unknown branch"
        r["branch_timezone"] = branch.get("timezone") if branch else None
        if user["role"] == "patient":
            r.pop("internal_notes", None)
    return rows


@router.get("/encounters/{encounter_id}")
async def get_encounter(encounter_id: str, user=Depends(require_permission("encounters.view", "reception.view_encounter_summary", "patient_portal.view_encounter_summaries"))):
    enc = await db.encounters.find_one({"encounter_id": encounter_id}, {"_id": 0})
    if not enc:
        raise HTTPException(404, "Not found")
    # Tenant guard
    cross_branch = enc["clinic_id"] != user.get("clinic_id")
    if user["role"] == "patient":
        portal_patient = await db.patients.find_one({"user_id": user["user_id"]}, {"_id": 0})
        _, portal_patient_ids = await _patient_identity(portal_patient["patient_id"]) if portal_patient else ({}, [])
        if not portal_patient or enc["patient_id"] not in portal_patient_ids:
            raise HTTPException(403, "Forbidden")
    if user["role"] != "super_admin" and cross_branch:
        if user["role"] == "patient":
            pass
        elif user["role"] in {"doctor", "clinic_admin"}:
            source_branch, _ = await _branch_context(user.get("clinic_id"))
            encounter_branch, _ = await _branch_context(enc["clinic_id"])
            if not source_branch.get("organization_id") or source_branch.get("organization_id") != encounter_branch.get("organization_id"):
                raise HTTPException(403, "Forbidden")
            active_membership = await db.user_clinic_memberships.find_one({
                "user_id": user["user_id"], "organization_id": source_branch.get("organization_id"),
                "status": {"$in": ["active", "Active"]},
            }, {"_id": 0, "membership_id": 1})
            if not active_membership:
                # Backward-compatible active membership for legacy single-branch users.
                active_membership = await db.user_clinic_memberships.find_one({
                    "user_id": user["user_id"], "clinic_id": user.get("clinic_id"),
                    "status": {"$in": ["active", "Active"]},
                }, {"_id": 0, "membership_id": 1})
            if not active_membership:
                raise HTTPException(403, "Active organization membership is required")
            await log_audit(actor_user_id=user["user_id"], action="encounter_cross_branch_view",
                            clinic_id=user.get("clinic_id"), entity_type="encounter", entity_id=encounter_id,
                            metadata={"origin_branch_id": enc["clinic_id"]})
        else:
            raise HTTPException(403, "Forbidden")
    patient = await db.patients.find_one({"patient_id": enc["patient_id"]}, {"_id": 0})
    doctor = await db.doctors.find_one({"doctor_id": enc["doctor_id"]}, {"_id": 0})
    prescriptions = await db.prescriptions.find({"encounter_id": encounter_id}, {"_id": 0}).to_list(50)
    chain = None
    if enc.get("treatment_chain_id"):
        chain = await db.treatment_chains.find_one({"chain_id": enc["treatment_chain_id"]}, {"_id": 0})
        if chain:
            chain_doctor = await db.doctors.find_one(
                {"doctor_id": chain.get("primary_doctor_id")}, {"_id": 0, "name": 1}
            )
            chain["doctor_name"] = chain_doctor.get("name") if chain_doctor else "Unknown"
            _, identity_patient_ids = await _patient_identity(enc["patient_id"])
            origin_clinic, _ = await _branch_context(enc["clinic_id"])
            chain_encounters = await db.encounters.find(
                {"treatment_chain_id": chain["chain_id"], "patient_id": {"$in": identity_patient_ids},
                 "$or": [{"organization_id": origin_clinic.get("organization_id")},
                         {"clinic_id": {"$in": await db.clinics.distinct("clinic_id", {"organization_id": origin_clinic.get("organization_id")})}}]},
                {"_id": 0}
            ).sort("encounter_datetime", 1).to_list(100)
            chain_branch_ids = list({row.get("clinic_id") for row in chain_encounters if row.get("clinic_id")})
            branch_rows = await db.clinics.find(
                {"clinic_id": {"$in": chain_branch_ids}}, {"_id": 0, "clinic_id": 1, "name": 1, "timezone": 1}
            ).to_list(100)
            branch_map = {row["clinic_id"]: row for row in branch_rows}
            for row in chain_encounters:
                branch = branch_map.get(row.get("clinic_id"), {})
                row["branch_name"] = branch.get("name") or "Unknown branch"
                row["branch_timezone"] = branch.get("timezone")
            chain["encounters"] = chain_encounters
    origin_branch = await db.clinics.find_one(
        {"clinic_id": enc["clinic_id"]}, {"_id": 0, "clinic_id": 1, "name": 1, "timezone": 1}
    )
    activity = await db.audit_logs.find(
        {"entity_type": "encounter", "entity_id": encounter_id}, {"_id": 0}
    ).sort("created_at", 1).to_list(500)
    actor_ids = list({row.get("actor_user_id") for row in activity if row.get("actor_user_id")})
    actors = await db.users.find({"user_id": {"$in": actor_ids}}, {"_id": 0, "user_id": 1, "name": 1}).to_list(500)
    actor_map = {row["user_id"]: row.get("name") for row in actors}
    branch_ids = list({row.get("clinic_id") for row in activity if row.get("clinic_id")})
    activity_branches = await db.clinics.find({"clinic_id": {"$in": branch_ids}}, {"_id": 0, "clinic_id": 1, "name": 1}).to_list(100)
    activity_branch_map = {row["clinic_id"]: row.get("name") for row in activity_branches}
    for row in activity:
        row["actor_name"] = actor_map.get(row.get("actor_user_id"), "System")
        row["branch_name"] = activity_branch_map.get(row.get("clinic_id"), "Platform")
    if user["role"] == "patient":
        activity = []
    if user["role"] in {"patient", "receptionist"}:
        enc.pop("internal_notes", None)
    if user["role"] == "receptionist":
        operational_fields = {
            "encounter_id", "clinic_id", "patient_id", "doctor_id", "appointment_id",
            "treatment_chain_id", "encounter_datetime", "status", "started_at", "closed_at",
            "created_at", "updated_at",
        }
        enc = {key: value for key, value in enc.items() if key in operational_fields}
        patient = ({"patient_id": patient.get("patient_id"), "name": patient.get("name"),
                    "phone": patient.get("phone"), "gender": patient.get("gender"),
                    "tag_ids": patient.get("tag_ids", []), "tags": patient.get("tags", [])}
                   if patient else None)
        prescriptions = []
        chain = None
        activity = []
        
    return {"encounter": enc, "patient": patient, "doctor": doctor, "prescriptions": prescriptions,
            "chain": chain, "origin_branch": origin_branch, "activity": activity}


@router.patch("/encounters/{encounter_id}")
async def update_encounter(encounter_id: str, payload: EncounterUpdate, user=Depends(require_permission("encounters.edit"))):
    data = payload.model_dump(exclude_unset=True)
    current = await db.encounters.find_one(
        {"encounter_id": encounter_id, "clinic_id": user.get("clinic_id")}, {"_id": 0}
    )
    if not current:
        raise HTTPException(404, "Not found")
    if user.get("role") == "doctor":
        own_doctor = await db.doctors.find_one(
            {"user_id": user["user_id"], "clinic_id": user.get("clinic_id")},
            {"_id": 0, "doctor_id": 1},
        )
        if not own_doctor or current.get("doctor_id") != own_doctor.get("doctor_id"):
            raise HTTPException(403, "Doctors can only update their own encounters")
    if str(current.get("status", "")).lower() in {"completed", "closed"} or current.get("closed_at"):
        raise HTTPException(409, "Completed encounters are immutable; use an audited amendment workflow")
    # Extract follow-up flags before persisting the encounter
    requires_followup = data.pop("requires_followup", None)
    if requires_followup:
        raise HTTPException(422, "Schedule the follow-up using an available doctor slot before closing the encounter; a number of days is not a booking")
    followup_due_in_days = data.pop("followup_due_in_days", None)
    followup_reason = data.pop("followup_reason", None)
    followup_priority = data.pop("followup_priority", None)
    if data.get("treatment_chain_id"):
        options = await _chain_options(current["patient_id"], current["clinic_id"], current.get("appointment_id"))
        valid_chain_ids = {row["chain_id"] for row in options["chains"]}
        if data["treatment_chain_id"] not in valid_chain_ids and data["treatment_chain_id"] != current.get("treatment_chain_id"):
            raise HTTPException(422, "Treatment chain does not belong to this patient's organization history")
    data["updated_at"] = utcnow()
    if payload.status in ["In Progress", "in_consultation", "active"] and "started_at" not in data:
        enc_check = await db.encounters.find_one({"encounter_id": encounter_id})
        if enc_check and not enc_check.get("started_at"):
            data["started_at"] = utcnow()
    if payload.status in ["Completed", "Closed", "closed"]:
        merged = {**current, **data}
        missing = []
        if not str(merged.get("chief_complaint") or "").strip():
            missing.append("chief complaint")
        if not str(merged.get("diagnosis") or "").strip():
            missing.append("diagnosis")
        if not current.get("started_at"):
            missing.append("consultation start")
        if missing:
            raise HTTPException(422, f"Cannot close encounter; missing: {', '.join(missing)}")
        data["closed_at"] = utcnow()
        data["closed_by"] = user["user_id"]
        
    res = await db.encounters.update_one(
        {"encounter_id": encounter_id, "clinic_id": user.get("clinic_id"), "status": current.get("status"), "closed_at": current.get("closed_at")},
        {"$set": data},
    )
    if not res.matched_count:
        raise HTTPException(409, "Encounter changed while saving. Refresh before trying again.")
    changed_fields = sorted(key for key in data if key not in {"updated_at"})
    await log_audit(
        actor_user_id=user["user_id"], action="encounter_close" if "closed_at" in data else "encounter_update",
        clinic_id=current["clinic_id"], entity_type="encounter", entity_id=encounter_id,
        metadata={"changed_fields": changed_fields, "status_from": current.get("status"),
                  "status_to": data.get("status", current.get("status")),
                  "treatment_chain_id": data.get("treatment_chain_id", current.get("treatment_chain_id"))},
    )
    auto_followup_id = None
    if payload.status in ["Completed", "Closed", "closed"]:
        enc = await db.encounters.find_one({"encounter_id": encounter_id}, {"_id": 0})
        if enc and enc.get("appointment_id"):
            await db.appointments.update_one(
                {"appointment_id": enc["appointment_id"]}, {"$set": {"status": "Completed"}}
            )
        if enc:
            await db.visits.update_one(
                {"clinic_id": enc["clinic_id"], "$or": [
                    {"encounter_id": encounter_id},
                    {"appointment_id": enc.get("appointment_id")} if enc.get("appointment_id") else {"visit_id": None},
                ]},
                {"$set": {"state": "clinical_complete", "clinical_completed_at": utcnow(),
                          "updated_at": utcnow()}},
            )
        # Phase 4 hook: auto-create follow-up on close if requested
        if enc and requires_followup:
            from routes.followups_module_routes import create_followup_from_encounter
            try:
                auto_followup_id = await create_followup_from_encounter(
                    enc, due_in_days=followup_due_in_days or 7,
                    reason=followup_reason or "Routine follow-up",
                    priority=followup_priority or "normal",
                    actor_user_id=user["user_id"],
                )
            except Exception as e:  # noqa: BLE001
                # Encounter closure must not be blocked by follow-up creation issues
                import logging
                logging.getLogger(__name__).warning(
                    "auto_followup_failed encounter=%s err=%s", encounter_id, e)
    return {"ok": True, "auto_followup_id": auto_followup_id}


@router.post("/encounters/{encounter_id}/amendments")
async def amend_encounter(
    encounter_id: str,
    payload: EncounterAmendmentInput,
    user=Depends(require_permission("encounters.amend")),
):
    """Append to a closed record without rewriting its signed clinical fields."""
    enc = await db.encounters.find_one(
        {"encounter_id": encounter_id, "clinic_id": user.get("clinic_id")}, {"_id": 0}
    )
    if not enc:
        raise HTTPException(404, "Not found")
    if str(enc.get("status", "")).lower() not in {"completed", "closed"} and not enc.get("closed_at"):
        raise HTTPException(409, "Amendments are only available after an encounter is closed")
    reason = payload.reason.strip()
    note = payload.note.strip()
    if not reason or not note:
        raise HTTPException(422, "Amendment reason and note are required")
    amendment = {
        "amendment_id": gen_id("amd"), "reason": reason, "note": note,
        "created_at": utcnow(), "created_by": user["user_id"],
        "created_by_name": user.get("name"),
    }
    await db.encounters.update_one(
        {"encounter_id": encounter_id, "clinic_id": user.get("clinic_id")},
        {"$push": {"amendments": amendment}, "$set": {"updated_at": utcnow()}},
    )
    await log_audit(
        actor_user_id=user["user_id"], action="encounter_amend",
        clinic_id=enc["clinic_id"], entity_type="encounter", entity_id=encounter_id,
        metadata={"amendment_id": amendment["amendment_id"], "reason": reason},
    )
    return amendment


# ---------- PRESCRIPTIONS ----------
@router.post("/prescriptions")
async def create_prescription(payload: PrescriptionInput, user=Depends(require_permission("prescriptions.create"))):
    enc = await db.encounters.find_one({"encounter_id": payload.encounter_id}, {"_id": 0})
    if not enc:
        raise HTTPException(404, "Encounter not found")
    if enc["clinic_id"] != user.get("clinic_id"):
        raise HTTPException(403, "Forbidden")
    if str(enc.get("status", "")).lower() in {"completed", "closed"} or enc.get("closed_at"):
        raise HTTPException(409, "Completed encounters are immutable; use an audited amendment")
    if user.get("role") == "doctor":
        own = await db.doctors.find_one({"user_id": user["user_id"], "clinic_id": enc["clinic_id"]})
        if not own or own.get("doctor_id") != enc.get("doctor_id"):
            raise HTTPException(403, "Doctors can only prescribe for their own encounters")
    if payload.idempotency_key:
        import hashlib
        retry_id = hashlib.sha256(f"{enc['clinic_id']}:{payload.encounter_id}:{payload.idempotency_key}".encode()).hexdigest()
        existing = await db.prescriptions.find_one({"_id": retry_id})
        if existing:
            existing.pop("_id", None)
            return existing
    rx_id = gen_id("rx")
    doc = {
        "prescription_id": rx_id,
        "clinic_id": enc["clinic_id"],
        "encounter_id": payload.encounter_id,
        "patient_id": enc["patient_id"],
        "doctor_id": enc["doctor_id"],
        "items": [it.model_dump() for it in payload.items],
        "notes": payload.notes,
        "created_at": utcnow(),
    }
    if payload.idempotency_key: doc["_id"] = retry_id
    try:
        await db.prescriptions.insert_one(doc.copy())
    except Exception:
        if not payload.idempotency_key: raise
        existing = await db.prescriptions.find_one({"_id": retry_id})
        if not existing: raise
        existing.pop("_id", None)
        return existing
    doc.pop("_id", None)
    await _learn_prescription_items(enc["clinic_id"], doc["items"], user["user_id"])
    await log_audit(actor_user_id=user["user_id"], action="prescription_create",
                    clinic_id=enc["clinic_id"], entity_type="encounter", entity_id=payload.encounter_id,
                    metadata={"prescription_id": rx_id, "item_count": len(doc["items"])})
    return doc


@router.get("/prescriptions")
async def list_prescriptions(patient_id: Optional[str] = None, user=Depends(get_current_user)):
    flt = {}
    if user["role"] == "patient":
        p = await db.patients.find_one({"user_id": user["user_id"]}, {"_id": 0})
        if not p:
            return []
        flt = {"patient_id": p["patient_id"], "clinic_id": p["clinic_id"]}
    else:
        flt["clinic_id"] = user.get("clinic_id")
        if patient_id:
            flt["patient_id"] = patient_id
        flt.update(await doctor_self_filter(db, user))
    rows = await db.prescriptions.find(flt, {"_id": 0}).sort("created_at", -1).to_list(200)
    for r in rows:
        p = await db.patients.find_one({"patient_id": r["patient_id"]}, {"_id": 0})
        d = await db.doctors.find_one({"doctor_id": r["doctor_id"]}, {"_id": 0})
        r["patient"] = {"name": p["name"]} if p else None
        r["doctor"] = {"name": d["name"]} if d else None
    return rows


# ---------- FOLLOW UPS ----------
@router.post("/followups")
async def create_followup(payload: FollowUpInput, user=Depends(require_permission("followups.create"))):
    from routes.followups_module_routes import FollowUpCreate, create_followup as schedule_followup
    return await schedule_followup(FollowUpCreate(
        patient_id=payload.patient_id, doctor_id=payload.doctor_id, reason=payload.reason or "Follow-up",
        notes=payload.notes, source_encounter_id=payload.previous_encounter_id,
        treatment_chain_id=payload.treatment_chain_id, service_id=payload.service_id,
        appointment_datetime=payload.appointment_datetime, consultation_mode=payload.consultation_mode,
        patient_confirmed=payload.patient_confirmed, confirmation_channel=payload.confirmation_channel,
    ), user)


@router.get("/followups")
async def list_followups(patient_id: Optional[str] = None, user=Depends(get_current_user)):
    if user["role"] == "patient":
        p = await db.patients.find_one({"user_id": user["user_id"]}, {"_id": 0})
        if not p:
            return []
        flt = {"patient_id": p["patient_id"], "clinic_id": p["clinic_id"]}
    else:
        flt = {"clinic_id": user.get("clinic_id")}
        if patient_id:
            patient = await db.patients.find_one(
                {"patient_id": patient_id, "clinic_id": user.get("clinic_id")}, {"_id": 0}
            )
            if not patient:
                raise HTTPException(404, "Patient not found")
            flt["patient_id"] = patient_id
        flt.update(await doctor_self_filter(db, user))
    rows = await db.followups.find(flt, {"_id": 0}).sort("recommended_date", 1).to_list(500)
    for r in rows:
        p = await db.patients.find_one({"patient_id": r["patient_id"]}, {"_id": 0})
        r["patient"] = {"name": p["name"], "phone": p.get("phone")} if p else None
    return rows


# ---------- TREATMENT CHAIN ----------
@router.post("/treatment-chains")
async def create_chain(payload: ChainInput, user=Depends(require_permission("chains.create"))):
    patient = await db.patients.find_one(
        {"patient_id": payload.patient_id, "clinic_id": user.get("clinic_id"), "deleted_at": None}, {"_id": 0}
    )
    doctor = await db.doctors.find_one(
        {"doctor_id": payload.primary_doctor_id, "clinic_id": user.get("clinic_id")}, {"_id": 0}
    )
    if not patient or not doctor:
        raise HTTPException(404, "Patient or doctor not found in this branch")
    clinic, _ = await _branch_context(user.get("clinic_id"))
    cid = gen_id("chain")
    doc = {
        "chain_id": cid,
        "clinic_id": user.get("clinic_id"),
        "branch_id": user.get("clinic_id"),
        "organization_id": clinic.get("organization_id"),
        "global_patient_id": patient.get("global_patient_id"),
        "status": "Active",
        "start_date": utcnow(),
        "created_by": user["user_id"],
        **payload.model_dump(),
    }
    await db.treatment_chains.insert_one(doc.copy())
    await log_audit(actor_user_id=user["user_id"], action="treatment_chain_create",
                    clinic_id=user.get("clinic_id"), entity_type="treatment_chain", entity_id=cid,
                    metadata={"patient_id": payload.patient_id})
    return doc


@router.get("/treatment-chains")
async def list_chains(patient_id: Optional[str] = None, user=Depends(get_current_user)):
    if user["role"] == "patient":
        p = await db.patients.find_one({"user_id": user["user_id"]}, {"_id": 0})
        if not p:
            return []
        _, patient_ids = await _patient_identity(p["patient_id"])
        flt = {"$or": [{"global_patient_id": p.get("global_patient_id")}, {"patient_id": {"$in": patient_ids}}]}
    else:
        flt = {"clinic_id": user.get("clinic_id")}
        if patient_id:
            patient = await db.patients.find_one(
                {"patient_id": patient_id, "clinic_id": user.get("clinic_id")}, {"_id": 0}
            )
            if not patient:
                raise HTTPException(404, "Patient not found in this branch")
            _, patient_ids = await _patient_identity(patient_id)
            clinic, _ = await _branch_context(user.get("clinic_id"))
            flt = {"$and": [
                {"$or": [{"global_patient_id": patient.get("global_patient_id")},
                          {"patient_id": {"$in": patient_ids}}]},
                {"$or": [{"organization_id": clinic.get("organization_id")},
                          {"clinic_id": user.get("clinic_id")}]},
            ]}
    rows = await db.treatment_chains.find(flt, {"_id": 0}).sort("start_date", -1).to_list(200)
    for r in rows:
        p = await db.patients.find_one({"patient_id": r["patient_id"]}, {"_id": 0})
        d = await db.doctors.find_one({"doctor_id": r.get("primary_doctor_id")}, {"_id": 0, "name": 1})
        r["patient"] = {"name": p["name"]} if p else None
        _, linked_patient_ids = await _patient_identity(r["patient_id"])
        organization_id = r.get("organization_id") or (p or {}).get("organization_id")
        organization_branch_ids = await db.clinics.distinct("clinic_id", {"organization_id": organization_id}) if organization_id else [r.get("clinic_id")]
        encs = await db.encounters.find({
            "treatment_chain_id": r["chain_id"], "patient_id": {"$in": linked_patient_ids},
            "clinic_id": {"$in": organization_branch_ids},
        }, {"_id": 0}).to_list(50)
        r["encounter_count"] = len(encs)
        r["doctor_name"] = d.get("name") if d else "Unknown"
        branch_ids = list({e.get("clinic_id") for e in encs if e.get("clinic_id")})
        branches = await db.clinics.find({"clinic_id": {"$in": branch_ids}}, {"_id": 0, "clinic_id": 1, "name": 1, "timezone": 1}).to_list(100)
        branch_map = {b["clinic_id"]: b for b in branches}
        for encounter in encs:
            branch = branch_map.get(encounter.get("clinic_id"), {})
            encounter["branch_name"] = branch.get("name") or "Unknown branch"
            encounter["branch_timezone"] = branch.get("timezone")
        origin = await db.clinics.find_one({"clinic_id": r.get("clinic_id")}, {"_id": 0, "name": 1})
        r["branch_name"] = origin.get("name") if origin else "Unknown branch"
        r["encounters"] = sorted(encs, key=lambda e: e.get("encounter_datetime") or e.get("created_at") or "")
    return rows


@router.patch("/treatment-chains/{chain_id}/close")
async def close_chain(chain_id: str, outcome_notes: str = "", user=Depends(require_permission("chains.edit"))):
    result = await db.treatment_chains.update_one(
        {"chain_id": chain_id, "clinic_id": user.get("clinic_id")},
        {"$set": {"status": "Closed", "closed_date": utcnow(), "closed_by": user["user_id"], "outcome_notes": outcome_notes}},
    )
    if result.matched_count != 1:
        raise HTTPException(404, "Treatment chain not found in this branch")
    await log_audit(actor_user_id=user["user_id"], action="treatment_chain_close",
                    clinic_id=user.get("clinic_id"), entity_type="treatment_chain", entity_id=chain_id)
    return {"ok": True}

# ---------- BODY CHARTS ----------
class BodyChartInput(BaseModel):
    encounter_id: str
    chart_name: str = "Body Chart"
    pain_score: int = 0
    overall_severity: str = "Normal"
    figure_gender: str = "unspecified"
    regions: list = []


def _normalize_body_regions(regions: list) -> list:
    normalized = []
    for index, raw in enumerate(regions or []):
        if not isinstance(raw, dict):
            continue
        side = str(raw.get("side") or raw.get("view") or "anterior").lower()
        side = {"front": "anterior", "back": "posterior"}.get(side, side)
        if side not in {"anterior", "posterior"}:
            side = "anterior"
        try:
            x = max(0.0, min(100.0, float(raw.get("x", 50))))
            y = max(0.0, min(100.0, float(raw.get("y", 50))))
        except (TypeError, ValueError):
            continue
        normalized.append({
            **raw, "id": str(raw.get("id") or raw.get("region_id") or f"region-{index}"),
            "x": x, "y": y, "side": side,
        })
    return normalized


def _migrate_body_chart(chart: dict) -> dict:
    chart["schema_version"] = 2
    chart["figure_gender"] = chart.get("figure_gender") if chart.get("figure_gender") in {"female", "male", "unspecified"} else "unspecified"
    chart["regions"] = _normalize_body_regions(chart.get("regions") or [])
    return chart

@router.post("/body-charts")
async def save_body_chart(payload: BodyChartInput, user=Depends(require_role("doctor", "nurse", "clinic_admin"))):
    enc = await db.encounters.find_one({"encounter_id": payload.encounter_id}, {"_id": 0})
    if not enc:
        raise HTTPException(404, "Encounter not found")
    cid = user.get("clinic_id")
    if enc["clinic_id"] != cid:
        raise HTTPException(403, "Forbidden")
    if str(enc.get("status", "")).lower() in {"completed", "closed"} or enc.get("closed_at"):
        raise HTTPException(409, "Completed encounters are immutable; use an audited amendment")
    if payload.figure_gender not in {"female", "male", "unspecified"}:
        raise HTTPException(422, "Body figure must be female, male or unspecified")
    if not 0 <= payload.pain_score <= 10:
        raise HTTPException(422, "Pain score must be between 0 and 10")
        
    chart_id = gen_id("bc")
    doc = {
        "chart_id": chart_id,
        "clinic_id": cid,
        "patient_id": enc["patient_id"],
        "encounter_id": payload.encounter_id,
        "doctor_id": enc["doctor_id"],
        "chart_name": payload.chart_name,
        "pain_score": payload.pain_score,
        "overall_severity": payload.overall_severity,
        "figure_gender": payload.figure_gender,
        "schema_version": 2,
        "regions": _normalize_body_regions(payload.regions),
        "created_at": utcnow(),
        "updated_at": utcnow()
    }
    await db.body_charts.insert_one(doc.copy())
    await log_audit(actor_user_id=user["user_id"], action="body_chart_create", clinic_id=cid,
                    entity_type="encounter", entity_id=payload.encounter_id,
                    metadata={"chart_id": chart_id, "region_count": len(payload.regions)})
    return _migrate_body_chart(doc)

@router.get("/encounters/{encounter_id}/body-charts")
async def get_body_charts(encounter_id: str, user=Depends(get_current_user)):
    if user.get("role") in {None, "patient", "guest"}:
        raise HTTPException(403, "Body charts are restricted to staff")
    enc = await db.encounters.find_one({"encounter_id": encounter_id}, {"_id": 0})
    if not enc:
        raise HTTPException(404, "Encounter not found")
    # Basic role check
    cid = user.get("clinic_id")
    if user["role"] != "super_admin" and enc["clinic_id"] != cid:
        if user["role"] == "patient":
            patient = await db.patients.find_one({"user_id": user["user_id"]}, {"_id": 0})
            _, patient_ids = await _patient_identity(patient["patient_id"]) if patient else ({}, [])
            if enc.get("patient_id") not in patient_ids:
                raise HTTPException(403, "Forbidden")
        elif user["role"] in {"doctor", "clinic_admin"}:
            source_branch, _ = await _branch_context(cid)
            target_branch, _ = await _branch_context(enc["clinic_id"])
            if source_branch.get("organization_id") != target_branch.get("organization_id"):
                raise HTTPException(403, "Forbidden")
        else:
            raise HTTPException(403, "Forbidden")
    elif user["role"] == "patient":
        patient = await db.patients.find_one({"user_id": user["user_id"]}, {"_id": 0})
        if not patient or patient.get("patient_id") != enc.get("patient_id"):
            raise HTTPException(403, "Forbidden")
    charts = await db.body_charts.find({"encounter_id": encounter_id}, {"_id": 0}).sort("created_at", -1).to_list(100)
    return [_migrate_body_chart(chart) for chart in charts]

@router.get("/patients/{patient_id}/body-charts")
async def get_patient_body_charts(patient_id: str, user=Depends(get_current_user)):
    if user.get("role") in {None, "patient", "guest"}:
        raise HTTPException(403, "Body charts are restricted to staff")
    cid = user.get("clinic_id")
    charts = await db.body_charts.find({"patient_id": patient_id, "clinic_id": cid}, {"_id": 0}).sort("created_at", -1).to_list(100)
    for c in charts:
        _migrate_body_chart(c)
        d = await db.doctors.find_one({"doctor_id": c.get("doctor_id")}, {"_id": 0, "name": 1})
        c["doctor_name"] = d["name"] if d else "Unknown"
    return charts
