"""Deeper regression coverage for iteration 33:
- Appointment create/update/cancel lifecycle (main /api/appointments router +
  /api/clinic/appointments-x module router) after the CalendarSyncService ->
  enqueue_calendar_sync() refactor, including calendar_sync_jobs record checks.
- Webhook replay end-to-end using a synthetic 'failed' webhook_events doc
  inserted directly via pymongo (since no real Stripe/Razorpay webhooks exist
  in this env), verifying replay transitions status -> processed and updates
  the linked payment_transaction.
- Doctor iCal token cross-doctor access control (403) and regenerate-changes-url.
"""
import os
import time
import uuid
import pytest
import requests
import pymongo

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "https://healthcare-cms-4.preview.emergentagent.com").rstrip("/")
API = f"{BASE_URL}/api"
PASSWORD = "MediGenie@Test2026!"

MONGO_URL = os.environ.get("MONGO_URL", "mongodb://localhost:27017")
DB_NAME = os.environ.get("DB_NAME", "test_database")


@pytest.fixture(scope="module")
def mongo_db():
    client = pymongo.MongoClient(MONGO_URL)
    yield client[DB_NAME]
    client.close()


def _login(email):
    r = requests.post(f"{API}/auth/login", json={"email": email, "password": PASSWORD})
    r.raise_for_status()
    return r.json()["token"]


@pytest.fixture(scope="module")
def clinicadmin1_token():
    return _login("clinicadmin1@medigenie.in")


@pytest.fixture(scope="module")
def doctor1_token():
    return _login("doctor1@medigenie.in")


@pytest.fixture(scope="module")
def doctor2_token():
    return _login("doctor2@medigenie.in")


@pytest.fixture(scope="module")
def superadmin_token():
    return _login("superadmin1@medigenie.in")


def _auth(token):
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture(scope="module")
def clinic_a_context(clinicadmin1_token):
    """Fetch a doctor/service/patient for Clinic A to build appointment payloads."""
    h = _auth(clinicadmin1_token)
    doctors = requests.get(f"{API}/clinic/doctors-x", headers=h).json()
    services = requests.get(f"{API}/clinic/services-x", headers=h).json()
    if not doctors or not services:
        pytest.skip("Clinic A missing seeded doctors/services")
    return {"doctor_id": doctors[0]["doctor_id"], "service_id": services[0]["service_id"]}


class TestAppointmentLifecycleRegression:
    """FEATURE 1 + regression check: appointment CRUD must still work with
    the new async enqueue_calendar_sync() worker, and a calendar_sync_jobs
    record must be created (non-blocking) for each action."""

    def test_create_appointment_returns_fast_and_creates_sync_job(
        self, clinicadmin1_token, clinic_a_context, mongo_db
    ):
        h = _auth(clinicadmin1_token)
        payload = {
            "doctor_id": clinic_a_context["doctor_id"],
            "service_id": clinic_a_context["service_id"],
            "appointment_datetime": "2026-03-15T10:00:00+00:00",
            "notes": "TEST_iter33 regression appointment",
            "new_patient": {"name": "TEST_iter33 Patient", "phone": "9999900001"},
        }
        start = time.time()
        r = requests.post(f"{API}/appointments", headers=h, json=payload)
        elapsed = time.time() - start
        assert r.status_code == 200, r.text
        data = r.json()
        assert data["status"] == "Confirmed"
        assert "appointment_id" in data
        appt_id = data["appointment_id"]
        # Should return quickly - not blocked on any external calendar call.
        assert elapsed < 5, f"Appointment create took too long ({elapsed}s) - may be blocking on sync"

        # Give the fire-and-forget background task a brief moment to persist.
        time.sleep(1.5)
        job = mongo_db.calendar_sync_jobs.find_one({"appointment_id": appt_id, "action": "create"})
        assert job is not None, "No calendar_sync_jobs record created for new appointment"
        assert job["attempts"] == 1
        assert job["status"] in {"success", "skipped", "failed", "exhausted"}

        # cleanup
        mongo_db.appointments.delete_one({"appointment_id": appt_id})
        mongo_db.patients.delete_one({"patient_id": data["patient_id"]})
        mongo_db.calendar_sync_jobs.delete_many({"appointment_id": appt_id})

    def test_update_status_to_cancelled_creates_cancel_sync_job(
        self, clinicadmin1_token, clinic_a_context, mongo_db
    ):
        h = _auth(clinicadmin1_token)
        payload = {
            "doctor_id": clinic_a_context["doctor_id"],
            "service_id": clinic_a_context["service_id"],
            "appointment_datetime": "2026-03-16T11:00:00+00:00",
            "notes": "TEST_iter33 cancel-flow appointment",
            "new_patient": {"name": "TEST_iter33 Patient2", "phone": "9999900002"},
        }
        r = requests.post(f"{API}/appointments", headers=h, json=payload)
        assert r.status_code == 200
        appt_id = r.json()["appointment_id"]

        r2 = requests.patch(
            f"{API}/appointments/{appt_id}/status",
            headers=h,
            params={"status": "Cancelled", "reason": "TEST cancellation"},
        )
        assert r2.status_code == 200, r2.text
        assert r2.json().get("ok") is True

        # Verify persisted
        appt = mongo_db.appointments.find_one({"appointment_id": appt_id}, {"_id": 0})
        assert appt["status"] == "Cancelled"
        assert appt["cancellation_reason"] == "TEST cancellation"

        time.sleep(1.5)
        cancel_job = mongo_db.calendar_sync_jobs.find_one({"appointment_id": appt_id, "action": "cancel"})
        assert cancel_job is not None, "No calendar_sync_jobs 'cancel' record created on cancellation"
        assert cancel_job["attempts"] == 1

        mongo_db.appointments.delete_one({"appointment_id": appt_id})
        mongo_db.patients.delete_one({"patient_id": r.json()["patient_id"]})
        mongo_db.calendar_sync_jobs.delete_many({"appointment_id": appt_id})

    def test_module_router_patch_update_creates_update_sync_job(
        self, clinicadmin1_token, clinic_a_context, mongo_db
    ):
        """/api/clinic/appointments-x PATCH path (appointments_module_routes.py)."""
        h = _auth(clinicadmin1_token)
        payload = {
            "doctor_id": clinic_a_context["doctor_id"],
            "service_id": clinic_a_context["service_id"],
            "appointment_datetime": "2026-03-17T09:00:00+00:00",
            "notes": "TEST_iter33 module-router appointment",
            "new_patient": {"name": "TEST_iter33 Patient3", "phone": "9999900003"},
        }
        r = requests.post(f"{API}/appointments", headers=h, json=payload)
        assert r.status_code == 200
        appt_id = r.json()["appointment_id"]

        r2 = requests.patch(
            f"{API}/clinic/appointments-x/{appt_id}",
            headers=h,
            json={"notes": "TEST_iter33 updated via module router"},
        )
        assert r2.status_code == 200, r2.text

        detail = requests.get(f"{API}/clinic/appointments-x/{appt_id}/detail", headers=h)
        assert detail.status_code == 200
        assert detail.json()["notes"] == "TEST_iter33 updated via module router"

        time.sleep(1.5)
        job = mongo_db.calendar_sync_jobs.find_one({"appointment_id": appt_id, "action": "update"})
        assert job is not None, "No calendar_sync_jobs 'update' record created via module router PATCH"

        mongo_db.appointments.delete_one({"appointment_id": appt_id})
        mongo_db.patients.delete_one({"patient_id": r.json()["patient_id"]})
        mongo_db.calendar_sync_jobs.delete_many({"appointment_id": appt_id})

    def test_module_router_cancel_endpoint(self, clinicadmin1_token, clinic_a_context, mongo_db):
        """/api/clinic/appointments-x/{id}/cancel endpoint."""
        h = _auth(clinicadmin1_token)
        payload = {
            "doctor_id": clinic_a_context["doctor_id"],
            "service_id": clinic_a_context["service_id"],
            "appointment_datetime": "2026-03-18T09:00:00+00:00",
            "notes": "TEST_iter33 module-cancel appointment",
            "new_patient": {"name": "TEST_iter33 Patient4", "phone": "9999900004"},
        }
        r = requests.post(f"{API}/appointments", headers=h, json=payload)
        appt_id = r.json()["appointment_id"]

        r2 = requests.post(
            f"{API}/clinic/appointments-x/{appt_id}/cancel",
            headers=h,
            json={"reason": "TEST module cancel"},
        )
        assert r2.status_code == 200, r2.text

        appt = mongo_db.appointments.find_one({"appointment_id": appt_id}, {"_id": 0})
        assert appt["status"] == "Cancelled"

        mongo_db.appointments.delete_one({"appointment_id": appt_id})
        mongo_db.patients.delete_one({"patient_id": r.json()["patient_id"]})
        mongo_db.calendar_sync_jobs.delete_many({"appointment_id": appt_id})

    def test_receptionist_and_doctor_roles_can_still_create(self, clinic_a_context, mongo_db):
        """Regression: receptionist1 and doctor1 (allowed roles) can still book."""
        for email in ("receptionist1@medigenie.in", "doctor1@medigenie.in"):
            token = _login(email)
            h = _auth(token)
            payload = {
                "doctor_id": clinic_a_context["doctor_id"],
                "service_id": clinic_a_context["service_id"],
                "appointment_datetime": "2026-03-19T09:30:00+00:00",
                "notes": f"TEST_iter33 role-check {email}",
                "new_patient": {"name": f"TEST_iter33 {email}", "phone": "9999900005"},
            }
            r = requests.post(f"{API}/appointments", headers=h, json=payload)
            assert r.status_code == 200, f"{email} failed to create appointment: {r.text}"
            appt_id = r.json()["appointment_id"]
            mongo_db.appointments.delete_one({"appointment_id": appt_id})
            mongo_db.patients.delete_one({"patient_id": r.json()["patient_id"]})
            mongo_db.calendar_sync_jobs.delete_many({"appointment_id": appt_id})


class TestWebhookReplayEndToEnd:
    """FEATURE 2: insert a synthetic failed webhook_event + linked
    payment_transaction directly via pymongo, then exercise the real
    replay API and verify state transitions."""

    def test_replay_transitions_failed_event_to_processed(self, superadmin_token, mongo_db):
        txn_id = f"TEST_txn_{uuid.uuid4().hex[:10]}"
        order_id = f"TEST_order_{uuid.uuid4().hex[:10]}"
        webhook_event_id = f"TEST_whev_{uuid.uuid4().hex[:10]}"

        mongo_db.payment_transactions.insert_one({
            "transaction_id": txn_id,
            "provider": "razorpay",
            "owner_type": "clinic",
            "clinic_id": "TEST_replay_clinic",
            "currency": "INR",
            "status": "pending",
            "amount": 100,
            "gateway_payload": {"order_id": order_id},
            "provider_reference": order_id,
            "created_at": "2026-02-01T00:00:00+00:00",
        })
        mongo_db.webhook_events.insert_one({
            "webhook_event_id": webhook_event_id,
            "provider": "razorpay",
            "owner_type": "clinic",
            "owner_id": "TEST_replay_clinic",
            "event_type": "payment.captured",
            "event_id": f"evt_{uuid.uuid4().hex[:8]}",
            "payload": {"payload": {"payment": {"entity": {"id": "pay_TESTxyz", "order_id": order_id, "amount": 10000, "currency": "INR"}}}},
            "status": "failed",
            "verification": "verified",
            "error_message": "TEST synthetic failure for replay test",
            "created_at": "2026-02-01T00:00:00+00:00",
        })

        try:
            # non-super-admin should not be able to replay either (covered in other file), verify main replay flow:
            r = requests.post(
                f"{API}/admin/webhooks/events/{webhook_event_id}/replay",
                headers=_auth(superadmin_token),
            )
            assert r.status_code == 200, r.text
            assert r.json().get("status") == "processed"

            ev = mongo_db.webhook_events.find_one({"webhook_event_id": webhook_event_id}, {"_id": 0})
            assert ev["status"] == "processed"
            assert ev.get("replayed_at") is not None

            txn = mongo_db.payment_transactions.find_one({"transaction_id": txn_id}, {"_id": 0})
            assert txn["status"].lower() in {"success", "succeeded", "completed", "paid"}, f"unexpected txn status: {txn['status']}"
        finally:
            mongo_db.payment_transactions.delete_one({"transaction_id": txn_id})
            mongo_db.webhook_events.delete_one({"webhook_event_id": webhook_event_id})

    def test_replay_already_processed_event_is_rejected(self, superadmin_token, mongo_db):
        webhook_event_id = f"TEST_whev_{uuid.uuid4().hex[:10]}"
        mongo_db.webhook_events.insert_one({
            "webhook_event_id": webhook_event_id,
            "provider": "stripe",
            "event_type": "payment_intent.succeeded",
            "payload": {},
            "status": "processed",
            "created_at": "2026-02-01T00:00:00+00:00",
        })
        try:
            r = requests.post(
                f"{API}/admin/webhooks/events/{webhook_event_id}/replay",
                headers=_auth(superadmin_token),
            )
            assert r.status_code == 400
        finally:
            mongo_db.webhook_events.delete_one({"webhook_event_id": webhook_event_id})

    def test_filters_by_provider_and_status(self, superadmin_token, mongo_db):
        webhook_event_id = f"TEST_whev_{uuid.uuid4().hex[:10]}"
        mongo_db.webhook_events.insert_one({
            "webhook_event_id": webhook_event_id,
            "provider": "stripe",
            "event_type": "charge.failed",
            "payload": {},
            "status": "failed",
            "created_at": "2026-02-01T00:00:00+00:00",
        })
        try:
            r = requests.get(
                f"{API}/admin/webhooks/events",
                headers=_auth(superadmin_token),
                params={"provider": "stripe", "status": "failed"},
            )
            assert r.status_code == 200
            ids = [e["webhook_event_id"] for e in r.json()]
            assert webhook_event_id in ids
            for e in r.json():
                assert e["provider"] == "stripe"
                assert e["status"] == "failed"

            r2 = requests.get(
                f"{API}/admin/webhooks/events",
                headers=_auth(superadmin_token),
                params={"provider": "razorpay"},
            )
            assert r2.status_code == 200
            assert webhook_event_id not in [e["webhook_event_id"] for e in r2.json()]
        finally:
            mongo_db.webhook_events.delete_one({"webhook_event_id": webhook_event_id})


class TestDoctorIcalCrossAccess:
    """FEATURE 3: doctor1 must not be able to fetch/regenerate doctor2's ical token."""

    def _doctor_id_for(self, token):
        h = _auth(token)
        r = requests.get(f"{API}/dashboard/doctor", headers=h)
        r.raise_for_status()
        return r.json()["doctor_profile"]["doctor_id"]

    def test_doctor_cannot_access_other_doctor_ical_token(self, doctor1_token, doctor2_token):
        doctor2_id = self._doctor_id_for(doctor2_token)
        r = requests.get(
            f"{API}/clinic/doctors-x/{doctor2_id}/ical-token",
            headers=_auth(doctor1_token),
        )
        assert r.status_code == 403

    def test_doctor_cannot_regenerate_other_doctor_ical_token(self, doctor1_token, doctor2_token):
        doctor2_id = self._doctor_id_for(doctor2_token)
        r = requests.post(
            f"{API}/clinic/doctors-x/{doctor2_id}/ical-token/regenerate",
            headers=_auth(doctor1_token),
        )
        assert r.status_code == 403

    def test_regenerate_changes_token_and_old_feed_becomes_invalid(self, doctor1_token):
        doctor1_id = self._doctor_id_for(doctor1_token)
        h = _auth(doctor1_token)
        r1 = requests.get(f"{API}/clinic/doctors-x/{doctor1_id}/ical-token", headers=h)
        assert r1.status_code == 200
        old_token = r1.json()["ical_token"]
        old_feed_path = r1.json()["feed_path"]

        r2 = requests.post(f"{API}/clinic/doctors-x/{doctor1_id}/ical-token/regenerate", headers=h)
        assert r2.status_code == 200
        new_token = r2.json()["ical_token"]
        new_feed_path = r2.json()["feed_path"]
        assert new_token != old_token
        assert new_feed_path != old_feed_path

        # New feed must be publicly fetchable and valid iCalendar
        feed_resp = requests.get(f"{BASE_URL}{new_feed_path}")
        assert feed_resp.status_code == 200
        assert feed_resp.text.strip().startswith("BEGIN:VCALENDAR")
        assert feed_resp.text.strip().endswith("END:VCALENDAR")

        # Old feed URL should no longer be valid (token rotated)
        old_feed_resp = requests.get(f"{BASE_URL}{old_feed_path}")
        assert old_feed_resp.status_code == 404
