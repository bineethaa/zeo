import os
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "http://0.0.0.0:8001").rstrip("/")
PASSWORD = "MediGenie@Test2026!"
CLINIC_ADMIN = "clinicadmin1@medigenie.in"
SUPER_ADMIN = "superadmin1@medigenie.in"
RECEPTIONIST = "receptionist1@medigenie.in"
DOCTOR = "doctor1@medigenie.in"

def login(email):
    r = requests.post(f"{BASE_URL}/api/auth/login", json={"email": email, "password": PASSWORD})
    r.raise_for_status()
    return r.json()["token"]

ca_token = login(CLINIC_ADMIN)
rec_token = login(RECEPTIONIST)
doc_token = login(DOCTOR)
sa_token = login(SUPER_ADMIN)

ca_headers = {"Authorization": f"Bearer {ca_token}"}
rec_headers = {"Authorization": f"Bearer {rec_token}"}
doc_headers = {"Authorization": f"Bearer {doc_token}"}
sa_headers = {"Authorization": f"Bearer {sa_token}"}

print("1. Creating patient")
p_resp = requests.post(f"{BASE_URL}/api/clinic/patients", json={
    "name": "Test Workflow Patient",
    "phone": "9998887776",
    "gender": "Male"
}, headers=ca_headers)
p_resp.raise_for_status()
patient_id = p_resp.json()["patient_id"]

print("2. Getting doctor ID")
doc_resp = requests.get(f"{BASE_URL}/api/auth/me", headers=doc_headers)
doctor_user_id = doc_resp.json()["user_id"]

d_list = requests.get(f"{BASE_URL}/api/clinic/doctors", headers=ca_headers)
doctor_id = next(d["doctor_id"] for d in d_list.json() if d["user_id"] == doctor_user_id)

print("3. Booking Appointment (Reception)")
s_list = requests.get(f"{BASE_URL}/api/clinic/services", headers=ca_headers)
service_id = s_list.json()[0]["service_id"]
a_resp = requests.post(f"{BASE_URL}/api/appointments", json={
    "patient_id": patient_id,
    "doctor_id": doctor_id,
    "service_id": service_id,
    "appointment_datetime": "2026-10-10T10:00:00Z"
}, headers=rec_headers)
a_resp.raise_for_status()
appt_id = a_resp.json()["appointment_id"]

print("4. Reception checks in patient")
c_resp = requests.post(f"{BASE_URL}/api/clinic/appointments-x/{appt_id}/check-in", headers=rec_headers)
c_resp.raise_for_status()

enc_resp = requests.get(f"{BASE_URL}/api/encounters", headers=ca_headers)
enc_list = enc_resp.json()
encounter = next(e for e in enc_list if e["appointment_id"] == appt_id)
assert encounter["status"] == "waiting_for_doctor"
enc_id = encounter["encounter_id"]
print("Encounter created on check-in:", enc_id)

print("5. Doctor opens encounter (starts it)")
start_resp = requests.post(f"{BASE_URL}/api/encounters", json={
    "patient_id": patient_id,
    "doctor_id": doctor_id,
    "appointment_id": appt_id
}, headers=doc_headers)
start_resp.raise_for_status()
assert start_resp.json()["status"] == "in_consultation"
print("Encounter status changed to in_consultation")

print("6. Doctor creates Treatment Chain")
tc_resp = requests.post(f"{BASE_URL}/api/treatment-chains", json={
    "patient_id": patient_id,
    "primary_doctor_id": doctor_id,
    "title": "Test Chain Workflow"
}, headers=doc_headers)
tc_resp.raise_for_status()
chain_id = tc_resp.json()["chain_id"]

print("7. Doctor closes encounter")
close_resp = requests.patch(f"{BASE_URL}/api/encounters/{enc_id}", json={
    "status": "Completed",
    "treatment_chain_id": chain_id,
    "chief_complaint": "Completed"
}, headers=doc_headers)
close_resp.raise_for_status()

print("8. Receptionist creates invoice")
inv_resp = requests.post(f"{BASE_URL}/api/billing/invoices", json={
    "patient_id": patient_id,
    "appointment_id": appt_id,
    "encounter_id": enc_id,
    "items": [{"description": "Consultation", "quantity": 1, "unit_price": 500}]
}, headers=rec_headers)
inv_resp.raise_for_status()
inv_id = inv_resp.json()["invoice_id"]

print("9. Receptionist collects payment")
pay_resp = requests.post(f"{BASE_URL}/api/billing/invoices/{inv_id}/payments", json={
    "amount": 500,
    "method": "Cash"
}, headers=rec_headers)
pay_resp.raise_for_status()

print("10. Super Admin checks clinic encounters")
clinic_id = encounter["clinic_id"]
sa_resp = requests.get(f"{BASE_URL}/api/admin/encounters?clinic_id={clinic_id}", headers=sa_headers)
sa_resp.raise_for_status()
assert any(e["encounter_id"] == enc_id for e in sa_resp.json())

print("SUCCESS: End to end workflow completed!")
