"""Destructive-but-restored availability acceptance for the dedicated production QA doctor."""
import json
import os
import uuid
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

import requests

BASE = os.getenv("MEDIGENIE_LIVE_BASE", "https://api.medigenie.in").rstrip("/")
CLINIC_ID = "clinic_7c60d53206ac"
SLUG = "medigenie-team-qa-20260831"
EMAILS = {role: f"medigenie.qa.{role}.20260831@example.com" for role in ("admin", "doctor", "reception")}
PASSWORDS = {role: os.environ[f"MEDIGENIE_QA_{role.upper()}_PASSWORD"] for role in EMAILS}
SCHEDULE_FIELDS = ("day_of_week", "is_working_day", "start_time", "end_time", "break_start_time",
                   "break_end_time", "default_slot_duration", "max_appointments_per_day",
                   "max_appointments_per_slot", "buffer_minutes", "travel_buffer_minutes",
                   "online_booking_enabled", "periods")


def raw(method, path, token=None, **kwargs):
    headers = kwargs.pop("headers", {})
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return requests.request(method, BASE + path, headers=headers, timeout=30, **kwargs)


def call(method, path, token=None, expected=(200,), **kwargs):
    response = raw(method, path, token, **kwargs)
    if response.status_code not in expected:
        raise AssertionError(f"{method} {path}: {response.status_code} {response.text[:800]}")
    return response


def login(role):
    return call("POST", "/api/auth/login", json={"email": EMAILS[role], "password": PASSWORDS[role]}).json()["token"]


def main():
    suffix = uuid.uuid4().hex[:10]
    tokens = {role: login(role) for role in EMAILS}
    admin, doctor_token, reception = tokens["admin"], tokens["doctor"], tokens["reception"]
    me = call("GET", "/api/auth/me", admin).json()
    assert me["clinic_id"] == CLINIC_ID
    tz = ZoneInfo((me.get("clinic") or {}).get("timezone") or "Asia/Kolkata")
    options = call("GET", "/api/visits/options", admin).json()
    doctor = next(item for item in options["doctors"] if item["name"] == "DEMO QA Doctor")
    service = next(item for item in options["services"] if item["name"] == "DEMO General Consultation")
    patient = next(item for item in options["patients"] if item["name"] == "DEMO QA Portal Patient")
    doctor_id, service_id, patient_id = doctor["doctor_id"], service["service_id"], patient["patient_id"]
    original_rows = call("GET", f"/api/clinic/doctors-x/{doctor_id}/schedule", admin).json()
    original_schedule = [{key: row.get(key) for key in SCHEDULE_FIELDS if key in row} for row in original_rows]
    created_blocks, created_leaves, created_appointments = [], [], []
    results = []

    target = date.today() + timedelta(days=35)
    test_schedule = [{"day_of_week": day, "is_working_day": day == target.weekday(),
                      "periods": [{"start_time": "09:00", "end_time": "13:00"}] if day == target.weekday() else [],
                      "default_slot_duration": 30, "max_appointments_per_slot": 1,
                      "buffer_minutes": 0, "online_booking_enabled": True} for day in range(7)]

    def slot_response(public=False):
        path = "/api/appointments/public/slots" if public else "/api/clinic/slots/available"
        params = {"slug": SLUG, "doctor_id": doctor_id, "service_id": service_id, "date": target.isoformat()}
        if not public:
            params.pop("slug")
        return call("GET", path, None if public else admin, params=params).json()

    def starts(public=False):
        return {item["start"] for item in slot_response(public)["slots"]}

    def utc_at(hour, minute=0):
        return datetime.combine(target, time(hour, minute), tzinfo=tz).astimezone(timezone.utc).isoformat()

    try:
        call("PUT", f"/api/clinic/doctors-x/{doctor_id}/schedule", admin, json=test_schedule)
        baseline = slot_response()
        public_baseline = slot_response(True)
        assert baseline["slots"] and [s["start"] for s in baseline["slots"]] == [s["start"] for s in public_baseline["slots"]]
        assert baseline["duration_minutes"] == 30
        results.append(f"weekly schedule + service duration + public/internal parity: {len(baseline['slots'])} slots")

        doctor_block = raw("POST", f"/api/clinic/doctors-x/{doctor_id}/blocked-slots", doctor_token, json={
            "start_datetime": utc_at(10), "end_datetime": utc_at(11), "reason": f"DEMO QA block {suffix}",
        })
        assert doctor_block.status_code == 403, doctor_block.text
        results.append("DEFECT: doctor cannot manage own blocked time (HTTP 403 missing permission)")
        block = call("POST", f"/api/clinic/doctors-x/{doctor_id}/blocked-slots", admin, json={
            "start_datetime": utc_at(10), "end_datetime": utc_at(11), "reason": f"DEMO QA block {suffix}",
        }).json()
        created_blocks.append(block["block_id"])
        after_block = starts()
        assert utc_at(10) not in after_block and utc_at(10, 30) not in after_block
        assert after_block == starts(True)
        blocked_booking = raw("POST", "/api/appointments", reception, json={
            "patient_id": patient_id, "doctor_id": doctor_id, "service_id": service_id,
            "appointment_datetime": utc_at(10), "notes": f"DEMO QA blocked rejection {suffix}",
        })
        assert blocked_booking.status_code == 409, blocked_booking.text
        blocked_public = raw("POST", f"/api/appointments/public/book?slug={SLUG}", json={
            "doctor_id": doctor_id, "service_id": service_id, "appointment_datetime": utc_at(10),
            "patient_name": "DEMO QA Blocked Public", "patient_phone": "9000000001", "consent": True,
        })
        assert blocked_public.status_code == 409, blocked_public.text
        results.append("admin-created time block removed overlapping slots and rejected staff/public booking")
        call("DELETE", f"/api/clinic/doctors-x/{doctor_id}/blocked-slots/{block['block_id']}", admin)
        created_blocks.remove(block["block_id"])
        assert utc_at(10) in starts()
        results.append("block removal restored the date slots")

        doctor_leave = raw("POST", f"/api/clinic/doctors-x/{doctor_id}/leaves", doctor_token, json={
            "leave_date": target.isoformat(), "is_full_day": False, "start_time": "11:00", "end_time": "12:00",
            "reason": f"DEMO QA doctor partial leave {suffix}", "leave_type": "personal",
        })
        assert doctor_leave.status_code == 403, doctor_leave.text
        results.append("DEFECT: doctor cannot manage own leave (HTTP 403 missing permission)")
        partial = call("POST", f"/api/clinic/doctors-x/{doctor_id}/leaves", admin, json={
            "leave_date": target.isoformat(), "is_full_day": False, "start_time": "11:00", "end_time": "12:00",
            "reason": f"DEMO QA partial leave {suffix}", "leave_type": "personal",
        }).json()
        created_leaves.append(partial["leave_id"])
        partial_starts = starts()
        assert utc_at(11) not in partial_starts and utc_at(11, 30) not in partial_starts
        assert partial_starts == starts(True)
        results.append("partial-day leave removed only overlapping slots")
        call("DELETE", f"/api/clinic/doctors-x/{doctor_id}/leaves/{partial['leave_id']}", admin)
        created_leaves.remove(partial["leave_id"])

        full = call("POST", f"/api/clinic/doctors-x/{doctor_id}/leaves", admin, json={
            "leave_date": target.isoformat(), "is_full_day": True,
            "reason": f"DEMO QA full leave {suffix}", "leave_type": "personal",
        }).json()
        created_leaves.append(full["leave_id"])
        full_internal, full_public = slot_response(), slot_response(True)
        assert full_internal["slots"] == [] and full_internal["reason"] == "on_leave"
        assert full_public["slots"] == [] and full_public["reason"] == "on_leave"
        followup_on_leave = raw("POST", "/api/clinic/followups-x", doctor_token, json={
            "patient_id": patient_id, "doctor_id": doctor_id, "service_id": service_id,
            "appointment_datetime": utc_at(9), "patient_confirmed": True, "confirmation_channel": "phone",
            "reason": f"DEMO QA leave rejection {suffix}",
        })
        assert followup_on_leave.status_code == 409, followup_on_leave.text
        results.append("full-day leave returned on_leave and rejected doctor follow-up scheduling")
        call("DELETE", f"/api/clinic/doctors-x/{doctor_id}/leaves/{full['leave_id']}", admin)
        created_leaves.remove(full["leave_id"])

        initial_slots = slot_response()["slots"]
        first, replacement = initial_slots[0]["start"], initial_slots[2]["start"]
        appointment = call("POST", "/api/appointments", reception, json={
            "patient_id": patient_id, "doctor_id": doctor_id, "service_id": service_id,
            "appointment_datetime": first, "notes": f"DEMO QA availability acceptance {suffix}",
        }).json()
        created_appointments.append(appointment["appointment_id"])
        assert first not in starts() and first not in starts(True)
        for booking_token in (admin, doctor_token, reception):
            conflict = raw("POST", "/api/appointments", booking_token, json={
                "patient_id": patient_id, "doctor_id": doctor_id, "service_id": service_id,
                "appointment_datetime": first, "notes": f"DEMO QA conflict {suffix}",
            })
            assert conflict.status_code == 409, conflict.text
        results.append("appointment reserved the slot and duplicate booking was rejected for admin/doctor/reception")

        moved = call("POST", f"/api/clinic/appointments-x/{appointment['appointment_id']}/reschedule", doctor_token,
                     json={"new_datetime": replacement, "reason": f"DEMO QA doctor reschedule {suffix}"}).json()
        created_appointments.append(moved["appointment_id"])
        current = starts()
        assert first in current and replacement not in current
        results.append("doctor reschedule created replacement, released old slot and reserved new slot")

        off_schedule = [{**row, "is_working_day": False, "periods": []} if row["day_of_week"] == target.weekday() else row
                        for row in test_schedule]
        call("PUT", f"/api/clinic/doctors-x/{doctor_id}/schedule", admin, json=off_schedule)
        off = slot_response()
        assert off["slots"] == [] and off["reason"] == "off_day"
        outside = raw("POST", "/api/appointments", reception, json={
            "patient_id": patient_id, "doctor_id": doctor_id, "service_id": service_id,
            "appointment_datetime": utc_at(12, 30), "notes": f"DEMO QA off-day rejection {suffix}",
        })
        assert outside.status_code == 409, outside.text
        results.append("non-working date returned off_day and rejected direct booking")

        bad_block = raw("POST", f"/api/clinic/doctors-x/{doctor_id}/blocked-slots", admin, json={
            "start_datetime": utc_at(12), "end_datetime": utc_at(11), "reason": "DEMO QA invalid",
        })
        assert bad_block.status_code == 400
        overlap_schedule = [{"day_of_week": target.weekday(), "is_working_day": True,
                             "periods": [{"start_time": "09:00", "end_time": "11:00"},
                                         {"start_time": "10:30", "end_time": "12:00"}]}]
        overlap = raw("PUT", f"/api/clinic/doctors-x/{doctor_id}/schedule", admin, json=overlap_schedule)
        assert overlap.status_code == 400
        results.append("invalid block interval and overlapping weekly periods were rejected")
    finally:
        for block_id in list(created_blocks):
            raw("DELETE", f"/api/clinic/doctors-x/{doctor_id}/blocked-slots/{block_id}", admin)
        for leave_id in list(created_leaves):
            raw("DELETE", f"/api/clinic/doctors-x/{doctor_id}/leaves/{leave_id}", admin)
        if original_schedule:
            restored = raw("PUT", f"/api/clinic/doctors-x/{doctor_id}/schedule", admin, json=original_schedule)
            if restored.status_code != 200:
                raise AssertionError(f"CRITICAL: schedule restore failed {restored.status_code} {restored.text}")

    print(json.dumps({"status": "PASS", "target_date": target.isoformat(), "doctor_id": doctor_id,
                      "service_id": service_id, "created_appointments": created_appointments,
                      "schedule_restored": True, "checks": results}, indent=2))


if __name__ == "__main__":
    main()
