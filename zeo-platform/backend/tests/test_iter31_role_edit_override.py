"""Iteration 31 — Edit existing system roles (RBAC).

Covers:
- Clinic Admin editing a shared/global system role (e.g. Doctor) auto-creates
  a clinic-specific override (clinic_id set) instead of mutating the global
  template; existing users in that clinic are re-pointed immediately.
- Tenant isolation: Clinic B keeps the original global default untouched.
- Super Admin role is permanently locked (PATCH -> 400) for everyone.
- Super Admin editing a system role updates the platform-wide default
  template in place (scope == "platform_default").
- Reset-to-default (DELETE clinic override) restores original permissions.
- Regression: custom role creation + general tenant isolation.
"""
import os
import uuid
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "https://healthcare-cms-4.preview.emergentagent.com").rstrip("/")
API = f"{BASE_URL}/api"
PASSWORD = "MediGenie@Test2026!"

CREDS = {
    "super_admin": "superadmin1@medigenie.in",
    "clinic_admin_a": "clinicadmin1@medigenie.in",
    "clinic_admin_b": "clinicadmin2@medigenie.in",
    "doctor_a": "doctor1@medigenie.in",
    "doctor_b": "doctor2@medigenie.in",
    "receptionist_a": "receptionist1@medigenie.in",
    "nurse_a": "nurse1@medigenie.in",
    "billing_a": "billing1@medigenie.in",
    "lab_a": "lab1@medigenie.in",
    "support_a": "support1@medigenie.in",
}


def _login(email, password=PASSWORD):
    r = requests.post(f"{API}/auth/login", json={"email": email, "password": password}, timeout=15)
    assert r.status_code == 200, f"login {email} failed: {r.status_code} {r.text}"
    return r.json()["token"]


def _hdr(t):
    return {"Authorization": f"Bearer {t}"}


@pytest.fixture(scope="session")
def tokens():
    return {k: _login(v) for k, v in CREDS.items()}


@pytest.fixture(scope="session")
def super_token(tokens):
    return tokens["super_admin"]


@pytest.fixture(scope="session")
def admin_a_token(tokens):
    return tokens["clinic_admin_a"]


@pytest.fixture(scope="session")
def admin_b_token(tokens):
    return tokens["clinic_admin_b"]


@pytest.fixture(scope="session")
def doctor_a_token(tokens):
    return tokens["doctor_a"]


@pytest.fixture(scope="session")
def doctor_b_token(tokens):
    return tokens["doctor_b"]


def _get_roles(token):
    r = requests.get(f"{API}/rbac/roles", headers=_hdr(token), timeout=15)
    assert r.status_code == 200, r.text
    return r.json()


def _find_role(roles, slug):
    return next((r for r in roles if r.get("slug") == slug), None)


class TestLoginSanity:
    """Regression: all clinic-A role logins still work post permission-resolution rewrite."""

    @pytest.mark.parametrize("key", [
        "receptionist_a", "nurse_a", "billing_a", "lab_a", "support_a", "doctor_a",
    ])
    def test_login_and_effective_perms(self, tokens, key):
        tok = tokens[key]
        r = requests.get(f"{API}/rbac/me/effective", headers=_hdr(tok), timeout=15)
        assert r.status_code == 200, r.text
        perms = r.json()["permissions"]
        assert isinstance(perms, list) and len(perms) > 0
        assert "dashboard.view" in perms


class TestRolesListVisibility:
    def test_super_admin_role_hidden_from_clinic_admin_list(self, admin_a_token):
        roles = _get_roles(admin_a_token)
        assert _find_role(roles, "super_admin") is None, "Super Admin role must not appear in clinic-scoped roles list"

    def test_all_system_roles_present_for_clinic_admin(self, admin_a_token):
        roles = _get_roles(admin_a_token)
        slugs = {r["slug"] for r in roles if r.get("is_system_role")}
        expected = {"doctor", "receptionist", "nurse", "billing_staff", "lab_staff", "support_staff", "clinic_admin", "patient"}
        assert expected.issubset(slugs), f"missing: {expected - slugs}"


class TestSuperAdminRoleLocked:
    def test_patch_super_admin_role_returns_400(self, super_token, admin_a_token):
        roles = _get_roles(super_token)
        sa = _find_role(roles, "super_admin")
        assert sa is not None
        r = requests.patch(
            f"{API}/rbac/roles/{sa['role_id']}",
            json={"name": "Hacked", "role_type": "platform", "permissions": []},
            headers=_hdr(super_token), timeout=15,
        )
        assert r.status_code == 400, r.text
        assert "cannot" in r.text.lower() or "never" in r.text.lower()


class TestClinicOverrideFlowAndTenantIsolation:
    """Full end-to-end: Clinic A customizes Doctor role -> override created,
    Clinic A doctor loses the permission immediately, Clinic B untouched,
    then reset-to-default restores original state for Clinic A."""

    def test_full_override_and_reset_cycle(self, admin_a_token, admin_b_token, doctor_a_token, doctor_b_token):
        # 1. Baseline: fetch global Doctor role as seen by clinic admin A (may already be
        #    customized if a previous run left it that way — handle both cases)
        roles_a_before = _get_roles(admin_a_token)
        doctor_a_before = _find_role(roles_a_before, "doctor")
        assert doctor_a_before is not None

        if doctor_a_before.get("clinic_id"):
            # Already customized from a previous run — reset first so the test
            # starts from a clean global-template baseline.
            requests.delete(f"{API}/rbac/roles/{doctor_a_before['role_id']}", headers=_hdr(admin_a_token), timeout=15)
            roles_a_before = _get_roles(admin_a_token)
            doctor_a_before = _find_role(roles_a_before, "doctor")

        assert doctor_a_before.get("clinic_id") is None, "expected global template baseline"
        original_role_id = doctor_a_before["role_id"]
        original_perms = doctor_a_before["permissions"]
        original_count = len(original_perms)
        assert "encounters.close" in original_perms, "test precondition: doctor should default-hold encounters.close"

        # Sanity: doctor A currently has encounters.close in effective perms
        eff_a_before = requests.get(f"{API}/rbac/me/effective", headers=_hdr(doctor_a_token), timeout=15).json()["permissions"]
        assert "encounters.close" in eff_a_before

        # 2. Clinic Admin A edits Doctor role — removes encounters.close
        new_perms = [p for p in original_perms if p != "encounters.close"]
        patch_r = requests.patch(
            f"{API}/rbac/roles/{original_role_id}",
            json={"name": doctor_a_before["name"], "description": doctor_a_before.get("description"),
                  "permissions": new_perms, "role_type": "clinic"},
            headers=_hdr(admin_a_token), timeout=15,
        )
        assert patch_r.status_code == 200, patch_r.text
        body = patch_r.json()
        assert body.get("scope") == "clinic_override", body
        override_role_id = body["role_id"]
        assert override_role_id != original_role_id

        # 3. Roles list for Clinic A now shows CUSTOMIZED (clinic_id set), original global hidden
        roles_a_after = _get_roles(admin_a_token)
        doctor_a_after = _find_role(roles_a_after, "doctor")
        assert doctor_a_after is not None
        assert doctor_a_after["role_id"] == override_role_id
        assert doctor_a_after.get("clinic_id") is not None
        assert "encounters.close" not in doctor_a_after["permissions"]
        assert doctor_a_after["permission_count"] == original_count - 1
        # Global template must be hidden from the list now (dedup)
        assert not any(r["role_id"] == original_role_id for r in roles_a_after)

        # 4. Doctor A's effective perms lose encounters.close IMMEDIATELY (no reassignment)
        eff_a_after = requests.get(f"{API}/rbac/me/effective", headers=_hdr(doctor_a_token), timeout=15).json()["permissions"]
        assert "encounters.close" not in eff_a_after

        # 5. TENANT ISOLATION: Clinic B's Doctor role is untouched (still global default)
        roles_b = _get_roles(admin_b_token)
        doctor_b = _find_role(roles_b, "doctor")
        assert doctor_b is not None
        assert doctor_b.get("clinic_id") is None, "Clinic B's Doctor role must remain the global default"
        assert doctor_b["role_id"] == original_role_id
        assert "encounters.close" in doctor_b["permissions"]
        assert doctor_b["permission_count"] == original_count

        eff_b = requests.get(f"{API}/rbac/me/effective", headers=_hdr(doctor_b_token), timeout=15).json()["permissions"]
        assert "encounters.close" in eff_b, "Clinic A's customization leaked into Clinic B doctor's permissions!"

        # 6. Reset to default — deletes the clinic override
        del_r = requests.delete(f"{API}/rbac/roles/{override_role_id}", headers=_hdr(admin_a_token), timeout=15)
        assert del_r.status_code == 200, del_r.text

        roles_a_reset = _get_roles(admin_a_token)
        doctor_a_reset = _find_role(roles_a_reset, "doctor")
        assert doctor_a_reset is not None
        assert doctor_a_reset.get("clinic_id") is None
        assert doctor_a_reset["role_id"] == original_role_id
        assert "encounters.close" in doctor_a_reset["permissions"]
        assert doctor_a_reset["permission_count"] == original_count

        eff_a_reset = requests.get(f"{API}/rbac/me/effective", headers=_hdr(doctor_a_token), timeout=15).json()["permissions"]
        assert "encounters.close" in eff_a_reset


class TestSuperAdminEditsGlobalTemplate:
    def test_super_admin_edit_updates_global_template_in_place(self, super_token):
        roles = _get_roles(super_token)
        lab = _find_role(roles, "lab_staff")
        assert lab is not None
        assert lab.get("clinic_id") is None
        original_perms = lab["permissions"]
        # No-op edit (same perms) just to confirm scope == platform_default and no override created
        patch_r = requests.patch(
            f"{API}/rbac/roles/{lab['role_id']}",
            json={"name": lab["name"], "description": lab.get("description"),
                  "permissions": original_perms, "role_type": "clinic"},
            headers=_hdr(super_token), timeout=15,
        )
        assert patch_r.status_code == 200, patch_r.text
        assert patch_r.json().get("scope") == "platform_default"
        # Still one global Lab Staff role, no clinic override introduced
        roles_after = _get_roles(super_token)
        lab_matches = [r for r in roles_after if r["slug"] == "lab_staff"]
        assert len(lab_matches) == 1
        assert lab_matches[0]["role_id"] == lab["role_id"]


class TestRegressionCustomRoleAndIsolation:
    def test_create_custom_role_still_works(self, admin_a_token):
        name = f"TEST_custom_role_{uuid.uuid4().hex[:6]}"
        r = requests.post(
            f"{API}/rbac/roles",
            json={"name": name, "description": "regression check", "role_type": "clinic",
                  "permissions": ["patients.view", "appointments.view"]},
            headers=_hdr(admin_a_token), timeout=15,
        )
        assert r.status_code == 200, r.text
        role = r.json()
        assert role["is_system_role"] is False
        assert set(role["permissions"]) == {"patients.view", "appointments.view"}
        # cleanup
        requests.delete(f"{API}/rbac/roles/{role['role_id']}", headers=_hdr(admin_a_token), timeout=15)

    def test_clinic_admin_a_cannot_view_clinic_b_users(self, admin_a_token, admin_b_token):
        a_users = requests.get(f"{API}/rbac/users", headers=_hdr(admin_a_token), timeout=15).json()
        b_users = requests.get(f"{API}/rbac/users", headers=_hdr(admin_b_token), timeout=15).json()
        a_emails = {u["email"] for u in a_users}
        b_emails = {u["email"] for u in b_users}
        assert "clinicadmin2@medigenie.in" not in a_emails
        assert "clinicadmin1@medigenie.in" not in b_emails

    def test_clinic_admin_a_cannot_edit_clinic_b_custom_role(self, admin_a_token, admin_b_token):
        # Create a clinic-B-only custom role, then try to PATCH it as admin A
        name = f"TEST_clinicB_role_{uuid.uuid4().hex[:6]}"
        r = requests.post(
            f"{API}/rbac/roles",
            json={"name": name, "role_type": "clinic", "permissions": ["patients.view"]},
            headers=_hdr(admin_b_token), timeout=15,
        )
        assert r.status_code == 200, r.text
        role_id = r.json()["role_id"]
        try:
            patch_r = requests.patch(
                f"{API}/rbac/roles/{role_id}",
                json={"name": "hijacked", "role_type": "clinic", "permissions": []},
                headers=_hdr(admin_a_token), timeout=15,
            )
            assert patch_r.status_code == 403, patch_r.text
        finally:
            requests.delete(f"{API}/rbac/roles/{role_id}", headers=_hdr(admin_b_token), timeout=15)
