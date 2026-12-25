"""Seed default system roles + permission assignments.

Run after the main seed.py. Idempotent — safe to re-run.
"""
import asyncio
from db import db
from models import gen_id, utcnow
from permissions import DEFAULT_ROLE_PERMISSIONS, default_permissions_for


async def seed_default_roles():
    """Create default system roles (one set globally) if missing."""
    for slug, perms in DEFAULT_ROLE_PERMISSIONS.items():
        existing = await db.roles.find_one({"slug": slug, "is_system_role": True, "clinic_id": None})
        if existing:
            # Only auto-refresh permissions for roles an admin hasn't
            # manually customized yet (so catalog growth still reaches
            # untouched roles, but never overwrites a deliberate edit).
            if not existing.get("permissions_customized"):
                await db.roles.update_one(
                    {"role_id": existing["role_id"]},
                    {"$set": {"permissions": default_permissions_for(slug), "updated_at": utcnow()}},
                )
            continue
        role_type = "platform" if slug.startswith(("super_admin", "platform_")) else (
            "patient" if slug == "patient" else "clinic"
        )
        doc = {
            "role_id": gen_id("role"),
            "clinic_id": None,
            "name": slug.replace("_", " ").title(),
            "slug": slug,
            "description": f"Default {slug.replace('_', ' ')} role",
            "role_type": role_type,
            "is_system_role": True,
            "is_default": True,
            "permissions": default_permissions_for(slug),
            "permissions_customized": False,
            "status": "active",
            "created_by": "system",
            "created_at": utcnow(),
            "updated_at": utcnow(),
        }
        await db.roles.insert_one(doc.copy())
        print(f"Seeded default role: {slug} ({len(doc['permissions'])} perms)")


async def assign_default_roles_to_users():
    """Link each seeded user to their default role by user.role field."""
    role_map = {}
    async for r in db.roles.find({"is_system_role": True}, {"_id": 0}):
        role_map[r["slug"]] = r["role_id"]
    async for u in db.users.find({}, {"_id": 0}):
        rid = role_map.get(u.get("role"))
        if not rid:
            continue
        exists = await db.user_roles.find_one({"user_id": u["user_id"], "role_id": rid})
        if exists:
            continue
        await db.user_roles.insert_one({
            "user_role_id": gen_id("ur"),
            "user_id": u["user_id"],
            "role_id": rid,
            "clinic_id": u.get("clinic_id"),
            "assigned_by": "system",
            "created_at": utcnow(),
        })


async def run():
    await seed_default_roles()
    await assign_default_roles_to_users()
    print("RBAC seed complete.")


if __name__ == "__main__":
    asyncio.run(run())
