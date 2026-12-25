"""
Quick verification script to check encounter status after starting
"""
import requests

BASE_URL = "https://healthcare-cms-4.preview.emergentagent.com/api"
TEST_EMAIL = "clinicadmin1@medigenie.in"
TEST_PASSWORD = "MediGenie@Test2026!"

# Login
response = requests.post(
    f"{BASE_URL}/auth/login",
    json={"email": TEST_EMAIL, "password": TEST_PASSWORD}
)
token = response.json()["token"]
headers = {"Authorization": f"Bearer {token}"}

# Get latest encounter
enc_response = requests.get(f"{BASE_URL}/encounters", headers=headers)
encounters = enc_response.json()

if encounters:
    latest = encounters[0]
    print(f"Latest Encounter ID: {latest['encounter_id']}")
    print(f"Status: {latest['status']}")
    print(f"Appointment ID: {latest.get('appointment_id')}")
    print(f"Started At: {latest.get('started_at')}")
    print(f"Closed At: {latest.get('closed_at')}")
    
    # Get detailed encounter info
    detail_response = requests.get(f"{BASE_URL}/encounters/{latest['encounter_id']}", headers=headers)
    detail = detail_response.json()
    enc_detail = detail.get('encounter', {})
    print(f"\nDetailed Status: {enc_detail.get('status')}")
    print(f"Treatment Chain ID: {enc_detail.get('treatment_chain_id')}")
else:
    print("No encounters found")
