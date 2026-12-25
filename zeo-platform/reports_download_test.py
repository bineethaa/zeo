#!/usr/bin/env python3
"""
Backend Test: Reports Download Endpoints Testing
Tests SuperAdmin, ClinicAdmin, and Patient access to reports/export endpoints
"""
import requests
import json
from datetime import datetime

# Configuration
BASE_URL = "https://healthcare-cms-4.preview.emergentagent.com/api"
PASSWORD = "MediGenie@Test2026!"

# Test credentials
SUPERADMIN_EMAIL = "superadmin1@medigenie.in"
CLINICADMIN_EMAIL = "clinicadmin1@medigenie.in"
PATIENT_EMAIL = "patient1@medigenie.in"

def login(email, password):
    """Login and return token"""
    response = requests.post(f"{BASE_URL}/auth/login", json={
        "email": email,
        "password": password
    })
    if response.status_code == 200:
        data = response.json()
        return data.get("token")
    else:
        print(f"❌ Login failed for {email}: {response.status_code} - {response.text}")
        return None

def test_superadmin_reports(token):
    """Test SuperAdmin JSON reports endpoints"""
    print("\n" + "="*80)
    print("TESTING SUPERADMIN JSON REPORTS ENDPOINTS")
    print("="*80)
    
    headers = {"Authorization": f"Bearer {token}"}
    
    reports = [
        "/admin/reports/saas-revenue",
        "/admin/reports/clinic-summary",
        "/admin/reports/user-summary",
        "/admin/reports/usage",
        "/admin/reports/ai-usage",
        "/admin/reports/renewals"
    ]
    
    results = []
    for endpoint in reports:
        url = f"{BASE_URL}{endpoint}"
        print(f"\n📊 Testing: {endpoint}")
        response = requests.get(url, headers=headers)
        
        if response.status_code == 200:
            data = response.json()
            print(f"   ✅ SUCCESS - Status: {response.status_code}")
            print(f"   📄 Response keys: {list(data.keys())}")
            results.append({"endpoint": endpoint, "status": "PASS", "code": 200})
        else:
            print(f"   ❌ FAILED - Status: {response.status_code}")
            print(f"   📄 Response: {response.text[:200]}")
            results.append({"endpoint": endpoint, "status": "FAIL", "code": response.status_code})
    
    return results

def test_superadmin_exports(token):
    """Test SuperAdmin CSV export endpoints"""
    print("\n" + "="*80)
    print("TESTING SUPERADMIN CSV EXPORT ENDPOINTS")
    print("="*80)
    
    headers = {"Authorization": f"Bearer {token}"}
    
    exports = [
        "/export/patients.csv",
        "/export/appointments.csv",
        "/export/invoices.csv",
        "/export/audit-logs.csv",
        "/export/doctors.csv"
    ]
    
    results = []
    for endpoint in exports:
        url = f"{BASE_URL}{endpoint}"
        print(f"\n📥 Testing: {endpoint}")
        response = requests.get(url, headers=headers)
        
        if response.status_code == 200:
            content_type = response.headers.get('Content-Type', '')
            content_disposition = response.headers.get('Content-Disposition', '')
            content_length = len(response.content)
            
            print(f"   ✅ SUCCESS - Status: {response.status_code}")
            print(f"   📄 Content-Type: {content_type}")
            print(f"   📄 Content-Disposition: {content_disposition}")
            print(f"   📄 Content Length: {content_length} bytes")
            
            # Show first 200 chars of CSV
            csv_preview = response.text[:200]
            print(f"   📄 CSV Preview: {csv_preview}")
            
            results.append({
                "endpoint": endpoint, 
                "status": "PASS", 
                "code": 200,
                "is_csv": "text/csv" in content_type,
                "has_attachment": "attachment" in content_disposition,
                "size": content_length
            })
        else:
            print(f"   ❌ FAILED - Status: {response.status_code}")
            print(f"   📄 Response: {response.text[:200]}")
            results.append({"endpoint": endpoint, "status": "FAIL", "code": response.status_code})
    
    return results

def test_clinicadmin_exports(token):
    """Test ClinicAdmin CSV export endpoints (should be scoped to clinic)"""
    print("\n" + "="*80)
    print("TESTING CLINICADMIN CSV EXPORT ENDPOINTS (Scoped to Clinic)")
    print("="*80)
    
    headers = {"Authorization": f"Bearer {token}"}
    
    exports = [
        "/export/patients.csv",
        "/export/appointments.csv",
        "/export/invoices.csv",
        "/export/doctors.csv"
    ]
    
    results = []
    for endpoint in exports:
        url = f"{BASE_URL}{endpoint}"
        print(f"\n📥 Testing: {endpoint}")
        response = requests.get(url, headers=headers)
        
        if response.status_code == 200:
            content_type = response.headers.get('Content-Type', '')
            content_disposition = response.headers.get('Content-Disposition', '')
            content_length = len(response.content)
            
            print(f"   ✅ SUCCESS - Status: {response.status_code}")
            print(f"   📄 Content-Type: {content_type}")
            print(f"   📄 Content-Disposition: {content_disposition}")
            print(f"   📄 Content Length: {content_length} bytes")
            
            # Show first 200 chars of CSV
            csv_preview = response.text[:200]
            print(f"   📄 CSV Preview: {csv_preview}")
            
            results.append({
                "endpoint": endpoint, 
                "status": "PASS", 
                "code": 200,
                "is_csv": "text/csv" in content_type,
                "has_attachment": "attachment" in content_disposition,
                "size": content_length
            })
        elif response.status_code == 403:
            print(f"   ⚠️  FORBIDDEN - Status: {response.status_code}")
            print(f"   📄 Response: {response.text[:200]}")
            print(f"   ℹ️  This is expected if ClinicAdmin doesn't have this permission")
            results.append({"endpoint": endpoint, "status": "FORBIDDEN", "code": 403})
        else:
            print(f"   ❌ FAILED - Status: {response.status_code}")
            print(f"   📄 Response: {response.text[:200]}")
            results.append({"endpoint": endpoint, "status": "FAIL", "code": response.status_code})
    
    return results

def test_patient_exports(token):
    """Test Patient access to export endpoints (should be denied)"""
    print("\n" + "="*80)
    print("TESTING PATIENT CSV EXPORT ENDPOINTS (Should be Denied)")
    print("="*80)
    
    headers = {"Authorization": f"Bearer {token}"}
    
    exports = [
        "/export/patients.csv",
        "/export/appointments.csv",
        "/export/invoices.csv",
        "/export/doctors.csv"
    ]
    
    results = []
    for endpoint in exports:
        url = f"{BASE_URL}{endpoint}"
        print(f"\n📥 Testing: {endpoint}")
        response = requests.get(url, headers=headers)
        
        if response.status_code == 403:
            print(f"   ✅ CORRECTLY DENIED - Status: {response.status_code}")
            print(f"   📄 Response: {response.text[:200]}")
            results.append({"endpoint": endpoint, "status": "CORRECTLY_DENIED", "code": 403})
        elif response.status_code == 200:
            print(f"   ❌ SECURITY ISSUE - Patient should NOT have access!")
            print(f"   📄 Patient was able to download: {endpoint}")
            results.append({"endpoint": endpoint, "status": "SECURITY_ISSUE", "code": 200})
        else:
            print(f"   ⚠️  Unexpected Status: {response.status_code}")
            print(f"   📄 Response: {response.text[:200]}")
            results.append({"endpoint": endpoint, "status": "UNEXPECTED", "code": response.status_code})
    
    return results

def print_summary(all_results):
    """Print test summary"""
    print("\n" + "="*80)
    print("TEST SUMMARY")
    print("="*80)
    
    for test_name, results in all_results.items():
        print(f"\n{test_name}:")
        passed = sum(1 for r in results if r.get("status") in ["PASS", "CORRECTLY_DENIED"])
        total = len(results)
        print(f"  ✅ Passed: {passed}/{total}")
        
        for result in results:
            status_icon = "✅" if result.get("status") in ["PASS", "CORRECTLY_DENIED"] else "❌"
            print(f"    {status_icon} {result['endpoint']} - {result['status']} ({result['code']})")

def main():
    print("="*80)
    print("REPORTS DOWNLOAD ENDPOINTS TESTING")
    print("Testing SuperAdmin, ClinicAdmin, and Patient access")
    print("="*80)
    
    all_results = {}
    
    # Test SuperAdmin
    print("\n🔐 Logging in as SuperAdmin...")
    superadmin_token = login(SUPERADMIN_EMAIL, PASSWORD)
    if superadmin_token:
        print(f"✅ SuperAdmin login successful")
        all_results["SuperAdmin JSON Reports"] = test_superadmin_reports(superadmin_token)
        all_results["SuperAdmin CSV Exports"] = test_superadmin_exports(superadmin_token)
    else:
        print("❌ SuperAdmin login failed - skipping tests")
    
    # Test ClinicAdmin
    print("\n🔐 Logging in as ClinicAdmin...")
    clinicadmin_token = login(CLINICADMIN_EMAIL, PASSWORD)
    if clinicadmin_token:
        print(f"✅ ClinicAdmin login successful")
        all_results["ClinicAdmin CSV Exports"] = test_clinicadmin_exports(clinicadmin_token)
    else:
        print("❌ ClinicAdmin login failed - skipping tests")
    
    # Test Patient
    print("\n🔐 Logging in as Patient...")
    patient_token = login(PATIENT_EMAIL, PASSWORD)
    if patient_token:
        print(f"✅ Patient login successful")
        all_results["Patient Export Access (Should Deny)"] = test_patient_exports(patient_token)
    else:
        print("❌ Patient login failed - skipping tests")
    
    # Print summary
    print_summary(all_results)
    
    print("\n" + "="*80)
    print("TESTING COMPLETE")
    print("="*80)

if __name__ == "__main__":
    main()
