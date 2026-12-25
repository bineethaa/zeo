"""Seed default pricing plans + migrate existing clinics to a "Legacy" plan.

Idempotent — safe to re-run. Designed to NOT break any existing clinic.
"""
import asyncio
from datetime import datetime, timezone, timedelta
from db import db
from models import gen_id, utcnow
from billing_engine import feature_keys

# ---- Default plan definitions ----
def _enabled(*keys):
    """Return a features map where the given keys are enabled."""
    base = {k: {"enabled": False, "limit": None} for k in feature_keys()}
    for k in keys:
        base[k] = {"enabled": True, "limit": None}
    return base


def _with_limit(features: dict, key: str, limit: int) -> dict:
    if key in features:
        features[key] = {"enabled": True, "limit": limit}
    return features


PLAN_DEFINITIONS = [
    {
        "slug": "starter",
        "name": "Starter",
        "short_description": "Get your clinic online in minutes — free for 7 days.",
        "description": "Perfect for a single doctor practice trying MediGenie. Includes online booking, basic patient management and 1 doctor.",
        "monthly_price": 0,
        "yearly_price": 0,
        "currency": "INR",
        "billing_cycle_options": ["monthly"],
        "trial_enabled": True,
        "trial_days": 7,
        "trial_expiry_action": "suspend",
        "visibility": "public",
        "is_recommended": False,
        "display_order": 10,
        "status": "active",
        "features": _with_limit(
            _enabled("online_booking", "doctor_management", "patient_management", "services",
                    "appointment_calendar", "billing", "payment_records"),
            "doctor_management", 1,
        ),
        "ai": {"monthly_token_limit": 0, "daily_token_limit": 0,
               "monthly_message_limit": 0, "daily_message_limit": 0,
               "hard_stop_enabled": True,
               "allowed_roles": ["clinic_admin"], "overage_allowed": False,
               "overage_price_per_1k_tokens": None},
        "limits": {"branches": 1, "doctors": 1, "patients": 200, "appointments_per_month": 200},
        "support_level": "Community",
    },
    {
        "slug": "growth",
        "name": "Growth",
        "short_description": "Run a busy multi-doctor clinic with smart workflows.",
        "description": "Includes everything in Starter plus encounters, prescriptions, follow-ups, reports and the rule-based MediGenie assistant.",
        "monthly_price": 2999,
        "yearly_price": 29990,
        "currency": "INR",
        "billing_cycle_options": ["monthly", "yearly"],
        "trial_enabled": True,
        "trial_days": 14,
        "trial_expiry_action": "suspend",
        "visibility": "public",
        "is_recommended": True,
        "display_order": 20,
        "status": "active",
        "features": _with_limit(
            _enabled(
                "online_booking", "doctor_management", "staff_management", "patient_management",
                "services", "appointment_calendar", "encounters", "treatment_chains",
                "prescriptions", "follow_ups", "document_upload",
                "billing", "payment_records", "tax_settings", "billing_reports",
                "reports_basic", "export_reports",
                "chatbot_basic", "assistant_booking",
                "role_management", "audit_logs",
            ),
            "doctor_management", 10,
        ),
        "ai": {"monthly_token_limit": 0, "daily_token_limit": 0,
               "monthly_message_limit": 500, "daily_message_limit": 50,
               "hard_stop_enabled": True,
               "allowed_roles": ["clinic_admin", "doctor", "receptionist"],
               "overage_allowed": False, "overage_price_per_1k_tokens": None},
        "limits": {"branches": 1, "doctors": 10, "patients": 2000, "appointments_per_month": 2000},
        "support_level": "Email",
    },
    {
        "slug": "pro",
        "name": "Pro",
        "short_description": "Premium AI assistant + advanced analytics + integrations.",
        "description": "For growing clinics that want the full MediGenie premium experience including the OpenAI-powered assistant.",
        "monthly_price": 7999,
        "yearly_price": 79990,
        "currency": "INR",
        "billing_cycle_options": ["monthly", "yearly"],
        "trial_enabled": True,
        "trial_days": 14,
        "trial_expiry_action": "suspend",
        "visibility": "public",
        "is_recommended": False,
        "display_order": 30,
        "status": "active",
        "features": _with_limit(
            _enabled(
                "online_booking", "doctor_management", "staff_management", "patient_management",
                "services", "appointment_calendar", "encounters", "treatment_chains",
                "prescriptions", "follow_ups", "document_upload",
                "billing", "payment_records", "tax_settings", "billing_reports",
                "reports_basic", "reports_advanced", "export_reports",
                "chatbot_basic", "chatbot_premium_llm", "assistant_crud", "assistant_booking", "assistant_reports",
                "google_calendar_sync", "sms_notifications", "email_notifications", "whatsapp_notifications",
                "role_management", "custom_roles", "audit_logs", "custom_branding",
                "clinic_payment_gateway", "custom_email_provider", "custom_sms_provider",
                "custom_whatsapp_provider", "google_sign_in",
            ),
            "doctor_management", 30,
        ),
        "ai": {"monthly_token_limit": 500000, "daily_token_limit": 50000,
               "monthly_message_limit": 5000, "daily_message_limit": 500,
               "hard_stop_enabled": True,
               "allowed_roles": ["clinic_admin", "doctor", "receptionist"],
               "overage_allowed": False, "overage_price_per_1k_tokens": None},
        "limits": {"branches": 5, "doctors": 30, "patients": 10000, "appointments_per_month": 10000},
        "support_level": "Priority",
    },
    {
        "slug": "enterprise",
        "name": "Enterprise",
        "short_description": "Unlimited scale, multi-location and a dedicated success manager.",
        "description": "Custom contract — talk to MediGenie. Includes everything in Pro plus multi-location, API access and custom branding.",
        "monthly_price": 24999,
        "yearly_price": 249990,
        "currency": "INR",
        "billing_cycle_options": ["monthly", "yearly", "custom"],
        "trial_enabled": False,
        "trial_days": 0,
        "trial_expiry_action": "suspend",
        "visibility": "private",  # private — assigned manually
        "is_recommended": False,
        "display_order": 40,
        "status": "active",
        "features": _enabled(*feature_keys()),
        "ai": {"monthly_token_limit": None, "daily_token_limit": None,
               "monthly_message_limit": None, "daily_message_limit": None,
               "hard_stop_enabled": False,
               "allowed_roles": ["clinic_admin", "doctor", "receptionist", "nurse", "billing_staff", "lab_staff"],
               "overage_allowed": True, "overage_price_per_1k_tokens": None},
        "limits": {"branches": None, "doctors": None, "patients": None, "appointments_per_month": None},
        "support_level": "Dedicated",
    },
    {
        "slug": "legacy",
        "name": "Legacy (Internal)",
        "short_description": "Internal grandfathered plan — assigned to clinics that existed before pricing v2.",
        "description": "All features unlocked, no trial. Used so the migration to the new pricing model doesn't break any existing clinic.",
        "monthly_price": 0,
        "yearly_price": 0,
        "currency": "INR",
        "billing_cycle_options": ["monthly"],
        "trial_enabled": False,
        "trial_days": 0,
        "trial_expiry_action": "keep_active_pending_payment",
        "visibility": "private",
        "is_recommended": False,
        "display_order": 999,
        "status": "active",
        "features": _enabled(*feature_keys()),
        "ai": {"monthly_token_limit": 200000, "daily_token_limit": 20000,
               "monthly_message_limit": 2000, "daily_message_limit": 200,
               "hard_stop_enabled": True,
               "allowed_roles": ["clinic_admin", "doctor", "receptionist"],
               "overage_allowed": False, "overage_price_per_1k_tokens": None},
        "limits": {"branches": None, "doctors": None, "patients": None, "appointments_per_month": None},
        "support_level": "Legacy",
    },
]


async def seed_default_plans():
    # Clean up legacy (pre-v2) plans that were created with no `slug`. Their
    # clinic.plan_id references will get re-pointed below in the migration step.
    legacy_dupes = await db.plans.find({"slug": {"$exists": False}}, {"_id": 0}).to_list(50)
    if legacy_dupes:
        for d in legacy_dupes:
            # Try to find the modern equivalent by name (case-insensitive)
            modern = await db.plans.find_one(
                {"slug": {"$exists": True}, "name": {"$regex": f"^{d['name']}$", "$options": "i"}},
                {"_id": 0},
            )
            if modern:
                # Re-point all clinic references and subscriptions to the modern plan
                await db.clinics.update_many({"plan_id": d["plan_id"]}, {"$set": {"plan_id": modern["plan_id"]}})
                await db.clinic_subscriptions.update_many({"plan_id": d["plan_id"]}, {"$set": {"plan_id": modern["plan_id"]}})
        await db.plans.delete_many({"slug": {"$exists": False}})
        print(f"Cleaned up {len(legacy_dupes)} pre-v2 plan(s) with no slug.")
    for definition in PLAN_DEFINITIONS:
        existing = await db.plans.find_one({"slug": definition["slug"]}, {"_id": 0})
        doc = dict(definition)
        doc["plan_id"] = (existing or {}).get("plan_id") or gen_id("plan")
        doc["price"] = doc["monthly_price"]  # legacy mirror
        doc["features_list"] = [k for k, v in doc["features"].items() if v.get("enabled")][:12]
        doc["billing_cycle"] = doc["billing_cycle_options"][0] if doc.get("billing_cycle_options") else "monthly"
        doc["created_by"] = "system"
        doc["updated_by"] = "system"
        doc["updated_at"] = utcnow()
        if not existing:
            doc["created_at"] = utcnow()
            await db.plans.insert_one(doc.copy())
            print(f"Seeded plan: {definition['name']}")
        else:
            doc["created_at"] = existing.get("created_at", utcnow())
            await db.plans.replace_one({"slug": definition["slug"]}, doc)
            print(f"Refreshed plan: {definition['name']}")


async def migrate_existing_clinics_to_legacy():
    """Ensure every existing clinic has a subscription row. Existing clinics without
    one are placed on the 'Legacy' plan (everything unlocked) so nothing breaks."""
    legacy = await db.plans.find_one({"slug": "legacy"}, {"_id": 0})
    if not legacy:
        return
    migrated = 0
    async for c in db.clinics.find({}, {"_id": 0}):
        existing_sub = await db.clinic_subscriptions.find_one(
            {"clinic_id": c["clinic_id"]}, {"_id": 0},
        )
        if existing_sub:
            continue
        await db.clinic_subscriptions.insert_one({
            "subscription_id": gen_id("sub"),
            "clinic_id": c["clinic_id"],
            "plan_id": legacy["plan_id"],
            "status": "active",
            "is_trial": False,
            "trial_started_at": None,
            "trial_ends_at": None,
            "trial_status": None,
            "started_at": c.get("created_at") or utcnow(),
            "current_period_start": utcnow(),
            "current_period_end": (datetime.now(timezone.utc) + timedelta(days=3650)).isoformat(),
            "cancelled_at": None,
            "suspended_at": None,
            "disabled_at": None,
            "reactivated_at": None,
            "payment_status": "active",
            "amount": 0,
            "currency": legacy["currency"],
            "billing_cycle": legacy.get("billing_cycle", "monthly"),
            "notes": "Auto-migrated from pre-v2 schema.",
            "created_at": utcnow(),
            "updated_at": utcnow(),
        })
        migrated += 1
    if migrated:
        print(f"Auto-migrated {migrated} clinic(s) to the Legacy plan.")


async def run():
    await seed_default_plans()
    await migrate_existing_clinics_to_legacy()
    print("Plan seed complete.")


if __name__ == "__main__":
    asyncio.run(run())
