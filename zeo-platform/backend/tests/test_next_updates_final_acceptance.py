import base64
import os
import uuid

import requests

BASE = os.environ.get("REACT_APP_BACKEND_URL", "http://localhost:8001").rstrip("/")
API = f"{BASE}/api"
PASSWORD = os.environ.get("TEST_USER_PASSWORD", "MediGenie@Test2026!")


def auth(email, password=PASSWORD):
    result = requests.post(f"{API}/auth/login", json={"email": email, "password": password}, timeout=20)
    assert result.status_code == 200, result.text
    return {"Authorization": f"Bearer {result.json()['token']}"}


def test_reviewed_package_payment_becomes_real_subscription_and_public_location():
    suffix = uuid.uuid4().hex[:10]
    email = f"final-approval-{suffix}@example.com"
    submitted = requests.post(f"{API}/auth/register-clinic", json={"clinic_name": f"Final Location Clinic {suffix}", "clinic_slug": f"final-location-{suffix}", "admin_name": "Final QA Admin", "admin_email": email, "admin_password": "NeverStoredPassword123!"}, timeout=20)
    assert submitted.status_code == 200, submitted.text
    application_id = submitted.json()["application_id"]
    super_headers = auth("superadmin1@medigenie.in")
    plans = requests.get(f"{API}/plans", headers=super_headers, timeout=20)
    assert plans.status_code == 200 and plans.json(), plans.text
    plan = next((p for p in plans.json() if p.get("status") == "active"), plans.json()[0])
    reviewed = requests.post(f"{API}/admin/clinic-applications/{application_id}/transition", headers=super_headers, json={"status": "under_review", "reason": "Final acceptance review"}, timeout=20)
    assert reviewed.status_code == 200, reviewed.text
    payment_reference = f"QA-PAY-{suffix}"
    package_review = requests.post(f"{API}/admin/clinic-applications/{application_id}/review", headers=super_headers, json={"plan_id": plan["plan_id"], "billing_cycle": "yearly", "payment_status": "confirmed_online", "payment_reference": payment_reference, "amount": 12500, "notes": "Gateway payment verified in final acceptance"}, timeout=20)
    assert package_review.status_code == 200, package_review.text
    assert package_review.json()["review"]["plan_id"] == plan["plan_id"]
    assert requests.post(f"{API}/admin/clinic-applications/{application_id}/transition", headers=super_headers, json={"status": "approved", "reason": "Package confirmed"}, timeout=20).status_code == 200
    active = requests.post(f"{API}/admin/clinic-applications/{application_id}/transition", headers=super_headers, json={"status": "active", "reason": "Payment confirmed"}, timeout=20)
    assert active.status_code == 200, active.text
    token = active.json()["activation_token"]
    activation = requests.post(f"{API}/auth/activate-clinic-admin", json={"token": token, "password": "FinalSecurePassword123!"}, timeout=20)
    assert activation.status_code == 200, activation.text
    clinic_headers = auth(email, "FinalSecurePassword123!")
    profile = requests.get(f"{API}/clinic/profile", headers=clinic_headers, timeout=20).json()
    clinic_id = profile["clinic_id"]
    detail = requests.get(f"{API}/admin/clinics/{clinic_id}/detail", headers=super_headers, timeout=20)
    assert detail.status_code == 200, detail.text
    assert detail.json()["plan_id"] == plan["plan_id"]
    assert detail.json()["payment_status"] == "confirmed_online"
    subscription = requests.get(f"{API}/subscriptions/clinic/{clinic_id}", headers=super_headers, timeout=20)
    assert subscription.status_code == 200, subscription.text
    assert subscription.json()["subscription"]["payment_reference"] == payment_reference
    old_period_end = subscription.json()["subscription"]["current_period_end"]
    offline_reference = f"CASH-{suffix}"
    offline = requests.post(f"{API}/subscriptions/clinic/{clinic_id}/payment/offline", headers=super_headers,
                            json={"amount": 12500, "method": "cash", "reference": offline_reference,
                                  "notes": "Collected at the platform office"}, timeout=20)
    assert offline.status_code == 200, offline.text
    assert offline.json()["method"] == "cash" and offline.json()["period_end"] > old_period_end
    duplicate_offline = requests.post(f"{API}/subscriptions/clinic/{clinic_id}/payment/offline", headers=super_headers,
                                      json={"amount": 12500, "method": "cash", "reference": offline_reference}, timeout=20)
    assert duplicate_offline.status_code == 409
    for file_format, signature in (("pdf", b"%PDF"), ("docx", b"PK"), ("json", b"{")):
        exported = requests.get(f"{API}/admin/api-documentation/download/{file_format}", headers=super_headers, timeout=60)
        assert exported.status_code == 200 and exported.content.startswith(signature), exported.text[:500]
    assert requests.get(f"{BASE}/openapi.json", timeout=20).status_code == 404
    location = requests.patch(f"{API}/clinic/profile", headers=clinic_headers, json={"address": "MG Road", "state": "Kerala", "district": "Kottayam", "city": "Kottayam", "locality": "Kumarakom", "postal_code": "686563", "latitude": 9.5916, "longitude": 76.5222, "departments": ["Dental Care", "Dermatology"], "description": "A multidisciplinary clinic with experienced specialists and online booking.", "public_directory_enabled": True}, timeout=20)
    assert location.status_code == 200, location.text
    directory = requests.get(f"{API}/public/directory/clinics", params={"state": "Kerala", "district": "Kottayam", "latitude": 9.59, "longitude": 76.52, "radius_km": 10}, timeout=20)
    assert directory.status_code == 200, directory.text
    found = next(item for item in directory.json()["items"] if item["clinic_id"] == clinic_id)
    assert found["distance_km"] < 2
    doctor_email = f"directory-doctor-{suffix}@example.com"
    doctor = requests.post(f"{API}/clinic/doctors-x", headers=clinic_headers, json={"name": "Dr Directory QA", "email": doctor_email, "password": "DirectoryDoctor123!", "specialization": "Cardiology", "sub_specialization": "Interventional Cardiology", "qualification": "MBBS, MD", "registration_number": f"NMC-{suffix}", "registration_council": "Kerala State Medical Council", "years_of_experience": 12, "languages": ["English", "Malayalam"], "bio": "Public directory acceptance profile", "consultation_fee": 900, "public_directory_enabled": True, "online_booking_enabled": True}, timeout=20)
    assert doctor.status_code in (200, 201), doctor.text
    doctor_id = doctor.json()["doctor_id"]
    filtered_clinics = requests.get(f"{API}/public/directory/clinics", params={"department": "Dental Care"}, timeout=20)
    assert filtered_clinics.status_code == 200, filtered_clinics.text
    enriched = next(item for item in filtered_clinics.json()["items"] if item["clinic_id"] == clinic_id)
    assert enriched["departments"] == ["Dental Care", "Dermatology"]
    assert enriched["description"].startswith("A multidisciplinary clinic")
    assert enriched["doctor_count"] == 1
    doctors = requests.get(f"{API}/public/directory/doctors", params={"q": "Dr Directory QA", "state": "Kerala", "district": "Kottayam"}, timeout=20)
    assert doctors.status_code == 200, doctors.text
    public_doctor = next(item for item in doctors.json()["items"] if any(p["clinic"]["clinic_id"] == clinic_id for p in item["practices"]))
    assert any(p["clinic"]["clinic_id"] == clinic_id for p in public_doctor["practices"])
    specialties = requests.get(f"{API}/public/directory/specialties", timeout=20)
    assert specialties.status_code == 200 and "Cardiology" in specialties.json()["items"]
    profile = requests.get(f"{API}/public/directory/doctors/{public_doctor['public_profile_id']}", timeout=20)
    assert profile.status_code == 200, profile.text
    assert profile.json()["years_of_experience"] == 12
    assert profile.json()["registration_number"] == f"NMC-{suffix}"
    assert profile.json()["languages"] == ["English", "Malayalam"]
    assert profile.json()["practices"][0]["consultation_fee"] == 900
    hidden_doctor = requests.patch(f"{API}/clinic/doctors-x/{doctor_id}", headers=clinic_headers, json={"public_directory_enabled": False}, timeout=20)
    assert hidden_doctor.status_code == 200, hidden_doctor.text
    assert not any(item["public_profile_id"] == public_doctor["public_profile_id"] for item in requests.get(f"{API}/public/directory/doctors", params={"clinic_id": clinic_id}, timeout=20).json()["items"])
    booking = requests.get(f"{API}/appointments/public/clinic/{profile.json()['practices'][0]['clinic']['slug']}", timeout=20)
    assert booking.status_code == 200 and any(item["doctor_id"] == doctor_id for item in booking.json()["doctors"])
    hidden_clinic = requests.patch(f"{API}/clinic/profile", headers=clinic_headers, json={"public_directory_enabled": False}, timeout=20)
    assert hidden_clinic.status_code == 200
    assert not any(item["clinic_id"] == clinic_id for item in requests.get(f"{API}/public/directory/clinics", timeout=20).json()["items"])
    assert requests.get(f"{API}/appointments/public/clinic/{profile.json()['practices'][0]['clinic']['slug']}", timeout=20).status_code == 200


def test_location_validation_logo_upload_and_hidden_directory_consent():
    headers = auth("clinicadmin1@medigenie.in")
    invalid = requests.patch(f"{API}/clinic/profile", headers=headers, json={"latitude": 91, "longitude": 76}, timeout=20)
    assert invalid.status_code == 422
    hidden = requests.patch(f"{API}/clinic/profile", headers=headers, json={"public_directory_enabled": False}, timeout=20)
    assert hidden.status_code == 200
    one_pixel_png = "data:image/png;base64," + base64.b64encode(base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=")).decode()
    uploaded = requests.post(f"{API}/clinic/profile/logo", headers=headers, json={"data_url": one_pixel_png}, timeout=20)
    assert uploaded.status_code == 200, uploaded.text
    assert uploaded.json()["logo_url"].startswith("/static/clinic_logos/")
    bad_logo = requests.post(f"{API}/clinic/profile/logo", headers=headers, json={"data_url": "data:image/svg+xml;base64,PHN2Zy8+"}, timeout=20)
    assert bad_logo.status_code == 422
