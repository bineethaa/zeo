"""Controlled production write acceptance for the dedicated MediGenie QA clinic."""
import json, os
from datetime import date, timedelta
import requests

BASE = os.getenv("MEDIGENIE_LIVE_BASE", "https://api.medigenie.in").rstrip("")
PASSWORDS = {
    "admin": os.environ["MEDIGENIE_QA_ADMIN_PASSWORD"],
    "doctor": os.environ["MEDIGENIE_QA_DOCTOR_PASSWORD"],
    "reception": os.environ["MEDIGENIE_QA_RECEPTION_PASSWORD"],
}
EMAILS = {
    "admin": "medigenie.qa.admin.20260831@example.com",
    "doctor": "medigenie.qa.doctor.20260831@example.com",
    "reception": "medigenie.qa.reception.20260831@example.com",
}
SLUG = "medigenie-team-qa-20260831"
DEST_EMAIL = os.getenv("MEDIGENIE_QA_DEST_EMAIL", "mnjgroup31@gmail.com")
DEST_PHONE = os.getenv("MEDIGENIE_QA_DEST_PHONE", "9995663874")

def call(method, path, token=None, **kwargs):
    headers = kwargs.pop("headers", {})
    if token: headers["Authorization"] = f"Bearer {token}"
    r = requests.request(method, BASE + path, headers=headers, timeout=20, **kwargs)
    if r.status_code >= 400: raise RuntimeError(f"{method} {path}: {r.status_code} {r.text[:500]}")
    return r

def login(role):
    return call("POST", "/api/auth/login", json={"email": EMAILS[role], "password": PASSWORDS[role]}).json()

def main():
    admin_login, reception_login = login("admin"), login("reception")
    admin, reception = admin_login["token"], reception_login["token"]
    clinic = admin_login["user"]["clinic_id"]
    options = call("GET", "/api/visits/options", admin).json()
    doctor = next(x["doctor_id"] for x in options["doctors"] if x["name"] == "DEMO QA Doctor")
    service = next(x["service_id"] for x in options["services"] if x["name"] == "DEMO General Consultation")
    patient = next(x["patient_id"] for x in options["patients"] if x["name"] == "DEMO QA Portal Patient")
    schedule = [{"day_of_week": i, "is_working_day": True, "periods": [{"start_time": "09:00", "end_time": "17:00"}], "default_slot_duration": 30, "max_appointments_per_slot": 1, "buffer_minutes": 0, "online_booking_enabled": True} for i in range(7)]
    call("PUT", f"/api/clinic/doctors-x/{doctor}/schedule", admin, json=schedule)
    target = (date.today() + timedelta(days=2)).isoformat()
    slots = call("GET", "/api/appointments/slots", params={"clinic_id": clinic, "doctor_id": doctor, "service_id": service, "date": target}).json()["slots"]
    if len(slots) < 3: raise RuntimeError(f"Expected at least 3 QA slots, got {len(slots)}")
    manual = call("POST", "/api/appointments", reception, json={"patient_id": patient, "doctor_id": doctor, "service_id": service, "appointment_datetime": slots[0]["start"], "notes": "DEMO QA — receptionist write acceptance"}).json()
    public = call("POST", f"/api/appointments/public/book?slug={SLUG}", json={"doctor_id": doctor, "service_id": service, "appointment_datetime": slots[1]["start"], "patient_name": "DEMO QA Public Booking", "patient_phone": DEST_PHONE, "patient_email": DEST_EMAIL, "patient_gender": "other", "notes": "DEMO QA — public write acceptance", "consent": True}).json()
    checkin = call("POST", f"/api/visits/appointments/{manual['appointment_id']}/check-in", reception).json()
    walkin = call("POST", "/api/visits/walk-ins", reception, json={"patient_id": patient, "doctor_id": doctor, "service_id": service, "visit_reason": "DEMO QA — walk-in write acceptance"}).json()
    duplicate = requests.post(BASE + "/api/clinic/patients-x", headers={"Authorization": f"Bearer {reception}"}, json={"name": "DEMO QA Duplicate", "phone": DEST_PHONE, "email": DEST_EMAIL}, timeout=20)
    if duplicate.status_code != 409: raise RuntimeError(f"Duplicate patient was not rejected: {duplicate.status_code} {duplicate.text[:500]}")
    result = {"target_date": target, "manual_appointment_id": manual["appointment_id"], "public_appointment_id": public["appointment_id"], "checked_in_encounter_id": checkin["encounter_id"], "walk_in_visit_id": walkin["visit_id"], "duplicate_patient_status": duplicate.status_code}
    print(json.dumps(result, indent=2))

if __name__ == "__main__": main()
