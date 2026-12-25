"""Independent Phase 1 acceptance tests for permission-first clinic access."""
import os
import uuid

import requests


API = os.environ.get("REACT_APP_BACKEND_URL", "http://backend:8001") + "/api"
PASSWORD = os.environ.get("TEST_USER_PASSWORD", "MediGenie@Test2026!")


def _login(email):
    response = requests.post(f"{API}/auth/login", json={"email": email, "password": PASSWORD}, timeout=15)
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['token']}"}


def test_custom_role_permission_refresh_and_tenant_isolation():
    admin_a = _login("clinicadmin1@medigenie.in")
    admin_b = _login("clinicadmin2@medigenie.in")
    suffix = uuid.uuid4().hex[:8]
    role_id = user_id = None
    try:
        created = requests.post(f"{API}/rbac/roles", headers=admin_a, json={
            "name": f"Clinic Admin Add-on {suffix}", "description": "Phase 1 QA",
            "role_type": "clinic", "permissions": ["dashboard.view", "encounters.view"],
        }, timeout=15)
        assert created.status_code == 200, created.text
        role_id = created.json()["role_id"]

        foreign_read = requests.get(f"{API}/rbac/roles/{role_id}", headers=admin_b, timeout=15)
        assert foreign_read.status_code == 403, foreign_read.text

        created_user = requests.post(f"{API}/rbac/users", headers=admin_a, json={
            "name": "Phase 1 Limited User", "email": f"phase1-{suffix}@example.com",
            "password": PASSWORD, "role_ids": [role_id], "role_slug_fallback": "support_staff",
        }, timeout=15)
        assert created_user.status_code == 200, created_user.text
        user_id = created_user.json()["user_id"]
        limited = _login(f"phase1-{suffix}@example.com")

        effective = requests.get(f"{API}/rbac/me/effective", headers=limited, timeout=15)
        assert effective.status_code == 200
        assert set(effective.json()["permissions"]) == {"dashboard.view", "encounters.view"}
        assert requests.get(f"{API}/encounters", headers=limited, timeout=15).status_code == 200
        assert requests.get(f"{API}/clinic/patients-x", headers=limited, timeout=15).status_code == 403

        updated = requests.patch(f"{API}/rbac/roles/{role_id}", headers=admin_a, json={
            "name": f"Clinic Admin Add-on {suffix}", "description": "Phase 1 QA",
            "role_type": "clinic", "permissions": ["dashboard.view"],
        }, timeout=15)
        assert updated.status_code == 200, updated.text
        refreshed = requests.get(f"{API}/rbac/me/effective", headers=limited, timeout=15)
        assert set(refreshed.json()["permissions"]) == {"dashboard.view"}
        assert requests.get(f"{API}/encounters", headers=limited, timeout=15).status_code == 403
    finally:
        if user_id:
            requests.delete(f"{API}/rbac/users/{user_id}", headers=admin_a, timeout=15)
        if role_id:
            requests.delete(f"{API}/rbac/roles/{role_id}", headers=admin_a, timeout=15)
