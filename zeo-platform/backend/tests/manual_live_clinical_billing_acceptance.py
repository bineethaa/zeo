"""Continue the controlled QA write journey through clinical closure and billing."""
import json, os, uuid
from datetime import date, timedelta
import requests

BASE="https://api.medigenie.in"; SUFFIX=uuid.uuid4().hex[:8]
EMAILS={"admin":"medigenie.qa.admin.20260831@example.com","doctor":"medigenie.qa.doctor.20260831@example.com","reception":"medigenie.qa.reception.20260831@example.com"}
def call(m,p,t=None,**kw):
    h=kw.pop("headers",{}); h.update({"Authorization":f"Bearer {t}"} if t else {})
    r=requests.request(m,BASE+p,headers=h,timeout=20,**kw)
    if r.status_code>=400: raise RuntimeError(f"{m} {p}: {r.status_code} {r.text[:700]}")
    return r
def login(role):
    pw=os.environ[f"MEDIGENIE_QA_{role.upper()}_PASSWORD"]
    return call("POST","/api/auth/login",json={"email":EMAILS[role],"password":pw}).json()
def main():
    a,d,r=login("admin"),login("doctor"),login("reception"); admin,doctor,reception=a["token"],d["token"],r["token"]
    appointments=call("GET","/api/appointments",reception).json()
    appt=next(x for x in reversed(appointments) if x.get("notes")=="DEMO QA — receptionist write acceptance")
    patient,doctor_id,service=appt["patient_id"],appt["doctor_id"],appt["service_id"]
    existing=[x for x in call("GET","/api/encounters",doctor).json() if x.get("appointment_id")==appt["appointment_id"]]
    enc=existing[0] if existing else call("POST","/api/encounters",doctor,json={"appointment_id":appt["appointment_id"],"patient_id":patient,"doctor_id":doctor_id,"chain_decision":"start_new","chain_title":f"DEMO QA treatment {SUFFIX}","chain_main_problem":"Synthetic continuity acceptance","chief_complaint":"Synthetic QA complaint"}).json()
    chain=enc["treatment_chain_id"]
    vitals={"temperature_c":37.0,"pulse_bpm":72,"respiratory_rate":16,"systolic_bp":120,"diastolic_bp":80,"spo2_percent":99,"weight_kg":70}
    if str(enc.get("status","")).lower() not in ("completed","closed"):
        call("PATCH",f"/api/encounters/{enc['encounter_id']}",doctor,json={"chief_complaint":"Synthetic QA complaint","symptoms":"Synthetic test symptoms","vitals":vitals,"diagnosis":"DEMO QA — no clinical diagnosis","clinical_notes":"Synthetic record for production workflow acceptance only","status":"Completed"})
    visits=call("GET","/api/visits/today",doctor).json()
    active_walks=[x for x in visits["items"] if x.get("source")=="walk_in" and x.get("patient_id")==patient and x.get("state") in ("waiting","checked_in")]
    if active_walks:
        continued=call("POST",f"/api/visits/{active_walks[0]['visit_id']}/start-encounter",doctor,json={"chain_decision":"continue","treatment_chain_id":chain,"chief_complaint":"Synthetic continuing-treatment visit"}).json()["encounter"]
        call("PATCH",f"/api/encounters/{continued['encounter_id']}",doctor,json={"chief_complaint":"Synthetic continuing-treatment visit","vitals":vitals,"diagnosis":"DEMO QA continuity check","clinical_notes":"Existing treatment-chain acceptance","status":"Completed"})
    else:
        continued=next(x for x in call("GET","/api/encounters",doctor).json() if x.get("treatment_chain_id")==chain and not x.get("appointment_id") and x["encounter_id"]!=enc["encounter_id"])
    target=(date.today()+timedelta(days=3)).isoformat()
    slots=call("GET","/api/appointments/slots",params={"clinic_id":a["user"]["clinic_id"],"doctor_id":doctor_id,"service_id":service,"date":target}).json()["slots"]
    follow=call("POST","/api/followups",doctor,json={"patient_id":patient,"doctor_id":doctor_id,"treatment_chain_id":chain,"previous_encounter_id":enc["encounter_id"],"recommended_date":target,"reason":f"DEMO QA follow-up {SUFFIX}","notes":"Synthetic scheduled follow-up acceptance","service_id":service,"appointment_datetime":slots[0]["start"],"patient_confirmed":True,"confirmation_channel":"phone"}).json()
    pending=next(x for x in call("GET","/api/clinic/followups-x",reception).json() if x.get("status")=="pending" and x.get("doctor_id")==doctor_id)
    call("POST",f"/api/clinic/followups-x/{pending['followup_id']}/confirm",reception,json={"channel":"phone","notes":"QA recipient confirmed for synthetic conversion test"})
    converted=call("POST",f"/api/clinic/followups-x/{pending['followup_id']}/convert",reception,json={"service_id":service,"appointment_datetime":slots[1]["start"]}).json()
    invoice=call("POST","/api/billing/invoices",reception,json={"patient_id":patient,"appointment_id":appt["appointment_id"],"encounter_id":enc["encounter_id"],"items":[{"description":"DEMO QA Consultation","service_id":service,"quantity":1,"unit_price":450,"tax_rate":0}],"notes":"Synthetic billing acceptance","idempotency_key":f"qa-inv-{SUFFIX}"}).json()
    partial=call("POST",f"/api/billing/invoices/{invoice['invoice_id']}/payments",reception,json={"amount":100,"method":"cash","notes":"DEMO QA partial","idempotency_key":f"qa-pay1-{SUFFIX}"}).json()
    detail=call("GET",f"/api/billing/invoices/{invoice['invoice_id']}",admin).json(); balance=detail["invoice"]["balance_amount"]
    full=call("POST",f"/api/billing/invoices/{invoice['invoice_id']}/payments",admin,json={"amount":balance,"method":"upi","transaction_reference":f"QA-UPI-{SUFFIX}","idempotency_key":f"qa-pay2-{SUFFIX}"}).json()
    refund=call("POST",f"/api/billing/payments/{partial['payment_id']}/refund",admin,json={"amount":50,"reason":"DEMO QA refund acceptance","idempotency_key":f"qa-ref-{SUFFIX}"}).json()
    print(json.dumps({"appointment_id":appt["appointment_id"],"new_chain_id":chain,"completed_encounter_id":enc["encounter_id"],"continued_encounter_id":continued["encounter_id"],"followup_id":follow["followup_id"],"converted_appointment_id":converted["appointment_id"],"invoice_id":invoice["invoice_id"],"partial_payment_id":partial["payment_id"],"full_payment_id":full["payment_id"],"receipt_id":full["receipt"]["receipt_id"],"refund_id":refund["refund_id"]},indent=2))
if __name__=="__main__":main()
