"""Stabilization Phase 1: onboarding consistency and clinic-admin authority."""
import os
import uuid

import requests
from pymongo import MongoClient


API = os.environ.get("REACT_APP_BACKEND_URL", "http://localhost:8001").rstrip("/") + "/api"
PASSWORD = os.environ.get("TEST_USER_PASSWORD", "MediGenie@Test2026!")


def login(email: str) -> tuple[dict, dict]:
    response = requests.post(
        f"{API}/auth/login", json={"email": email, "password": PASSWORD}, timeout=15,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    return {"Authorization": f"Bearer {body['token']}"}, body


def mongo_db():
    client = MongoClient(os.environ.get("MONGO_URL", "mongodb://localhost:27017"))
    return client, client[os.environ.get("DB_NAME", "medigenie")]


def test_setup_checklist_has_exact_actionable_destinations():
    headers, _ = login("clinicadmin1@medigenie.in")
    response = requests.get(f"{API}/clinic/setup-checklist", headers=headers, timeout=15)
    assert response.status_code == 200, response.text
    steps = {step["id"]: step for step in response.json()["steps"]}
    assert steps["profile"]["link"] == "/clinic-admin/profile"
    assert steps["doctors"]["link"] == "/clinic-admin/doctors/new"
    assert steps["services"]["link"] == "/clinic-admin/services/new"
    assert steps["staff"]["link"] == "/clinic-admin/staff/new"
    assert steps["availability"]["link"].endswith("?tab=schedule")
    assert all(step.get("link") for step in steps.values())


def test_clinic_admin_cannot_create_assign_edit_or_manage_clinic_admin():
    headers, auth_body = login("clinicadmin1@medigenie.in")
    me = requests.get(f"{API}/auth/me", headers=headers, timeout=15)
    assert me.status_code == 200, me.text
    actor = me.json().get("user", me.json())

    roles_response = requests.get(f"{API}/rbac/roles", headers=headers, timeout=15)
    assert roles_response.status_code == 200, roles_response.text
    clinic_admin_role = next(role for role in roles_response.json() if role.get("slug") == "clinic_admin")
    suffix = uuid.uuid4().hex[:10]

    by_fallback = requests.post(
        f"{API}/rbac/users", headers=headers,
        json={"name": "Forbidden Admin", "email": f"forbidden-admin-{suffix}@example.test",
              "role_ids": [], "role_slug_fallback": "clinic_admin"}, timeout=15,
    )
    assert by_fallback.status_code == 403, by_fallback.text

    by_role = requests.post(
        f"{API}/rbac/users", headers=headers,
        json={"name": "Forbidden Assigned Admin", "email": f"forbidden-role-{suffix}@example.test",
              "role_ids": [clinic_admin_role["role_id"]], "role_slug_fallback": "receptionist"}, timeout=15,
    )
    assert by_role.status_code == 403, by_role.text

    edit_account = requests.patch(
        f"{API}/rbac/users/{actor['user_id']}", headers=headers,
        json={"phone": actor.get("phone")}, timeout=15,
    )
    assert edit_account.status_code == 403, edit_account.text

    edit_role = requests.patch(
        f"{API}/rbac/roles/{clinic_admin_role['role_id']}", headers=headers,
        json={"name": clinic_admin_role["name"],
              "description": clinic_admin_role.get("description"),
              "permissions": clinic_admin_role.get("permissions", []), "role_type": "clinic"}, timeout=15,
    )
    assert edit_role.status_code == 403, edit_role.text

    recreate_role = requests.post(
        f"{API}/rbac/roles", headers=headers,
        json={"name": "Clinic Admin", "slug": "clinic_admin", "permissions": [], "role_type": "clinic"},
        timeout=15,
    )
    assert recreate_role.status_code == 400, recreate_role.text


def test_doctor_creation_produces_linked_user_profile_and_role():
    headers, _ = login("clinicadmin1@medigenie.in")
    suffix = uuid.uuid4().hex[:10]
    email = f"qa-phase1-doctor-{suffix}@qa.medigenie.in"
    client, database = mongo_db()
    doctor_id = user_id = None
    try:
        created = requests.post(
            f"{API}/clinic/doctors-x", headers=headers,
            json={"name": f"QA Phase1 Doctor {suffix}", "email": email,
                  "specialization": "General Medicine", "default_consultation_duration": 20},
            timeout=15,
        )
        assert created.status_code == 200, created.text
        payload = created.json()
        doctor_id, user_id = payload["doctor_id"], payload["user_id"]
        assert payload.get("temp_password")

        doctor = database.doctors.find_one({"doctor_id": doctor_id})
        linked_user = database.users.find_one({"user_id": user_id, "email": email})
        assignment = database.user_roles.find_one({"user_id": user_id, "clinic_id": doctor["clinic_id"]})
        role = database.roles.find_one({"role_id": assignment["role_id"]}) if assignment else None
        assert doctor and linked_user and assignment and role
        assert doctor["user_id"] == linked_user["user_id"]
        assert linked_user["role"] == "doctor" and role["slug"] == "doctor"
    finally:
        if doctor_id:
            database.doctors.delete_many({"doctor_id": doctor_id})
        if user_id:
            database.user_roles.delete_many({"user_id": user_id})
            database.user_clinic_memberships.delete_many({"user_id": user_id})
            database.users.delete_many({"user_id": user_id})
        client.close()
