"""Organization/branch compatibility layer for legacy single-clinic tenants."""
import re

from db import db
from models import gen_id, utcnow


def branch_code(name: str, clinic_id: str) -> str:
    cleaned = re.sub(r"[^A-Z0-9]", "", (name or "BRANCH").upper())[:8]
    return f"{cleaned or 'BRANCH'}-{clinic_id[-4:].upper()}"


async def backfill_organizations() -> dict:
    """Idempotently promote each legacy clinic into a one-branch organization."""
    created = migrated = memberships = patients = 0
    async for clinic in db.clinics.find({}, {"_id": 0}):
        cid = clinic["clinic_id"]
        oid = clinic.get("organization_id")
        if not oid:
            oid = gen_id("org")
            await db.organizations.insert_one({
                "organization_id": oid,
                "name": clinic.get("name") or "Clinic organization",
                "status": "active",
                "primary_branch_id": cid,
                "created_at": clinic.get("created_at") or utcnow(),
                "source": "legacy_clinic_backfill",
            })
            created += 1
        elif not await db.organizations.find_one({"organization_id": oid}):
            await db.organizations.insert_one({
                "organization_id": oid, "name": clinic.get("name") or "Clinic organization",
                "status": "active", "primary_branch_id": cid,
                "created_at": clinic.get("created_at") or utcnow(), "source": "repair_backfill",
            })
            created += 1
        update = {
            "organization_id": oid, "branch_id": cid,
            "branch_code": clinic.get("branch_code") or branch_code(clinic.get("name"), cid),
            "is_primary_branch": clinic.get("is_primary_branch", True),
            "timezone": clinic.get("timezone") or "Asia/Kolkata",
        }
        if not clinic.get("organization_id") or not clinic.get("branch_id"):
            migrated += 1
        await db.clinics.update_one({"clinic_id": cid}, {"$set": update})
        await db.user_clinic_memberships.update_many(
            {"clinic_id": cid}, {"$set": {"organization_id": oid, "branch_id": cid}},
        )
        memberships += await db.user_clinic_memberships.count_documents(
            {"clinic_id": cid, "organization_id": oid}
        )
        await db.patients.update_many(
            {"clinic_id": cid, "organization_id": {"$exists": False}},
            {"$set": {"organization_id": oid, "branch_id": cid}},
        )
        patients += await db.patients.count_documents({"clinic_id": cid, "organization_id": oid})
        # Keep legacy clinic_id queries intact while explicitly tagging the
        # originating branch on longitudinal and financial records.
        for collection_name in (
            "appointments", "encounters", "prescriptions", "followups",
            "patient_documents", "invoices", "payments",
        ):
            collection = getattr(db, collection_name)
            await collection.update_many(
                {"clinic_id": cid, "branch_id": {"$exists": False}},
                {"$set": {"branch_id": cid, "organization_id": oid}},
            )

    await db.organizations.create_index("organization_id", unique=True)
    await db.clinics.create_index([("organization_id", 1), ("branch_code", 1)], unique=True)
    await db.clinics.create_index([("organization_id", 1), ("status", 1)])
    await db.user_clinic_memberships.create_index([("user_id", 1), ("branch_id", 1)], unique=True)
    await db.patients.create_index([("organization_id", 1), ("global_patient_id", 1)])
    return {"organizations_created": created, "clinics_migrated": migrated,
            "memberships_seen": memberships, "patients_seen": patients}


async def organization_for_branch(branch_id: str) -> dict | None:
    branch = await db.clinics.find_one({"clinic_id": branch_id, "deleted_at": None}, {"_id": 0})
    if not branch:
        return None
    organization = await db.organizations.find_one(
        {"organization_id": branch.get("organization_id")}, {"_id": 0}
    )
    return {"organization": organization, "branch": branch}


async def tenant_tags(branch_id: str) -> dict:
    branch = await db.clinics.find_one({"clinic_id": branch_id}, {"_id": 0, "organization_id": 1})
    if not branch or not branch.get("organization_id"):
        return {"branch_id": branch_id}
    return {"branch_id": branch_id, "organization_id": branch["organization_id"]}


async def branch_limit_for(branch_id: str) -> tuple[int | None, dict | None]:
    """Return active branch limit and authoritative plan; None means unlimited."""
    from billing_engine import get_clinic_plan
    plan = await get_clinic_plan(branch_id)
    limit = (plan or {}).get("limits", {}).get("branches")
    return (int(limit) if limit is not None else None), plan
