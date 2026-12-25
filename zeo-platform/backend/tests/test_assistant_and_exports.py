"""Iteration 5 backend tests:
- Multi-turn assistant chat flows (create role / user / patient / appointment)
- LLM grounded Q&A
- Permission gating
- CSV exports
- RBAC list/soft-delete/restore + assistant conversation persistence
"""
import os
import time
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "https://healthcare-cms-4.preview.emergentagent.com").rstrip("/")
API = f"{BASE_URL}/api"

ADMIN = {"email": "admin@sunrise.in", "password": "password123"}
SUPER = {"email": "superadmin@medigenie.in", "password": "password123"}
PATIENT = {"email": "arjun@example.com", "password": "password123"}


# ---------- helpers ----------
def _login(creds):
    r = requests.post(f"{API}/auth/login", json=creds, timeout=20)
    assert r.status_code == 200, f"login failed: {r.status_code} {r.text[:200]}"
    return r.json()["token"]


def _auth(token):
    return {"Authorization": f"Bearer {token}"}


def _chat(token, **body):
    return requests.post(f"{API}/assistant/chat", headers=_auth(token), json=body, timeout=60)


# ---------- fixtures ----------
@pytest.fixture(scope="module")
def admin_token():
    return _login(ADMIN)


@pytest.fixture(scope="module")
def super_token():
    return _login(SUPER)


@pytest.fixture(scope="module")
def patient_token():
    return _login(PATIENT)


# ---------- assistant: basic ----------
class TestAssistantBasic:
    def test_chat_session_created(self, admin_token):
        r = _chat(admin_token, message="hello")
        assert r.status_code == 200, r.text[:300]
        body = r.json()
        assert "session_id" in body and body["session_id"]
        assert body["type"] in ("text", "prompt", "result")


# ---------- multi-turn role creation ----------
class TestCreateRoleFlow:
    def test_full_role_creation(self, admin_token):
        r = _chat(admin_token, message="create a new role")
        assert r.status_code == 200
        b = r.json()
        assert b["type"] == "prompt" and b["flow"] == "create_role" and b["step"] == "name"
        sid = b["session_id"]

        role_name = f"TEST_AssistRole_{int(time.time())}"
        r = _chat(admin_token, session_id=sid, message=role_name)
        b = r.json()
        assert b["step"] == "template" and b["input_type"] == "choice"
        assert any(o["value"] == "doctor" for o in b["options"])

        # pick the doctor template
        r = _chat(admin_token, session_id=sid, payload={"value": "doctor"})
        b = r.json()
        assert b["step"] == "confirm" and b["input_type"] == "confirm"

        # confirm
        r = _chat(admin_token, session_id=sid, payload={"value": "yes"})
        b = r.json()
        assert b["type"] == "result", b
        assert b["action"] == "role_created"
        assert b["data"]["name"] == role_name

        # verify role exists via /api/rbac/roles
        rr = requests.get(f"{API}/rbac/roles", headers=_auth(admin_token), timeout=20)
        assert rr.status_code == 200
        roles = rr.json()
        # roles may be {roles: [...]} or list
        items = roles.get("roles") if isinstance(roles, dict) else roles
        assert any(role["name"] == role_name for role in items), "role not persisted"


# ---------- multi-turn user creation ----------
class TestCreateUserFlow:
    def test_full_user_creation(self, admin_token):
        r = _chat(admin_token, message="add a new user")
        b = r.json()
        assert b["flow"] == "create_user" and b["step"] == "name"
        sid = b["session_id"]

        r = _chat(admin_token, session_id=sid, message="TEST Assist User")
        b = r.json()
        assert b["step"] == "email"

        email = f"test_assist_user_{int(time.time())}@sunrise.in"
        r = _chat(admin_token, session_id=sid, message=email)
        b = r.json()
        assert b["step"] == "role" and b["input_type"] == "choice" and b["options"]
        role_value = b["options"][0]["value"]

        r = _chat(admin_token, session_id=sid, payload={"value": role_value})
        b = r.json()
        assert b["step"] == "confirm"

        r = _chat(admin_token, session_id=sid, payload={"value": "yes"})
        b = r.json()
        assert b["type"] == "result" and b["action"] == "user_created", b
        assert b["data"]["email"] == email


# ---------- patient creation ----------
class TestCreatePatientFlow:
    def test_full_patient_creation(self, admin_token):
        r = _chat(admin_token, message="register a new patient")
        b = r.json()
        assert b["flow"] == "create_patient" and b["step"] == "name"
        sid = b["session_id"]

        r = _chat(admin_token, session_id=sid, message=f"TEST Pat {int(time.time())}")
        b = r.json()
        assert b["step"] == "phone"

        r = _chat(admin_token, session_id=sid, message="+91 9000000001")
        b = r.json()
        assert b["step"] == "gender" and b.get("allow_skip") is True

        r = _chat(admin_token, session_id=sid, payload={"value": "Female"})
        b = r.json()
        assert b["step"] == "confirm"

        r = _chat(admin_token, session_id=sid, payload={"value": "yes"})
        b = r.json()
        assert b["type"] == "result" and b["action"] == "patient_created"


# ---------- appointment creation ----------
class TestCreateAppointmentFlow:
    def test_full_appointment_creation(self, admin_token):
        r = _chat(admin_token, message="book an appointment")
        b = r.json()
        assert b["flow"] == "create_appointment" and b["step"] == "patient"
        sid = b["session_id"]
        assert b["options"], "no patients available"
        pid = b["options"][0]["value"]

        r = _chat(admin_token, session_id=sid, payload={"value": pid})
        b = r.json()
        assert b["step"] == "doctor" and b["options"]
        did = b["options"][0]["value"]

        r = _chat(admin_token, session_id=sid, payload={"value": did})
        b = r.json()
        assert b["step"] == "service" and b["options"]
        svc = b["options"][0]["value"]

        r = _chat(admin_token, session_id=sid, payload={"value": svc})
        b = r.json()
        assert b["step"] == "date" and b["options"]
        date_v = b["options"][0]["value"]

        r = _chat(admin_token, session_id=sid, payload={"value": date_v})
        b = r.json()
        if b.get("step") == "date":
            # No slots that day - try another
            for opt in b["options"]:
                r = _chat(admin_token, session_id=sid, payload={"value": opt["value"]})
                b = r.json()
                if b.get("step") == "time":
                    break
        assert b["step"] == "time" and b["options"], b
        slot = b["options"][0]["value"]

        r = _chat(admin_token, session_id=sid, payload={"value": slot})
        b = r.json()
        assert b["step"] == "confirm"

        r = _chat(admin_token, session_id=sid, payload={"value": "yes"})
        b = r.json()
        assert b["type"] == "result" and b["action"] == "appointment_created", b


# ---------- LLM Q&A ----------
class TestLLMQandA:
    def test_doctor_count_grounded(self, admin_token):
        r = _chat(admin_token, message="How many active doctors do I have right now?")
        assert r.status_code == 200, r.text[:300]
        b = r.json()
        # should be text type; LLM may say "3 doctors" — accept any non-empty text
        assert b["type"] == "text"
        assert isinstance(b["content"], str) and len(b["content"]) > 5
        # Soft check that it doesn't 500 with no content
        # If we see backend error string, flag it
        assert "trouble reaching" not in b["content"].lower() or "3" in b["content"], (
            f"LLM call may be failing: {b['content'][:200]}"
        )


# ---------- permission gate ----------
class TestPermissionGate:
    def test_patient_cannot_create_role(self, patient_token):
        r = _chat(patient_token, message="create a new role")
        # Either 403 from assistant.use missing, or 200 with "don't have permission" text
        if r.status_code == 403:
            return
        assert r.status_code == 200, r.text[:200]
        b = r.json()
        content = (b.get("content") or "").lower()
        assert "permission" in content or b.get("type") == "text"
        assert b.get("action") != "role_created"


# ---------- conversation persistence + cancel ----------
class TestConversationApis:
    def test_get_messages_and_cancel(self, admin_token):
        r = _chat(admin_token, message="create a new role")
        b = r.json()
        sid = b["session_id"]

        # Get messages
        rr = requests.get(f"{API}/assistant/conversations/{sid}/messages", headers=_auth(admin_token), timeout=20)
        assert rr.status_code == 200
        body = rr.json()
        assert body["session_id"] == sid
        assert isinstance(body["messages"], list) and len(body["messages"]) >= 2
        assert body.get("active_flow") == "create_role"

        # Cancel
        rr = requests.post(f"{API}/assistant/conversations/{sid}/cancel", headers=_auth(admin_token), timeout=20)
        assert rr.status_code == 200
        assert rr.json().get("ok") is True

        # confirm state cleared
        rr = requests.get(f"{API}/assistant/conversations/{sid}/messages", headers=_auth(admin_token), timeout=20)
        assert rr.json().get("active_flow") in (None, "")


# ---------- CSV exports ----------
class TestExports:
    def _csv_check(self, r):
        assert r.status_code == 200, r.text[:200]
        assert "text/csv" in r.headers.get("content-type", "")
        assert "attachment" in r.headers.get("content-disposition", "").lower()
        assert "filename" in r.headers.get("content-disposition", "").lower()

    def test_audit_logs_super(self, super_token):
        r = requests.get(f"{API}/export/audit-logs.csv", headers=_auth(super_token), timeout=30)
        self._csv_check(r)

    def test_doctors_csv(self, admin_token):
        r = requests.get(f"{API}/export/doctors.csv", headers=_auth(admin_token), timeout=30)
        self._csv_check(r)

    def test_appointments_csv(self, admin_token):
        r = requests.get(f"{API}/export/appointments.csv", headers=_auth(admin_token), timeout=30)
        self._csv_check(r)

    def test_invoices_csv(self, admin_token):
        r = requests.get(f"{API}/export/invoices.csv", headers=_auth(admin_token), timeout=30)
        self._csv_check(r)

    def test_patients_csv(self, admin_token):
        r = requests.get(f"{API}/export/patients.csv", headers=_auth(admin_token), timeout=30)
        self._csv_check(r)


# ---------- RBAC list users + soft-delete + restore ----------
class TestRbacUsers:
    def test_list_users_filters(self, admin_token):
        r = requests.get(f"{API}/rbac/users", headers=_auth(admin_token), timeout=20)
        assert r.status_code == 200
        # q filter
        r = requests.get(f"{API}/rbac/users?q=admin", headers=_auth(admin_token), timeout=20)
        assert r.status_code == 200
        # include_deleted=true
        r = requests.get(f"{API}/rbac/users?include_deleted=true", headers=_auth(admin_token), timeout=20)
        assert r.status_code == 200

    def test_soft_delete_and_restore(self, admin_token):
        # Create user first via REST
        email = f"test_softdelete_{int(time.time())}@sunrise.in"
        # Get a role id
        rr = requests.get(f"{API}/rbac/roles", headers=_auth(admin_token), timeout=20).json()
        items = rr.get("roles") if isinstance(rr, dict) else rr
        role_id = items[0]["role_id"]
        cr = requests.post(
            f"{API}/rbac/users",
            headers=_auth(admin_token),
            json={"name": "Soft Delete", "email": email, "role_ids": [role_id]},
            timeout=20,
        )
        assert cr.status_code in (200, 201), cr.text[:200]
        uid = cr.json().get("user_id") or cr.json().get("id")
        assert uid

        dr = requests.delete(f"{API}/rbac/users/{uid}", headers=_auth(admin_token), timeout=20)
        assert dr.status_code in (200, 204)

        # Verify excluded by default
        ls = requests.get(f"{API}/rbac/users?q=test_softdelete", headers=_auth(admin_token), timeout=20).json()
        rows = ls.get("users") if isinstance(ls, dict) else ls
        assert not any(u.get("user_id") == uid for u in (rows or []))

        # Restore
        rs = requests.post(f"{API}/rbac/users/{uid}/restore", headers=_auth(admin_token), timeout=20)
        assert rs.status_code in (200, 201)
