"""Stabilization Phase 3: multi-period, branch-timezone availability."""
import os
import uuid
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import requests
from pymongo import MongoClient

API = os.environ.get("REACT_APP_BACKEND_URL", "http://localhost:8001").rstrip("/") + "/api"
PASSWORD = os.environ.get("TEST_USER_PASSWORD", "MediGenie@Test2026!")


def login():
    response = requests.post(f"{API}/auth/login", json={"email": "clinicadmin1@medigenie.in", "password": PASSWORD}, timeout=15)
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['token']}"}


def database():
    client = MongoClient(os.environ.get("MONGO_URL", "mongodb://localhost:27017"))
    return client, client[os.environ.get("DB_NAME", "medigenie")]


def fixture():
    headers = login(); client, db = database()
    user = db.users.find_one({"email": "clinicadmin1@medigenie.in"})
    clinic = db.clinics.find_one({"clinic_id": user["clinic_id"]})
    suffix = uuid.uuid4().hex[:10]
    doctor_id, service_id = f"doc_p3_{suffix}", f"svc_p3_{suffix}"
    doctor_user_id = f"user_p3_{suffix}"
    db.doctors.insert_one({"doctor_id": doctor_id, "user_id": doctor_user_id, "clinic_id": clinic["clinic_id"],
                           "name": "QA Phase3 Doctor", "status": "active", "default_consultation_duration": 30})
    db.services.insert_one({"service_id": service_id, "clinic_id": clinic["clinic_id"], "name": "QA Phase3 Service",
                            "duration_minutes": 30, "status": "active", "online_booking_enabled": True})
    db.doctor_services.insert_one({"doctor_service_id": f"ds_{suffix}", "doctor_id": doctor_id,
                                   "service_id": service_id, "clinic_id": clinic["clinic_id"], "status": "active"})
    return headers, client, db, clinic, doctor_id, doctor_user_id, service_id, suffix


def cleanup(client, db, suffix):
    for name in ("appointments", "doctor_blocked_slots", "doctor_leaves", "doctor_schedules",
                 "doctor_services", "services", "doctors", "clinics"):
        getattr(db, name).delete_many({"qa_phase3": suffix})
    # Primary fixture records use IDs rather than the marker on every legacy-compatible document.
    db.appointments.delete_many({"appointment_id": {"$regex": f"{suffix}$"}})
    db.doctor_blocked_slots.delete_many({"block_id": {"$regex": f"{suffix}$"}})
    db.doctor_leaves.delete_many({"leave_id": {"$regex": f"{suffix}$"}})
    db.doctor_schedules.delete_many({"doctor_id": f"doc_p3_{suffix}"})
    db.doctor_services.delete_many({"doctor_id": f"doc_p3_{suffix}"})
    db.services.delete_many({"service_id": f"svc_p3_{suffix}"})
    db.doctors.delete_many({"user_id": f"user_p3_{suffix}"})
    client.close()


def test_multiple_periods_round_trip_and_unified_public_slots():
    headers, client, db, clinic, doctor_id, _, service_id, suffix = fixture()
    try:
        day = datetime.now(ZoneInfo(clinic["timezone"])).date() + timedelta(days=3)
        payload = [{"day_of_week": day.weekday(), "is_working_day": True,
                    "periods": [{"start_time": "09:00", "end_time": "10:00"},
                                {"start_time": "14:00", "end_time": "15:00"}],
                    "default_slot_duration": 30, "buffer_minutes": 0,
                    "max_appointments_per_slot": 1, "online_booking_enabled": True}]
        saved = requests.put(f"{API}/clinic/doctors-x/{doctor_id}/schedule", headers=headers, json=payload, timeout=15)
        assert saved.status_code == 200, saved.text
        db.doctor_schedules.update_many({"doctor_id": doctor_id}, {"$set": {"qa_phase3": suffix}})
        rows = requests.get(f"{API}/clinic/doctors-x/{doctor_id}/schedule", headers=headers, timeout=15)
        assert rows.status_code == 200 and rows.json()[0]["periods"] == payload[0]["periods"]

        clinic_slots = requests.get(f"{API}/clinic/slots/available", headers=headers,
                                    params={"doctor_id": doctor_id, "service_id": service_id, "date": day.isoformat()}, timeout=15)
        public_slots = requests.get(f"{API}/appointments/public/slots",
                                    params={"slug": clinic["slug"], "doctor_id": doctor_id,
                                            "service_id": service_id, "date": day.isoformat()}, timeout=15)
        assert clinic_slots.status_code == 200 and public_slots.status_code == 200
        local_hours = [datetime.fromisoformat(slot["local_start"]).hour for slot in clinic_slots.json()["slots"]]
        assert local_hours == [9, 9, 14, 14]
        assert [s["start"] for s in clinic_slots.json()["slots"]] == [s["start"] for s in public_slots.json()["slots"]]

        overlap = [{**payload[0], "periods": [{"start_time": "09:00", "end_time": "11:00"},
                                               {"start_time": "10:30", "end_time": "12:00"}]}]
        rejected = requests.put(f"{API}/clinic/doctors-x/{doctor_id}/schedule", headers=headers, json=overlap, timeout=15)
        assert rejected.status_code == 400, rejected.text
    finally:
        cleanup(client, db, suffix)


def test_leave_block_and_cross_branch_booking_are_subtracted_in_utc():
    headers, client, db, clinic, doctor_id, doctor_user_id, service_id, suffix = fixture()
    try:
        tz = ZoneInfo(clinic["timezone"]); day = datetime.now(tz).date() + timedelta(days=4)
        db.doctor_schedules.insert_one({"schedule_id": f"sch_{suffix}", "doctor_id": doctor_id,
            "clinic_id": clinic["clinic_id"], "day_of_week": day.weekday(), "is_working_day": True,
            "periods": [{"start_time": "09:00", "end_time": "12:00"}], "buffer_minutes": 0,
            "travel_buffer_minutes": 30,
            "online_booking_enabled": True, "qa_phase3": suffix})
        db.doctor_leaves.insert_one({"leave_id": f"leave_{suffix}", "doctor_id": doctor_id,
            "clinic_id": clinic["clinic_id"], "leave_date": day.isoformat(), "is_full_day": False,
            "start_time": "09:30", "end_time": "10:00", "status": "active", "qa_phase3": suffix})
        block_start = datetime.combine(day, datetime.min.time(), tzinfo=tz).replace(hour=10)
        db.doctor_blocked_slots.insert_one({"block_id": f"blk_{suffix}", "doctor_id": doctor_id,
            "clinic_id": clinic["clinic_id"], "start_datetime": block_start.astimezone(timezone.utc).isoformat(),
            "end_datetime": (block_start + timedelta(minutes=30)).astimezone(timezone.utc).isoformat(),
            "reason": "QA", "qa_phase3": suffix})

        branch2_id, doctor2_id = f"clinic_p3_{suffix}", f"doc2_p3_{suffix}"
        db.clinics.insert_one({"clinic_id": branch2_id, "branch_id": branch2_id,
            "organization_id": clinic["organization_id"], "branch_code": f"P3-{suffix[-4:]}",
            "name": "QA Other Branch", "slug": f"qa-other-{suffix}", "timezone": "Asia/Dubai",
            "status": "active", "is_primary_branch": False, "qa_phase3": suffix})
        db.doctors.insert_one({"doctor_id": doctor2_id, "user_id": doctor_user_id, "clinic_id": branch2_id,
                               "name": "QA Phase3 Doctor", "status": "active", "qa_phase3": suffix})
        booked_start = datetime.combine(day, datetime.min.time(), tzinfo=tz).replace(hour=10, minute=30)
        db.appointments.insert_one({"appointment_id": f"appt_{suffix}", "clinic_id": branch2_id,
            "doctor_id": doctor2_id, "appointment_datetime": booked_start.astimezone(timezone.utc).isoformat(),
            "duration_minutes": 30, "status": "Scheduled", "qa_phase3": suffix})

        result = requests.get(f"{API}/clinic/slots/available", headers=headers,
                              params={"doctor_id": doctor_id, "service_id": service_id, "date": day.isoformat()}, timeout=15)
        assert result.status_code == 200, result.text
        times = [datetime.fromisoformat(slot["local_start"]).strftime("%H:%M") for slot in result.json()["slots"]]
        assert times == ["09:00", "11:30"]
        patient = db.patients.find_one({"clinic_id": clinic["clinic_id"], "deleted_at": None})
        rejected = requests.post(f"{API}/appointments", headers=headers, json={
            "patient_id": patient["patient_id"], "doctor_id": doctor_id, "service_id": service_id,
            "appointment_datetime": booked_start.astimezone(timezone.utc).isoformat(),
        }, timeout=15)
        assert rejected.status_code == 409, rejected.text
    finally:
        cleanup(client, db, suffix)
