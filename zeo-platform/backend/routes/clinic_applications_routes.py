"""Phase 5 clinic application review and secure activation lifecycle."""
import hashlib, secrets
from datetime import datetime, timedelta, timezone
from typing import Optional, Literal
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from db import db
from models import gen_id, utcnow
from auth import require_role, log_audit, hash_password
from permissions import ensure_default_role_assignment
from organization import branch_code

router = APIRouter(prefix="/api", tags=["clinic-applications"])
TRANSITIONS = {
    "draft": {"submitted"}, "submitted": {"under_review", "rejected"},
    "under_review": {"info_required", "approved", "rejected"},
    "info_required": {"submitted", "rejected"},
    "approved": {"payment_pending", "active"}, "payment_pending": {"approved", "active", "rejected"},
    "provisioning": {"active"}, "active": set(), "rejected": set(),
}

class TransitionInput(BaseModel):
    status: str
    reason: str = Field(min_length=3, max_length=1000)
    notes: Optional[str] = Field(default=None, max_length=4000)

class ActivationInput(BaseModel):
    token: str
    password: str = Field(min_length=12, max_length=128)

class ApprovalReviewInput(BaseModel):
    plan_id: str
    billing_cycle: Literal["monthly", "yearly"] = "monthly"
    payment_status: Literal["confirmed_offline", "confirmed_online", "trial", "pending"]
    payment_reference: Optional[str] = Field(default=None, max_length=200)
    amount: float = Field(default=0, ge=0)
    notes: str = Field(min_length=3, max_length=2000)

def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()

@router.get("/admin/clinic-applications")
async def list_applications(status: Optional[str] = None, user=Depends(require_role("super_admin"))):
    flt = {"status": status} if status else {}
    return await db.clinic_applications.find(flt, {"_id": 0, "activation_token_hash": 0}).sort("created_at", -1).to_list(500)

@router.get("/admin/clinic-applications/{application_id}")
async def get_application(application_id: str, user=Depends(require_role("super_admin"))):
    row = await db.clinic_applications.find_one({"application_id": application_id}, {"_id": 0, "activation_token_hash": 0})
    if not row: raise HTTPException(404, "Application not found")
    return row

@router.post("/admin/clinic-applications/{application_id}/review")
async def review_application(application_id: str, payload: ApprovalReviewInput, user=Depends(require_role("super_admin"))):
    current = await db.clinic_applications.find_one({"application_id": application_id}, {"_id": 0})
    if not current: raise HTTPException(404, "Application not found")
    if current.get("status") not in {"under_review", "approved", "payment_pending"}: raise HTTPException(409, "Application is not ready for package/payment review")
    plan = await db.plans.find_one({"plan_id": payload.plan_id, "status": "active"}, {"_id": 0})
    if not plan: raise HTTPException(404, "Active package not found")
    if payload.payment_status.startswith("confirmed") and payload.amount > 0 and not payload.payment_reference:
        raise HTTPException(422, "Payment reference is required for a recorded payment")
    now = utcnow(); review = {"plan_id": plan["plan_id"], "plan_name": plan["name"], "billing_cycle": payload.billing_cycle, "payment_status": payload.payment_status, "payment_reference": payload.payment_reference, "amount": payload.amount, "currency": plan.get("currency", "INR"), "notes": payload.notes, "reviewed_by": user["user_id"], "reviewed_at": now}
    result = await db.clinic_applications.update_one({"application_id": application_id, "status": current["status"]}, {"$set": {"plan_id": plan["plan_id"], "approval_review": review, "updated_at": now}})
    if not result.modified_count: raise HTTPException(409, "Application changed concurrently")
    await log_audit(actor_user_id=user["user_id"], action="clinic_application_package_payment_review", entity_type="clinic_application", entity_id=application_id, metadata={"plan_id": plan["plan_id"], "payment_status": payload.payment_status, "amount": payload.amount})
    return {"ok": True, "review": review}

@router.post("/admin/clinic-applications/{application_id}/transition")
async def transition_application(application_id: str, payload: TransitionInput, user=Depends(require_role("super_admin"))):
    current = await db.clinic_applications.find_one({"application_id": application_id}, {"_id": 0})
    if not current: raise HTTPException(404, "Application not found")
    target = payload.status.lower()
    if target not in TRANSITIONS.get(current["status"], set()):
        raise HTTPException(409, f"Cannot transition {current['status']} to {target}")
    now = utcnow(); update = {"status": target, "updated_at": now, "reviewed_by": user["user_id"], "transition_reason": payload.reason, "review_notes": payload.notes}
    raw_token = None
    if target == "active":
        existing_user = await db.users.find_one({"email": current["admin_email"]}, {"_id": 0})
        if existing_user and existing_user.get("user_id") != current.get("admin_user_id"):
            raise HTTPException(409, "Admin email already exists")
        clinic_id = current.get("clinic_id") or gen_id("clinic")
        user_id = current.get("admin_user_id") or gen_id("user")
        organization_id = current.get("organization_id") or gen_id("org")
        clinic = {"clinic_id":clinic_id,"branch_id":clinic_id,"organization_id":organization_id,
                  "branch_code":branch_code(current["clinic_name"], clinic_id),"is_primary_branch":True,
                  "timezone":current.get("timezone") or "Asia/Kolkata","name":current["clinic_name"],
                  "slug":current["clinic_slug"],"status":"active","plan_id":current.get("plan_id"),
                  "created_at":now,"activated_at":now}
        admin = {"user_id":user_id,"name":current["admin_name"],"email":current["admin_email"],"phone":current.get("admin_phone"),"role":"clinic_admin","clinic_id":clinic_id,"status":"pending_activation","created_at":now}
        raw_token = secrets.token_urlsafe(32)
        # Claim recoverable provisioning. The application is not active until
        # every dependent record is present. A retry can resume using stored IDs.
        if current["status"] != "provisioning":
            claim = await db.clinic_applications.update_one(
                {"application_id":application_id,"status":current["status"]},
                {"$set":{"status":"provisioning","clinic_id":clinic_id,"admin_user_id":user_id,
                         "organization_id":organization_id,
                         "provisioning_started_at":now,"updated_at":now}},
            )
            if not claim.modified_count: raise HTTPException(409, "Application changed concurrently")
        try:
            await db.organizations.update_one(
                {"organization_id": organization_id},
                {"$setOnInsert": {"organization_id": organization_id, "name": current["clinic_name"],
                                   "status": "active", "primary_branch_id": clinic_id,
                                   "created_at": now, "source": "clinic_application"}}, upsert=True,
            )
            await db.clinics.update_one({"clinic_id":clinic_id},{"$setOnInsert":clinic},upsert=True)
            await db.users.update_one({"user_id":user_id},{"$setOnInsert":admin},upsert=True)
            await ensure_default_role_assignment(user_id,"clinic_admin",clinic_id,user["user_id"])
            review = current.get("approval_review") or {}
            plan = await db.plans.find_one({"plan_id": current.get("plan_id")}, {"_id": 0}) if current.get("plan_id") else None
            if plan:
                cycle = review.get("billing_cycle") or plan.get("billing_cycle") or "monthly"
                period_days = 365 if cycle == "yearly" else 30
                subscription_id = f"sub_app_{application_id}"
                await db.clinic_subscriptions.update_one(
                    {"subscription_id": subscription_id},
                    {"$setOnInsert": {"subscription_id": subscription_id, "clinic_id": clinic_id, "plan_id": plan["plan_id"], "status": "trial" if review.get("payment_status") == "trial" else "active", "is_trial": review.get("payment_status") == "trial", "started_at": now, "current_period_start": now, "current_period_end": (datetime.now(timezone.utc) + timedelta(days=period_days)).isoformat(), "payment_status": review.get("payment_status") or "confirmed_by_admin", "payment_reference": review.get("payment_reference"), "amount": review.get("amount", 0), "currency": review.get("currency") or plan.get("currency", "INR"), "billing_cycle": cycle, "source_application_id": application_id, "created_at": now, "updated_at": now}}, upsert=True,
                )
            final = await db.clinic_applications.update_one(
                {"application_id":application_id,"status":"provisioning"},
                {"$set":{"status":"active","activation_token_hash":_token_hash(raw_token),
                         "activation_expires_at":(datetime.now(timezone.utc)+timedelta(hours=48)).isoformat(),
                         "activated_at":now,"updated_at":now,"reviewed_by":user["user_id"],
                         "transition_reason":payload.reason,"review_notes":payload.notes},
                 "$push":{"history":{"from":current["status"],"to":"active","reason":payload.reason,
                                      "actor_user_id":user["user_id"],"at":now}}},
            )
            if not final.modified_count: raise HTTPException(409,"Provisioning finalization conflict")
        except HTTPException:
            raise
        except Exception as exc:
            await db.clinic_applications.update_one({"application_id":application_id,"status":"provisioning"},{"$set":{"provisioning_error":str(exc)[:500],"updated_at":utcnow()}})
            raise HTTPException(503,"Provisioning incomplete; retry is safe")
    else:
        res = await db.clinic_applications.update_one({"application_id":application_id,"status":current["status"]},{"$set":update,"$push":{"history":{"from":current["status"],"to":target,"reason":payload.reason,"actor_user_id":user["user_id"],"at":now}}})
        if not res.modified_count: raise HTTPException(409, "Application changed concurrently")
    await log_audit(actor_user_id=user["user_id"],action="clinic_application_transition",entity_type="clinic_application",entity_id=application_id,metadata={"from":current["status"],"to":target,"reason":payload.reason})
    await db.platform_notifications.insert_one({"notification_id":gen_id("notif"),"type":"clinic_application_transition","application_id":application_id,"title":f"{current['clinic_name']}: {current['status']} → {target}","status":"unread","created_at":utcnow()})
    # Token is returned once to the authenticated platform operator, never stored plaintext.
    return {"ok":True,"status":target,"activation_token":raw_token}

@router.post("/auth/activate-clinic-admin")
async def activate_clinic_admin(payload: ActivationInput):
    now = datetime.now(timezone.utc)
    token_hash = _token_hash(payload.token)
    app = await db.clinic_applications.find_one({"activation_token_hash":token_hash,"activation_used_at":{"$exists":False}},{"_id":0})
    if not app: raise HTTPException(400,"Invalid or already used activation link")
    expiry = datetime.fromisoformat(app["activation_expires_at"])
    if expiry <= now: raise HTTPException(400,"Activation link expired")
    claim_id = secrets.token_hex(16)
    claim = await db.clinic_applications.update_one(
        {"application_id":app["application_id"],"activation_token_hash":token_hash,
         "activation_used_at":{"$exists":False},"activation_claim_id":{"$exists":False}},
        {"$set":{"activation_claim_id":claim_id,"activation_claimed_at":utcnow()}},
    )
    if not claim.modified_count: raise HTTPException(409,"Activation link is already being used")
    try:
        user_update = await db.users.update_one(
            {"user_id":app["admin_user_id"],"status":"pending_activation"},
            {"$set":{"password_hash":hash_password(payload.password),"status":"active","activated_at":utcnow()}},
        )
        if not user_update.modified_count:
            raise HTTPException(409,"Pending administrator account is unavailable")
        finalized = await db.clinic_applications.update_one(
            {"application_id":app["application_id"],"activation_claim_id":claim_id,
             "activation_used_at":{"$exists":False}},
            {"$set":{"activation_used_at":utcnow()},
             "$unset":{"activation_token_hash":"","activation_claim_id":"","activation_claimed_at":""}},
        )
        if not finalized.modified_count:
            # Compensate so the token can be safely retried.
            await db.users.update_one({"user_id":app["admin_user_id"],"activated_at":{"$exists":True}},
                                      {"$set":{"status":"pending_activation"},"$unset":{"password_hash":"","activated_at":""}})
            raise HTTPException(503,"Activation finalization failed; retry is safe")
    except Exception:
        await db.clinic_applications.update_one({"application_id":app["application_id"],"activation_claim_id":claim_id},
                                                {"$unset":{"activation_claim_id":"","activation_claimed_at":""}})
        raise
    await log_audit(actor_user_id=app["admin_user_id"],action="clinic_admin_activated",clinic_id=app["clinic_id"],entity_type="user",entity_id=app["admin_user_id"])
    return {"ok":True}
