"""Confirmed defects from the full-system audit; no real records or providers."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock
import pytest
from fastapi import HTTPException
from routes.clinic_routes import list_doctors, get_doctor
import integration_engine


@pytest.mark.parametrize("detail", [False, True])
def test_patient_cannot_read_staff_doctor_records(detail):
    user = {"role": "patient", "clinic_id": "c", "user_id": "p"}
    with pytest.raises(HTTPException) as error:
        asyncio.run(get_doctor("d", user) if detail else list_doctors(user))
    assert error.value.status_code == 403


@pytest.mark.parametrize("provider,payload,event_type", [
    ("razorpay", {"payload": {"payment": {"entity": {"order_id": "missing"}}}}, "payment.captured"),
    ("stripe", {"data": {"object": {"id": "missing"}}}, "payment_intent.succeeded"),
])
def test_unmatched_replay_never_reports_processed(monkeypatch, provider, payload, event_type):
    events = SimpleNamespace(find_one=AsyncMock(return_value={"status": "failed", "provider": provider,
        "event_type": event_type, "owner_type": "clinic", "owner_id": "c", "payload": payload}), update_one=AsyncMock())
    monkeypatch.setattr(integration_engine, "db", SimpleNamespace(webhook_events=events,
        payment_transactions=SimpleNamespace(find_one=AsyncMock(return_value=None))))
    with pytest.raises(ValueError, match="matching_payment_transaction_not_found"):
        asyncio.run(integration_engine.replay_webhook_event("event"))
    events.update_one.assert_not_called()
