"""Auth routes: login, register clinic, google session exchange, me, logout."""
from datetime import datetime, timedelta, timezone
import hashlib
import os
import secrets
import requests
from fastapi import APIRouter, HTTPException, Response, Request, Depends
from pydantic import BaseModel, EmailStr, Field
from pymongo import ReturnDocument
from db import db
from models import LoginInput, RegisterClinicInput, gen_id, utcnow
from auth import (
    hash_password,
    verify_password,
    make_jwt,
    emergent_fetch_session,
    get_current_user,
    log_audit,
)
from billing_engine import is_clinic_accessible
from integration_engine import GoogleOAuthService, EmailService
from crypto_helper import decrypt
from permissions import ensure_default_role_assignment
from staff_sessions import start_staff_session, end_staff_session

router = APIRouter(prefix="/api/auth", tags=["auth"])


class GoogleSessionInput(BaseModel):
    session_id: str


class PatientRegistrationRequest(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    email: EmailStr
    phone: str | None = Field(default=None, max_length=30)
    password: str = Field(min_length=8, max_length=128)
    captcha_token: str = Field(min_length=10, max_length=4096)


class PatientRegistrationVerify(BaseModel):
    email: EmailStr
    code: str = Field(pattern=r"^\d{6}$")


class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class PasswordResetInput(BaseModel):
    token: str = Field(min_length=32, max_length=512)
    new_password: str = Field(min_length=12, max_length=128)


PASSWORD_RESET_MESSAGE = "If an active account exists for that email, a password-reset link has been sent."


def _password_reset_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


@router.post("/forgot-password")
async def forgot_password(payload: ForgotPasswordRequest, request: Request):
    """Issue a short-lived, single-use reset token without disclosing accounts."""
    email = payload.email.lower()
    user = await db.users.find_one(
        {"email": email, "status": "active", "password_hash": {"$exists": True}},
        {"_id": 0, "user_id": 1, "clinic_id": 1, "email": 1},
    )
    if not user:
        return {"message": PASSWORD_RESET_MESSAGE}

    now = datetime.now(timezone.utc)
    await db.password_reset_tokens.update_many(
        {"user_id": user["user_id"], "used_at": None},
        {"$set": {"used_at": now, "superseded": True}},
    )
    token = secrets.token_urlsafe(48)
    token_id = gen_id("pwreset")
    await db.password_reset_tokens.insert_one({
        "token_id": token_id,
        "user_id": user["user_id"],
        "token_hash": _password_reset_hash(token),
        "created_at": now,
        "expires_at": now + timedelta(minutes=20),
        "used_at": None,
        "requested_ip": request.client.host if request.client else None,
    })
    frontend = os.environ.get("FRONTEND_PUBLIC_URL", "https://medigenie.in").rstrip("/")
    reset_url = f"{frontend}/reset-password?token={token}"
    sent = await EmailService.send(
        clinic_id=user.get("clinic_id"), recipient=email,
        template_key="password_reset", subject="Reset your MediGenie password",
        body=f"Use this secure link to reset your MediGenie password: {reset_url}\n\nThis link expires in 20 minutes and can be used once.",
        user_id=user["user_id"],
    )
    await log_audit(
        actor_user_id=user["user_id"], action="password_reset_requested",
        clinic_id=user.get("clinic_id"), entity_type="user", entity_id=user["user_id"],
        description=f"Password reset requested; delivery status: {sent.get('status', 'unknown')}",
    )
    return {"message": PASSWORD_RESET_MESSAGE}


@router.post("/reset-password")
async def reset_password(payload: PasswordResetInput, request: Request):
    now = datetime.now(timezone.utc)
    token_hash = _password_reset_hash(payload.token)
    pending = await db.password_reset_tokens.find_one(
        {"token_hash": token_hash, "used_at": None, "expires_at": {"$gt": now}},
        {"_id": 0},
    )
    if not pending:
        raise HTTPException(400, "This password-reset link is invalid or has expired")
    user = await db.users.find_one({"user_id": pending["user_id"], "status": "active"}, {"_id": 0})
    if not user:
        raise HTTPException(400, "This password-reset link is invalid or has expired")
    if verify_password(payload.new_password, user.get("password_hash", "")):
        raise HTTPException(422, "New password must be different from the current password")
    reset = await db.password_reset_tokens.find_one_and_update(
        {"token_hash": token_hash, "used_at": None,
         "expires_at": {"$gt": now}},
        {"$set": {"used_at": now, "used_ip": request.client.host if request.client else None}},
        projection={"_id": 0}, return_document=ReturnDocument.AFTER,
    )
    if not reset:
        raise HTTPException(400, "This password-reset link is invalid or has expired")
    await db.users.update_one(
        {"user_id": user["user_id"]},
        {"$set": {"password_hash": hash_password(payload.new_password),
                  "must_change_password": False, "password_changed_at": utcnow()},
         "$inc": {"token_version": 1}},
    )
    await db.user_sessions.delete_many({"user_id": user["user_id"]})
    await db.password_reset_tokens.update_many(
        {"user_id": user["user_id"], "used_at": None},
        {"$set": {"used_at": now, "superseded": True}},
    )
    await log_audit(
        actor_user_id=user["user_id"], action="password_reset_completed",
        clinic_id=user.get("clinic_id"), entity_type="user", entity_id=user["user_id"],
        description="Password reset completed; sessions revoked",
    )
    return {"message": "Password reset successful. You can now sign in."}


async def _recaptcha_setting():
    return await db.integration_settings.find_one({
        "owner_type": "platform", "provider_category": "security",
        "provider_key": "recaptcha", "is_enabled": True,
    }, {"_id": 0})


@router.get("/patient-registration/config")
async def patient_registration_config():
    setting = await _recaptcha_setting()
    return {"enabled": bool(setting), "site_key": (setting or {}).get("public_config", {}).get("site_key")}


@router.post("/patient-registration/request-code")
async def request_patient_registration(payload: PatientRegistrationRequest, request: Request):
    setting = await _recaptcha_setting()
    if not setting:
        raise HTTPException(503, "Patient registration security is not configured")
    secret_key = (decrypt(setting.get("encrypted_credentials")) or {}).get("secret_key")
    if not secret_key:
        raise HTTPException(503, "Patient registration security is incomplete")
    verification = requests.post("https://www.google.com/recaptcha/api/siteverify", data={
        "secret": secret_key, "response": payload.captcha_token,
        "remoteip": request.client.host if request.client else None,
    }, timeout=15).json()
    if not verification.get("success"):
        raise HTTPException(400, "Captcha verification failed")
    email = payload.email.lower()
    if await db.users.find_one({"email": email}):
        raise HTTPException(400, "Email already registered")
    code = f"{secrets.randbelow(1000000):06d}"
    now = datetime.now(timezone.utc)
    pending = {
        "email": email, "name": payload.name.strip(), "phone": payload.phone,
        "password_hash": hash_password(payload.password),
        "code_hash": hashlib.sha256(code.encode()).hexdigest(),
        "expires_at": (now + timedelta(minutes=10)).isoformat(), "attempts": 0,
        "created_at": now.isoformat(),
    }
    await db.patient_registration_verifications.replace_one({"email": email}, pending, upsert=True)
    sent = await EmailService.send(clinic_id=None, recipient=email,
        template_key="patient_registration_verification", subject="Verify your MediGenie account",
        body=f"Your MediGenie verification code is {code}. It expires in 10 minutes.")
    if sent.get("status") != "sent":
        await db.patient_registration_verifications.delete_one({"email": email})
        raise HTTPException(503, "Verification email could not be sent. Please try again later.")
    return {"message": "Verification code sent", "expires_in_minutes": 10}


@router.post("/patient-registration/verify")
async def verify_patient_registration(payload: PatientRegistrationVerify):
    email = payload.email.lower()
    pending = await db.patient_registration_verifications.find_one({"email": email}, {"_id": 0})
    if not pending:
        raise HTTPException(400, "Registration request not found or expired")
    if datetime.fromisoformat(pending["expires_at"]) < datetime.now(timezone.utc):
        await db.patient_registration_verifications.delete_one({"email": email})
        raise HTTPException(400, "Verification code expired")
    if pending.get("attempts", 0) >= 5:
        raise HTTPException(429, "Too many verification attempts")
    if not secrets.compare_digest(pending["code_hash"], hashlib.sha256(payload.code.encode()).hexdigest()):
        await db.patient_registration_verifications.update_one({"email": email}, {"$inc": {"attempts": 1}})
        raise HTTPException(400, "Invalid verification code")
    if await db.users.find_one({"email": email}):
        raise HTTPException(400, "Email already registered")
    user = {"user_id": gen_id("user"), "name": pending["name"], "email": email,
            "phone": pending.get("phone"), "password_hash": pending["password_hash"],
            "role": "patient", "clinic_id": None, "status": "active", "email_verified": True,
            "created_at": utcnow()}
    await db.users.insert_one(user)
    await db.patient_registration_verifications.delete_one({"email": email})
    await log_audit(actor_user_id=user["user_id"], action="patient_online_registration",
                    entity_type="user", entity_id=user["user_id"], description="Verified online patient registration")
    return {"message": "Patient account created. You can now sign in."}


def _user_public(u: dict) -> dict:
    return {
        "user_id": u["user_id"],
        "name": u["name"],
        "email": u["email"],
        "phone": u.get("phone"),
        "role": u["role"],
        "clinic_id": u.get("clinic_id"),
        "status": u.get("status", "active"),
        "picture": u.get("picture"),
        "must_change_password": bool(u.get("must_change_password")),
    }


async def _close_stale_impersonation_on_login(user: dict) -> None:
    """A fresh Super Admin login must always start in the administrator context."""
    if user.get("role") != "super_admin":
        return
    await db.impersonation_sessions.update_many(
        {"super_admin_id": user["user_id"], "status": "active"},
        {"$set": {"status": "ended", "ended_at": utcnow(), "end_reason": "super_admin_reauthenticated"}},
    )


@router.post("/login")
async def login(payload: LoginInput, response: Response):
    user = await db.users.find_one({"email": payload.email.lower()}, {"_id": 0})
    if not user or not user.get("password_hash"):
        raise HTTPException(status_code=401, detail="Invalid credentials")
    if not verify_password(payload.password, user["password_hash"]):
        raise HTTPException(status_code=401, detail="Invalid credentials")
    if user.get("status") != "active":
        raise HTTPException(status_code=403, detail="Account suspended")
    # Block login for disabled clinics (super admin bypass)
    if user.get("role") != "super_admin" and user.get("clinic_id"):
        access = await is_clinic_accessible(user["clinic_id"])
        if not access["accessible"]:
            raise HTTPException(status_code=403, detail=access["reason"] or "Clinic unavailable")
    await _close_stale_impersonation_on_login(user)
    token = make_jwt(user["user_id"], int(user.get("token_version", 0)))
    await start_staff_session(token, user)
    await log_audit(
        actor_user_id=user["user_id"],
        action="login",
        clinic_id=user.get("clinic_id"),
        description="Email/password login",
    )
    return {"token": token, "user": _user_public(user)}


@router.post("/register-clinic")
async def register_clinic(payload: RegisterClinicInput):
    # Check email uniqueness
    email = payload.admin_email.lower()
    existing = await db.users.find_one({"email": email})
    pending = await db.clinic_applications.find_one({"admin_email": email, "status": {"$nin": ["rejected"]}})
    if existing or pending:
        raise HTTPException(status_code=400, detail="Email already registered")
    slug = payload.clinic_slug.lower()
    slug_exists = await db.clinics.find_one({"slug": slug})
    pending_slug = await db.clinic_applications.find_one({"clinic_slug": slug, "status": {"$nin": ["rejected"]}})
    if slug_exists or pending_slug:
        raise HTTPException(status_code=400, detail="Clinic slug already taken")

    # Get a default plan
    plan = await db.plans.find_one({"name": "Starter"}, {"_id": 0})
    plan_id = payload.plan_id or (plan["plan_id"] if plan else None)

    application_id = gen_id("app")
    now = utcnow()
    application = {"application_id":application_id,"clinic_name":payload.clinic_name,"clinic_slug":slug,"admin_name":payload.admin_name,"admin_email":email,"admin_phone":payload.admin_phone,"plan_id":plan_id,"status":"submitted","created_at":now,"updated_at":now,"history":[{"from":"draft","to":"submitted","at":now,"actor":"applicant"}]}
    await db.clinic_applications.insert_one(application)
    await db.platform_notifications.insert_one({"notification_id":gen_id("notif"),"type":"clinic_application_submitted","application_id":application_id,"title":f"New clinic application: {payload.clinic_name}","status":"unread","created_at":now})
    await log_audit(
        actor_user_id=f"applicant:{application_id}", action="clinic_application_submitted",
        entity_type="clinic_application", entity_id=application_id,
        description=f"Clinic application submitted: {payload.clinic_name}",
    )
    return {"application_id":application_id,"status":"submitted","message":"Application submitted for review"}


@router.post("/google/session")
async def google_session(payload: GoogleSessionInput, response: Response):
    """Exchange Emergent session_id for session_token (httpOnly cookie)."""
    if not await GoogleOAuthService.signin_enabled():
        raise HTTPException(status_code=403, detail="Google sign-in is not enabled")

    sess = await emergent_fetch_session(payload.session_id)
    email = sess["email"].lower()
    name = sess.get("name") or email.split("@")[0]
    picture = sess.get("picture")
    session_token = sess["session_token"]

    existing = await db.users.find_one({"email": email}, {"_id": 0})
    if existing:
        if existing.get("status") not in (None, "active"):
            raise HTTPException(status_code=403, detail="Your account is not active")
        if existing.get("clinic_id"):
            gate = await is_clinic_accessible(existing.get("clinic_id"))
            if not gate.get("accessible"):
                raise HTTPException(status_code=403, detail=gate.get("reason") or "Clinic is not accessible")
        user_id = existing["user_id"]
        # Update picture if not set
        if picture and not existing.get("picture"):
            await db.users.update_one(
                {"user_id": user_id}, {"$set": {"picture": picture}}
            )
            existing["picture"] = picture
        user = existing
    else:
        # First time → create patient (no clinic_id)
        if not await GoogleOAuthService.patient_portal_signup_enabled():
            raise HTTPException(status_code=403, detail="Patient portal signup via Google is disabled")
        user_id = gen_id("user")
        user = {
            "user_id": user_id,
            "name": name,
            "email": email,
            "role": "patient",
            "clinic_id": None,
            "status": "active",
            "picture": picture,
            "created_at": utcnow(),
        }
        await db.users.insert_one(user)

    # Store session
    expires_at = datetime.now(timezone.utc) + timedelta(days=7)
    await db.user_sessions.insert_one(
        {
            "user_id": user_id,
            "session_token": session_token,
            "expires_at": expires_at.isoformat(),
            "created_at": utcnow(),
        }
    )

    await start_staff_session(session_token, user)
    response.set_cookie(
        key="session_token",
        value=session_token,
        httponly=True,
        secure=True,
        samesite="none",
        path="/",
        max_age=60 * 60 * 24 * 7,
    )
    await log_audit(
        actor_user_id=user_id,
        action="login",
        clinic_id=user.get("clinic_id"),
        description="Google login",
    )
    return {"user": _user_public(user), "session_token": session_token}


@router.post("/activity")
async def activity(user: dict = Depends(get_current_user)):
    """Called for foreground user interaction, never by background polling."""
    return {"ok": True}


@router.get("/me")
async def me(user: dict = Depends(get_current_user)):
    out = _user_public(user)
    if user.get("_impersonated_by"):
        out["impersonated_by"] = user["_impersonated_by"]
        out["impersonation_id"] = user.get("_impersonation_id")
        out["impersonation_expires_at"] = user.get("_impersonation_expires_at")
        super_admin = await db.users.find_one(
            {"user_id": user["_impersonated_by"]}, {"_id": 0, "password_hash": 0}
        )
        if super_admin:
            out["impersonator"] = {
                "user_id": super_admin["user_id"],
                "name": super_admin["name"],
                "email": super_admin["email"],
            }
    if user.get("clinic_id"):
        clinic = await db.clinics.find_one({"clinic_id": user["clinic_id"]}, {"_id": 0})
        out["clinic"] = clinic
        # Attach subscription + access info for frontend gating
        from billing_engine import get_active_subscription, is_clinic_accessible, get_clinic_plan, trial_remaining_days
        sub = await get_active_subscription(user["clinic_id"])
        plan = await get_clinic_plan(user["clinic_id"])
        access = await is_clinic_accessible(user["clinic_id"])
        out["subscription"] = sub
        out["plan"] = plan
        out["clinic_access"] = access
        out["trial_remaining_days"] = trial_remaining_days(sub or {})
    return out


@router.post("/logout")
async def logout(request: Request, response: Response):
    token = request.cookies.get("session_token")
    await end_staff_session(token)
    authorization = request.headers.get("Authorization", "")
    if authorization.startswith("Bearer "):
        await end_staff_session(authorization[7:])
    if token:
        await db.user_sessions.delete_many({"session_token": token})
    response.delete_cookie("session_token", path="/")
    return {"ok": True}
