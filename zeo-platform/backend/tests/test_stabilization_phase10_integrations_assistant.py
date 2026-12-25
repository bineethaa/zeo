import os
import uuid
from datetime import datetime, timezone, timedelta

import pytest
import requests
from pymongo import MongoClient


API = os.getenv("REACT_APP_BACKEND_URL", "http://localhost:8001").rstrip("/") + "/api"
PASSWORD = os.getenv("TEST_USER_PASSWORD", "MediGenie@Test2026!")
MARK = f"P10QA-{uuid.uuid4().hex}"


@pytest.fixture(scope="module")
def context():
    client = MongoClient(os.environ["MONGO_URL"])
    database = client[os.environ["DB_NAME"]]
    login = requests.post(
        f"{API}/auth/login",
        json={"email": "clinicadmin1@medigenie.in", "password": PASSWORD},
        timeout=15,
    )
    assert login.status_code == 200, login.text
    headers = {"Authorization": f"Bearer {login.json()['token']}"}
    user = database.users.find_one({"email": "clinicadmin1@medigenie.in"})
    yield database, headers, user
    session_ids = [row["session_id"] for row in database.assistant_conversations.find({"phase10_marker": MARK})]
    database.assistant_messages.delete_many({"session_id": {"$in": session_ids}})
    database.assistant_conversations.delete_many({"phase10_marker": MARK})
    database.appointments.delete_many({"phase10_marker": MARK})
    database.services.delete_many({"phase10_marker": MARK})
    client.close()


@pytest.fixture(scope="module")
def super_context():
    client = MongoClient(os.environ["MONGO_URL"])
    database = client[os.environ["DB_NAME"]]
    login = requests.post(
        f"{API}/auth/login",
        json={"email": "superadmin1@medigenie.in", "password": PASSWORD},
        timeout=15,
    )
    assert login.status_code == 200, login.text
    headers = {"Authorization": f"Bearer {login.json()['token']}"}
    yield database, headers
    database.integration_settings.delete_many({"display_name": MARK})
    database.integration_audit_logs.delete_many({"description": {"$regex": MARK}})
    client.close()


def _conversation(database, user, state):
    session_id = f"sess-{MARK}-{uuid.uuid4().hex}"
    database.assistant_conversations.insert_one({
        "session_id": session_id,
        "user_id": user["user_id"],
        "clinic_id": user["clinic_id"],
        "role": user["role"],
        "state": state,
        "phase10_marker": MARK,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "updated_at": datetime.now(timezone.utc).isoformat(),
    })
    return session_id


def test_deterministic_queries_work_without_external_ai(context):
    database, headers, _ = context
    status = requests.get(f"{API}/assistant/status", headers=headers, timeout=15)
    assert status.status_code == 200, status.text
    assert status.json()["provider_configured"] is False

    answer = requests.post(
        f"{API}/assistant/chat",
        headers=headers,
        json={"message": "How many appointments are scheduled today?"},
        timeout=15,
    )
    assert answer.status_code == 200, answer.text
    body = answer.json()
    assert body["type"] == "text" and "appointment" in body["content"].lower()
    stored = database.assistant_messages.find_one(
        {"session_id": body["session_id"], "sender": "bot"}, sort=[("created_at", -1)]
    )
    assert stored["metadata"]["mode"] == "deterministic"
    database.assistant_conversations.update_one(
        {"session_id": body["session_id"]}, {"$set": {"phase10_marker": MARK}}
    )


def test_booking_flow_rejects_cross_tenant_patient(context):
    database, headers, user = context
    other = database.patients.find_one({"clinic_id": {"$ne": user["clinic_id"]}})
    assert other
    session_id = _conversation(database, user, {
        "flow": "create_appointment", "step": "patient", "data": {}
    })
    response = requests.post(
        f"{API}/assistant/chat", headers=headers,
        json={"session_id": session_id, "payload": {"value": other["patient_id"]}}, timeout=15,
    )
    assert response.status_code == 200, response.text
    assert "not available in this clinic" in response.json()["content"].lower()


def test_hybrid_service_requires_explicit_consultation_mode(context):
    database, headers, user = context
    service = database.services.find_one({"clinic_id": user["clinic_id"], "service_mode": "hybrid", "status": "active"})
    if not service:
        service = {
            "service_id": f"svc-{MARK}", "clinic_id": user["clinic_id"],
            "name": "Phase 10 hybrid service", "status": "active", "service_mode": "hybrid",
            "price": 100, "duration_minutes": 30, "phase10_marker": MARK,
        }
        database.services.insert_one(service)
    session_id = _conversation(database, user, {
        "flow": "create_appointment", "step": "service",
        "data": {"patient_id": "fixture", "patient_name": "Fixture", "doctor_id": "fixture", "doctor_name": "Doctor"},
    })
    response = requests.post(
        f"{API}/assistant/chat", headers=headers,
        json={"session_id": session_id, "payload": {"value": service["service_id"]}}, timeout=15,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["step"] == "consultation_mode"
    assert {item["value"] for item in body["options"]} == {"in_person", "online"}


def test_confirmation_reuses_authoritative_booking_validation(context):
    database, headers, user = context
    patient = database.patients.find_one({"clinic_id": user["clinic_id"]})
    doctor = database.doctors.find_one({"clinic_id": user["clinic_id"], "status": "active"})
    service = database.services.find_one({"clinic_id": user["clinic_id"], "status": "active"})
    assert patient and doctor and service
    impossible = (datetime.now(timezone.utc) + timedelta(days=30)).replace(hour=3, minute=17, second=0, microsecond=0).isoformat()
    session_id = _conversation(database, user, {
        "flow": "create_appointment", "step": "confirm", "data": {
            "patient_id": patient["patient_id"], "patient_name": patient["name"],
            "doctor_id": doctor["doctor_id"], "doctor_name": doctor["name"],
            "service_id": service["service_id"], "service_name": service["name"],
            "appointment_datetime": impossible,
            "consultation_mode": service.get("service_mode") if service.get("service_mode") != "hybrid" else "in_person",
        },
    })
    response = requests.post(
        f"{API}/assistant/chat", headers=headers,
        json={"session_id": session_id, "payload": {"value": "yes"}}, timeout=15,
    )
    assert response.status_code == 409, response.text
    saved = database.assistant_conversations.find_one({"session_id": session_id})
    assert saved["state"]["step"] == "confirm"
    assert database.appointments.count_documents({"created_by": user["user_id"], "appointment_datetime": impossible}) == 0


def test_integration_catalog_exposes_smtp_and_razorpay_without_secrets(context):
    _, headers, _ = context
    response = requests.get(f"{API}/integrations/catalog", headers=headers, timeout=15)
    assert response.status_code == 200, response.text
    providers = {(row["category"], row["provider_key"]): row for row in response.json()["providers"]}
    assert ("email", "smtp") in providers
    assert ("payment", "razorpay") in providers
    assert "password" in providers[("email", "smtp")]["secret_fields"]
    assert "key_secret" in providers[("payment", "razorpay")]["secret_fields"]


def test_smtp_credentials_are_encrypted_masked_and_audited(super_context):
    database, headers = super_context
    secret = f"secret-{MARK}"
    created = requests.post(
        f"{API}/integrations/platform", headers=headers, json={
            "provider_category": "email", "provider_key": "smtp", "display_name": MARK,
            "is_enabled": True, "is_default": False, "mode": "test",
            "credentials": {"password": secret},
            "public_config": {"host": "smtp.example.test", "port": 587, "username": "phase10"},
        }, timeout=15,
    )
    assert created.status_code == 200, created.text
    setting_id = created.json()["setting_id"]
    raw = database.integration_settings.find_one({"setting_id": setting_id})
    assert raw and secret not in str(raw)
    listed = requests.get(f"{API}/integrations/platform", headers=headers, timeout=15)
    assert listed.status_code == 200, listed.text
    row = next(item for item in listed.json() if item["setting_id"] == setting_id)
    assert row["credentials"]["password"] != secret
    audit = database.integration_audit_logs.find_one({"provider_key": "smtp", "action": "create"}, sort=[("created_at", -1)])
    assert audit and secret not in str(audit)
