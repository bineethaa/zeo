"""MediGenie SaaS billing/subscription/feature-gating engine.

Centralised helpers used by every other module before letting a feature run.
This is the *only* layer that should decide whether a clinic can:
- access a paid feature
- call the premium LLM
- continue using the platform after a trial / on suspension

Never call the LLM directly from any route. Always go through `check_ai_eligibility`
first, and record usage with `record_ai_usage` after.
"""
from __future__ import annotations
from datetime import datetime, timezone, timedelta
from typing import Any, Optional
from db import db
from models import gen_id, utcnow

# ---------------- FEATURE CATALOG ----------------
# (feature_key, name, category, has_limit)
FEATURE_CATALOG = [
    # Clinic operations
    ("online_booking", "Public online booking page", "Operations", False),
    ("doctor_management", "Doctor management", "Operations", True),
    ("staff_management", "Staff management", "Operations", True),
    ("patient_management", "Patient management", "Operations", True),
    ("services", "Service catalog", "Operations", False),
    ("appointment_calendar", "Appointment calendar", "Operations", True),
    # Clinical workflow
    ("encounters", "Encounter management", "Clinical", False),
    ("treatment_chains", "Treatment chains", "Clinical", False),
    ("prescriptions", "Prescription module", "Clinical", False),
    ("follow_ups", "Follow-up management", "Clinical", False),
    ("document_upload", "Patient document uploads", "Clinical", True),
    # Finance
    ("billing", "Billing & invoicing", "Finance", False),
    ("payment_records", "Payment records", "Finance", False),
    ("tax_settings", "Tax configuration", "Finance", False),
    ("billing_reports", "Billing reports", "Finance", False),
    # Reporting
    ("reports_basic", "Basic reports", "Reporting", False),
    ("reports_advanced", "Advanced analytics", "Reporting", False),
    ("export_reports", "Export reports", "Reporting", False),
    # AI / assistant
    ("chatbot_basic", "Rule-based MediGenie assistant", "AI", False),
    ("chatbot_premium_llm", "Premium LLM (OpenAI) assistant", "AI", False),
    ("assistant_crud", "Assistant create/edit actions", "AI", False),
    ("assistant_booking", "Book appointments via assistant", "AI", False),
    ("assistant_reports", "Reports via assistant", "AI", False),
    # Integrations
    ("google_calendar_sync", "Google Calendar sync", "Integrations", False),
    ("sms_notifications", "SMS notifications", "Integrations", True),
    ("whatsapp_notifications", "WhatsApp notifications", "Integrations", True),
    ("email_notifications", "Email notifications", "Integrations", True),
    ("api_access", "External API access", "Integrations", False),
    # Administration
    ("role_management", "Role management", "Administration", False),
    ("custom_roles", "Custom role creation", "Administration", False),
    ("audit_logs", "Audit logs", "Administration", False),
    ("multi_location", "Multi-location support", "Administration", False),
    ("custom_branding", "Custom branding", "Administration", False),
    ("priority_support", "Priority support", "Administration", False),
    # Integration overrides (Pro/Enterprise)
    ("clinic_payment_gateway", "Clinic-owned payment gateway", "Integrations", False),
    ("custom_email_provider", "Clinic-owned email provider", "Integrations", False),
    ("custom_sms_provider", "Clinic-owned SMS provider", "Integrations", False),
    ("custom_whatsapp_provider", "Clinic-owned WhatsApp provider", "Integrations", False),
    ("google_sign_in", "Google Sign-In for clinic users", "Integrations", False),
    # Website
    ("clinic_basic_booking_page", "Basic Booking Page", "Website", False),
    ("clinic_advanced_website", "Advanced Website", "Website", False),
    ("clinic_website_theme_customization", "Theme Customization", "Website", False),
    ("clinic_website_custom_sections", "Custom Sections", "Website", False),
    ("clinic_website_gallery", "Gallery", "Website", False),
    ("clinic_website_seo", "SEO Configuration", "Website", False),
    ("clinic_website_custom_pages", "Custom Pages", "Website", False),
    ("clinic_website_doctor_showcase", "Doctor Showcase", "Website", False),
    ("clinic_website_service_showcase", "Service Showcase", "Website", False),
    ("clinic_website_testimonials", "Testimonials", "Website", False),
    ("clinic_website_faq", "FAQ Section", "Website", False),
    ("clinic_website_custom_domain_placeholder", "Custom Domain", "Website", False),
]


def feature_keys() -> list[str]:
    return [k for k, *_ in FEATURE_CATALOG]


def categorised_features() -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for k, name, cat, has_limit in FEATURE_CATALOG:
        out.setdefault(cat, []).append({"key": k, "name": name, "has_limit": has_limit})
    return out


# ---------------- SUBSCRIPTION LOOKUP ----------------
async def get_active_subscription(clinic_id: Optional[str]) -> Optional[dict]:
    """Return the most recent active/trial/suspended subscription for a clinic.

    Excludes only fully-terminated states (cancelled, expired) so the Reactivate
    flow can still locate the most recent record. Callers that specifically need
    *any* subscription (including cancelled) should use `get_latest_subscription`.
    """
    if not clinic_id:
        return None
    sub = await db.clinic_subscriptions.find_one(
        {"clinic_id": clinic_id, "status": {"$nin": ["cancelled", "expired"]}},
        {"_id": 0},
        sort=[("created_at", -1)],
    )
    return sub


async def get_latest_subscription(clinic_id: Optional[str]) -> Optional[dict]:
    """Return the most recent subscription row regardless of status — used by
    Reactivate so a cancelled clinic can be brought back without re-running
    Change Plan."""
    if not clinic_id:
        return None
    return await db.clinic_subscriptions.find_one(
        {"clinic_id": clinic_id}, {"_id": 0}, sort=[("created_at", -1)],
    )


async def get_clinic_plan(clinic_id: Optional[str]) -> Optional[dict]:
    sub = await get_active_subscription(clinic_id)
    if not sub:
        # Fallback: old clinics may still have clinic.plan_id directly
        if not clinic_id:
            return None
        clinic = await db.clinics.find_one({"clinic_id": clinic_id}, {"_id": 0})
        if clinic and clinic.get("plan_id"):
            return await db.plans.find_one({"plan_id": clinic["plan_id"]}, {"_id": 0})
        return None
    return await db.plans.find_one({"plan_id": sub["plan_id"]}, {"_id": 0})


# ---------------- FEATURE GATING ----------------
async def get_effective_features(clinic_id: Optional[str]) -> dict[str, dict]:
    """Return effective feature map for a clinic = plan features ⊕ overrides.

    Each entry: { enabled: bool, limit: int|None }
    """
    plan = await get_clinic_plan(clinic_id)
    features = {k: {"enabled": False, "limit": None} for k in feature_keys()}
    if plan:
        for k, val in (plan.get("features") or {}).items():
            if k in features:
                features[k] = {"enabled": bool(val.get("enabled")), "limit": val.get("limit")}
    # Apply overrides
    if clinic_id:
        async for ov in db.clinic_feature_overrides.find({"clinic_id": clinic_id}, {"_id": 0}):
            k = ov["feature_key"]
            if k in features:
                features[k] = {"enabled": bool(ov.get("enabled")), "limit": ov.get("limit_value")}
    return features


async def clinic_has_feature(clinic_id: Optional[str], feature_key: str) -> bool:
    feats = await get_effective_features(clinic_id)
    return feats.get(feature_key, {}).get("enabled", False)


# ---------------- CLINIC ACCESS GATE ----------------
async def is_clinic_accessible(clinic_id: Optional[str]) -> dict:
    """Return {accessible, status, reason} — used by login / dashboard / public booking."""
    if not clinic_id:
        return {"accessible": True, "status": "platform", "reason": None}
    clinic = await db.clinics.find_one({"clinic_id": clinic_id}, {"_id": 0})
    if not clinic:
        return {"accessible": False, "status": "missing", "reason": "Clinic not found"}
    sub = await get_active_subscription(clinic_id)
    sub_status = (sub or {}).get("status") or clinic.get("status") or "active"
    if sub_status == "disabled":
        return {"accessible": False, "status": "disabled",
                "reason": "This clinic is currently disabled. Please contact MediGenie support."}
    if sub_status == "expired":
        return {"accessible": False, "status": "expired",
                "reason": "Your subscription has expired. Please renew to continue."}
    if sub_status == "cancelled":
        return {"accessible": False, "status": "cancelled",
                "reason": "Your subscription was cancelled. Please contact MediGenie to reactivate."}
    return {"accessible": True, "status": sub_status, "reason": None}


# ---------------- AI ELIGIBILITY ----------------
async def _ai_period_usage(clinic_id: str) -> dict:
    """Compute current period (today and this month) AI usage."""
    now = datetime.now(timezone.utc)
    day_start = now.replace(hour=0, minute=0, second=0, microsecond=0).isoformat()
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0).isoformat()
    daily_tokens = 0
    daily_msgs = 0
    monthly_tokens = 0
    monthly_msgs = 0
    async for u in db.ai_usage_logs.find(
        {"clinic_id": clinic_id, "created_at": {"$gte": month_start}},
        {"_id": 0, "total_tokens": 1, "created_at": 1, "status": 1},
    ):
        if u.get("status") not in ("success", "ok", None):
            continue
        toks = int(u.get("total_tokens") or 0)
        monthly_tokens += toks
        monthly_msgs += 1
        if u.get("created_at", "") >= day_start:
            daily_tokens += toks
            daily_msgs += 1
    return {
        "daily_tokens": daily_tokens,
        "daily_messages": daily_msgs,
        "monthly_tokens": monthly_tokens,
        "monthly_messages": monthly_msgs,
    }


async def check_ai_eligibility(user: dict) -> dict:
    """The single gate before any LLM call.

    Returns:
        {
          allowed: bool,
          llm_allowed: bool,                # premium LLM specifically
          rule_based_allowed: bool,         # basic rule-based assistant
          reason: str | None,
          remaining_monthly_tokens: int|None,
          remaining_monthly_messages: int|None,
        }
    """
    clinic_id = user.get("clinic_id")
    # Super admin (not impersonating) always allowed — platform account
    if user.get("role") == "super_admin" and not user.get("_impersonated_by"):
        return {"allowed": True, "llm_allowed": True, "rule_based_allowed": True,
                "reason": None, "remaining_monthly_tokens": None, "remaining_monthly_messages": None}
    # Patient users currently have no clinic_id but should still get the assistant if
    # any plan-less default is needed. For now allow rule-based only.
    if not clinic_id:
        return {"allowed": True, "llm_allowed": False, "rule_based_allowed": True,
                "reason": "Premium AI is only available within a clinic.", "remaining_monthly_tokens": 0,
                "remaining_monthly_messages": 0}
    # Clinic gate
    access = await is_clinic_accessible(clinic_id)
    if not access["accessible"]:
        return {"allowed": False, "llm_allowed": False, "rule_based_allowed": False,
                "reason": access["reason"], "remaining_monthly_tokens": 0, "remaining_monthly_messages": 0}
    # FIX (iter-3 code review #2): Suspended clinics must NOT continue to incur
    # billable OpenAI calls. They keep dashboard access (so they can pay) but
    # the premium LLM is gated off. Rule-based assistant stays available so the
    # patient/clinic users aren't completely left in the dark.
    sub = await get_active_subscription(clinic_id)
    if sub and sub.get("status") == "suspended":
        feats_basic = (await get_effective_features(clinic_id)).get("chatbot_basic", {}).get("enabled", False)
        return {"allowed": feats_basic, "llm_allowed": False,
                "rule_based_allowed": feats_basic,
                "reason": "Your clinic subscription is suspended. Premium AI is paused — please update billing to restore it.",
                "remaining_monthly_tokens": 0, "remaining_monthly_messages": 0}
    feats = await get_effective_features(clinic_id)
    basic = feats.get("chatbot_basic", {}).get("enabled", False)
    premium = feats.get("chatbot_premium_llm", {}).get("enabled", False)
    # AI settings override
    ai_override = await db.clinic_ai_settings.find_one({"clinic_id": clinic_id}, {"_id": 0})
    if ai_override:
        if ai_override.get("ai_enabled_override") is False:
            basic = False
            premium = False
        elif ai_override.get("ai_enabled_override") is True:
            basic = True
        if ai_override.get("llm_enabled_override") is True:
            premium = True
        elif ai_override.get("llm_enabled_override") is False:
            premium = False
    if not basic and not premium:
        return {"allowed": False, "llm_allowed": False, "rule_based_allowed": False,
                "reason": "MediGenie Assistant is not included in your current plan. Upgrade to unlock it.",
                "remaining_monthly_tokens": 0, "remaining_monthly_messages": 0}
    # Token / message quota
    plan = await get_clinic_plan(clinic_id) or {}
    ai_cfg = plan.get("ai") or {}
    monthly_token_limit = (ai_override or {}).get("monthly_token_limit_override") or ai_cfg.get("monthly_token_limit")
    daily_token_limit = (ai_override or {}).get("daily_token_limit_override") or ai_cfg.get("daily_token_limit")
    monthly_msg_limit = (ai_override or {}).get("monthly_message_limit_override") or ai_cfg.get("monthly_message_limit")
    daily_msg_limit = (ai_override or {}).get("daily_message_limit_override") or ai_cfg.get("daily_message_limit")
    usage = await _ai_period_usage(clinic_id)
    quota_reason = None
    if monthly_token_limit and usage["monthly_tokens"] >= monthly_token_limit:
        premium = False
        quota_reason = f"Monthly AI token limit reached ({monthly_token_limit:,})."
    elif daily_token_limit and usage["daily_tokens"] >= daily_token_limit:
        premium = False
        quota_reason = f"Daily AI token limit reached ({daily_token_limit:,})."
    elif monthly_msg_limit and usage["monthly_messages"] >= monthly_msg_limit:
        premium = False
        quota_reason = f"Monthly AI message limit reached ({monthly_msg_limit})."
    elif daily_msg_limit and usage["daily_messages"] >= daily_msg_limit:
        premium = False
        quota_reason = f"Daily AI message limit reached ({daily_msg_limit})."
    remaining_monthly_tokens = max((monthly_token_limit or 0) - usage["monthly_tokens"], 0) if monthly_token_limit else None
    remaining_monthly_messages = max((monthly_msg_limit or 0) - usage["monthly_messages"], 0) if monthly_msg_limit else None
    return {
        "allowed": basic or premium,
        "llm_allowed": premium,
        "rule_based_allowed": basic,
        "reason": quota_reason,
        "remaining_monthly_tokens": remaining_monthly_tokens,
        "remaining_monthly_messages": remaining_monthly_messages,
    }


# ---------------- AI USAGE LOGGING ----------------
# Approximate cost per 1k tokens, USD (sane defaults — Super Admin can override per plan)
DEFAULT_COST_PER_1K = {"gpt-5.4": 0.005, "gpt-5.2": 0.0015, "gpt-4o-mini": 0.00015}


async def record_ai_usage(*, clinic_id: Optional[str], user_id: str, provider: str,
                           model: str, prompt_tokens: int, completion_tokens: int,
                           request_type: str, status: str = "success",
                           error_message: Optional[str] = None,
                           conversation_id: Optional[str] = None,
                           plan_id: Optional[str] = None) -> dict:
    total = (prompt_tokens or 0) + (completion_tokens or 0)
    cost_per_1k = DEFAULT_COST_PER_1K.get(model, 0.001)
    estimated_cost = round((total / 1000.0) * cost_per_1k, 6)
    doc = {
        "log_id": gen_id("aiusg"),
        "clinic_id": clinic_id,
        "user_id": user_id,
        "plan_id": plan_id,
        "provider": provider,
        "model": model,
        "request_type": request_type,
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "total_tokens": total,
        "estimated_cost": estimated_cost,
        "status": status,
        "error_message": error_message,
        "conversation_id": conversation_id,
        "created_at": utcnow(),
    }
    await db.ai_usage_logs.insert_one(doc.copy())
    return doc


# ---------------- TRIAL STATUS HELPERS ----------------
def trial_remaining_days(sub: dict) -> Optional[int]:
    if not sub or not sub.get("is_trial"):
        return None
    end = sub.get("trial_ends_at")
    if not end:
        return None
    try:
        end_dt = datetime.fromisoformat(end) if isinstance(end, str) else end
        if end_dt.tzinfo is None:
            end_dt = end_dt.replace(tzinfo=timezone.utc)
    except Exception:
        return None
    delta = end_dt - datetime.now(timezone.utc)
    return max(int(delta.total_seconds() // 86400), 0)
