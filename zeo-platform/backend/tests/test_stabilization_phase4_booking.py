"""Stabilization Phase 4: slot booking, follow-up confirmation and patient duplicates."""
import os
import uuid
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import requests
from pymongo import MongoClient

API = os.environ.get("REACT_APP_BACKEND_URL", "http://localhost:8001").rstrip("/") + "/api"
PASSWORD = os.environ.get("TEST_USER_PASSWORD", "MediGenie@Test2026!")


def setup_fixture():
    login = requests.post(f"{API}/auth/login", json={"email": "clinicadmin1@medigenie.in", "password": PASSWORD}, timeout=15)
    assert login.status_code == 200, login.text
    headers = {"Authorization": f"Bearer {login.json()['token']}"}
    client = MongoClient(os.environ.get("MONGO_URL", "mongodb://localhost:27017"))
    db = client[os.environ.get("DB_NAME", "medigenie")]
    user = db.users.find_one({"email": "clinicadmin1@medigenie.in"})
    clinic = db.clinics.find_one({"clinic_id": user["clinic_id"]})
    suffix = uuid.uuid4().hex[:10]
    doctor_id, service_id, patient_id = f"doc_p4_{suffix}", f"svc_p4_{suffix}", f"pat_p4_{suffix}"
    gid = f"gpat_p4_{suffix}"
    db.doctors.insert_one({"doctor_id": doctor_id, "user_id": f"user_p4_{suffix}", "clinic_id": clinic["clinic_id"], "name": "QA Phase4 Doctor", "status": "active", "qa_phase4": suffix})
    db.services.insert_one({"service_id": service_id, "clinic_id": clinic["clinic_id"], "name": "QA Phase4 Service", "duration_minutes": 30, "status": "active", "online_booking_enabled": True, "qa_phase4": suffix})
    db.doctor_services.insert_one({"doctor_service_id": f"ds_p4_{suffix}", "doctor_id": doctor_id, "service_id": service_id, "clinic_id": clinic["clinic_id"], "status": "active", "qa_phase4": suffix})
    db.global_patients.insert_one({"global_patient_id": gid, "canonical_name": "QA Phase4 Patient", "created_at": datetime.utcnow().isoformat(), "qa_phase4": suffix})
    db.patients.insert_one({"patient_id": patient_id, "global_patient_id": gid, "clinic_id": clinic["clinic_id"], "branch_id": clinic["clinic_id"], "organization_id": clinic["organization_id"], "name": "QA Phase4 Patient", "phone": f"9000{suffix[-6:]}", "email": f"p4-{suffix}@example.test", "status": "Active", "deleted_at": None, "qa_phase4": suffix})
    day = datetime.now(ZoneInfo(clinic["timezone"])).date() + timedelta(days=3)
    db.doctor_schedules.insert_one({"schedule_id": f"sch_p4_{suffix}", "doctor_id": doctor_id, "clinic_id": clinic["clinic_id"], "day_of_week": day.weekday(), "is_working_day": True, "periods": [{"start_time": "09:00", "end_time": "11:00"}], "buffer_minutes": 0, "online_booking_enabled": True, "qa_phase4": suffix})
    return headers, client, db, clinic, doctor_id, service_id, patient_id, gid, day, suffix


def cleanup(client, db, suffix):
    for collection in ("appointments", "followups", "audit_logs", "doctor_schedules", "doctor_services", "services", "doctors", "patients", "global_patients"):
        getattr(db, collection).delete_many({"qa_phase4": suffix})
    db.appointments.delete_many({"appointment_id": {"$regex": suffix}})
    db.followups.delete_many({"followup_id": {"$regex": suffix}})
    db.patients.delete_many({"patient_id": {"$regex": suffix}})
    client.close()


def test_followup_requires_confirmation_and_converts_authoritative_slot_once():
    headers, client, db, clinic, doctor_id, service_id, patient_id, _, day, suffix = setup_fixture()
    try:
        followup_id = f"fu_p4_{suffix}"
        db.followups.insert_one({"followup_id": followup_id, "clinic_id": clinic["clinic_id"], "patient_id": patient_id, "doctor_id": doctor_id, "due_date": day.isoformat(), "recommended_date": day.isoformat(), "reason": "QA", "priority": "normal", "status": "pending", "treatment_chain_id": f"chain_{suffix}", "qa_phase4": suffix})
        slots = requests.get(f"{API}/appointments/slots", params={"clinic_id": clinic["clinic_id"], "doctor_id": doctor_id, "service_id": service_id, "date": day.isoformat()}, timeout=15)
        assert slots.status_code == 200 and slots.json()["slots"], slots.text
        selected = slots.json()["slots"][0]["start"]
        before = requests.post(f"{API}/clinic/followups-x/{followup_id}/convert", headers=headers, json={"service_id": service_id, "appointment_datetime": selected}, timeout=15)
        assert before.status_code == 409
        confirmed = requests.post(f"{API}/clinic/followups-x/{followup_id}/confirm", headers=headers, json={"channel": "phone", "notes": "Patient agreed"}, timeout=15)
        assert confirmed.status_code == 200
        converted = requests.post(f"{API}/clinic/followups-x/{followup_id}/convert", headers=headers, json={"service_id": service_id, "appointment_datetime": selected}, timeout=15)
        assert converted.status_code == 200, converted.text
        appointment = db.appointments.find_one({"appointment_id": converted.json()["appointment_id"]})
        assert appointment["treatment_chain_id"] == f"chain_{suffix}"
        repeat = requests.post(f"{API}/clinic/followups-x/{followup_id}/convert", headers=headers, json={"service_id": service_id, "appointment_datetime": selected}, timeout=15)
        assert repeat.status_code in (400, 409)
        assert db.appointments.count_documents({"followup_id": followup_id}) == 1
    finally:
        cleanup(client, db, suffix)


def test_multiple_working_blocks_reject_every_break_across_booking_paths():
    headers, client, db, clinic, doctor_id, service_id, patient_id, _, day, suffix = setup_fixture()
    try:
        db.doctor_schedules.update_one({"doctor_id": doctor_id}, {"$set": {
            "periods": [{"start_time": "09:00", "end_time": "12:00"},
                        {"start_time": "13:00", "end_time": "15:00"},
                        {"start_time": "15:30", "end_time": "17:00"}],
            "break_start_time": None, "break_end_time": None,
        }})
        tz = ZoneInfo(clinic["timezone"])
        lunch = datetime.combine(day, datetime.min.time(), tzinfo=tz).replace(hour=12, minute=30)
        afternoon = datetime.combine(day, datetime.min.time(), tzinfo=tz).replace(hour=15)
        lunch_iso = lunch.astimezone(ZoneInfo("UTC")).isoformat()
        afternoon_iso = afternoon.astimezone(ZoneInfo("UTC")).isoformat()

        for endpoint, params in (
            ("/appointments/slots", {"clinic_id": clinic["clinic_id"], "doctor_id": doctor_id,
                                      "service_id": service_id, "date": day.isoformat()}),
            ("/appointments/public/slots", {"slug": clinic["slug"], "doctor_id": doctor_id,
                                             "service_id": service_id, "date": day.isoformat()}),
            ("/clinic/slots/available", {"doctor_id": doctor_id, "service_id": service_id,
                                          "date": day.isoformat()}),
        ):
            response = requests.get(f"{API}{endpoint}", headers=headers, params=params, timeout=15)
            assert response.status_code == 200, response.text
            starts = {slot["start"] for slot in response.json()["slots"]}
            assert lunch_iso not in starts and afternoon_iso not in starts

        manual = requests.post(f"{API}/appointments", headers=headers, json={
            "patient_id": patient_id, "doctor_id": doctor_id, "service_id": service_id,
            "appointment_datetime": lunch_iso,
        }, timeout=15)
        assert manual.status_code == 409, manual.text

        patient = db.patients.find_one({"patient_id": patient_id})
        online = requests.post(f"{API}/appointments/public/book", params={"slug": clinic["slug"]}, json={
            "doctor_id": doctor_id, "service_id": service_id, "appointment_datetime": lunch_iso,
            "patient_name": patient["name"], "patient_phone": patient["phone"], "consent": True,
        }, timeout=15)
        assert online.status_code == 409, online.text

        valid_start = datetime.combine(day, datetime.min.time(), tzinfo=tz).replace(hour=9)
        valid = requests.post(f"{API}/appointments", headers=headers, json={
            "patient_id": patient_id, "doctor_id": doctor_id, "service_id": service_id,
            "appointment_datetime": valid_start.astimezone(ZoneInfo("UTC")).isoformat(),
        }, timeout=15)
        assert valid.status_code == 200, valid.text
        rescheduled = requests.post(
            f"{API}/clinic/appointments-x/{valid.json()['appointment_id']}/reschedule",
            headers=headers, json={"new_datetime": afternoon_iso, "reason": "QA break rejection"}, timeout=15)
        assert rescheduled.status_code == 409, rescheduled.text

        followup_id = f"fu_break_{suffix}"
        db.followups.insert_one({"followup_id": followup_id, "clinic_id": clinic["clinic_id"],
            "patient_id": patient_id, "doctor_id": doctor_id, "due_date": day.isoformat(),
            "status": "pending", "qa_phase4": suffix})
        confirmed = requests.post(f"{API}/clinic/followups-x/{followup_id}/confirm", headers=headers,
                                  json={"channel": "phone"}, timeout=15)
        assert confirmed.status_code == 200, confirmed.text
        converted = requests.post(f"{API}/clinic/followups-x/{followup_id}/convert", headers=headers,
                                  json={"service_id": service_id, "appointment_datetime": afternoon_iso}, timeout=15)
        assert converted.status_code == 409, converted.text
        assert db.appointments.count_documents({"followup_id": followup_id}) == 0
    finally:
        cleanup(client, db, suffix)


def test_organization_duplicate_warning_and_branch_link_preserve_identity():
    headers, client, db, clinic, _, _, patient_id, gid, _, suffix = setup_fixture()
    try:
        branch_id = f"clinic_p4_{suffix}"
        db.clinics.insert_one({"clinic_id": branch_id, "branch_id": branch_id, "organization_id": clinic["organization_id"], "name": "QA Phase4 Branch", "slug": f"qa-p4-{suffix}", "timezone": clinic["timezone"], "status": "active", "deleted_at": None, "qa_phase4": suffix})
        db.user_clinic_memberships.update_one({"user_id": db.users.find_one({"email": "clinicadmin1@medigenie.in"})["user_id"], "clinic_id": clinic["clinic_id"]}, {"$set": {"qa_phase4": suffix}})
        warning = requests.get(f"{API}/clinic/patients-x/duplicate-check", headers=headers, params={"phone": f"9000{suffix[-6:]}"}, timeout=15)
        assert warning.status_code == 200 and warning.json()["matches"][0]["patient_id"] == patient_id
        create = requests.post(f"{API}/clinic/patients-x", headers=headers, json={"name": "Another", "phone": f"9000{suffix[-6:]}"}, timeout=15)
        assert create.status_code == 409 and create.json()["detail"]["duplicates"]
        source = db.patients.find_one({"patient_id": patient_id})
        assert source["global_patient_id"] == gid
    finally:
        db.clinics.delete_many({"qa_phase4": suffix})
        cleanup(client, db, suffix)
