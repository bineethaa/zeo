"""RBAC iteration-1 tests: permissions catalog, roles CRUD/clone, users CRUD,
soft-delete + restore, tenant isolation, export CSVs, audit logs."""
import os
import uuid
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "https://healthcare-cms-4.preview.emergentagent.com").rstrip("/")
API = f"{BASE_URL}/api"

CREDS = {
    "super_admin":    ("superadmin@medigenie.in", "password123"),
    "clinic_admin":   ("admin@sunrise.in",        "password123"),
    "clinic_admin_b": ("admin@citydental.in",     "password123"),
    "doctor":         ("anjali@sunrise.in",       "password123"),
    "receptionist":   ("reception@sunrise.in",    "password123"),
    "patient":        ("arjun@example.com",       "password123"),
}


def _login(email, password):
    r = requests.post(f"{API}/auth/login", json={"email": email, "password": password}, timeout=15)
    assert r.status_code == 200, f"login {email}: {r.status_code} {r.text}"
    return r.json()


def _hdr(t):
    return {"Authorization": f"Bearer {t}"}


@pytest.fixture(scope="session")
def tokens():
    return {role: _login(email, pw) for role, (email, pw) in CREDS.items()}


def _tok(t):
    return t.get("token") or t.get("access_token")


@pytest.fixture(scope="session")
def super_token(tokens):
    return _tok(tokens["super_admin"])


@pytest.fixture(scope="session")
def admin_token(tokens):
    return _tok(tokens["clinic_admin"])


@pytest.fixture(scope="session")
def admin_b_token(tokens):
    return _tok(tokens["clinic_admin_b"])


@pytest.fixture(scope="session")
def doctor_token(tokens):
    return _tok(tokens["doctor"])


@pytest.fixture(scope="session")
def patient_token(tokens):
    return _tok(tokens["patient"])


# ---------- Permissions catalog ----------
class TestPermissionsCatalog:
    def test_list_permissions_structure(self, admin_token):
        r = requests.get(f"{API}/rbac/permissions", headers=_hdr(admin_token), timeout=15)
        assert r.status_code == 200
        data = r.json()
        assert "permissions" in data and "sensitive_slugs" in data and "effective" in data
        perms = data["permissions"]
        # ~80 permissions catalog
        assert len(perms) >= 70, f"expected ~80 permissions, got {len(perms)}"
        sample = perms[0]
        for k in ("slug", "module", "action", "name", "is_sensitive"):
            assert k in sample, f"missing {k} in permission entry"
        # sensitive_slugs is a non-empty subset of slugs
        all_slugs = {p["slug"] for p in perms}
        assert set(data["sensitive_slugs"]).issubset(all_slugs)
        assert len(data["sensitive_slugs"]) > 0
        # effective is a list of slugs the caller has
        assert isinstance(data["effective"], list)
        assert "dashboard.view" in data["effective"]

    def test_me_effective(self, admin_token):
        r = requests.get(f"{API}/rbac/me/effective", headers=_hdr(admin_token), timeout=15)
        assert r.status_code == 200
        body = r.json()
        assert "permissions" in body and isinstance(body["permissions"], list)
        # clinic_admin should have roles.create + patients.export
        assert "roles.create" in body["permissions"]
        assert "patients.export" in body["permissions"]

    def test_me_effective_super_admin(self, super_token):
        r = requests.get(f"{API}/rbac/me/effective", headers=_hdr(super_token), timeout=15)
        assert r.status_code == 200
        perms = r.json()["permissions"]
        # super_admin gets everything
        assert "clinics.create" in perms
        assert "subscriptions.edit" in perms


# ---------- Roles ----------
class TestRoles:
    def test_clinic_admin_lists_only_own_clinic_roles(self, admin_token, admin_b_token):
        a = requests.get(f"{API}/rbac/roles", headers=_hdr(admin_token), timeout=15).json()
        b = requests.get(f"{API}/rbac/roles", headers=_hdr(admin_b_token), timeout=15).json()
        # No clinic_id leakage: each non-system role visible to A is either system OR clinic_id == A's clinic
        # We compare clinic_ids on non-system rows
        a_clinic_ids = {r.get("clinic_id") for r in a if not r.get("is_system_role") and r.get("clinic_id")}
        b_clinic_ids = {r.get("clinic_id") for r in b if not r.get("is_system_role") and r.get("clinic_id")}
        assert a_clinic_ids.isdisjoint(b_clinic_ids) or (not a_clinic_ids and not b_clinic_ids)
        # System roles are visible to both
        a_sys = {r["slug"] for r in a if r.get("is_system_role")}
        b_sys = {r["slug"] for r in b if r.get("is_system_role")}
        assert "clinic_admin" in a_sys
        assert "clinic_admin" in b_sys

    def test_doctor_role_list_403(self, doctor_token):
        r = requests.get(f"{API}/rbac/roles", headers=_hdr(doctor_token), timeout=15)
        assert r.status_code == 403

    def test_patient_users_list_403(self, patient_token):
        r = requests.get(f"{API}/rbac/users", headers=_hdr(patient_token), timeout=15)
        assert r.status_code == 403

    def test_create_custom_role_filtered_permissions(self, admin_token):
        name = f"TEST_role_{uuid.uuid4().hex[:6]}"
        payload = {
            "name": name,
            "description": "test",
            "role_type": "clinic",
            "permissions": ["patients.view", "appointments.view"],
        }
        r = requests.post(f"{API}/rbac/roles", json=payload, headers=_hdr(admin_token), timeout=15)
        assert r.status_code == 200, r.text
        role = r.json()
        assert role["name"] == name
        assert role["is_system_role"] is False
        assert set(role["permissions"]) == {"patients.view", "appointments.view"}
        assert "role_id" in role
        # Cleanup
        requests.delete(f"{API}/rbac/roles/{role['role_id']}", headers=_hdr(admin_token), timeout=15)

    def test_create_role_blocks_unowned_permission(self, admin_token):
        # clinic_admin does not have clinics.create -> should 403
        payload = {
            "name": f"TEST_role_bad_{uuid.uuid4().hex[:6]}",
            "role_type": "clinic",
            "permissions": ["clinics.create"],
        }
        r = requests.post(f"{API}/rbac/roles", json=payload, headers=_hdr(admin_token), timeout=15)
        assert r.status_code == 403, r.text

    def test_edit_system_role_400(self, admin_token):
        roles = requests.get(f"{API}/rbac/roles", headers=_hdr(admin_token), timeout=15).json()
        sys_doc = next((r for r in roles if r.get("is_system_role") and r["slug"] == "doctor"), None)
        assert sys_doc is not None
        r = requests.patch(
            f"{API}/rbac/roles/{sys_doc['role_id']}",
            json={"name": "Hack", "role_type": "clinic", "permissions": []},
            headers=_hdr(admin_token), timeout=15)
        assert r.status_code == 400
        assert "System roles" in r.text or "system" in r.text.lower()

    def test_delete_system_role_400(self, admin_token):
        roles = requests.get(f"{API}/rbac/roles", headers=_hdr(admin_token), timeout=15).json()
        sys_role = next((r for r in roles if r.get("is_system_role") and r["slug"] == "doctor"), None)
        assert sys_role is not None
        r = requests.delete(f"{API}/rbac/roles/{sys_role['role_id']}", headers=_hdr(admin_token), timeout=15)
        assert r.status_code == 400

    def test_clone_role_from_template(self, admin_token):
        new_name = f"TEST_clone_{uuid.uuid4().hex[:6]}"
        r = requests.post(
            f"{API}/rbac/roles/clone",
            json={"source_template_slug": "receptionist", "new_name": new_name},
            headers=_hdr(admin_token), timeout=15)
        assert r.status_code == 200, r.text
        role = r.json()
        assert role["name"] == new_name
        assert role["is_system_role"] is False
        # All cloned perms must be a subset of actor's permissions
        eff = set(requests.get(f"{API}/rbac/me/effective", headers=_hdr(admin_token)).json()["permissions"])
        assert set(role["permissions"]).issubset(eff)
        assert len(role["permissions"]) > 0
        # Soft-delete custom role
        d = requests.delete(f"{API}/rbac/roles/{role['role_id']}", headers=_hdr(admin_token), timeout=15)
        assert d.status_code == 200


# ---------- Users CRUD + soft-delete ----------
class TestUsersCRUD:
    def test_tenant_isolation_users(self, admin_token, admin_b_token):
        a = requests.get(f"{API}/rbac/users", headers=_hdr(admin_token), timeout=15)
        b = requests.get(f"{API}/rbac/users", headers=_hdr(admin_b_token), timeout=15)
        assert a.status_code == 200 and b.status_code == 200
        a_emails = {u["email"] for u in a.json()}
        b_emails = {u["email"] for u in b.json()}
        assert "admin@sunrise.in" in a_emails
        assert "admin@citydental.in" in b_emails
        assert "admin@citydental.in" not in a_emails
        assert "admin@sunrise.in" not in b_emails
        # assigned_roles field present
        for u in a.json():
            assert "assigned_roles" in u

    def test_create_update_delete_restore_user(self, admin_token):
        email = f"test_{uuid.uuid4().hex[:8]}@sunrise.in"
        # CREATE
        cr = requests.post(f"{API}/rbac/users", headers=_hdr(admin_token), timeout=15, json={
            "name": "TEST User", "email": email, "phone": "+919999990001",
            "password": "password123", "role_ids": [], "role_slug_fallback": "receptionist",
        })
        assert cr.status_code == 200, cr.text
        uid = cr.json()["user_id"]
        assert cr.json()["email"] == email

        # Duplicate email -> 400
        dup = requests.post(f"{API}/rbac/users", headers=_hdr(admin_token), timeout=15, json={
            "name": "Dup", "email": email, "password": "password123", "role_ids": [],
        })
        assert dup.status_code == 400

        # PATCH update name
        up = requests.patch(f"{API}/rbac/users/{uid}", headers=_hdr(admin_token),
                            json={"name": "TEST User Updated"}, timeout=15)
        assert up.status_code == 200
        got = requests.get(f"{API}/rbac/users/{uid}", headers=_hdr(admin_token), timeout=15).json()
        assert got["user"]["name"] == "TEST User Updated"

        # DELETE (soft)
        d = requests.delete(f"{API}/rbac/users/{uid}", headers=_hdr(admin_token), timeout=15)
        assert d.status_code == 200
        # Default list excludes deleted
        listed = requests.get(f"{API}/rbac/users", headers=_hdr(admin_token), timeout=15).json()
        assert uid not in [u["user_id"] for u in listed]
        # include_deleted=true shows it
        listed_all = requests.get(f"{API}/rbac/users?include_deleted=true",
                                  headers=_hdr(admin_token), timeout=15).json()
        match = next((u for u in listed_all if u["user_id"] == uid), None)
        assert match is not None
        assert match.get("status") == "suspended"
        assert match.get("deleted_at") is not None

        # RESTORE
        rs = requests.post(f"{API}/rbac/users/{uid}/restore", headers=_hdr(admin_token), timeout=15)
        assert rs.status_code == 200
        again = requests.get(f"{API}/rbac/users/{uid}", headers=_hdr(admin_token), timeout=15).json()
        assert again["user"].get("status") == "active"
        assert not again["user"].get("deleted_at")

    def test_cannot_delete_self(self, admin_token):
        me = requests.get(f"{API}/auth/me", headers=_hdr(admin_token), timeout=15).json()
        my_id = me["user_id"]
        r = requests.delete(f"{API}/rbac/users/{my_id}", headers=_hdr(admin_token), timeout=15)
        assert r.status_code == 400


# ---------- Patients soft-delete ----------
class TestPatientsSoftDelete:
    def test_soft_delete_and_restore_patient(self, admin_token):
        # Get one existing patient from this clinic
        pats = requests.get(f"{API}/clinic/patients", headers=_hdr(admin_token), timeout=15).json()
        assert isinstance(pats, list) and len(pats) > 0
        pid = pats[0]["patient_id"]

        d = requests.delete(f"{API}/clinic/patients/{pid}", headers=_hdr(admin_token), timeout=15)
        assert d.status_code == 200, d.text

        after = requests.get(f"{API}/clinic/patients", headers=_hdr(admin_token), timeout=15).json()
        assert pid not in [p["patient_id"] for p in after]

        with_del = requests.get(f"{API}/clinic/patients?include_deleted=true",
                                headers=_hdr(admin_token), timeout=15).json()
        assert pid in [p["patient_id"] for p in with_del]

        rs = requests.post(f"{API}/clinic/patients/{pid}/restore",
                           headers=_hdr(admin_token), timeout=15)
        assert rs.status_code == 200
        restored = requests.get(f"{API}/clinic/patients", headers=_hdr(admin_token), timeout=15).json()
        assert pid in [p["patient_id"] for p in restored]


# ---------- CSV exports ----------
class TestExports:
    @pytest.mark.parametrize("path", [
        "patients.csv", "appointments.csv", "invoices.csv",
        "audit-logs.csv", "doctors.csv",
    ])
    def test_export_clinic_admin(self, admin_token, path):
        r = requests.get(f"{API}/export/{path}", headers=_hdr(admin_token), timeout=20)
        assert r.status_code == 200, f"{path}: {r.status_code} {r.text[:200]}"
        ctype = r.headers.get("content-type", "")
        assert "text/csv" in ctype, f"{path} content-type={ctype}"
        # ASCII header row
        first_line = r.text.split("\n", 1)[0]
        assert first_line, f"{path}: empty CSV"
        # Header is ASCII (not non-ASCII like ₹)
        assert first_line.encode("ascii", "ignore").decode("ascii") == first_line, \
            f"{path}: header has non-ASCII: {first_line!r}"

    def test_export_doctor_role_denied(self, doctor_token):
        r = requests.get(f"{API}/export/patients.csv", headers=_hdr(doctor_token), timeout=15)
        # doctor lacks patients.export
        assert r.status_code == 403


# ---------- Audit logs ----------
class TestAuditLogs:
    def test_role_and_user_actions_logged(self, admin_token, super_token):
        # Trigger one of each: role create + role delete + user create + user delete + user restore
        rname = f"TEST_audit_role_{uuid.uuid4().hex[:6]}"
        cr = requests.post(f"{API}/rbac/roles", headers=_hdr(admin_token), json={
            "name": rname, "role_type": "clinic", "permissions": ["patients.view"],
        }, timeout=15)
        assert cr.status_code == 200
        rid = cr.json()["role_id"]
        requests.delete(f"{API}/rbac/roles/{rid}", headers=_hdr(admin_token), timeout=15)

        uemail = f"audit_{uuid.uuid4().hex[:6]}@sunrise.in"
        uc = requests.post(f"{API}/rbac/users", headers=_hdr(admin_token), json={
            "name": "AuditU", "email": uemail, "password": "password123",
            "role_ids": [], "role_slug_fallback": "receptionist",
        }, timeout=15)
        assert uc.status_code == 200
        uid = uc.json()["user_id"]
        requests.delete(f"{API}/rbac/users/{uid}", headers=_hdr(admin_token), timeout=15)
        requests.post(f"{API}/rbac/users/{uid}/restore", headers=_hdr(admin_token), timeout=15)

        # Read audit logs as super_admin via admin route
        logs = requests.get(f"{API}/admin/audit-logs", headers=_hdr(super_token), timeout=15)
        assert logs.status_code == 200, logs.text
        actions = {row.get("action") for row in logs.json()}
        for needed in ("role_create", "role_delete", "user_create", "user_delete", "user_restore"):
            assert needed in actions, f"audit log missing {needed}; saw {actions}"

    def test_patient_delete_restore_audit(self, admin_token, super_token):
        pats = requests.get(f"{API}/clinic/patients", headers=_hdr(admin_token), timeout=15).json()
        assert pats
        pid = pats[0]["patient_id"]
        requests.delete(f"{API}/clinic/patients/{pid}", headers=_hdr(admin_token), timeout=15)
        requests.post(f"{API}/clinic/patients/{pid}/restore", headers=_hdr(admin_token), timeout=15)
        logs = requests.get(f"{API}/admin/audit-logs", headers=_hdr(super_token), timeout=15).json()
        actions = {row.get("action") for row in logs}
        assert "patient_delete" in actions, f"missing patient_delete; saw {actions}"
        assert "patient_restore" in actions, f"missing patient_restore; saw {actions}"


# ---------- Backwards compatibility ----------
class TestBackwardsCompat:
    def test_login(self):
        r = requests.post(f"{API}/auth/login",
                          json={"email": "admin@sunrise.in", "password": "password123"}, timeout=15)
        assert r.status_code == 200
        body = r.json()
        assert ("token" in body) or ("access_token" in body)

    def test_me(self, admin_token):
        r = requests.get(f"{API}/auth/me", headers=_hdr(admin_token), timeout=15)
        assert r.status_code == 200 and r.json().get("email") == "admin@sunrise.in"

    def test_doctors_appointments_suggestions(self, admin_token):
        r1 = requests.get(f"{API}/clinic/doctors", headers=_hdr(admin_token), timeout=15)
        assert r1.status_code == 200
        r2 = requests.get(f"{API}/appointments", headers=_hdr(admin_token), timeout=15)
        assert r2.status_code == 200
        r3 = requests.get(f"{API}/assistant/suggestions", headers=_hdr(admin_token), timeout=15)
        assert r3.status_code == 200
