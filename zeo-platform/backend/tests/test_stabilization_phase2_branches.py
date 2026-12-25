"""Stabilization Phase 2: organizations, branches, entitlements and context."""
import os
import uuid

import requests
from pymongo import MongoClient

API = os.environ.get("REACT_APP_BACKEND_URL", "http://localhost:8001").rstrip("/") + "/api"
PASSWORD = os.environ.get("TEST_USER_PASSWORD", "MediGenie@Test2026!")


def login(email="clinicadmin1@medigenie.in"):
    response = requests.post(f"{API}/auth/login", json={"email": email, "password": PASSWORD}, timeout=15)
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['token']}"}


def mongo_db():
    client = MongoClient(os.environ.get("MONGO_URL", "mongodb://localhost:27017"))
    return client, client[os.environ.get("DB_NAME", "medigenie")]


def test_legacy_clinics_are_idempotently_promoted_to_primary_branches():
    client, database = mongo_db()
    try:
        clinics = list(database.clinics.find({"deleted_at": None}))
        assert clinics
        for branch in clinics:
            assert branch["organization_id"] and branch["branch_id"] == branch["clinic_id"]
            assert branch["branch_code"] and branch["timezone"]
            assert database.organizations.count_documents(
                {"organization_id": branch["organization_id"]}
            ) == 1
        keys = [(c["organization_id"], c["branch_code"]) for c in clinics]
        assert len(keys) == len(set(keys))
    finally:
        client.close()


def test_context_is_membership_scoped_and_cross_organization_is_denied():
    headers = login()
    context = requests.get(f"{API}/organization/context", headers=headers, timeout=15)
    assert context.status_code == 200, context.text
    body = context.json()
    assert body["organization"]["organization_id"]
    assert body["current_branch_id"]
    assert body["branches"]
    assert "active_branch_limit" in body["entitlement"]

    client, database = mongo_db()
    try:
        foreign = database.clinics.find_one(
            {"organization_id": {"$ne": body["organization"]["organization_id"]}, "status": "active"}
        )
        assert foreign, "Seed must contain a second organization"
        denied = requests.get(
            f"{API}/organization/context",
            headers={**headers, "X-Branch-ID": foreign["clinic_id"]}, timeout=15,
        )
        assert denied.status_code == 403, denied.text
    finally:
        client.close()


def test_plan_limit_and_branch_creation_with_explicit_membership():
    headers = login()
    context = requests.get(f"{API}/organization/context", headers=headers, timeout=15).json()
    primary_id = context["current_branch_id"]
    client, database = mongo_db()
    branch_id = None
    plan_id = context["entitlement"]["plan_id"]
    original_plan = database.plans.find_one({"plan_id": plan_id})
    assert original_plan
    original_limits = original_plan.get("limits", {}).copy()
    try:
        current = context["entitlement"]["active_branch_count"]
        database.plans.update_one({"plan_id": plan_id}, {"$set": {"limits.branches": current}})
        blocked = requests.post(
            f"{API}/organization/branches", headers=headers,
            json={"name": "Blocked Branch", "timezone": "Asia/Kolkata"}, timeout=15,
        )
        assert blocked.status_code == 409, blocked.text

        database.plans.update_one({"plan_id": plan_id}, {"$set": {"limits.branches": current + 1}})
        suffix = uuid.uuid4().hex[:8]
        created = requests.post(
            f"{API}/organization/branches", headers=headers,
            json={"name": f"QA Branch {suffix}", "timezone": "Asia/Dubai",
                  "email": f"branch-{suffix}@qa.medigenie.in"}, timeout=15,
        )
        assert created.status_code == 200, created.text
        branch = created.json(); branch_id = branch["clinic_id"]
        assert branch["branch_id"] == branch_id
        assert branch["organization_id"] == context["organization"]["organization_id"]
        assert branch["timezone"] == "Asia/Dubai" and not branch["is_primary_branch"]

        actor = database.users.find_one({"email": "clinicadmin1@medigenie.in"})
        membership = database.user_clinic_memberships.find_one(
            {"user_id": actor["user_id"], "branch_id": branch_id, "status": "active"}
        )
        assert membership and membership["organization_id"] == branch["organization_id"]
        assert database.user_roles.count_documents({"user_id": actor["user_id"], "clinic_id": branch_id}) >= 1
        selected = requests.get(
            f"{API}/organization/context", headers={**headers, "X-Branch-ID": branch_id}, timeout=15,
        )
        assert selected.status_code == 200, selected.text
        assert selected.json()["current_branch_id"] == branch_id
        assert requests.get(f"{API}/clinic/profile", headers={**headers, "X-Branch-ID": branch_id}, timeout=15).json()["clinic_id"] == branch_id
    finally:
        if branch_id:
            database.audit_logs.delete_many({"entity_id": branch_id})
            database.user_clinic_memberships.delete_many({"clinic_id": branch_id})
            database.user_roles.delete_many({"clinic_id": branch_id})
            database.clinics.delete_many({"clinic_id": branch_id})
        database.plans.update_one({"plan_id": plan_id}, {"$set": {"limits": original_limits}})
        client.close()


def test_patients_are_tagged_with_organization_and_origin_branch():
    client, database = mongo_db()
    try:
        patient = database.patients.find_one({"clinic_id": {"$ne": None}})
        assert patient and patient.get("organization_id") and patient.get("branch_id") == patient["clinic_id"]
        branch = database.clinics.find_one({"clinic_id": patient["branch_id"]})
        assert branch and patient["organization_id"] == branch["organization_id"]
    finally:
        client.close()
