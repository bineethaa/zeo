"""Regression coverage for the 2026-08-13 clinical-integrity QA blockers."""
import os
import uuid

import requests


API = os.environ.get("REACT_APP_BACKEND_URL", "http://localhost:8001").rstrip("/") + "/api"
PASSWORD = os.environ.get("TEST_USER_PASSWORD", "MediGenie@Test2026!")


def _login(email):
    response = requests.post(f"{API}/auth/login", json={"email": email, "password": PASSWORD}, timeout=15)
    assert response.status_code == 200, response.text
    return response.json()["token"]


def _headers(token):
    return {"Authorization": f"Bearer {token}"}


def test_legacy_followups_honours_patient_filter():
    token = _login("doctor1@medigenie.in")
    payload = requests.get(f"{API}/clinic/patients-x", headers=_headers(token), timeout=15).json()
    patients = payload.get("items", []) if isinstance(payload, dict) else payload
    assert len(patients) >= 2
    patient_id = patients[0]["patient_id"]
    response = requests.get(
        f"{API}/followups", params={"patient_id": patient_id}, headers=_headers(token), timeout=15
    )
    assert response.status_code == 200, response.text
    assert all(row["patient_id"] == patient_id for row in response.json())


def test_completed_encounter_cannot_be_reopened():
    token = _login("doctor1@medigenie.in")
    encounters = requests.get(f"{API}/encounters", headers=_headers(token), timeout=15).json()
    completed = next(row for row in encounters if str(row.get("status", "")).lower() == "completed")
    response = requests.post(
        f"{API}/encounters",
        headers=_headers(token),
        json={
            "appointment_id": completed["appointment_id"],
            "patient_id": completed["patient_id"],
            "doctor_id": completed["doctor_id"],
        },
        timeout=15,
    )
    assert response.status_code == 409, response.text


def test_completed_encounter_is_immutable():
    token = _login("doctor1@medigenie.in")
    encounters = requests.get(f"{API}/encounters", headers=_headers(token), timeout=15).json()
    completed = next(row for row in encounters if str(row.get("status", "")).lower() == "completed")
    marker = f"QA-{uuid.uuid4().hex[:8]}"
    response = requests.patch(
        f"{API}/encounters/{completed['encounter_id']}",
        headers=_headers(token), json={"diagnosis": marker}, timeout=15,
    )
    assert response.status_code == 409, response.text


def test_receptionist_cannot_start_clinical_encounter():
    token = _login("receptionist1@medigenie.in")
    response = requests.post(
        f"{API}/encounters",
        headers=_headers(token),
        json={"patient_id": "pat_nonexistent", "doctor_id": "doc_nonexistent"},
        timeout=15,
    )
    assert response.status_code == 403, response.text


def test_encounter_rejects_cross_tenant_patient_and_doctor():
    token_a = _login("doctor1@medigenie.in")
    token_b = _login("doctor2@medigenie.in")
    patients_b = requests.get(f"{API}/clinic/patients-x", headers=_headers(token_b), timeout=15).json()
    patients_b = patients_b.get("items", patients_b) if isinstance(patients_b, dict) else patients_b
    doctors_b = requests.get(f"{API}/clinic/doctors", headers=_headers(token_b), timeout=15).json()
    assert patients_b and doctors_b

    own_doctors = requests.get(f"{API}/clinic/doctors", headers=_headers(token_a), timeout=15).json()
    own_patients = requests.get(f"{API}/clinic/patients-x", headers=_headers(token_a), timeout=15).json()
    own_patients = own_patients.get("items", own_patients) if isinstance(own_patients, dict) else own_patients
    assert own_doctors and own_patients

    cross_patient = requests.post(f"{API}/encounters", headers=_headers(token_a), json={
        "patient_id": patients_b[0]["patient_id"], "doctor_id": own_doctors[0]["doctor_id"],
    }, timeout=15)
    assert cross_patient.status_code == 404, cross_patient.text

    cross_doctor = requests.post(f"{API}/encounters", headers=_headers(token_a), json={
        "patient_id": own_patients[0]["patient_id"], "doctor_id": doctors_b[0]["doctor_id"],
    }, timeout=15)
    assert cross_doctor.status_code == 404, cross_doctor.text
