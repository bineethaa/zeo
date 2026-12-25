"""Patient 360 follow-up totals must use one actionable-care scope."""
import os

import requests


API = os.environ.get("REACT_APP_BACKEND_URL", "http://localhost:8001").rstrip("/") + "/api"
PASSWORD = os.environ.get("TEST_USER_PASSWORD", "MediGenie@Test2026!")


def _login(email):
    response = requests.post(
        f"{API}/auth/login",
        json={"email": email, "password": PASSWORD},
        timeout=15,
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['token']}"}


def _patients(headers):
    response = requests.get(f"{API}/clinic/patients-x", headers=headers, timeout=15)
    assert response.status_code == 200, response.text
    body = response.json()
    return body.get("items", body) if isinstance(body, dict) else body


def test_patient360_cards_share_the_same_pending_followup_total():
    headers = _login("doctor1@medigenie.in")
    patients = _patients(headers)
    assert patients

    # Prefer a patient with enough QA history to prove the summary preview's
    # ten-record limit is not accidentally presented as the total.
    inspected = []
    for patient in patients[:20]:
        patient_id = patient["patient_id"]
        record_response = requests.get(
            f"{API}/clinic/patients-x/{patient_id}", headers=headers, timeout=15
        )
        summary_response = requests.get(
            f"{API}/clinic/patients-x/{patient_id}/clinical-summary",
            headers=headers,
            timeout=15,
        )
        assert record_response.status_code == 200, record_response.text
        assert summary_response.status_code == 200, summary_response.text
        record, summary = record_response.json(), summary_response.json()
        inspected.append((record, summary))
        if summary["pending_followups_count"] > 10:
            break

    record, summary = inspected[-1]
    assert record["stats"]["pending_followups"] == summary["pending_followups_count"]
    assert summary["pending_followups_count"] >= len(summary["pending_followups"])
    assert len(summary["pending_followups"]) <= 10


def test_patient360_pending_followup_total_is_consistent_for_reception():
    headers = _login("receptionist1@medigenie.in")
    patients = _patients(headers)
    assert patients
    patient_id = patients[0]["patient_id"]

    record = requests.get(
        f"{API}/clinic/patients-x/{patient_id}", headers=headers, timeout=15
    )
    summary = requests.get(
        f"{API}/clinic/patients-x/{patient_id}/clinical-summary",
        headers=headers,
        timeout=15,
    )
    assert record.status_code == 200, record.text
    assert summary.status_code == 200, summary.text
    assert record.json()["stats"]["pending_followups"] == summary.json()["pending_followups_count"]


def test_patient360_pending_followup_total_is_consistent_in_patient_portal():
    headers = _login("patient1@medigenie.in")
    record = requests.get(
        f"{API}/clinic/patients-x/me", headers=headers, timeout=15
    )
    summary = requests.get(
        f"{API}/clinic/patients-x/me/clinical-summary", headers=headers, timeout=15
    )
    assert record.status_code == 200, record.text
    assert summary.status_code == 200, summary.text
    assert record.json()["stats"]["pending_followups"] == summary.json()["pending_followups_count"]
