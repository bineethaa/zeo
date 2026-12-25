"""Super Admin clinic-subscription management."""
from datetime import datetime, timezone, timedelta
from typing import Optional, Any, Literal
from fastapi import APIRouter, HTTPException, Depends
from pydantic import BaseModel, Field
from pymongo.errors import DuplicateKeyError
from db import db
from auth import log_audit
from permissions import require_permission
from models import gen_id, utcnow
from billing_engine import (
    get_active_subscription, get_latest_subscription, get_effective_features, trial_remaining_days,
)
from integration_engine import PaymentGatewayManager

router = APIRouter(prefix="/api/subscriptions", tags=["subscriptions"])


# ---------------- SCHEMAS ----------------
class ChangePlanInput(BaseModel):
    plan_id: str
    effective_date: Optional[str] = None  # ISO; default now
    reason: str
    start_trial: bool = False
    notes: Optional[str] = None


class StatusChangeInput(BaseModel):
    reason: str
    notes: Optional[str] = None


class TrialExtendInput(BaseModel):
    extra_days: int
    reason: str


class FeatureOverrideInput(BaseModel):
    feature_key: str
    enabled: bool
    limit_value: Optional[int] = None
    reason: str
    expires_at: Optional[str] = None


class AIOverrideInput(BaseModel):
    ai_enabled_override: Optional[bool] = None
    llm_enabled_override: Optional[bool] = None
    monthly_token_limit_override: Optional[int] = None
    daily_token_limit_override: Optional[int] = None
    monthly_message_limit_override: Optional[int] = None
    daily_message_limit_override: Optional[int] = None
    reason: str
    expires_at: Optional[str] = None


class SubscriptionPaymentOrderInput(BaseModel):
    amount: Optional[float] = None
    currency: str = "INR"
    idempotency_key: Optional[str] = None


class SubscriptionPaymentVerifyInput(BaseModel):
    transaction_id: str
    provider_payment_id: Optional[str] = None
    provider_signature: Optional[str] = None
    status_hint: Optional[str] = None


class SubscriptionOfflinePaymentInput(BaseModel):
    amount: float = Field(gt=0)
    method: Literal["cash", "bank_transfer", "cheque", "upi", "other"]
    reference: str = Field(min_length=2, max_length=200)
    received_on: Optional[str] = None
    notes: Optional[str] = Field(default=None, max_length=500)


# ---------------- HELPERS ----------------
async def _enforce_clinic_status(clinic_id: str, sub_status: str):
    """Keep clinics.status in sync with subscription status (for legacy queries)."""
    legacy = "active"
    if sub_status in ("suspended", "disabled"):
        legacy = sub_status
    elif sub_status in ("cancelled", "expired"):
        legacy = "suspended"
    await db.clinics.update_one({"clinic_id": clinic_id}, {"$set": {"status": legacy}})


def _ensure_own_clinic_or_super(clinic_id: str, user: dict):
    """Non-super-admin callers (e.g. Clinic Admin self-upgrading) may only
    act on their own clinic's subscription — never another tenant's."""
    if user.get("role") == "super_admin" and not user.get("_impersonated_by"):
        return
    if user.get("clinic_id") != clinic_id:
        raise HTTPException(403, "You can only manage your own clinic's subscription")


def _advance_period(value: datetime, cycle: str) -> datetime:
    import calendar
    months = 12 if cycle == "yearly" else 1
    month_index = value.month - 1 + months
    year, month = value.year + month_index // 12, month_index % 12 + 1
    return value.replace(year=year, month=month, day=min(value.day, calendar.monthrange(year, month)[1]))


# ---------------- PLANS CATALOG (clinic-accessible) ----------------
@router.get("/plans")
async def list_plans_for_clinic(user=Depends(require_permission("plans.view"))):
    """Active, publicly-visible plan catalog — used by Clinic Admin to
    browse/upgrade their own plan. Unlike /api/admin/plans (super-admin
    only), this hides draft/internal/private plans (e.g. the legacy
    grandfathered plan) and is available to any role holding plans.view."""
    return await db.plans.find(
        {"status": "active", "visibility": {"$ne": "private"}}, {"_id": 0}
    ).sort("monthly_price", 1).to_list(100)


# ---------------- VIEW ----------------
@router.get("/clinic/{clinic_id}")
async def get_clinic_subscription(clinic_id: str, user=Depends(require_permission("subscriptions.view"))):
    _ensure_own_clinic_or_super(clinic_id, user)
    sub = await get_active_subscription(clinic_id)
    plan = None
    if sub:
        plan = await db.plans.find_one({"plan_id": sub["plan_id"]}, {"_id": 0})
    feats = await get_effective_features(clinic_id)
    overrides = await db.clinic_feature_overrides.find({"clinic_id": clinic_id}, {"_id": 0}).to_list(100)
    ai_override = await db.clinic_ai_settings.find_one({"clinic_id": clinic_id}, {"_id": 0})
    history = await db.subscription_plan_changes.find(
        {"clinic_id": clinic_id}, {"_id": 0}
    ).sort("created_at", -1).to_list(50)
    return {
        "subscription": sub,
        "plan": plan,
        "effective_features": feats,
        "feature_overrides": overrides,
        "ai_override": ai_override,
        "plan_changes": history,
        "trial_remaining_days": trial_remaining_days(sub or {}),
    }


# ---------------- CHANGE PLAN ----------------
@router.post("/clinic/{clinic_id}/change-plan")
async def change_plan(clinic_id: str, payload: ChangePlanInput,
                      user=Depends(require_permission("subscriptions.change_plan"))):
    _ensure_own_clinic_or_super(clinic_id, user)
    new_plan = await db.plans.find_one({"plan_id": payload.plan_id}, {"_id": 0})
    if not new_plan:
        raise HTTPException(404, "Plan not found")
    if new_plan.get("status") != "active":
        raise HTTPException(400, "Plan is not active")
    clinic = await db.clinics.find_one({"clinic_id": clinic_id}, {"_id": 0})
    if not clinic:
        raise HTTPException(404, "Clinic not found")
    current_sub = await get_active_subscription(clinic_id)
    old_plan_id = (current_sub or {}).get("plan_id") or clinic.get("plan_id")
    # Determine if we start a trial
    is_trial = bool(payload.start_trial and new_plan.get("trial_enabled"))
    trial_days = int(new_plan.get("trial_days") or 0)
    trial_start = utcnow() if is_trial else None
    trial_end = (datetime.now(timezone.utc) + timedelta(days=trial_days)).isoformat() if is_trial else None
    status = "trial" if is_trial else "active"
    sub_doc = {
        "subscription_id": gen_id("sub"),
        "clinic_id": clinic_id,
        "plan_id": new_plan["plan_id"],
        "status": status,
        "is_trial": is_trial,
        "trial_started_at": trial_start,
        "trial_ends_at": trial_end,
        "trial_status": "active" if is_trial else None,
        "started_at": utcnow(),
        "current_period_start": utcnow(),
        "current_period_end": (datetime.now(timezone.utc) + timedelta(days=30)).isoformat(),
        "cancelled_at": None,
        "suspended_at": None,
        "disabled_at": None,
        "reactivated_at": None,
        "payment_status": "trial" if is_trial else "pending",
        "amount": new_plan.get("monthly_price") or new_plan.get("price") or 0,
        "currency": new_plan.get("currency", "INR"),
        "billing_cycle": new_plan.get("billing_cycle", "monthly"),
        "notes": payload.notes,
        "created_at": utcnow(),
        "updated_at": utcnow(),
    }
    # FIX (code review #4): Insert the new subscription FIRST, then bulk-cancel
    # any other non-terminal subs for this clinic. This ordering guarantees the
    # clinic is never left without an active subscription if the request is
    # interrupted between writes. update_many is also idempotent if a retry
    # happens after the first run already moved the previous row to cancelled.
    await db.clinic_subscriptions.insert_one(sub_doc.copy())
    await db.clinic_subscriptions.update_many(
        {
            "clinic_id": clinic_id,
            "subscription_id": {"$ne": sub_doc["subscription_id"]},
            "status": {"$nin": ["cancelled", "expired"]},
        },
        {"$set": {"status": "cancelled", "cancelled_at": utcnow(), "updated_at": utcnow()}},
    )
    # Mirror plan_id on clinic for legacy queries
    await db.clinics.update_one({"clinic_id": clinic_id}, {"$set": {"plan_id": new_plan["plan_id"], "status": "active"}})
    # Plan change record
    old_plan = await db.plans.find_one({"plan_id": old_plan_id}, {"_id": 0}) if old_plan_id else None
    change_type = "lateral_change"
    if old_plan and new_plan.get("monthly_price", 0) > (old_plan.get("monthly_price") or old_plan.get("price") or 0):
        change_type = "upgrade"
    elif old_plan and new_plan.get("monthly_price", 0) < (old_plan.get("monthly_price") or old_plan.get("price") or 0):
        change_type = "downgrade"
    elif new_plan.get("visibility") == "private":
        change_type = "private_assignment"
    await db.subscription_plan_changes.insert_one({
        "change_id": gen_id("pchg"),
        "clinic_id": clinic_id,
        "subscription_id": sub_doc["subscription_id"],
        "old_plan_id": old_plan_id,
        "new_plan_id": new_plan["plan_id"],
        "changed_by": user["user_id"],
        "change_type": change_type,
        "effective_date": payload.effective_date or utcnow(),
        "reason": payload.reason,
        "notes": payload.notes,
        "created_at": utcnow(),
    })
    await log_audit(actor_user_id=user["user_id"], action="subscription_change_plan",
                    clinic_id=clinic_id, entity_type="subscription",
                    entity_id=sub_doc["subscription_id"],
                    description=f"Changed plan to {new_plan['name']} ({change_type})",
                    metadata={"old_plan_id": old_plan_id, "new_plan_id": new_plan["plan_id"],
                              "is_trial": is_trial, "reason": payload.reason})
    return sub_doc


# ---------------- STATUS ACTIONS ----------------
async def _update_status(clinic_id: str, new_status: str, payload: StatusChangeInput, actor_id: str, action_key: str):
    # Reactivate is allowed to pick up cancelled subs too — see code review #1.
    if new_status == "active":
        sub = await get_latest_subscription(clinic_id)
    else:
        sub = await get_active_subscription(clinic_id)
    if not sub:
        raise HTTPException(400, "No subscription to update for this clinic")
    if new_status == "active" and sub.get("status") == "active":
        raise HTTPException(400, "Subscription is already active")
    field = {"suspended": "suspended_at", "disabled": "disabled_at",
             "cancelled": "cancelled_at", "active": "reactivated_at"}.get(new_status, "updated_at")
    update = {"status": new_status, field: utcnow(), "updated_at": utcnow(), "notes": payload.notes}
    if new_status == "active":
        # Reactivate clears terminal stamps so future status changes are clean
        update["suspended_at"] = None
        update["disabled_at"] = None
        update["cancelled_at"] = None
    await db.clinic_subscriptions.update_one({"subscription_id": sub["subscription_id"]}, {"$set": update})
    await _enforce_clinic_status(clinic_id, new_status)
    await log_audit(actor_user_id=actor_id, action=action_key,
                    clinic_id=clinic_id, entity_type="subscription",
                    entity_id=sub["subscription_id"],
                    description=f"Status → {new_status}",
                    metadata={"reason": payload.reason, "notes": payload.notes,
                              "previous_status": sub.get("status")})
    return {"ok": True, "status": new_status}


@router.post("/clinic/{clinic_id}/suspend")
async def suspend(clinic_id: str, payload: StatusChangeInput,
                  user=Depends(require_permission("subscriptions.suspend"))):
    return await _update_status(clinic_id, "suspended", payload, user["user_id"], "subscription_suspend")


@router.post("/clinic/{clinic_id}/disable")
async def disable(clinic_id: str, payload: StatusChangeInput,
                  user=Depends(require_permission("subscriptions.disable"))):
    return await _update_status(clinic_id, "disabled", payload, user["user_id"], "subscription_disable")


@router.post("/clinic/{clinic_id}/cancel")
async def cancel(clinic_id: str, payload: StatusChangeInput,
                 user=Depends(require_permission("subscriptions.cancel"))):
    return await _update_status(clinic_id, "cancelled", payload, user["user_id"], "subscription_cancel")


@router.post("/clinic/{clinic_id}/reactivate")
async def reactivate(clinic_id: str, payload: StatusChangeInput,
                     user=Depends(require_permission("subscriptions.reactivate"))):
    return await _update_status(clinic_id, "active", payload, user["user_id"], "subscription_reactivate")


# ---------------- TRIAL ----------------
@router.post("/clinic/{clinic_id}/extend-trial")
async def extend_trial(clinic_id: str, payload: TrialExtendInput,
                       user=Depends(require_permission("subscriptions.extend_trial"))):
    if payload.extra_days <= 0 or payload.extra_days > 90:
        raise HTTPException(400, "extra_days must be between 1 and 90")
    sub = await get_active_subscription(clinic_id)
    if not sub or not sub.get("is_trial"):
        raise HTTPException(400, "Clinic is not currently on trial")
    end = sub.get("trial_ends_at")
    base = datetime.fromisoformat(end) if isinstance(end, str) and end else datetime.now(timezone.utc)
    if base.tzinfo is None:
        base = base.replace(tzinfo=timezone.utc)
    new_end = base + timedelta(days=payload.extra_days)
    await db.clinic_subscriptions.update_one(
        {"subscription_id": sub["subscription_id"]},
        {"$set": {"trial_ends_at": new_end.isoformat(), "trial_status": "extended", "updated_at": utcnow()}},
    )
    await log_audit(actor_user_id=user["user_id"], action="trial_extend",
                    clinic_id=clinic_id, entity_type="subscription",
                    entity_id=sub["subscription_id"],
                    description=f"Extended trial by {payload.extra_days} days",
                    metadata={"reason": payload.reason, "new_trial_end": new_end.isoformat()})
    return {"ok": True, "new_trial_end": new_end.isoformat()}


@router.post("/clinic/{clinic_id}/end-trial")
async def end_trial(clinic_id: str, payload: StatusChangeInput,
                    user=Depends(require_permission("subscriptions.extend_trial"))):
    sub = await get_active_subscription(clinic_id)
    if not sub or not sub.get("is_trial"):
        raise HTTPException(400, "Clinic is not on trial")
    await db.clinic_subscriptions.update_one(
        {"subscription_id": sub["subscription_id"]},
        {"$set": {"is_trial": False, "trial_status": "ended", "status": "active",
                  "updated_at": utcnow(), "payment_status": "pending"}},
    )
    await log_audit(actor_user_id=user["user_id"], action="trial_end",
                    clinic_id=clinic_id, entity_type="subscription",
                    entity_id=sub["subscription_id"],
                    description="Manually ended trial",
                    metadata={"reason": payload.reason})
    return {"ok": True}


# ---------------- FEATURE OVERRIDES ----------------
@router.post("/clinic/{clinic_id}/feature-override")
async def upsert_feature_override(clinic_id: str, payload: FeatureOverrideInput,
                                  user=Depends(require_permission("subscriptions.edit"))):
    existing = await db.clinic_feature_overrides.find_one(
        {"clinic_id": clinic_id, "feature_key": payload.feature_key}, {"_id": 0}
    )
    doc = {
        "override_id": (existing or {}).get("override_id") or gen_id("fov"),
        "clinic_id": clinic_id,
        "feature_key": payload.feature_key,
        "enabled": payload.enabled,
        "limit_value": payload.limit_value,
        "reason": payload.reason,
        "expires_at": payload.expires_at,
        "created_by": user["user_id"],
        "updated_at": utcnow(),
    }
    if existing:
        await db.clinic_feature_overrides.update_one(
            {"clinic_id": clinic_id, "feature_key": payload.feature_key}, {"$set": doc}
        )
    else:
        doc["created_at"] = utcnow()
        await db.clinic_feature_overrides.insert_one(doc.copy())
    await log_audit(actor_user_id=user["user_id"], action="feature_override_set",
                    clinic_id=clinic_id, entity_type="feature_override",
                    entity_id=doc["override_id"],
                    description=f"{payload.feature_key} → {'enabled' if payload.enabled else 'disabled'}",
                    metadata={"reason": payload.reason})
    return doc


@router.delete("/clinic/{clinic_id}/feature-override/{feature_key}")
async def delete_feature_override(clinic_id: str, feature_key: str,
                                   user=Depends(require_permission("subscriptions.edit"))):
    res = await db.clinic_feature_overrides.delete_one({"clinic_id": clinic_id, "feature_key": feature_key})
    await log_audit(actor_user_id=user["user_id"], action="feature_override_remove",
                    clinic_id=clinic_id, entity_type="feature_override",
                    description=f"Removed override for {feature_key}")
    return {"ok": True, "deleted": res.deleted_count}


# ---------------- AI OVERRIDE ----------------
@router.post("/clinic/{clinic_id}/ai-override")
async def upsert_ai_override(clinic_id: str, payload: AIOverrideInput,
                              user=Depends(require_permission("ai_settings.edit"))):
    existing = await db.clinic_ai_settings.find_one({"clinic_id": clinic_id}, {"_id": 0})
    doc = {
        "ai_setting_id": (existing or {}).get("ai_setting_id") or gen_id("ais"),
        "clinic_id": clinic_id,
        "ai_enabled_override": payload.ai_enabled_override,
        "llm_enabled_override": payload.llm_enabled_override,
        "monthly_token_limit_override": payload.monthly_token_limit_override,
        "daily_token_limit_override": payload.daily_token_limit_override,
        "monthly_message_limit_override": payload.monthly_message_limit_override,
        "daily_message_limit_override": payload.daily_message_limit_override,
        "ai_override_reason": payload.reason,
        "ai_override_expires_at": payload.expires_at,
        "updated_by": user["user_id"],
        "updated_at": utcnow(),
    }
    if existing:
        await db.clinic_ai_settings.update_one({"clinic_id": clinic_id}, {"$set": doc})
    else:
        doc["created_at"] = utcnow()
        await db.clinic_ai_settings.insert_one(doc.copy())
    await log_audit(actor_user_id=user["user_id"], action="ai_override_set",
                    clinic_id=clinic_id, entity_type="ai_setting",
                    entity_id=doc["ai_setting_id"],
                    description="AI access override updated",
                    metadata={"reason": payload.reason,
                              "llm_enabled": payload.llm_enabled_override,
                              "monthly_token_limit": payload.monthly_token_limit_override})
    return doc


# ---------------- USAGE DASHBOARD (basic — UI polish in iter 4) ----------------
@router.get("/ai-usage/summary")
async def ai_usage_summary(user=Depends(require_permission("ai_usage.view"))):
    now = datetime.now(timezone.utc)
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0).isoformat()
    total_tokens = 0
    total_cost = 0.0
    requests = 0
    by_clinic: dict[str, dict] = {}
    async for u in db.ai_usage_logs.find({"created_at": {"$gte": month_start}}, {"_id": 0}):
        toks = int(u.get("total_tokens") or 0)
        cost = float(u.get("estimated_cost") or 0)
        total_tokens += toks
        total_cost += cost
        requests += 1
        cid = u.get("clinic_id") or "platform"
        by_clinic.setdefault(cid, {"clinic_id": cid, "tokens": 0, "messages": 0, "cost": 0.0})
        by_clinic[cid]["tokens"] += toks
        by_clinic[cid]["messages"] += 1
        by_clinic[cid]["cost"] += cost
    # Attach clinic name
    clinics_map = {c["clinic_id"]: c["name"] async for c in db.clinics.find({}, {"_id": 0, "clinic_id": 1, "name": 1})}
    rows = []
    for cid, r in by_clinic.items():
        r["clinic_name"] = clinics_map.get(cid, "Platform / N/A")
        r["cost"] = round(r["cost"], 4)
        rows.append(r)
    rows.sort(key=lambda x: x["tokens"], reverse=True)
    return {
        "period_start": month_start,
        "total_requests": requests,
        "total_tokens": total_tokens,
        "total_estimated_cost": round(total_cost, 4),
        "by_clinic": rows,
    }


@router.post("/clinic/{clinic_id}/payment/create-order")
async def create_subscription_payment_order(clinic_id: str, payload: SubscriptionPaymentOrderInput,
                                            user=Depends(require_permission("subscriptions.change_plan"))):
    _ensure_own_clinic_or_super(clinic_id, user)
    sub = await get_latest_subscription(clinic_id)
    if not sub:
        raise HTTPException(404, "Subscription not found")
    amount = float(payload.amount) if payload.amount is not None else float(sub.get("amount") or 0)
    if amount <= 0 and sub.get("plan_id"):
        plan = await db.plans.find_one({"plan_id": sub.get("plan_id")}, {"_id": 0, "monthly_price": 1, "price": 1})
        if plan:
            amount = float(plan.get("monthly_price") or plan.get("price") or 0)
    if amount <= 0:
        raise HTTPException(400, "Invalid amount")

    result = await PaymentGatewayManager.create_order(
        context="platform_subscription",
        clinic_id=clinic_id,
        amount=amount,
        currency=payload.currency,
        metadata={
            "clinic_id": clinic_id,
            "subscription_id": sub.get("subscription_id"),
            "idempotency_key": payload.idempotency_key or f"sub-{sub.get('subscription_id')}-{int(amount*100)}",
        },
    )
    await log_audit(
        actor_user_id=user["user_id"],
        action="subscription_payment_create_order",
        clinic_id=clinic_id,
        entity_type="subscription",
        entity_id=sub.get("subscription_id"),
        metadata={"result_status": result.get("status"), "provider": result.get("provider"), "amount": amount},
    )
    return result


@router.post("/clinic/{clinic_id}/payment/verify")
async def verify_subscription_payment(clinic_id: str, payload: SubscriptionPaymentVerifyInput,
                                      user=Depends(require_permission("subscriptions.change_plan"))):
    _ensure_own_clinic_or_super(clinic_id, user)
    txn = await db.payment_transactions.find_one({"transaction_id": payload.transaction_id}, {"_id": 0})
    if not txn:
        raise HTTPException(404, "Transaction not found")
    if txn.get("owner_type") != "platform":
        raise HTTPException(400, "Not a platform subscription transaction")
    if (txn.get("metadata") or {}).get("clinic_id") and (txn.get("metadata") or {}).get("clinic_id") != clinic_id:
        raise HTTPException(403, "Clinic mismatch")

    result = await PaymentGatewayManager.verify_client_payment(
        transaction_id=payload.transaction_id,
        provider_payment_id=payload.provider_payment_id,
        provider_signature=payload.provider_signature,
        status_hint=payload.status_hint,
    )
    await log_audit(
        actor_user_id=user["user_id"],
        action="subscription_payment_verify",
        clinic_id=clinic_id,
        entity_type="subscription",
        entity_id=(txn.get("metadata") or {}).get("subscription_id"),
        metadata={"status": result.get("status"), "provider_reference": result.get("provider_reference")},
    )
    return result


@router.post("/clinic/{clinic_id}/payment/offline")
async def record_subscription_offline_payment(clinic_id: str, payload: SubscriptionOfflinePaymentInput,
                                              user=Depends(require_permission("subscriptions.change_plan"))):
    if user.get("role") != "super_admin" or user.get("_impersonated_by"):
        raise HTTPException(403, "Only a Super Admin can record an offline subscription payment")
    sub = await get_latest_subscription(clinic_id)
    if not sub:
        raise HTTPException(404, "Subscription not found")
    reference_key = f"subscription:{clinic_id}:{payload.reference.strip().lower()}"
    if await db.subscription_offline_payments.find_one({"reference_key": reference_key}, {"_id": 1}):
        raise HTTPException(409, "This offline payment reference has already been recorded")
    now = datetime.now(timezone.utc)
    try:
        received = datetime.fromisoformat(payload.received_on.replace("Z", "+00:00")) if payload.received_on else now
    except ValueError:
        raise HTTPException(422, "Received date must be ISO-8601")
    current_end_raw = sub.get("current_period_end")
    try:
        current_end = datetime.fromisoformat(current_end_raw.replace("Z", "+00:00")) if current_end_raw else now
    except ValueError:
        current_end = now
    period_start = max(current_end, now)
    period_end = _advance_period(period_start, sub.get("billing_cycle") or "monthly")
    payment = {
        "offline_payment_id": gen_id("suboff"), "reference_key": reference_key,
        "clinic_id": clinic_id, "subscription_id": sub.get("subscription_id"),
        "amount": round(payload.amount, 2), "currency": sub.get("currency", "INR"),
        "method": payload.method, "reference": payload.reference.strip(), "notes": payload.notes,
        "received_on": received.isoformat(), "recorded_at": utcnow(), "recorded_by": user["user_id"],
        "period_start": period_start.isoformat(), "period_end": period_end.isoformat(), "status": "confirmed",
    }
    try:
        try:
            await db.subscription_offline_payments.insert_one(payment.copy())
        except DuplicateKeyError:
            raise HTTPException(409, "This offline payment reference has already been recorded")
        updated = await db.clinic_subscriptions.update_one(
            {"subscription_id": sub.get("subscription_id"), "current_period_end": sub.get("current_period_end")},
            {"$set": {"status": "active", "is_trial": False, "payment_status": "paid",
                      "payment_method": payload.method, "last_payment_at": received.isoformat(),
                      "last_payment_reference": payload.reference.strip(), "current_period_start": period_start.isoformat(),
                      "current_period_end": period_end.isoformat(), "renewal_date": period_end.isoformat(),
                      "updated_at": utcnow()}},
        )
        if not updated.modified_count:
            raise RuntimeError("Subscription changed while payment was being recorded")
    except Exception:
        await db.subscription_offline_payments.delete_one({"offline_payment_id": payment["offline_payment_id"]})
        raise
    await log_audit(actor_user_id=user["user_id"], action="subscription_offline_payment_record",
                    clinic_id=clinic_id, entity_type="subscription", entity_id=sub.get("subscription_id"),
                    metadata={"offline_payment_id": payment["offline_payment_id"], "method": payload.method,
                              "reference": payload.reference.strip(), "amount": payment["amount"],
                              "period_end": payment["period_end"]})
    return {key: value for key, value in payment.items() if key != "reference_key"}
