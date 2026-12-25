"""Iteration 15 — Phase 2: Doctor Module CRUD + schedule/leaves/blocked/avatar/bulk."""
import os
import time
import base64
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL")
if not BASE_URL:
    pytest.skip("REACT_APP_BACKEND_URL is required for Iter15 tests", allow_module_level=True)
BASE_URL = BASE_URL.rstrip("/")
API = f"{BASE_URL}/api"
EPOCH = int(time.time())


def login(email, password):
    r = requests.post(f"{API}/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, f"login failed for {email}: {r.text}"
    return r.json()["token"]


@pytest.fixture(scope="module")
def admin_token(test_user_password):
    return login("admin@sunrise.in", test_user_password)


@pytest.fixture(scope="module")
def admin_dental_token(test_user_password):
    return login("admin@citydental.in", test_user_password)


@pytest.fixture(scope="module")
def doctor_token(test_user_password):
    return login("anjali@sunrise.in", test_user_password)


@pytest.fixture(scope="module")
def reception_token(test_user_password):
    return login("reception@sunrise.in", test_user_password)


@pytest.fixture(scope="module")
def patient_token(test_user_password):
    return login("arjun@example.com", test_user_password)


def hdr(t):
    return {"Authorization": f"Bearer {t}"}


# Shared state across tests
STATE = {"doctor_id": None, "leave_id": None, "block_id": None, "second_doctor_id": None}


# ---------------------- LIST ----------------------
def test_list_doctors_admin(admin_token):
    r = requests.get(f"{API}/clinic/doctors-x", headers=hdr(admin_token))
    assert r.status_code == 200
    data = r.json()
    assert isinstance(data, list)
    if data:
        d = data[0]
        for k in ("doctor_id", "name", "appointments_today", "upcoming_appointments", "available_today"):
            assert k in d, f"missing {k}"


def test_list_doctors_search_filter(admin_token):
    r = requests.get(f"{API}/clinic/doctors-x?q=anjali", headers=hdr(admin_token))
    assert r.status_code == 200
    rows = r.json()
    assert any("anjali" in (d.get("name") or "").lower() or "anjali" in (d.get("email") or "").lower() for d in rows)


# ---------------------- CREATE ----------------------
def test_create_doctor(admin_token):
    payload = {
        "name": f"Dr Phase2 Test {EPOCH}",
        "email": f"phase2_{EPOCH}@test.in",
        "phone": "9999000111",
        "specialization": "Cardiology",
        "qualification": "MBBS, MD",
        "registration_number": f"RG{EPOCH}",
        "consultation_fee": 600,
        "default_consultation_duration": 20,
        "online_booking_enabled": True,
        "languages": ["English", "Hindi"],
    }
    r = requests.post(f"{API}/clinic/doctors-x", json=payload, headers=hdr(admin_token))
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["doctor_id"].startswith("doc_")
    assert data["email"] == payload["email"].lower()
    assert data["temp_password"]  # auto-generated
    STATE["doctor_id"] = data["doctor_id"]


def test_create_doctor_duplicate_email(admin_token):
    payload = {"name": "Dup", "email": f"phase2_{EPOCH}@test.in", "consultation_fee": 100}
    r = requests.post(f"{API}/clinic/doctors-x", json=payload, headers=hdr(admin_token))
    assert r.status_code == 400


def test_create_second_doctor_for_bulk(admin_token):
    payload = {
        "name": f"Dr Phase2 Bulk {EPOCH}",
        "email": f"phase2bulk_{EPOCH}@test.in",
        "consultation_fee": 400,
    }
    r = requests.post(f"{API}/clinic/doctors-x", json=payload, headers=hdr(admin_token))
    assert r.status_code == 200
    STATE["second_doctor_id"] = r.json()["doctor_id"]


# ---------------------- DETAIL ----------------------
def test_doctor_detail(admin_token):
    did = STATE["doctor_id"]
    r = requests.get(f"{API}/clinic/doctors-x/{did}/detail", headers=hdr(admin_token))
    assert r.status_code == 200
    d = r.json()
    for k in ("schedule", "leaves", "blocked_slots", "all_services", "appointment_stats",
              "encounters_active", "followups_pending", "revenue_total", "activity"):
        assert k in d
    stats = d["appointment_stats"]
    for k in ("total", "upcoming", "completed", "cancelled", "no_show"):
        assert k in stats


def test_doctor_detail_404(admin_token):
    r = requests.get(f"{API}/clinic/doctors-x/doc_nonexistent/detail", headers=hdr(admin_token))
    assert r.status_code == 404


# ---------------------- UPDATE ----------------------
def test_update_doctor(admin_token):
    did = STATE["doctor_id"]
    r = requests.patch(f"{API}/clinic/doctors-x/{did}",
                       json={"consultation_fee": 750, "specialization": "Cardiology Updated"},
                       headers=hdr(admin_token))
    assert r.status_code == 200
    # Verify persistence
    g = requests.get(f"{API}/clinic/doctors-x/{did}/detail", headers=hdr(admin_token))
    assert g.json()["consultation_fee"] == 750
    assert g.json()["specialization"] == "Cardiology Updated"


def test_update_empty_patch(admin_token):
    did = STATE["doctor_id"]
    r = requests.patch(f"{API}/clinic/doctors-x/{did}", json={}, headers=hdr(admin_token))
    assert r.status_code == 200
    assert r.json().get("no_changes") is True


# ---------------------- SCHEDULE ----------------------
def test_schedule_put_and_get(admin_token):
    did = STATE["doctor_id"]
    payload = [
        {"day_of_week": i, "is_working_day": i < 5,
         "start_time": "09:00" if i < 5 else None,
         "end_time": "17:00" if i < 5 else None,
         "default_slot_duration": 20}
        for i in range(7)
    ]
    r = requests.put(f"{API}/clinic/doctors-x/{did}/schedule", json=payload, headers=hdr(admin_token))
    assert r.status_code == 200, r.text
    assert r.json()["days"] == 7
    g = requests.get(f"{API}/clinic/doctors-x/{did}/schedule", headers=hdr(admin_token))
    assert g.status_code == 200
    assert len(g.json()) == 7


def test_schedule_invalid_working_day(admin_token):
    did = STATE["doctor_id"]
    # working day without start/end times
    bad = [{"day_of_week": 0, "is_working_day": True}]
    r = requests.put(f"{API}/clinic/doctors-x/{did}/schedule", json=bad, headers=hdr(admin_token))
    assert r.status_code == 400


def test_schedule_duplicate_day(admin_token):
    did = STATE["doctor_id"]
    bad = [
        {"day_of_week": 0, "is_working_day": True, "start_time": "09:00", "end_time": "17:00"},
        {"day_of_week": 0, "is_working_day": False},
    ]
    r = requests.put(f"{API}/clinic/doctors-x/{did}/schedule", json=bad, headers=hdr(admin_token))
    assert r.status_code == 400


def test_schedule_empty_payload(admin_token):
    did = STATE["doctor_id"]
    r = requests.put(f"{API}/clinic/doctors-x/{did}/schedule", json=[], headers=hdr(admin_token))
    assert r.status_code == 400


# ---------------------- LEAVES ----------------------
def test_leave_create(admin_token):
    did = STATE["doctor_id"]
    payload = {"leave_date": "2030-01-15", "is_full_day": True, "reason": "Conference"}
    r = requests.post(f"{API}/clinic/doctors-x/{did}/leaves", json=payload, headers=hdr(admin_token))
    assert r.status_code == 200, r.text
    STATE["leave_id"] = r.json()["leave_id"]


def test_leave_partial_validation(admin_token):
    did = STATE["doctor_id"]
    r = requests.post(f"{API}/clinic/doctors-x/{did}/leaves",
                      json={"leave_date": "2030-01-16", "is_full_day": False, "reason": "Half day"},
                      headers=hdr(admin_token))
    assert r.status_code == 400


def test_leave_list_and_delete(admin_token):
    did = STATE["doctor_id"]
    lid = STATE["leave_id"]
    g = requests.get(f"{API}/clinic/doctors-x/{did}/leaves", headers=hdr(admin_token))
    assert g.status_code == 200
    assert any(lv["leave_id"] == lid for lv in g.json())
    d = requests.delete(f"{API}/clinic/doctors-x/{did}/leaves/{lid}", headers=hdr(admin_token))
    assert d.status_code == 200


# ---------------------- BLOCKED SLOTS ----------------------
def test_blocked_create_list_delete(admin_token):
    did = STATE["doctor_id"]
    p = {"start_datetime": "2030-02-01T10:00:00Z", "end_datetime": "2030-02-01T12:00:00Z",
         "reason": "Maintenance"}
    r = requests.post(f"{API}/clinic/doctors-x/{did}/blocked-slots", json=p, headers=hdr(admin_token))
    assert r.status_code == 200
    bid = r.json()["block_id"]
    g = requests.get(f"{API}/clinic/doctors-x/{did}/blocked-slots", headers=hdr(admin_token))
    assert g.status_code == 200
    assert any(b["block_id"] == bid for b in g.json())
    d = requests.delete(f"{API}/clinic/doctors-x/{did}/blocked-slots/{bid}", headers=hdr(admin_token))
    assert d.status_code == 200


# ---------------------- AVATAR ----------------------
def test_avatar_upload_and_serve(admin_token):
    did = STATE["doctor_id"]
    # Small 1x1 PNG
    png_b64 = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII="
    payload = {"data_url": f"data:image/png;base64,{png_b64}"}
    r = requests.post(f"{API}/clinic/doctors-x/{did}/avatar", json=payload, headers=hdr(admin_token))
    assert r.status_code == 200, r.text
    rel = r.json()["profile_image_path"]
    assert rel.startswith("/static/doctor_avatars/")
    # Fetch via static mount
    f = requests.get(f"{BASE_URL}{rel}")
    assert f.status_code == 200
    assert len(f.content) > 0


def test_avatar_invalid_data_url(admin_token):
    did = STATE["doctor_id"]
    r = requests.post(f"{API}/clinic/doctors-x/{did}/avatar",
                      json={"data_url": "not_a_data_url"}, headers=hdr(admin_token))
    assert r.status_code == 400


def test_avatar_oversize(admin_token):
    did = STATE["doctor_id"]
    # 4MB of bytes -> base64
    big = base64.b64encode(b"\x00" * (4 * 1024 * 1024)).decode()
    r = requests.post(f"{API}/clinic/doctors-x/{did}/avatar",
                      json={"data_url": f"data:image/png;base64,{big}"}, headers=hdr(admin_token))
    assert r.status_code == 400


def test_avatar_delete(admin_token):
    did = STATE["doctor_id"]
    r = requests.delete(f"{API}/clinic/doctors-x/{did}/avatar", headers=hdr(admin_token))
    assert r.status_code == 200


# ---------------------- BULK ----------------------
def test_bulk_invalid_action(admin_token):
    r = requests.post(f"{API}/clinic/doctors-x/bulk",
                      json={"doctor_ids": [STATE["doctor_id"]], "action": "nuke"},
                      headers=hdr(admin_token))
    assert r.status_code == 400


def test_bulk_empty(admin_token):
    r = requests.post(f"{API}/clinic/doctors-x/bulk",
                      json={"doctor_ids": [], "action": "deactivate"}, headers=hdr(admin_token))
    assert r.status_code == 400


def test_bulk_deactivate(admin_token):
    ids = [STATE["doctor_id"], STATE["second_doctor_id"]]
    r = requests.post(f"{API}/clinic/doctors-x/bulk",
                      json={"doctor_ids": ids, "action": "deactivate", "reason": "test"},
                      headers=hdr(admin_token))
    assert r.status_code == 200
    out = r.json()
    assert len(out["ok"]) == 2
    assert out["failed"] == []


# ---------------------- SOFT DELETE + RESTORE ----------------------
def test_soft_delete(admin_token):
    did = STATE["doctor_id"]
    r = requests.delete(f"{API}/clinic/doctors-x/{did}", headers=hdr(admin_token))
    assert r.status_code == 200


def test_double_delete(admin_token):
    did = STATE["doctor_id"]
    r = requests.delete(f"{API}/clinic/doctors-x/{did}", headers=hdr(admin_token))
    assert r.status_code == 400


def test_restore(admin_token):
    did = STATE["doctor_id"]
    r = requests.post(f"{API}/clinic/doctors-x/{did}/restore", headers=hdr(admin_token))
    assert r.status_code == 200


def test_restore_not_deleted(admin_token):
    did = STATE["doctor_id"]  # Now active again
    r = requests.post(f"{API}/clinic/doctors-x/{did}/restore", headers=hdr(admin_token))
    assert r.status_code == 400


# ---------------------- RBAC ----------------------
def test_rbac_doctor_can_view_list(doctor_token):
    r = requests.get(f"{API}/clinic/doctors-x", headers=hdr(doctor_token))
    assert r.status_code == 200


def test_rbac_doctor_cannot_create(doctor_token):
    r = requests.post(f"{API}/clinic/doctors-x",
                      json={"name": "X", "email": f"x_{EPOCH}@x.in"},
                      headers=hdr(doctor_token))
    assert r.status_code == 403


def test_rbac_doctor_cannot_delete(doctor_token):
    r = requests.delete(f"{API}/clinic/doctors-x/{STATE['doctor_id']}", headers=hdr(doctor_token))
    assert r.status_code == 403


def test_rbac_reception_cannot_create(reception_token):
    r = requests.post(f"{API}/clinic/doctors-x",
                      json={"name": "X", "email": f"r_{EPOCH}@x.in"},
                      headers=hdr(reception_token))
    assert r.status_code == 403


def test_rbac_patient_cannot_view(patient_token):
    r = requests.get(f"{API}/clinic/doctors-x", headers=hdr(patient_token))
    assert r.status_code == 403


# ---------------------- TENANT SCOPING ----------------------
def test_tenant_scoping(admin_dental_token):
    # Dental admin can't access Sunrise doctor
    did = STATE["doctor_id"]
    r = requests.get(f"{API}/clinic/doctors-x/{did}/detail", headers=hdr(admin_dental_token))
    assert r.status_code == 404


# ---------------------- CLEANUP ----------------------
def test_zz_cleanup(admin_token):
    for did in (STATE.get("doctor_id"), STATE.get("second_doctor_id")):
        if did:
            requests.delete(f"{API}/clinic/doctors-x/{did}", headers=hdr(admin_token))
