"""Deterministic Phase 5 encounter, audit, chain, and role acceptance gate."""
import os
import uuid
from datetime import datetime, timedelta, timezone

import requests
from pymongo import MongoClient


API = os.environ.get("REACT_APP_BACKEND_URL", "http://localhost:8001").rstrip("/") + "/api"
PASSWORD = os.environ.get("TEST_USER_PASSWORD", "MediGenie@Test2026!")


def login(email):
    response = requests.post(f"{API}/auth/login", json={"email": email, "password": PASSWORD}, timeout=15)
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['token']}"}


def test_phase5_full_role_tenant_audit_and_chain_acceptance():
    headers = {role: login(email) for role, email in {
        "admin": "clinicadmin1@medigenie.in",
        "other_admin": "clinicadmin2@medigenie.in",
        "doctor": "doctor1@medigenie.in",
        "reception": "receptionist1@medigenie.in",
        "patient": "patient1@medigenie.in",
    }.items()}
    client = MongoClient(os.environ.get("MONGO_URL", "mongodb://localhost:27017"))
    db = client[os.environ.get("DB_NAME", "medigenie")]
    suffix = uuid.uuid4().hex[:10]
    tag = {"qa_phase5": suffix}
    try:
        users = {row["role"]: row for row in db.users.find({"email": {"$in": [
            "clinicadmin1@medigenie.in", "clinicadmin2@medigenie.in", "doctor1@medigenie.in",
            "receptionist1@medigenie.in", "patient1@medigenie.in"]}})}
        admin_user = db.users.find_one({"email": "clinicadmin1@medigenie.in"})
        other_admin_user = db.users.find_one({"email": "clinicadmin2@medigenie.in"})
        doctor_user = db.users.find_one({"email": "doctor1@medigenie.in"})
        patient_user = db.users.find_one({"email": "patient1@medigenie.in"})
        clinic = db.clinics.find_one({"clinic_id": admin_user["clinic_id"]})
        other_clinic = db.clinics.find_one({"clinic_id": other_admin_user["clinic_id"]})
        doctor = db.doctors.find_one({"user_id": doctor_user["user_id"], "clinic_id": clinic["clinic_id"]})
        patient = db.patients.find_one({"user_id": patient_user["user_id"]})
        assert doctor and patient and patient["clinic_id"] == clinic["clinic_id"]

        branch_id = f"clinic_p5_{suffix}"
        chain_id = f"chain_p5_{suffix}"
        appointment_id = f"appt_p5_{suffix}"
        branch_patient_id = f"pat_p5_{suffix}"
        db.clinics.insert_one({"clinic_id": branch_id, "branch_id": branch_id,
            "organization_id": clinic["organization_id"], "name": "Phase 5 Branch B",
            "slug": f"phase5-{suffix}", "timezone": clinic.get("timezone", "Asia/Kolkata"),
            "status": "active", "deleted_at": None, **tag})
        db.patients.insert_one({**{k: v for k, v in patient.items() if k != "_id"},
            "patient_id": branch_patient_id, "clinic_id": branch_id, "branch_id": branch_id,
            "organization_id": clinic["organization_id"], "user_id": None, **tag})
        db.treatment_chains.insert_one({"chain_id": chain_id, "clinic_id": clinic["clinic_id"],
            "branch_id": clinic["clinic_id"], "organization_id": clinic["organization_id"],
            "global_patient_id": patient.get("global_patient_id"), "patient_id": patient["patient_id"],
            "primary_doctor_id": doctor["doctor_id"], "title": "Phase 5 recovery",
            "status": "Active", "start_date": datetime.now(timezone.utc), **tag})
        db.appointments.insert_one({"appointment_id": appointment_id, "clinic_id": clinic["clinic_id"],
            "patient_id": patient["patient_id"], "doctor_id": doctor["doctor_id"],
            "status": "Checked In", "treatment_chain_id": chain_id,
            "appointment_datetime": datetime.now(timezone.utc), **tag})

        base = {"appointment_id": appointment_id, "patient_id": patient["patient_id"],
                "doctor_id": doctor["doctor_id"], "chief_complaint": "Phase 5 acceptance"}
        required = requests.post(f"{API}/encounters", headers=headers["doctor"], json=base, timeout=15)
        assert required.status_code == 409, required.text
        assert required.json()["detail"]["suggested_chain_id"] == chain_id
        started = requests.post(f"{API}/encounters", headers=headers["doctor"],
            json={**base, "chain_decision": "continue", "treatment_chain_id": chain_id}, timeout=15)
        assert started.status_code == 200, started.text
        encounter_id = started.json()["encounter_id"]
        db.encounters.update_one({"encounter_id": encounter_id}, {"$set": {"internal_notes": "staff only", **tag}})

        resumed = requests.post(f"{API}/encounters", headers=headers["doctor"], json=base, timeout=15)
        assert resumed.status_code == 200 and resumed.json()["encounter_id"] == encounter_id
        doctor_update = requests.patch(f"{API}/encounters/{encounter_id}", headers=headers["doctor"],
            json={"clinical_notes": "Progress documented", "diagnosis": "QA diagnosis"}, timeout=15)
        assert doctor_update.status_code == 200, doctor_update.text
        admin_update = requests.patch(f"{API}/encounters/{encounter_id}", headers=headers["admin"],
            json={"doctor_comments": "Authorized admin update"}, timeout=15)
        assert admin_update.status_code == 200, admin_update.text
        assert requests.get(f"{API}/encounters/{encounter_id}", headers=headers["reception"], timeout=15).status_code == 200
        assert requests.patch(f"{API}/encounters/{encounter_id}", headers=headers["reception"],
            json={"clinical_notes": "forbidden"}, timeout=15).status_code == 403

        rx = requests.post(f"{API}/prescriptions", headers=headers["doctor"], json={
            "encounter_id": encounter_id, "items": [{"medicine_name": "QA medicine",
            "frequency": "daily", "duration": "3 days", "instructions": "after food"}],
            "notes": "QA"}, timeout=15)
        assert rx.status_code == 200, rx.text
        assignment = db.doctor_services.find_one({"clinic_id": clinic["clinic_id"], "doctor_id": doctor["doctor_id"]})
        assert assignment, "Doctor fixture needs an assigned service"
        selected_slot = None
        for offset in range(7, 38):
            available = requests.get(f"{API}/appointments/slots", params={
                "clinic_id": clinic["clinic_id"], "doctor_id": doctor["doctor_id"],
                "service_id": assignment["service_id"],
                "date": (datetime.now(timezone.utc).date() + timedelta(days=offset)).isoformat()}, timeout=15)
            assert available.status_code == 200, available.text
            if available.json().get("slots"):
                selected_slot = available.json()["slots"][0]["start"]
                break
        assert selected_slot, "No authoritative follow-up slot available"
        followup = requests.post(f"{API}/followups", headers=headers["doctor"], json={
            "patient_id": patient["patient_id"], "doctor_id": doctor["doctor_id"],
            "service_id": assignment["service_id"], "appointment_datetime": selected_slot,
            "patient_confirmed": True,
            "reason": "Review", "previous_encounter_id": encounter_id,
            "treatment_chain_id": chain_id}, timeout=15)
        assert followup.status_code == 200, followup.text
        booked = db.appointments.find_one({"appointment_id": followup.json()["appointment_id"]})
        assert booked["status"] == "Scheduled" and booked["treatment_chain_id"] == chain_id
        db.appointments.update_one({"appointment_id": booked["appointment_id"]}, {"$set": tag})
        db.followups.update_one({"followup_id": followup.json()["followup_id"]}, {"$set": tag})
        closed = requests.patch(f"{API}/encounters/{encounter_id}", headers=headers["doctor"],
            json={"status": "Completed"}, timeout=15)
        assert closed.status_code == 200, closed.text
        before = db.encounters.find_one({"encounter_id": encounter_id})
        assert requests.patch(f"{API}/encounters/{encounter_id}", headers=headers["doctor"],
            json={"clinical_notes": "rewrite"}, timeout=15).status_code == 409
        assert requests.post(f"{API}/prescriptions", headers=headers["doctor"], json={
            "encounter_id": encounter_id, "items": [{"medicine_name": "late"}]}, timeout=15).status_code == 409
        assert requests.post(f"{API}/body-charts", headers=headers["doctor"], json={
            "encounter_id": encounter_id, "chart_name": "late"}, timeout=15).status_code == 409
        amended = requests.post(f"{API}/encounters/{encounter_id}/amendments", headers=headers["admin"],
            json={"reason": "Clarification", "note": "Signed append-only clarification"}, timeout=15)
        assert amended.status_code == 200, amended.text
        after = db.encounters.find_one({"encounter_id": encounter_id})
        for field in ("clinical_notes", "diagnosis", "closed_at", "closed_by"):
            assert after[field] == before[field]
        assert len(after.get("amendments", [])) == len(before.get("amendments", [])) + 1

        branch_encounter_id = f"enc_p5_branch_{suffix}"
        branch_date = datetime.now(timezone.utc) + timedelta(minutes=5)
        db.encounters.insert_one({"encounter_id": branch_encounter_id, "clinic_id": branch_id,
            "branch_id": branch_id, "organization_id": clinic["organization_id"],
            "patient_id": branch_patient_id, "doctor_id": doctor["doctor_id"],
            "treatment_chain_id": chain_id, "encounter_datetime": branch_date,
            "status": "Completed", "chief_complaint": "Branch review", "internal_notes": "branch private", **tag})
        for role in ("doctor", "admin"):
            cross = requests.get(f"{API}/encounters/{branch_encounter_id}", headers=headers[role], timeout=15)
            assert cross.status_code == 200, (role, cross.text)
        assert requests.get(f"{API}/encounters/{branch_encounter_id}", headers=headers["reception"], timeout=15).status_code == 403
        assert requests.get(f"{API}/encounters/{encounter_id}", headers=headers["other_admin"], timeout=15).status_code == 403
        assert db.audit_logs.count_documents({"entity_type": "encounter", "entity_id": branch_encounter_id,
            "action": "encounter_cross_branch_view"}) == 2

        detail = requests.get(f"{API}/encounters/{encounter_id}", headers=headers["admin"], timeout=15).json()
        timeline = detail["chain"]["encounters"]
        assert [row["encounter_datetime"] for row in timeline] == sorted(row["encounter_datetime"] for row in timeline)
        assert {row["branch_name"] for row in timeline} >= {clinic["name"], "Phase 5 Branch B"}
        actions = {row["action"] for row in detail["activity"]}
        assert {"encounter_start", "encounter_resume", "encounter_update", "prescription_create",
                "followup_create", "encounter_close", "encounter_amend"} <= actions
        for row in detail["activity"]:
            assert row.get("actor_user_id") and row.get("actor_name") and row.get("created_at") and row.get("branch_name")
            assert "clinical_notes" not in str(row.get("metadata", {})) or "Progress documented" not in str(row["metadata"])

        patient_detail = requests.get(f"{API}/encounters/{encounter_id}", headers=headers["patient"], timeout=15)
        assert patient_detail.status_code == 200, patient_detail.text
        patient_body = patient_detail.json()
        assert "internal_notes" not in patient_body["encounter"] and patient_body["activity"] == []
        assert requests.patch(f"{API}/encounters/{encounter_id}", headers=headers["patient"],
            json={"clinical_notes": "forbidden"}, timeout=15).status_code == 403
        own_charts = requests.get(f"{API}/encounters/{encounter_id}/body-charts", headers=headers["patient"], timeout=15)
        # Body charts are internal clinical records, including for their patient.
        assert own_charts.status_code == 403
        foreign_chart = requests.get(f"{API}/encounters/{branch_encounter_id}/body-charts",
            headers=headers["other_admin"], timeout=15)
        assert foreign_chart.status_code == 403
    finally:
        for collection in ("appointments", "followups", "prescriptions", "audit_logs", "encounters",
                           "treatment_chains", "patients", "clinics"):
            getattr(db, collection).delete_many({"qa_phase5": suffix})
        db.audit_logs.delete_many({"entity_id": {"$regex": suffix}})
        client.close()
