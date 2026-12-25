"""Focused Phase 6 API contract tests. Requires the coordinated integration test service."""
import os, uuid
from concurrent.futures import ThreadPoolExecutor
import requests

API=os.environ.get("REACT_APP_BACKEND_URL","http://localhost:8001").rstrip("/")+"/api"
PW=os.environ.get("TEST_USER_PASSWORD","MediGenie@Test2026!")

def login(email):
    return requests.post(f"{API}/auth/login",json={"email":email,"password":PW},timeout=15)

def admin_headers():
    r=login("superadmin1@medigenie.in"); assert r.status_code==200,r.text
    return {"Authorization":f"Bearer {r.json()['token']}"}

def active_clinic_id(headers):
    response=requests.get(f"{API}/admin/clinics",headers=headers,timeout=15)
    assert response.status_code==200,response.text
    clinics=response.json(); assert isinstance(clinics,list) and clinics,"No authoritative clinic fixture available"
    clinic=next((row for row in clinics if row.get("status") in (None,"active") and not row.get("deleted_at")),None)
    assert clinic and clinic.get("clinic_id"),f"No active clinic in fixture: {clinics}"
    return clinic["clinic_id"]

def test_platform_ledger_is_admin_only_and_minor_unit_based():
    h=admin_headers(); clinic_id=active_clinic_id(h); suffix=uuid.uuid4().hex[:8]
    package=requests.post(f"{API}/admin/platform-billing/packages",headers=h,json={"name":f"Phase6 {suffix}","monthly_amount":1000.005,"yearly_amount":10000,"tax_percent":18,"due_days":10},timeout=15)
    assert package.status_code==200,package.text
    clinic=login("clinicadmin1@medigenie.in"); assert clinic.status_code==200
    denied=requests.get(f"{API}/admin/platform-billing/invoices",headers={"Authorization":f"Bearer {clinic.json()['token']}"},timeout=15)
    assert denied.status_code==403
    inv=requests.post(f"{API}/admin/platform-billing/invoices",headers=h,json={"clinic_id":clinic_id,"invoice_type":"maintenance","description":f"Phase 6 QA {suffix}","amount":100.005,"tax_percent":18},timeout=15)
    assert inv.status_code==200,inv.text; body=inv.json()
    assert body["subtotal_minor"]==10001 and body["tax_minor"]==1800 and body["total_minor"]==11801
    assert "patient_id" not in body and body["platform_invoice_id"].startswith("pbinv")

def test_generation_is_idempotent_under_concurrency_and_numbers_unique():
    h=admin_headers(); run_on="2098-01-01"
    def run(): return requests.post(f"{API}/admin/platform-billing/generate?run_on={run_on}",headers=h,timeout=30)
    with ThreadPoolExecutor(max_workers=2) as pool: responses=list(pool.map(lambda _:run(),range(2)))
    assert all(r.status_code==200 for r in responses),[r.text for r in responses]
    rows=requests.get(f"{API}/admin/platform-billing/invoices",headers=h,timeout=15).json()
    keys=[x["idempotency_key"] for x in rows if x.get("idempotency_key") and x.get("period_start")==run_on]
    numbers=[x["invoice_number"] for x in rows]
    assert len(keys)==len(set(keys)); assert len(numbers)==len(set(numbers))

def test_payment_reference_and_allocation_are_concurrency_safe():
    h=admin_headers(); clinic_id=active_clinic_id(h); suffix=uuid.uuid4().hex[:8]
    created=requests.post(f"{API}/admin/platform-billing/invoices",headers=h,json={"clinic_id":clinic_id,"invoice_type":"setup","description":f"Allocation QA {suffix}","amount":100},timeout=15)
    assert created.status_code==200,created.text; inv=created.json()
    payload={"amount":75,"method":"bank_transfer","reference":f"qa-{suffix}","proof":"receipt://qa"}
    def pay(): return requests.post(f"{API}/admin/platform-billing/invoices/{inv['platform_invoice_id']}/payments",headers=h,json=payload,timeout=20)
    with ThreadPoolExecutor(max_workers=2) as pool: responses=list(pool.map(lambda _:pay(),range(2)))
    assert sorted(r.status_code for r in responses)==[200,409]
    current=next(x for x in requests.get(f"{API}/admin/platform-billing/invoices",headers=h,timeout=15).json() if x["platform_invoice_id"]==inv["platform_invoice_id"])
    assert current["paid_minor"]==7500 and current["balance_due_minor"]==2500

def test_manual_invoice_rejects_unknown_clinic_and_refund_reverses_allocation_once():
    h=admin_headers(); clinic_id=active_clinic_id(h); suffix=uuid.uuid4().hex[:8]
    missing=requests.post(f"{API}/admin/platform-billing/invoices",headers=h,json={"clinic_id":f"missing-{suffix}","invoice_type":"setup","description":"Must reject","amount":100},timeout=15)
    assert missing.status_code==404
    created=requests.post(f"{API}/admin/platform-billing/invoices",headers=h,json={"clinic_id":clinic_id,"invoice_type":"setup","description":f"Refund QA {suffix}","amount":100},timeout=15)
    assert created.status_code==200,created.text; inv=created.json()
    pay=requests.post(f"{API}/admin/platform-billing/invoices/{inv['platform_invoice_id']}/payments",headers=h,json={"amount":100,"method":"bank_transfer","reference":f"pay-{suffix}"},timeout=15)
    assert pay.status_code==200,pay.text; payment_id=pay.json()["platform_payment_id"]
    refund_payload={"amount":40,"reason":"QA offline reversal","reference":f"refund-{suffix}"}
    def refund(): return requests.post(f"{API}/admin/platform-billing/payments/{payment_id}/refunds",headers=h,json=refund_payload,timeout=20)
    with ThreadPoolExecutor(max_workers=2) as pool: responses=list(pool.map(lambda _:refund(),range(2)))
    assert sorted(r.status_code for r in responses)==[200,409]
    current=next(x for x in requests.get(f"{API}/admin/platform-billing/invoices",headers=h,timeout=15).json() if x["platform_invoice_id"]==inv["platform_invoice_id"])
    assert current["paid_minor"]==6000 and current["balance_due_minor"]==4000 and current["status"]=="partially_paid"
