"""Doctor self-service availability acceptance; restores schedule and removes temporary overrides."""
import json
import os
import uuid
from datetime import date, datetime, time, timedelta

import requests

BASE = os.getenv("MEDIGENIE_TEST_BASE", "http://127.0.0.1:8001").rstrip("/")
DOCTOR_EMAIL = os.getenv("MEDIGENIE_DOCTOR_EMAIL", "doctor1@medigenie.in")
DOCTOR_PASSWORD = os.getenv("MEDIGENIE_DOCTOR_PASSWORD", "MediGenie@Test2026!")
ADMIN_EMAIL = os.getenv("MEDIGENIE_ADMIN_EMAIL", "clinicadmin1@medigenie.in")
ADMIN_PASSWORD = os.getenv("MEDIGENIE_ADMIN_PASSWORD", "MediGenie@Test2026!")
FIELDS = ("day_of_week", "is_working_day", "start_time", "end_time", "break_start_time",
          "break_end_time", "default_slot_duration", "max_appointments_per_day",
          "max_appointments_per_slot", "buffer_minutes", "travel_buffer_minutes",
          "online_booking_enabled", "periods")


def request(method, path, token=None, **kwargs):
    headers = kwargs.pop("headers", {})
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return requests.request(method, BASE + path, headers=headers, timeout=30, **kwargs)


def login(email, password):
    response = request("POST", "/api/auth/login", json={"email": email, "password": password})
    response.raise_for_status()
    return response.json()["token"]


def main():
    suffix = uuid.uuid4().hex[:10]
    doctor_token = login(DOCTOR_EMAIL, DOCTOR_PASSWORD)
    admin_token = login(ADMIN_EMAIL, ADMIN_PASSWORD)
    initial = request("GET", "/api/clinic/doctors-x/me/availability", doctor_token)
    initial.raise_for_status()
    data = initial.json()
    original = [{key: row.get(key) for key in FIELDS if key in row} for row in data["schedule"]]
    leave_ids, block_ids = [], []
    target = date.today() + timedelta(days=45)
    schedule = [{"day_of_week": day, "is_working_day": day == target.weekday(),
                 "periods": [{"start_time": "09:00", "end_time": "12:00"}] if day == target.weekday() else [],
                 "default_slot_duration": 30, "max_appointments_per_slot": 1,
                 "buffer_minutes": 0, "online_booking_enabled": True} for day in range(7)]
    try:
        denied = request("GET", "/api/clinic/doctors-x/me/availability", admin_token)
        assert denied.status_code == 403, denied.text
        saved = request("PUT", "/api/clinic/doctors-x/me/schedule", doctor_token, json=schedule)
        saved.raise_for_status()
        current = request("GET", "/api/clinic/doctors-x/me/availability", doctor_token).json()
        assert next(row for row in current["schedule"] if row["day_of_week"] == target.weekday())["periods"] == [{"start_time": "09:00", "end_time": "12:00"}]

        full = request("POST", "/api/clinic/doctors-x/me/leaves", doctor_token, json={
            "leave_date": target.isoformat(), "is_full_day": True,
            "reason": f"DEMO QA self-service full leave {suffix}", "leave_type": "personal",
        })
        full.raise_for_status(); leave_ids.append(full.json()["leave_id"])
        partial_day = target + timedelta(days=7)
        partial = request("POST", "/api/clinic/doctors-x/me/leaves", doctor_token, json={
            "leave_date": partial_day.isoformat(), "is_full_day": False,
            "start_time": "10:00", "end_time": "11:00",
            "reason": f"DEMO QA self-service partial leave {suffix}", "leave_type": "personal",
        })
        partial.raise_for_status(); leave_ids.append(partial.json()["leave_id"])

        start = datetime.combine(target + timedelta(days=14), time(10, 0)).astimezone().isoformat()
        end = datetime.combine(target + timedelta(days=14), time(10, 30)).astimezone().isoformat()
        blocked = request("POST", "/api/clinic/doctors-x/me/blocked-slots", doctor_token, json={
            "start_datetime": start, "end_datetime": end,
            "reason": f"DEMO QA self-service block {suffix}",
        })
        blocked.raise_for_status(); block_ids.append(blocked.json()["block_id"])
        refreshed = request("GET", "/api/clinic/doctors-x/me/availability", doctor_token).json()
        assert set(leave_ids).issubset({row["leave_id"] for row in refreshed["leaves"]})
        assert set(block_ids).issubset({row["block_id"] for row in refreshed["blocked_slots"]})
    finally:
        for block_id in block_ids:
            response = request("DELETE", f"/api/clinic/doctors-x/me/blocked-slots/{block_id}", doctor_token)
            assert response.status_code == 200, response.text
        for leave_id in leave_ids:
            response = request("DELETE", f"/api/clinic/doctors-x/me/leaves/{leave_id}", doctor_token)
            assert response.status_code == 200, response.text
        if original:
            restored = request("PUT", "/api/clinic/doctors-x/me/schedule", doctor_token, json=original)
            assert restored.status_code == 200, restored.text
    print(json.dumps({"status": "PASS", "doctor_id": data["doctor_id"],
                      "admin_self_service_denied": True, "weekly_schedule": True,
                      "full_day_leave": True, "partial_day_leave": True,
                      "blocked_time": True, "schedule_restored": True,
                      "temporary_overrides_removed": True}, indent=2))


if __name__ == "__main__":
    main()
