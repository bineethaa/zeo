"""Integration settings CRUD — platform-scope (Super Admin) and clinic-scope."""
from datetime import datetime, timezone
from typing import Optional, Any
from fastapi import APIRouter, HTTPException, Depends, Request
from pydantic import BaseModel
import requests
from db import db
from auth import get_current_user
from permissions import require_permission, has_permission
from models import gen_id, utcnow
from crypto_helper import encrypt, decrypt
from billing_engine import clinic_has_feature
from integration_engine import (
    PROVIDER_CATALOG, provider_spec, serialize_setting,
    log_integration_change, real_test_connection,
    PaymentGatewayManager, EmailService, SmsService, WhatsAppService,
    CalendarSyncService,
)

router = APIRouter(prefix="/api/integrations", tags=["integrations"])


# ---------------- INPUT MODELS ----------------
class SettingInput(BaseModel):
    provider_category: str
    provider_key: str
    display_name: Optional[str] = None
    is_enabled: bool = True
    is_default: bool = False
    mode: str = "test"  # test | live
    credentials: dict = {}  # full set, secrets in here will be encrypted
    public_config: dict = {}
    webhook_verified: Optional[bool] = None
    setup_status: Optional[str] = None


class TestInput(BaseModel):
    setting_id: Optional[str] = None
    # OR allow ad-hoc test with explicit creds
    provider_category: Optional[str] = None
    provider_key: Optional[str] = None
    credentials: Optional[dict] = None


class NotificationTestInput(BaseModel):
    channel: str  # email | sms | whatsapp
    recipient: str
    message: str
    subject: Optional[str] = None


class GoogleCalendarConnectInput(BaseModel):
    doctor_id: str
    access_token: Optional[str] = None
    refresh_token: Optional[str] = None
    calendar_id: str = "primary"
    token_expiry: Optional[str] = None
    authorization_code: Optional[str] = None


# ---------------- HELPERS ----------------
async def _ensure_provider_valid(category: str, provider_key: str):
    spec = provider_spec(category, provider_key)
    if not spec:
        raise HTTPException(400, f"Unknown provider: {category}/{provider_key}")
    return spec


async def _can_manage_clinic_provider(user: dict, clinic_id: str, category: str) -> bool:
    """Pro/Enterprise gate for clinic-side custom Email/SMS/WhatsApp. Stripe/
    Razorpay are gated by `clinic_payment_gateway`. Google by `google_calendar_sync`."""
    feature_key = {
        "email": "custom_email_provider",
        "sms": "custom_sms_provider",
        "whatsapp": "custom_whatsapp_provider",
        "payment": "clinic_payment_gateway",
        "google": "google_calendar_sync",
    }.get(category)
    if not feature_key:
        return False
    return await clinic_has_feature(clinic_id, feature_key)


def _build_doc(payload: SettingInput, *, owner_type: str, clinic_id: Optional[str],
                actor_id: str, setting_id: Optional[str] = None,
                created_at=None) -> dict:
    spec = provider_spec(payload.provider_category, payload.provider_key)
    secret_fields: set[str] = (spec or {}).get("secret_fields", set())
    # Encrypt secret-bearing fields + any public_config; we encrypt the whole
    # credentials dict so we never accidentally write a secret to plaintext storage.
    encrypted = encrypt(payload.credentials) if payload.credentials else None
    return {
        "setting_id": setting_id or gen_id("intg"),
        "owner_type": owner_type,
        "clinic_id": clinic_id,
        "provider_category": payload.provider_category,
        "provider_key": payload.provider_key,
        "display_name": payload.display_name or (spec or {}).get("display_name") or payload.provider_key,
        "is_enabled": payload.is_enabled,
        "is_default": payload.is_default,
        "mode": payload.mode,
        "encrypted_credentials": encrypted,
        "public_config": payload.public_config or {},
        "setup_status": payload.setup_status or "configured",
        "webhook_verified": bool(payload.webhook_verified) if payload.webhook_verified is not None else False,
        "secret_fields": sorted(secret_fields),
        "last_tested_at": None, "last_test_status": None, "last_error": None,
        "created_by": actor_id, "updated_by": actor_id,
        "created_at": created_at or utcnow(),
        "updated_at": utcnow(),
    }


# ---------------- CATALOG ----------------
@router.get("/catalog")
async def list_catalog(user=Depends(get_current_user)):
    """Public to authenticated users — describes the available providers + their
    field shapes so the UI can render forms. No secrets exposed."""
    return {
        "providers": [
            {"category": cat, "provider_key": key, "display_name": name,
              "secret_fields": secrets, "public_fields": public}
            for cat, key, name, secrets, public in PROVIDER_CATALOG
        ],
    }


# ============================================================
# PLATFORM (Super Admin)
# ============================================================
@router.get("/platform")
async def list_platform(user=Depends(require_permission("platform_integrations.view"))):
    rows = await db.integration_settings.find(
        {"owner_type": "platform"}, {"_id": 0},
    ).sort([("provider_category", 1), ("provider_key", 1)]).to_list(200)
    return [serialize_setting(r) for r in rows]


@router.post("/platform")
async def create_platform(payload: SettingInput,
                           user=Depends(require_permission("platform_integrations.create"))):
    await _ensure_provider_valid(payload.provider_category, payload.provider_key)
    existing = await db.integration_settings.find_one({
        "owner_type": "platform",
        "provider_category": payload.provider_category,
        "provider_key": payload.provider_key,
    }, {"_id": 0})
    if existing:
        raise HTTPException(400, "Setting already exists for this provider — use PUT to update.")
    doc = _build_doc(payload, owner_type="platform", clinic_id=None, actor_id=user["user_id"])
    if payload.is_default:
        await db.integration_settings.update_many(
            {"owner_type": "platform", "provider_category": payload.provider_category},
            {"$set": {"is_default": False}},
        )
    await db.integration_settings.insert_one(doc.copy())
    await log_integration_change(
        actor_user_id=user["user_id"], owner_type="platform", clinic_id=None,
        provider_category=payload.provider_category, provider_key=payload.provider_key,
        action="create", description=f"Created platform {payload.provider_key} setting",
        new_values=payload.credentials,
    )
    return serialize_setting(doc)


@router.put("/platform/{setting_id}")
async def update_platform(setting_id: str, payload: SettingInput,
                           user=Depends(require_permission("platform_integrations.edit"))):
    existing = await db.integration_settings.find_one(
        {"setting_id": setting_id, "owner_type": "platform"}, {"_id": 0},
    )
    if not existing:
        raise HTTPException(404, "Setting not found")
    await _ensure_provider_valid(payload.provider_category, payload.provider_key)
    old_creds = decrypt(existing.get("encrypted_credentials")) or {}
    doc = _build_doc(payload, owner_type="platform", clinic_id=None,
                       actor_id=user["user_id"], setting_id=setting_id,
                       created_at=existing.get("created_at"))
    # If the operator left a secret blank we keep the old encrypted value
    if isinstance(old_creds, dict) and old_creds:
        merged = dict(old_creds)
        for k, v in (payload.credentials or {}).items():
            if v not in (None, "", "•••"):  # blank/masked → keep existing
                merged[k] = v
        doc["encrypted_credentials"] = encrypt(merged)
    if payload.is_default:
        await db.integration_settings.update_many(
            {"owner_type": "platform", "provider_category": payload.provider_category,
              "setting_id": {"$ne": setting_id}},
            {"$set": {"is_default": False}},
        )
    await db.integration_settings.replace_one({"setting_id": setting_id}, doc)
    await log_integration_change(
        actor_user_id=user["user_id"], owner_type="platform", clinic_id=None,
        provider_category=payload.provider_category, provider_key=payload.provider_key,
        action="update", description=f"Updated platform {payload.provider_key} setting",
        old_values=old_creds if isinstance(old_creds, dict) else {},
        new_values=payload.credentials,
    )
    return serialize_setting(doc)


@router.delete("/platform/{setting_id}")
async def delete_platform(setting_id: str,
                           user=Depends(require_permission("platform_integrations.delete"))):
    existing = await db.integration_settings.find_one(
        {"setting_id": setting_id, "owner_type": "platform"}, {"_id": 0})
    if not existing:
        raise HTTPException(404, "Setting not found")
    await db.integration_settings.delete_one({"setting_id": setting_id})
    await log_integration_change(
        actor_user_id=user["user_id"], owner_type="platform", clinic_id=None,
        provider_category=existing["provider_category"], provider_key=existing["provider_key"],
        action="delete", description=f"Deleted platform {existing['provider_key']} setting",
    )
    return {"ok": True}


# ============================================================
# CLINIC (Clinic Admin)
# ============================================================
@router.get("/clinic")
async def list_clinic(user=Depends(require_permission("clinic_integrations.view"))):
    clinic_id = user.get("clinic_id")
    if not clinic_id:
        raise HTTPException(400, "No clinic context")
    rows = await db.integration_settings.find(
        {"owner_type": "clinic", "clinic_id": clinic_id}, {"_id": 0},
    ).sort([("provider_category", 1), ("provider_key", 1)]).to_list(200)
    # Also return plan-feature gates so UI can render lock states
    gates = {
        "clinic_payment_gateway": await clinic_has_feature(clinic_id, "clinic_payment_gateway"),
        "custom_email_provider": await clinic_has_feature(clinic_id, "custom_email_provider"),
        "custom_sms_provider": await clinic_has_feature(clinic_id, "custom_sms_provider"),
        "custom_whatsapp_provider": await clinic_has_feature(clinic_id, "custom_whatsapp_provider"),
        "google_calendar_sync": await clinic_has_feature(clinic_id, "google_calendar_sync"),
    }
    return {"settings": [serialize_setting(r) for r in rows], "feature_gates": gates}


@router.post("/clinic")
async def create_clinic(payload: SettingInput,
                         user=Depends(require_permission("clinic_integrations.create"))):
    clinic_id = user.get("clinic_id")
    if not clinic_id:
        raise HTTPException(400, "No clinic context")
    await _ensure_provider_valid(payload.provider_category, payload.provider_key)
    if not await _can_manage_clinic_provider(user, clinic_id, payload.provider_category):
        raise HTTPException(
            403,
            f"Your current plan does not include the '{payload.provider_category}' integration. Please upgrade to enable it.",
        )
    existing = await db.integration_settings.find_one({
        "owner_type": "clinic", "clinic_id": clinic_id,
        "provider_category": payload.provider_category, "provider_key": payload.provider_key,
    }, {"_id": 0})
    if existing:
        raise HTTPException(400, "Setting already exists — use PUT to update.")
    doc = _build_doc(payload, owner_type="clinic", clinic_id=clinic_id, actor_id=user["user_id"])
    if payload.is_default:
        await db.integration_settings.update_many(
            {"owner_type": "clinic", "clinic_id": clinic_id, "provider_category": payload.provider_category},
            {"$set": {"is_default": False}},
        )
    await db.integration_settings.insert_one(doc.copy())
    await log_integration_change(
        actor_user_id=user["user_id"], owner_type="clinic", clinic_id=clinic_id,
        provider_category=payload.provider_category, provider_key=payload.provider_key,
        action="create", description=f"Created clinic {payload.provider_key} setting",
        new_values=payload.credentials,
    )
    return serialize_setting(doc)


@router.put("/clinic/{setting_id}")
async def update_clinic(setting_id: str, payload: SettingInput,
                         user=Depends(require_permission("clinic_integrations.edit"))):
    clinic_id = user.get("clinic_id")
    existing = await db.integration_settings.find_one(
        {"setting_id": setting_id, "owner_type": "clinic", "clinic_id": clinic_id}, {"_id": 0},
    )
    if not existing:
        raise HTTPException(404, "Setting not found")
    if not await _can_manage_clinic_provider(user, clinic_id, payload.provider_category):
        raise HTTPException(403, "Plan does not include this integration.")
    old_creds = decrypt(existing.get("encrypted_credentials")) or {}
    doc = _build_doc(payload, owner_type="clinic", clinic_id=clinic_id,
                       actor_id=user["user_id"], setting_id=setting_id,
                       created_at=existing.get("created_at"))
    if isinstance(old_creds, dict) and old_creds:
        merged = dict(old_creds)
        for k, v in (payload.credentials or {}).items():
            if v not in (None, "", "•••"):
                merged[k] = v
        doc["encrypted_credentials"] = encrypt(merged)
    if payload.is_default:
        await db.integration_settings.update_many(
            {"owner_type": "clinic", "clinic_id": clinic_id,
              "provider_category": payload.provider_category,
              "setting_id": {"$ne": setting_id}},
            {"$set": {"is_default": False}},
        )
    await db.integration_settings.replace_one({"setting_id": setting_id}, doc)
    await log_integration_change(
        actor_user_id=user["user_id"], owner_type="clinic", clinic_id=clinic_id,
        provider_category=payload.provider_category, provider_key=payload.provider_key,
        action="update", description=f"Updated clinic {payload.provider_key} setting",
        old_values=old_creds if isinstance(old_creds, dict) else {},
        new_values=payload.credentials,
    )
    return serialize_setting(doc)


@router.delete("/clinic/{setting_id}")
async def delete_clinic(setting_id: str,
                         user=Depends(require_permission("clinic_integrations.delete"))):
    clinic_id = user.get("clinic_id")
    existing = await db.integration_settings.find_one(
        {"setting_id": setting_id, "owner_type": "clinic", "clinic_id": clinic_id}, {"_id": 0})
    if not existing:
        raise HTTPException(404, "Setting not found")
    await db.integration_settings.delete_one({"setting_id": setting_id})
    await log_integration_change(
        actor_user_id=user["user_id"], owner_type="clinic", clinic_id=clinic_id,
        provider_category=existing["provider_category"], provider_key=existing["provider_key"],
        action="delete", description=f"Deleted clinic {existing['provider_key']} setting",
    )
    return {"ok": True}


# ============================================================
# TEST CONNECTION (stub for iter-4)
# ============================================================
@router.post("/test")
async def test_connection(payload: TestInput, user=Depends(get_current_user)):
    # Permission: any integration view perm is enough
    if not (await has_permission(user, "platform_integrations.test") or
            await has_permission(user, "clinic_integrations.test")):
        raise HTTPException(403, "Permission denied")
    if payload.setting_id:
        doc = await db.integration_settings.find_one(
            {"setting_id": payload.setting_id}, {"_id": 0})
        if not doc:
            raise HTTPException(404, "Setting not found")
        # Tenant check: platform settings require platform_integrations.test permission
        if doc["owner_type"] == "platform":
            if not await has_permission(user, "platform_integrations.test"):
                raise HTTPException(403, "Platform integration test requires platform_integrations.test permission")
        # Tenant check for clinic-scope
        if doc["owner_type"] == "clinic" and doc["clinic_id"] != user.get("clinic_id"):
            if user.get("role") != "super_admin":
                raise HTTPException(403, "Cross-tenant access denied")
        creds = decrypt(doc.get("encrypted_credentials")) or {}
        category, provider_key = doc["provider_category"], doc["provider_key"]
        result = await real_test_connection(category, provider_key, creds if isinstance(creds, dict) else {})
        setup_status = "test_successful" if result.get("status") == "success" else "test_failed"
        await db.integration_settings.update_one(
            {"setting_id": doc["setting_id"]},
            {"$set": {
                "last_tested_at": utcnow(),
                "last_test_status": result["status"],
                "last_error": result["message"] if result["status"] != "success" else None,
                "setup_status": setup_status,
            }},
        )
        await log_integration_change(
            actor_user_id=user["user_id"], owner_type=doc["owner_type"],
            clinic_id=doc.get("clinic_id"), provider_category=category,
            provider_key=provider_key, action="test_connection",
            description=f"Test → {result['status']}",
        )
        return result
    # Ad-hoc test (used before first save)
    if not payload.provider_category or not payload.provider_key:
        raise HTTPException(400, "Either setting_id or provider_category+provider_key required")
    return await real_test_connection(payload.provider_category, payload.provider_key, payload.credentials or {})


# ============================================================
# WEBHOOK URL DISCOVERY (for the UI to show)
# ============================================================
@router.get("/webhook-urls")
async def webhook_urls(request: Request, user=Depends(get_current_user)):
    """Returns the webhook URLs the operator must paste into provider dashboards.
    Base URL is read from the `webhook_base_url` platform setting (otherwise
    falls back to env BACKEND_PUBLIC_URL, otherwise the request's own host)."""
    import os
    base = None
    plat = await db.integration_settings.find_one(
        {"owner_type": "platform", "provider_category": "system",
          "provider_key": "webhook_base"}, {"_id": 0})
    if plat:
        base = (plat.get("public_config") or {}).get("base_url")
    if not base:
        base = os.environ.get("BACKEND_PUBLIC_URL")
    if not base:
        base = str(request.base_url).rstrip("/")
    base = base.rstrip("/")
    clinic_id = user.get("clinic_id")
    out = {
        "base_url": base,
        "platform": {
            "stripe": f"{base}/api/webhooks/stripe/platform",
            "razorpay": f"{base}/api/webhooks/razorpay/platform",
        },
        "communications": {
            "twilio_status": f"{base}/api/webhooks/twilio/status",
        },
        "google": {
            "calendar": f"{base}/api/webhooks/google/calendar",
        },
    }
    if clinic_id:
        out["clinic"] = {
            "stripe": f"{base}/api/webhooks/stripe/clinic/{clinic_id}",
            "razorpay": f"{base}/api/webhooks/razorpay/clinic/{clinic_id}",
        }
    return out


# ============================================================
# WEBHOOK BASE URL — super admin override
# ============================================================
class WebhookBaseInput(BaseModel):
    base_url: str


@router.post("/webhook-base-url")
async def set_webhook_base_url(payload: WebhookBaseInput,
                                user=Depends(require_permission("platform_integrations.edit"))):
    base = payload.base_url.strip().rstrip("/")
    if not base.startswith("http://") and not base.startswith("https://"):
        raise HTTPException(400, "Base URL must start with http:// or https://")
    existing = await db.integration_settings.find_one(
        {"owner_type": "platform", "provider_category": "system",
          "provider_key": "webhook_base"}, {"_id": 0})
    doc = {
        "setting_id": (existing or {}).get("setting_id") or gen_id("intg"),
        "owner_type": "platform", "clinic_id": None,
        "provider_category": "system", "provider_key": "webhook_base",
        "display_name": "Webhook Base URL",
        "is_enabled": True, "is_default": True, "mode": "live",
        "encrypted_credentials": None,
        "public_config": {"base_url": base},
        "secret_fields": [],
        "last_tested_at": None, "last_test_status": None, "last_error": None,
        "updated_by": user["user_id"], "updated_at": utcnow(),
        "created_at": (existing or {}).get("created_at", utcnow()),
        "created_by": (existing or {}).get("created_by") or user["user_id"],
    }
    if existing:
        await db.integration_settings.replace_one({"setting_id": doc["setting_id"]}, doc)
    else:
        await db.integration_settings.insert_one(doc.copy())
    await log_integration_change(
        actor_user_id=user["user_id"], owner_type="platform", clinic_id=None,
        provider_category="system", provider_key="webhook_base",
        action="update", description=f"Webhook base URL → {base}",
    )
    return {"ok": True, "base_url": base}


# ============================================================
# AUDIT TRAIL
# ============================================================
@router.get("/audit-log")
async def list_audit(user=Depends(get_current_user), limit: int = 100):
    """Platform audit log requires platform_integrations.view; clinic users see
    only their own clinic's entries."""
    if user.get("role") == "super_admin" and not user.get("_impersonated_by"):
        flt: dict[str, Any] = {}
    else:
        if not user.get("clinic_id"):
            return []
        flt = {"clinic_id": user["clinic_id"]}
    rows = await db.integration_audit_logs.find(
        flt, {"_id": 0}).sort("created_at", -1).limit(min(limit, 500)).to_list(500)
    return rows


@router.post("/notifications/test-send")
async def test_send_notification(payload: NotificationTestInput, user=Depends(get_current_user)):
    if not (await has_permission(user, "platform_integrations.test") or await has_permission(user, "clinic_integrations.test")):
        raise HTTPException(403, "Permission denied")

    clinic_id = user.get("clinic_id")
    if payload.channel == "email":
        result = await EmailService.send(
            clinic_id=clinic_id,
            recipient=payload.recipient,
            subject=payload.subject or "MediGenie test message",
            body=payload.message,
            template_key="integration_test",
            user_id=user.get("user_id"),
        )
    elif payload.channel == "sms":
        result = await SmsService.send(
            clinic_id=clinic_id,
            recipient=payload.recipient,
            message=payload.message,
            template_key="integration_test",
            user_id=user.get("user_id"),
        )
    elif payload.channel == "whatsapp":
        result = await WhatsAppService.send(
            clinic_id=clinic_id,
            recipient=payload.recipient,
            message=payload.message,
            template_key="integration_test",
            user_id=user.get("user_id"),
        )
    else:
        raise HTTPException(400, "Unsupported channel")

    await log_integration_change(
        actor_user_id=user["user_id"],
        owner_type="clinic" if clinic_id else "platform",
        clinic_id=clinic_id,
        provider_category=payload.channel,
        provider_key=f"test_send_{payload.channel}",
        action="test_send",
        description=f"Notification test send via {payload.channel}: {result.get('status')}",
    )
    return result


@router.get("/google/calendar/status/{doctor_id}")
async def google_calendar_status(doctor_id: str, user=Depends(get_current_user)):
    clinic_id = user.get("clinic_id")
    if not clinic_id:
        raise HTTPException(400, "No clinic context")
    if not (await has_permission(user, "clinic_integrations.view") or await has_permission(user, "doctors.view")):
        raise HTTPException(403, "Permission denied")
    conn = await db.doctor_calendar_connections.find_one(
        {"doctor_id": doctor_id, "clinic_id": clinic_id},
        {"_id": 0, "connection_id": 1, "calendar_id": 1, "status": 1, "sync_enabled": 1, "updated_at": 1},
    )
    return {"connected": bool(conn and conn.get("status") == "active"), "connection": conn}


@router.get("/google/calendar/sync-jobs/{doctor_id}")
async def google_calendar_sync_jobs(doctor_id: str, user=Depends(get_current_user)):
    """Recent calendar sync job history for a doctor's appointments — lets
    clinic staff see whether syncs are going through or stuck retrying."""
    clinic_id = user.get("clinic_id")
    if not clinic_id:
        raise HTTPException(400, "No clinic context")
    if not (await has_permission(user, "clinic_integrations.view") or await has_permission(user, "doctors.view")):
        raise HTTPException(403, "Permission denied")
    appt_ids = await db.appointments.find(
        {"clinic_id": clinic_id, "doctor_id": doctor_id}, {"_id": 0, "appointment_id": 1}
    ).sort("created_at", -1).limit(200).to_list(200)
    ids = [a["appointment_id"] for a in appt_ids]
    jobs = await db.calendar_sync_jobs.find(
        {"appointment_id": {"$in": ids}}, {"_id": 0}
    ).sort("created_at", -1).limit(30).to_list(30)
    return jobs


@router.post("/google/calendar/connect")
async def google_calendar_connect(payload: GoogleCalendarConnectInput,
                                  user=Depends(require_permission("clinic_integrations.edit", "doctors.edit"))):
    clinic_id = user.get("clinic_id")
    if not clinic_id:
        raise HTTPException(400, "No clinic context")

    access_token = payload.access_token
    refresh_token = payload.refresh_token
    token_expiry = payload.token_expiry

    if payload.authorization_code:
        setting = await db.integration_settings.find_one(
            {
                "owner_type": "clinic",
                "clinic_id": clinic_id,
                "provider_category": "google",
                "provider_key": "google_oauth",
                "is_enabled": True,
            },
            {"_id": 0},
        )
        if not setting:
            setting = await db.integration_settings.find_one(
                {
                    "owner_type": "platform",
                    "provider_category": "google",
                    "provider_key": "google_oauth",
                    "is_enabled": True,
                },
                {"_id": 0},
            )
        if not setting:
            raise HTTPException(400, "Google OAuth integration is not configured")
        creds = decrypt(setting.get("encrypted_credentials")) or {}
        client_id = creds.get("client_id")
        client_secret = creds.get("client_secret")
        redirect_uri = creds.get("redirect_uri")
        if not client_id or not client_secret or not redirect_uri:
            raise HTTPException(400, "Google OAuth client config incomplete")

        tok = requests.post(
            "https://oauth2.googleapis.com/token",
            data={
                "code": payload.authorization_code,
                "client_id": client_id,
                "client_secret": client_secret,
                "redirect_uri": redirect_uri,
                "grant_type": "authorization_code",
            },
            timeout=20,
        )
        if tok.status_code >= 400:
            raise HTTPException(400, f"Google token exchange failed ({tok.status_code})")
        td = tok.json()
        access_token = td.get("access_token")
        refresh_token = td.get("refresh_token")
        token_expiry = td.get("expires_in")

    if not access_token:
        raise HTTPException(400, "access_token or authorization_code required")

    result = await CalendarSyncService.connect_doctor(
        doctor_id=payload.doctor_id,
        clinic_id=clinic_id,
        access_token=access_token,
        refresh_token=refresh_token,
        calendar_id=payload.calendar_id,
        token_expiry=str(token_expiry) if token_expiry is not None else None,
    )
    await log_integration_change(
        actor_user_id=user["user_id"],
        owner_type="clinic",
        clinic_id=clinic_id,
        provider_category="google",
        provider_key="google_oauth",
        action="calendar_connect",
        description=f"Connected doctor calendar {payload.doctor_id}",
    )
    return result


@router.post("/google/calendar/disconnect/{doctor_id}")
async def google_calendar_disconnect(doctor_id: str,
                                     user=Depends(require_permission("clinic_integrations.edit", "doctors.edit"))):
    clinic_id = user.get("clinic_id")
    if not clinic_id:
        raise HTTPException(400, "No clinic context")
    result = await CalendarSyncService.disconnect_doctor(doctor_id=doctor_id, clinic_id=clinic_id)
    await log_integration_change(
        actor_user_id=user["user_id"],
        owner_type="clinic",
        clinic_id=clinic_id,
        provider_category="google",
        provider_key="google_oauth",
        action="calendar_disconnect",
        description=f"Disconnected doctor calendar {doctor_id}",
    )
    return result
