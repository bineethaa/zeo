"""RBAC routes: roles, users, permissions, role templates, activity logs."""
import re
from datetime import datetime, timezone
from typing import Optional, List
from fastapi import APIRouter, HTTPException, Depends
from pydantic import BaseModel
from db import db
from models import gen_id, utcnow
from auth import (
    get_current_user, require_role, hash_password, log_audit,
    generate_temp_password,
)
from permissions import (
    PERMISSION_CATALOG,
    all_permission_slugs,
    sensitive_slugs,
    permission_meta,
    DEFAULT_ROLE_PERMISSIONS,
    SYSTEM_ROLES,
    default_permissions_for,
    get_effective_permissions,
    has_permission,
    require_permission,
)

router = APIRouter(prefix="/api/rbac", tags=["rbac"])


def _is_platform_super_admin(user: dict) -> bool:
    return user.get("role") == "super_admin" and not user.get("_impersonated_by")


def _deny_clinic_admin_account_control(actor: dict, target: Optional[dict] = None) -> None:
    """Clinic-admin accounts are controlled exclusively by platform Super Admin."""
    if _is_platform_super_admin(actor):
        return
    if target and target.get("role") == "clinic_admin":
        raise HTTPException(403, "Only Super Admin can manage clinic administrator accounts")


# ---------- INPUTS ----------
class RoleInput(BaseModel):
    name: str
    slug: Optional[str] = None
    description: Optional[str] = None
    role_type: str = "clinic"  # platform | clinic
    permissions: List[str] = []


class CloneRoleInput(BaseModel):
    source_role_id: Optional[str] = None
    source_template_slug: Optional[str] = None
    new_name: str
    description: Optional[str] = None


class UserInput(BaseModel):
    name: str
    email: str
    phone: Optional[str] = None
    password: Optional[str] = None
    role_ids: List[str] = []
    role_slug_fallback: Optional[str] = None  # legacy role name


class UserUpdateInput(BaseModel):
    name: Optional[str] = None
    phone: Optional[str] = None
    status: Optional[str] = None  # active | suspended
    role_ids: Optional[List[str]] = None


# ---------- PERMISSIONS CATALOG ----------
@router.get("/permissions")
async def list_permissions(user=Depends(get_current_user)):
    eff = await get_effective_permissions(user)
    # Filter by scope visible to the user
    out = []
    for (m, a, name, desc, sens, scope) in PERMISSION_CATALOG:
        out.append({
            "slug": f"{m}.{a}", "module": m, "action": a, "name": name,
            "description": desc, "is_sensitive": sens, "scope": scope,
        })
    return {"permissions": out, "sensitive_slugs": list(sensitive_slugs()), "effective": list(eff)}


@router.get("/me/effective")
async def my_effective_permissions(user=Depends(get_current_user)):
    eff = await get_effective_permissions(user)
    return {"permissions": sorted(list(eff))}


# ---------- ROLES ----------
def _ensure_can_assign_permissions(actor_eff: set, perms: list[str], existing_perms: Optional[list[str]] = None):
    """Block granting permissions actor doesn't have themselves.

    When editing a role that already has a permission list (`existing_perms`),
    only *newly added* permissions are checked against the actor's own
    effective set — permissions the role already carried are grandfathered
    in. This lets a Clinic Admin edit (e.g. remove a permission from) a
    system role like Doctor without needing to personally hold every
    granular doctor-only permission (view_own, open, etc.) themselves.
    """
    baseline = set(existing_perms or [])
    to_check = [p for p in perms if p not in baseline]
    illegal = [p for p in to_check if p not in actor_eff]
    if illegal:
        raise HTTPException(
            status_code=403,
            detail=f"Cannot grant permissions you don't have: {illegal[:5]}",
        )


async def _validate_assignable_roles(actor: dict, role_ids: list[str]) -> list[dict]:
    """Resolve role_ids and verify each is:
      1. Visible to the actor (same clinic OR system role of compatible type)
      2. Has permissions that are a subset of the actor's effective permissions
    Used by user create/update flows so a clinic admin can't grant a higher-
    privileged or cross-tenant role by guessing its UUID.
    """
    if not role_ids:
        return []
    is_super = actor.get("role") == "super_admin" and not actor.get("_impersonated_by")
    actor_eff = await get_effective_permissions(actor)
    actor_clinic = actor.get("clinic_id")
    roles = await db.roles.find({"role_id": {"$in": role_ids}}, {"_id": 0}).to_list(len(role_ids))
    found_ids = {r["role_id"] for r in roles}
    missing = [rid for rid in role_ids if rid not in found_ids]
    if missing:
        raise HTTPException(404, f"Role(s) not found: {missing[:3]}")
    for r in roles:
        if not is_super and r.get("slug") == "clinic_admin":
            raise HTTPException(403, "Only Super Admin can assign the Clinic Admin role")
        # Visibility
        if not is_super:
            same_clinic = r.get("clinic_id") and r["clinic_id"] == actor_clinic
            system_clinic_role = r.get("is_system_role") and r.get("role_type") in ("clinic", "both")
            if not (same_clinic or system_clinic_role):
                raise HTTPException(403, f"Role '{r.get('name')}' is not assignable from this clinic.")
        # Permission-subset check (super admin bypasses — they have everything)
        if not is_super:
            illegal = [p for p in (r.get("permissions") or []) if p not in actor_eff]
            if illegal:
                raise HTTPException(
                    403,
                    f"Role '{r.get('name')}' grants permissions you don't hold: {illegal[:5]}",
                )
    return roles


@router.get("/roles")
async def list_roles(user=Depends(require_permission("roles.view"))):
    # Super admin sees all; clinic users see their clinic + system templates
    if user.get("role") == "super_admin" and not user.get("_impersonated_by"):
        flt = {}
        rows = await db.roles.find(flt, {"_id": 0}).sort("created_at", -1).to_list(500)
    else:
        clinic_id = user.get("clinic_id")
        own = await db.roles.find(
            {"clinic_id": clinic_id, "status": {"$ne": "deleted"}}, {"_id": 0}
        ).sort("created_at", -1).to_list(500)
        # Hide the global system-role template for any slug this clinic has
        # already customized with its own override, so the list never shows
        # two "Doctor" cards.
        overridden_slugs = {r["slug"] for r in own if r.get("is_system_role")}
        global_roles = await db.roles.find(
            {
                "clinic_id": None, "is_system_role": True,
                "role_type": {"$in": ["clinic", "both", "patient"]},
                "slug": {"$nin": list(overridden_slugs)},
                "status": {"$ne": "deleted"},
            }, {"_id": 0},
        ).sort("created_at", -1).to_list(500)
        rows = own + global_roles
    # Enrich with user count
    for r in rows:
        r["user_count"] = await db.user_roles.count_documents({"role_id": r["role_id"]})
        r["permission_count"] = len(r.get("permissions", []))
    return rows


@router.get("/roles/{role_id}")
async def get_role(role_id: str, user=Depends(require_permission("roles.view"))):
    role = await db.roles.find_one({"role_id": role_id}, {"_id": 0})
    if not role:
        raise HTTPException(404, "Role not found")
    if role.get("clinic_id") and role["clinic_id"] != user.get("clinic_id") and user.get("role") != "super_admin":
        raise HTTPException(403, "Forbidden")
    return role


@router.post("/roles")
async def create_role(payload: RoleInput, user=Depends(require_permission("roles.create"))):
    requested_slug = (payload.slug or payload.name.lower().replace(" ", "_"))[:60]
    if requested_slug in SYSTEM_ROLES:
        raise HTTPException(400, "System role slugs are reserved and cannot be recreated")
    actor_eff = await get_effective_permissions(user)
    _ensure_can_assign_permissions(actor_eff, payload.permissions)
    role_type = payload.role_type
    clinic_id = user.get("clinic_id")
    if user.get("role") == "super_admin" and not user.get("_impersonated_by"):
        if role_type == "platform":
            clinic_id = None
    elif role_type == "platform":
        raise HTTPException(403, "Only super admin can create platform roles")
    role_id = gen_id("role")
    doc = {
        "role_id": role_id,
        "clinic_id": clinic_id,
        "name": payload.name,
        "slug": requested_slug,
        "description": payload.description,
        "role_type": role_type,
        "is_system_role": False,
        "is_default": False,
        "permissions": payload.permissions,
        "status": "active",
        "created_by": user["user_id"],
        "created_at": utcnow(),
        "updated_at": utcnow(),
    }
    await db.roles.insert_one(doc.copy())
    await log_audit(
        actor_user_id=user["user_id"], action="role_create",
        clinic_id=clinic_id, entity_type="role", entity_id=role_id,
        description=f"Created role {payload.name}",
        metadata={"permissions_count": len(payload.permissions)},
    )
    return doc


@router.patch("/roles/{role_id}")
async def update_role(role_id: str, payload: RoleInput, user=Depends(require_permission("roles.edit"))):
    role = await db.roles.find_one({"role_id": role_id}, {"_id": 0})
    if not role:
        raise HTTPException(404, "Not found")
    if role.get("slug") == "super_admin":
        raise HTTPException(400, "The Super Admin role cannot be edited")
    is_super = user.get("role") == "super_admin" and not user.get("_impersonated_by")
    if role.get("slug") == "clinic_admin" and not is_super:
        raise HTTPException(403, "Only Super Admin can manage the Clinic Admin role")
    actor_eff = await get_effective_permissions(user)
    _ensure_can_assign_permissions(actor_eff, payload.permissions, existing_perms=role.get("permissions", []))

    # Non-system role (custom / already-clinic-scoped) — edit in place as before.
    if not (role.get("is_system_role") and role.get("clinic_id") is None):
        if role.get("clinic_id") and role["clinic_id"] != user.get("clinic_id") and not is_super:
            raise HTTPException(403, "Forbidden")
        await db.roles.update_one({"role_id": role_id}, {"$set": {
            "name": payload.name, "description": payload.description,
            "permissions": payload.permissions, "updated_at": utcnow(),
        }})
        await log_audit(
            actor_user_id=user["user_id"], action="role_update",
            clinic_id=role.get("clinic_id"), entity_type="role", entity_id=role_id,
            description=f"Updated role {payload.name}",
            metadata={"permissions_count": len(payload.permissions)},
        )
        return {"ok": True}

    # Global system-role template (clinic_id is None).
    if role.get("role_type") == "platform" and not is_super:
        raise HTTPException(403, "Only Super Admin can edit platform-wide roles")

    if is_super:
        # Super Admin edits the platform-wide default template used by any
        # clinic that hasn't customized its own copy.
        await db.roles.update_one({"role_id": role_id}, {"$set": {
            "name": payload.name, "description": payload.description,
            "permissions": payload.permissions, "permissions_customized": True,
            "updated_at": utcnow(),
        }})
        await log_audit(
            actor_user_id=user["user_id"], action="role_update_global_template",
            entity_type="role", entity_id=role_id,
            description=f"Updated platform default for role {payload.name}",
            metadata={"permissions_count": len(payload.permissions)},
        )
        return {"ok": True, "scope": "platform_default"}

    # Clinic Admin editing a shared system-role template — create (or update)
    # a clinic-specific override so other clinics are never affected.
    clinic_id = user.get("clinic_id")
    existing_override = await db.roles.find_one(
        {"clinic_id": clinic_id, "slug": role["slug"], "is_system_role": True, "status": {"$ne": "deleted"}},
        {"_id": 0},
    )
    if existing_override:
        await db.roles.update_one({"role_id": existing_override["role_id"]}, {"$set": {
            "description": payload.description, "permissions": payload.permissions,
            "updated_at": utcnow(),
        }})
        target_role_id = existing_override["role_id"]
    else:
        # No live override exists yet — either this is the first customization
        # ever, or a prior "Reset to default" soft-deleted an earlier one. In
        # both cases we mint a fresh override row and (re)point this clinic's
        # user_roles at it, so a reset-then-edit-again cycle always works.
        target_role_id = gen_id("role")
        override_doc = {
            "role_id": target_role_id,
            "clinic_id": clinic_id,
            "name": role["name"],
            "slug": role["slug"],
            "description": payload.description or role.get("description"),
            "role_type": role["role_type"],
            "is_system_role": True,
            "is_default": False,
            "overrides_global_role_id": role_id,
            "permissions": payload.permissions,
            "status": "active",
            "created_by": user["user_id"],
            "created_at": utcnow(),
            "updated_at": utcnow(),
        }
        await db.roles.insert_one(override_doc.copy())
        # Re-point this clinic's existing users onto the new override so the
        # change takes effect immediately. Covers users still pointing at the
        # global role_id (first-time customization) AND users left pointing
        # at a stale, now soft-deleted override role_id (post-reset re-edit).
        stale_role_ids = [role_id]
        async for stale in db.roles.find(
            {"clinic_id": clinic_id, "slug": role["slug"], "is_system_role": True, "status": "deleted"},
            {"_id": 0, "role_id": 1},
        ):
            stale_role_ids.append(stale["role_id"])
        await db.user_roles.update_many(
            {"clinic_id": clinic_id, "role_id": {"$in": stale_role_ids}},
            {"$set": {"role_id": target_role_id}},
        )
    await log_audit(
        actor_user_id=user["user_id"], action="role_update_clinic_override",
        clinic_id=clinic_id, entity_type="role", entity_id=target_role_id,
        description=f"Customized role {payload.name} for this clinic",
        metadata={"permissions_count": len(payload.permissions), "source_global_role_id": role_id},
    )
    return {"ok": True, "scope": "clinic_override", "role_id": target_role_id}


@router.delete("/roles/{role_id}")
async def delete_role(role_id: str, user=Depends(require_permission("roles.delete"))):
    role = await db.roles.find_one({"role_id": role_id}, {"_id": 0})
    if not role:
        raise HTTPException(404, "Not found")
    if role.get("slug") == "clinic_admin" and not _is_platform_super_admin(user):
        raise HTTPException(403, "Only Super Admin can manage the Clinic Admin role")
    if role.get("is_system_role") and role.get("clinic_id") is None:
        raise HTTPException(400, "System role templates cannot be deleted")
    if role.get("clinic_id") and role["clinic_id"] != user.get("clinic_id") and user.get("role") != "super_admin":
        raise HTTPException(403, "Forbidden")
    # Soft delete
    await db.roles.update_one({"role_id": role_id}, {"$set": {"status": "deleted", "deleted_at": utcnow()}})
    # Detach role from users
    await db.user_roles.delete_many({"role_id": role_id})
    await log_audit(
        actor_user_id=user["user_id"], action="role_delete",
        clinic_id=role.get("clinic_id"), entity_type="role", entity_id=role_id,
    )
    return {"ok": True}


@router.post("/roles/clone")
async def clone_role(payload: CloneRoleInput, user=Depends(require_permission("roles.clone"))):
    if payload.source_role_id:
        src = await db.roles.find_one({"role_id": payload.source_role_id}, {"_id": 0})
        if not src:
            raise HTTPException(404, "Source role not found")
        perms = src.get("permissions", [])
    elif payload.source_template_slug:
        perms = default_permissions_for(payload.source_template_slug)
        if not perms:
            raise HTTPException(404, "Template not found")
    else:
        raise HTTPException(400, "Provide source_role_id or source_template_slug")
    actor_eff = await get_effective_permissions(user)
    # Filter to what actor can grant
    perms = [p for p in perms if p in actor_eff]
    role_id = gen_id("role")
    doc = {
        "role_id": role_id,
        "clinic_id": user.get("clinic_id"),
        "name": payload.new_name,
        "slug": payload.new_name.lower().replace(" ", "_")[:60],
        "description": payload.description,
        "role_type": "clinic",
        "is_system_role": False,
        "is_default": False,
        "permissions": perms,
        "status": "active",
        "created_by": user["user_id"],
        "created_at": utcnow(),
        "updated_at": utcnow(),
    }
    await db.roles.insert_one(doc.copy())
    await log_audit(
        actor_user_id=user["user_id"], action="role_clone",
        clinic_id=user.get("clinic_id"), entity_type="role", entity_id=role_id,
    )
    return doc


# ---------- USERS ----------
def _user_public(u: dict) -> dict:
    return {
        "user_id": u["user_id"], "name": u["name"], "email": u["email"],
        "phone": u.get("phone"), "role": u.get("role"),
        "clinic_id": u.get("clinic_id"), "status": u.get("status", "active"),
        "picture": u.get("picture"), "last_login_at": u.get("last_login_at"),
        "created_at": u.get("created_at"), "deleted_at": u.get("deleted_at"),
    }


@router.get("/users")
async def list_users(
    include_deleted: bool = False,
    q: str = "",
    role: Optional[str] = None,
    clinic_id: Optional[str] = None,
    user=Depends(require_permission("users.view")),
):
    if user.get("role") == "super_admin" and not user.get("_impersonated_by"):
        flt = {}
    else:
        member_ids = await db.user_clinic_memberships.distinct(
            "user_id", {"clinic_id": user.get("clinic_id"), "status": "active"}
        )
        flt = {"$and": [{"$or": [
            {"user_id": {"$in": member_ids}}, {"clinic_id": user.get("clinic_id")},
        ]}]}
    if not include_deleted:
        flt["deleted_at"] = {"$exists": False}
    if role:
        flt["role"] = role
    if clinic_id and user.get("role") == "super_admin" and not user.get("_impersonated_by"):
        member_ids = await db.user_clinic_memberships.distinct("user_id", {"clinic_id": clinic_id})
        flt["user_id"] = {"$in": member_ids}
    if q:
        # FIX (P3): escape regex special chars in user-supplied search to
        # prevent ReDoS / regex injection on Mongo $regex.
        q_safe = re.escape(q)[:200]
        search_clause = {"$or": [
            {"name": {"$regex": q_safe, "$options": "i"}},
            {"email": {"$regex": q_safe, "$options": "i"}},
            {"phone": {"$regex": q_safe, "$options": "i"}},
        ]}
        if "$and" in flt:
            flt["$and"].append(search_clause)
        else:
            flt.update(search_clause)
    rows = await db.users.find(flt, {"_id": 0, "password_hash": 0}).sort("created_at", -1).to_list(500)
    # FIX (code review #5): batch role lookups instead of N+1 per user.
    user_ids = [r["user_id"] for r in rows]
    if user_ids:
        urs = await db.user_roles.find({"user_id": {"$in": user_ids}}, {"_id": 0}).to_list(2000)
        role_ids = list({u["role_id"] for u in urs})
        role_docs = await db.roles.find({"role_id": {"$in": role_ids}}, {"_id": 0}).to_list(len(role_ids) + 1)
        role_by_id = {rd["role_id"]: rd for rd in role_docs}
        roles_by_user: dict[str, list[dict]] = {}
        for u in urs:
            rd = role_by_id.get(u["role_id"])
            if rd:
                roles_by_user.setdefault(u["user_id"], []).append(
                    {"role_id": rd["role_id"], "name": rd["name"]}
                )
    else:
        roles_by_user = {}
    for r in rows:
        r["assigned_roles"] = roles_by_user.get(r["user_id"], [])
    memberships = await db.user_clinic_memberships.find({"user_id": {"$in": user_ids}}, {"_id": 0}).to_list(5000) if user_ids else []
    cids = list({m["clinic_id"] for m in memberships})
    clinics = await db.clinics.find({"clinic_id": {"$in": cids}}, {"_id": 0, "clinic_id": 1, "name": 1}).to_list(1000)
    cmap = {c["clinic_id"]: c["name"] for c in clinics}; mmap = {}
    for m in memberships:
        m["clinic_name"] = cmap.get(m["clinic_id"], "Unknown")
        mmap.setdefault(m["user_id"], []).append(m)
    return [_user_public(u) | {"assigned_roles": u.get("assigned_roles", []), "memberships": mmap.get(u["user_id"], [])} for u in rows]


@router.get("/users/{user_id}")
async def get_user(user_id: str, user=Depends(require_permission("users.view"))):
    target = await db.users.find_one({"user_id": user_id}, {"_id": 0, "password_hash": 0})
    if not target:
        raise HTTPException(404, "Not found")
    if user.get("role") != "super_admin":
        member = await db.user_clinic_memberships.find_one({
            "user_id": user_id, "clinic_id": user.get("clinic_id"), "status": "active",
        })
        if not member and target.get("clinic_id") != user.get("clinic_id"):
            raise HTTPException(403, "Forbidden")
    # Compute effective perms for that user
    eff = await get_effective_permissions(target)
    # Assigned roles
    ur = await db.user_roles.find({"user_id": user_id}, {"_id": 0}).to_list(20)
    role_ids = [u["role_id"] for u in ur]
    roles = await db.roles.find({"role_id": {"$in": role_ids}}, {"_id": 0}).to_list(20)
    # Recent activity
    activity = await db.audit_logs.find({"actor_user_id": user_id}, {"_id": 0}).sort("created_at", -1).to_list(20)
    from identity import memberships_for_user
    return {
        "user": _user_public(target),
        "assigned_roles": roles,
        "effective_permissions": sorted(list(eff)),
        "recent_activity": activity,
        "memberships": await memberships_for_user(user_id),
    }


@router.post("/users")
async def create_user(payload: UserInput, user=Depends(require_permission("users.create"))):
    if await db.users.find_one({"email": payload.email.lower()}):
        raise HTTPException(400, "Email already in use")
    clinic_id = user.get("clinic_id")
    if user.get("role") == "super_admin" and not user.get("_impersonated_by"):
        clinic_id = None
    # FIX (code review #3): validate each role_id is visible to the actor AND
    # only carries permissions the actor themselves hold.
    await _validate_assignable_roles(user, payload.role_ids or [])
    # Determine legacy role string fallback
    role_str = payload.role_slug_fallback or "patient"
    if role_str == "clinic_admin" and not _is_platform_super_admin(user):
        raise HTTPException(403, "Only Super Admin can create clinic administrator accounts")
    user_id = gen_id("user")
    # FIX (SEC-004): never default to a shared password. Generate a temporary
    # password if the caller didn't supply one, and surface it back so the
    # admin can hand it to the user out-of-band. The user must change it on
    # first login (`must_change_password` flag set).
    raw_password = payload.password or generate_temp_password()
    doc = {
        "user_id": user_id,
        "name": payload.name,
        "email": payload.email.lower(),
        "phone": payload.phone,
        "role": role_str,
        "clinic_id": clinic_id,
        "status": "active",
        "password_hash": hash_password(raw_password),
        "must_change_password": not bool(payload.password),
        "created_at": utcnow(),
    }
    await db.users.insert_one(doc.copy())
    # Assign roles
    for rid in payload.role_ids:
        await db.user_roles.insert_one({
            "user_role_id": gen_id("ur"),
            "user_id": user_id, "role_id": rid,
            "clinic_id": clinic_id,
            "assigned_by": user["user_id"], "created_at": utcnow(),
        })
    await log_audit(
        actor_user_id=user["user_id"], action="user_create",
        clinic_id=clinic_id, entity_type="user", entity_id=user_id,
        description=f"Created user {payload.email}",
    )
    out = _user_public(doc)
    # If we generated the password, surface it to the operator ONCE so they
    # can hand it to the new user. Never log it.
    if not payload.password:
        out["temp_password"] = raw_password
        out["must_change_password"] = True
    return out


@router.patch("/users/{user_id}")
async def update_user(user_id: str, payload: UserUpdateInput, user=Depends(require_permission("users.edit"))):
    target = await db.users.find_one({"user_id": user_id}, {"_id": 0})
    if not target:
        raise HTTPException(404, "Not found")
    _deny_clinic_admin_account_control(user, target)
    if user.get("role") != "super_admin" and target.get("clinic_id") != user.get("clinic_id"):
        raise HTTPException(403, "Forbidden")
    upd = {}
    if payload.name is not None:
        upd["name"] = payload.name
    if payload.phone is not None:
        upd["phone"] = payload.phone
    if payload.status is not None:
        upd["status"] = payload.status
    if upd:
        await db.users.update_one({"user_id": user_id}, {"$set": upd})
    # Reset role assignments if provided
    if payload.role_ids is not None:
        # FIX (code review #3): validate before deleting old assignments
        await _validate_assignable_roles(user, payload.role_ids)
        await db.user_roles.delete_many({"user_id": user_id})
        for rid in payload.role_ids:
            await db.user_roles.insert_one({
                "user_role_id": gen_id("ur"),
                "user_id": user_id, "role_id": rid,
                "clinic_id": target.get("clinic_id"),
                "assigned_by": user["user_id"], "created_at": utcnow(),
            })
    await log_audit(
        actor_user_id=user["user_id"], action="user_update",
        clinic_id=target.get("clinic_id"), entity_type="user", entity_id=user_id,
    )
    return {"ok": True}


@router.delete("/users/{user_id}")
async def delete_user(user_id: str, user=Depends(require_permission("users.delete"))):
    target = await db.users.find_one({"user_id": user_id}, {"_id": 0})
    if not target:
        raise HTTPException(404, "Not found")
    _deny_clinic_admin_account_control(user, target)
    if user.get("role") != "super_admin" and target.get("clinic_id") != user.get("clinic_id"):
        raise HTTPException(403, "Forbidden")
    if user_id == user["user_id"]:
        raise HTTPException(400, "Cannot delete yourself")
    # Block removing the last active super_admin
    if target.get("role") == "super_admin":
        remaining = await db.users.count_documents(
            {"role": "super_admin", "status": "active",
             "deleted_at": {"$exists": False},
             "user_id": {"$ne": user_id}},
        )
        if remaining < 1:
            raise HTTPException(400, "Cannot delete the last active super admin")
    await db.users.update_one({"user_id": user_id}, {"$set": {"deleted_at": utcnow(), "status": "suspended"}})
    await log_audit(actor_user_id=user["user_id"], action="user_delete",
                    clinic_id=target.get("clinic_id"), entity_type="user", entity_id=user_id)
    return {"ok": True}


@router.post("/users/{user_id}/restore")
async def restore_user(user_id: str, user=Depends(require_permission("users.restore"))):
    target = await db.users.find_one({"user_id": user_id}, {"_id": 0})
    if not target:
        raise HTTPException(404, "Not found")
    _deny_clinic_admin_account_control(user, target)
    if user.get("role") != "super_admin" and target.get("clinic_id") != user.get("clinic_id"):
        raise HTTPException(403, "Forbidden")
    await db.users.update_one({"user_id": user_id}, {"$unset": {"deleted_at": ""}, "$set": {"status": "active"}})
    await log_audit(actor_user_id=user["user_id"], action="user_restore",
                    clinic_id=target.get("clinic_id"), entity_type="user", entity_id=user_id)
    return {"ok": True}


# ---------- USER ACCOUNT ACTIONS (password reset / resend OTP / resend invite) ----------
class BulkUserActionInput(BaseModel):
    user_ids: List[str]
    action: str  # deactivate | activate | soft_delete | restore | change_role | resend_otp | resend_invite | reset_password
    reason: str = "Bulk admin action"
    role_ids: Optional[List[str]] = None  # for change_role


async def _last_super_admin_guard(target_user_id: str) -> None:
    """Block actions that would leave the platform without an active super_admin."""
    target = await db.users.find_one({"user_id": target_user_id}, {"_id": 0})
    if not target or target.get("role") != "super_admin":
        return
    remaining = await db.users.count_documents(
        {"role": "super_admin", "status": "active",
         "deleted_at": {"$exists": False},
         "user_id": {"$ne": target_user_id}},
    )
    if remaining < 1:
        raise HTTPException(400, "Cannot remove the last active super admin")


@router.post("/users/{user_id}/reset-password")
async def reset_user_password(
    user_id: str,
    user=Depends(require_permission("users.edit")),
):
    target = await db.users.find_one({"user_id": user_id}, {"_id": 0})
    if not target:
        raise HTTPException(404, "Not found")
    _deny_clinic_admin_account_control(user, target)
    if user.get("role") != "super_admin" and target.get("clinic_id") != user.get("clinic_id"):
        raise HTTPException(403, "Forbidden")
    new_password = generate_temp_password()
    await db.users.update_one(
        {"user_id": user_id},
        {"$set": {"password_hash": hash_password(new_password),
                  "must_change_password": True,
                  "password_reset_at": utcnow()}},
    )
    await log_audit(
        actor_user_id=user["user_id"], action="user_password_reset",
        clinic_id=target.get("clinic_id"), entity_type="user", entity_id=user_id,
        description=f"Reset password for {target.get('email')}",
    )
    return {"ok": True, "temp_password": new_password, "must_change_password": True}


@router.post("/users/{user_id}/resend-otp")
async def resend_otp(user_id: str, user=Depends(require_permission("users.edit"))):
    target = await db.users.find_one({"user_id": user_id}, {"_id": 0})
    if not target:
        raise HTTPException(404, "Not found")
    _deny_clinic_admin_account_control(user, target)
    if user.get("role") != "super_admin" and target.get("clinic_id") != user.get("clinic_id"):
        raise HTTPException(403, "Forbidden")
    # OTP delivery is performed by communications integration (Iteration 5).
    # Here we just log the request and return the queued placeholder.
    await log_audit(
        actor_user_id=user["user_id"], action="user_otp_resent",
        clinic_id=target.get("clinic_id"), entity_type="user", entity_id=user_id,
        description=f"OTP resent (queued) to {target.get('email')}",
        metadata={"channel": "email", "stub": True},
    )
    return {"ok": True, "queued": True, "channel": "email",
            "note": "Provider call is queued; OTP delivery wires in Iteration 5"}


@router.post("/users/{user_id}/resend-invite")
async def resend_invite(user_id: str, user=Depends(require_permission("users.edit"))):
    target = await db.users.find_one({"user_id": user_id}, {"_id": 0})
    if not target:
        raise HTTPException(404, "Not found")
    _deny_clinic_admin_account_control(user, target)
    if user.get("role") != "super_admin" and target.get("clinic_id") != user.get("clinic_id"):
        raise HTTPException(403, "Forbidden")
    await log_audit(
        actor_user_id=user["user_id"], action="user_invite_resent",
        clinic_id=target.get("clinic_id"), entity_type="user", entity_id=user_id,
        description=f"Invite resent (queued) to {target.get('email')}",
        metadata={"channel": "email", "stub": True},
    )
    return {"ok": True, "queued": True}


@router.post("/users/bulk")
async def bulk_user_action(
    payload: BulkUserActionInput,
    user=Depends(require_permission("users.edit")),
):
    valid = ("deactivate", "activate", "soft_delete", "restore",
             "change_role", "resend_otp", "resend_invite", "reset_password")
    if payload.action not in valid:
        raise HTTPException(400, f"Invalid action. Allowed: {', '.join(valid)}")
    if not payload.user_ids:
        raise HTTPException(400, "No user_ids provided")
    if len(payload.user_ids) > 500:
        raise HTTPException(400, "Cannot bulk-act on more than 500 users in one call")
    if payload.action == "change_role" and not payload.role_ids:
        raise HTTPException(400, "change_role requires role_ids")
    if payload.action == "change_role":
        # Validate roles assignable by caller
        await _validate_assignable_roles(user, payload.role_ids or [])

    results: dict = {"ok": [], "failed": [], "temp_passwords": {}}
    for uid in payload.user_ids:
        try:
            if uid == user["user_id"] and payload.action in ("soft_delete", "deactivate"):
                results["failed"].append({"user_id": uid, "error": "cannot_modify_self"})
                continue
            target = await db.users.find_one({"user_id": uid}, {"_id": 0})
            if not target:
                results["failed"].append({"user_id": uid, "error": "not_found"})
                continue
            if not _is_platform_super_admin(user) and target.get("role") == "clinic_admin":
                results["failed"].append({"user_id": uid, "error": "super_admin_only"})
                continue
            # Tenant scoping for non-super-admin callers
            if user.get("role") != "super_admin" and target.get("clinic_id") != user.get("clinic_id"):
                results["failed"].append({"user_id": uid, "error": "out_of_scope"})
                continue

            if payload.action == "deactivate":
                await _last_super_admin_guard(uid)
                await db.users.update_one({"user_id": uid}, {"$set": {"status": "inactive"}})
                await log_audit(actor_user_id=user["user_id"], action="user_deactivate",
                                clinic_id=target.get("clinic_id"), entity_type="user", entity_id=uid,
                                description=f"Bulk deactivate {target.get('email')}",
                                metadata={"bulk": True, "reason": payload.reason})
            elif payload.action == "activate":
                await db.users.update_one({"user_id": uid}, {"$set": {"status": "active"}})
                await log_audit(actor_user_id=user["user_id"], action="user_activate",
                                clinic_id=target.get("clinic_id"), entity_type="user", entity_id=uid,
                                description=f"Bulk activate {target.get('email')}",
                                metadata={"bulk": True, "reason": payload.reason})
            elif payload.action == "soft_delete":
                await _last_super_admin_guard(uid)
                await db.users.update_one({"user_id": uid},
                                          {"$set": {"deleted_at": utcnow(), "status": "suspended"}})
                await log_audit(actor_user_id=user["user_id"], action="user_delete",
                                clinic_id=target.get("clinic_id"), entity_type="user", entity_id=uid,
                                description=f"Bulk soft-delete {target.get('email')}",
                                metadata={"bulk": True, "reason": payload.reason})
            elif payload.action == "restore":
                await db.users.update_one({"user_id": uid},
                                          {"$unset": {"deleted_at": ""},
                                           "$set": {"status": "active"}})
                await log_audit(actor_user_id=user["user_id"], action="user_restore",
                                clinic_id=target.get("clinic_id"), entity_type="user", entity_id=uid,
                                description=f"Bulk restore {target.get('email')}",
                                metadata={"bulk": True, "reason": payload.reason})
            elif payload.action == "change_role":
                await db.user_roles.delete_many({"user_id": uid})
                for rid in payload.role_ids or []:
                    await db.user_roles.insert_one({
                        "user_role_id": gen_id("ur"),
                        "user_id": uid, "role_id": rid,
                        "clinic_id": target.get("clinic_id"),
                        "assigned_by": user["user_id"], "created_at": utcnow(),
                    })
                await log_audit(actor_user_id=user["user_id"], action="user_role_change",
                                clinic_id=target.get("clinic_id"), entity_type="user", entity_id=uid,
                                description=f"Bulk role change for {target.get('email')}",
                                metadata={"bulk": True, "new_role_ids": payload.role_ids,
                                          "reason": payload.reason})
            elif payload.action == "reset_password":
                new_pw = generate_temp_password()
                await db.users.update_one(
                    {"user_id": uid},
                    {"$set": {"password_hash": hash_password(new_pw),
                              "must_change_password": True,
                              "password_reset_at": utcnow()}},
                )
                results["temp_passwords"][uid] = new_pw
                await log_audit(actor_user_id=user["user_id"], action="user_password_reset",
                                clinic_id=target.get("clinic_id"), entity_type="user", entity_id=uid,
                                description=f"Bulk password reset {target.get('email')}",
                                metadata={"bulk": True, "reason": payload.reason})
            elif payload.action == "resend_otp":
                await log_audit(actor_user_id=user["user_id"], action="user_otp_resent",
                                clinic_id=target.get("clinic_id"), entity_type="user", entity_id=uid,
                                description=f"Bulk OTP resend {target.get('email')}",
                                metadata={"bulk": True, "stub": True, "reason": payload.reason})
            elif payload.action == "resend_invite":
                await log_audit(actor_user_id=user["user_id"], action="user_invite_resent",
                                clinic_id=target.get("clinic_id"), entity_type="user", entity_id=uid,
                                description=f"Bulk invite resend {target.get('email')}",
                                metadata={"bulk": True, "stub": True, "reason": payload.reason})
            results["ok"].append(uid)
        except HTTPException as he:
            results["failed"].append({"user_id": uid, "error": he.detail})
        except Exception as e:  # noqa: BLE001
            results["failed"].append({"user_id": uid, "error": str(e)})

    await log_audit(
        actor_user_id=user["user_id"], action=f"user_bulk_{payload.action}",
        description=f"Bulk {payload.action}: {len(results['ok'])} ok / {len(results['failed'])} failed",
        metadata={"user_ids": payload.user_ids, "reason": payload.reason,
                  "results": {"ok_count": len(results["ok"]), "failed": results["failed"]}},
    )
    return results


# ---------- ROLE TEMPLATES ----------
@router.get("/role-templates")
async def list_role_templates(user=Depends(require_permission("roles.view"))):
    return [
        {
            "slug": slug,
            "name": slug.replace("_", " ").title(),
            "permissions": default_permissions_for(slug),
            "permission_count": len(default_permissions_for(slug)),
        }
        for slug in DEFAULT_ROLE_PERMISSIONS
    ]


# ---------- ACTIVITY LOGS ----------
@router.get("/activity")
async def activity_logs(limit: int = 50, user=Depends(require_permission("audit_logs.view"))):
    if user.get("role") == "super_admin" and not user.get("_impersonated_by"):
        flt = {}
    else:
        flt = {"clinic_id": user.get("clinic_id")}
    return await db.audit_logs.find(flt, {"_id": 0}).sort("created_at", -1).to_list(limit)
