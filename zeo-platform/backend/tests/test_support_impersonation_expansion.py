"""Focused acceptance tests for secure Super Admin support impersonation."""
import os
import uuid
from datetime import datetime, timedelta, timezone

import pytest
import requests
from pymongo import MongoClient


API = os.environ.get("REACT_APP_BACKEND_URL", "http://localhost:8001").rstrip("/") + "/api"
PASSWORD = os.environ.get("TEST_USER_PASSWORD", "MediGenie@Test2026!")


@pytest.fixture(scope="module")
def context():
    client = MongoClient(os.environ.get("MONGO_URL", "mongodb://localhost:27017"))
    database = client[os.environ.get("DB_NAME", "medigenie")]
    admin = database.users.find_one({"email": "superadmin1@medigenie.in"})
    clinic = database.clinics.find_one({"status": "active", "deleted_at": None})
    assert admin and clinic
    database.impersonation_sessions.update_many(
        {"super_admin_id": admin["user_id"], "status": "active"},
        {"$set": {"status": "ended", "ended_at": datetime.now(timezone.utc).isoformat(), "end_reason": "qa_setup"}},
    )
    suffix = uuid.uuid4().hex[:10]
    target_id = f"user_imp_{suffix}"
    database.users.insert_one({
        "user_id": target_id,
        "name": "Support QA Doctor",
        "email": f"support-qa-{suffix}@example.test",
        "role": "doctor",
        "clinic_id": clinic["clinic_id"],
        "status": "active",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "qa_support_impersonation": suffix,
    })
    login = requests.Session().post(
        f"{API}/auth/login",
        json={"email": admin["email"], "password": PASSWORD},
        timeout=15,
    )
    assert login.status_code == 200, login.text
    headers = {"Authorization": f"Bearer {login.json()['token']}"}
    yield database, headers, admin, clinic, target_id, suffix
    database.impersonation_sessions.delete_many({"$or": [
        {"impersonated_user_id": target_id}, {"reason": {"$regex": suffix}}
    ]})
    database.audit_logs.delete_many({"target_user_id": target_id})
    database.users.delete_many({"qa_support_impersonation": suffix})
    client.close()


def _start(headers, target_id, reason):
    return requests.post(
        f"{API}/admin/impersonate/start",
        headers=headers,
        json={"impersonated_user_id": target_id, "reason": reason},
        timeout=15,
    )


def test_active_clinic_staff_session_has_expiry_audit_and_sensitive_guard(context):
    database, headers, admin, clinic, target_id, suffix = context
    started = _start(headers, target_id, f"Investigate support ticket {suffix}")
    assert started.status_code == 200, started.text
    payload = started.json()
    assert payload["target"]["role"] == "doctor"
    expires_at = datetime.fromisoformat(payload["target"]["expires_at"])
    assert timedelta(minutes=29) < expires_at - datetime.now(timezone.utc) <= timedelta(minutes=30)

    me = requests.get(f"{API}/auth/me", headers=headers, timeout=15)
    assert me.status_code == 200, me.text
    assert me.json()["role"] == "doctor"
    assert me.json()["impersonated_by"] == admin["user_id"]
    assert me.json()["impersonation_expires_at"] == payload["target"]["expires_at"]

    guarded = requests.post(
        f"{API}/rbac/users/{target_id}/reset-password", headers=headers, timeout=15
    )
    assert guarded.status_code == 403
    assert "security-sensitive" in guarded.text

    stopped = requests.post(f"{API}/admin/impersonate/stop", headers=headers, timeout=15)
    assert stopped.status_code == 200 and stopped.json()["ended_count"] == 1
    assert requests.get(f"{API}/auth/me", headers=headers, timeout=15).json()["role"] == "super_admin"
    assert database.audit_logs.count_documents({
        "action": "impersonation_start", "target_user_id": target_id
    }) == 1
    assert database.audit_logs.count_documents({
        "action": "impersonation_end", "actor_user_id": admin["user_id"]
    }) >= 1


def test_patient_super_admin_and_inactive_targets_are_rejected(context):
    database, headers, admin, clinic, target_id, suffix = context
    patient_id = f"user_imp_patient_{suffix}"
    database.users.insert_one({
        "user_id": patient_id, "name": "Patient Target", "email": f"p-{suffix}@example.test",
        "role": "patient", "clinic_id": clinic["clinic_id"], "status": "active",
        "qa_support_impersonation": suffix,
    })
    assert _start(headers, patient_id, "Patient support request").status_code == 400
    assert _start(headers, admin["user_id"], "Super admin support request").status_code == 400
    database.users.update_one({"user_id": target_id}, {"$set": {"status": "suspended"}})
    assert _start(headers, target_id, "Suspended account request").status_code == 400
    database.users.update_one({"user_id": target_id}, {"$set": {"status": "active"}})


def test_expired_session_is_closed_and_restores_super_admin(context):
    database, headers, _, _, target_id, suffix = context
    started = _start(headers, target_id, f"Expiry validation {suffix}")
    assert started.status_code == 200, started.text
    imp_id = started.json()["impersonation_id"]
    database.impersonation_sessions.update_one(
        {"impersonation_id": imp_id},
        {"$set": {"expires_at": (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat()}},
    )
    me = requests.get(f"{API}/auth/me", headers=headers, timeout=15)
    assert me.status_code == 200 and me.json()["role"] == "super_admin"
    session = database.impersonation_sessions.find_one({"impersonation_id": imp_id})
    assert session["status"] == "expired" and session.get("ended_at")


def test_fresh_super_admin_login_closes_a_stale_support_session(context):
    database, headers, admin, _, target_id, suffix = context
    started = _start(headers, target_id, f"Reauthentication validation {suffix}")
    assert started.status_code == 200, started.text
    login = requests.Session().post(
        f"{API}/auth/login",
        json={"email": admin["email"], "password": PASSWORD},
        timeout=15,
    )
    assert login.status_code == 200, login.text
    fresh_headers = {"Authorization": f"Bearer {login.json()['token']}"}
    me = requests.get(f"{API}/auth/me", headers=fresh_headers, timeout=15)
    assert me.status_code == 200 and me.json()["role"] == "super_admin"
    session = database.impersonation_sessions.find_one({"impersonation_id": started.json()["impersonation_id"]})
    assert session["status"] == "ended"
    assert session["end_reason"] == "super_admin_reauthenticated"


@pytest.mark.parametrize("role", ["clinic_admin", "receptionist"])
def test_primary_support_roles_can_be_impersonated_and_restored(context, role):
    database, headers, admin, clinic, _, suffix = context
    target_id = f"user_imp_{role}_{suffix}"
    database.users.insert_one({
        "user_id": target_id,
        "name": f"Support QA {role}",
        "email": f"support-{role}-{suffix}@example.test",
        "role": role,
        "clinic_id": clinic["clinic_id"],
        "status": "active",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "qa_support_impersonation": suffix,
    })
    try:
        started = _start(headers, target_id, f"Validate {role} support access {suffix}")
        assert started.status_code == 200, started.text
        assert started.json()["target"]["role"] == role
        me = requests.get(f"{API}/auth/me", headers=headers, timeout=15)
        assert me.status_code == 200 and me.json()["role"] == role
        assert me.json()["impersonated_by"] == admin["user_id"]
        stopped = requests.post(f"{API}/admin/impersonate/stop", headers=headers, timeout=15)
        assert stopped.status_code == 200
        assert requests.get(f"{API}/auth/me", headers=headers, timeout=15).json()["role"] == "super_admin"
    finally:
        database.impersonation_sessions.delete_many({"impersonated_user_id": target_id})
        database.audit_logs.delete_many({"target_user_id": target_id})
        database.users.delete_one({"user_id": target_id})
