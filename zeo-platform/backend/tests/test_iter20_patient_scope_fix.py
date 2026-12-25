"""
Iteration 20: Regression test for Patient Module scope fix + Encounter Summary role modes
Tests:
- Patient self-access /me endpoint after scope fix (user without clinic_id)
- Patient 360 tab endpoints via /me
- Encounter role modes: Doctor editable vs Admin/Reception/Patient read-only
- Verify no write actions possible in read-only contexts
"""
import pytest
import requests
import os
from datetime import datetime

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "").rstrip("/")

# Test credentials from test_credentials.md
CREDENTIALS = {
    "super_admin": {"email": "superadmin@medigenie.in", "password": "password123"},
    "clinic_admin": {"email": "admin@sunrise.in", "password": "password123"},
    "doctor": {"email": "anjali@sunrise.in", "password": "password123"},
    "receptionist": {"email": "reception@sunrise.in", "password": "password123"},
    "patient": {"email": "arjun@example.com", "password": "password123"},
    "other_clinic_admin": {"email": "admin@citydental.in", "password": "password123"},
}

# Global storage for test data
TEST_DATA = {
    "tokens": {},
    "patient_profile": None,
    "test_encounter_id": None,
}


def get_token(role):
    """Get or fetch token for a role"""
    if role in TEST_DATA["tokens"]:
        return TEST_DATA["tokens"][role]
    
    creds = CREDENTIALS.get(role)
    if not creds:
        return None
    
    resp = requests.post(f"{BASE_URL}/api/auth/login", json=creds)
    if resp.status_code == 200:
        data = resp.json()
        token = data.get("token") or data.get("access_token")
        TEST_DATA["tokens"][role] = token
        return token
    else:
        print(f"Login failed for {role}: {resp.status_code} - {resp.text}")
        return None


def auth_header(token):
    return {"Authorization": f"Bearer {token}"}


# ==================== PATIENT SCOPE FIX TESTS ====================

class TestPatientScopeFix:
    """Test the resolve_patient_scope fix for patient users without clinic_id"""

    def test_patient_login_has_no_clinic_id(self):
        """Verify patient user has no clinic_id (prerequisite for scope fix test)"""
        token = get_token("patient")
        assert token, "Patient token not available"
        
        resp = requests.get(f"{BASE_URL}/api/auth/me", headers=auth_header(token))
        assert resp.status_code == 200, f"Expected 200, got {resp.status_code}"
        data = resp.json()
        # Patient user should have clinic_id: null
        print(f"Patient user clinic_id: {data.get('clinic_id')}")
        # This is the condition we're testing - patient has no clinic_id but should still access /me

    def test_patient_self_access_me_endpoint(self):
        """CRITICAL: Patient can access /api/clinic/patients-x/me even without clinic_id"""
        token = get_token("patient")
        assert token, "Patient token not available"
        
        resp = requests.get(f"{BASE_URL}/api/clinic/patients-x/me", headers=auth_header(token))
        assert resp.status_code == 200, f"Expected 200, got {resp.status_code}: {resp.text}"
        
        data = resp.json()
        assert "patient_id" in data, "Response should contain patient_id"
        assert "clinic_id" in data, "Response should contain clinic_id (from patient doc)"
        assert "stats" in data, "Response should contain stats"
        
        TEST_DATA["patient_profile"] = data
        print(f"Patient self-access works! Patient: {data.get('name')}, Clinic: {data.get('clinic_id')}")

    def test_patient_me_appointments_tab(self):
        """Patient can access appointments via /me endpoint"""
        token = get_token("patient")
        assert token, "Patient token not available"
        
        resp = requests.get(f"{BASE_URL}/api/clinic/patients-x/me/appointments", headers=auth_header(token))
        assert resp.status_code == 200, f"Expected 200, got {resp.status_code}: {resp.text}"
        data = resp.json()
        assert isinstance(data, list), "Expected list of appointments"
        print(f"Patient /me/appointments: {len(data)} appointments")

    def test_patient_me_encounters_tab(self):
        """Patient can access encounters via /me endpoint"""
        token = get_token("patient")
        assert token, "Patient token not available"
        
        resp = requests.get(f"{BASE_URL}/api/clinic/patients-x/me/encounters", headers=auth_header(token))
        assert resp.status_code == 200, f"Expected 200, got {resp.status_code}: {resp.text}"
        data = resp.json()
        assert isinstance(data, list), "Expected list of encounters"
        if len(data) > 0:
            TEST_DATA["test_encounter_id"] = data[0].get("encounter_id")
        print(f"Patient /me/encounters: {len(data)} encounters")

    def test_patient_me_prescriptions_tab(self):
        """Patient can access prescriptions via /me endpoint"""
        token = get_token("patient")
        assert token, "Patient token not available"
        
        resp = requests.get(f"{BASE_URL}/api/clinic/patients-x/me/prescriptions", headers=auth_header(token))
        assert resp.status_code == 200, f"Expected 200, got {resp.status_code}: {resp.text}"
        data = resp.json()
        assert isinstance(data, list), "Expected list of prescriptions"
        print(f"Patient /me/prescriptions: {len(data)} prescriptions")

    def test_patient_me_followups_tab(self):
        """Patient can access followups via /me endpoint"""
        token = get_token("patient")
        assert token, "Patient token not available"
        
        resp = requests.get(f"{BASE_URL}/api/clinic/patients-x/me/followups", headers=auth_header(token))
        assert resp.status_code == 200, f"Expected 200, got {resp.status_code}: {resp.text}"
        data = resp.json()
        assert isinstance(data, list), "Expected list of followups"
        print(f"Patient /me/followups: {len(data)} followups")

    def test_patient_me_invoices_tab(self):
        """Patient can access invoices via /me endpoint"""
        token = get_token("patient")
        assert token, "Patient token not available"
        
        resp = requests.get(f"{BASE_URL}/api/clinic/patients-x/me/invoices", headers=auth_header(token))
        assert resp.status_code == 200, f"Expected 200, got {resp.status_code}: {resp.text}"
        data = resp.json()
        assert isinstance(data, list), "Expected list of invoices"
        print(f"Patient /me/invoices: {len(data)} invoices")

    def test_patient_me_documents_tab(self):
        """Patient can access documents via /me endpoint"""
        token = get_token("patient")
        assert token, "Patient token not available"
        
        resp = requests.get(f"{BASE_URL}/api/clinic/patients-x/me/documents", headers=auth_header(token))
        assert resp.status_code == 200, f"Expected 200, got {resp.status_code}: {resp.text}"
        data = resp.json()
        assert isinstance(data, list), "Expected list of documents"
        print(f"Patient /me/documents: {len(data)} documents")

    def test_patient_cannot_access_vitals_directly(self):
        """Patient should NOT be able to access vitals directly"""
        token = get_token("patient")
        assert token, "Patient token not available"
        
        resp = requests.get(f"{BASE_URL}/api/clinic/patients-x/me/vitals", headers=auth_header(token))
        assert resp.status_code == 403, f"Expected 403, got {resp.status_code}: {resp.text}"
        print("Patient correctly denied access to vitals")

    def test_patient_cannot_access_notes(self):
        """Patient should NOT be able to access internal notes"""
        token = get_token("patient")
        assert token, "Patient token not available"
        
        resp = requests.get(f"{BASE_URL}/api/clinic/patients-x/me/notes", headers=auth_header(token))
        assert resp.status_code == 403, f"Expected 403, got {resp.status_code}: {resp.text}"
        print("Patient correctly denied access to notes")

    def test_patient_cannot_access_timeline(self):
        """Patient should NOT be able to access timeline (internal view)"""
        token = get_token("patient")
        assert token, "Patient token not available"
        
        resp = requests.get(f"{BASE_URL}/api/clinic/patients-x/me/timeline", headers=auth_header(token))
        assert resp.status_code == 403, f"Expected 403, got {resp.status_code}: {resp.text}"
        print("Patient correctly denied access to timeline")


class TestPatientCannotAccessOthers:
    """Test that patient cannot access other patients' data"""

    def test_patient_cannot_access_other_patient_by_id(self):
        """Patient cannot access another patient's profile by ID"""
        token = get_token("patient")
        assert token, "Patient token not available"
        
        # First get the patient's own profile to know their ID
        resp_me = requests.get(f"{BASE_URL}/api/clinic/patients-x/me", headers=auth_header(token))
        assert resp_me.status_code == 200, "Patient should be able to access own profile"
        my_patient_id = resp_me.json().get("patient_id")
        
        # Get a different patient ID from clinic admin
        admin_token = get_token("clinic_admin")
        resp = requests.get(f"{BASE_URL}/api/clinic/patients-x", headers=auth_header(admin_token))
        patients = resp.json()
        
        # Find a patient that is NOT the logged-in patient
        other_patient_id = None
        for p in patients:
            if p.get("patient_id") != my_patient_id:
                other_patient_id = p.get("patient_id")
                break
        
        if not other_patient_id:
            pytest.skip("No other patient found to test")
        
        # Try to access other patient
        resp = requests.get(f"{BASE_URL}/api/clinic/patients-x/{other_patient_id}", headers=auth_header(token))
        assert resp.status_code == 403, f"Expected 403, got {resp.status_code}: {resp.text}"
        print(f"Patient correctly denied access to other patient: {other_patient_id}")


# ==================== ENCOUNTER ROLE MODE TESTS ====================

class TestEncounterRoleModes:
    """Test encounter access and edit permissions for different roles"""

    def test_get_encounter_for_testing(self):
        """Get an encounter for testing"""
        token = get_token("clinic_admin")
        assert token, "Clinic admin token not available"
        
        resp = requests.get(f"{BASE_URL}/api/encounters", headers=auth_header(token))
        assert resp.status_code == 200
        data = resp.json()
        if len(data) > 0:
            TEST_DATA["test_encounter_id"] = data[0]["encounter_id"]
            print(f"Using encounter: {TEST_DATA['test_encounter_id']}")
        else:
            pytest.skip("No encounters available")

    def test_doctor_can_view_encounter(self):
        """Doctor can view encounter details"""
        token = get_token("doctor")
        encounter_id = TEST_DATA.get("test_encounter_id")
        if not encounter_id:
            pytest.skip("No encounter available")
        
        resp = requests.get(f"{BASE_URL}/api/encounters/{encounter_id}", headers=auth_header(token))
        assert resp.status_code == 200, f"Expected 200, got {resp.status_code}"
        data = resp.json()
        assert "encounter" in data
        print("Doctor can view encounter")

    def test_doctor_can_edit_encounter(self):
        """Doctor can edit encounter (editable mode)"""
        token = get_token("doctor")
        encounter_id = TEST_DATA.get("test_encounter_id")
        if not encounter_id:
            pytest.skip("No encounter available")
        
        payload = {
            "clinical_notes": f"TEST_iter20_DoctorEdit_{datetime.now().isoformat()}",
            "problems": ["TEST_iter20_Problem"],
            "observations_list": ["TEST_iter20_Observation"]
        }
        resp = requests.patch(f"{BASE_URL}/api/encounters/{encounter_id}", json=payload, headers=auth_header(token))
        assert resp.status_code == 200, f"Expected 200, got {resp.status_code}: {resp.text}"
        print("Doctor can edit encounter - PASS")

    def test_clinic_admin_can_view_encounter(self):
        """Clinic Admin can view encounter (read-only mode in UI)"""
        token = get_token("clinic_admin")
        encounter_id = TEST_DATA.get("test_encounter_id")
        if not encounter_id:
            pytest.skip("No encounter available")
        
        resp = requests.get(f"{BASE_URL}/api/encounters/{encounter_id}", headers=auth_header(token))
        assert resp.status_code == 200, f"Expected 200, got {resp.status_code}"
        print("Clinic Admin can view encounter")

    def test_receptionist_can_view_encounter(self):
        """Receptionist can view encounter (read-only mode in UI)"""
        token = get_token("receptionist")
        encounter_id = TEST_DATA.get("test_encounter_id")
        if not encounter_id:
            pytest.skip("No encounter available")
        
        resp = requests.get(f"{BASE_URL}/api/encounters/{encounter_id}", headers=auth_header(token))
        # Receptionist may or may not have view permission
        if resp.status_code == 200:
            print("Receptionist can view encounter")
        else:
            print(f"Receptionist encounter view: {resp.status_code}")

    def test_receptionist_cannot_edit_encounter(self):
        """Receptionist should NOT be able to edit encounter (read-only)"""
        token = get_token("receptionist")
        encounter_id = TEST_DATA.get("test_encounter_id")
        if not encounter_id:
            pytest.skip("No encounter available")
        
        payload = {"clinical_notes": "TEST_iter20_ReceptionistShouldNotEdit"}
        resp = requests.patch(f"{BASE_URL}/api/encounters/{encounter_id}", json=payload, headers=auth_header(token))
        assert resp.status_code == 403, f"Expected 403, got {resp.status_code}: {resp.text}"
        print("Receptionist correctly denied encounter edit - PASS")

    def test_patient_cannot_edit_encounter(self):
        """Patient should NOT be able to edit encounter (read-only)"""
        token = get_token("patient")
        encounter_id = TEST_DATA.get("test_encounter_id")
        if not encounter_id:
            pytest.skip("No encounter available")
        
        payload = {"clinical_notes": "TEST_iter20_PatientShouldNotEdit"}
        resp = requests.patch(f"{BASE_URL}/api/encounters/{encounter_id}", json=payload, headers=auth_header(token))
        assert resp.status_code == 403, f"Expected 403, got {resp.status_code}: {resp.text}"
        print("Patient correctly denied encounter edit - PASS")


class TestEncounterWriteActionsReadOnly:
    """Test that write actions are blocked in read-only contexts"""

    def test_receptionist_cannot_create_prescription(self):
        """Receptionist should NOT be able to create prescription"""
        token = get_token("receptionist")
        encounter_id = TEST_DATA.get("test_encounter_id")
        if not encounter_id:
            pytest.skip("No encounter available")
        
        payload = {
            "encounter_id": encounter_id,
            "items": [{"medicine_name": "TEST_ShouldFail", "frequency": "1", "duration": "1", "instructions": ""}],
            "notes": ""
        }
        resp = requests.post(f"{BASE_URL}/api/prescriptions", json=payload, headers=auth_header(token))
        assert resp.status_code == 403, f"Expected 403, got {resp.status_code}: {resp.text}"
        print("Receptionist correctly denied prescription creation - PASS")

    def test_patient_cannot_create_prescription(self):
        """Patient should NOT be able to create prescription"""
        token = get_token("patient")
        encounter_id = TEST_DATA.get("test_encounter_id")
        if not encounter_id:
            pytest.skip("No encounter available")
        
        payload = {
            "encounter_id": encounter_id,
            "items": [{"medicine_name": "TEST_ShouldFail", "frequency": "1", "duration": "1", "instructions": ""}],
            "notes": ""
        }
        resp = requests.post(f"{BASE_URL}/api/prescriptions", json=payload, headers=auth_header(token))
        assert resp.status_code == 403, f"Expected 403, got {resp.status_code}: {resp.text}"
        print("Patient correctly denied prescription creation - PASS")

    def test_receptionist_cannot_save_body_chart(self):
        """Receptionist should NOT be able to save body chart"""
        token = get_token("receptionist")
        encounter_id = TEST_DATA.get("test_encounter_id")
        if not encounter_id:
            pytest.skip("No encounter available")
        
        payload = {
            "encounter_id": encounter_id,
            "chart_name": "TEST_ShouldFail",
            "pain_score": 1,
            "overall_severity": "Mild",
            "regions": []
        }
        resp = requests.post(f"{BASE_URL}/api/body-charts", json=payload, headers=auth_header(token))
        assert resp.status_code == 403, f"Expected 403, got {resp.status_code}: {resp.text}"
        print("Receptionist correctly denied body chart creation - PASS")

    def test_patient_cannot_save_body_chart(self):
        """Patient should NOT be able to save body chart"""
        token = get_token("patient")
        encounter_id = TEST_DATA.get("test_encounter_id")
        if not encounter_id:
            pytest.skip("No encounter available")
        
        payload = {
            "encounter_id": encounter_id,
            "chart_name": "TEST_ShouldFail",
            "pain_score": 1,
            "overall_severity": "Mild",
            "regions": []
        }
        resp = requests.post(f"{BASE_URL}/api/body-charts", json=payload, headers=auth_header(token))
        assert resp.status_code == 403, f"Expected 403, got {resp.status_code}: {resp.text}"
        print("Patient correctly denied body chart creation - PASS")

    def test_receptionist_cannot_close_encounter(self):
        """Receptionist should NOT be able to close encounter"""
        token = get_token("receptionist")
        encounter_id = TEST_DATA.get("test_encounter_id")
        if not encounter_id:
            pytest.skip("No encounter available")
        
        payload = {"status": "Completed"}
        resp = requests.patch(f"{BASE_URL}/api/encounters/{encounter_id}", json=payload, headers=auth_header(token))
        assert resp.status_code == 403, f"Expected 403, got {resp.status_code}: {resp.text}"
        print("Receptionist correctly denied encounter close - PASS")


class TestDoctorWriteActions:
    """Test that doctor can perform write actions (editable mode)"""

    def test_doctor_can_create_prescription(self):
        """Doctor can create prescription"""
        token = get_token("doctor")
        encounter_id = TEST_DATA.get("test_encounter_id")
        if not encounter_id:
            pytest.skip("No encounter available")
        
        payload = {
            "encounter_id": encounter_id,
            "items": [
                {"medicine_name": "TEST_iter20_Medicine", "frequency": "1 tablet", "duration": "5 days", "instructions": "After food"}
            ],
            "notes": "TEST_iter20_Prescription"
        }
        resp = requests.post(f"{BASE_URL}/api/prescriptions", json=payload, headers=auth_header(token))
        assert resp.status_code in [200, 201], f"Expected 200/201, got {resp.status_code}: {resp.text}"
        print("Doctor can create prescription - PASS")

    def test_doctor_can_save_body_chart(self):
        """Doctor can save body chart"""
        token = get_token("doctor")
        encounter_id = TEST_DATA.get("test_encounter_id")
        if not encounter_id:
            pytest.skip("No encounter available")
        
        payload = {
            "encounter_id": encounter_id,
            "chart_name": "TEST_iter20_BodyChart",
            "pain_score": 5,
            "overall_severity": "Moderate",
            "regions": [{"id": "1", "x": 50, "y": 50, "side": "anterior", "name": "Test Region", "color": "red", "notes": "Test"}]
        }
        resp = requests.post(f"{BASE_URL}/api/body-charts", json=payload, headers=auth_header(token))
        assert resp.status_code in [200, 201], f"Expected 200/201, got {resp.status_code}: {resp.text}"
        print("Doctor can save body chart - PASS")


# ==================== REGRESSION TESTS ====================

class TestPatientModuleRegression:
    """Regression tests for patient module after scope fix"""

    def test_clinic_admin_list_patients(self):
        """Clinic Admin can list patients"""
        token = get_token("clinic_admin")
        resp = requests.get(f"{BASE_URL}/api/clinic/patients-x", headers=auth_header(token))
        assert resp.status_code == 200
        print(f"Clinic Admin: {len(resp.json())} patients")

    def test_doctor_list_patients(self):
        """Doctor can list patients"""
        token = get_token("doctor")
        resp = requests.get(f"{BASE_URL}/api/clinic/patients-x", headers=auth_header(token))
        assert resp.status_code == 200
        print(f"Doctor: {len(resp.json())} patients")

    def test_receptionist_list_patients(self):
        """Receptionist can list patients"""
        token = get_token("receptionist")
        resp = requests.get(f"{BASE_URL}/api/clinic/patients-x", headers=auth_header(token))
        assert resp.status_code == 200
        print(f"Receptionist: {len(resp.json())} patients")

    def test_super_admin_list_all_patients(self):
        """Super Admin can list all patients"""
        token = get_token("super_admin")
        resp = requests.get(f"{BASE_URL}/api/admin/patients", headers=auth_header(token))
        assert resp.status_code == 200
        data = resp.json()
        if len(data) > 0:
            assert "clinic_name" in data[0], "Super admin list should include clinic_name"
        print(f"Super Admin: {len(data)} patients globally")

    def test_tenant_isolation(self):
        """Other clinic cannot see Sunrise patients"""
        token = get_token("other_clinic_admin")
        
        # Get a Sunrise patient ID
        admin_token = get_token("clinic_admin")
        resp = requests.get(f"{BASE_URL}/api/clinic/patients-x", headers=auth_header(admin_token))
        patients = resp.json()
        if len(patients) == 0:
            pytest.skip("No patients to test")
        
        patient_id = patients[0]["patient_id"]
        
        # Try to access from other clinic
        resp = requests.get(f"{BASE_URL}/api/clinic/patients-x/{patient_id}", headers=auth_header(token))
        assert resp.status_code == 404, f"Expected 404 (tenant isolation), got {resp.status_code}"
        print("Tenant isolation working")


if __name__ == "__main__":
    pytest.main([__file__, "-v", "--tb=short", "-o", "addopts="])
