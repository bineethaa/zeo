"""Focused Phase 3 onboarding and clinic-timezone acceptance coverage."""
import os
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
import requests

API = os.environ.get("REACT_APP_BACKEND_URL", "http://localhost:8001").rstrip("/") + "/api"
PASSWORD = os.environ.get("TEST_USER_PASSWORD", "MediGenie@Test2026!")

def auth():
    r = requests.post(f"{API}/auth/login", json={"email":"clinicadmin1@medigenie.in","password":PASSWORD}, timeout=15)
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}

def test_checklist_exact_targets_and_completed_links():
    h = auth(); r = requests.get(f"{API}/clinic/setup-checklist", headers=h, timeout=15)
    assert r.status_code == 200, r.text
    steps = {x["id"]: x for x in r.json()["steps"]}
    assert steps["profile"]["link"] == "/clinic-admin/profile"
    assert steps["doctors"]["link"] == "/clinic-admin/doctors/new"
    assert steps["services"]["link"] == "/clinic-admin/services/new"
    assert steps["staff"]["link"] == "/clinic-admin/staff/new"
    assert "?tab=schedule" in steps["availability"]["link"]
    assert all("link" in s for s in steps.values())

def test_timezone_validation_and_slot_local_to_utc_once():
    h = auth(); profile = requests.get(f"{API}/clinic/profile", headers=h, timeout=15).json()
    old_tz = profile.get("timezone") or "Asia/Kolkata"
    assert requests.patch(f"{API}/clinic/profile", headers=h, json={"timezone":"Invalid/Mars"}, timeout=15).status_code == 422
    doctors = requests.get(f"{API}/clinic/doctors", headers=h, timeout=15).json()
    services = requests.get(f"{API}/clinic/services", headers=h, timeout=15).json()
    doctor, service = doctors[0], services[0]
    schedule_url = f"{API}/clinic/doctors-x/{doctor['doctor_id']}/schedule"
    original = requests.get(schedule_url, headers=h, timeout=15).json()
    writable_keys = {"day_of_week","is_working_day","start_time","end_time","break_start_time","break_end_time","default_slot_duration","max_appointments_per_day","max_appointments_per_slot","buffer_minutes","online_booking_enabled"}
    restore = [{k:v for k,v in d.items() if k in writable_keys} for d in original]
    target = datetime.now(ZoneInfo("Asia/Kolkata")).date() + timedelta(days=35)
    try:
        assert requests.patch(f"{API}/clinic/profile", headers=h, json={"timezone":"Asia/Kolkata"}, timeout=15).status_code == 200
        schedule = [{"day_of_week": target.weekday(), "is_working_day": True, "start_time":"09:00", "end_time":"10:00", "default_slot_duration":30}]
        assert requests.put(schedule_url, headers=h, json=schedule, timeout=15).status_code == 200
        slots = requests.get(f"{API}/appointments/slots", params={"clinic_id":profile["clinic_id"],"doctor_id":doctor["doctor_id"],"service_id":service["service_id"],"date":target.isoformat()}, timeout=15).json()["slots"]
        assert slots
        start = datetime.fromisoformat(slots[0]["start"])
        assert start.astimezone(ZoneInfo("Asia/Kolkata")).hour == 9
        assert slots[0]["timezone"] == "Asia/Kolkata"
    finally:
        requests.patch(f"{API}/clinic/profile", headers=h, json={"timezone":old_tz}, timeout=15)
        if restore: requests.put(schedule_url, headers=h, json=restore, timeout=15)
