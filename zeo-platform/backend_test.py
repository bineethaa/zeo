"""
Comprehensive Backend API Testing for MediGenie
Tests: Booking workflow, Encounter flow, Follow-ups generation, Billing logic
"""
import requests
import json
from datetime import datetime, timedelta, date

# Backend URL
BASE_URL = "https://healthcare-cms-4.preview.emergentagent.com/api"

# Test credentials
CREDENTIALS = {
    "receptionist": {"email": "receptionist1@medigenie.in", "password": "MediGenie@Test2026!"},
    "clinicadmin": {"email": "clinicadmin1@medigenie.in", "password": "MediGenie@Test2026!"},
    "doctor": {"email": "doctor1@medigenie.in", "password": "MediGenie@Test2026!"}
}

# Global test data storage
test_data = {}

def print_section(title):
    print(f"\n{'='*80}")
    print(f"  {title}")
    print(f"{'='*80}\n")

def print_test(name, passed, details=""):
    status = "✅ PASS" if passed else "❌ FAIL"
    print(f"{status} | {name}")
    if details:
        print(f"     {details}")

def login(role):
    """Login and return token"""
    print(f"🔐 Logging in as {role}...")
    creds = CREDENTIALS[role]
    response = requests.post(f"{BASE_URL}/auth/login", json=creds)
    if response.status_code == 200:
        data = response.json()
        token = data.get("token")
        user = data.get("user", {})
        print(f"   ✓ Logged in as {user.get('name')} ({user.get('role')})")
        return token, user
    else:
        print(f"   ✗ Login failed: {response.status_code} - {response.text}")
        return None, None

def test_booking_workflow():
    """Test complete booking workflow including schedule generation"""
    print_section("TEST 1: BOOKING WORKFLOW & SCHEDULE GENERATION")
    
    # Login as receptionist
    token, user = login("receptionist")
    if not token:
        print_test("Booking Workflow", False, "Login failed")
        return False
    
    headers = {"Authorization": f"Bearer {token}"}
    clinic_id = user.get("clinic_id")
    test_data["clinic_id"] = clinic_id
    test_data["receptionist_token"] = token
    
    # Step 1: Get clinic data to find doctors and services
    print("\n📋 Step 1: Fetching clinic data...")
    
    # Get doctors
    response = requests.get(f"{BASE_URL}/clinic/doctors-x", headers=headers)
    if response.status_code != 200:
        print_test("Get Doctors", False, f"Status: {response.status_code}")
        return False
    
    doctors = response.json()
    if not doctors:
        print_test("Get Doctors", False, "No doctors found")
        return False
    
    doctor = doctors[0]
    doctor_id = doctor.get("doctor_id")
    test_data["doctor_id"] = doctor_id
    print_test("Get Doctors", True, f"Found {len(doctors)} doctors. Using: {doctor.get('name')}")
    
    # Get services
    response = requests.get(f"{BASE_URL}/clinic/services-x", headers=headers)
    if response.status_code != 200:
        print_test("Get Services", False, f"Status: {response.status_code}")
        return False
    
    services = response.json()
    if not services:
        print_test("Get Services", False, "No services found")
        return False
    
    service = services[0]
    service_id = service.get("service_id")
    test_data["service_id"] = service_id
    print_test("Get Services", True, f"Found {len(services)} services. Using: {service.get('name')}")
    
    # Step 2: Test schedule generation - Get available slots
    print("\n📅 Step 2: Testing schedule generation logic...")
    
    # Get slots for tomorrow
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    response = requests.get(
        f"{BASE_URL}/appointments/slots",
        params={"clinic_id": clinic_id, "doctor_id": doctor_id, "service_id": service_id, "date": tomorrow},
        headers=headers
    )
    
    if response.status_code != 200:
        print_test("Schedule Generation", False, f"Status: {response.status_code} - {response.text}")
        return False
    
    slots_data = response.json()
    slots = slots_data.get("slots", [])
    duration = slots_data.get("duration_minutes")
    reason = slots_data.get("reason")
    
    if reason:
        print_test("Schedule Generation", True, f"Reason: {reason} (expected for off-day/leave)")
    elif slots:
        print_test("Schedule Generation", True, f"Generated {len(slots)} slots with {duration}min duration")
        test_data["available_slot"] = slots[0]["start"]
    else:
        print_test("Schedule Generation", False, "No slots generated and no reason provided")
        return False
    
    # Step 3: Get or create a patient
    print("\n👤 Step 3: Getting patient data...")
    
    response = requests.get(f"{BASE_URL}/clinic/patients-x", headers=headers, params={"limit": 1})
    if response.status_code != 200:
        print_test("Get Patient", False, f"Status: {response.status_code}")
        return False
    
    patients = response.json()
    if not patients:
        print_test("Get Patient", False, "No patients found")
        return False
    
    patient = patients[0]
    patient_id = patient.get("patient_id")
    test_data["patient_id"] = patient_id
    print_test("Get Patient", True, f"Using patient: {patient.get('name')}")
    
    # Step 4: Create appointment
    print("\n📝 Step 4: Creating appointment...")
    
    # Use a slot if available, otherwise use a future datetime
    if test_data.get("available_slot"):
        appointment_datetime = test_data["available_slot"]
    else:
        # Use tomorrow at 10 AM
        appointment_datetime = f"{tomorrow}T10:00:00+00:00"
    
    appointment_payload = {
        "patient_id": patient_id,
        "doctor_id": doctor_id,
        "service_id": service_id,
        "appointment_datetime": appointment_datetime,
        "notes": "Test appointment for comprehensive workflow testing"
    }
    
    response = requests.post(f"{BASE_URL}/appointments", json=appointment_payload, headers=headers)
    
    if response.status_code != 200:
        print_test("Create Appointment", False, f"Status: {response.status_code} - {response.text}")
        return False
    
    appointment = response.json()
    appointment_id = appointment.get("appointment_id")
    test_data["appointment_id"] = appointment_id
    
    # Verify appointment data
    checks = []
    checks.append(("Appointment ID", appointment_id is not None))
    checks.append(("Status is Confirmed", appointment.get("status") == "Confirmed"))
    checks.append(("Duration resolved", appointment.get("duration_minutes") is not None))
    checks.append(("Patient ID matches", appointment.get("patient_id") == patient_id))
    checks.append(("Doctor ID matches", appointment.get("doctor_id") == doctor_id))
    checks.append(("Service ID matches", appointment.get("service_id") == service_id))
    
    all_passed = all(check[1] for check in checks)
    details = ", ".join([f"{name}: {result}" for name, result in checks])
    print_test("Create Appointment", all_passed, details)
    
    return all_passed

def test_encounter_workflow():
    """Test encounter documentation flow: check-in, opening, editing, closing"""
    print_section("TEST 2: ENCOUNTER DOCUMENTATION FLOW")
    
    if "appointment_id" not in test_data:
        print_test("Encounter Workflow", False, "No appointment created in previous test")
        return False
    
    token = test_data.get("receptionist_token")
    headers = {"Authorization": f"Bearer {token}"}
    appointment_id = test_data["appointment_id"]
    
    # Step 1: Check-in appointment (creates encounter)
    print("\n🏥 Step 1: Check-in appointment (creates encounter)...")
    
    response = requests.post(
        f"{BASE_URL}/clinic/appointments-x/{appointment_id}/check-in",
        headers=headers
    )
    
    if response.status_code != 200:
        print_test("Check-in Appointment", False, f"Status: {response.status_code} - {response.text}")
        return False
    
    result = response.json()
    print_test("Check-in Appointment", result.get("ok") == True, f"Status: {result.get('status')}")
    
    # Verify encounter was created
    response = requests.get(f"{BASE_URL}/appointments", params={"patient_id": test_data["patient_id"]}, headers=headers)
    if response.status_code == 200:
        appointments = response.json()
        appt = next((a for a in appointments if a["appointment_id"] == appointment_id), None)
        if appt:
            encounter_id = appt.get("encounter_id")
            if encounter_id:
                test_data["encounter_id"] = encounter_id
                print_test("Encounter Created", True, f"Encounter ID: {encounter_id}")
            else:
                print_test("Encounter Created", False, "No encounter_id in appointment")
                return False
    
    # Step 2: Login as doctor to start encounter
    print("\n👨‍⚕️ Step 2: Doctor starts encounter...")
    
    doctor_token, doctor_user = login("doctor")
    if not doctor_token:
        print_test("Doctor Login", False, "Login failed")
        return False
    
    doctor_headers = {"Authorization": f"Bearer {doctor_token}"}
    test_data["doctor_token"] = doctor_token
    
    # Start encounter (update status to in_consultation)
    start_payload = {
        "appointment_id": appointment_id,
        "patient_id": test_data["patient_id"],
        "doctor_id": test_data["doctor_id"],
        "chief_complaint": "Routine checkup and health assessment"
    }
    
    response = requests.post(f"{BASE_URL}/encounters", json=start_payload, headers=doctor_headers)
    
    if response.status_code != 200:
        print_test("Start Encounter", False, f"Status: {response.status_code} - {response.text}")
        return False
    
    encounter = response.json()
    encounter_id = encounter.get("encounter_id")
    
    # Update test_data with encounter_id if not already set
    if not test_data.get("encounter_id"):
        test_data["encounter_id"] = encounter_id
    
    checks = []
    checks.append(("Encounter ID", encounter_id is not None))
    checks.append(("Status in_consultation", encounter.get("status") == "in_consultation"))
    checks.append(("Started timestamp", encounter.get("started_at") is not None))
    
    all_passed = all(check[1] for check in checks)
    details = ", ".join([f"{name}: {result}" for name, result in checks])
    print_test("Start Encounter", all_passed, details)
    
    # Step 3: Edit encounter (add clinical data)
    print("\n📝 Step 3: Editing encounter with clinical data...")
    
    update_payload = {
        "symptoms": "Mild fatigue, occasional headaches",
        "vitals": {
            "blood_pressure": "120/80",
            "heart_rate": 72,
            "temperature": 98.6,
            "weight": 70,
            "height": 175
        },
        "observations": "Patient appears healthy, no acute distress",
        "diagnosis": "General health checkup - all vitals normal",
        "clinical_notes": "Advised regular exercise and balanced diet",
        "doctor_comments": "Follow-up recommended in 3 months"
    }
    
    response = requests.patch(
        f"{BASE_URL}/encounters/{test_data['encounter_id']}",
        json=update_payload,
        headers=doctor_headers
    )
    
    if response.status_code != 200:
        print_test("Edit Encounter", False, f"Status: {response.status_code} - {response.text}")
        return False
    
    result = response.json()
    print_test("Edit Encounter", result.get("ok") == True, "Clinical data updated")
    
    # Step 4: Close encounter (with follow-up generation)
    print("\n🏁 Step 4: Closing encounter with follow-up generation...")
    
    close_payload = {
        "status": "Completed",
        "requires_followup": True,
        "followup_due_in_days": 90,
        "followup_reason": "Routine health checkup follow-up",
        "followup_priority": "normal"
    }
    
    response = requests.patch(
        f"{BASE_URL}/encounters/{test_data['encounter_id']}",
        json=close_payload,
        headers=doctor_headers
    )
    
    if response.status_code != 200:
        print_test("Close Encounter", False, f"Status: {response.status_code} - {response.text}")
        return False
    
    result = response.json()
    auto_followup_id = result.get("auto_followup_id")
    
    checks = []
    checks.append(("Encounter closed", result.get("ok") == True))
    checks.append(("Follow-up created", auto_followup_id is not None))
    
    if auto_followup_id:
        test_data["followup_id"] = auto_followup_id
    
    all_passed = all(check[1] for check in checks)
    details = ", ".join([f"{name}: {result}" for name, result in checks])
    print_test("Close Encounter", all_passed, details)
    
    # Verify encounter is closed
    response = requests.get(f"{BASE_URL}/encounters/{test_data['encounter_id']}", headers=doctor_headers)
    if response.status_code == 200:
        enc_data = response.json()
        encounter = enc_data.get("encounter")
        if encounter:
            is_closed = encounter.get("status") in ["Completed", "Closed", "closed"]
            has_closed_at = encounter.get("closed_at") is not None
            print_test("Verify Encounter Closed", is_closed and has_closed_at, 
                      f"Status: {encounter.get('status')}, Closed at: {encounter.get('closed_at')}")
    
    return all_passed

def test_followup_generation():
    """Test follow-up generation logic upon encounter close"""
    print_section("TEST 3: FOLLOW-UP GENERATION LOGIC")
    
    if "followup_id" not in test_data:
        print_test("Follow-up Generation", False, "No follow-up created in encounter close")
        return False
    
    doctor_token = test_data.get("doctor_token")
    if not doctor_token:
        print_test("Follow-up Generation", False, "No doctor token available")
        return False
    
    headers = {"Authorization": f"Bearer {doctor_token}"}
    followup_id = test_data["followup_id"]
    
    # Get follow-up details
    print("\n🔍 Verifying follow-up details...")
    
    response = requests.get(f"{BASE_URL}/clinic/followups-x/{followup_id}/detail", headers=headers)
    
    if response.status_code != 200:
        print_test("Get Follow-up Details", False, f"Status: {response.status_code} - {response.text}")
        return False
    
    followup = response.json()
    
    # Verify follow-up data
    checks = []
    checks.append(("Follow-up ID matches", followup.get("followup_id") == followup_id))
    checks.append(("Patient ID matches", followup.get("patient_id") == test_data["patient_id"]))
    checks.append(("Doctor ID matches", followup.get("doctor_id") == test_data["doctor_id"]))
    checks.append(("Status is pending", followup.get("status") == "pending"))
    checks.append(("Due date set", followup.get("due_date") is not None))
    checks.append(("Reason set", followup.get("reason") is not None))
    checks.append(("Priority set", followup.get("priority") in ["low", "normal", "high", "urgent"]))
    checks.append(("Source encounter linked", followup.get("source_encounter_id") == test_data["encounter_id"]))
    checks.append(("Auto-created flag", followup.get("auto_created") == True))
    
    # Verify due date calculation (should be ~90 days from now)
    due_date = followup.get("due_date")
    if due_date:
        try:
            due = datetime.fromisoformat(due_date.replace("Z", "+00:00")).date()
            today = date.today()
            days_diff = (due - today).days
            # Allow some tolerance (88-92 days)
            checks.append(("Due date calculation", 88 <= days_diff <= 92))
        except:
            checks.append(("Due date calculation", False))
    
    all_passed = all(check[1] for check in checks)
    
    print_test("Follow-up Generation", all_passed, f"All checks: {sum(c[1] for c in checks)}/{len(checks)} passed")
    
    for name, result in checks:
        status = "✓" if result else "✗"
        print(f"     {status} {name}")
    
    return all_passed

def test_billing_logic():
    """Test billing and invoicing mathematical logic"""
    print_section("TEST 4: BILLING & INVOICING MATHEMATICAL LOGIC")
    
    if "appointment_id" not in test_data:
        print_test("Billing Logic", False, "No appointment available for billing")
        return False
    
    # Login as receptionist for billing
    token = test_data.get("receptionist_token")
    if not token:
        token, _ = login("receptionist")
    
    headers = {"Authorization": f"Bearer {token}"}
    
    # Step 1: Create invoice with complex calculations
    print("\n💰 Step 1: Creating invoice with tax calculations...")
    
    invoice_payload = {
        "patient_id": test_data["patient_id"],
        "appointment_id": test_data["appointment_id"],
        "encounter_id": test_data.get("encounter_id"),
        "items": [
            {
                "description": "General Consultation",
                "service_id": test_data["service_id"],
                "quantity": 1,
                "unit_price": 700.00,
                "tax_rate": 18.0
            },
            {
                "description": "Blood Test - Complete Blood Count",
                "service_id": test_data["service_id"],
                "quantity": 1,
                "unit_price": 500.00,
                "tax_rate": 18.0
            },
            {
                "description": "Medicines",
                "service_id": test_data["service_id"],
                "quantity": 3,
                "unit_price": 150.00,
                "tax_rate": 12.0
            }
        ],
        "discount": 100.00,
        "notes": "Test invoice for mathematical validation"
    }
    
    response = requests.post(f"{BASE_URL}/billing/invoices", json=invoice_payload, headers=headers)
    
    if response.status_code != 200:
        print_test("Create Invoice", False, f"Status: {response.status_code} - {response.text}")
        return False
    
    invoice = response.json()
    invoice_id = invoice.get("invoice_id")
    test_data["invoice_id"] = invoice_id
    
    # Verify mathematical calculations
    print("\n🧮 Step 2: Verifying mathematical calculations...")
    
    # Expected calculations:
    # Item 1: 700 * 1 = 700, tax = 700 * 0.18 = 126, total = 826
    # Item 2: 500 * 1 = 500, tax = 500 * 0.18 = 90, total = 590
    # Item 3: 150 * 3 = 450, tax = 450 * 0.12 = 54, total = 504
    # Subtotal = 700 + 500 + 450 = 1650
    # Tax = 126 + 90 + 54 = 270
    # Total before discount = 1650 + 270 = 1920
    # Total after discount = 1920 - 100 = 1820
    
    expected_subtotal = 1650.00
    expected_tax = 270.00
    expected_total = 1820.00
    expected_discount = 100.00
    
    checks = []
    checks.append(("Invoice ID", invoice_id is not None))
    checks.append(("Invoice number", invoice.get("invoice_number") is not None))
    checks.append(("Subtotal", abs(invoice.get("subtotal", 0) - expected_subtotal) < 0.01))
    checks.append(("Tax amount", abs(invoice.get("tax_amount", 0) - expected_tax) < 0.01))
    checks.append(("Discount", abs(invoice.get("discount", 0) - expected_discount) < 0.01))
    checks.append(("Total", abs(invoice.get("total", 0) - expected_total) < 0.01))
    checks.append(("Balance equals total", abs(invoice.get("balance_amount", 0) - expected_total) < 0.01))
    checks.append(("Paid amount is 0", invoice.get("paid_amount", -1) == 0))
    checks.append(("Status is Pending", invoice.get("status") == "Pending"))
    checks.append(("3 items", len(invoice.get("items", [])) == 3))
    
    all_passed = all(check[1] for check in checks)
    
    print_test("Invoice Calculations", all_passed, 
               f"Subtotal: {invoice.get('subtotal')}, Tax: {invoice.get('tax_amount')}, Total: {invoice.get('total')}")
    
    for name, result in checks:
        status = "✓" if result else "✗"
        print(f"     {status} {name}")
    
    # Step 3: Test partial payment
    print("\n💳 Step 3: Testing partial payment...")
    
    partial_payment = 1000.00
    payment_payload = {
        "amount": partial_payment,
        "method": "Cash",
        "transaction_reference": "TEST-PARTIAL-001",
        "notes": "Partial payment test"
    }
    
    response = requests.post(
        f"{BASE_URL}/billing/invoices/{invoice_id}/payments",
        json=payment_payload,
        headers=headers
    )
    
    if response.status_code != 200:
        print_test("Partial Payment", False, f"Status: {response.status_code} - {response.text}")
        return False
    
    payment = response.json()
    
    # Get updated invoice
    response = requests.get(f"{BASE_URL}/billing/invoices/{invoice_id}", headers=headers)
    if response.status_code != 200:
        print_test("Get Updated Invoice", False, f"Status: {response.status_code}")
        return False
    
    invoice_data = response.json()
    updated_invoice = invoice_data.get("invoice")
    
    expected_balance = expected_total - partial_payment  # 1820 - 1000 = 820
    
    checks = []
    checks.append(("Payment recorded", payment.get("payment_id") is not None))
    checks.append(("Payment amount", abs(payment.get("amount", 0) - partial_payment) < 0.01))
    checks.append(("Paid amount updated", abs(updated_invoice.get("paid_amount", 0) - partial_payment) < 0.01))
    checks.append(("Balance calculated", abs(updated_invoice.get("balance_amount", 0) - expected_balance) < 0.01))
    checks.append(("Status is Partial", updated_invoice.get("status") == "Partial"))
    
    all_passed_partial = all(check[1] for check in checks)
    print_test("Partial Payment", all_passed_partial, 
               f"Paid: {updated_invoice.get('paid_amount')}, Balance: {updated_invoice.get('balance_amount')}")
    
    # Step 4: Test full payment
    print("\n💵 Step 4: Testing full payment...")
    
    remaining_amount = expected_balance
    payment_payload = {
        "amount": remaining_amount,
        "method": "Card",
        "transaction_reference": "TEST-FULL-002",
        "notes": "Full payment completion test"
    }
    
    response = requests.post(
        f"{BASE_URL}/billing/invoices/{invoice_id}/payments",
        json=payment_payload,
        headers=headers
    )
    
    if response.status_code != 200:
        print_test("Full Payment", False, f"Status: {response.status_code} - {response.text}")
        return False
    
    # Get final invoice
    response = requests.get(f"{BASE_URL}/billing/invoices/{invoice_id}", headers=headers)
    if response.status_code != 200:
        print_test("Get Final Invoice", False, f"Status: {response.status_code}")
        return False
    
    invoice_data = response.json()
    final_invoice = invoice_data.get("invoice")
    
    checks = []
    checks.append(("Total paid", abs(final_invoice.get("paid_amount", 0) - expected_total) < 0.01))
    checks.append(("Balance is 0", abs(final_invoice.get("balance_amount", 0)) < 0.01))
    checks.append(("Status is Paid", final_invoice.get("status") == "Paid"))
    checks.append(("2 payments recorded", len(invoice_data.get("payments", [])) == 2))
    
    all_passed_full = all(check[1] for check in checks)
    print_test("Full Payment", all_passed_full, 
               f"Total Paid: {final_invoice.get('paid_amount')}, Balance: {final_invoice.get('balance_amount')}")
    
    return all_passed and all_passed_partial and all_passed_full

def test_public_booking_preselection():
    """Test public website booking with pre-selection integration"""
    print_section("TEST 5: PUBLIC WEBSITE BOOKING WITH PRE-SELECTION")
    
    # Get clinic slug
    print("\n🌐 Step 1: Getting clinic information...")
    
    # Login to get clinic data
    token, user = login("clinicadmin")
    if not token:
        print_test("Public Booking", False, "Login failed")
        return False
    
    headers = {"Authorization": f"Bearer {token}"}
    clinic_id = user.get("clinic_id")
    
    # Get clinic details
    response = requests.get(f"{BASE_URL}/clinic", headers=headers)
    if response.status_code != 200:
        print_test("Get Clinic", False, f"Status: {response.status_code}")
        return False
    
    clinic = response.json()
    slug = clinic.get("slug")
    
    if not slug:
        print_test("Get Clinic Slug", False, "No slug found")
        return False
    
    print_test("Get Clinic Slug", True, f"Slug: {slug}")
    
    # Step 2: Get public clinic data (simulating public website)
    print("\n🏥 Step 2: Fetching public clinic data...")
    
    response = requests.get(f"{BASE_URL}/appointments/public/clinic/{slug}")
    
    if response.status_code != 200:
        print_test("Public Clinic Data", False, f"Status: {response.status_code}")
        return False
    
    public_data = response.json()
    clinic_data = public_data.get("clinic")
    services = public_data.get("services", [])
    doctors = public_data.get("doctors", [])
    
    checks = []
    checks.append(("Clinic data", clinic_data is not None))
    checks.append(("Services available", len(services) > 0))
    checks.append(("Doctors available", len(doctors) > 0))
    
    all_passed = all(check[1] for check in checks)
    print_test("Public Clinic Data", all_passed, 
               f"Services: {len(services)}, Doctors: {len(doctors)}")
    
    if not all_passed:
        return False
    
    # Step 3: Get public slots (simulating service/doctor pre-selection)
    print("\n📅 Step 3: Getting public slots with pre-selection...")
    
    selected_service = services[0]
    selected_doctor = doctors[0]
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    
    response = requests.get(
        f"{BASE_URL}/appointments/public/slots",
        params={
            "slug": slug,
            "doctor_id": selected_doctor["doctor_id"],
            "service_id": selected_service["service_id"],
            "date": tomorrow
        }
    )
    
    if response.status_code != 200:
        print_test("Public Slots", False, f"Status: {response.status_code}")
        return False
    
    slots_data = response.json()
    slots = slots_data.get("slots", [])
    reason = slots_data.get("reason")
    
    if reason:
        print_test("Public Slots", True, f"Reason: {reason} (expected for off-day/leave)")
        # Use a future time anyway for testing
        slot_time = f"{tomorrow}T14:00:00+00:00"
    elif slots:
        print_test("Public Slots", True, f"Found {len(slots)} available slots")
        slot_time = slots[0]["start"]
    else:
        print_test("Public Slots", False, "No slots and no reason")
        return False
    
    # Step 4: Create public booking
    print("\n📝 Step 4: Creating public booking...")
    
    booking_payload = {
        "doctor_id": selected_doctor["doctor_id"],
        "service_id": selected_service["service_id"],
        "appointment_datetime": slot_time,
        "patient_name": "John Doe Public",
        "patient_phone": "+919876543210",
        "patient_email": "john.public@test.com",
        "patient_gender": "Male",
        "notes": "Public booking test with pre-selection",
        "consent": True
    }
    
    response = requests.post(
        f"{BASE_URL}/appointments/public/book",
        params={"slug": slug},
        json=booking_payload
    )
    
    if response.status_code != 200:
        print_test("Public Booking", False, f"Status: {response.status_code} - {response.text}")
        return False
    
    booking = response.json()
    
    checks = []
    checks.append(("Appointment created", booking.get("appointment_id") is not None))
    checks.append(("Patient created/found", booking.get("patient_id") is not None))
    checks.append(("Status is Scheduled", booking.get("status") == "Scheduled"))
    
    all_passed = all(check[1] for check in checks)
    print_test("Public Booking", all_passed, f"Appointment ID: {booking.get('appointment_id')}")
    
    return all_passed

def run_all_tests():
    """Run all comprehensive tests"""
    print("\n" + "="*80)
    print("  MEDIGENIE COMPREHENSIVE BACKEND API TESTING")
    print("  Testing: Booking, Encounter, Follow-ups, Billing Logic")
    print("="*80)
    
    results = {}
    
    # Test 1: Booking workflow with schedule generation
    try:
        results["booking_workflow"] = test_booking_workflow()
    except Exception as e:
        print(f"\n❌ EXCEPTION in Booking Workflow: {str(e)}")
        results["booking_workflow"] = False
    
    # Test 2: Encounter documentation flow
    try:
        results["encounter_flow"] = test_encounter_workflow()
    except Exception as e:
        print(f"\n❌ EXCEPTION in Encounter Flow: {str(e)}")
        results["encounter_flow"] = False
    
    # Test 3: Follow-up generation
    try:
        results["followup_generation"] = test_followup_generation()
    except Exception as e:
        print(f"\n❌ EXCEPTION in Follow-up Generation: {str(e)}")
        results["followup_generation"] = False
    
    # Test 4: Billing logic
    try:
        results["billing_logic"] = test_billing_logic()
    except Exception as e:
        print(f"\n❌ EXCEPTION in Billing Logic: {str(e)}")
        results["billing_logic"] = False
    
    # Test 5: Public booking with pre-selection
    try:
        results["public_booking"] = test_public_booking_preselection()
    except Exception as e:
        print(f"\n❌ EXCEPTION in Public Booking: {str(e)}")
        results["public_booking"] = False
    
    # Summary
    print_section("TEST SUMMARY")
    
    total = len(results)
    passed = sum(1 for v in results.values() if v)
    
    print(f"Total Tests: {total}")
    print(f"Passed: {passed}")
    print(f"Failed: {total - passed}")
    print(f"Success Rate: {(passed/total)*100:.1f}%\n")
    
    for test_name, result in results.items():
        status = "✅ PASS" if result else "❌ FAIL"
        print(f"{status} | {test_name.replace('_', ' ').title()}")
    
    print("\n" + "="*80)
    
    return all(results.values())

if __name__ == "__main__":
    success = run_all_tests()
    exit(0 if success else 1)
