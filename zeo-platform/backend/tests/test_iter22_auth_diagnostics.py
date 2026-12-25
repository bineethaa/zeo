"""
Iteration 22: Auth Diagnostics Panel Tests
- Super Admin can access /api/admin/auth/diagnostics
- Non-super-admin users are blocked from diagnostics endpoint
- Encounter role gates remain intact (doctor editable, others read-only)
- Patient access restrictions remain intact
"""
import pytest
import requests
import os

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "").rstrip("/")


@pytest.fixture(scope="module")
def super_admin_token():
    """Login as super admin"""
    resp = requests.post(
        f"{BASE_URL}/api/auth/login",
        json={"email": "superadmin@medigenie.in", "password": "password123"},
    )
    assert resp.status_code == 200, f"Super admin login failed: {resp.text}"
    return resp.json()["token"]


@pytest.fixture(scope="module")
def clinic_admin_token():
    """Login as clinic admin"""
    resp = requests.post(
        f"{BASE_URL}/api/auth/login",
        json={"email": "admin@sunrise.in", "password": "password123"},
    )
    assert resp.status_code == 200, f"Clinic admin login failed: {resp.text}"
    return resp.json()["token"]


@pytest.fixture(scope="module")
def doctor_token():
    """Login as doctor"""
    resp = requests.post(
        f"{BASE_URL}/api/auth/login",
        json={"email": "anjali@sunrise.in", "password": "password123"},
    )
    assert resp.status_code == 200, f"Doctor login failed: {resp.text}"
    return resp.json()["token"]


@pytest.fixture(scope="module")
def receptionist_token():
    """Login as receptionist"""
    resp = requests.post(
        f"{BASE_URL}/api/auth/login",
        json={"email": "reception@sunrise.in", "password": "password123"},
    )
    assert resp.status_code == 200, f"Receptionist login failed: {resp.text}"
    return resp.json()["token"]


@pytest.fixture(scope="module")
def patient_token():
    """Login as patient"""
    resp = requests.post(
        f"{BASE_URL}/api/auth/login",
        json={"email": "arjun@example.com", "password": "password123"},
    )
    assert resp.status_code == 200, f"Patient login failed: {resp.text}"
    return resp.json()["token"]


class TestAuthDiagnosticsEndpoint:
    """Tests for the new /api/admin/auth/diagnostics endpoint"""

    def test_super_admin_can_access_diagnostics(self, super_admin_token):
        """Super admin should be able to access auth diagnostics"""
        resp = requests.get(
            f"{BASE_URL}/api/admin/auth/diagnostics",
            headers={"Authorization": f"Bearer {super_admin_token}"},
        )
        assert resp.status_code == 200, f"Expected 200, got {resp.status_code}: {resp.text}"
        
        data = resp.json()
        # Verify response structure
        assert "checked_at" in data
        assert "overall_status" in data
        assert "token_health" in data
        assert "me_snapshot" in data
        assert "recent_auth_events" in data
        
        # Verify token health structure
        th = data["token_health"]
        assert "bearer_present" in th
        assert "bearer_valid" in th
        assert "cookie_present" in th
        assert "transport_detected" in th
        
        # Verify me snapshot
        me = data["me_snapshot"]
        assert me["role"] == "super_admin"
        assert me["email"] == "superadmin@medigenie.in"

    def test_clinic_admin_blocked_from_diagnostics(self, clinic_admin_token):
        """Clinic admin should NOT be able to access auth diagnostics"""
        resp = requests.get(
            f"{BASE_URL}/api/admin/auth/diagnostics",
            headers={"Authorization": f"Bearer {clinic_admin_token}"},
        )
        assert resp.status_code == 403, f"Expected 403, got {resp.status_code}"
        assert "super_admin" in resp.json().get("detail", "").lower()

    def test_doctor_blocked_from_diagnostics(self, doctor_token):
        """Doctor should NOT be able to access auth diagnostics"""
        resp = requests.get(
            f"{BASE_URL}/api/admin/auth/diagnostics",
            headers={"Authorization": f"Bearer {doctor_token}"},
        )
        assert resp.status_code == 403, f"Expected 403, got {resp.status_code}"

    def test_receptionist_blocked_from_diagnostics(self, receptionist_token):
        """Receptionist should NOT be able to access auth diagnostics"""
        resp = requests.get(
            f"{BASE_URL}/api/admin/auth/diagnostics",
            headers={"Authorization": f"Bearer {receptionist_token}"},
        )
        assert resp.status_code == 403, f"Expected 403, got {resp.status_code}"

    def test_patient_blocked_from_diagnostics(self, patient_token):
        """Patient should NOT be able to access auth diagnostics"""
        resp = requests.get(
            f"{BASE_URL}/api/admin/auth/diagnostics",
            headers={"Authorization": f"Bearer {patient_token}"},
        )
        assert resp.status_code == 403, f"Expected 403, got {resp.status_code}"

    def test_unauthenticated_blocked_from_diagnostics(self):
        """Unauthenticated request should be blocked"""
        resp = requests.get(f"{BASE_URL}/api/admin/auth/diagnostics")
        assert resp.status_code == 401, f"Expected 401, got {resp.status_code}"


class TestAuditLogsEndpointRegression:
    """Verify existing audit logs endpoint still works"""

    def test_super_admin_can_access_audit_logs(self, super_admin_token):
        """Super admin should still be able to access audit logs"""
        resp = requests.get(
            f"{BASE_URL}/api/admin/audit-logs?limit=10",
            headers={"Authorization": f"Bearer {super_admin_token}"},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert "rows" in data
        assert "total" in data

    def test_audit_logs_meta_filters(self, super_admin_token):
        """Audit logs meta filters endpoint should work"""
        resp = requests.get(
            f"{BASE_URL}/api/admin/audit-logs/meta/filters",
            headers={"Authorization": f"Bearer {super_admin_token}"},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert "actions" in data
        assert "entity_types" in data


class TestEncounterRoleGatesRegression:
    """Verify encounter role gates remain intact"""

    @pytest.fixture(scope="class")
    def encounter_id(self, doctor_token):
        """Get an encounter ID for testing"""
        resp = requests.get(
            f"{BASE_URL}/api/encounters?limit=1",
            headers={"Authorization": f"Bearer {doctor_token}"},
        )
        if resp.status_code == 200 and resp.json():
            return resp.json()[0]["encounter_id"]
        pytest.skip("No encounters available for testing")

    def test_doctor_can_edit_encounter(self, doctor_token, encounter_id):
        """Doctor should be able to edit encounters"""
        resp = requests.patch(
            f"{BASE_URL}/api/encounters/{encounter_id}",
            headers={"Authorization": f"Bearer {doctor_token}"},
            json={"clinical_notes": "Test note from doctor - iter22 regression test"},
        )
        assert resp.status_code == 200, f"Doctor edit failed: {resp.text}"
        assert resp.json().get("ok") is True

    def test_receptionist_blocked_from_editing_encounter(self, receptionist_token, encounter_id):
        """Receptionist should NOT be able to edit encounters"""
        resp = requests.patch(
            f"{BASE_URL}/api/encounters/{encounter_id}",
            headers={"Authorization": f"Bearer {receptionist_token}"},
            json={"clinical_notes": "Test note from receptionist - should fail"},
        )
        assert resp.status_code == 403, f"Expected 403, got {resp.status_code}"

    def test_patient_blocked_from_editing_encounter(self, patient_token, encounter_id):
        """Patient should NOT be able to edit encounters"""
        resp = requests.patch(
            f"{BASE_URL}/api/encounters/{encounter_id}",
            headers={"Authorization": f"Bearer {patient_token}"},
            json={"clinical_notes": "Test note from patient - should fail"},
        )
        assert resp.status_code == 403, f"Expected 403, got {resp.status_code}"


class TestPatientAccessRestrictionsRegression:
    """Verify patient access restrictions remain intact"""

    def test_patient_cannot_access_other_patient_data(self, patient_token):
        """Patient should NOT be able to access another patient's data"""
        # pat_0d778960fdc7 is QB Patient Test, not Arjun
        resp = requests.get(
            f"{BASE_URL}/api/patients/pat_0d778960fdc7",
            headers={"Authorization": f"Bearer {patient_token}"},
        )
        # Should return 404 (not found) or 403 (forbidden)
        assert resp.status_code in [403, 404], f"Expected 403/404, got {resp.status_code}"
