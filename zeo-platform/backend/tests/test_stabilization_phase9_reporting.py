import os, uuid
from datetime import datetime, timezone, timedelta
import requests
import pytest
from pymongo import MongoClient

API=os.getenv("REACT_APP_BACKEND_URL","http://localhost:8001").rstrip("/")+"/api"
PASSWORD=os.getenv("TEST_USER_PASSWORD","MediGenie@Test2026!")
MARK=f"P9QA-{uuid.uuid4().hex}"

@pytest.fixture(scope="module")
def context():
    client=MongoClient(os.environ["MONGO_URL"]); db=client[os.environ["DB_NAME"]]
    login=requests.post(f"{API}/auth/login",json={"email":"clinicadmin1@medigenie.in","password":PASSWORD},timeout=15); assert login.status_code==200,login.text
    headers={"Authorization":f"Bearer {login.json()['token']}"}; user=db.users.find_one({"email":"clinicadmin1@medigenie.in"}); clinic=db.clinics.find_one({"clinic_id":user["clinic_id"]}); now=datetime.now(timezone.utc).isoformat(); day=now[:10]
    iid=f"inv-{MARK}"; payid=f"pay-{MARK}"; legacy_iid=f"legacy-{MARK}"; old_payid=f"oldpay-{MARK}"
    db.invoices.insert_one({"invoice_id":iid,"invoice_number":MARK,"clinic_id":user["clinic_id"],"branch_id":user["clinic_id"],"organization_id":clinic.get("organization_id"),"doctor_id":"doc-p9","currency":"INR","invoice_date":now,"status":"Partial","subtotal_minor":8201,"tax_minor":1800,"total_minor":10001,"paid_minor":7001,"balance_minor":3000,"discount_minor":999,"template_snapshot":{"gstin":"29ABCDE1234F1Z5","default_tax_mode":"cgst_sgst"},"items":[{"service_id":"svc-p9","description":"P9","category":"Consultation","total_minor":6000,"tax_minor":900,"cgst_minor":450,"sgst_minor":450,"igst_minor":0,"tax_type":"cgst_sgst"},{"description":"Other","category":"Other","total_minor":5000,"tax_minor":900,"cgst_minor":450,"sgst_minor":450,"igst_minor":0,"tax_type":"cgst_sgst"}]})
    db.payments.insert_one({"payment_id":payid,"invoice_id":iid,"clinic_id":user["clinic_id"],"branch_id":user["clinic_id"],"currency":"INR","amount_minor":7001,"method":"cash","status":"Success","payment_date":now})
    db.payment_refunds.insert_one({"refund_id":MARK,"payment_id":payid,"invoice_id":iid,"clinic_id":user["clinic_id"],"currency":"INR","amount_minor":1001,"status":"Completed","refunded_at":now})
    db.invoices.insert_one({"invoice_id":legacy_iid,"invoice_number":f"LEG-{MARK}","clinic_id":user["clinic_id"],"branch_id":user["clinic_id"],"currency":"INR","invoice_date":now,"status":"Partial","total_minor":70000,"paid_minor":5000,"balance_minor":65000,"items":[{"description":"Legacy consultation","service_id":"legacy-service","category":"Legacy","quantity":1,"unit_price":700,"total":700}]})
    old=(datetime.now(timezone.utc)-timedelta(days=5)).isoformat()
    db.payments.insert_one({"payment_id":old_payid,"invoice_id":legacy_iid,"clinic_id":user["clinic_id"],"branch_id":user["clinic_id"],"currency":"INR","amount_minor":5000,"method":"card","status":"Success","payment_date":old})
    db.payment_refunds.insert_one({"refund_id":f"old-{MARK}","payment_id":old_payid,"invoice_id":legacy_iid,"clinic_id":user["clinic_id"],"currency":"INR","amount_minor":1000,"status":"Completed","refunded_at":now})
    yield headers,day,user["clinic_id"]
    db.payment_refunds.delete_many({"refund_id":{"$in":[MARK,f"old-{MARK}"]}}); db.payments.delete_many({"payment_id":{"$in":[payid,old_payid]}}); db.invoices.delete_many({"invoice_id":{"$in":[iid,legacy_iid]}}); client.close()

def test_reporting_reconciles_summary_trend_dimensions_and_csv(context):
    headers,day,_=context; r=requests.get(f"{API}/clinic/reports",headers=headers,params={"start":day,"end":day},timeout=20); assert r.status_code==200,r.text; body=r.json()
    assert body["financial"]["gross_collected_minor"]-body["financial"]["refunded_minor"]==body["financial"]["net_collected_minor"]
    assert sum(x["invoiced_minor"] for x in body["breakdowns"]["service"])==body["financial"]["invoiced_minor"]
    assert any(x["id"]=="legacy-service" and x["invoiced_minor"]>=70000 for x in body["breakdowns"]["service"])
    for dimension in ("service","category"):
        assert sum(x["invoiced_minor"] for x in body["breakdowns"][dimension])==body["financial"]["invoiced_minor"]
        assert sum(x["gross_collected_minor"] for x in body["breakdowns"][dimension])==body["financial"]["gross_collected_minor"]
        assert sum(x["refunded_minor"] for x in body["breakdowns"][dimension])==body["financial"]["refunded_minor"]
        assert sum(x["net_collected_minor"] for x in body["breakdowns"][dimension])==body["financial"]["net_collected_minor"]
    assert sum(x["net_collected_minor"] for x in body["breakdowns"]["payment_method"])==body["financial"]["net_collected_minor"]
    assert any(x["id"]=="card" and x["refunded_minor"]>=1000 for x in body["breakdowns"]["payment_method"])
    assert body["trend"][0]["net_collected_minor"]==body["financial"]["net_collected_minor"]
    assert body["gst"]["applicable"] and body["gst"]["summary"]["cgst_minor"]>=900 and body["gst"]["summary"]["sgst_minor"]>=900
    assert any(row["invoice_number"]==MARK and row["gstin"]=="29ABCDE1234F1Z5" for row in body["gst"]["invoices"])
    csv=requests.get(f"{API}/clinic/reports/export.csv",headers=headers,params={"start":day,"end":day},timeout=20); assert csv.status_code==200 and "gross_collected_minor,refunded_minor,net_collected_minor" in csv.text and "breakdown:service" in csv.text and "gst_summary" in csv.text and "gst_invoice" in csv.text

def test_reporting_rejects_invalid_ranges_and_cross_tenant_branch(context):
    headers,day,_=context
    assert requests.get(f"{API}/clinic/reports",headers=headers,params={"start":"2020-01-01","end":"2022-01-01"},timeout=15).status_code==422
    assert requests.get(f"{API}/clinic/reports",headers=headers,params={"start":day,"end":day,"branch_id":"not-this-tenant"},timeout=15).status_code==403

def test_report_metadata_definitions_comparison_and_kpis(context):
    headers,day,_=context; body=requests.get(f"{API}/clinic/reports",headers=headers,params={"start":day,"end":day},timeout=20).json()
    assert body["meta"]["timezone"] and body["meta"]["currency"]=="INR"
    assert set(("invoiced","collected","outstanding")) <= set(body["meta"]["definitions"])
    assert {"invoiced_change_percent","collected_change_percent","appointments_change_percent"} <= set(body["comparison"])
    assert {"returning_patients","utilization_rate","followups_converted","treatment_chains_completed"} <= set(body["kpis"])
