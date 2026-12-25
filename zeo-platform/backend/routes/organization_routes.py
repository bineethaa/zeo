"""Organization, branch context and plan-entitlement APIs."""
from typing import Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, EmailStr

from auth import get_current_user, log_audit
from db import db
from models import gen_id, utcnow
from organization import branch_code, branch_limit_for
from permissions import require_permission

router = APIRouter(prefix="/api/organization", tags=["organization-branches"])


class BranchInput(BaseModel):
    name: str
    timezone: str = "Asia/Kolkata"
    address: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[EmailStr] = None


async def _context(user: dict) -> tuple[str, str]:
    bid = user.get("clinic_id")
    branch = await db.clinics.find_one({"clinic_id": bid, "deleted_at": None}, {"_id": 0})
    if not branch or not branch.get("organization_id"):
        raise HTTPException(403, "No active organization branch context")
    return branch["organization_id"], bid


@router.get("/context")
async def current_context(user=Depends(get_current_user)):
    oid, bid = await _context(user)
    organization = await db.organizations.find_one({"organization_id": oid}, {"_id": 0})
    branches = await db.clinics.find(
        {"organization_id": oid, "deleted_at": None},
        {"_id": 0, "password_hash": 0},
    ).sort("name", 1).to_list(200)
    if user.get("role") != "super_admin":
        allowed = {m.get("branch_id") or m.get("clinic_id") for m in user.get("clinic_memberships", [])
                   if m.get("status") == "active"}
        branches = [b for b in branches if b["clinic_id"] in allowed]
    limit, plan = await branch_limit_for(bid)
    active_count = await db.clinics.count_documents(
        {"organization_id": oid, "status": "active", "deleted_at": None}
    )
    return {
        "organization": organization, "current_branch_id": bid, "branches": branches,
        "entitlement": {"active_branch_limit": limit,
                        "active_branch_count": active_count,
                        "plan_id": (plan or {}).get("plan_id"), "plan_name": (plan or {}).get("name")},
    }


@router.post("/branches")
async def create_branch(payload: BranchInput, user=Depends(require_permission("settings.edit"))):
    oid, source_bid = await _context(user)
    if user.get("role") != "clinic_admin" and user.get("role") != "super_admin":
        raise HTTPException(403, "Clinic Admin permission required")
    try:
        ZoneInfo(payload.timezone)
    except ZoneInfoNotFoundError:
        raise HTTPException(422, "Unsupported IANA timezone")
    limit, plan = await branch_limit_for(source_bid)
    active_count = await db.clinics.count_documents(
        {"organization_id": oid, "status": "active", "deleted_at": None}
    )
    if limit is not None and active_count >= limit:
        raise HTTPException(409, f"Plan allows {limit} active branch(es); upgrade before adding another")
    source = await db.clinics.find_one({"clinic_id": source_bid}, {"_id": 0})
    bid = gen_id("clinic")
    doc = {
        "clinic_id": bid, "branch_id": bid, "organization_id": oid,
        "branch_code": branch_code(payload.name, bid), "is_primary_branch": False,
        "name": payload.name.strip(), "slug": f"{source.get('slug','clinic')}-{bid[-6:]}",
        "timezone": payload.timezone, "address": payload.address, "phone": payload.phone,
        "email": str(payload.email).lower() if payload.email else None,
        "status": "active", "plan_id": source.get("plan_id") or (plan or {}).get("plan_id"),
        "created_at": utcnow(), "created_by": user["user_id"],
    }
    await db.clinics.insert_one(doc.copy())
    source_membership = next((m for m in user.get("clinic_memberships", [])
                              if (m.get("branch_id") or m.get("clinic_id")) == source_bid), {})
    await db.user_clinic_memberships.update_one(
        {"user_id": user["user_id"], "clinic_id": bid},
        {"$setOnInsert": {"membership_id": gen_id("mem"), "created_at": utcnow()},
         "$set": {"user_id": user["user_id"], "clinic_id": bid, "branch_id": bid,
                  "organization_id": oid, "role_ids": source_membership.get("role_ids", []),
                  "legacy_role_slug": user.get("role"), "status": "active", "is_primary": False}},
        upsert=True,
    )
    for role_id in source_membership.get("role_ids", []):
        await db.user_roles.update_one(
            {"user_id": user["user_id"], "role_id": role_id, "clinic_id": bid},
            {"$setOnInsert": {"user_role_id": gen_id("ur"), "assigned_by": user["user_id"],
                              "created_at": utcnow()}}, upsert=True,
        )
    await log_audit(actor_user_id=user["user_id"], action="branch_create", clinic_id=bid,
                    entity_type="branch", entity_id=bid,
                    metadata={"organization_id": oid, "timezone": payload.timezone})
    doc.pop("_id", None)
    return doc


@router.patch("/branches/{branch_id}/status")
async def set_branch_status(branch_id: str, status: str,
                            user=Depends(require_permission("settings.edit"))):
    if status not in {"active", "inactive"}:
        raise HTTPException(422, "Status must be active or inactive")
    oid, source_bid = await _context(user)
    branch = await db.clinics.find_one({"clinic_id": branch_id, "organization_id": oid}, {"_id": 0})
    if not branch:
        raise HTTPException(404, "Branch not found")
    if branch.get("is_primary_branch") and status == "inactive":
        raise HTTPException(409, "Primary branch cannot be deactivated")
    if status == "active" and branch.get("status") != "active":
        limit, _ = await branch_limit_for(source_bid)
        count = await db.clinics.count_documents({"organization_id": oid, "status": "active", "deleted_at": None})
        if limit is not None and count >= limit:
            raise HTTPException(409, "Active branch plan limit reached")
    await db.clinics.update_one({"clinic_id": branch_id}, {"$set": {"status": status, "updated_at": utcnow()}})
    await log_audit(actor_user_id=user["user_id"], action=f"branch_{status}", clinic_id=branch_id,
                    entity_type="branch", entity_id=branch_id, metadata={"organization_id": oid})
    return {"ok": True, "branch_id": branch_id, "status": status}
