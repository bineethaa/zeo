"""Independent Stabilization Phase 7 acceptance tests.

These tests create isolated users and remove every fixture so they can be
repeated against the local acceptance database without changing seed data.
"""
from datetime import datetime, timedelta, timezone
import base64
import os
from pathlib import Path
import sys
import uuid

import requests
from pymongo import MongoClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from field_encryption import decrypt_field


API = os.environ.get("REACT_APP_BACKEND_URL", "http://localhost:8001").rstrip("/") + "/api"
PASSWORD = os.environ.get("TEST_USER_PASSWORD", "MediGenie@Test2026!")


def _db():
    client = MongoClient(os.environ.get("MONGO_URL", "mongodb://localhost:27017"))
    return client, client[os.environ.get("DB_NAME", "medigenie")]


def _login(email, password=PASSWORD):
    response = requests.post(f"{API}/auth/login", json={"email": email, "password": password}, timeout=15)
    assert response.status_code == 200, response.text
    return response.json(), {"Authorization": f"Bearer {response.json()['token']}"}


def _fixture_user(db, *, role="receptionist", clinic_id=None, must_change=False):
    source = db.users.find_one({"email": "clinicadmin1@medigenie.in"})
    suffix = uuid.uuid4().hex[:12]
    user_id = f"user_p7qa_{suffix}"
    email = f"phase7-{suffix}@medigenie.in"
    db.users.insert_one({
        "user_id": user_id, "name": f"Phase 7 QA {suffix}", "email": email,
        "role": role, "clinic_id": clinic_id, "status": "active",
        "password_hash": source["password_hash"], "must_change_password": must_change,
        "token_version": 0, "created_at": datetime.now(timezone.utc),
    })
    return user_id, email


def _cleanup(db, user_id, emails=()):
    db.users.delete_many({"user_id": user_id})
    db.user_clinic_memberships.delete_many({"user_id": user_id})
    db.user_roles.delete_many({"user_id": user_id})
    db.user_sessions.delete_many({"user_id": user_id})
    db.staff_private_profiles.delete_many({"user_id": user_id})
    db.staff_documents.delete_many({"user_id": user_id})
    db.email_change_otps.delete_many({"user_id": user_id})
    db.email_change_claims.delete_many({"user_id": user_id})
    db.account_security_attempts.delete_many({"user_id": user_id})
    db.outbound_messages.delete_many({"to": {"$in": list(emails)}})
    db.audit_logs.delete_many({"$or": [{"actor_user_id": user_id}, {"entity_id": user_id}]})
    db.appointments.delete_many({"appointment_id": {"$regex": "^appt_p7qa_"}, "patient_id": user_id})
    db.patients.delete_many({"user_id": user_id})


def test_universal_profile_for_all_roles_and_forbidden_self_escalation():
    for email in ("clinicadmin1@medigenie.in", "doctor1@medigenie.in", "receptionist1@medigenie.in", "patient1@medigenie.in"):
        _, headers = _login(email)
        before = requests.get(f"{API}/profile", headers=headers, timeout=15)
        assert before.status_code == 200, before.text
        data = before.json()
        assert "password_hash" not in data and "token_version" not in data
        changed = requests.patch(f"{API}/profile", headers=headers, json={
            "name": data["name"], "phone": data.get("phone"), "picture": data.get("picture"),
            "role": "super_admin", "clinic_id": "foreign",
        }, timeout=15)
        assert changed.status_code == 422, changed.text


def test_staff_lifecycle_preserves_history_and_is_branch_and_org_scoped():
    client, db = _db()
    admin = db.users.find_one({"email": "clinicadmin1@medigenie.in"})
    clinic_id = admin["clinic_id"]
    user_id, email = _fixture_user(db, clinic_id=clinic_id)
    membership_id = f"mem_p7qa_{uuid.uuid4().hex[:10]}"
    appointment_id = f"appt_p7qa_{uuid.uuid4().hex[:10]}"
    db.user_clinic_memberships.insert_one({"membership_id": membership_id, "user_id": user_id,
        "clinic_id": clinic_id, "branch_id": clinic_id, "legacy_role_slug": "receptionist",
        "status": "active", "is_primary": True})
    db.appointments.insert_one({"appointment_id": appointment_id, "clinic_id": clinic_id,
        "patient_id": user_id, "created_by": user_id, "status": "Completed"})
    try:
        _, admin_headers = _login("clinicadmin1@medigenie.in")
        rows = requests.get(f"{API}/clinic/staff", headers=admin_headers, timeout=15)
        row = next(item for item in rows.json() if item["user_id"] == user_id)
        assert row["branch_status"] == "active"
        archived = requests.post(f"{API}/clinic/staff/{user_id}/archive", headers=admin_headers, timeout=15)
        assert archived.status_code == 200, archived.text
        assert db.user_clinic_memberships.find_one({"membership_id": membership_id})["status"] == "archived"
        assert db.appointments.count_documents({"appointment_id": appointment_id}) == 1
        denied_login = requests.post(f"{API}/auth/login", json={"email": email, "password": PASSWORD}, timeout=15)
        assert denied_login.status_code == 403
        restored = requests.post(f"{API}/clinic/staff/{user_id}/restore", headers=admin_headers, timeout=15)
        assert restored.status_code == 200, restored.text
        assert db.user_clinic_memberships.find_one({"membership_id": membership_id})["status"] == "active"
        _, other_headers = _login("clinicadmin2@medigenie.in")
        cross_org = requests.put(f"{API}/clinic/staff/{user_id}/branches", headers=other_headers,
                                 json={"branch_ids": ["clinic_2"]}, timeout=15)
        assert cross_org.status_code in (404, 422), cross_org.text
    finally:
        _cleanup(db, user_id, [email])
        db.appointments.delete_many({"appointment_id": appointment_id})
        client.close()


def test_finance_is_encrypted_masked_permissioned_and_audited_and_documents_are_protected():
    client, db = _db()
    admin = db.users.find_one({"email": "clinicadmin1@medigenie.in"})
    clinic_id = admin["clinic_id"]
    user_id, email = _fixture_user(db, clinic_id=clinic_id)
    db.user_clinic_memberships.insert_one({"membership_id": f"mem_p7qa_{uuid.uuid4().hex[:10]}",
        "user_id": user_id, "clinic_id": clinic_id, "branch_id": clinic_id,
        "legacy_role_slug": "receptionist", "status": "active"})
    try:
        _, headers = _login("clinicadmin1@medigenie.in")
        saved = requests.patch(f"{API}/clinic/staff/{user_id}", headers=headers, json={
            "country": "India", "account_holder_name": "QA Account", "account_number": "1234567890",
            "bank_name": "QA Bank", "bank_branch": "Kochi", "ifsc": "QABK0001234",
            "pan_tax_id": "ABCDE1234F", "salary": "75000",
        }, timeout=15)
        assert saved.status_code == 200, saved.text
        private = db.staff_private_profiles.find_one({"user_id": user_id, "clinic_id": clinic_id})
        for key in ("account_holder_name", "account_number", "bank_name", "bank_branch", "ifsc", "pan_tax_id", "salary"):
            assert private[key].startswith("mgenc:") and "1234567890" not in private[key]
        detail = requests.get(f"{API}/clinic/staff/{user_id}", headers=headers, timeout=15).json()
        assert detail["financial"]["account_number_masked"].endswith("7890")
        assert "account_number" not in detail["financial"]
        revealed = requests.get(f"{API}/clinic/staff/{user_id}/financial", headers=headers, timeout=15)
        assert revealed.status_code == 200 and revealed.json()["account_number"] == "1234567890"
        assert db.audit_logs.count_documents({"action": "staff_financial_reveal", "entity_id": user_id}) >= 1

        pdf = base64.b64encode(b"%PDF-1.4\n%%EOF\n").decode()
        uploaded = requests.post(f"{API}/clinic/staff/{user_id}/documents", headers=headers,
            json={"filename": "employment.pdf", "mime_type": "application/pdf", "base64_data": pdf}, timeout=15)
        assert uploaded.status_code == 200, uploaded.text
        document_id = uploaded.json()["document_id"]
        stored = db.staff_documents.find_one({"document_id": document_id})
        assert stored and "file_path" in stored
        listed = requests.get(f"{API}/clinic/staff/{user_id}/documents", headers=headers, timeout=15)
        assert listed.status_code == 200 and "file_path" not in listed.text
        downloaded = requests.get(f"{API}/clinic/staff/{user_id}/documents/{document_id}", headers=headers, timeout=15)
        assert downloaded.status_code == 200 and downloaded.content.startswith(b"%PDF-")
        deleted = requests.delete(f"{API}/clinic/staff/{user_id}/documents/{document_id}", headers=headers, timeout=15)
        assert deleted.status_code == 200
        assert db.staff_documents.find_one({"document_id": document_id})["deleted_at"] is not None
    finally:
        _cleanup(db, user_id, [email])
        client.close()


def test_email_otp_expiry_replay_success_and_session_invalidation():
    client, db = _db()
    user_id, old_email = _fixture_user(db, role="patient", clinic_id=None)
    new_email = f"changed-{uuid.uuid4().hex[:12]}@medigenie.in"
    db.patients.insert_one({"patient_id": f"patient_p7qa_{uuid.uuid4().hex[:10]}", "user_id": user_id,
                            "email": old_email, "name": "Phase 7 QA"})
    try:
        _, old_headers = _login(old_email)
        requested = requests.post(f"{API}/profile/email/request", headers=old_headers,
            json={"new_email": new_email, "current_password": PASSWORD}, timeout=15)
        assert requested.status_code == 200 and "code" not in requested.text.lower() and "otp" not in requested.text.lower()
        message = db.outbound_messages.find_one({"to": new_email}, sort=[("created_at", -1)])
        code = decrypt_field(message["encrypted_payload"])
        otp = db.email_change_otps.find_one({"user_id": user_id, "new_email": new_email})
        assert "code" not in otp and otp["code_hash"] != code
        db.email_change_otps.update_one({"_id": otp["_id"]}, {"$set": {"expires_at": datetime.now(timezone.utc) - timedelta(seconds=1)}})
        expired = requests.post(f"{API}/profile/email/confirm", headers=old_headers,
            json={"new_email": new_email, "code": code}, timeout=15)
        assert expired.status_code == 400
        db.email_change_otps.delete_many({"user_id": user_id})
        requested = requests.post(f"{API}/profile/email/request", headers=old_headers,
            json={"new_email": new_email, "current_password": PASSWORD}, timeout=15)
        assert requested.status_code == 200
        message = db.outbound_messages.find_one({"to": new_email}, sort=[("created_at", -1)])
        code = decrypt_field(message["encrypted_payload"])
        confirmed = requests.post(f"{API}/profile/email/confirm", headers=old_headers,
            json={"new_email": new_email, "code": code}, timeout=15)
        assert confirmed.status_code == 200, confirmed.text
        assert requests.get(f"{API}/profile", headers=old_headers, timeout=15).status_code == 401
        _, new_headers = _login(new_email)
        replay = requests.post(f"{API}/profile/email/confirm", headers=new_headers,
            json={"new_email": new_email, "code": code}, timeout=15)
        assert replay.status_code == 400
        assert db.patients.find_one({"user_id": user_id})["email"] == new_email
    finally:
        _cleanup(db, user_id, [old_email, new_email])
        client.close()


def test_forced_temporary_password_blocks_workspace_then_revokes_old_token():
    client, db = _db()
    user_id, email = _fixture_user(db, role="patient", clinic_id=None, must_change=True)
    new_password = "Phase7Replacement#2030"
    try:
        login_body, headers = _login(email)
        assert login_body["user"]["must_change_password"] is True
        assert requests.get(f"{API}/profile", headers=headers, timeout=15).status_code == 200
        blocked = requests.get(f"{API}/appointments", headers=headers, timeout=15)
        assert blocked.status_code == 428
        changed = requests.post(f"{API}/profile/change-password", headers=headers,
            json={"current_password": PASSWORD, "new_password": new_password}, timeout=15)
        assert changed.status_code == 200, changed.text
        assert requests.get(f"{API}/profile", headers=headers, timeout=15).status_code == 401
        new_login, _ = _login(email, new_password)
        assert new_login["user"]["must_change_password"] is False
    finally:
        _cleanup(db, user_id, [email])
        client.close()
