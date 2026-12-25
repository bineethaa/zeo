"""Webhook receivers — Iteration 5 real verification and processing."""
from fastapi import APIRouter, Request

from integration_engine import process_stripe_webhook, process_razorpay_webhook
from models import gen_id, utcnow
from db import db

router = APIRouter(prefix="/api/webhooks", tags=["webhooks"])


async def _log_event(*, provider: str, owner_type: str, owner_id: str | None,
                      payload: dict, status: str = "received"):
    doc = {
        "webhook_event_id": gen_id("webhk"),
        "provider": provider,
        "owner_type": owner_type,
        "owner_id": owner_id,
        "event_type": (payload or {}).get("type") or (payload or {}).get("event") or "unknown",
        "event_id": (payload or {}).get("id"),
        "payload": payload,
        "status": status,
        "processed_at": None,
        "error_message": None,
        "created_at": utcnow(),
    }
    await db.webhook_events.insert_one(doc.copy())
    return doc["webhook_event_id"]


async def _safe_body(req: Request) -> dict:
    try:
        return await req.json()
    except Exception:
        try:
            raw = await req.body()
            return {"raw": raw.decode("utf-8", errors="replace")[:1000]}
        except Exception:
            return {}


@router.post("/stripe/platform")
async def stripe_platform(req: Request):
    raw = await req.body()
    sig = req.headers.get("Stripe-Signature")
    return await process_stripe_webhook(owner_type="platform", clinic_id=None, raw_body=raw, signature=sig)


@router.post("/stripe/clinic/{clinic_id}")
async def stripe_clinic(clinic_id: str, req: Request):
    raw = await req.body()
    sig = req.headers.get("Stripe-Signature")
    return await process_stripe_webhook(owner_type="clinic", clinic_id=clinic_id, raw_body=raw, signature=sig)


@router.post("/razorpay/platform")
async def razorpay_platform(req: Request):
    raw = await req.body()
    sig = req.headers.get("X-Razorpay-Signature")
    return await process_razorpay_webhook(owner_type="platform", clinic_id=None, raw_body=raw, signature=sig)


@router.post("/razorpay/clinic/{clinic_id}")
async def razorpay_clinic(clinic_id: str, req: Request):
    raw = await req.body()
    sig = req.headers.get("X-Razorpay-Signature")
    return await process_razorpay_webhook(owner_type="clinic", clinic_id=clinic_id, raw_body=raw, signature=sig)


@router.post("/twilio/status")
async def twilio_status(req: Request):
    body = await _safe_body(req)
    eid = await _log_event(provider="twilio", owner_type="platform",
                            owner_id=None, payload=body, status="received")
    return {"received": True, "stubbed": False, "processed": False, "event_id": eid, "status": "received"}


@router.post("/google/calendar")
async def google_calendar(req: Request):
    body = await _safe_body(req)
    eid = await _log_event(provider="google", owner_type="platform",
                            owner_id=None, payload=body, status="received")
    return {"received": True, "stubbed": False, "processed": False, "event_id": eid, "status": "received"}
