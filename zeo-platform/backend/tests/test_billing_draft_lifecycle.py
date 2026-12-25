"""Focused regression coverage for editable draft invoices and finalization locks."""
import asyncio
import sys
from types import ModuleType, SimpleNamespace

import pytest
from fastapi import HTTPException

# The focused unit tests do not call Stripe. Keep the optional provider SDK from
# preventing import in lightweight developer/test environments.
sys.modules.setdefault("stripe", SimpleNamespace())
if "integration_engine" not in sys.modules:
    integration_stub = ModuleType("integration_engine")
    integration_stub.PaymentGatewayManager = type(
        "PaymentGatewayManager", (), {"ZERO_DECIMAL_CURRENCIES": set()}
    )
    sys.modules["integration_engine"] = integration_stub

from routes import billing_routes as billing


class InvoiceCollection:
    def __init__(self, status="Draft"):
        self.row = {
            "invoice_id": "inv_a", "clinic_id": "clinic_a", "patient_id": "patient_a",
            "appointment_id": "appt_a", "status": status, "paid_minor": 0,
            "total_minor": 50000, "currency": "INR", "activity": [],
        }

    async def find_one_and_update(self, query, update, projection=None, return_document=None):
        if self.row["invoice_id"] != query.get("invoice_id") or self.row["clinic_id"] != query.get("clinic_id"):
            return None
        if "status" in query and self.row["status"] != query["status"]:
            return None
        if "paid_minor" in query and self.row["paid_minor"] != query["paid_minor"]:
            return None
        self.row.update(update.get("$set", {}))
        if "$push" in update:
            self.row["activity"].append(update["$push"]["activity"])
        return dict(self.row)

    async def find_one(self, query, projection=None):
        if self.row["invoice_id"] == query.get("invoice_id") and self.row["clinic_id"] == query.get("clinic_id"):
            return dict(self.row)
        return None


class AppointmentCollection:
    def __init__(self):
        self.row = {"appointment_id": "appt_a", "clinic_id": "clinic_a", "payment_status": "Draft"}

    async def update_one(self, query, update):
        if all(self.row.get(key) == value for key, value in query.items()):
            self.row.update(update["$set"])


class FakeDb:
    def __init__(self, status="Draft"):
        self.invoices = InvoiceCollection(status)
        self.appointments = AppointmentCollection()


async def no_audit(**kwargs):
    return None


def test_invoice_calculation_preserves_selected_service_price():
    item = SimpleNamespace(description="Consultation", service_id="service_a", quantity=1,
                           unit_price=450, tax_rate=0, tax_type="none", hsn_sac=None)
    result = billing._calculate_invoice([item], 0, {"default_tax_mode": "none", "default_tax_rate": 0}, "INR")
    assert result["total_minor"] == 45000
    assert result["items"][0]["service_id"] == "service_a"
    assert result["items"][0]["unit_price"] == 450


def test_empty_invoice_item_description_is_rejected():
    item = SimpleNamespace(description="  ", service_id=None, quantity=1, unit_price=10,
                           tax_rate=0, tax_type="none", hsn_sac=None)
    with pytest.raises(HTTPException) as exc:
        billing._calculate_invoice([item], 0, {"default_tax_mode": "none", "default_tax_rate": 0}, "INR")
    assert exc.value.status_code == 422


def test_draft_can_be_issued_once_and_syncs_appointment(monkeypatch):
    async def scenario():
        fake = FakeDb()
        monkeypatch.setattr(billing, "db", fake)
        monkeypatch.setattr(billing, "log_audit", no_audit)
        user = {"user_id": "reception_a", "clinic_id": "clinic_a", "role": "receptionist"}

        issued = await billing.issue_draft_invoice("inv_a", user)
        assert issued["status"] == "Issued"
        assert fake.appointments.row["payment_status"] == "Pending"

        repeated = await billing.issue_draft_invoice("inv_a", user)
        assert repeated["status"] == "Issued"

    asyncio.run(scenario())


def test_non_draft_cannot_be_finalized(monkeypatch):
    async def scenario():
        fake = FakeDb("Paid")
        monkeypatch.setattr(billing, "db", fake)
        with pytest.raises(HTTPException) as exc:
            await billing.issue_draft_invoice(
                "inv_a", {"user_id": "admin_a", "clinic_id": "clinic_a", "role": "clinic_admin"}
            )
        assert exc.value.status_code == 409

    asyncio.run(scenario())
