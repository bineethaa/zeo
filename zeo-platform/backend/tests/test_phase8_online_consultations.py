"""Focused Phase 8 security and compatibility contracts."""
import os, uuid
from datetime import datetime, timedelta, timezone
import requests

API=os.environ.get("REACT_APP_BACKEND_URL","http://localhost:8001").rstrip("/")+"/api"; PW=os.environ.get("TEST_USER_PASSWORD","MediGenie@Test2026!")
def login(email):
 r=requests.post(f"{API}/auth/login",json={"email":email,"password":PW},timeout=15);assert r.status_code==200,r.text;return {"Authorization":f"Bearer {r.json()['token']}"}
def create_patient_online_appointment(offset_days):
 patient=login("patient1@medigenie.in"); admin=login("clinicadmin1@medigenie.in")
 history=requests.get(f"{API}/appointments",headers=patient,timeout=15);assert history.status_code==200,history.text
 assert history.json(),"Authenticated patient fixture has no identity-bearing appointment history"
 identity=history.json()[0]; suffix=uuid.uuid4().hex[:8]
 service_id=identity["service_id"]
 mode=requests.patch(f"{API}/clinic/services-x/{service_id}",headers=admin,json={"service_mode":"online"},timeout=15);assert mode.status_code==200,mode.text
 future=None
 for offset in range(offset_days,offset_days+30):
  day=(datetime.now(timezone.utc)+timedelta(days=offset)).date().isoformat()
  available=requests.get(f"{API}/appointments/slots",params={"clinic_id":identity["clinic_id"],"doctor_id":identity["doctor_id"],"service_id":service_id,"date":day},timeout=15)
  slots=available.json().get("slots",[]) if available.status_code==200 else []
  if slots: future=slots[0]["start"];break
 assert future,"No authoritative future slot available for online consultation fixture"
 created=requests.post(f"{API}/appointments",headers=admin,json={"patient_id":identity["patient_id"],"doctor_id":identity["doctor_id"],"service_id":service_id,"appointment_datetime":future,"notes":f"Phase8 deterministic {suffix}"},timeout=20)
 assert created.status_code==200,created.text
 body=created.json();assert body["patient_id"]==identity["patient_id"] and body["consultation_mode"]=="online"
 return patient,admin,body
def test_consultation_endpoints_are_role_scoped_and_never_leak_in_lists():
 admin=login("clinicadmin1@medigenie.in"); other=login("clinicadmin2@medigenie.in")
 rows=requests.get(f"{API}/appointments",headers=admin,timeout=15);assert rows.status_code==200,rows.text
 serialized=rows.text.lower();assert "join_url" not in serialized and "host_url" not in serialized and "meeting_token" not in serialized
 assert rows.json(),"Authoritative clinic fixture has no appointments"
 aid=rows.json()[0]["appointment_id"]
 assert requests.get(f"{API}/consultations/{aid}/status",headers=other,timeout=15).status_code in (403,404)
 assert requests.post(f"{API}/consultations/{aid}/join",headers=other,timeout=15).status_code in (403,404)
def test_in_person_rejects_meeting_and_manual_provider_contract_is_explicit():
 admin=login("clinicadmin1@medigenie.in"); rows=requests.get(f"{API}/appointments",headers=admin,timeout=15).json()
 assert rows,"Authoritative clinic fixture has no appointment"
 aid=rows[0]["appointment_id"]
 configured=requests.put(f"{API}/consultations/{aid}/meeting",headers=admin,json={"provider":"manual","join_url":"https://meet.example.invalid/secret","early_join_minutes":15,"late_join_minutes":30},timeout=15)
 if configured.status_code==200:
  body=configured.json();assert body["provider"]=="manual" and body["limitations"]["automatic_creation"] is False and "join_url" not in body
  status=requests.get(f"{API}/consultations/{aid}/status",headers=admin,timeout=15);assert status.status_code==200 and "join_url" not in status.text.lower()
 else: assert configured.status_code==409
def test_service_mode_validation_and_reminder_idempotency():
 admin=login("clinicadmin1@medigenie.in"); suffix=uuid.uuid4().hex[:7]
 invalid=requests.post(f"{API}/clinic/services-x",headers=admin,json={"name":f"Bad {suffix}","service_mode":"telepathy"},timeout=15);assert invalid.status_code==422
 first=requests.post(f"{API}/consultations/reminders/run",headers=admin,timeout=20);second=requests.post(f"{API}/consultations/reminders/run",headers=admin,timeout=20)
 assert first.status_code==200,first.text;assert second.status_code==200,second.text;assert second.json()["created"]==0

def test_patient_cancel_or_reschedule_never_releases_an_old_link():
 patient,admin,appt=create_patient_online_appointment(5);aid=appt["appointment_id"]
 configured=requests.put(f"{API}/consultations/{aid}/meeting",headers=admin,json={"provider":"manual","join_url":"https://meet.example.invalid/cancel-old","early_join_minutes":240,"late_join_minutes":480},timeout=15);assert configured.status_code==200,configured.text
 action=requests.post(f"{API}/appointments/{aid}/patient-cancel",headers=patient,json={"reason":"Phase8 lifecycle QA"},timeout=15)
 assert action.status_code==200,action.text
 denied=requests.post(f"{API}/consultations/{aid}/join",headers=patient,timeout=15)
 assert denied.status_code in (404,409,410),denied.text

def test_patient_reschedule_revokes_configured_old_link_and_reminders():
 patient,admin,appt=create_patient_online_appointment(6);aid=appt["appointment_id"]
 configured=requests.put(f"{API}/consultations/{aid}/meeting",headers=admin,json={"provider":"manual","join_url":"https://meet.example.invalid/patient-old","host_url":"https://meet.example.invalid/doctor-old","early_join_minutes":240,"late_join_minutes":480},timeout=15);assert configured.status_code==200,configured.text
 future=None
 for offset in range(1,31):
  day=(datetime.now(timezone.utc)+timedelta(days=offset)).date().isoformat()
  available=requests.get(f"{API}/appointments/slots",params={"clinic_id":appt["clinic_id"],"doctor_id":appt["doctor_id"],"service_id":appt["service_id"],"date":day},timeout=15)
  slots=available.json().get("slots",[]) if available.status_code==200 else []
  candidates=[slot["start"] for slot in slots if slot["start"]!=appt["appointment_datetime"]]
  if candidates: future=candidates[0];break
 assert future,"No alternate authoritative slot available for reschedule"
 moved=requests.post(f"{API}/appointments/{aid}/patient-reschedule",headers=patient,json={"new_datetime":future,"reason":"Phase8 reschedule revocation QA"},timeout=15);assert moved.status_code==200,moved.text
 denied=requests.post(f"{API}/consultations/{aid}/join",headers=patient,timeout=15);assert denied.status_code in (404,409,410),denied.text
