"""Focused Phase 2 clinic-operations acceptance coverage."""
import os
from datetime import datetime, timedelta, timezone

import requests

API = os.environ.get("REACT_APP_BACKEND_URL", "http://localhost:8001").rstrip("/") + "/api"
PASSWORD = os.environ.get("TEST_USER_PASSWORD", "MediGenie@Test2026!")


def login(email):
    r = requests.post(f"{API}/auth/login", json={"email": email, "password": PASSWORD}, timeout=15)
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def rows(value):
    return value.get("items", []) if isinstance(value, dict) else value


def test_clinic_admin_can_create_appointment_and_cross_tenant_ids_are_rejected():
    admin = login("clinicadmin1@medigenie.in")
    other = login("clinicadmin2@medigenie.in")
    patient = rows(requests.get(f"{API}/clinic/patients-x", headers=admin, timeout=15).json())[0]
    doctor = requests.get(f"{API}/clinic/doctors", headers=admin, timeout=15).json()[0]
    service = requests.get(f"{API}/clinic/services", headers=admin, timeout=15).json()[0]
    other_patient = rows(requests.get(f"{API}/clinic/patients-x", headers=other, timeout=15).json())[0]
    # Use the same authoritative slot engine as every booking surface.
    ok = None
    for offset in range(1, 60):
        day = (datetime.now(timezone.utc) + timedelta(days=offset)).date().isoformat()
        available = requests.get(f"{API}/appointments/slots", params={"clinic_id": patient["clinic_id"], "doctor_id": doctor["doctor_id"], "service_id": service["service_id"], "date": day}, timeout=15)
        slots = available.json().get("slots", []) if available.status_code == 200 else []
        if not slots:
            continue
        when = slots[0]["start"]
        payload = {"patient_id": patient["patient_id"], "doctor_id": doctor["doctor_id"], "service_id": service["service_id"], "appointment_datetime": when}
        ok = requests.post(f"{API}/appointments", headers=admin, json=payload, timeout=15)
        if ok.status_code == 200:
            break
    assert ok.status_code == 200, ok.text
    denied = requests.post(f"{API}/appointments", headers=admin, json={**payload, "patient_id": other_patient["patient_id"]}, timeout=15)
    assert denied.status_code == 404, denied.text


def test_closed_encounter_accepts_append_only_amendment_but_not_edit():
    admin = login("clinicadmin1@medigenie.in")
    encounters = requests.get(f"{API}/encounters", headers=admin, timeout=15).json()
    closed = next(e for e in encounters if str(e.get("status", "")).lower() in {"completed", "closed"})
    before = requests.get(f"{API}/encounters/{closed['encounter_id']}", headers=admin, timeout=15).json()["encounter"]
    edit = requests.patch(f"{API}/encounters/{closed['encounter_id']}", headers=admin, json={"diagnosis": "forbidden rewrite"}, timeout=15)
    assert edit.status_code == 409, edit.text
    amend = requests.post(f"{API}/encounters/{closed['encounter_id']}/amendments", headers=admin, json={"reason": "Correction", "note": "Append-only clarification"}, timeout=15)
    assert amend.status_code == 200, amend.text
    after = requests.get(f"{API}/encounters/{closed['encounter_id']}", headers=admin, timeout=15).json()["encounter"]
    assert after.get("diagnosis") == before.get("diagnosis")
    assert any(a["amendment_id"] == amend.json()["amendment_id"] for a in after["amendments"])


def test_schedule_validation_and_roundtrip():
    admin = login("clinicadmin1@medigenie.in")
    doctor = requests.get(f"{API}/clinic/doctors", headers=admin, timeout=15).json()[0]
    endpoint = f"{API}/clinic/doctors-x/{doctor['doctor_id']}/schedule"
    original = requests.get(endpoint, headers=admin, timeout=15).json()
    writable = [{k: v for k, v in day.items() if k in {
        "day_of_week", "is_working_day", "start_time", "end_time", "break_start_time",
        "break_end_time", "default_slot_duration", "max_appointments_per_day",
        "max_appointments_per_slot", "buffer_minutes", "online_booking_enabled",
    }} for day in original]
    try:
        invalid = [{"day_of_week": 0, "is_working_day": True, "start_time": "17:00", "end_time": "09:00"}]
        assert requests.put(endpoint, headers=admin, json=invalid, timeout=15).status_code == 400
        schedule = [{"day_of_week": 0, "is_working_day": True, "start_time": "09:00", "end_time": "17:00", "break_start_time": "13:00", "break_end_time": "14:00", "default_slot_duration": 20}]
        saved = requests.put(endpoint, headers=admin, json=schedule, timeout=15)
        assert saved.status_code == 200, saved.text
        loaded = requests.get(endpoint, headers=admin, timeout=15)
        assert loaded.status_code == 200, loaded.text
        assert loaded.json()[0]["start_time"] == "09:00" and loaded.json()[0]["default_slot_duration"] == 20
    finally:
        if writable:
            requests.put(endpoint, headers=admin, json=writable, timeout=15)
