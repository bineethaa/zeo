"""Backward-compatible multi-clinic identity helpers and idempotent backfill."""
import re
from db import db
from models import gen_id, utcnow

def _patient_contact_keys(patient: dict) -> list[str]:
    email = str(patient.get("email") or "").strip().lower()
    phone = re.sub(r"\D", "", str(patient.get("phone") or ""))
    return ([f"email:{email}"] if email else []) + ([f"phone:{phone}"] if phone else [])

async def backfill_identity_models() -> dict:
    """Non-destructive and safe to run on every boot."""
    memberships = patients = 0
    async for user in db.users.find({"clinic_id": {"$ne": None}}, {"_id": 0}):
        cid = user.get("clinic_id")
        assignments = await db.user_roles.find(
            {"user_id": user["user_id"], "clinic_id": cid}, {"_id": 0, "role_id": 1}
        ).to_list(50)
        role_ids = sorted({a["role_id"] for a in assignments})
        existing = await db.user_clinic_memberships.find_one({"user_id": user["user_id"], "clinic_id": cid})
        if not existing:
            await db.user_clinic_memberships.insert_one({
                "membership_id": gen_id("mem"), "user_id": user["user_id"], "clinic_id": cid,
                "role_ids": role_ids, "legacy_role_slug": user.get("role") or "patient",
                "status": user.get("status") or "active",
                "is_primary": True, "created_at": utcnow(), "source": "legacy_backfill",
            }); memberships += 1
        else:
            await db.user_clinic_memberships.update_one(
                {"membership_id": existing["membership_id"]},
                {"$set": {"role_ids": role_ids, "updated_at": utcnow()}},
            )
    async for patient in db.patients.find({}, {"_id": 0}):
        gid = patient.get("global_patient_id")
        contact_keys = _patient_contact_keys(patient)
        if not gid:
            # Only a shared authenticated portal user is strong enough for an
            # automatic PHI merge. Contact details are merely review candidates.
            identity = None
            if patient.get("user_id"):
                identity = await db.global_patients.find_one(
                    {"verified_user_id": patient["user_id"]}, {"_id": 0}
                )
            if not identity:
                gid = gen_id("gpat")
                await db.global_patients.insert_one({
                    "global_patient_id": gid, "canonical_name": patient.get("name"),
                    "canonical_email": str(patient.get("email") or "").lower() or None,
                    "canonical_phone": patient.get("phone"),
                    "verified_user_id": patient.get("user_id"),
                    "contact_candidate_keys": contact_keys,
                    "linkage_provenance": "verified_portal_user" if patient.get("user_id") else "unlinked_clinic_record",
                    "created_at": utcnow(), "updated_at": utcnow(),
                })
            else: gid = identity["global_patient_id"]
            await db.patients.update_one({"patient_id": patient["patient_id"]}, {"$set": {"global_patient_id": gid}})
            patients += 1
        if patient.get("user_id") and patient.get("clinic_id"):
            existing = await db.user_clinic_memberships.find_one({"user_id": patient["user_id"], "clinic_id": patient["clinic_id"]})
            if not existing:
                await db.user_clinic_memberships.insert_one({
                    "membership_id": gen_id("mem"), "user_id": patient["user_id"], "clinic_id": patient["clinic_id"],
                    "role_ids": [], "legacy_role_slug": "patient", "status": "active", "is_primary": False,
                    "created_at": utcnow(), "source": "patient_backfill",
                }); memberships += 1
    await db.user_clinic_memberships.create_index([("user_id", 1), ("clinic_id", 1)], unique=True)
    await db.global_patients.create_index("global_patient_id", unique=True)
    # A sparse index still indexes an explicitly stored null in MongoDB. Limit
    # uniqueness to real portal-user identifiers so unrelated unverified
    # patient identities can coexist safely.
    await db.global_patients.create_index(
        "verified_user_id",
        unique=True,
        partialFilterExpression={"verified_user_id": {"$type": "string"}},
    )
    await db.patients.create_index("global_patient_id")
    return {"memberships_created": memberships, "patients_linked": patients}

async def memberships_for_user(user_id: str) -> list:
    rows = await db.user_clinic_memberships.find({"user_id": user_id}, {"_id": 0}).to_list(100)
    cids = [r["clinic_id"] for r in rows]
    clinics = await db.clinics.find({"clinic_id": {"$in": cids}}, {"_id": 0, "clinic_id": 1, "name": 1}).to_list(100)
    cmap = {c["clinic_id"]: c["name"] for c in clinics}
    for r in rows: r["clinic_name"] = cmap.get(r["clinic_id"], "Unknown")
    return rows

async def patient_ids_for_identity(patient_id: str) -> tuple[dict, list[str]]:
    patient = await db.patients.find_one({"patient_id": patient_id, "deleted_at": None}, {"_id": 0})
    if not patient: return {}, []
    gid = patient.get("global_patient_id")
    if not gid: return patient, [patient_id]
    rows = await db.patients.find({"global_patient_id": gid, "deleted_at": None}, {"_id": 0, "patient_id": 1}).to_list(100)
    return patient, [r["patient_id"] for r in rows]
