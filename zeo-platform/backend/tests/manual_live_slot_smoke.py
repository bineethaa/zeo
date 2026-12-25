"""Explicit authorized live QA smoke; reads private fixture JSON from stdin."""
import os
from datetime import datetime, timedelta, timezone
import requests

import json
import sys
from pymongo import MongoClient
fixture = json.load(sys.stdin)
assert fixture["clinic_id"] == "clinic_7c60d53206ac", "Dedicated live QA clinic only"
database = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
assert database.clinics.find_one({"clinic_id": fixture["clinic_id"], "qa_fixture": "medigenie-team-qa-20260831"})
BASE = "http://localhost:8001/api"
headers = {}
for role, email in (("doctor", "doctor1"), ("reception", "receptionist1"),
                    ("admin", "clinicadmin1"), ("patient", "patient1")):
    response = requests.post(BASE + "/auth/login", json=fixture["accounts"][role], timeout=20)
    response.raise_for_status()
    headers[role] = {"Authorization": "Bearer " + response.json()["token"]}
    print(role, "login PASS")

def call(method, path, role="doctor", expected=200, **kwargs):
    response = requests.request(method, BASE + path, headers=headers[role], timeout=30, **kwargs)
    assert response.status_code == expected, (method, path, response.status_code, response.text[:300])
    return response.json()

user = call("GET", "/auth/me")
cid = user["clinic_id"]
assert cid == fixture["clinic_id"]
assert "appointments.reschedule" in call("GET", "/rbac/me/effective")["permissions"]
options = call("GET", "/visits/options")
patient = next(p for p in options["patients"] if p["patient_id"] == fixture["patients"][0])
assert database.patients.find_one({"patient_id": patient["patient_id"], "clinic_id": cid, "notifications_opt_out": True})
doctor = options["doctors"][0]
service = options["services"][0]
params = dict(clinic_id=cid, doctor_id=doctor["doctor_id"], service_id=service["service_id"])

def slots():
    return call("GET", "/appointments/slots", params=params)["slots"]

for offset in range(1, 15):
    params["date"] = (datetime.now(timezone.utc) + timedelta(days=offset)).date().isoformat()
    available = slots()
    if len(available) >= 5:
        break
else:
    raise AssertionError("No local QA availability found")

booking = dict(patient_id=patient["patient_id"], doctor_id=doctor["doctor_id"],
               service_id=service["service_id"], notes="DEMO ONLY slot scheduling HTTP smoke")
old_time = available[0]["start"]
new_time = available[2]["start"]
created = call("POST", "/appointments", role="reception", json={**booking, "appointment_datetime": old_time})
aid = created["appointment_id"]
replacement = call("POST", f"/clinic/appointments-x/{aid}/reschedule", role="doctor",
                   json={"new_datetime": new_time, "reason": "DEMO ONLY smoke"})
new_id = replacement["appointment_id"]
assert new_id != aid and replacement["status"] == "Scheduled"
old = call("GET", f"/clinic/appointments-x/{aid}/detail")
new = call("GET", f"/clinic/appointments-x/{new_id}/detail")
assert old["status"] == "Rescheduled" and old["appointment_datetime"] == old_time
assert new["status"] == "Scheduled" and new["rescheduled_from_appointment_id"] == aid
times = {s["start"] for s in slots()}
assert old_time in times and new_time not in times
call("POST", f"/clinic/appointments-x/{aid}/reschedule", role="reception", expected=409, json={"new_datetime": old_time})
print("replacement history, old-slot release, new-slot reservation PASS", aid, new_id)

for role in ("doctor", "reception", "admin"):
    selected = slots()[0]["start"]
    followup = call("POST", "/clinic/followups-x", role=role, json={**booking,
        "appointment_datetime": selected, "patient_confirmed": True, "reason": "DEMO ONLY slot smoke"})
    linked = call("GET", f"/clinic/appointments-x/{followup['appointment_id']}/detail")
    assert linked["status"] == "Scheduled" and linked["followup_id"] == followup["followup_id"]
    assert selected not in {s["start"] for s in slots()}
    print(role, "follow-up to Scheduled appointment PASS", followup["followup_id"])

call("POST", "/clinic/followups-x", expected=422, json={**booking, "due_date": params["date"], "reason": "DEMO invalid date-only"})
call("POST", "/clinic/followups-x", expected=409, json={**booking,
    "appointment_datetime": params["date"] + "T02:00:00+05:30", "patient_confirmed": True, "reason": "DEMO outside hours"})
print("date-only and outside-hours booking rejected PASS")
print("LIVE QA HTTP SMOKE COMPLETE; synthetic records retained for inspection")
