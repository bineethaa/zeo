"""Explicit production QA check for replay correctness; synthetic records only."""
import asyncio
import os
import uuid
import requests
from db import db

QA_CLINIC = "clinic_7c60d53206ac"


async def main():
    assert os.environ.get("APP_ENV", "").lower() in {"prod", "production"}
    assert await db.clinics.find_one({"clinic_id": QA_CLINIC, "qa_fixture": "medigenie-team-qa-20260831"})
    suffix = uuid.uuid4().hex[:12]
    unmatched = f"qa_whev_missing_{suffix}"
    matched = f"qa_whev_match_{suffix}"
    transaction_id = f"qa_txn_{suffix}"
    order_id = f"qa_order_{suffix}"
    base = {"provider": "razorpay", "owner_type": "clinic", "owner_id": QA_CLINIC,
            "event_type": "payment.captured", "status": "failed", "verification": "verified"}
    api = os.environ.get("MEDIGENIE_INTERNAL_API", "http://127.0.0.1:8001/api").rstrip("/")
    login = requests.post(f"{api}/auth/login", json={"email": "superadmin1@medigenie.in",
        "password": os.environ["MEDIGENIE_SUPERADMIN_PASSWORD"]}, timeout=20)
    login.raise_for_status()
    headers = {"Authorization": f"Bearer {login.json()['token']}"}
    try:
        await db.webhook_events.insert_one({**base, "webhook_event_id": unmatched,
            "payload": {"payload": {"payment": {"entity": {"id": "qa_payment_missing", "order_id": "missing"}}}}})
        unmatched_response = requests.post(f"{api}/admin/webhooks/events/{unmatched}/replay", headers=headers, timeout=20)
        assert unmatched_response.status_code == 400, unmatched_response.text
        assert "matching payment transaction not found" in unmatched_response.text.lower()
        assert (await db.webhook_events.find_one({"webhook_event_id": unmatched}))["status"] == "failed"

        await db.payment_transactions.insert_one({"transaction_id": transaction_id, "provider": "razorpay",
            "owner_type": "clinic", "clinic_id": QA_CLINIC, "currency": "INR", "amount": 1,
            "status": "pending", "gateway_payload": {"order_id": order_id}, "provider_reference": order_id})
        await db.webhook_events.insert_one({**base, "webhook_event_id": matched,
            "payload": {"payload": {"payment": {"entity": {"id": f"qa_payment_{suffix}",
                "order_id": order_id, "amount": 100, "currency": "INR"}}}}})
        replayed = requests.post(f"{api}/admin/webhooks/events/{matched}/replay", headers=headers, timeout=20)
        replayed.raise_for_status()
        result = replayed.json()
        transaction = await db.payment_transactions.find_one({"transaction_id": transaction_id})
        assert result["status"] == "processed" and transaction["status"] == "succeeded"
        print("LIVE_WEBHOOK_REPLAY_PASS unmatched_failed matched_processed")
    finally:
        await db.webhook_events.delete_many({"webhook_event_id": {"$in": [unmatched, matched]}})
        await db.payment_transactions.delete_one({"transaction_id": transaction_id})


asyncio.run(main())
