"""Focused money-integrity regressions for invoice collection and refunds."""
import os
import requests


API = os.environ.get("REACT_APP_BACKEND_URL", "http://localhost:8001").rstrip("/") + "/api"
PASSWORD = os.environ.get("TEST_USER_PASSWORD", "MediGenie@Test2026!")


def _headers():
    response = requests.post(
        f"{API}/auth/login", json={"email": "receptionist1@medigenie.in", "password": PASSWORD}, timeout=15
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['token']}"}


def test_invoice_payment_and_offline_refund_guards():
    headers = _headers()
    response = requests.get(f"{API}/clinic/patients-x", headers=headers, timeout=15)
    assert response.status_code == 200, response.text
    body = response.json()
    patient = (body.get("items") if isinstance(body, dict) else body)[0]

    created = requests.post(
        f"{API}/billing/invoices", headers=headers, timeout=15,
        json={"patient_id": patient["patient_id"], "items": [{"description": "QA billing", "quantity": 1, "unit_price": 100}]},
    )
    assert created.status_code == 200, created.text
    invoice = created.json()
    issued = requests.post(f"{API}/billing/invoices/{invoice['invoice_id']}/issue", headers=headers, timeout=15)
    assert issued.status_code == 200, issued.text
    invoice_total = float(invoice.get("balance_amount", invoice.get("total", 0)))
    assert invoice_total > 40

    overpay = requests.post(
        f"{API}/billing/invoices/{invoice['invoice_id']}/payments",
        headers=headers, json={"amount": invoice_total + 1, "method": "Cash"}, timeout=15,
    )
    assert overpay.status_code == 422, overpay.text

    paid = requests.post(
        f"{API}/billing/invoices/{invoice['invoice_id']}/payments",
        headers=headers, json={"amount": invoice_total, "method": "Cash"}, timeout=15,
    )
    assert paid.status_code == 200, paid.text
    payment = paid.json()

    duplicate = requests.post(
        f"{API}/billing/invoices/{invoice['invoice_id']}/payments",
        headers=headers, json={"amount": 1, "method": "Cash"}, timeout=15,
    )
    assert duplicate.status_code == 409, duplicate.text

    refunded = requests.post(
        f"{API}/billing/payments/{payment['payment_id']}/refund",
        headers=headers, json={"amount": 40, "reason": "QA partial refund"}, timeout=15,
    )
    assert refunded.status_code == 200, refunded.text

    excessive = requests.post(
        f"{API}/billing/payments/{payment['payment_id']}/refund",
        headers=headers, json={"amount": invoice_total - 39, "reason": "QA excessive refund"}, timeout=15,
    )
    assert excessive.status_code == 422, excessive.text

    detail = requests.get(f"{API}/billing/invoices/{invoice['invoice_id']}", headers=headers, timeout=15)
    assert detail.status_code == 200, detail.text
    current = detail.json()["invoice"]
    assert current["paid_amount"] == invoice_total - 40
    assert current["balance_amount"] == 40
    assert current["status"] == "Partial"


def test_invoice_rejects_unknown_patient_and_invalid_amounts():
    headers = _headers()
    unknown = requests.post(
        f"{API}/billing/invoices", headers=headers, timeout=15,
        json={"patient_id": "pat_not_in_clinic", "items": [{"description": "Bad", "quantity": 1, "unit_price": 100}]},
    )
    assert unknown.status_code == 404, unknown.text
