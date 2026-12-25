"""Super Admin pricing-plan CRUD."""
from datetime import datetime, timezone
from typing import Optional, Any
from fastapi import APIRouter, HTTPException, Depends
from pydantic import BaseModel, Field
from db import db
from auth import log_audit, get_current_user
from permissions import require_permission
from models import gen_id, utcnow
from billing_engine import feature_keys, categorised_features

router = APIRouter(prefix="/api/plans", tags=["plans"])


# ---------------- SCHEMAS ----------------
class PlanFeatureCfg(BaseModel):
    enabled: bool = False
    limit: Optional[int] = None


class PlanAICfg(BaseModel):
    monthly_token_limit: Optional[int] = None
    daily_token_limit: Optional[int] = None
    monthly_message_limit: Optional[int] = None
    daily_message_limit: Optional[int] = None
    hard_stop_enabled: bool = True
    allowed_roles: list[str] = Field(default_factory=lambda: ["clinic_admin", "doctor", "receptionist"])
    overage_allowed: bool = False
    overage_price_per_1k_tokens: Optional[float] = None


class PlanInput(BaseModel):
    name: str
    slug: Optional[str] = None
    short_description: Optional[str] = ""
    description: Optional[str] = ""
    monthly_price: float = 0
    yearly_price: Optional[float] = None
    currency: str = "INR"
    billing_cycle_options: list[str] = Field(default_factory=lambda: ["monthly"])
    trial_enabled: bool = False
    trial_days: int = 0
    trial_requires_payment_method: bool = False
    trial_auto_convert_to_paid: bool = False
    trial_expiry_action: str = "suspend"  # suspend | downgrade | keep_active_pending_payment
    visibility: str = "public"  # public | private
    is_recommended: bool = False
    display_order: int = 100
    status: str = "active"  # active | inactive | archived
    features: dict[str, PlanFeatureCfg] = Field(default_factory=dict)
    ai: PlanAICfg = Field(default_factory=PlanAICfg)
    limits: dict[str, Any] = Field(default_factory=dict)
    support_level: Optional[str] = None


def _normalise_slug(s: str) -> str:
    return "".join(c if c.isalnum() else "-" for c in s.lower()).strip("-")[:60]


def _plan_doc(payload: PlanInput, user_id: str, plan_id: Optional[str] = None) -> dict:
    limits = dict(payload.limits or {})
    if limits.get("branches") is not None:
        try:
            limits["branches"] = int(limits["branches"])
        except (TypeError, ValueError):
            raise HTTPException(422, "Branch limit must be a positive integer or null")
        if limits["branches"] < 1:
            raise HTTPException(422, "Branch limit must be at least 1 or null for unlimited")
    return {
        "plan_id": plan_id or gen_id("plan"),
        "name": payload.name,
        "slug": (payload.slug or _normalise_slug(payload.name)),
        "short_description": payload.short_description or "",
        "description": payload.description or "",
        "monthly_price": float(payload.monthly_price),
        "yearly_price": float(payload.yearly_price) if payload.yearly_price is not None else None,
        # Keep legacy `price` field in sync so older code (admin_routes overview, seed.py) keeps working.
        "price": float(payload.monthly_price),
        "currency": payload.currency,
        "billing_cycle": (payload.billing_cycle_options or ["monthly"])[0],
        "billing_cycle_options": payload.billing_cycle_options,
        "trial_enabled": payload.trial_enabled,
        "trial_days": int(payload.trial_days or 0),
        "trial_requires_payment_method": payload.trial_requires_payment_method,
        "trial_auto_convert_to_paid": payload.trial_auto_convert_to_paid,
        "trial_expiry_action": payload.trial_expiry_action,
        "visibility": payload.visibility,
        "is_recommended": payload.is_recommended,
        "display_order": payload.display_order,
        "status": payload.status,
        "features": {k: v.model_dump() for k, v in payload.features.items()},
        "ai": payload.ai.model_dump(),
        "limits": limits,
        # Mirror primary features into a flat features array for old code (landing page).
        "features_list": [k for k, v in payload.features.items() if v.enabled][:12],
        "support_level": payload.support_level,
        "updated_by": user_id,
        "updated_at": utcnow(),
    }


# ---------------- CRUD ----------------
@router.get("/catalog/features")
async def list_feature_catalog(user=Depends(require_permission("plans.view"))):
    return {"categories": categorised_features(), "all_keys": feature_keys()}


@router.get("")
async def list_plans(include_archived: bool = False, user=Depends(require_permission("plans.view"))):
    q: dict[str, Any] = {} if include_archived else {"status": {"$ne": "archived"}}
    plans = await db.plans.find(q, {"_id": 0}).sort([("display_order", 1), ("monthly_price", 1)]).to_list(200)
    # FIX (code review #5): single-pass aggregation instead of N count_documents
    counts: dict[str, int] = {}
    pipeline = [
        {"$match": {"status": {"$nin": ["cancelled", "expired"]}}},
        {"$group": {"_id": "$plan_id", "n": {"$sum": 1}}},
    ]
    async for row in db.clinic_subscriptions.aggregate(pipeline):
        counts[row["_id"]] = row["n"]
    for p in plans:
        p["clinics_count"] = counts.get(p["plan_id"], 0)
    return plans


@router.get("/public")
async def list_public_plans():
    """Used by the marketing landing page — no auth, only active public plans."""
    plans = await db.plans.find(
        {"status": "active", "visibility": "public"}, {"_id": 0}
    ).sort([("display_order", 1), ("monthly_price", 1)]).to_list(50)
    out = []
    for p in plans:
        feats = p.get("features") or {}
        out.append({
            "plan_id": p["plan_id"],
            "name": p["name"],
            "slug": p.get("slug"),
            "short_description": p.get("short_description") or "",
            "description": p.get("description") or "",
            "monthly_price": p.get("monthly_price", p.get("price", 0)),
            "yearly_price": p.get("yearly_price"),
            "currency": p.get("currency", "INR"),
            "trial_enabled": p.get("trial_enabled", False),
            "trial_days": p.get("trial_days", 0),
            "is_recommended": p.get("is_recommended", False),
            "features_list": p.get("features_list", []),
            "branch_limit": (p.get("limits") or {}).get("branches"),
            "chatbot_basic": feats.get("chatbot_basic", {}).get("enabled", False),
            "premium_ai": feats.get("chatbot_premium_llm", {}).get("enabled", False),
        })
    return out


@router.get("/{plan_id}")
async def get_plan(plan_id: str, user=Depends(require_permission("plans.view"))):
    plan = await db.plans.find_one({"plan_id": plan_id}, {"_id": 0})
    if not plan:
        raise HTTPException(404, "Plan not found")
    plan["clinics_count"] = await db.clinic_subscriptions.count_documents(
        {"plan_id": plan_id, "status": {"$nin": ["cancelled", "expired"]}}
    )
    plan["clinics"] = await db.clinic_subscriptions.find(
        {"plan_id": plan_id, "status": {"$nin": ["cancelled", "expired"]}},
        {"_id": 0, "clinic_id": 1, "status": 1, "is_trial": 1, "trial_ends_at": 1},
    ).to_list(100)
    return plan


@router.post("")
async def create_plan(payload: PlanInput, user=Depends(require_permission("plans.create"))):
    if await db.plans.find_one({"slug": payload.slug or _normalise_slug(payload.name)}):
        raise HTTPException(400, "Plan with that slug already exists")
    doc = _plan_doc(payload, user["user_id"])
    doc["created_by"] = user["user_id"]
    doc["created_at"] = utcnow()
    await db.plans.insert_one(doc.copy())
    await log_audit(actor_user_id=user["user_id"], action="plan_create",
                    entity_type="plan", entity_id=doc["plan_id"],
                    description=f"Created plan {doc['name']}",
                    metadata={"visibility": doc["visibility"], "monthly_price": doc["monthly_price"]})
    return doc


@router.put("/{plan_id}")
async def update_plan(plan_id: str, payload: PlanInput, user=Depends(require_permission("plans.edit"))):
    existing = await db.plans.find_one({"plan_id": plan_id}, {"_id": 0})
    if not existing:
        raise HTTPException(404, "Plan not found")
    doc = _plan_doc(payload, user["user_id"], plan_id)
    doc["created_by"] = existing.get("created_by")
    doc["created_at"] = existing.get("created_at", utcnow())
    await db.plans.replace_one({"plan_id": plan_id}, doc)
    await log_audit(actor_user_id=user["user_id"], action="plan_edit",
                    entity_type="plan", entity_id=plan_id,
                    description=f"Edited plan {doc['name']}",
                    metadata={"old": {k: existing.get(k) for k in ("monthly_price", "visibility", "status")},
                              "new": {k: doc.get(k) for k in ("monthly_price", "visibility", "status")}})
    return doc


@router.post("/{plan_id}/clone")
async def clone_plan(plan_id: str, user=Depends(require_permission("plans.clone"))):
    existing = await db.plans.find_one({"plan_id": plan_id}, {"_id": 0})
    if not existing:
        raise HTTPException(404, "Plan not found")
    new = dict(existing)
    new["plan_id"] = gen_id("plan")
    new["name"] = existing["name"] + " (Copy)"
    new["slug"] = _normalise_slug(new["name"]) + "-" + new["plan_id"][-6:]
    new["status"] = "inactive"
    new["visibility"] = "private"
    new["is_recommended"] = False
    new["created_by"] = user["user_id"]
    new["created_at"] = utcnow()
    new["updated_at"] = utcnow()
    await db.plans.insert_one(new.copy())
    await log_audit(actor_user_id=user["user_id"], action="plan_clone",
                    entity_type="plan", entity_id=new["plan_id"],
                    description=f"Cloned plan {existing['name']} → {new['name']}")
    return new


@router.patch("/{plan_id}/status")
async def set_status(plan_id: str, status: str, user=Depends(require_permission("plans.edit"))):
    if status not in ("active", "inactive", "archived"):
        raise HTTPException(400, "Invalid status")
    plan = await db.plans.find_one({"plan_id": plan_id}, {"_id": 0})
    if not plan:
        raise HTTPException(404, "Plan not found")
    await db.plans.update_one({"plan_id": plan_id},
                              {"$set": {"status": status, "updated_at": utcnow(), "updated_by": user["user_id"]}})
    await log_audit(actor_user_id=user["user_id"], action=f"plan_{status}",
                    entity_type="plan", entity_id=plan_id,
                    description=f"Plan {plan['name']} marked {status}")
    return {"ok": True, "status": status}


@router.patch("/{plan_id}/visibility")
async def set_visibility(plan_id: str, visibility: str, user=Depends(require_permission("plans.edit"))):
    if visibility not in ("public", "private"):
        raise HTTPException(400, "Invalid visibility")
    plan = await db.plans.find_one({"plan_id": plan_id}, {"_id": 0})
    if not plan:
        raise HTTPException(404, "Plan not found")
    await db.plans.update_one({"plan_id": plan_id},
                              {"$set": {"visibility": visibility, "updated_at": utcnow(), "updated_by": user["user_id"]}})
    await log_audit(actor_user_id=user["user_id"], action="plan_visibility_change",
                    entity_type="plan", entity_id=plan_id,
                    description=f"Plan {plan['name']} → {visibility}")
    return {"ok": True, "visibility": visibility}


@router.delete("/{plan_id}")
async def delete_plan(plan_id: str, user=Depends(require_permission("plans.delete"))):
    in_use = await db.clinic_subscriptions.count_documents(
        {"plan_id": plan_id, "status": {"$nin": ["cancelled", "expired"]}}
    )
    if in_use > 0:
        raise HTTPException(400, f"Plan is in use by {in_use} clinic(s). Archive it instead.")
    plan = await db.plans.find_one({"plan_id": plan_id}, {"_id": 0})
    if not plan:
        raise HTTPException(404, "Plan not found")
    await db.plans.delete_one({"plan_id": plan_id})
    await log_audit(actor_user_id=user["user_id"], action="plan_delete",
                    entity_type="plan", entity_id=plan_id,
                    description=f"Deleted plan {plan['name']}")
    return {"ok": True}
