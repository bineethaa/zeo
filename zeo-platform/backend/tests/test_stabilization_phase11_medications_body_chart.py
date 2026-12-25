import os
import uuid
from datetime import datetime, timezone

import pytest
import requests
from pymongo import MongoClient


API = os.getenv("REACT_APP_BACKEND_URL", "http://localhost:8001").rstrip("/") + "/api"
PASSWORD = os.getenv("TEST_USER_PASSWORD", "MediGenie@Test2026!")
MARK = f"P11QA-{uuid.uuid4().hex}"


def _login(email):
    response = requests.post(f"{API}/auth/login", json={"email": email, "password": PASSWORD}, timeout=15)
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['token']}"}


@pytest.fixture(scope="module")
def context():
    client = MongoClient(os.environ["MONGO_URL"])
    database = client[os.environ["DB_NAME"]]
    doctor_headers = _login("doctor1@medigenie.in")
    other_headers = _login("doctor2@medigenie.in")
    doctor_user = database.users.find_one({"email": "doctor1@medigenie.in"})
    doctor = database.doctors.find_one({"user_id": doctor_user["user_id"]})
    patient = database.patients.find_one({"clinic_id": doctor_user["clinic_id"]})
    assert doctor and patient
    encounter_id = f"enc-{MARK}"
    database.encounters.insert_one({
        "encounter_id": encounter_id, "clinic_id": doctor_user["clinic_id"],
        "patient_id": patient["patient_id"], "doctor_id": doctor["doctor_id"],
        "status": "In Progress", "created_at": datetime.now(timezone.utc).isoformat(),
    })
    yield database, doctor_headers, other_headers, doctor_user, doctor, patient, encounter_id
    database.prescriptions.delete_many({"encounter_id": encounter_id})
    database.body_charts.delete_many({"encounter_id": encounter_id})
    database.medication_catalog.delete_many({"name": {"$regex": MARK}})
    database.audit_logs.delete_many({"entity_id": encounter_id})
    database.encounters.delete_one({"encounter_id": encounter_id})
    client.close()


def test_clinic_catalog_alias_search_and_tenant_isolation(context):
    _, doctor_headers, other_headers, _, _, _, _ = context
    name = f"Amoxicillin {MARK}"
    created = requests.post(f"{API}/medications", headers=doctor_headers, json={
        "name": name, "aliases": [f"Amox {MARK}"], "default_strength": "500 mg",
        "default_dosage": "1 capsule", "default_frequency": "Three times daily",
    }, timeout=15)
    assert created.status_code == 200, created.text
    assert created.json()["inventory_product_id"] is None
    found = requests.get(f"{API}/medications", headers=doctor_headers, params={"q": f"Amox {MARK}"}, timeout=15)
    assert found.status_code == 200 and any(row["name"] == name for row in found.json())
    other = requests.get(f"{API}/medications", headers=other_headers, params={"q": MARK}, timeout=15)
    assert other.status_code == 200 and all(row["name"] != name for row in other.json())

    patient_headers = _login("patient1@medigenie.in")
    denied = requests.get(f"{API}/medications", headers=patient_headers, params={"q": MARK}, timeout=15)
    assert denied.status_code == 403


def test_saved_prescription_confirms_and_learns_autocomplete(context):
    database, doctor_headers, _, user, _, _, encounter_id = context
    medicine = f"Confirmed Medicine {MARK}"
    response = requests.post(f"{API}/prescriptions", headers=doctor_headers, json={
        "encounter_id": encounter_id,
        "items": [{"medicine_name": medicine, "strength": "10 mg", "dosage": "1 tablet",
                   "frequency": "Once daily", "duration": "7 days", "instructions": "After food"}],
    }, timeout=15)
    assert response.status_code == 200, response.text
    catalog = database.medication_catalog.find_one({"clinic_id": user["clinic_id"], "name": medicine})
    assert catalog and catalog["source"] == "confirmed_prescription" and catalog["usage_count"] == 1
    result = requests.get(f"{API}/medications", headers=doctor_headers, params={"q": "Confirmed Medicine"}, timeout=15)
    assert result.status_code == 200
    learned = next(row for row in result.json() if row["name"] == medicine)
    assert learned["default_strength"] == "10 mg" and learned["default_instructions"] == "After food"


def test_body_chart_v2_normalizes_coordinates_gender_and_views(context):
    _, doctor_headers, _, _, _, _, encounter_id = context
    response = requests.post(f"{API}/body-charts", headers=doctor_headers, json={
        "encounter_id": encounter_id, "chart_name": MARK, "figure_gender": "female",
        "pain_score": 7, "overall_severity": "Moderate",
        "regions": [
            {"region_id": "front-mark", "x": 125, "y": -2, "side": "front", "notes": "front"},
            {"id": "back-mark", "x": 25, "y": 75, "side": "posterior", "notes": "back"},
        ],
    }, timeout=15)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["schema_version"] == 2 and body["figure_gender"] == "female"
    assert body["regions"][0]["side"] == "anterior"
    assert body["regions"][0]["x"] == 100 and body["regions"][0]["y"] == 0
    assert {row["side"] for row in body["regions"]} == {"anterior", "posterior"}


def test_legacy_body_chart_is_returned_in_v2_compatible_shape(context):
    database, doctor_headers, _, user, doctor, patient, encounter_id = context
    legacy_id = f"legacy-{MARK}"
    database.body_charts.insert_one({
        "chart_id": legacy_id, "clinic_id": user["clinic_id"], "patient_id": patient["patient_id"],
        "encounter_id": encounter_id, "doctor_id": doctor["doctor_id"], "chart_name": "Legacy",
        "regions": [{"region_id": "old", "x": 11, "y": 22, "side": "back"}],
        "created_at": datetime.now(timezone.utc).isoformat(), "updated_at": datetime.now(timezone.utc).isoformat(),
    })
    response = requests.get(f"{API}/encounters/{encounter_id}/body-charts", headers=doctor_headers, timeout=15)
    assert response.status_code == 200, response.text
    legacy = next(row for row in response.json() if row["chart_id"] == legacy_id)
    assert legacy["schema_version"] == 2 and legacy["figure_gender"] == "unspecified"
    assert legacy["regions"][0]["id"] == "old" and legacy["regions"][0]["side"] == "posterior"

    history = requests.get(
        f"{API}/patients/{patient['patient_id']}/body-charts", headers=doctor_headers, timeout=15
    )
    assert history.status_code == 200, history.text
    attributed = next(row for row in history.json() if row["chart_id"] == legacy_id)
    assert attributed["doctor_name"] == doctor["name"]


def test_body_chart_validation_rejects_invalid_figure_and_pain(context):
    _, doctor_headers, _, _, _, _, encounter_id = context
    invalid_gender = requests.post(f"{API}/body-charts", headers=doctor_headers, json={
        "encounter_id": encounter_id, "figure_gender": "unknown", "regions": [],
    }, timeout=15)
    assert invalid_gender.status_code == 422
    invalid_pain = requests.post(f"{API}/body-charts", headers=doctor_headers, json={
        "encounter_id": encounter_id, "figure_gender": "male", "pain_score": 99, "regions": [],
    }, timeout=15)
    assert invalid_pain.status_code == 422
