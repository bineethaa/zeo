"""
Backend Test for Patient 360 Page and Start Encounter
Tests: Patient 360 data loading, Start Encounter from Patient 360
User: receptionist1@medigenie.in
"""
import requests
import json
from datetime import datetime, timedelta

# Configuration
BASE_URL = "https://healthcare-cms-4.preview.emergentagent.com/api"
TEST_EMAIL = "receptionist1@medigenie.in"
TEST_PASSWORD = "MediGenie@Test2026!"

# Global variables
token = None
clinic_id = None
patient_id = None
doctor_id = None
encounter_id = None

def print_test(test_name):
    print(f"\n{'='*80}")
    print(f"TEST: {test_name}")
    print('='*80)

def print_result(success, message, data=None):
    status = "✅ PASS" if success else "❌ FAIL"
    print(f"{status}: {message}")
    if data:
        print(f"Data: {json.dumps(data, indent=2, default=str)}")

def test_login():
    """Test 1: Login with receptionist credentials"""
    global token, clinic_id
    print_test("Login with Receptionist")
    
    try:
        response = requests.post(
            f"{BASE_URL}/auth/login",
            json={"email": TEST_EMAIL, "password": TEST_PASSWORD}
        )
        
        if response.status_code == 200:
            data = response.json()
            token = data.get("token")
            user_data = data.get("user", {})
            clinic_id = user_data.get("clinic_id")
            
            if token and clinic_id:
                print_result(True, f"Login successful. Clinic ID: {clinic_id}", {"user": user_data.get("name"), "role": user_data.get("role")})
                return True
            else:
                print_result(False, "Login response missing token or clinic_id", data)
                return False
        else:
            print_result(False, f"Login failed: {response.status_code}", response.json())
            return False
    except Exception as e:
        print_result(False, f"Login error: {str(e)}")
        return False

def test_get_patient_and_doctor():
    """Test 2: Get existing patient and doctor"""
    global patient_id, doctor_id
    print_test("Get Existing Patient and Doctor")
    
    headers = {"Authorization": f"Bearer {token}"}
    
    try:
        # Get patients
        patients_response = requests.get(f"{BASE_URL}/clinic/patients-x", headers=headers)
        if patients_response.status_code == 200:
            patients = patients_response.json()
            if patients:
                patient_id = patients[0]["patient_id"]
                print_result(True, f"Found patient: {patients[0]['name']}", {"patient_id": patient_id})
            else:
                print_result(False, "No patients found")
                return False
        else:
            print_result(False, f"Failed to get patients: {patients_response.status_code}", patients_response.text)
            return False
        
        # Get doctors
        doctors_response = requests.get(f"{BASE_URL}/clinic/doctors-x", headers=headers)
        if doctors_response.status_code == 200:
            doctors_data = doctors_response.json()
            doctors = doctors_data.get("items", doctors_data) if isinstance(doctors_data, dict) else doctors_data
            if doctors:
                doctor_id = doctors[0]["doctor_id"]
                print_result(True, f"Found doctor: {doctors[0]['name']}", {"doctor_id": doctor_id})
            else:
                print_result(False, "No doctors found")
                return False
        else:
            print_result(False, f"Failed to get doctors: {doctors_response.status_code}", doctors_response.text)
            return False
        
        return True
    except Exception as e:
        print_result(False, f"Error getting existing data: {str(e)}")
        return False

def test_patient_360_data():
    """Test 3: Get Patient 360 data"""
    print_test("Get Patient 360 Data")
    
    headers = {"Authorization": f"Bearer {token}"}
    
    try:
        response = requests.get(f"{BASE_URL}/clinic/patients-x/{patient_id}", headers=headers)
        
        if response.status_code == 200:
            data = response.json()
            
            # Verify essential fields
            required_fields = ["patient_id", "name", "clinic_id"]
            missing_fields = [f for f in required_fields if f not in data]
            
            if missing_fields:
                print_result(False, f"Missing required fields: {missing_fields}", data)
                return False
            
            # Check if stats are present
            if "stats" in data:
                print_result(True, "Patient 360 data loaded successfully with stats", {
                    "patient_id": data.get("patient_id"),
                    "name": data.get("name"),
                    "stats": data.get("stats")
                })
            else:
                print_result(True, "Patient 360 data loaded successfully (no stats)", {
                    "patient_id": data.get("patient_id"),
                    "name": data.get("name")
                })
            return True
        else:
            print_result(False, f"Failed to get patient 360 data: {response.status_code}", response.text)
            return False
    except Exception as e:
        print_result(False, f"Error getting patient 360 data: {str(e)}")
        return False

def test_patient_appointments():
    """Test 4: Get Patient Appointments"""
    print_test("Get Patient Appointments")
    
    headers = {"Authorization": f"Bearer {token}"}
    
    try:
        response = requests.get(f"{BASE_URL}/clinic/patients-x/{patient_id}/appointments", headers=headers)
        
        if response.status_code == 200:
            data = response.json()
            print_result(True, f"Patient appointments loaded successfully. Count: {len(data)}", {
                "count": len(data),
                "sample": data[0] if data else None
            })
            return True
        else:
            print_result(False, f"Failed to get patient appointments: {response.status_code}", response.text)
            return False
    except Exception as e:
        print_result(False, f"Error getting patient appointments: {str(e)}")
        return False

def test_patient_encounters():
    """Test 5: Get Patient Encounters"""
    print_test("Get Patient Encounters")
    
    headers = {"Authorization": f"Bearer {token}"}
    
    try:
        response = requests.get(f"{BASE_URL}/clinic/patients-x/{patient_id}/encounters", headers=headers)
        
        if response.status_code == 200:
            data = response.json()
            print_result(True, f"Patient encounters loaded successfully. Count: {len(data)}", {
                "count": len(data),
                "sample": data[0] if data else None
            })
            return True
        else:
            print_result(False, f"Failed to get patient encounters: {response.status_code}", response.text)
            return False
    except Exception as e:
        print_result(False, f"Error getting patient encounters: {str(e)}")
        return False

def test_patient_followups():
    """Test 6: Get Patient Follow-ups"""
    print_test("Get Patient Follow-ups")
    
    headers = {"Authorization": f"Bearer {token}"}
    
    try:
        response = requests.get(f"{BASE_URL}/clinic/patients-x/{patient_id}/followups", headers=headers)
        
        if response.status_code == 200:
            data = response.json()
            print_result(True, f"Patient follow-ups loaded successfully. Count: {len(data)}", {
                "count": len(data),
                "sample": data[0] if data else None
            })
            return True
        else:
            print_result(False, f"Failed to get patient follow-ups: {response.status_code}", response.text)
            return False
    except Exception as e:
        print_result(False, f"Error getting patient follow-ups: {str(e)}")
        return False

def test_start_encounter_from_patient360():
    """Test 7: Start Encounter from Patient 360 page"""
    global encounter_id
    print_test("Start Encounter from Patient 360")
    
    headers = {"Authorization": f"Bearer {token}"}
    
    payload = {
        "patient_id": patient_id,
        "doctor_id": doctor_id,
        "chief_complaint": "Patient 360 test - routine checkup"
    }
    
    try:
        response = requests.post(f"{BASE_URL}/encounters", json=payload, headers=headers)
        
        if response.status_code == 200:
            data = response.json()
            encounter_id = data.get("encounter_id")
            
            # Verify essential fields
            if encounter_id and data.get("status") == "in_consultation":
                print_result(True, "Encounter started successfully from Patient 360", {
                    "encounter_id": encounter_id,
                    "status": data.get("status"),
                    "patient_id": data.get("patient_id"),
                    "doctor_id": data.get("doctor_id"),
                    "chief_complaint": data.get("chief_complaint")
                })
                return True
            else:
                print_result(False, "Encounter created but missing expected fields", data)
                return False
        else:
            print_result(False, f"Failed to start encounter: {response.status_code}", response.text)
            return False
    except Exception as e:
        print_result(False, f"Error starting encounter: {str(e)}")
        return False

def test_verify_encounter_created():
    """Test 8: Verify encounter was created and appears in patient encounters"""
    print_test("Verify Encounter Created")
    
    headers = {"Authorization": f"Bearer {token}"}
    
    try:
        response = requests.get(f"{BASE_URL}/clinic/patients-x/{patient_id}/encounters", headers=headers)
        
        if response.status_code == 200:
            encounters = response.json()
            
            # Find the encounter we just created
            found = False
            for enc in encounters:
                if enc.get("encounter_id") == encounter_id:
                    found = True
                    print_result(True, "Encounter appears in patient encounters list", {
                        "encounter_id": enc.get("encounter_id"),
                        "status": enc.get("status"),
                        "chief_complaint": enc.get("chief_complaint")
                    })
                    break
            
            if not found:
                print_result(False, f"Encounter {encounter_id} not found in patient encounters list")
                return False
            
            return True
        else:
            print_result(False, f"Failed to verify encounter: {response.status_code}", response.text)
            return False
    except Exception as e:
        print_result(False, f"Error verifying encounter: {str(e)}")
        return False

def run_all_tests():
    """Run all tests in sequence"""
    print("\n" + "="*80)
    print("PATIENT 360 PAGE & START ENCOUNTER TEST SUITE")
    print("Testing with: receptionist1@medigenie.in")
    print("="*80)
    
    tests = [
        ("Login", test_login),
        ("Get Patient and Doctor", test_get_patient_and_doctor),
        ("Patient 360 Data", test_patient_360_data),
        ("Patient Appointments", test_patient_appointments),
        ("Patient Encounters", test_patient_encounters),
        ("Patient Follow-ups", test_patient_followups),
        ("Start Encounter from Patient 360", test_start_encounter_from_patient360),
        ("Verify Encounter Created", test_verify_encounter_created)
    ]
    
    results = []
    for test_name, test_func in tests:
        result = test_func()
        results.append((test_name, result))
        if not result:
            print(f"\n⚠️  Test '{test_name}' failed. Continuing with remaining tests...")
    
    # Summary
    print("\n" + "="*80)
    print("TEST SUMMARY")
    print("="*80)
    passed = sum(1 for _, result in results if result)
    total = len(results)
    print(f"Tests Run: {total}")
    print(f"Passed: {passed}")
    print(f"Failed: {total - passed}")
    print("\nDetailed Results:")
    for test_name, result in results:
        status = "✅ PASS" if result else "❌ FAIL"
        print(f"  {status}: {test_name}")
    
    if passed == total:
        print("\n🎉 All tests passed!")
    else:
        print(f"\n⚠️  {total - passed} test(s) failed")
    
    return passed == total

if __name__ == "__main__":
    success = run_all_tests()
    exit(0 if success else 1)
