import os, sys, uuid, asyncio
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import requests
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from motor.motor_asyncio import AsyncIOMotorClient
from pymongo import MongoClient
import routes.billing_routes as billing_module
from routes.billing_routes import refund_payment, RefundInput
from integration_engine import PaymentGatewayManager

API=os.getenv("REACT_APP_BACKEND_URL","http://localhost:8001").rstrip("/")+"/api"
PASSWORD=os.getenv("TEST_USER_PASSWORD","MediGenie@Test2026!")
RUN_MARKER=f"P8QA-{uuid.uuid4().hex}"

def _remove_test_billing(sync_db, flt):
    ids=[row["invoice_id"] for row in sync_db.invoices.find(flt,{"invoice_id":1,"_id":0})]
    if ids:
        sync_db.payment_refunds.delete_many({"invoice_id":{"$in":ids}}); sync_db.invoice_receipts.delete_many({"invoice_id":{"$in":ids}})
        sync_db.payments.delete_many({"invoice_id":{"$in":ids}}); sync_db.invoices.delete_many({"invoice_id":{"$in":ids}})

@pytest.fixture(scope="module",autouse=True)
def clean_phase8_records_and_restore_template():
    client=MongoClient(os.environ["MONGO_URL"]); sync_db=client[os.environ["DB_NAME"]]
    admin=sync_db.users.find_one({"email":"clinicadmin1@medigenie.in"},{"clinic_id":1}) or {}; cid=admin.get("clinic_id")
    original=sync_db.invoice_templates.find_one({"clinic_id":cid}) if cid else None
    _remove_test_billing(sync_db,{"items.description":{"$regex":"^(Phase8 |QA billing$|P8QA-)"}})
    yield
    _remove_test_billing(sync_db,{"items.description":{"$regex":f"^{RUN_MARKER}"}})
    if cid:
        if original: original.pop("_id",None); sync_db.invoice_templates.replace_one({"clinic_id":cid},original,upsert=True)
        else: sync_db.invoice_templates.delete_one({"clinic_id":cid})
    client.close()

def auth():
    r=requests.post(f"{API}/auth/login",json={"email":"clinicadmin1@medigenie.in","password":PASSWORD},timeout=15)
    assert r.status_code==200,r.text
    return {"Authorization":f"Bearer {r.json()['token']}"}

def patient(headers):
    r=requests.get(f"{API}/clinic/patients-x",headers=headers,timeout=15); assert r.status_code==200,r.text
    body=r.json(); return (body.get("items") if isinstance(body,dict) else body)[0]

def invoice(headers, patient_id, amount=100):
    marker=uuid.uuid4().hex
    r=requests.post(f"{API}/billing/invoices",headers=headers,json={"patient_id":patient_id,"idempotency_key":f"invoice-{marker}","items":[{"description":f"{RUN_MARKER} {marker}","quantity":1,"unit_price":amount,"tax_rate":18,"tax_type":"cgst_sgst","hsn_sac":"9993"}]},timeout=15)
    assert r.status_code==200,r.text; return r.json()

def test_template_snapshot_gst_minor_units_and_invoice_idempotency():
    h=auth(); p=patient(h); marker=uuid.uuid4().hex
    saved=requests.put(f"{API}/billing/template",headers=h,json={"legal_name":"Phase 8 Clinic","gstin":"29ABCDE1234F1Z5","country_code":"IN","currency":"INR","invoice_prefix":"P8","default_tax_mode":"cgst_sgst","default_tax_rate":18},timeout=15)
    assert saved.status_code==200,saved.text
    assert saved.json()["default_tax_rate"]==18
    payload={"patient_id":p["patient_id"],"idempotency_key":f"invoice-{marker}","items":[{"description":f"{RUN_MARKER} GST consultation","quantity":1,"unit_price":100.005,"hsn_sac":"9993"}]}
    first=requests.post(f"{API}/billing/invoices",headers=h,json=payload,timeout=15); second=requests.post(f"{API}/billing/invoices",headers=h,json=payload,timeout=15)
    assert first.status_code==second.status_code==200,(first.text,second.text)
    a,b=first.json(),second.json(); assert a["invoice_id"]==b["invoice_id"]
    assert a["total_minor"]==11801 and a["items"][0]["cgst_minor"]==900 and a["items"][0]["sgst_minor"]==900
    assert a["branch_id"] and a["template_snapshot"]["gstin"]=="29ABCDE1234F1Z5"

def test_concurrent_collection_idempotent_receipt_and_refund():
    h=auth(); inv=invoice(h,patient(h)["patient_id"],100); idem=f"payment-{uuid.uuid4().hex}"
    issued=requests.post(f"{API}/billing/invoices/{inv['invoice_id']}/issue",headers=h,timeout=15)
    assert issued.status_code==200,issued.text
    def pay(): return requests.post(f"{API}/billing/invoices/{inv['invoice_id']}/payments",headers=h,json={"amount":118,"method":"cash","idempotency_key":idem},timeout=20)
    with ThreadPoolExecutor(max_workers=2) as pool: results=list(pool.map(lambda _:pay(),range(2)))
    assert sorted(r.status_code for r in results) in ([200,200],[200,409]),[r.text for r in results]
    detail=requests.get(f"{API}/billing/invoices/{inv['invoice_id']}",headers=h,timeout=15).json()
    assert detail["invoice"]["paid_minor"]==11800 and detail["invoice"]["balance_minor"]==0 and len(detail["payments"])==1 and len(detail["receipts"])==1
    payment=detail["payments"][0]; refund_key=f"refund-{uuid.uuid4().hex}"
    def refund(): return requests.post(f"{API}/billing/payments/{payment['payment_id']}/refund",headers=h,json={"amount":20,"reason":"Phase 8 acceptance refund","idempotency_key":refund_key},timeout=20)
    with ThreadPoolExecutor(max_workers=2) as pool: refunds=list(pool.map(lambda _:refund(),range(2)))
    assert sorted(r.status_code for r in refunds) in ([200,200],[200,409]),[r.text for r in refunds]
    current=requests.get(f"{API}/billing/invoices/{inv['invoice_id']}",headers=h,timeout=15).json()["invoice"]
    assert current["paid_minor"]==9800 and current["refunded_minor"]==2000

def test_cancel_unpaid_and_reject_paid_cancel_or_wrong_currency_order():
    h=auth(); inv=invoice(h,patient(h)["patient_id"],50)
    bad=requests.post(f"{API}/billing/payments/create-order",headers=h,json={"invoice_id":inv["invoice_id"],"currency":"USD","idempotency_key":f"order-{uuid.uuid4().hex}"},timeout=15)
    assert bad.status_code==422,bad.text
    cancelled=requests.post(f"{API}/billing/invoices/{inv['invoice_id']}/cancel",headers=h,json={"reason":"Phase 8 cancellation test"},timeout=15)
    assert cancelled.status_code==200,cancelled.text
    collect=requests.post(f"{API}/billing/invoices/{inv['invoice_id']}/payments",headers=h,json={"amount":1,"method":"cash"},timeout=15)
    assert collect.status_code==409,collect.text

def test_concurrent_online_refunds_reserve_before_single_provider_call(monkeypatch):
 async def scenario():
    client=AsyncIOMotorClient(os.environ["MONGO_URL"])
    isolated_db=client[os.environ["DB_NAME"]]
    monkeypatch.setattr(billing_module,"db",isolated_db)
    async def no_audit(**kwargs): return None
    monkeypatch.setattr(billing_module,"log_audit",no_audit)
    marker=uuid.uuid4().hex; cid=f"qa-clinic-{marker}"; pid=f"pay-{marker}"; iid=f"inv-{marker}"
    await isolated_db.payments.insert_one({"payment_id":pid,"clinic_id":cid,"invoice_id":iid,"patient_id":"p","amount_minor":10000,"currency":"INR","amount":100,"method":"online","transaction_reference":"pay_provider","status":"Success"})
    await isolated_db.invoices.insert_one({"invoice_id":iid,"clinic_id":cid,"invoice_number":f"QA-{marker}","paid_minor":10000,"balance_minor":0,"refunded_minor":0,"total_minor":10000,"currency":"INR","status":"Paid"})
    calls=[]
    async def provider(**kwargs): calls.append(kwargs); return {"status":"processed","provider_refund_id":f"rfnd-{len(calls)}"}
    monkeypatch.setattr(PaymentGatewayManager,"refund_razorpay_payment",provider)
    user={"clinic_id":cid,"user_id":f"user-{marker}"}
    async def run(n):
        try:return await refund_payment(pid,RefundInput(amount=80,reason="Concurrent online refund",idempotency_key=f"refund-{marker}-{n}"),user)
        except Exception as e:return e
    results=await asyncio.gather(run(1),run(2))
    assert len(calls)==1,results
    payment=await isolated_db.payments.find_one({"payment_id":pid},{"_id":0}); invoice=await isolated_db.invoices.find_one({"invoice_id":iid},{"_id":0})
    assert payment["refunded_minor"]==8000 and payment.get("pending_refund_minor",0)==0
    assert invoice["paid_minor"]==2000 and invoice.get("pending_refund_minor",0)==0
    await isolated_db.payment_refunds.delete_many({"clinic_id":cid}); await isolated_db.payments.delete_one({"payment_id":pid}); await isolated_db.invoices.delete_one({"invoice_id":iid})
    client.close()
 asyncio.run(scenario())
