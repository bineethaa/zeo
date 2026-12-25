import os
import uuid

import pytest
import requests
from pymongo import MongoClient


API = os.getenv("REACT_APP_BACKEND_URL", "http://localhost:8001").rstrip("/") + "/api"
PASSWORD = os.getenv("TEST_USER_PASSWORD", "MediGenie@Test2026!")
MARK = f"TagQA-{uuid.uuid4().hex[:10]}"


def _login(email):
    response = requests.post(f"{API}/auth/login", json={"email": email, "password": PASSWORD}, timeout=15)
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['token']}"}


@pytest.fixture(scope="module")
def context():
    client = MongoClient(os.environ["MONGO_URL"])
    database = client[os.environ["DB_NAME"]]
    admin_a = database.users.find_one({"email": "clinicadmin1@medigenie.in"})
    admin_b = database.users.find_one({"email": "clinicadmin2@medigenie.in"})
    seed_patient = database.patients.find_one({"clinic_id": admin_a["clinic_id"], "deleted_at": None})
    assert admin_a and admin_b and seed_patient
    patient = {
        "patient_id": f"pat_{MARK}", "global_patient_id": f"gpat_{MARK}",
        "clinic_id": admin_a["clinic_id"], "organization_id": seed_patient.get("organization_id"),
        "name": MARK, "phone": f"9{uuid.uuid4().int % 10**9:09d}", "status": "Active",
        "deleted_at": None, "created_at": seed_patient.get("created_at"),
    }
    database.patients.insert_one(patient.copy())
    yield database, _login("clinicadmin1@medigenie.in"), _login("clinicadmin2@medigenie.in"), _login("patient1@medigenie.in"), patient
    database.patient_tags.delete_many({"display_name": {"$regex": f"^{MARK}"}})
    database.patient_tag_assignments.delete_many({"patient_id": patient["patient_id"]})
    database.patients.delete_one({"patient_id": patient["patient_id"]})
    client.close()


def test_catalog_is_reusable_and_case_normalized(context):
    _, headers, _, _, _ = context
    first = requests.post(f"{API}/clinic/patients-x/tags", headers=headers, json={"name": f"{MARK} Priority", "color": "#123ABC"}, timeout=15)
    assert first.status_code == 201, first.text
    duplicate = requests.post(f"{API}/clinic/patients-x/tags", headers=headers, json={"name": f"  {MARK.lower()}   priority  ", "color": "#123ABC"}, timeout=15)
    assert duplicate.status_code == 201 and duplicate.json()["tag_id"] == first.json()["tag_id"]


def test_assignment_filter_and_patient_portal_redaction(context):
    _, headers, _, patient_headers, patient = context
    tag = requests.get(f"{API}/clinic/patients-x/tags", headers=headers, params={"q": MARK}, timeout=15).json()[0]
    assigned = requests.put(
        f"{API}/clinic/patients-x/tag-assignments/{patient['patient_id']}", headers=headers,
        json={"tag_ids": [tag["tag_id"]], "source": "encounter"}, timeout=15,
    )
    assert assigned.status_code == 200, assigned.text
    filtered = requests.get(f"{API}/clinic/patients-x", headers=headers, params={"tag_ids": tag["tag_id"]}, timeout=15)
    assert filtered.status_code == 200 and [row["patient_id"] for row in filtered.json()] == [patient["patient_id"]]
    patient_view = requests.get(f"{API}/clinic/patients-x/me", headers=patient_headers, timeout=15)
    assert patient_view.status_code == 200
    assert "tag_ids" not in patient_view.json() and "tags" not in patient_view.json()


def test_other_organization_cannot_see_or_assign_tag(context):
    database, headers, other_headers, _, _ = context
    tag = requests.get(f"{API}/clinic/patients-x/tags", headers=headers, params={"q": MARK}, timeout=15).json()[0]
    other_catalog = requests.get(f"{API}/clinic/patients-x/tags", headers=other_headers, params={"q": MARK}, timeout=15)
    assert other_catalog.status_code == 200 and other_catalog.json() == []
    other_user = database.users.find_one({"email": "clinicadmin2@medigenie.in"})
    other_patient = database.patients.find_one({"clinic_id": other_user["clinic_id"], "deleted_at": None})
    rejected = requests.put(
        f"{API}/clinic/patients-x/tag-assignments/{other_patient['patient_id']}", headers=other_headers,
        json={"tag_ids": [tag["tag_id"]], "source": "patient_edit"}, timeout=15,
    )
    assert rejected.status_code == 422


def test_direct_profile_patch_cannot_bypass_tag_validation(context):
    database, headers, _, _, patient = context
    response = requests.patch(
        f"{API}/clinic/patients-x/{patient['patient_id']}", headers=headers,
        json={"tag_ids": ["ptag_foreign"], "organization_id": "foreign"}, timeout=15,
    )
    assert response.status_code == 200
    stored = database.patients.find_one({"patient_id": patient["patient_id"]})
    assert "ptag_foreign" not in stored.get("tag_ids", []) and stored.get("organization_id") != "foreign"


def test_super_admin_can_filter_globally_with_clinic_provenance(context):
    _, headers, _, _, patient = context
    super_headers = _login("superadmin1@medigenie.in")
    tag = requests.get(f"{API}/clinic/patients-x/tags", headers=headers, params={"q": MARK}, timeout=15).json()[0]
    catalog = requests.get(f"{API}/admin/patients/tags/catalog", headers=super_headers, timeout=15)
    assert catalog.status_code == 200
    catalog_tag = next(row for row in catalog.json() if row["tag_id"] == tag["tag_id"])
    assert catalog_tag["organization_name"] != "Unknown organization"
    filtered = requests.get(f"{API}/admin/patients", headers=super_headers, params={"tag_ids": tag["tag_id"]}, timeout=15)
    assert filtered.status_code == 200
    assert any(row["patient_id"] == patient["patient_id"] and row["clinic_name"] for row in filtered.json())


def test_doctor_can_tag_from_encounter_but_not_bypass_patient_edit(context):
    _, _, _, _, patient = context
    doctor_headers = _login("doctor1@medigenie.in")
    encounter_assignment = requests.put(
        f"{API}/clinic/patients-x/tag-assignments/{patient['patient_id']}",
        headers=doctor_headers, json={"tag_ids": [], "source": "encounter"}, timeout=15,
    )
    assert encounter_assignment.status_code == 200, encounter_assignment.text
    profile_assignment = requests.put(
        f"{API}/clinic/patients-x/tag-assignments/{patient['patient_id']}",
        headers=doctor_headers, json={"tag_ids": [], "source": "patient_edit"}, timeout=15,
    )
    assert profile_assignment.status_code == 403
