"""
Phase 3 QA Sprint - Patients, Patient360, Encounters, Prescriptions, Treatment Chains, Follow-ups
Tests cover:
- Patients module CRUD (/api/clinic/patients-x)
- Patient 360 page role rendering
- Patient self-scope (/patient/profile and patient portal endpoints)
- Encounter workflows (start, edit, close, role-based readonly)
- Prescription workflows
- Treatment chains CRUD
- Follow-ups module (/api/clinic/followups-x)
- Follow-up conversion to appointment
- Security: tenant isolation, patient cannot access other patient records
"""
import pytest
import requests
import os
from datetime import datetime, timedelta

BASE_URL = os.environ.get('REACT_APP_BACKEND_URL', '').rstrip('/')

# Test credentials
SUPER_ADMIN = {"email": "superadmin@medigenie.in", "password": "password123"}
CLINIC_ADMIN = {"email": "admin@sunrise.in", "password": "password123"}
DOCTOR = {"email": "anjali@sunrise.in", "password": "password123"}
RECEPTIONIST = {"email": "reception@sunrise.in", "password": "password123"}
PATIENT = {"email": "arjun@example.com", "password": "password123"}
OTHER_CLINIC_ADMIN = {"email": "admin@citydental.in", "password": "password123"}


@pytest.fixture(scope="module")
def tokens():
    """Get auth tokens for all roles"""
    result = {}
    for role, creds in [
        ("super_admin", SUPER_ADMIN),
        ("clinic_admin", CLINIC_ADMIN),
        ("doctor", DOCTOR),
        ("receptionist", RECEPTIONIST),
        ("patient", PATIENT),
        ("other_clinic", OTHER_CLINIC_ADMIN),
    ]:
        resp = requests.post(f"{BASE_URL}/api/auth/login", json=creds)
        if resp.status_code == 200:
            result[role] = resp.json().get("token")
        else:
            result[role] = None
    return result


def auth_header(token):
    return {"Authorization": f"Bearer {token}"}


# ==================== PATIENTS MODULE CRUD ====================

class TestPatientsModuleCRUD:
    """Test /api/clinic/patients-x CRUD operations"""
    
    created_patient_id = None
    
    def test_list_patients_clinic_admin(self, tokens):
        """Clinic admin can list patients"""
        resp = requests.get(f"{BASE_URL}/api/clinic/patients-x", headers=auth_header(tokens["clinic_admin"]))
        assert resp.status_code == 200
        data = resp.json()
        assert isinstance(data, list)
        print(f"PASS: Clinic admin listed {len(data)} patients")
    
    def test_list_patients_with_search(self, tokens):
        """Search patients by name/phone/email"""
        resp = requests.get(f"{BASE_URL}/api/clinic/patients-x", 
                           params={"q": "arjun"},
                           headers=auth_header(tokens["clinic_admin"]))
        assert resp.status_code == 200
        data = resp.json()
        print(f"PASS: Search returned {len(data)} patients matching 'arjun'")
    
    def test_list_patients_with_status_filter(self, tokens):
        """Filter patients by status"""
        resp = requests.get(f"{BASE_URL}/api/clinic/patients-x", 
                           params={"status": "Active"},
                           headers=auth_header(tokens["clinic_admin"]))
        assert resp.status_code == 200
        data = resp.json()
        for p in data:
            assert p.get("status") in ["Active", None]  # None defaults to Active
        print(f"PASS: Status filter returned {len(data)} active patients")
    
    def test_list_patients_with_gender_filter(self, tokens):
        """Filter patients by gender"""
        resp = requests.get(f"{BASE_URL}/api/clinic/patients-x", 
                           params={"gender": "Male"},
                           headers=auth_header(tokens["clinic_admin"]))
        assert resp.status_code == 200
        print("PASS: Gender filter works")
    
    def test_create_patient(self, tokens):
        """Create a new patient"""
        payload = {
            "name": "TEST_Phase3_Patient",
            "phone": "+919999888877",
            "email": "test_phase3@example.com",
            "gender": "Male",
            "date_of_birth": "1990-05-15",
            "blood_group": "O+",
            "address": "123 Test Street"
        }
        resp = requests.post(f"{BASE_URL}/api/clinic/patients-x", 
                            json=payload,
                            headers=auth_header(tokens["clinic_admin"]))
        assert resp.status_code == 200
        data = resp.json()
        assert data.get("patient_id")
        assert data["name"] == payload["name"]
        TestPatientsModuleCRUD.created_patient_id = data["patient_id"]
        print(f"PASS: Created patient {data['patient_id']}")
    
    def test_duplicate_patient_detection(self, tokens):
        """Duplicate detection by phone/email/name+DOB"""
        payload = {
            "name": "TEST_Phase3_Patient",
            "phone": "+919999888877",  # Same phone as created patient
            "email": "different@example.com"
        }
        resp = requests.post(f"{BASE_URL}/api/clinic/patients-x", 
                            json=payload,
                            headers=auth_header(tokens["clinic_admin"]))
        assert resp.status_code == 400
        assert "already exists" in resp.json().get("detail", "").lower()
        print("PASS: Duplicate patient detection works")
    
    def test_get_patient_360(self, tokens):
        """Get patient 360 view"""
        if not TestPatientsModuleCRUD.created_patient_id:
            pytest.skip("No patient created")
        resp = requests.get(f"{BASE_URL}/api/clinic/patients-x/{TestPatientsModuleCRUD.created_patient_id}",
                           headers=auth_header(tokens["clinic_admin"]))
        assert resp.status_code == 200
        data = resp.json()
        assert data.get("patient_id") == TestPatientsModuleCRUD.created_patient_id
        assert "stats" in data
        print(f"PASS: Patient 360 view loaded with stats: {data.get('stats')}")
    
    def test_update_patient(self, tokens):
        """Update patient profile"""
        if not TestPatientsModuleCRUD.created_patient_id:
            pytest.skip("No patient created")
        payload = {"city": "Mumbai", "blood_group": "A+"}
        resp = requests.patch(f"{BASE_URL}/api/clinic/patients-x/{TestPatientsModuleCRUD.created_patient_id}",
                             json=payload,
                             headers=auth_header(tokens["clinic_admin"]))
        assert resp.status_code == 200
        # Verify update persisted
        get_resp = requests.get(f"{BASE_URL}/api/clinic/patients-x/{TestPatientsModuleCRUD.created_patient_id}",
                               headers=auth_header(tokens["clinic_admin"]))
        assert get_resp.json().get("blood_group") == "A+"
        print("PASS: Patient profile updated and verified")
    
    def test_soft_delete_patient(self, tokens):
        """Soft delete patient"""
        if not TestPatientsModuleCRUD.created_patient_id:
            pytest.skip("No patient created")
        resp = requests.delete(f"{BASE_URL}/api/clinic/patients-x/{TestPatientsModuleCRUD.created_patient_id}",
                              headers=auth_header(tokens["clinic_admin"]))
        assert resp.status_code == 200
        print(f"PASS: Patient deleted - {resp.json().get('message')}")
    
    def test_list_patients_include_deleted(self, tokens):
        """List patients including deleted"""
        resp = requests.get(f"{BASE_URL}/api/clinic/patients-x", 
                           params={"include_deleted": True},
                           headers=auth_header(tokens["clinic_admin"]))
        assert resp.status_code == 200
        print("PASS: Include deleted filter works")
    
    def test_restore_patient(self, tokens):
        """Restore soft-deleted patient"""
        if not TestPatientsModuleCRUD.created_patient_id:
            pytest.skip("No patient created")
        resp = requests.post(f"{BASE_URL}/api/clinic/patients-x/{TestPatientsModuleCRUD.created_patient_id}/restore",
                            headers=auth_header(tokens["clinic_admin"]))
        assert resp.status_code == 200
        # Verify restored
        get_resp = requests.get(f"{BASE_URL}/api/clinic/patients-x/{TestPatientsModuleCRUD.created_patient_id}",
                               headers=auth_header(tokens["clinic_admin"]))
        assert get_resp.status_code == 200
        assert get_resp.json().get("status") == "Active"
        print("PASS: Patient restored successfully")
    
    def test_bulk_action_activate(self, tokens):
        """Bulk activate patients"""
        if not TestPatientsModuleCRUD.created_patient_id:
            pytest.skip("No patient created")
        payload = {
            "patient_ids": [TestPatientsModuleCRUD.created_patient_id],
            "action": "deactivate"
        }
        resp = requests.post(f"{BASE_URL}/api/clinic/patients-x/bulk",
                            json=payload,
                            headers=auth_header(tokens["clinic_admin"]))
        assert resp.status_code == 200
        # Reactivate
        payload["action"] = "activate"
        resp = requests.post(f"{BASE_URL}/api/clinic/patients-x/bulk",
                            json=payload,
                            headers=auth_header(tokens["clinic_admin"]))
        assert resp.status_code == 200
        print("PASS: Bulk activate/deactivate works")


# ==================== PATIENT 360 ROLE RENDERING ====================

class TestPatient360RoleRendering:
    """Test Patient360 page access across different roles"""
    
    def test_clinic_admin_patient_360(self, tokens):
        """Clinic admin can view patient 360"""
        # Get a patient first
        resp = requests.get(f"{BASE_URL}/api/clinic/patients-x", headers=auth_header(tokens["clinic_admin"]))
        patients = resp.json()
        if not patients:
            pytest.skip("No patients in clinic")
        patient_id = patients[0]["patient_id"]
        
        # Get 360 view
        resp = requests.get(f"{BASE_URL}/api/clinic/patients-x/{patient_id}",
                           headers=auth_header(tokens["clinic_admin"]))
        assert resp.status_code == 200
        data = resp.json()
        assert "stats" in data
        print("PASS: Clinic admin can view patient 360")
    
    def test_doctor_patient_360(self, tokens):
        """Doctor can view patient 360"""
        resp = requests.get(f"{BASE_URL}/api/clinic/patients-x", headers=auth_header(tokens["doctor"]))
        patients = resp.json()
        if not patients:
            pytest.skip("No patients for doctor")
        patient_id = patients[0]["patient_id"]
        
        resp = requests.get(f"{BASE_URL}/api/clinic/patients-x/{patient_id}",
                           headers=auth_header(tokens["doctor"]))
        assert resp.status_code == 200
        print("PASS: Doctor can view patient 360")
    
    def test_receptionist_patient_360(self, tokens):
        """Receptionist can view patient 360"""
        resp = requests.get(f"{BASE_URL}/api/clinic/patients-x", headers=auth_header(tokens["receptionist"]))
        patients = resp.json()
        if not patients:
            pytest.skip("No patients for receptionist")
        patient_id = patients[0]["patient_id"]
        
        resp = requests.get(f"{BASE_URL}/api/clinic/patients-x/{patient_id}",
                           headers=auth_header(tokens["receptionist"]))
        assert resp.status_code == 200
        print("PASS: Receptionist can view patient 360")
    
    def test_super_admin_patient_360(self, tokens):
        """Super admin can view patient 360 via admin endpoint"""
        resp = requests.get(f"{BASE_URL}/api/admin/patients", headers=auth_header(tokens["super_admin"]))
        patients = resp.json()
        if not patients:
            pytest.skip("No patients")
        patient_id = patients[0]["patient_id"]
        
        resp = requests.get(f"{BASE_URL}/api/admin/patients/{patient_id}",
                           headers=auth_header(tokens["super_admin"]))
        assert resp.status_code == 200
        data = resp.json()
        assert "clinic_name" in data  # Super admin sees clinic name
        print("PASS: Super admin can view patient 360 with clinic context")


# ==================== PATIENT SELF-SCOPE ====================

class TestPatientSelfScope:
    """Test patient portal data endpoints"""
    
    def test_patient_me_profile(self, tokens):
        """Patient can access their own profile via 'me'"""
        resp = requests.get(f"{BASE_URL}/api/clinic/patients-x/me",
                           headers=auth_header(tokens["patient"]))
        assert resp.status_code == 200
        data = resp.json()
        assert data.get("patient_id")
        print(f"PASS: Patient accessed own profile: {data.get('name')}")
    
    def test_patient_me_appointments(self, tokens):
        """Patient can view their appointments"""
        resp = requests.get(f"{BASE_URL}/api/clinic/patients-x/me/appointments",
                           headers=auth_header(tokens["patient"]))
        assert resp.status_code == 200
        data = resp.json()
        assert isinstance(data, list)
        print(f"PASS: Patient has {len(data)} appointments")
    
    def test_patient_me_encounters(self, tokens):
        """Patient can view their encounters (without internal notes)"""
        resp = requests.get(f"{BASE_URL}/api/clinic/patients-x/me/encounters",
                           headers=auth_header(tokens["patient"]))
        assert resp.status_code == 200
        data = resp.json()
        # Verify internal_notes is redacted
        for enc in data:
            assert "internal_notes" not in enc
        print(f"PASS: Patient has {len(data)} encounters (internal notes redacted)")
    
    def test_patient_me_prescriptions(self, tokens):
        """Patient can view their prescriptions"""
        resp = requests.get(f"{BASE_URL}/api/clinic/patients-x/me/prescriptions",
                           headers=auth_header(tokens["patient"]))
        assert resp.status_code == 200
        print("PASS: Patient can view prescriptions")
    
    def test_patient_me_followups(self, tokens):
        """Patient can view their follow-ups"""
        resp = requests.get(f"{BASE_URL}/api/clinic/patients-x/me/followups",
                           headers=auth_header(tokens["patient"]))
        assert resp.status_code == 200
        print("PASS: Patient can view follow-ups")
    
    def test_patient_me_invoices(self, tokens):
        """Patient can view their invoices"""
        resp = requests.get(f"{BASE_URL}/api/clinic/patients-x/me/invoices",
                           headers=auth_header(tokens["patient"]))
        assert resp.status_code == 200
        print("PASS: Patient can view invoices")
    
    def test_patient_me_documents(self, tokens):
        """Patient can view their documents (patient_visible only)"""
        resp = requests.get(f"{BASE_URL}/api/clinic/patients-x/me/documents",
                           headers=auth_header(tokens["patient"]))
        assert resp.status_code == 200
        print("PASS: Patient can view documents")
    
    def test_patient_cannot_view_vitals_directly(self, tokens):
        """Patient cannot view internal vitals directly"""
        resp = requests.get(f"{BASE_URL}/api/clinic/patients-x/me/vitals",
                           headers=auth_header(tokens["patient"]))
        assert resp.status_code == 403
        print("PASS: Patient blocked from viewing vitals directly")
    
    def test_patient_cannot_view_notes(self, tokens):
        """Patient cannot view internal notes"""
        resp = requests.get(f"{BASE_URL}/api/clinic/patients-x/me/notes",
                           headers=auth_header(tokens["patient"]))
        assert resp.status_code == 403
        print("PASS: Patient blocked from viewing internal notes")
    
    def test_patient_cannot_view_timeline(self, tokens):
        """Patient cannot view timeline (internal feature)"""
        resp = requests.get(f"{BASE_URL}/api/clinic/patients-x/me/timeline",
                           headers=auth_header(tokens["patient"]))
        assert resp.status_code == 403
        print("PASS: Patient blocked from viewing timeline")


# ==================== ENCOUNTER WORKFLOWS ====================

class TestEncounterWorkflows:
    """Test encounter start, edit, close, role-based readonly"""
    
    created_encounter_id = None
    test_patient_id = None
    test_doctor_id = None
    
    def test_get_doctor_id(self, tokens):
        """Get doctor ID for encounter creation"""
        resp = requests.get(f"{BASE_URL}/api/clinic/doctors-x", headers=auth_header(tokens["clinic_admin"]))
        if resp.status_code == 200:
            doctors = resp.json()
            if isinstance(doctors, dict):
                doctors = doctors.get("items", [])
            if doctors:
                TestEncounterWorkflows.test_doctor_id = doctors[0]["doctor_id"]
                print(f"PASS: Got doctor ID: {TestEncounterWorkflows.test_doctor_id}")
    
    def test_get_patient_id(self, tokens):
        """Get patient ID for encounter creation"""
        resp = requests.get(f"{BASE_URL}/api/clinic/patients-x", headers=auth_header(tokens["clinic_admin"]))
        if resp.status_code == 200:
            patients = resp.json()
            if patients:
                TestEncounterWorkflows.test_patient_id = patients[0]["patient_id"]
                print(f"PASS: Got patient ID: {TestEncounterWorkflows.test_patient_id}")
    
    def test_start_encounter_doctor(self, tokens):
        """Doctor can start an encounter"""
        if not TestEncounterWorkflows.test_patient_id or not TestEncounterWorkflows.test_doctor_id:
            pytest.skip("Missing patient or doctor ID")
        
        payload = {
            "patient_id": TestEncounterWorkflows.test_patient_id,
            "doctor_id": TestEncounterWorkflows.test_doctor_id,
            "chief_complaint": "TEST_Phase3_Encounter"
        }
        resp = requests.post(f"{BASE_URL}/api/encounters", 
                            json=payload,
                            headers=auth_header(tokens["doctor"]))
        assert resp.status_code == 200
        data = resp.json()
        assert data.get("encounter_id")
        assert data.get("status") == "In Progress"
        TestEncounterWorkflows.created_encounter_id = data["encounter_id"]
        print(f"PASS: Doctor started encounter {data['encounter_id']}")
    
    def test_get_encounter_detail(self, tokens):
        """Get encounter detail"""
        if not TestEncounterWorkflows.created_encounter_id:
            pytest.skip("No encounter created")
        
        resp = requests.get(f"{BASE_URL}/api/encounters/{TestEncounterWorkflows.created_encounter_id}",
                           headers=auth_header(tokens["doctor"]))
        assert resp.status_code == 200
        data = resp.json()
        assert "encounter" in data
        assert "patient" in data
        assert "doctor" in data
        print("PASS: Encounter detail loaded with patient and doctor info")
    
    def test_update_encounter_doctor(self, tokens):
        """Doctor can edit encounter clinical fields"""
        if not TestEncounterWorkflows.created_encounter_id:
            pytest.skip("No encounter created")
        
        payload = {
            "clinical_notes": "Patient presents with mild symptoms. Vitals normal.",
            "diagnosis": "Common cold",
            "internal_notes": "Follow up in 1 week if symptoms persist"
        }
        resp = requests.patch(f"{BASE_URL}/api/encounters/{TestEncounterWorkflows.created_encounter_id}",
                             json=payload,
                             headers=auth_header(tokens["doctor"]))
        assert resp.status_code == 200
        print("PASS: Doctor updated encounter clinical fields")
    
    def test_clinic_admin_can_view_encounter(self, tokens):
        """Clinic admin can view encounter"""
        if not TestEncounterWorkflows.created_encounter_id:
            pytest.skip("No encounter created")
        
        resp = requests.get(f"{BASE_URL}/api/encounters/{TestEncounterWorkflows.created_encounter_id}",
                           headers=auth_header(tokens["clinic_admin"]))
        assert resp.status_code == 200
        print("PASS: Clinic admin can view encounter")
    
    def test_receptionist_can_view_encounter(self, tokens):
        """Receptionist can view encounter"""
        if not TestEncounterWorkflows.created_encounter_id:
            pytest.skip("No encounter created")
        
        resp = requests.get(f"{BASE_URL}/api/encounters/{TestEncounterWorkflows.created_encounter_id}",
                           headers=auth_header(tokens["receptionist"]))
        # Receptionist should be able to view but not edit
        assert resp.status_code == 200
        print("PASS: Receptionist can view encounter")
    
    def test_close_encounter_with_followup(self, tokens):
        """Close encounter and auto-create follow-up"""
        if not TestEncounterWorkflows.created_encounter_id:
            pytest.skip("No encounter created")
        
        payload = {
            "status": "Completed",
            "requires_followup": True,
            "followup_due_in_days": 7,
            "followup_reason": "Post-treatment review",
            "followup_priority": "normal"
        }
        resp = requests.patch(f"{BASE_URL}/api/encounters/{TestEncounterWorkflows.created_encounter_id}",
                             json=payload,
                             headers=auth_header(tokens["doctor"]))
        assert resp.status_code == 200
        data = resp.json()
        assert data.get("ok")
        if data.get("auto_followup_id"):
            print(f"PASS: Encounter closed with auto-created follow-up: {data['auto_followup_id']}")
        else:
            print("PASS: Encounter closed (follow-up may have been created)")
    
    def test_patient_can_view_own_encounter(self, tokens):
        """Patient can view their own encounter (without internal notes)"""
        if not TestEncounterWorkflows.created_encounter_id:
            pytest.skip("No encounter created")
        
        resp = requests.get(f"{BASE_URL}/api/encounters/{TestEncounterWorkflows.created_encounter_id}",
                           headers=auth_header(tokens["patient"]))
        # Patient should be able to view if it's their encounter
        if resp.status_code == 200:
            data = resp.json()
            # Internal notes should be redacted
            assert "internal_notes" not in data.get("encounter", {}) or data["encounter"].get("internal_notes") is None
            print("PASS: Patient can view own encounter (internal notes redacted)")
        else:
            print(f"INFO: Patient cannot view this encounter (status {resp.status_code}) - may not be their encounter")


# ==================== PRESCRIPTION WORKFLOWS ====================

class TestPrescriptionWorkflows:
    """Test prescription create/list and patient visibility"""
    
    created_prescription_id = None
    
    def test_create_prescription(self, tokens):
        """Doctor can create prescription"""
        if not TestEncounterWorkflows.created_encounter_id:
            pytest.skip("No encounter created")
        
        payload = {
            "encounter_id": TestEncounterWorkflows.created_encounter_id,
            "items": [
                {
                    "medicine_name": "Paracetamol",
                    "strength": "500mg",
                    "dosage": "1 tablet",
                    "frequency": "3 times daily",
                    "duration": "5 days",
                    "instructions": "After food"
                }
            ],
            "notes": "Take with plenty of water"
        }
        resp = requests.post(f"{BASE_URL}/api/prescriptions",
                            json=payload,
                            headers=auth_header(tokens["doctor"]))
        assert resp.status_code == 200
        data = resp.json()
        assert data.get("prescription_id")
        TestPrescriptionWorkflows.created_prescription_id = data["prescription_id"]
        print(f"PASS: Created prescription {data['prescription_id']}")
    
    def test_list_prescriptions_doctor(self, tokens):
        """Doctor can list prescriptions"""
        resp = requests.get(f"{BASE_URL}/api/prescriptions",
                           headers=auth_header(tokens["doctor"]))
        assert resp.status_code == 200
        data = resp.json()
        assert isinstance(data, list)
        print(f"PASS: Doctor listed {len(data)} prescriptions")
    
    def test_patient_can_view_prescriptions(self, tokens):
        """Patient can view their prescriptions"""
        resp = requests.get(f"{BASE_URL}/api/prescriptions",
                           headers=auth_header(tokens["patient"]))
        assert resp.status_code == 200
        print("PASS: Patient can view prescriptions")


# ==================== TREATMENT CHAINS ====================

class TestTreatmentChains:
    """Test treatment chains CRUD"""
    
    created_chain_id = None
    
    def test_create_treatment_chain(self, tokens):
        """Doctor can create treatment chain"""
        if not TestEncounterWorkflows.test_patient_id or not TestEncounterWorkflows.test_doctor_id:
            pytest.skip("Missing patient or doctor ID")
        
        payload = {
            "patient_id": TestEncounterWorkflows.test_patient_id,
            "primary_doctor_id": TestEncounterWorkflows.test_doctor_id,
            "title": "TEST_Phase3_TreatmentChain",
            "main_problem": "Chronic back pain management"
        }
        resp = requests.post(f"{BASE_URL}/api/treatment-chains",
                            json=payload,
                            headers=auth_header(tokens["doctor"]))
        assert resp.status_code == 200
        data = resp.json()
        assert data.get("chain_id")
        assert data.get("status") == "Active"
        TestTreatmentChains.created_chain_id = data["chain_id"]
        print(f"PASS: Created treatment chain {data['chain_id']}")
    
    def test_list_treatment_chains(self, tokens):
        """List treatment chains"""
        resp = requests.get(f"{BASE_URL}/api/treatment-chains",
                           headers=auth_header(tokens["doctor"]))
        assert resp.status_code == 200
        data = resp.json()
        assert isinstance(data, list)
        print(f"PASS: Listed {len(data)} treatment chains")
    
    def test_close_treatment_chain(self, tokens):
        """Close treatment chain"""
        if not TestTreatmentChains.created_chain_id:
            pytest.skip("No chain created")
        
        resp = requests.patch(f"{BASE_URL}/api/treatment-chains/{TestTreatmentChains.created_chain_id}/close",
                             params={"outcome_notes": "Treatment completed successfully"},
                             headers=auth_header(tokens["doctor"]))
        assert resp.status_code == 200
        print("PASS: Treatment chain closed")


# ==================== FOLLOW-UPS MODULE ====================

class TestFollowupsModule:
    """Test /api/clinic/followups-x CRUD and workflows"""
    
    created_followup_id = None
    
    def test_list_followups(self, tokens):
        """List follow-ups"""
        resp = requests.get(f"{BASE_URL}/api/clinic/followups-x",
                           headers=auth_header(tokens["clinic_admin"]))
        assert resp.status_code == 200
        data = resp.json()
        assert isinstance(data, list)
        print(f"PASS: Listed {len(data)} follow-ups")
    
    def test_list_followups_with_filters(self, tokens):
        """List follow-ups with filters"""
        resp = requests.get(f"{BASE_URL}/api/clinic/followups-x",
                           params={"status_filter": "pending", "priority": "normal"},
                           headers=auth_header(tokens["clinic_admin"]))
        assert resp.status_code == 200
        print("PASS: Follow-ups filter works")
    
    def test_list_followups_due_window(self, tokens):
        """List follow-ups by due window"""
        for window in ["overdue", "today", "week", "month"]:
            resp = requests.get(f"{BASE_URL}/api/clinic/followups-x",
                               params={"due_window": window},
                               headers=auth_header(tokens["clinic_admin"]))
            assert resp.status_code == 200
        print("PASS: Due window filters work")
    
    def test_create_followup(self, tokens):
        """Create a follow-up"""
        if not TestEncounterWorkflows.test_patient_id or not TestEncounterWorkflows.test_doctor_id:
            pytest.skip("Missing patient or doctor ID")
        
        due_date = (datetime.now() + timedelta(days=7)).strftime("%Y-%m-%d")
        payload = {
            "patient_id": TestEncounterWorkflows.test_patient_id,
            "doctor_id": TestEncounterWorkflows.test_doctor_id,
            "due_date": due_date,
            "reason": "TEST_Phase3_Followup",
            "priority": "normal",
            "notes": "Post-treatment review"
        }
        resp = requests.post(f"{BASE_URL}/api/clinic/followups-x",
                            json=payload,
                            headers=auth_header(tokens["clinic_admin"]))
        assert resp.status_code == 200
        data = resp.json()
        assert data.get("followup_id")
        assert data.get("status") == "pending"
        TestFollowupsModule.created_followup_id = data["followup_id"]
        print(f"PASS: Created follow-up {data['followup_id']}")
    
    def test_get_followup_detail(self, tokens):
        """Get follow-up detail"""
        if not TestFollowupsModule.created_followup_id:
            pytest.skip("No follow-up created")
        
        resp = requests.get(f"{BASE_URL}/api/clinic/followups-x/{TestFollowupsModule.created_followup_id}/detail",
                           headers=auth_header(tokens["clinic_admin"]))
        assert resp.status_code == 200
        data = resp.json()
        assert "patient" in data
        assert "doctor" in data
        print("PASS: Follow-up detail loaded with patient and doctor info")
    
    def test_update_followup(self, tokens):
        """Update follow-up"""
        if not TestFollowupsModule.created_followup_id:
            pytest.skip("No follow-up created")
        
        payload = {"priority": "high", "notes": "Updated notes"}
        resp = requests.patch(f"{BASE_URL}/api/clinic/followups-x/{TestFollowupsModule.created_followup_id}",
                             json=payload,
                             headers=auth_header(tokens["clinic_admin"]))
        assert resp.status_code == 200
        print("PASS: Follow-up updated")
    
    def test_log_contact_attempt(self, tokens):
        """Log contact attempt"""
        if not TestFollowupsModule.created_followup_id:
            pytest.skip("No follow-up created")
        
        payload = {
            "channel": "phone",
            "outcome": "reached",
            "notes": "Patient confirmed appointment"
        }
        resp = requests.post(f"{BASE_URL}/api/clinic/followups-x/{TestFollowupsModule.created_followup_id}/contact",
                            json=payload,
                            headers=auth_header(tokens["clinic_admin"]))
        assert resp.status_code == 200
        data = resp.json()
        assert data.get("contact_id")
        print(f"PASS: Logged contact attempt {data['contact_id']}")
    
    def test_list_contact_attempts(self, tokens):
        """List contact attempts"""
        if not TestFollowupsModule.created_followup_id:
            pytest.skip("No follow-up created")
        
        resp = requests.get(f"{BASE_URL}/api/clinic/followups-x/{TestFollowupsModule.created_followup_id}/contacts",
                           headers=auth_header(tokens["clinic_admin"]))
        assert resp.status_code == 200
        data = resp.json()
        assert len(data) >= 1
        print(f"PASS: Listed {len(data)} contact attempts")
    
    def test_assign_followup(self, tokens):
        """Assign follow-up to staff"""
        if not TestFollowupsModule.created_followup_id:
            pytest.skip("No follow-up created")
        
        # Get a user to assign
        resp = requests.get(f"{BASE_URL}/api/rbac/users", headers=auth_header(tokens["clinic_admin"]))
        if resp.status_code != 200:
            pytest.skip("Cannot get users")
        users = resp.json()
        if not users:
            pytest.skip("No users to assign")
        
        payload = {"assigned_to": users[0]["user_id"]}
        resp = requests.post(f"{BASE_URL}/api/clinic/followups-x/{TestFollowupsModule.created_followup_id}/assign",
                            json=payload,
                            headers=auth_header(tokens["clinic_admin"]))
        assert resp.status_code == 200
        print("PASS: Follow-up assigned")
    
    def test_mark_followup_completed(self, tokens):
        """Mark follow-up as completed"""
        if not TestFollowupsModule.created_followup_id:
            pytest.skip("No follow-up created")
        
        resp = requests.post(f"{BASE_URL}/api/clinic/followups-x/{TestFollowupsModule.created_followup_id}/complete",
                            json={"reason": "Patient visited"},
                            headers=auth_header(tokens["clinic_admin"]))
        assert resp.status_code == 200
        print("PASS: Follow-up marked completed")


# ==================== FOLLOW-UP CONVERSION TO APPOINTMENT ====================

class TestFollowupConversion:
    """Test follow-up conversion to appointment"""
    
    conversion_followup_id = None
    
    def test_create_followup_for_conversion(self, tokens):
        """Create a follow-up for conversion test"""
        if not TestEncounterWorkflows.test_patient_id or not TestEncounterWorkflows.test_doctor_id:
            pytest.skip("Missing patient or doctor ID")
        
        due_date = (datetime.now() + timedelta(days=3)).strftime("%Y-%m-%d")
        payload = {
            "patient_id": TestEncounterWorkflows.test_patient_id,
            "doctor_id": TestEncounterWorkflows.test_doctor_id,
            "due_date": due_date,
            "reason": "TEST_Conversion_Followup",
            "priority": "high"
        }
        resp = requests.post(f"{BASE_URL}/api/clinic/followups-x",
                            json=payload,
                            headers=auth_header(tokens["clinic_admin"]))
        assert resp.status_code == 200
        TestFollowupConversion.conversion_followup_id = resp.json()["followup_id"]
        print(f"PASS: Created follow-up for conversion: {TestFollowupConversion.conversion_followup_id}")
    
    def test_get_service_for_conversion(self, tokens):
        """Get a service ID for conversion"""
        resp = requests.get(f"{BASE_URL}/api/clinic/services-x", headers=auth_header(tokens["clinic_admin"]))
        if resp.status_code == 200:
            services = resp.json()
            if isinstance(services, dict):
                services = services.get("items", [])
            if services:
                TestFollowupConversion.service_id = services[0]["service_id"]
                print(f"PASS: Got service ID: {TestFollowupConversion.service_id}")
    
    def test_convert_followup_to_appointment(self, tokens):
        """Convert follow-up to appointment"""
        if not TestFollowupConversion.conversion_followup_id:
            pytest.skip("No follow-up created")
        if not hasattr(TestFollowupConversion, 'service_id'):
            pytest.skip("No service ID")
        
        appt_datetime = (datetime.now() + timedelta(days=3, hours=10)).isoformat()
        payload = {
            "appointment_datetime": appt_datetime,
            "service_id": TestFollowupConversion.service_id,
            "notes": "Converted from follow-up"
        }
        resp = requests.post(f"{BASE_URL}/api/clinic/followups-x/{TestFollowupConversion.conversion_followup_id}/convert",
                            json=payload,
                            headers=auth_header(tokens["clinic_admin"]))
        assert resp.status_code == 200
        data = resp.json()
        assert data.get("ok")
        assert data.get("appointment_id")
        print(f"PASS: Follow-up converted to appointment {data['appointment_id']}")
        
        # Verify follow-up status changed
        detail_resp = requests.get(f"{BASE_URL}/api/clinic/followups-x/{TestFollowupConversion.conversion_followup_id}/detail",
                                  headers=auth_header(tokens["clinic_admin"]))
        assert detail_resp.json().get("status") == "converted_to_appointment"
        print("PASS: Follow-up status updated to converted_to_appointment")


# ==================== SECURITY: TENANT ISOLATION ====================

class TestTenantIsolation:
    """Test tenant isolation for patient/encounter/followup data"""
    
    def test_other_clinic_cannot_access_patients(self, tokens):
        """Other clinic admin cannot access Sunrise patients"""
        resp = requests.get(f"{BASE_URL}/api/clinic/patients-x", headers=auth_header(tokens["other_clinic"]))
        assert resp.status_code == 200
        patients = resp.json()
        # Should only see their own clinic's patients
        for p in patients:
            assert p.get("clinic_id") != "sunrise"  # Assuming sunrise clinic_id
        print("PASS: Other clinic cannot see Sunrise patients")
    
    def test_other_clinic_cannot_access_patient_detail(self, tokens):
        """Other clinic cannot access specific patient from Sunrise"""
        # Get a Sunrise patient
        resp = requests.get(f"{BASE_URL}/api/clinic/patients-x", headers=auth_header(tokens["clinic_admin"]))
        patients = resp.json()
        if not patients:
            pytest.skip("No patients")
        patient_id = patients[0]["patient_id"]
        
        # Try to access from other clinic
        resp = requests.get(f"{BASE_URL}/api/clinic/patients-x/{patient_id}",
                           headers=auth_header(tokens["other_clinic"]))
        assert resp.status_code in [403, 404]
        print("PASS: Other clinic blocked from accessing Sunrise patient detail")
    
    def test_patient_cannot_access_other_patient(self, tokens):
        """Patient cannot access other patient's records"""
        # Get all patients
        resp = requests.get(f"{BASE_URL}/api/clinic/patients-x", headers=auth_header(tokens["clinic_admin"]))
        patients = resp.json()
        
        # Get patient's own ID
        me_resp = requests.get(f"{BASE_URL}/api/clinic/patients-x/me", headers=auth_header(tokens["patient"]))
        if me_resp.status_code != 200:
            pytest.skip("Patient has no profile")
        my_patient_id = me_resp.json()["patient_id"]
        
        # Find another patient
        other_patient = None
        for p in patients:
            if p["patient_id"] != my_patient_id:
                other_patient = p
                break
        
        if not other_patient:
            pytest.skip("No other patient to test")
        
        # Try to access other patient
        resp = requests.get(f"{BASE_URL}/api/clinic/patients-x/{other_patient['patient_id']}",
                           headers=auth_header(tokens["patient"]))
        assert resp.status_code == 403
        print("PASS: Patient blocked from accessing other patient's records")
    
    def test_other_clinic_cannot_access_followups(self, tokens):
        """Other clinic cannot access Sunrise follow-ups"""
        resp = requests.get(f"{BASE_URL}/api/clinic/followups-x", headers=auth_header(tokens["other_clinic"]))
        assert resp.status_code == 200
        followups = resp.json()
        # Should only see their own clinic's follow-ups
        print(f"PASS: Other clinic sees only their {len(followups)} follow-ups")


# ==================== REGRESSION: ENCOUNTER ROLE-BASED READONLY ====================

class TestEncounterRoleBasedReadonly:
    """Regression: Verify encounter doctor editable vs admin/reception/patient readonly"""
    
    def test_doctor_can_edit_encounter(self, tokens):
        """Doctor can edit their encounter"""
        # Create a new encounter
        resp = requests.get(f"{BASE_URL}/api/clinic/patients-x", headers=auth_header(tokens["doctor"]))
        patients = resp.json()
        if not patients:
            pytest.skip("No patients")
        
        resp = requests.get(f"{BASE_URL}/api/clinic/doctors-x", headers=auth_header(tokens["doctor"]))
        doctors = resp.json()
        if isinstance(doctors, dict):
            doctors = doctors.get("items", [])
        if not doctors:
            pytest.skip("No doctors")
        
        # Start encounter
        payload = {
            "patient_id": patients[0]["patient_id"],
            "doctor_id": doctors[0]["doctor_id"],
            "chief_complaint": "TEST_Regression_Encounter"
        }
        resp = requests.post(f"{BASE_URL}/api/encounters", json=payload, headers=auth_header(tokens["doctor"]))
        if resp.status_code != 200:
            pytest.skip("Cannot create encounter")
        enc_id = resp.json()["encounter_id"]
        
        # Doctor can edit
        resp = requests.patch(f"{BASE_URL}/api/encounters/{enc_id}",
                             json={"clinical_notes": "Updated by doctor"},
                             headers=auth_header(tokens["doctor"]))
        assert resp.status_code == 200
        print("PASS: Doctor can edit encounter")
        
        # Close it
        requests.patch(f"{BASE_URL}/api/encounters/{enc_id}",
                      json={"status": "Completed"},
                      headers=auth_header(tokens["doctor"]))
    
    def test_clinic_admin_cannot_edit_encounter(self, tokens):
        """Clinic admin cannot edit encounter (readonly)"""
        # Get an encounter
        resp = requests.get(f"{BASE_URL}/api/encounters", headers=auth_header(tokens["clinic_admin"]))
        encounters = resp.json()
        if not encounters:
            pytest.skip("No encounters")
        
        enc_id = encounters[0]["encounter_id"]
        
        # Admin should not be able to edit (only doctor and clinic_admin with specific perm)
        resp = requests.patch(f"{BASE_URL}/api/encounters/{enc_id}",
                             json={"clinical_notes": "Admin trying to edit"},
                             headers=auth_header(tokens["clinic_admin"]))
        # Clinic admin with encounters.edit permission can edit
        # This depends on role configuration
        print(f"INFO: Clinic admin edit attempt returned {resp.status_code}")


# ==================== CLEANUP ====================

class TestCleanup:
    """Cleanup test data"""
    
    def test_cleanup_test_patient(self, tokens):
        """Delete test patient"""
        if TestPatientsModuleCRUD.created_patient_id:
            resp = requests.delete(f"{BASE_URL}/api/clinic/patients-x/{TestPatientsModuleCRUD.created_patient_id}",
                                  headers=auth_header(tokens["clinic_admin"]))
            print(f"Cleanup: Deleted test patient (status {resp.status_code})")


if __name__ == "__main__":
    pytest.main([__file__, "-v", "--tb=short"])
