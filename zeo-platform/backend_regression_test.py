#!/usr/bin/env python3
"""
Backend Regression Test - Focused sweep for:
1. Doctor Edit
2. Appointment Edit
3. Service Category CRUD
4. SuperAdmin Invoices
5. Reports for Patients
"""
import requests
import json
from datetime import datetime, timedelta

# Backend URL
BASE_URL = "https://healthcare-cms-4.preview.emergentagent.com/api"

# Test credentials
CLINIC_ADMIN_EMAIL = "clinicadmin1@medigenie.in"
SUPER_ADMIN_EMAIL = "superadmin1@medigenie.in"
PASSWORD = "MediGenie@Test2026!"

# Test results
results = {
    "passed": [],
    "failed": [],
    "warnings": []
}

def log_pass(test_name, details=""):
    results["passed"].append(f"✅ {test_name}: {details}")
    print(f"✅ {test_name}: {details}")

def log_fail(test_name, details=""):
    results["failed"].append(f"❌ {test_name}: {details}")
    print(f"❌ {test_name}: {details}")

def log_warning(test_name, details=""):
    results["warnings"].append(f"⚠️  {test_name}: {details}")
    print(f"⚠️  {test_name}: {details}")

def login(email, password):
    """Login and return token"""
    try:
        response = requests.post(f"{BASE_URL}/auth/login", json={
            "email": email,
            "password": password
        }, timeout=10)
        
        if response.status_code == 200:
            data = response.json()
            return data.get("token"), data.get("user")
        else:
            log_fail("Login", f"Failed for {email}: {response.status_code} - {response.text}")
            return None, None
    except Exception as e:
        log_fail("Login", f"Exception for {email}: {str(e)}")
        return None, None

def test_doctor_edit(token, clinic_id):
    """Test Doctor Edit functionality"""
    print("\n=== Testing Doctor Edit ===")
    headers = {"Authorization": f"Bearer {token}"}
    
    try:
        # 1. Get list of doctors
        response = requests.get(f"{BASE_URL}/clinic/doctors-x", headers=headers, timeout=10)
        if response.status_code != 200:
            log_fail("Doctor Edit - List Doctors", f"Status {response.status_code}")
            return
        
        doctors = response.json()
        if not doctors:
            log_warning("Doctor Edit", "No doctors found to test edit")
            return
        
        doctor = doctors[0]
        doctor_id = doctor.get("doctor_id")
        original_bio = doctor.get("bio", "")
        
        log_pass("Doctor Edit - List Doctors", f"Found {len(doctors)} doctors")
        
        # 2. Update doctor bio
        new_bio = f"Updated bio at {datetime.now().isoformat()}"
        response = requests.patch(
            f"{BASE_URL}/clinic/doctors-x/{doctor_id}",
            headers=headers,
            json={"bio": new_bio},
            timeout=10
        )
        
        if response.status_code == 200:
            log_pass("Doctor Edit - Update Bio", f"Updated doctor {doctor.get('name')}")
        else:
            log_fail("Doctor Edit - Update Bio", f"Status {response.status_code} - {response.text}")
            return
        
        # 3. Verify update
        response = requests.get(f"{BASE_URL}/clinic/doctors-x/{doctor_id}/detail", headers=headers, timeout=10)
        if response.status_code == 200:
            updated_doctor = response.json()
            if updated_doctor.get("bio") == new_bio:
                log_pass("Doctor Edit - Verify Update", "Bio updated correctly")
            else:
                log_fail("Doctor Edit - Verify Update", f"Bio mismatch: expected '{new_bio}', got '{updated_doctor.get('bio')}'")
        else:
            log_fail("Doctor Edit - Verify Update", f"Status {response.status_code}")
        
        # 4. Test updating consultation fee
        original_fee = doctor.get("consultation_fee", 0)
        new_fee = original_fee + 50
        response = requests.patch(
            f"{BASE_URL}/clinic/doctors-x/{doctor_id}",
            headers=headers,
            json={"consultation_fee": new_fee},
            timeout=10
        )
        
        if response.status_code == 200:
            log_pass("Doctor Edit - Update Fee", f"Updated consultation fee to {new_fee}")
        else:
            log_fail("Doctor Edit - Update Fee", f"Status {response.status_code}")
        
    except Exception as e:
        log_fail("Doctor Edit", f"Exception: {str(e)}")

def test_appointment_edit(token, clinic_id):
    """Test Appointment Edit functionality"""
    print("\n=== Testing Appointment Edit ===")
    headers = {"Authorization": f"Bearer {token}"}
    
    try:
        # 1. Get list of appointments
        response = requests.get(f"{BASE_URL}/clinic/appointments-x", headers=headers, timeout=10)
        if response.status_code != 200:
            log_fail("Appointment Edit - List Appointments", f"Status {response.status_code}")
            return
        
        appointments = response.json()
        if not appointments:
            log_warning("Appointment Edit", "No appointments found to test edit")
            return
        
        # Find a non-terminal appointment
        appointment = None
        for appt in appointments:
            if appt.get("status") not in ["Cancelled", "No Show", "Completed", "Rescheduled"]:
                appointment = appt
                break
        
        if not appointment:
            log_warning("Appointment Edit", "No editable appointments found (all are in terminal status)")
            return
        
        appointment_id = appointment.get("appointment_id")
        log_pass("Appointment Edit - List Appointments", f"Found {len(appointments)} appointments")
        
        # 2. Update appointment notes
        new_notes = f"Updated notes at {datetime.now().isoformat()}"
        response = requests.patch(
            f"{BASE_URL}/clinic/appointments-x/{appointment_id}",
            headers=headers,
            json={"notes": new_notes},
            timeout=10
        )
        
        if response.status_code == 200:
            log_pass("Appointment Edit - Update Notes", f"Updated appointment {appointment_id}")
        else:
            log_fail("Appointment Edit - Update Notes", f"Status {response.status_code} - {response.text}")
            return
        
        # 3. Verify update
        response = requests.get(f"{BASE_URL}/clinic/appointments-x/{appointment_id}/detail", headers=headers, timeout=10)
        if response.status_code == 200:
            updated_appt = response.json()
            if updated_appt.get("notes") == new_notes:
                log_pass("Appointment Edit - Verify Update", "Notes updated correctly")
            else:
                log_fail("Appointment Edit - Verify Update", f"Notes mismatch")
        else:
            log_fail("Appointment Edit - Verify Update", f"Status {response.status_code}")
        
        # 4. Test updating priority
        response = requests.patch(
            f"{BASE_URL}/clinic/appointments-x/{appointment_id}",
            headers=headers,
            json={"priority": "high"},
            timeout=10
        )
        
        if response.status_code == 200:
            log_pass("Appointment Edit - Update Priority", "Updated priority to high")
        else:
            log_fail("Appointment Edit - Update Priority", f"Status {response.status_code}")
        
    except Exception as e:
        log_fail("Appointment Edit", f"Exception: {str(e)}")

def test_service_category_crud(token, clinic_id):
    """Test Service Category CRUD operations"""
    print("\n=== Testing Service Category CRUD ===")
    headers = {"Authorization": f"Bearer {token}"}
    
    try:
        # 1. CREATE - Create a new category
        category_name = f"Test Category {datetime.now().strftime('%H%M%S')}"
        response = requests.post(
            f"{BASE_URL}/clinic/service-categories",
            headers=headers,
            json={
                "name": category_name,
                "description": "Test category for regression testing",
                "status": "active"
            },
            timeout=10
        )
        
        if response.status_code == 200:
            category = response.json()
            category_id = category.get("category_id")
            log_pass("Service Category - CREATE", f"Created category: {category_name}")
        else:
            log_fail("Service Category - CREATE", f"Status {response.status_code} - {response.text}")
            return
        
        # 2. READ - Get list of categories
        response = requests.get(f"{BASE_URL}/clinic/service-categories", headers=headers, timeout=10)
        if response.status_code == 200:
            categories = response.json()
            found = any(cat.get("category_id") == category_id for cat in categories)
            if found:
                log_pass("Service Category - READ", f"Found {len(categories)} categories including new one")
            else:
                log_fail("Service Category - READ", "Created category not found in list")
        else:
            log_fail("Service Category - READ", f"Status {response.status_code}")
        
        # 3. UPDATE - Update category description
        new_description = f"Updated description at {datetime.now().isoformat()}"
        response = requests.patch(
            f"{BASE_URL}/clinic/service-categories/{category_id}",
            headers=headers,
            json={"description": new_description},
            timeout=10
        )
        
        if response.status_code == 200:
            log_pass("Service Category - UPDATE", "Updated category description")
        else:
            log_fail("Service Category - UPDATE", f"Status {response.status_code} - {response.text}")
        
        # 4. Verify update
        response = requests.get(f"{BASE_URL}/clinic/service-categories", headers=headers, timeout=10)
        if response.status_code == 200:
            categories = response.json()
            updated_cat = next((cat for cat in categories if cat.get("category_id") == category_id), None)
            if updated_cat and updated_cat.get("description") == new_description:
                log_pass("Service Category - Verify UPDATE", "Description updated correctly")
            else:
                log_fail("Service Category - Verify UPDATE", "Description not updated")
        
        # 5. DELETE - Soft delete category
        response = requests.delete(
            f"{BASE_URL}/clinic/service-categories/{category_id}",
            headers=headers,
            timeout=10
        )
        
        if response.status_code == 200:
            log_pass("Service Category - DELETE", "Soft deleted category")
        else:
            log_fail("Service Category - DELETE", f"Status {response.status_code} - {response.text}")
        
        # 6. Verify deletion (should not appear in default list)
        response = requests.get(f"{BASE_URL}/clinic/service-categories", headers=headers, timeout=10)
        if response.status_code == 200:
            categories = response.json()
            found = any(cat.get("category_id") == category_id for cat in categories)
            if not found:
                log_pass("Service Category - Verify DELETE", "Deleted category not in list")
            else:
                log_fail("Service Category - Verify DELETE", "Deleted category still appears in list")
        
    except Exception as e:
        log_fail("Service Category CRUD", f"Exception: {str(e)}")

def test_superadmin_invoices(token):
    """Test SuperAdmin Invoice functionality"""
    print("\n=== Testing SuperAdmin Invoices ===")
    headers = {"Authorization": f"Bearer {token}"}
    
    try:
        # 1. Get list of invoices
        response = requests.get(f"{BASE_URL}/admin/invoices", headers=headers, timeout=10)
        if response.status_code == 200:
            invoices = response.json()
            log_pass("SuperAdmin Invoices - List", f"Retrieved {len(invoices)} invoices")
        else:
            log_fail("SuperAdmin Invoices - List", f"Status {response.status_code} - {response.text}")
            return
        
        # 2. Get list of clinics for invoice creation
        response = requests.get(f"{BASE_URL}/admin/clinics", headers=headers, timeout=10)
        if response.status_code != 200:
            log_fail("SuperAdmin Invoices - Get Clinics", f"Status {response.status_code}")
            return
        
        clinics = response.json()
        if not clinics:
            log_warning("SuperAdmin Invoices", "No clinics found to create invoice")
            return
        
        clinic_id = clinics[0].get("clinic_id")
        log_pass("SuperAdmin Invoices - Get Clinics", f"Found {len(clinics)} clinics")
        
        # 3. Create a test invoice
        due_date = (datetime.now() + timedelta(days=30)).strftime("%Y-%m-%d")
        response = requests.post(
            f"{BASE_URL}/admin/invoices",
            headers=headers,
            json={
                "clinic_id": clinic_id,
                "items": [
                    {
                        "description": "Regression Test Item",
                        "quantity": 1,
                        "unit_price": 1000,
                        "tax_rate": 18
                    }
                ],
                "discount": 0,
                "due_date": due_date,
                "notes": "Regression test invoice"
            },
            timeout=10
        )
        
        if response.status_code == 200:
            invoice = response.json()
            invoice_id = invoice.get("invoice_id")
            total = invoice.get("total")
            log_pass("SuperAdmin Invoices - Create", f"Created invoice {invoice.get('invoice_number')} with total ₹{total}")
        else:
            log_fail("SuperAdmin Invoices - Create", f"Status {response.status_code} - {response.text}")
            return
        
        # 4. Update invoice with partial payment
        response = requests.patch(
            f"{BASE_URL}/admin/invoices/{invoice_id}",
            headers=headers,
            json={"paid_amount": 500},
            timeout=10
        )
        
        if response.status_code == 200:
            log_pass("SuperAdmin Invoices - Update Payment", "Updated paid amount to ₹500")
        else:
            log_fail("SuperAdmin Invoices - Update Payment", f"Status {response.status_code} - {response.text}")
        
    except Exception as e:
        log_fail("SuperAdmin Invoices", f"Exception: {str(e)}")

def test_reports(token):
    """Test Reports functionality"""
    print("\n=== Testing Reports ===")
    headers = {"Authorization": f"Bearer {token}"}
    
    try:
        # Test various report endpoints
        report_endpoints = [
            ("/admin/reports/saas-revenue", "SaaS Revenue Report"),
            ("/admin/reports/clinic-summary", "Clinic Summary Report"),
            ("/admin/reports/user-summary", "User Summary Report"),
            ("/admin/reports/usage", "Usage Report"),
            ("/admin/reports/ai-usage", "AI Usage Report"),
            ("/admin/reports/renewals", "Renewals Report"),
        ]
        
        for endpoint, name in report_endpoints:
            response = requests.get(f"{BASE_URL}{endpoint}", headers=headers, timeout=10)
            if response.status_code == 200:
                data = response.json()
                log_pass(f"Reports - {name}", f"Retrieved successfully")
            else:
                log_fail(f"Reports - {name}", f"Status {response.status_code}")
        
    except Exception as e:
        log_fail("Reports", f"Exception: {str(e)}")

def main():
    print("=" * 60)
    print("Backend Regression Test - Focused Sweep")
    print("=" * 60)
    
    # Test with Clinic Admin
    print("\n### Testing with Clinic Admin ###")
    clinic_token, clinic_user = login(CLINIC_ADMIN_EMAIL, PASSWORD)
    
    if clinic_token and clinic_user:
        clinic_id = clinic_user.get("clinic_id")
        log_pass("Clinic Admin Login", f"Logged in as {clinic_user.get('name')}")
        
        test_doctor_edit(clinic_token, clinic_id)
        test_appointment_edit(clinic_token, clinic_id)
        test_service_category_crud(clinic_token, clinic_id)
    else:
        log_fail("Clinic Admin Tests", "Could not login")
    
    # Test with Super Admin
    print("\n### Testing with Super Admin ###")
    super_token, super_user = login(SUPER_ADMIN_EMAIL, PASSWORD)
    
    if super_token and super_user:
        log_pass("Super Admin Login", f"Logged in as {super_user.get('name')}")
        
        test_superadmin_invoices(super_token)
        test_reports(super_token)
    else:
        log_fail("Super Admin Tests", "Could not login")
    
    # Print summary
    print("\n" + "=" * 60)
    print("TEST SUMMARY")
    print("=" * 60)
    print(f"\n✅ PASSED: {len(results['passed'])}")
    for item in results['passed']:
        print(f"  {item}")
    
    if results['warnings']:
        print(f"\n⚠️  WARNINGS: {len(results['warnings'])}")
        for item in results['warnings']:
            print(f"  {item}")
    
    if results['failed']:
        print(f"\n❌ FAILED: {len(results['failed'])}")
        for item in results['failed']:
            print(f"  {item}")
    else:
        print("\n🎉 All tests passed!")
    
    print("\n" + "=" * 60)

if __name__ == "__main__":
    main()
