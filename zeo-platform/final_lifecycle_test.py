"""
Final Backend API Validation - Complete Application Lifecycle
Tests: Login -> Patient Creation -> Booking -> Encounter Lifecycle -> Billing
Using: clinicadmin1@medigenie.in
"""
import requests
import json
from datetime import datetime, timedelta, timezone

# Configuration
BASE_URL = "https://healthcare-cms-4.preview.emergentagent.com"
API = f"{BASE_URL}/api"

# Test credentials
EMAIL = "clinicadmin1@medigenie.in"
PASSWORD = "MediGenie@Test2026!"

# Test data storage
test_data = {}

def print_section(title):
    """Print a formatted section header"""
    print("\n" + "="*80)
    print(f"  {title}")
    print("="*80)

def print_result(test_name, success, details=""):
    """Print test result"""
    status = "✅ PASS" if success else "❌ FAIL"
    print(f"{status} | {test_name}")
    if details:
        print(f"     {details}")

def print_json(data, indent=2):
    """Pretty print JSON data"""
    print(json.dumps(data, indent=indent, default=str))

# ============================================================================
# TEST 1: LOGIN
# ============================================================================
def test_login():
    print_section("TEST 1: LOGIN")
    try:
        response = requests.post(
            f"{API}/auth/login",
            json={"email": EMAIL, "password": PASSWORD},
            timeout=15
        )
        
        if response.status_code == 200:
            data = response.json()
            test_data['token'] = data.get('token')
            test_data['user'] = data.get('user')
            test_data['clinic_id'] = data['user'].get('clinic_id')
            
            print_result("Login", True, f"User: {data['user'].get('name')}, Role: {data['user'].get('role')}")
            print(f"     Clinic ID: {test_data['clinic_id']}")
            return True
        else:
            print_result("Login", False, f"Status: {response.status_code}, Response: {response.text}")
            return False
    except Exception as e:
        print_result("Login", False, f"Exception: {str(e)}")
        return False

# ============================================================================
# TEST 2: CREATE PATIENT
# ============================================================================
def test_create_patient():
    print_section("TEST 2: CREATE PATIENT")
    try:
        headers = {"Authorization": f"Bearer {test_data['token']}"}
        
        # Generate unique patient data
        timestamp = datetime.now().strftime("%Y%m%d%H%M%S")
        patient_data = {
            "name": f"Test Patient {timestamp}",
            "phone": f"+919876{timestamp[-6:]}",
            "email": f"patient{timestamp}@test.com",
            "gender": "Male",
            "date_of_birth": "1990-01-15",
            "blood_group": "O+",
            "address": "123 Test Street, Test City"
        }
        
        response = requests.post(
            f"{API}/clinic/patients-x",
            json=patient_data,
            headers=headers,
            timeout=15
        )
        
        if response.status_code == 200:
            data = response.json()
            test_data['patient_id'] = data.get('patient_id')
            test_data['patient_name'] = data.get('name')
            
            print_result("Create Patient", True, f"Patient ID: {test_data['patient_id']}, Name: {test_data['patient_name']}")
            return True
        else:
            print_result("Create Patient", False, f"Status: {response.status_code}, Response: {response.text}")
            return False
    except Exception as e:
        print_result("Create Patient", False, f"Exception: {str(e)}")
        return False

# ============================================================================
# TEST 3: GET DOCTORS AND SERVICES
# ============================================================================
def test_get_doctors_and_services():
    print_section("TEST 3: GET DOCTORS AND SERVICES")
    try:
        headers = {"Authorization": f"Bearer {test_data['token']}"}
        
        # Get doctors
        doctors_response = requests.get(
            f"{API}/clinic/doctors",
            headers=headers,
            timeout=15
        )
        
        # Get services
        services_response = requests.get(
            f"{API}/clinic/services",
            headers=headers,
            timeout=15
        )
        
        if doctors_response.status_code == 200 and services_response.status_code == 200:
            doctors = doctors_response.json()
            services = services_response.json()
            
            if doctors and services:
                test_data['doctor_id'] = doctors[0].get('doctor_id')
                test_data['doctor_name'] = doctors[0].get('name')
                test_data['service_id'] = services[0].get('service_id')
                test_data['service_name'] = services[0].get('name')
                
                print_result("Get Doctors", True, f"Found {len(doctors)} doctors")
                print(f"     Selected Doctor: {test_data['doctor_name']} (ID: {test_data['doctor_id']})")
                print_result("Get Services", True, f"Found {len(services)} services")
                print(f"     Selected Service: {test_data['service_name']} (ID: {test_data['service_id']})")
                return True
            else:
                print_result("Get Doctors/Services", False, "No doctors or services found")
                return False
        else:
            print_result("Get Doctors/Services", False, f"Doctors: {doctors_response.status_code}, Services: {services_response.status_code}")
            return False
    except Exception as e:
        print_result("Get Doctors/Services", False, f"Exception: {str(e)}")
        return False

# ============================================================================
# TEST 4: CREATE APPOINTMENT
# ============================================================================
def test_create_appointment():
    print_section("TEST 4: CREATE APPOINTMENT")
    try:
        headers = {"Authorization": f"Bearer {test_data['token']}"}
        
        # Schedule appointment for tomorrow at 10:00 AM
        appointment_time = (datetime.now(timezone.utc) + timedelta(days=1)).replace(hour=10, minute=0, second=0, microsecond=0)
        
        appointment_data = {
            "patient_id": test_data['patient_id'],
            "doctor_id": test_data['doctor_id'],
            "service_id": test_data['service_id'],
            "appointment_datetime": appointment_time.isoformat(),
            "notes": "Final lifecycle test appointment"
        }
        
        response = requests.post(
            f"{API}/appointments",
            json=appointment_data,
            headers=headers,
            timeout=15
        )
        
        if response.status_code == 200:
            data = response.json()
            test_data['appointment_id'] = data.get('appointment_id')
            test_data['appointment_datetime'] = data.get('appointment_datetime')
            
            print_result("Create Appointment", True, f"Appointment ID: {test_data['appointment_id']}")
            print(f"     Status: {data.get('status')}")
            print(f"     Time: {test_data['appointment_datetime']}")
            return True
        else:
            print_result("Create Appointment", False, f"Status: {response.status_code}, Response: {response.text}")
            return False
    except Exception as e:
        print_result("Create Appointment", False, f"Exception: {str(e)}")
        return False

# ============================================================================
# TEST 5: CHECK-IN APPOINTMENT
# ============================================================================
def test_checkin_appointment():
    print_section("TEST 5: CHECK-IN APPOINTMENT")
    try:
        headers = {"Authorization": f"Bearer {test_data['token']}"}
        
        response = requests.patch(
            f"{API}/appointments/{test_data['appointment_id']}/status",
            params={"status": "Checked In"},
            headers=headers,
            timeout=15
        )
        
        if response.status_code == 200:
            # Get updated appointment to verify encounter creation
            appt_response = requests.get(
                f"{API}/appointments",
                headers=headers,
                timeout=15
            )
            
            if appt_response.status_code == 200:
                appointments = appt_response.json()
                current_appt = next((a for a in appointments if a['appointment_id'] == test_data['appointment_id']), None)
                
                if current_appt:
                    test_data['encounter_id'] = current_appt.get('encounter_id')
                    print_result("Check-in Appointment", True, f"Status: {current_appt.get('status')}")
                    print(f"     Encounter ID: {test_data['encounter_id']}")
                    return True
            
            print_result("Check-in Appointment", True, "Status updated (encounter ID not retrieved)")
            return True
        else:
            print_result("Check-in Appointment", False, f"Status: {response.status_code}, Response: {response.text}")
            return False
    except Exception as e:
        print_result("Check-in Appointment", False, f"Exception: {str(e)}")
        return False

# ============================================================================
# TEST 6: START ENCOUNTER
# ============================================================================
def test_start_encounter():
    print_section("TEST 6: START ENCOUNTER")
    try:
        headers = {"Authorization": f"Bearer {test_data['token']}"}
        
        encounter_data = {
            "appointment_id": test_data['appointment_id'],
            "patient_id": test_data['patient_id'],
            "doctor_id": test_data['doctor_id'],
            "chief_complaint": "Routine checkup and health assessment"
        }
        
        response = requests.post(
            f"{API}/encounters",
            json=encounter_data,
            headers=headers,
            timeout=15
        )
        
        if response.status_code == 200:
            data = response.json()
            # Update encounter_id if it was created new
            if not test_data.get('encounter_id'):
                test_data['encounter_id'] = data.get('encounter_id')
            
            print_result("Start Encounter", True, f"Encounter ID: {test_data['encounter_id']}")
            print(f"     Status: {data.get('status')}")
            print(f"     Chief Complaint: {data.get('chief_complaint')}")
            return True
        else:
            print_result("Start Encounter", False, f"Status: {response.status_code}, Response: {response.text}")
            return False
    except Exception as e:
        print_result("Start Encounter", False, f"Exception: {str(e)}")
        return False

# ============================================================================
# TEST 7: EDIT ENCOUNTER (Add Clinical Data)
# ============================================================================
def test_edit_encounter():
    print_section("TEST 7: EDIT ENCOUNTER - ADD CLINICAL DATA")
    try:
        headers = {"Authorization": f"Bearer {test_data['token']}"}
        
        clinical_data = {
            "symptoms": "Mild headache, fatigue",
            "vitals": {
                "blood_pressure": "120/80",
                "heart_rate": 72,
                "temperature": 98.6,
                "weight": 70,
                "height": 175
            },
            "observations": "Patient appears healthy, no acute distress",
            "diagnosis": "General health checkup - All vitals normal",
            "clinical_notes": "Patient advised to maintain healthy lifestyle. Regular exercise recommended.",
            "doctor_comments": "Follow-up in 6 months for routine checkup"
        }
        
        response = requests.patch(
            f"{API}/encounters/{test_data['encounter_id']}",
            json=clinical_data,
            headers=headers,
            timeout=15
        )
        
        if response.status_code == 200:
            print_result("Edit Encounter", True, "Clinical data added successfully")
            print(f"     Diagnosis: {clinical_data['diagnosis']}")
            print(f"     Vitals: BP={clinical_data['vitals']['blood_pressure']}, HR={clinical_data['vitals']['heart_rate']}")
            return True
        else:
            print_result("Edit Encounter", False, f"Status: {response.status_code}, Response: {response.text}")
            return False
    except Exception as e:
        print_result("Edit Encounter", False, f"Exception: {str(e)}")
        return False

# ============================================================================
# TEST 8: CLOSE ENCOUNTER
# ============================================================================
def test_close_encounter():
    print_section("TEST 8: CLOSE ENCOUNTER")
    try:
        headers = {"Authorization": f"Bearer {test_data['token']}"}
        
        close_data = {
            "status": "Completed"
        }
        
        response = requests.patch(
            f"{API}/encounters/{test_data['encounter_id']}",
            json=close_data,
            headers=headers,
            timeout=15
        )
        
        if response.status_code == 200:
            print_result("Close Encounter", True, "Encounter closed successfully")
            
            # Verify encounter status
            verify_response = requests.get(
                f"{API}/encounters/{test_data['encounter_id']}",
                headers=headers,
                timeout=15
            )
            
            if verify_response.status_code == 200:
                encounter = verify_response.json().get('encounter', {})
                print(f"     Status: {encounter.get('status')}")
                print(f"     Closed At: {encounter.get('closed_at')}")
            
            return True
        else:
            print_result("Close Encounter", False, f"Status: {response.status_code}, Response: {response.text}")
            return False
    except Exception as e:
        print_result("Close Encounter", False, f"Exception: {str(e)}")
        return False

# ============================================================================
# TEST 9: CREATE INVOICE
# ============================================================================
def test_create_invoice():
    print_section("TEST 9: CREATE INVOICE")
    try:
        headers = {"Authorization": f"Bearer {test_data['token']}"}
        
        invoice_data = {
            "patient_id": test_data['patient_id'],
            "appointment_id": test_data['appointment_id'],
            "encounter_id": test_data['encounter_id'],
            "items": [
                {
                    "description": "Consultation Fee",
                    "service_id": test_data['service_id'],
                    "quantity": 1,
                    "unit_price": 700,
                    "tax_rate": 18
                },
                {
                    "description": "Health Checkup Package",
                    "service_id": test_data['service_id'],
                    "quantity": 1,
                    "unit_price": 500,
                    "tax_rate": 18
                }
            ],
            "discount": 50,
            "notes": "Final lifecycle test invoice"
        }
        
        response = requests.post(
            f"{API}/billing/invoices",
            json=invoice_data,
            headers=headers,
            timeout=15
        )
        
        if response.status_code == 200:
            data = response.json()
            test_data['invoice_id'] = data.get('invoice_id')
            test_data['invoice_total'] = data.get('total')
            
            print_result("Create Invoice", True, f"Invoice ID: {test_data['invoice_id']}")
            print(f"     Invoice Number: {data.get('invoice_number')}")
            print(f"     Subtotal: ₹{data.get('subtotal')}")
            print(f"     Tax: ₹{data.get('tax_amount')}")
            print(f"     Discount: ₹{data.get('discount')}")
            print(f"     Total: ₹{data.get('total')}")
            print(f"     Status: {data.get('status')}")
            return True
        else:
            print_result("Create Invoice", False, f"Status: {response.status_code}, Response: {response.text}")
            return False
    except Exception as e:
        print_result("Create Invoice", False, f"Exception: {str(e)}")
        return False

# ============================================================================
# TEST 10: COLLECT PAYMENT
# ============================================================================
def test_collect_payment():
    print_section("TEST 10: COLLECT PAYMENT")
    try:
        headers = {"Authorization": f"Bearer {test_data['token']}"}
        
        payment_data = {
            "amount": test_data['invoice_total'],
            "method": "Cash",
            "transaction_reference": f"TXN-{datetime.now().strftime('%Y%m%d%H%M%S')}",
            "notes": "Full payment collected"
        }
        
        response = requests.post(
            f"{API}/billing/invoices/{test_data['invoice_id']}/payments",
            json=payment_data,
            headers=headers,
            timeout=15
        )
        
        if response.status_code == 200:
            data = response.json()
            test_data['payment_id'] = data.get('payment_id')
            
            print_result("Collect Payment", True, f"Payment ID: {test_data['payment_id']}")
            print(f"     Amount: ₹{data.get('amount')}")
            print(f"     Method: {data.get('method')}")
            print(f"     Status: {data.get('status')}")
            
            # Verify invoice status
            verify_response = requests.get(
                f"{API}/billing/invoices/{test_data['invoice_id']}",
                headers=headers,
                timeout=15
            )
            
            if verify_response.status_code == 200:
                invoice = verify_response.json().get('invoice', {})
                print(f"     Invoice Status: {invoice.get('status')}")
                print(f"     Balance: ₹{invoice.get('balance_amount')}")
            
            return True
        else:
            print_result("Collect Payment", False, f"Status: {response.status_code}, Response: {response.text}")
            return False
    except Exception as e:
        print_result("Collect Payment", False, f"Exception: {str(e)}")
        return False

# ============================================================================
# MAIN TEST EXECUTION
# ============================================================================
def run_all_tests():
    print("\n" + "="*80)
    print("  FINAL BACKEND API VALIDATION - COMPLETE APPLICATION LIFECYCLE")
    print("  User: clinicadmin1@medigenie.in")
    print("="*80)
    
    results = []
    
    # Run all tests in sequence
    results.append(("Login", test_login()))
    
    if results[-1][1]:  # Only continue if login succeeded
        results.append(("Create Patient", test_create_patient()))
        results.append(("Get Doctors/Services", test_get_doctors_and_services()))
        results.append(("Create Appointment", test_create_appointment()))
        results.append(("Check-in Appointment", test_checkin_appointment()))
        results.append(("Start Encounter", test_start_encounter()))
        results.append(("Edit Encounter", test_edit_encounter()))
        results.append(("Close Encounter", test_close_encounter()))
        results.append(("Create Invoice", test_create_invoice()))
        results.append(("Collect Payment", test_collect_payment()))
    
    # Print summary
    print_section("TEST SUMMARY")
    passed = sum(1 for _, result in results if result)
    total = len(results)
    
    for test_name, result in results:
        status = "✅ PASS" if result else "❌ FAIL"
        print(f"{status} | {test_name}")
    
    print("\n" + "-"*80)
    print(f"TOTAL: {passed}/{total} tests passed ({(passed/total*100):.1f}%)")
    print("-"*80)
    
    # Print test data summary
    if test_data:
        print_section("TEST DATA SUMMARY")
        print(f"Patient ID: {test_data.get('patient_id', 'N/A')}")
        print(f"Appointment ID: {test_data.get('appointment_id', 'N/A')}")
        print(f"Encounter ID: {test_data.get('encounter_id', 'N/A')}")
        print(f"Invoice ID: {test_data.get('invoice_id', 'N/A')}")
        print(f"Payment ID: {test_data.get('payment_id', 'N/A')}")
    
    return passed == total

if __name__ == "__main__":
    success = run_all_tests()
    exit(0 if success else 1)
