"""Independent Phase 8 adversarial acceptance checks.

Production code is intentionally not imported or modified. Fixtures are isolated
with UUIDs and removed after each test.
"""
import os
import uuid

import requests
from pymongo import MongoClient


API = os.getenv("REACT_APP_BACKEND_URL", "http://localhost:8001").rstrip("/") + "/api"
PASSWORD = os.getenv("TEST_USER_PASSWORD", "MediGenie@Test2026!")


def _login(email):
    response = requests.post(f"{API}/auth/login", json={"email": email, "password": PASSWORD}, timeout=15)
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['token']}"}


def _db():
    client = MongoClient(os.getenv("MONGO_URL", "mongodb://localhost:27017"))
    return client, client[os.getenv("DB_NAME", "medigenie")]


def _patient(headers):
    response = requests.get(f"{API}/clinic/patients-x", headers=headers, timeout=15)
    assert response.status_code == 200, response.text
    body = response.json()
    return (body.get("items") if isinstance(body, dict) else body)[0]


def _invoice(headers, patient_id):
    marker = uuid.uuid4().hex
    response = requests.post(f"{API}/billing/invoices", headers=headers, json={
        "patient_id": patient_id,
        "idempotency_key": f"qa-invoice-{marker}",
        "items": [{"description": f"QA {marker}", "quantity": 1, "unit_price": 10, "tax_rate": 0}],
    }, timeout=15)
    assert response.status_code == 200, response.text
    return response.json()


def test_phase8_tenant_rbac_proof_receipt_and_audit_boundaries():
    client, db = _db()
    admin1 = _login("clinicadmin1@medigenie.in")
    admin2 = _login("clinicadmin2@medigenie.in")
    patient_headers = _login("patient1@medigenie.in")
    inv = _invoice(admin1, _patient(admin1)["patient_id"])
    invoice_id = inv["invoice_id"]
    try:
        issued = requests.post(f"{API}/billing/invoices/{invoice_id}/issue", headers=admin1, timeout=15)
        assert issued.status_code == 200, issued.text
        denied_create = requests.post(f"{API}/billing/invoices", headers=patient_headers, json={
            "patient_id": inv["patient_id"], "idempotency_key": f"deny-{uuid.uuid4().hex}",
            "items": [{"description": "forbidden", "quantity": 1, "unit_price": 1}],
        }, timeout=15)
        assert denied_create.status_code == 403, denied_create.text

        assert requests.get(f"{API}/billing/invoices/{invoice_id}", headers=admin2, timeout=15).status_code == 403
        cross_collect = requests.post(f"{API}/billing/invoices/{invoice_id}/payments", headers=admin2,
            json={"amount": 1, "method": "cash", "idempotency_key": f"cross-{uuid.uuid4().hex}"}, timeout=15)
        assert cross_collect.status_code == 404, cross_collect.text

        bad_proof = requests.post(f"{API}/billing/invoices/{invoice_id}/payments", headers=admin1,
            json={"amount": 1, "method": "cash", "proof_url": "http://unsafe.example/proof",
                  "idempotency_key": f"proof-{uuid.uuid4().hex}"}, timeout=15)
        assert bad_proof.status_code == 422, bad_proof.text
        unchanged = requests.get(f"{API}/billing/invoices/{invoice_id}", headers=admin1, timeout=15).json()["invoice"]
        assert unchanged["paid_minor"] == 0 and unchanged["balance_minor"] == unchanged["total_minor"]

        paid = requests.post(f"{API}/billing/invoices/{invoice_id}/payments", headers=admin1,
            json={"amount": 10, "method": "cash", "proof_url": "receipt://protected/qa",
                  "idempotency_key": f"pay-{uuid.uuid4().hex}"}, timeout=15)
        assert paid.status_code == 200, paid.text
        receipt = paid.json()["receipt"]
        assert receipt["clinic_id"] == inv["clinic_id"] and receipt["invoice_id"] == invoice_id
        assert requests.get(f"{API}/billing/receipts/{receipt['receipt_id']}", headers=admin2, timeout=15).status_code == 403
        assert db.audit_logs.count_documents({"clinic_id": inv["clinic_id"], "action": "payment_record",
                                               "entity_id": paid.json()["payment_id"]}) == 1
    finally:
        db.audit_logs.delete_many({"entity_id": {"$in": [invoice_id]}})
        db.invoice_receipts.delete_many({"invoice_id": invoice_id})
        db.payment_refunds.delete_many({"invoice_id": invoice_id})
        db.payments.delete_many({"invoice_id": invoice_id})
        db.invoices.delete_many({"invoice_id": invoice_id})
        client.close()
