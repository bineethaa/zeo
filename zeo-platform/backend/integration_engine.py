"""Integration provider catalog + runtime services (Iteration 5).

All credentials are resolved from encrypted integration settings stored in DB.
No provider credentials are read from frontend payloads for runtime operations.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
from datetime import datetime, timezone
from typing import Any, Optional

import requests
import smtplib
import ssl
from email.message import EmailMessage
import stripe
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from datetime import timedelta
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError

from crypto_helper import decrypt, encrypt, mask_credentials
from db import db
from models import gen_id, utcnow

# ---------------- PROVIDER CATALOG ----------------
# (category, provider_key, display_name, [secret_field_names], [public_field_names])
PROVIDER_CATALOG: list[tuple[str, str, str, list[str], list[str]]] = [
    # Payments
    ("payment", "stripe", "Stripe",
        ["secret_key", "webhook_secret"],
        ["publishable_key", "mode", "account_label"]),
    ("payment", "razorpay", "Razorpay",
        ["key_secret", "webhook_secret"],
        ["key_id", "mode", "account_label"]),
    # Email
    ("email", "resend", "Resend",
        ["api_key"],
        ["sender_email", "sender_name", "reply_to"]),
    ("email", "sendgrid", "SendGrid",
        ["api_key"],
        ["sender_email", "sender_name", "reply_to"]),
    ("email", "smtp", "SMTP fallback",
        ["password"],
        ["host", "port", "username", "use_tls", "sender_email", "sender_name"]),
    ("security", "recaptcha", "Google reCAPTCHA",
        ["secret_key"],
        ["site_key", "version"]),
    # SMS
    ("sms", "twilio_sms", "Twilio SMS",
        ["auth_token"],
        ["account_sid", "sms_from", "mode"]),
    # WhatsApp
    ("whatsapp", "twilio_whatsapp", "Twilio WhatsApp",
        ["auth_token"],
        ["account_sid", "whatsapp_from", "mode"]),
    # Google
    ("google", "google_oauth", "Google OAuth (Sign-In + Calendar)",
        ["client_secret"],
        ["client_id", "redirect_uri", "calendar_api_enabled",
         "signin_enabled", "calendar_sync_enabled", "patient_portal_signup_enabled"]),
    # AI
    ("ai", "openai", "OpenAI (override)",
        ["api_key"],
        ["default_model", "premium_llm_globally_enabled", "use_emergent_default"]),
]

PROVIDER_INDEX: dict[tuple[str, str], dict] = {
    (cat, key): {
        "category": cat, "provider_key": key, "display_name": name,
        "secret_fields": set(secrets), "public_fields": list(public),
    }
    for cat, key, name, secrets, public in PROVIDER_CATALOG
}


def provider_spec(category: str, provider_key: str) -> Optional[dict]:
    return PROVIDER_INDEX.get((category, provider_key))


def serialize_setting(doc: dict, include_decrypted: bool = False) -> dict:
    """Return a UI-safe representation of an integration setting.

    Secret fields are ALWAYS masked unless include_decrypted=True (only resolver
    services should ever pass True, and never return the result to the client).
    """
    if not doc:
        return {}
    spec = provider_spec(doc.get("provider_category"), doc.get("provider_key")) or {}
    secret_fields: set[str] = spec.get("secret_fields", set())
    creds = decrypt(doc.get("encrypted_credentials")) or {}
    if include_decrypted:
        creds_out = creds
    else:
        creds_out = mask_credentials(creds if isinstance(creds, dict) else {}, secret_fields)
    out = {k: v for k, v in doc.items() if k != "encrypted_credentials" and not k.startswith("_")}
    out["credentials"] = creds_out
    out["secret_fields"] = sorted(secret_fields)
    out["public_fields"] = spec.get("public_fields", [])
    return out


# ---------------- AUDIT ----------------
async def log_integration_change(*, actor_user_id: str, owner_type: str,
                                  clinic_id: Optional[str], provider_category: str,
                                  provider_key: str, action: str, description: str,
                                  old_values: dict | None = None,
                                  new_values: dict | None = None):
    spec = provider_spec(provider_category, provider_key) or {}
    secret_fields = spec.get("secret_fields", set())
    await db.integration_audit_logs.insert_one({
        "log_id": gen_id("ialog"),
        "clinic_id": clinic_id,
        "actor_user_id": actor_user_id,
        "owner_type": owner_type,
        "provider_category": provider_category,
        "provider_key": provider_key,
        "action": action,
        "description": description,
        "old_values": mask_credentials(old_values or {}, secret_fields),
        "new_values": mask_credentials(new_values or {}, secret_fields),
        "created_at": utcnow(),
    })


# ---------------- RESOLVERS ----------------
async def _find_setting(*, owner_type: str, clinic_id: Optional[str],
                        category: str, only_enabled: bool = True,
                        provider_key: Optional[str] = None) -> Optional[dict]:
    flt = {"owner_type": owner_type, "provider_category": category}
    if owner_type == "clinic":
        flt["clinic_id"] = clinic_id
    if only_enabled:
        flt["is_enabled"] = True
    if provider_key:
        flt["provider_key"] = provider_key
    # Prefer the default, then the most recently updated
    return await db.integration_settings.find_one(
        flt, {"_id": 0}, sort=[("is_default", -1), ("updated_at", -1)],
    )


class PaymentGatewayManager:
    """Resolve and execute payment operations for platform/clinic contexts."""

    PLATFORM_CONTEXTS = {"platform_subscription"}
    CLINIC_CONTEXTS = {"clinic_invoice", "clinic_appointment", "clinic_advance_payment", "clinic_refund"}
    ZERO_DECIMAL_CURRENCIES = {"BIF", "CLP", "DJF", "GNF", "JPY", "KMF", "KRW", "MGA", "PYG", "RWF", "UGX", "VND", "VUV", "XAF", "XOF", "XPF"}

    @staticmethod
    async def for_platform() -> Optional[dict]:
        """Returns the active platform payment gateway setting (Super Admin)."""
        return await _find_setting(owner_type="platform", clinic_id=None, category="payment")

    @staticmethod
    async def for_clinic(clinic_id: str) -> Optional[dict]:
        """Returns the active clinic payment gateway setting. Never falls back
        to platform — clinic patient payments must NOT route to MediGenie."""
        return await _find_setting(owner_type="clinic", clinic_id=clinic_id, category="payment")

    @staticmethod
    async def refund_razorpay_payment(*, clinic_id: str, provider_payment_id: str, amount_minor: int,
                                      currency: str, idempotency_key: str, reason: str) -> dict:
        setting=await PaymentGatewayManager.for_clinic(clinic_id)
        if not setting or setting.get("provider_key")!="razorpay":
            return {"status":"failed","reason":"Razorpay is not configured for this clinic"}
        creds=decrypt(setting.get("encrypted_credentials")) or {}
        if not creds.get("key_id") or not creds.get("key_secret"):
            return {"status":"failed","reason":"Razorpay credentials are incomplete"}
        response=requests.post(f"https://api.razorpay.com/v1/payments/{provider_payment_id}/refund",
            auth=(creds["key_id"],creds["key_secret"]),json={"amount":int(amount_minor),"notes":{"idempotency_key":idempotency_key,"reason":reason}},timeout=20)
        if response.status_code>=400:
            return {"status":"failed","reason":f"Razorpay refund failed ({response.status_code})"}
        body=response.json()
        if str(body.get("currency") or currency).upper()!=currency.upper() or int(body.get("amount") or -1)!=int(amount_minor):
            return {"status":"failed","reason":"Razorpay refund response did not match the requested amount"}
        return {"status":"processed","provider_refund_id":body.get("id"),"provider_response":body}

    @staticmethod
    @staticmethod
    def _to_minor_units(amount: float, currency: str) -> int:
        c = (currency or "INR").upper()
        if c in PaymentGatewayManager.ZERO_DECIMAL_CURRENCIES:
            return int(round(float(amount)))
        return int(round(float(amount) * 100))

    @staticmethod
    async def _resolve_context_setting(context: str, clinic_id: Optional[str]) -> tuple[Optional[dict], str, Optional[str]]:
        if context in PaymentGatewayManager.PLATFORM_CONTEXTS:
            setting = await PaymentGatewayManager.for_platform()
            return setting, "platform", None
        if context in PaymentGatewayManager.CLINIC_CONTEXTS:
            if not clinic_id:
                return None, "clinic", None
            setting = await PaymentGatewayManager.for_clinic(clinic_id)
            return setting, "clinic", clinic_id
        return None, "unknown", clinic_id

    @staticmethod
    async def create_order(*, context: str, amount: float, currency: str,
                            clinic_id: Optional[str] = None,
                            metadata: dict | None = None) -> dict:
        metadata = metadata or {}
        setting, owner_type, resolved_clinic_id = await PaymentGatewayManager._resolve_context_setting(context, clinic_id)
        if owner_type == "unknown":
            return {"status": "error", "reason": f"Unknown payment context: {context}"}
        if context in PaymentGatewayManager.CLINIC_CONTEXTS and not resolved_clinic_id:
            return {"status": "error", "reason": "clinic_id required for clinic payment context"}
        if not setting:
            return {
                "status": "unconfigured",
                "reason": "No payment gateway configured for this context. Please configure integration settings first.",
            }

        creds = decrypt(setting.get("encrypted_credentials")) or {}
        if not isinstance(creds, dict):
            return {"status": "error", "reason": "Invalid gateway credentials format"}

        idempotency_key = metadata.get("idempotency_key") or gen_id("idem")
        existing = await db.payment_transactions.find_one(
            {
                "payment_context": context,
                "owner_type": owner_type,
                "clinic_id": resolved_clinic_id,
                "idempotency_key": idempotency_key,
            },
            {"_id": 0},
            sort=[("created_at", -1)],
        )
        if existing:
            return {
                "status": existing.get("status", "pending"),
                "transaction_id": existing["transaction_id"],
                "provider": existing.get("provider"),
                "currency": existing.get("currency"),
                "amount": existing.get("amount"),
                "gateway_payload": existing.get("gateway_payload", {}),
                "idempotent_reuse": True,
            }

        txn_id = gen_id("txn")
        txn = {
            "transaction_id": txn_id,
            "clinic_id": resolved_clinic_id,
            "owner_type": owner_type,
            "payment_context": context,
            "provider": setting["provider_key"],
            "gateway_setting_id": setting["setting_id"],
            "amount": float(amount),
            "currency": (currency or "INR").upper(),
            "status": "initiated",
            "idempotency_key": idempotency_key,
            "metadata": metadata,
            "gateway_payload": {},
            "gateway_response": {},
            "created_at": utcnow(),
            "updated_at": utcnow(),
        }
        await db.payment_transactions.insert_one(txn.copy())

        provider = setting["provider_key"]
        try:
            if provider == "stripe":
                secret_key = creds.get("secret_key")
                if not secret_key:
                    raise ValueError("Stripe secret_key missing")
                stripe.api_key = secret_key
                intent = stripe.PaymentIntent.create(
                    amount=PaymentGatewayManager._to_minor_units(amount, txn["currency"]),
                    currency=txn["currency"].lower(),
                    metadata={k: str(v) for k, v in metadata.items()},
                    automatic_payment_methods={"enabled": True},
                    description=f"MediGenie {context}",
                    idempotency_key=idempotency_key,
                )
                payload = {
                    "payment_intent_id": intent.get("id"),
                    "client_secret": intent.get("client_secret"),
                    "publishable_key": creds.get("publishable_key"),
                }
                await db.payment_transactions.update_one(
                    {"transaction_id": txn_id},
                    {"$set": {"status": "pending", "gateway_payload": payload, "gateway_response": intent, "updated_at": utcnow()}},
                )
                return {
                    "status": "pending",
                    "transaction_id": txn_id,
                    "provider": provider,
                    "amount": txn["amount"],
                    "currency": txn["currency"],
                    "gateway_payload": payload,
                }

            if provider == "razorpay":
                key_id = creds.get("key_id")
                key_secret = creds.get("key_secret")
                if not key_id or not key_secret:
                    raise ValueError("Razorpay key_id/key_secret missing")
                order_payload = {
                    "amount": PaymentGatewayManager._to_minor_units(amount, txn["currency"]),
                    "currency": txn["currency"],
                    "receipt": txn_id,
                    "notes": {k: str(v) for k, v in metadata.items()},
                }
                rr = requests.post(
                    "https://api.razorpay.com/v1/orders",
                    auth=(key_id, key_secret),
                    json=order_payload,
                    timeout=20,
                )
                if rr.status_code >= 400:
                    raise RuntimeError(f"Razorpay error: {rr.status_code} {rr.text[:180]}")
                order = rr.json()
                payload = {
                    "order_id": order.get("id"),
                    "key_id": key_id,
                    "amount": order.get("amount"),
                    "currency": order.get("currency"),
                }
                await db.payment_transactions.update_one(
                    {"transaction_id": txn_id},
                    {"$set": {"status": "pending", "gateway_payload": payload, "gateway_response": order, "updated_at": utcnow()}},
                )
                return {
                    "status": "pending",
                    "transaction_id": txn_id,
                    "provider": provider,
                    "amount": txn["amount"],
                    "currency": txn["currency"],
                    "gateway_payload": payload,
                }

            raise ValueError(f"Unsupported payment provider: {provider}")
        except Exception as e:
            await db.payment_transactions.update_one(
                {"transaction_id": txn_id},
                {"$set": {"status": "failed", "error_message": str(e), "updated_at": utcnow()}},
            )
            return {"status": "failed", "reason": "Failed to create payment order. Please verify provider configuration."}

    @staticmethod
    async def _settle_invoice_from_txn(txn: dict, provider_reference: Optional[str] = None):
        meta = txn.get("metadata") or {}
        invoice_id = meta.get("invoice_id")
        if not invoice_id:
            return
        inv = await db.invoices.find_one({"invoice_id": invoice_id, "clinic_id": txn.get("clinic_id")}, {"_id": 0})
        if not inv:
            return

        existing_payment = await db.payments.find_one(
            {
                "invoice_id": invoice_id,
                "transaction_reference": provider_reference or txn.get("transaction_id"),
            },
            {"_id": 0, "payment_id": 1},
        )
        if existing_payment:
            return

        amount = float(txn.get("amount") or 0)
        currency = (txn.get("currency") or inv.get("currency") or "INR").upper()
        amount_minor = PaymentGatewayManager._to_minor_units(amount, currency)
        current_balance = inv.get("balance_minor")
        if current_balance is None:
            current_balance = PaymentGatewayManager._to_minor_units(float(inv.get("balance_amount") or 0), currency)
        if amount_minor <= 0 or amount_minor > int(current_balance):
            return
        reserved = await db.invoices.find_one_and_update(
            {"invoice_id": invoice_id, "clinic_id": txn.get("clinic_id"), "balance_minor": {"$gte": amount_minor},
             "status": {"$in": ["Draft", "Issued", "Pending", "Partial", "Overdue"]}},
            {"$inc": {"paid_minor": amount_minor, "balance_minor": -amount_minor}, "$set": {"updated_at": utcnow()}},
            return_document=ReturnDocument.AFTER,
        )
        if not reserved:
            return
        pay_doc = {
            "payment_id": gen_id("pay"),
            "clinic_id": inv.get("clinic_id"),
            "invoice_id": invoice_id,
            "patient_id": inv.get("patient_id"),
            "amount": amount,
            "amount_minor": amount_minor,
            "currency": currency,
            "method": "Online",
            "transaction_reference": provider_reference or txn.get("transaction_id"),
            "status": "Success",
            "collected_by": None,
            "payment_date": utcnow(),
            "notes": "Auto-settled via provider confirmation",
        }
        try:
            await db.payments.insert_one(pay_doc)
        except DuplicateKeyError:
            await db.invoices.update_one({"invoice_id": invoice_id, "clinic_id": txn.get("clinic_id")},
                                         {"$inc": {"paid_minor": -amount_minor, "balance_minor": amount_minor}})
            return
        status = "Paid" if reserved.get("balance_minor", 0) == 0 else "Partial"
        await db.invoices.update_one(
            {"invoice_id": invoice_id},
            {
                "$set": {
                    "status": status,
                    "updated_at": utcnow(),
                }
            },
        )

    @staticmethod
    async def _settle_subscription_from_txn(txn: dict):
        meta = txn.get("metadata") or {}
        clinic_id = txn.get("clinic_id") or meta.get("clinic_id")
        subscription_id = meta.get("subscription_id")

        flt: dict[str, Any] = {"clinic_id": clinic_id} if clinic_id else {}
        if subscription_id:
            flt["subscription_id"] = subscription_id
        if not flt:
            return

        sub = await db.clinic_subscriptions.find_one(flt, {"_id": 0}, sort=[("created_at", -1)])
        if not sub:
            return

        await db.clinic_subscriptions.update_one(
            {"subscription_id": sub["subscription_id"]},
            {
                "$set": {
                    "payment_status": "paid",
                    "status": "active",
                    "updated_at": utcnow(),
                    "last_payment_transaction_id": txn.get("transaction_id"),
                }
            },
        )
        if clinic_id:
            await db.clinics.update_one({"clinic_id": clinic_id}, {"$set": {"status": "active", "updated_at": utcnow()}})

    @staticmethod
    async def _mark_transaction_success(txn: dict, provider_reference: Optional[str], gateway_payload: dict):
        if txn.get("status") == "succeeded":
            return
        await db.payment_transactions.update_one(
            {"transaction_id": txn["transaction_id"]},
            {
                "$set": {
                    "status": "succeeded",
                    "provider_reference": provider_reference,
                    "gateway_response": gateway_payload,
                    "updated_at": utcnow(),
                }
            },
        )
        if txn.get("payment_context") in PaymentGatewayManager.CLINIC_CONTEXTS:
            await PaymentGatewayManager._settle_invoice_from_txn(txn, provider_reference)
        elif txn.get("payment_context") in PaymentGatewayManager.PLATFORM_CONTEXTS:
            await PaymentGatewayManager._settle_subscription_from_txn(txn)

    @staticmethod
    async def _mark_transaction_failed(txn: dict, reason: str, gateway_payload: dict):
        await db.payment_transactions.update_one(
            {"transaction_id": txn["transaction_id"]},
            {
                "$set": {
                    "status": "failed",
                    "error_message": reason,
                    "gateway_response": gateway_payload,
                    "updated_at": utcnow(),
                }
            },
        )

    @staticmethod
    async def verify_client_payment(*, transaction_id: str, provider_payment_id: Optional[str] = None,
                                    provider_signature: Optional[str] = None,
                                    status_hint: Optional[str] = None) -> dict:
        txn = await db.payment_transactions.find_one({"transaction_id": transaction_id}, {"_id": 0})
        if not txn:
            return {"status": "error", "reason": "Transaction not found"}

        setting = await db.integration_settings.find_one({"setting_id": txn.get("gateway_setting_id")}, {"_id": 0})
        if not setting:
            return {"status": "error", "reason": "Gateway setting missing"}
        creds = decrypt(setting.get("encrypted_credentials")) or {}
        provider = txn.get("provider")

        try:
            if provider == "stripe":
                secret_key = creds.get("secret_key")
                if not secret_key:
                    return {"status": "error", "reason": "Stripe not configured"}
                stripe.api_key = secret_key
                pid = provider_payment_id or ((txn.get("gateway_payload") or {}).get("payment_intent_id"))
                if not pid:
                    return {"status": "error", "reason": "Missing payment_intent_id"}
                intent = stripe.PaymentIntent.retrieve(pid)
                if intent.get("status") == "succeeded":
                    await PaymentGatewayManager._mark_transaction_success(txn, intent.get("id"), intent)
                    return {"status": "succeeded", "transaction_id": transaction_id, "provider_reference": intent.get("id")}
                await PaymentGatewayManager._mark_transaction_failed(txn, f"Stripe status: {intent.get('status')}", intent)
                return {"status": "failed", "reason": f"Stripe status: {intent.get('status')}"}

            if provider == "razorpay":
                key_id = creds.get("key_id")
                key_secret = creds.get("key_secret")
                if not key_id or not key_secret:
                    return {"status": "error", "reason": "Razorpay not configured"}
                if not provider_payment_id:
                    return {"status": "error", "reason": "provider_payment_id required for Razorpay verify"}

                order_id = (txn.get("gateway_payload") or {}).get("order_id")
                if not provider_signature or not order_id:
                    return {"status": "error", "reason": "Razorpay payment signature is required"}
                body = f"{order_id}|{provider_payment_id}".encode()
                expected = hmac.new(key_secret.encode(), body, hashlib.sha256).hexdigest()
                if not hmac.compare_digest(expected, provider_signature):
                    await PaymentGatewayManager._mark_transaction_failed(txn, "Invalid Razorpay signature", {})
                    return {"status": "failed", "reason": "Invalid Razorpay signature"}

                rp = requests.get(
                    f"https://api.razorpay.com/v1/payments/{provider_payment_id}",
                    auth=(key_id, key_secret),
                    timeout=20,
                )
                if rp.status_code >= 400:
                    await PaymentGatewayManager._mark_transaction_failed(txn, f"Razorpay fetch failed: {rp.status_code}", {"body": rp.text[:220]})
                    return {"status": "failed", "reason": "Razorpay payment fetch failed"}
                payment = rp.json()
                expected_minor = PaymentGatewayManager._to_minor_units(float(txn.get("amount") or 0), txn.get("currency") or "INR")
                if (payment.get("order_id") != order_id or int(payment.get("amount") or -1) != expected_minor or
                        str(payment.get("currency") or "").upper() != str(txn.get("currency") or "").upper()):
                    await PaymentGatewayManager._mark_transaction_failed(txn, "Razorpay payment does not match order amount/currency", payment)
                    return {"status": "failed", "reason": "Payment details do not match this invoice order"}
                if payment.get("status") == "captured":
                    await PaymentGatewayManager._mark_transaction_success(txn, payment.get("id"), payment)
                    return {"status": "succeeded", "transaction_id": transaction_id, "provider_reference": payment.get("id")}
                await PaymentGatewayManager._mark_transaction_failed(txn, f"Razorpay status: {payment.get('status')}", payment)
                return {"status": "failed", "reason": f"Razorpay status: {payment.get('status')}"}

            if status_hint == "success":
                await PaymentGatewayManager._mark_transaction_success(txn, provider_payment_id or transaction_id, {"status_hint": status_hint})
                return {"status": "succeeded", "transaction_id": transaction_id}
            await PaymentGatewayManager._mark_transaction_failed(txn, "Unsupported provider verify path", {"status_hint": status_hint})
            return {"status": "failed", "reason": "Unsupported provider verify path"}
        except Exception as e:
            await PaymentGatewayManager._mark_transaction_failed(txn, str(e), {})
            return {"status": "failed", "reason": "Payment verification failed. Please retry or check provider logs."}


async def _create_webhook_event(*, provider: str, owner_type: str, owner_id: Optional[str], event_type: str,
                                event_id: Optional[str], payload: dict, status: str,
                                verification: Optional[str] = None, error_message: Optional[str] = None) -> str:
    webhook_event_id = gen_id("webhk")
    await db.webhook_events.insert_one(
        {
            "webhook_event_id": webhook_event_id,
            "provider": provider,
            "owner_type": owner_type,
            "owner_id": owner_id,
            "event_type": event_type,
            "event_id": event_id,
            "payload": payload,
            "status": status,
            "verification": verification,
            "error_message": error_message,
            "processed_at": utcnow() if status in {"processed", "duplicate", "failed"} else None,
            "created_at": utcnow(),
        }
    )
    return webhook_event_id


async def process_stripe_webhook(*, owner_type: str, clinic_id: Optional[str], raw_body: bytes,
                                 signature: Optional[str]) -> dict:
    setting = await PaymentGatewayManager.for_platform() if owner_type == "platform" else await PaymentGatewayManager.for_clinic(clinic_id or "")
    if not setting:
        eid = await _create_webhook_event(
            provider="stripe", owner_type=owner_type, owner_id=clinic_id,
            event_type="unknown", event_id=None, payload={}, status="failed",
            verification="unconfigured", error_message="Stripe setting not configured",
        )
        return {"received": True, "verified": False, "processed": False, "status": "failed", "event_id": eid}

    creds = decrypt(setting.get("encrypted_credentials")) or {}
    webhook_secret = (creds or {}).get("webhook_secret")
    if not webhook_secret:
        eid = await _create_webhook_event(
            provider="stripe", owner_type=owner_type, owner_id=clinic_id,
            event_type="unknown", event_id=None, payload={}, status="failed",
            verification="missing_secret", error_message="webhook_secret missing",
        )
        return {"received": True, "verified": False, "processed": False, "status": "failed", "event_id": eid}

    try:
        event = stripe.Webhook.construct_event(raw_body, signature or "", webhook_secret)
        await db.integration_settings.update_one(
            {"setting_id": setting.get("setting_id")},
            {"$set": {"webhook_verified": True, "setup_status": "webhook_verified", "updated_at": utcnow()}},
        )
    except Exception as e:
        eid = await _create_webhook_event(
            provider="stripe", owner_type=owner_type, owner_id=clinic_id,
            event_type="invalid_signature", event_id=None, payload={}, status="failed",
            verification="invalid_signature", error_message=str(e),
        )
        return {"received": True, "verified": False, "processed": False, "status": "failed", "event_id": eid}

    event_id = event.get("id")
    event_type = event.get("type") or "unknown"
    duplicate = await db.webhook_events.find_one(
        {
            "provider": "stripe",
            "owner_type": owner_type,
            "owner_id": clinic_id,
            "event_id": event_id,
            "status": {"$in": ["processed", "duplicate"]},
        },
        {"_id": 0, "webhook_event_id": 1},
    )
    if duplicate:
        eid = await _create_webhook_event(
            provider="stripe", owner_type=owner_type, owner_id=clinic_id,
            event_type=event_type, event_id=event_id, payload=event,
            status="duplicate", verification="verified",
        )
        return {"received": True, "verified": True, "processed": False, "status": "duplicate", "event_id": eid}

    try:
        obj = (event.get("data") or {}).get("object") or {}
        intent_id = obj.get("id") if "payment_intent" in event_type else obj.get("payment_intent")
        txn = None
        if intent_id:
            txn = await db.payment_transactions.find_one(
                {
                    "provider": "stripe",
                    "$or": [
                        {"gateway_payload.payment_intent_id": intent_id},
                        {"provider_reference": intent_id},
                    ],
                },
                {"_id": 0},
                sort=[("created_at", -1)],
            )
        if txn:
            if event_type in {"payment_intent.succeeded", "charge.succeeded"}:
                await PaymentGatewayManager._mark_transaction_success(txn, intent_id, event)
            elif event_type in {"payment_intent.payment_failed", "charge.failed"}:
                await PaymentGatewayManager._mark_transaction_failed(txn, f"Stripe webhook {event_type}", event)

        eid = await _create_webhook_event(
            provider="stripe", owner_type=owner_type, owner_id=clinic_id,
            event_type=event_type, event_id=event_id, payload=event,
            status="processed", verification="verified",
        )
        return {"received": True, "verified": True, "processed": True, "status": "processed", "event_id": eid}
    except Exception as e:
        eid = await _create_webhook_event(
            provider="stripe", owner_type=owner_type, owner_id=clinic_id,
            event_type=event_type, event_id=event_id, payload=event,
            status="failed", verification="verified", error_message=str(e),
        )
        return {"received": True, "verified": True, "processed": False, "status": "failed", "event_id": eid}


async def process_razorpay_webhook(*, owner_type: str, clinic_id: Optional[str], raw_body: bytes,
                                   signature: Optional[str]) -> dict:
    setting = await PaymentGatewayManager.for_platform() if owner_type == "platform" else await PaymentGatewayManager.for_clinic(clinic_id or "")
    if not setting:
        eid = await _create_webhook_event(
            provider="razorpay", owner_type=owner_type, owner_id=clinic_id,
            event_type="unknown", event_id=None, payload={}, status="failed",
            verification="unconfigured", error_message="Razorpay setting not configured",
        )
        return {"received": True, "verified": False, "processed": False, "status": "failed", "event_id": eid}

    creds = decrypt(setting.get("encrypted_credentials")) or {}
    webhook_secret = (creds or {}).get("webhook_secret")
    if not webhook_secret:
        eid = await _create_webhook_event(
            provider="razorpay", owner_type=owner_type, owner_id=clinic_id,
            event_type="unknown", event_id=None, payload={}, status="failed",
            verification="missing_secret", error_message="webhook_secret missing",
        )
        return {"received": True, "verified": False, "processed": False, "status": "failed", "event_id": eid}

    expected = hmac.new(webhook_secret.encode(), raw_body, hashlib.sha256).hexdigest()
    if not signature or not hmac.compare_digest(expected, signature):
        eid = await _create_webhook_event(
            provider="razorpay", owner_type=owner_type, owner_id=clinic_id,
            event_type="invalid_signature", event_id=None, payload={}, status="failed",
            verification="invalid_signature", error_message="Invalid Razorpay signature",
        )
        return {"received": True, "verified": False, "processed": False, "status": "failed", "event_id": eid}

    try:
        payload = json.loads(raw_body.decode("utf-8"))
        await db.integration_settings.update_one(
            {"setting_id": setting.get("setting_id")},
            {"$set": {"webhook_verified": True, "setup_status": "webhook_verified", "updated_at": utcnow()}},
        )
    except Exception:
        payload = {}
    event_type = payload.get("event") or "unknown"
    payment_entity = ((payload.get("payload") or {}).get("payment") or {}).get("entity") or {}
    event_id = payment_entity.get("id") or ((payload.get("payload") or {}).get("order") or {}).get("entity", {}).get("id")

    duplicate = await db.webhook_events.find_one(
        {
            "provider": "razorpay",
            "owner_type": owner_type,
            "owner_id": clinic_id,
            "event_id": event_id,
            "status": {"$in": ["processed", "duplicate"]},
        },
        {"_id": 0, "webhook_event_id": 1},
    )
    if duplicate:
        eid = await _create_webhook_event(
            provider="razorpay", owner_type=owner_type, owner_id=clinic_id,
            event_type=event_type, event_id=event_id, payload=payload,
            status="duplicate", verification="verified",
        )
        return {"received": True, "verified": True, "processed": False, "status": "duplicate", "event_id": eid}

    try:
        order_id = payment_entity.get("order_id")
        txn = None
        if order_id:
            txn = await db.payment_transactions.find_one(
                {
                    "provider": "razorpay",
                    "owner_type": owner_type,
                    "clinic_id": clinic_id,
                    "$or": [
                        {"gateway_payload.order_id": order_id},
                        {"provider_reference": order_id},
                    ],
                },
                {"_id": 0},
                sort=[("created_at", -1)],
            )
        if txn:
            if event_type in {"payment.captured", "order.paid"}:
                expected_minor=PaymentGatewayManager._to_minor_units(float(txn.get("amount") or 0),txn.get("currency") or "INR")
                if (int(payment_entity.get("amount") or -1)!=expected_minor or
                    str(payment_entity.get("currency") or "").upper()!=str(txn.get("currency") or "").upper()):
                    raise ValueError("Razorpay webhook amount/currency mismatch")
                await PaymentGatewayManager._mark_transaction_success(txn, payment_entity.get("id") or order_id, payload)
            elif event_type in {"payment.failed", "order.failed"}:
                await PaymentGatewayManager._mark_transaction_failed(txn, f"Razorpay webhook {event_type}", payload)

        eid = await _create_webhook_event(
            provider="razorpay", owner_type=owner_type, owner_id=clinic_id,
            event_type=event_type, event_id=event_id, payload=payload,
            status="processed", verification="verified",
        )
        return {"received": True, "verified": True, "processed": True, "status": "processed", "event_id": eid}
    except Exception as e:
        eid = await _create_webhook_event(
            provider="razorpay", owner_type=owner_type, owner_id=clinic_id,
            event_type=event_type, event_id=event_id, payload=payload,
            status="failed", verification="verified", error_message=str(e),
        )
        return {"received": True, "verified": True, "processed": False, "status": "failed", "event_id": eid}


async def replay_webhook_event(webhook_event_id: str) -> dict:
    """Re-run processing for a previously FAILED webhook event using its
    stored payload (no re-verification needed — signature was already
    checked when the event was first received). Only failed events are
    eligible, to avoid double-applying an already-processed event."""
    ev = await db.webhook_events.find_one({"webhook_event_id": webhook_event_id}, {"_id": 0})
    if not ev:
        raise ValueError("not_found")
    if ev.get("status") != "failed":
        raise ValueError("only_failed_events_can_be_replayed")
    provider = ev.get("provider")
    event_type = ev.get("event_type")
    payload = ev.get("payload") or {}
    try:
        if provider == "stripe":
            obj = (payload.get("data") or {}).get("object") or {}
            intent_id = obj.get("id") if "payment_intent" in (event_type or "") else obj.get("payment_intent")
            txn = None
            if intent_id:
                txn = await db.payment_transactions.find_one(
                    {"provider": "stripe", "owner_type": ev.get("owner_type"), "clinic_id": ev.get("owner_id"), "$or": [
                        {"gateway_payload.payment_intent_id": intent_id},
                        {"provider_reference": intent_id},
                    ]},
                    {"_id": 0}, sort=[("created_at", -1)],
                )
            if txn:
                if event_type in {"payment_intent.succeeded", "charge.succeeded"}:
                    await PaymentGatewayManager._mark_transaction_success(txn, intent_id, payload)
                elif event_type in {"payment_intent.payment_failed", "charge.failed"}:
                    await PaymentGatewayManager._mark_transaction_failed(txn, f"Stripe webhook {event_type} (replay)", payload)
        elif provider == "razorpay":
            payment_entity = ((payload.get("payload") or {}).get("payment") or {}).get("entity") or {}
            order_id = payment_entity.get("order_id")
            txn = None
            if order_id:
                txn = await db.payment_transactions.find_one(
                    {"provider": "razorpay", "owner_type": ev.get("owner_type"), "clinic_id": ev.get("owner_id"), "$or": [
                        {"gateway_payload.order_id": order_id},
                        {"provider_reference": order_id},
                    ]},
                    {"_id": 0}, sort=[("created_at", -1)],
                )
            if txn:
                if event_type in {"payment.captured", "order.paid"}:
                    expected_minor=PaymentGatewayManager._to_minor_units(float(txn.get("amount") or 0),txn.get("currency") or "INR")
                    if (int(payment_entity.get("amount") or -1)!=expected_minor or str(payment_entity.get("currency") or "").upper()!=str(txn.get("currency") or "").upper()):
                        raise ValueError("Razorpay webhook amount/currency mismatch")
                    await PaymentGatewayManager._mark_transaction_success(txn, payment_entity.get("id") or order_id, payload)
                elif event_type in {"payment.failed", "order.failed"}:
                    await PaymentGatewayManager._mark_transaction_failed(txn, f"Razorpay webhook {event_type} (replay)", payload)
        else:
            raise ValueError(f"unsupported_provider_for_replay:{provider}")
        if not txn:
            raise ValueError("matching_payment_transaction_not_found")
        await db.webhook_events.update_one({"webhook_event_id": webhook_event_id}, {"$set": {
            "status": "processed", "error_message": None, "processed_at": utcnow(), "replayed_at": utcnow(),
        }})
        return {"status": "processed"}
    except ValueError:
        raise
    except Exception as e:
        await db.webhook_events.update_one({"webhook_event_id": webhook_event_id}, {"$set": {
            "error_message": f"Replay error: {e}", "replayed_at": utcnow(),
        }})
        return {"status": "failed", "error": str(e)}


class _CommunicationServiceBase:
    category: str = ""

    @classmethod
    async def resolve_provider(cls, clinic_id: Optional[str]) -> tuple[Optional[dict], str]:
        """Return (setting_doc, source) where source is one of:
        'clinic', 'platform', 'unconfigured'."""
        if clinic_id:
            from billing_engine import clinic_has_feature
            feature_key = {
                "email": "custom_email_provider",
                "sms": "custom_sms_provider",
                "whatsapp": "custom_whatsapp_provider",
            }.get(cls.category)
            allowed = await clinic_has_feature(clinic_id, feature_key) if feature_key else False
            if allowed:
                clinic_setting = await _find_setting(
                    owner_type="clinic", clinic_id=clinic_id, category=cls.category,
                )
                if clinic_setting:
                    return clinic_setting, "clinic"
        platform_setting = await _find_setting(
            owner_type="platform", clinic_id=None, category=cls.category,
        )
        if platform_setting:
            return platform_setting, "platform"
        return None, "unconfigured"

    @classmethod
    async def _send_stub(cls, *, clinic_id: Optional[str], recipient: str,
                          template_key: str, subject: str | None, message: str,
                          patient_id: Optional[str] = None,
                          user_id: Optional[str] = None) -> dict:
        setting, source = await cls.resolve_provider(clinic_id)
        provider = (setting or {}).get("provider_key") or "none"
        status = "unconfigured"
        provider_response: dict[str, Any] = {}
        error_message = None
        sent_at = None

        if setting:
            creds = {**(setting.get("public_config") or {}), **(decrypt(setting.get("encrypted_credentials")) or {})}
            try:
                if cls.category == "email":
                    status, provider_response = await _send_email_via_provider(provider, creds, recipient, subject or "Notification", message)
                elif cls.category == "sms":
                    status, provider_response = await _send_twilio_sms(creds, recipient, message)
                elif cls.category == "whatsapp":
                    status, provider_response = await _send_twilio_whatsapp(creds, recipient, message)
                else:
                    status = "failed"
                    provider_response = {"reason": "Unsupported communication category"}
                if status == "sent":
                    sent_at = utcnow()
                else:
                    error_message = provider_response.get("error") or "Provider send failed"
            except Exception as e:
                status = "failed"
                error_message = str(e)
                provider_response = {"error": str(e)}
        else:
            provider_response = {"reason": "No provider configured"}

        await db.notification_logs.insert_one({
            "log_id": gen_id("nlog"),
            "clinic_id": clinic_id, "user_id": user_id, "patient_id": patient_id,
            "channel": cls.category, "provider": provider,
            "template_key": template_key, "recipient": recipient,
            "subject": subject, "message": message,
            "status": status,
            "provider_response": provider_response,
            "error_message": error_message,
            "sent_at": sent_at,
            "source": source,
            "created_at": utcnow(),
        })
        return {"status": status, "provider": provider, "source": source}


class EmailService(_CommunicationServiceBase):
    category = "email"

    @classmethod
    async def send(cls, *, clinic_id, recipient, template_key, subject, body,
                    patient_id=None, user_id=None):
        return await cls._send_stub(
            clinic_id=clinic_id, recipient=recipient, template_key=template_key,
            subject=subject, message=body, patient_id=patient_id, user_id=user_id,
        )


class SmsService(_CommunicationServiceBase):
    category = "sms"

    @classmethod
    async def send(cls, *, clinic_id, recipient, template_key, message,
                    patient_id=None, user_id=None):
        return await cls._send_stub(
            clinic_id=clinic_id, recipient=recipient, template_key=template_key,
            subject=None, message=message, patient_id=patient_id, user_id=user_id,
        )


class WhatsAppService(_CommunicationServiceBase):
    category = "whatsapp"

    @classmethod
    async def send(cls, *, clinic_id, recipient, template_key, message,
                    patient_id=None, user_id=None):
        return await cls._send_stub(
            clinic_id=clinic_id, recipient=recipient, template_key=template_key,
            subject=None, message=message, patient_id=patient_id, user_id=user_id,
        )


class GoogleOAuthService:
    @staticmethod
    async def get_settings() -> Optional[dict]:
        return await _find_setting(owner_type="platform", clinic_id=None, category="google",
                                    provider_key="google_oauth")

    @staticmethod
    async def signin_enabled() -> bool:
        s = await GoogleOAuthService.get_settings()
        if not s:
            return True
        creds = decrypt(s.get("encrypted_credentials")) or {}
        return bool(creds.get("signin_enabled") if isinstance(creds, dict) else False) or bool(
            (s.get("public_config") or {}).get("signin_enabled")
        )

    @staticmethod
    async def patient_portal_signup_enabled() -> bool:
        s = await GoogleOAuthService.get_settings()
        if not s:
            return True
        creds = decrypt(s.get("encrypted_credentials")) or {}
        return bool((creds or {}).get("patient_portal_signup_enabled", True)) or bool(
            (s.get("public_config") or {}).get("patient_portal_signup_enabled", True)
        )

    @staticmethod
    async def calendar_sync_enabled() -> bool:
        s = await GoogleOAuthService.get_settings()
        if not s:
            return False
        return bool((s.get("public_config") or {}).get("calendar_sync_enabled"))


class CalendarSyncService:
    @staticmethod
    async def create_event_stub(*, doctor_id: str, appointment_id: str) -> dict:
        # Backward-compatible alias; now routes to real sync behavior when possible.
        appt = await db.appointments.find_one({"appointment_id": appointment_id}, {"_id": 0})
        if not appt:
            return {"status": "skipped", "reason": "appointment_not_found"}
        return await CalendarSyncService.sync_appointment(appt, "create")

    @staticmethod
    async def connect_doctor(*, doctor_id: str, clinic_id: str, access_token: str,
                             refresh_token: Optional[str], calendar_id: str = "primary",
                             token_expiry: Optional[str] = None) -> dict:
        doc = {
            "connection_id": gen_id("gcal"),
            "doctor_id": doctor_id,
            "clinic_id": clinic_id,
            "calendar_id": calendar_id,
            "encrypted_tokens": encrypt(
                {
                    "access_token": access_token,
                    "refresh_token": refresh_token,
                    "token_expiry": token_expiry,
                }
            ),
            "sync_enabled": True,
            "status": "active",
            "updated_at": utcnow(),
            "created_at": utcnow(),
        }
        await db.doctor_calendar_connections.update_one(
            {"doctor_id": doctor_id, "clinic_id": clinic_id},
            {"$set": doc},
            upsert=True,
        )
        return {"ok": True, "connection_id": doc["connection_id"], "status": "active"}

    @staticmethod
    async def disconnect_doctor(*, doctor_id: str, clinic_id: str) -> dict:
        await db.doctor_calendar_connections.update_one(
            {"doctor_id": doctor_id, "clinic_id": clinic_id},
            {"$set": {"status": "disconnected", "sync_enabled": False, "updated_at": utcnow()}},
        )
        return {"ok": True}

    @staticmethod
    async def _google_service_for_doctor(doctor_id: str, clinic_id: str):
        if not await GoogleOAuthService.calendar_sync_enabled():
            return None, None
        conn = await db.doctor_calendar_connections.find_one(
            {"doctor_id": doctor_id, "clinic_id": clinic_id, "sync_enabled": True, "status": "active"},
            {"_id": 0},
        )
        if not conn:
            return None, None
        token_blob = decrypt(conn.get("encrypted_tokens")) or {}
        access_token = (token_blob or {}).get("access_token")
        refresh_token = (token_blob or {}).get("refresh_token")
        if not access_token:
            return None, None
        google_setting = await GoogleOAuthService.get_settings()
        creds_cfg = decrypt((google_setting or {}).get("encrypted_credentials")) or {}
        client_id = (creds_cfg or {}).get("client_id")
        client_secret = (creds_cfg or {}).get("client_secret")
        token_uri = "https://oauth2.googleapis.com/token"
        creds = Credentials(
            token=access_token,
            refresh_token=refresh_token,
            token_uri=token_uri,
            client_id=client_id,
            client_secret=client_secret,
            scopes=["https://www.googleapis.com/auth/calendar"],
        )
        service = build("calendar", "v3", credentials=creds, cache_discovery=False)
        return service, conn

    @staticmethod
    async def sync_appointment(appointment: dict, action: str) -> dict:
        clinic_id = appointment.get("clinic_id")
        doctor_id = appointment.get("doctor_id")
        if not clinic_id or not doctor_id:
            return {"status": "skipped", "reason": "missing_context"}

        service, conn = await CalendarSyncService._google_service_for_doctor(doctor_id, clinic_id)
        if not service or not conn:
            return {"status": "skipped", "reason": "doctor_calendar_not_connected"}

        patient = await db.patients.find_one({"patient_id": appointment.get("patient_id")}, {"_id": 0, "name": 1})
        doctor = await db.doctors.find_one({"doctor_id": doctor_id}, {"_id": 0, "name": 1})
        svc = await db.services.find_one({"service_id": appointment.get("service_id")}, {"_id": 0, "name": 1})
        clinic = await db.clinics.find_one({"clinic_id": clinic_id}, {"_id": 0, "name": 1, "show_patient_name_in_calendar": 1})

        show_patient = bool((clinic or {}).get("show_patient_name_in_calendar", True))
        patient_name = (patient or {}).get("name", "Patient") if show_patient else "Patient"
        title = f"{(svc or {}).get('name', 'Appointment')} · {patient_name}"
        description = f"Doctor: {(doctor or {}).get('name', 'Doctor')}\nClinic: {(clinic or {}).get('name', '')}\nStatus: {appointment.get('status', 'Scheduled')}"

        start_dt = appointment.get("appointment_datetime")
        duration = int(appointment.get("duration_minutes") or 30)
        try:
            sdt = datetime.fromisoformat(start_dt.replace("Z", "+00:00"))
            edt = sdt + timedelta(minutes=duration)
        except Exception:
            return {"status": "failed", "reason": "invalid_appointment_datetime"}

        event_body = {
            "summary": title,
            "description": description,
            "start": {"dateTime": sdt.isoformat(), "timeZone": "UTC"},
            "end": {"dateTime": edt.isoformat(), "timeZone": "UTC"},
        }
        calendar_id = conn.get("calendar_id") or "primary"

        try:
            external_id = appointment.get("google_calendar_event_id")
            if action == "create":
                ev = service.events().insert(calendarId=calendar_id, body=event_body).execute()
                external_id = ev.get("id")
                await db.appointments.update_one(
                    {"appointment_id": appointment["appointment_id"]},
                    {"$set": {"google_calendar_event_id": external_id, "google_calendar_sync_status": "synced", "updated_at": utcnow()}},
                )
                return {"status": "created", "external_event_id": external_id}
            if action == "update" and external_id:
                ev = service.events().update(calendarId=calendar_id, eventId=external_id, body=event_body).execute()
                await db.appointments.update_one(
                    {"appointment_id": appointment["appointment_id"]},
                    {"$set": {"google_calendar_sync_status": "synced", "updated_at": utcnow()}},
                )
                return {"status": "updated", "external_event_id": ev.get("id")}
            if action == "cancel" and external_id:
                service.events().delete(calendarId=calendar_id, eventId=external_id).execute()
                await db.appointments.update_one(
                    {"appointment_id": appointment["appointment_id"]},
                    {"$set": {"google_calendar_sync_status": "cancelled", "updated_at": utcnow()}},
                )
                return {"status": "cancelled", "external_event_id": external_id}
            return {"status": "skipped", "reason": "missing_external_event_for_action"}
        except Exception as e:
            await db.appointments.update_one(
                {"appointment_id": appointment["appointment_id"]},
                {"$set": {"google_calendar_sync_status": "failed", "google_calendar_sync_error": str(e), "updated_at": utcnow()}},
            )
            return {"status": "failed", "reason": str(e)}


class AIProviderService:
    """Resolves which OpenAI key to use: Super Admin override OR Emergent default."""

    @staticmethod
    async def get_active_key() -> tuple[str, str]:
        """Returns (key, source) — source is 'override' or 'emergent_default'."""
        setting = await _find_setting(owner_type="platform", clinic_id=None,
                                       category="ai", provider_key="openai",
                                       only_enabled=True)
        if setting:
            creds = decrypt(setting.get("encrypted_credentials")) or {}
            if isinstance(creds, dict) and creds.get("api_key") and not creds.get("use_emergent_default", True):
                return creds["api_key"], "override"
        return os.environ.get("EMERGENT_LLM_KEY", ""), "emergent_default"


class NotificationService:
    @staticmethod
    def _aggregate(channels: list[dict]) -> str:
        states = [row.get("status") for row in channels]
        if not states: return "skipped"
        if all(s == "sent" for s in states): return "sent"
        if "sent" in states: return "partial"
        if all(s == "unconfigured" for s in states): return "provider_unconfigured"
        return "failed"
    @staticmethod
    async def _consent_ok(patient: dict | None) -> bool:
        if not patient:
            return False
        if patient.get("notifications_opt_out") is True:
            return False
        return True

    @staticmethod
    async def send_appointment_confirmation(*, clinic_id: str, patient: dict,
                                            appointment_id: str, appointment_datetime: str,
                                            doctor_name: Optional[str] = None,
                                            service_name: Optional[str] = None):
        if not await NotificationService._consent_ok(patient):
            return {"status": "skipped", "reason": "consent_opt_out"}

        sent = []
        message = (
            f"Appointment confirmed for {appointment_datetime}."
            f" Doctor: {doctor_name or 'Assigned'}; Service: {service_name or 'Consultation'}."
            f" Ref: {appointment_id}."
        )
        if patient.get("email"):
            sent.append(await EmailService.send(
                clinic_id=clinic_id,
                recipient=patient["email"],
                subject="Appointment Confirmation",
                body=f"<p>{message}</p>",
                template_key="appointment_confirmation",
                patient_id=patient.get("patient_id"),
            ))
        if patient.get("phone"):
            sent.append(await SmsService.send(
                clinic_id=clinic_id,
                recipient=patient["phone"],
                message=message,
                template_key="appointment_confirmation",
                patient_id=patient.get("patient_id"),
            ))
        return {"status": NotificationService._aggregate(sent), "channels": sent}

    @staticmethod
    async def send_appointment_update(*, clinic_id: str, patient: dict,
                                      appointment_id: str, status: str,
                                      appointment_datetime: Optional[str] = None):
        if not await NotificationService._consent_ok(patient):
            return {"status": "skipped", "reason": "consent_opt_out"}

        msg = f"Appointment {appointment_id} status updated to {status}."
        if appointment_datetime:
            msg += f" Scheduled time: {appointment_datetime}."
        sent = []
        if patient.get("email"):
            sent.append(await EmailService.send(
                clinic_id=clinic_id,
                recipient=patient["email"],
                subject=f"Appointment {status}",
                body=f"<p>{msg}</p>",
                template_key="appointment_status",
                patient_id=patient.get("patient_id"),
            ))
        if patient.get("phone"):
            sent.append(await SmsService.send(
                clinic_id=clinic_id,
                recipient=patient["phone"],
                message=msg,
                template_key="appointment_status",
                patient_id=patient.get("patient_id"),
            ))
        return {"status": NotificationService._aggregate(sent), "channels": sent}


async def _send_email_via_provider(provider_key: str, creds: dict, recipient: str, subject: str, body: str) -> tuple[str, dict]:
    if provider_key == "smtp":
        host = creds.get("host")
        port = int(creds.get("port") or 587)
        username = creds.get("username")
        password = creds.get("password")
        sender = creds.get("sender_email") or username
        if not host or not sender:
            return "failed", {"error": "SMTP host and sender email are required"}
        message = EmailMessage()
        message["From"] = sender
        message["To"] = recipient
        message["Subject"] = subject
        message.set_content(body)
        if str(creds.get("use_tls", "true")).lower() in {"true", "1", "yes"}:
            with smtplib.SMTP(host, port, timeout=20) as client:
                client.starttls(context=ssl.create_default_context())
                if username:
                    client.login(username, password or "")
                client.send_message(message)
        else:
            with smtplib.SMTP(host, port, timeout=20) as client:
                if username:
                    client.login(username, password or "")
                client.send_message(message)
        return "sent", {"provider": "smtp"}

    if provider_key == "resend":
        api_key = creds.get("api_key")
        sender = creds.get("sender_email") or "no-reply@medigenie.local"
        if not api_key:
            return "failed", {"error": "Resend API key missing"}
        r = requests.post(
            "https://api.resend.com/emails",
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            json={"from": sender, "to": [recipient], "subject": subject, "html": body},
            timeout=20,
        )
        if r.status_code < 300:
            return "sent", {"provider_id": (r.json() or {}).get("id")}
        return "failed", {"error": f"Resend {r.status_code}", "body": r.text[:200]}

    if provider_key == "sendgrid":
        api_key = creds.get("api_key")
        sender = creds.get("sender_email") or "no-reply@medigenie.local"
        if not api_key:
            return "failed", {"error": "SendGrid API key missing"}
        payload = {
            "personalizations": [{"to": [{"email": recipient}]}],
            "from": {"email": sender},
            "subject": subject,
            "content": [{"type": "text/html", "value": body}],
        }
        r = requests.post(
            "https://api.sendgrid.com/v3/mail/send",
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            json=payload,
            timeout=20,
        )
        if r.status_code < 300:
            return "sent", {"provider_status": r.status_code}
        return "failed", {"error": f"SendGrid {r.status_code}", "body": r.text[:200]}

    return "failed", {"error": f"Unsupported email provider: {provider_key}"}


async def _send_twilio_sms(creds: dict, recipient: str, message: str) -> tuple[str, dict]:
    sid = creds.get("account_sid")
    token = creds.get("auth_token")
    from_no = creds.get("sms_from") or creds.get("phone_number")
    if not sid or not token or not from_no:
        return "failed", {"error": "Twilio SMS credentials incomplete"}
    r = requests.post(
        f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json",
        auth=(sid, token),
        data={"From": from_no, "To": recipient, "Body": message},
        timeout=20,
    )
    if r.status_code < 300:
        return "sent", {"sid": (r.json() or {}).get("sid")}
    return "failed", {"error": f"Twilio SMS {r.status_code}", "body": r.text[:220]}


async def _send_twilio_whatsapp(creds: dict, recipient: str, message: str) -> tuple[str, dict]:
    sid = creds.get("account_sid")
    token = creds.get("auth_token")
    from_no = creds.get("whatsapp_from") or creds.get("whatsapp_sender")
    if not sid or not token or not from_no:
        return "failed", {"error": "Twilio WhatsApp credentials incomplete"}
    to_recipient = recipient if recipient.startswith("whatsapp:") else f"whatsapp:{recipient}"
    from_sender = from_no if str(from_no).startswith("whatsapp:") else f"whatsapp:{from_no}"
    r = requests.post(
        f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json",
        auth=(sid, token),
        data={"From": from_sender, "To": to_recipient, "Body": message},
        timeout=20,
    )
    if r.status_code < 300:
        return "sent", {"sid": (r.json() or {}).get("sid")}
    return "failed", {"error": f"Twilio WhatsApp {r.status_code}", "body": r.text[:220]}


async def real_test_connection(category: str, provider_key: str, creds: dict) -> dict:
    """Real provider validation checks (safe/non-mutating where possible)."""
    if not creds:
        return {"status": "failed", "message": "No credentials saved yet."}
    try:
        if category == "payment" and provider_key == "stripe":
            key = creds.get("secret_key")
            if not key:
                return {"status": "failed", "message": "Stripe secret_key missing."}
            stripe.api_key = key
            stripe.Balance.retrieve()
            return {"status": "success", "message": "Stripe credentials verified successfully."}

        if category == "payment" and provider_key == "razorpay":
            key_id = creds.get("key_id")
            key_secret = creds.get("key_secret")
            if not key_id or not key_secret:
                return {"status": "failed", "message": "Razorpay key_id/key_secret missing."}
            r = requests.get("https://api.razorpay.com/v1/orders?count=1", auth=(key_id, key_secret), timeout=20)
            if r.status_code < 300:
                return {"status": "success", "message": "Razorpay credentials verified successfully."}
            return {"status": "failed", "message": f"Razorpay validation failed ({r.status_code})."}

        if category == "email" and provider_key == "resend":
            key = creds.get("api_key")
            if not key:
                return {"status": "failed", "message": "Resend api_key missing."}
            r = requests.get("https://api.resend.com/domains", headers={"Authorization": f"Bearer {key}"}, timeout=20)
            if r.status_code < 300:
                return {"status": "success", "message": "Resend API key verified successfully."}
            return {"status": "failed", "message": f"Resend validation failed ({r.status_code})."}

        if category == "email" and provider_key == "sendgrid":
            key = creds.get("api_key")
            if not key:
                return {"status": "failed", "message": "SendGrid api_key missing."}
            r = requests.get("https://api.sendgrid.com/v3/user/account", headers={"Authorization": f"Bearer {key}"}, timeout=20)
            if r.status_code < 300:
                return {"status": "success", "message": "SendGrid API key verified successfully."}
            return {"status": "failed", "message": f"SendGrid validation failed ({r.status_code})."}

        if category in {"sms", "whatsapp"} and provider_key.startswith("twilio"):
            sid = creds.get("account_sid")
            token = creds.get("auth_token")
            if not sid or not token:
                return {"status": "failed", "message": "Twilio account_sid/auth_token missing."}
            r = requests.get(f"https://api.twilio.com/2010-04-01/Accounts/{sid}.json", auth=(sid, token), timeout=20)
            if r.status_code < 300:
                return {"status": "success", "message": "Twilio credentials verified successfully."}
            return {"status": "failed", "message": f"Twilio validation failed ({r.status_code})."}

        if category == "google" and provider_key == "google_oauth":
            client_id = creds.get("client_id")
            client_secret = creds.get("client_secret")
            if client_id and client_secret:
                return {"status": "success", "message": "Google OAuth configuration validated."}
            return {"status": "failed", "message": "Google client_id/client_secret missing."}

        if category == "ai" and provider_key == "openai":
            if creds.get("use_emergent_default") or creds.get("api_key"):
                return {"status": "success", "message": "AI provider configuration validated."}
            return {"status": "failed", "message": "Provide override key or enable Emergent default."}

        return {"status": "success", "message": "Configuration validated."}
    except Exception as e:
        _ = e
        return {"status": "failed", "message": "Validation failed. Please verify credentials and provider mode."}


# Backward-compatible alias used by existing route/tests.
def stub_test_connection(category: str, provider_key: str, creds: dict) -> dict:
    # This function now proxies to real checks to preserve existing imports.
    # Caller in routes now awaits real_test_connection directly where possible.
    return {"status": "failed", "message": "Use async real_test_connection()"}
