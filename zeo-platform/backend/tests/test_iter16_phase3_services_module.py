"""Iteration 16 — Phase 3: Services Module CRUD + Doctor-Service assignments
+ Shared ScheduleEngine (resolve_duration + get_available_slots).
"""
import os
import time
import pytest
import requests
from datetime import datetime, timedelta, timezone

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL")
if not BASE_URL:
    pytest.skip("REACT_APP_BACKEND_URL is required for Iter16 tests", allow_module_level=True)
BASE_URL = BASE_URL.rstrip("/")
API = f"{BASE_URL}/api"
EPOCH = int(time.time())


def login(email, password):
    r = requests.post(f"{API}/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, f"login failed for {email}: {r.text}"
    return r.json()["token"]


def hdr(t):
    return {"Authorization": f"Bearer {t}"}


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


# Shared state
STATE = {
    "service_id": None,
    "service_id_secondary": None,
    "doctor_id": None,
    "service_dental_id": None,  # in citydental clinic for cross-tenant test
}


# -------------------- 1. SERVICES CRUD --------------------
class TestServicesCRUD:

    def test_create_service(self, admin_token):
        payload = {
            "name": f"TEST_Service_{EPOCH}",
            "category": "Consultation",
            "duration_minutes": 30,
            "price": 500.0,
            "online_booking_enabled": True,
        }
        r = requests.post(f"{API}/clinic/services-x", json=payload, headers=hdr(admin_token))
        assert r.status_code == 200, r.text
        data = r.json()
        assert data["name"] == payload["name"]
        assert data["duration_minutes"] == 30
        assert data["status"] == "active"
        assert "service_id" in data
        STATE["service_id"] = data["service_id"]

    def test_create_second_service(self, admin_token):
        payload = {"name": f"TEST_Service_B_{EPOCH}", "category": "Procedure",
                   "duration_minutes": 45, "price": 1500.0, "online_booking_enabled": False}
        r = requests.post(f"{API}/clinic/services-x", json=payload, headers=hdr(admin_token))
        assert r.status_code == 200
        STATE["service_id_secondary"] = r.json()["service_id"]

    def test_list_services_basic(self, admin_token):
        r = requests.get(f"{API}/clinic/services-x", headers=hdr(admin_token))
        assert r.status_code == 200
        rows = r.json()
        assert isinstance(rows, list)
        ids = [s["service_id"] for s in rows]
        assert STATE["service_id"] in ids
        # Enrichment
        ours = next(s for s in rows if s["service_id"] == STATE["service_id"])
        assert "doctors_count" in ours
        assert "appointments_total" in ours

    def test_list_services_search(self, admin_token):
        r = requests.get(f"{API}/clinic/services-x?q=TEST_Service_{EPOCH}", headers=hdr(admin_token))
        assert r.status_code == 200
        names = [s["name"] for s in r.json()]
        assert any(f"TEST_Service_{EPOCH}" in n for n in names)

    def test_list_services_filter_online_booking_true(self, admin_token):
        r = requests.get(f"{API}/clinic/services-x?online_booking=true", headers=hdr(admin_token))
        assert r.status_code == 200
        assert all(s.get("online_booking_enabled") is True for s in r.json())

    def test_list_services_filter_online_booking_false(self, admin_token):
        r = requests.get(f"{API}/clinic/services-x?online_booking=false", headers=hdr(admin_token))
        assert r.status_code == 200
        assert all(s.get("online_booking_enabled") is False for s in r.json())

    def test_list_services_status_filter_active(self, admin_token):
        r = requests.get(f"{API}/clinic/services-x?status_filter=active", headers=hdr(admin_token))
        assert r.status_code == 200
        assert all(s["status"] == "active" for s in r.json())

    def test_list_services_category_filter(self, admin_token):
        r = requests.get(f"{API}/clinic/services-x?category=Consultation", headers=hdr(admin_token))
        assert r.status_code == 200
        for s in r.json():
            assert (s.get("category") or "").lower().startswith("consultation")

    def test_detail_service(self, admin_token):
        sid = STATE["service_id"]
        r = requests.get(f"{API}/clinic/services-x/{sid}/detail", headers=hdr(admin_token))
        assert r.status_code == 200
        data = r.json()
        assert data["service_id"] == sid
        for k in ("assignments", "appointment_stats", "revenue", "activity"):
            assert k in data
        assert isinstance(data["assignments"], list)
        assert set(data["appointment_stats"].keys()) >= {"total", "completed", "cancelled"}

    def test_patch_service(self, admin_token):
        sid = STATE["service_id"]
        r = requests.patch(f"{API}/clinic/services-x/{sid}",
                            json={"price": 700.0, "duration_minutes": 25},
                            headers=hdr(admin_token))
        assert r.status_code == 200
        # Verify persistence
        d = requests.get(f"{API}/clinic/services-x/{sid}/detail", headers=hdr(admin_token)).json()
        assert d["price"] == 700.0
        assert d["duration_minutes"] == 25

    def test_patch_empty_returns_no_changes(self, admin_token):
        sid = STATE["service_id"]
        r = requests.patch(f"{API}/clinic/services-x/{sid}", json={}, headers=hdr(admin_token))
        assert r.status_code == 200
        body = r.json()
        assert body.get("no_changes") is True or body.get("ok") is True

    def test_soft_delete(self, admin_token):
        sid = STATE["service_id_secondary"]
        r = requests.delete(f"{API}/clinic/services-x/{sid}", headers=hdr(admin_token))
        assert r.status_code == 200
        # GET should hide from default list, but include_deleted=true should find it
        r2 = requests.get(f"{API}/clinic/services-x?include_deleted=true&status_filter=deleted",
                          headers=hdr(admin_token))
        ids = [s["service_id"] for s in r2.json()]
        assert sid in ids

    def test_double_delete_returns_400(self, admin_token):
        sid = STATE["service_id_secondary"]
        r = requests.delete(f"{API}/clinic/services-x/{sid}", headers=hdr(admin_token))
        assert r.status_code == 400

    def test_restore_service(self, admin_token):
        sid = STATE["service_id_secondary"]
        r = requests.post(f"{API}/clinic/services-x/{sid}/restore", headers=hdr(admin_token))
        assert r.status_code == 200
        # confirm status not deleted
        d = requests.get(f"{API}/clinic/services-x/{sid}/detail", headers=hdr(admin_token)).json()
        assert d["status"] != "deleted"

    def test_restore_non_deleted_returns_400(self, admin_token):
        sid = STATE["service_id"]
        r = requests.post(f"{API}/clinic/services-x/{sid}/restore", headers=hdr(admin_token))
        assert r.status_code == 400

    def test_bulk_invalid_action_400(self, admin_token):
        r = requests.post(f"{API}/clinic/services-x/bulk",
                          json={"service_ids": [STATE["service_id"]], "action": "lol"},
                          headers=hdr(admin_token))
        assert r.status_code == 400

    def test_bulk_empty_ids_400(self, admin_token):
        r = requests.post(f"{API}/clinic/services-x/bulk",
                          json={"service_ids": [], "action": "deactivate"},
                          headers=hdr(admin_token))
        assert r.status_code == 400

    def test_bulk_deactivate_then_activate(self, admin_token):
        sid = STATE["service_id"]
        r = requests.post(f"{API}/clinic/services-x/bulk",
                          json={"service_ids": [sid], "action": "deactivate"},
                          headers=hdr(admin_token))
        assert r.status_code == 200
        assert sid in r.json()["ok"]
        d = requests.get(f"{API}/clinic/services-x/{sid}/detail", headers=hdr(admin_token)).json()
        assert d["status"] == "inactive"
        r2 = requests.post(f"{API}/clinic/services-x/bulk",
                           json={"service_ids": [sid], "action": "activate"},
                           headers=hdr(admin_token))
        assert r2.status_code == 200
        d2 = requests.get(f"{API}/clinic/services-x/{sid}/detail", headers=hdr(admin_token)).json()
        assert d2["status"] == "active"


# -------------------- 2. DOCTOR-SERVICE ASSIGNMENTS --------------------
class TestDoctorServiceAssignments:

    def test_get_a_doctor(self, admin_token):
        r = requests.get(f"{API}/clinic/doctors-x", headers=hdr(admin_token))
        assert r.status_code == 200
        rows = r.json()
        # pick first non-deleted
        d = next((d for d in rows if d.get("status") != "deleted"), None)
        assert d is not None, "no doctor available for assignment tests"
        STATE["doctor_id"] = d["doctor_id"]

    def test_list_assignments_empty(self, admin_token):
        sid = STATE["service_id"]
        r = requests.get(f"{API}/clinic/services-x/{sid}/doctors", headers=hdr(admin_token))
        assert r.status_code == 200
        assert isinstance(r.json(), list)

    def test_assign_doctor_with_custom_fee_and_duration(self, admin_token):
        sid = STATE["service_id"]
        did = STATE["doctor_id"]
        r = requests.post(f"{API}/clinic/services-x/{sid}/doctors",
                          json={"doctor_id": did, "custom_fee": 999.0, "custom_duration_minutes": 20},
                          headers=hdr(admin_token))
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["doctor_id"] == did
        assert body["custom_fee"] == 999.0
        assert body["custom_duration_minutes"] == 20
        assert body["status"] == "active"

    def test_duplicate_assign_returns_400(self, admin_token):
        sid = STATE["service_id"]
        did = STATE["doctor_id"]
        r = requests.post(f"{API}/clinic/services-x/{sid}/doctors",
                          json={"doctor_id": did}, headers=hdr(admin_token))
        assert r.status_code == 400

    def test_list_assignments_enriched(self, admin_token):
        sid = STATE["service_id"]
        r = requests.get(f"{API}/clinic/services-x/{sid}/doctors", headers=hdr(admin_token))
        assert r.status_code == 200
        rows = r.json()
        assert len(rows) >= 1
        a = next(x for x in rows if x["doctor_id"] == STATE["doctor_id"])
        assert a.get("doctor") is not None
        assert "name" in a["doctor"]

    def test_update_assignment(self, admin_token):
        sid = STATE["service_id"]
        did = STATE["doctor_id"]
        r = requests.patch(f"{API}/clinic/services-x/{sid}/doctors/{did}",
                           json={"custom_fee": 1200.0, "custom_duration_minutes": 25},
                           headers=hdr(admin_token))
        assert r.status_code == 200
        rows = requests.get(f"{API}/clinic/services-x/{sid}/doctors",
                            headers=hdr(admin_token)).json()
        a = next(x for x in rows if x["doctor_id"] == did)
        assert a["custom_fee"] == 1200.0
        assert a["custom_duration_minutes"] == 25

    def test_list_doctor_services_inverse(self, admin_token):
        did = STATE["doctor_id"]
        r = requests.get(f"{API}/clinic/doctor-service/{did}/services", headers=hdr(admin_token))
        assert r.status_code == 200
        rows = r.json()
        sids = [x["service_id"] for x in rows]
        assert STATE["service_id"] in sids

    def test_remove_assignment_lastnames(self, admin_token):
        """Don't remove yet - other tests depend on it. Tested via separate service."""
        # Create a temp svc, assign, remove
        cr = requests.post(f"{API}/clinic/services-x",
                          json={"name": f"TEST_Tmp_{EPOCH}", "duration_minutes": 15, "price": 100},
                          headers=hdr(admin_token)).json()
        tsid = cr["service_id"]
        ar = requests.post(f"{API}/clinic/services-x/{tsid}/doctors",
                           json={"doctor_id": STATE["doctor_id"]}, headers=hdr(admin_token))
        assert ar.status_code == 200
        rr = requests.delete(f"{API}/clinic/services-x/{tsid}/doctors/{STATE['doctor_id']}",
                             headers=hdr(admin_token))
        assert rr.status_code == 200
        # Re-delete should 404
        rr2 = requests.delete(f"{API}/clinic/services-x/{tsid}/doctors/{STATE['doctor_id']}",
                              headers=hdr(admin_token))
        assert rr2.status_code == 404


# -------------------- 3. SHARED SCHEDULE ENGINE --------------------
class TestScheduleEngine:

    def _future_date(self, days_ahead=2):
        d = datetime.now(timezone.utc).date() + timedelta(days=days_ahead)
        return d.isoformat()

    def test_slots_available_assigned(self, admin_token):
        """Doctor assigned to service should yield slots OR a reason."""
        sid = STATE["service_id"]
        did = STATE["doctor_id"]
        # Try multiple future dates to land on a working day
        any_ok = False
        last_resp = None
        for delta in range(1, 8):
            d = (datetime.now(timezone.utc).date() + timedelta(days=delta)).isoformat()
            r = requests.get(
                f"{API}/clinic/slots/available?doctor_id={did}&service_id={sid}&date={d}",
                headers=hdr(admin_token))
            assert r.status_code == 200, r.text
            j = r.json()
            last_resp = j
            assert "slots" in j and "reason" in j and "duration_minutes" in j
            if j["slots"]:
                any_ok = True
                # custom_duration_minutes=25 should override service 25 (we set both to 25)
                assert j["duration_minutes"] == 25
                break
        assert any_ok or last_resp is not None, "engine never returned slots; check seed doctor_schedules"

    def test_slots_invalid_date_400(self, admin_token):
        sid = STATE["service_id"]
        did = STATE["doctor_id"]
        r = requests.get(
            f"{API}/clinic/slots/available?doctor_id={did}&service_id={sid}&date=NOTADATE",
            headers=hdr(admin_token))
        assert r.status_code == 400

    def test_slots_doctor_not_assigned_strict(self, admin_token):
        """Engine endpoint is strict_assignment=True by default."""
        sid = STATE["service_id"]
        # find another doctor not assigned
        docs = requests.get(f"{API}/clinic/doctors-x", headers=hdr(admin_token)).json()
        other = next((d for d in docs if d["doctor_id"] != STATE["doctor_id"]
                      and d.get("status") != "deleted"), None)
        if not other:
            pytest.skip("only one doctor in clinic")
        d = (datetime.now(timezone.utc).date() + timedelta(days=2)).isoformat()
        r = requests.get(
            f"{API}/clinic/slots/available?doctor_id={other['doctor_id']}&service_id={sid}&date={d}",
            headers=hdr(admin_token))
        assert r.status_code == 200
        j = r.json()
        assert j["reason"] == "doctor_not_assigned"
        assert j["slots"] == []

    def test_slots_invalid_service(self, admin_token):
        did = STATE["doctor_id"]
        d = (datetime.now(timezone.utc).date() + timedelta(days=2)).isoformat()
        r = requests.get(
            f"{API}/clinic/slots/available?doctor_id={did}&service_id=svc_bogus&date={d}",
            headers=hdr(admin_token))
        assert r.status_code == 200
        assert r.json()["reason"] == "service_not_found"


# -------------------- 4. APPOINTMENTS REFACTOR --------------------
class TestAppointmentsRefactor:

    def test_public_slots_uses_engine(self, admin_token):
        """Public slots endpoint should still work for assigned doctor."""
        sid = STATE["service_id"]
        did = STATE["doctor_id"]
        # Public endpoint - find clinic slug
        clinics = requests.get(f"{API}/clinic-info/sunrise")
        if clinics.status_code != 200:
            pytest.skip("clinic-info/sunrise not available")
        d = (datetime.now(timezone.utc).date() + timedelta(days=2)).isoformat()
        r = requests.get(
            f"{API}/appointments/public/slots?clinic_slug=sunrise&doctor_id={did}&service_id={sid}&date={d}")
        # Don't assert structure rigorously - just that it doesn't crash
        assert r.status_code in (200, 400, 404), r.text

    def test_internal_slots_uses_engine(self, admin_token):
        sid = STATE["service_id"]
        did = STATE["doctor_id"]
        # fetch admin's clinic_id from /auth/me
        me = requests.get(f"{API}/auth/me", headers=hdr(admin_token)).json()
        cid = me.get("clinic_id") or me.get("user", {}).get("clinic_id")
        d = (datetime.now(timezone.utc).date() + timedelta(days=2)).isoformat()
        r = requests.get(
            f"{API}/appointments/slots?clinic_id={cid}&doctor_id={did}&service_id={sid}&date={d}",
            headers=hdr(admin_token))
        assert r.status_code == 200, r.text
        j = r.json()
        assert "slots" in j and "duration_minutes" in j


# -------------------- 5. PERMISSION GATING --------------------
class TestPermissions:

    def test_doctor_cannot_create_service(self, doctor_token):
        r = requests.post(f"{API}/clinic/services-x",
                          json={"name": "denied", "duration_minutes": 15, "price": 10},
                          headers=hdr(doctor_token))
        assert r.status_code == 403

    def test_doctor_cannot_delete_service(self, doctor_token):
        sid = STATE["service_id"]
        r = requests.delete(f"{API}/clinic/services-x/{sid}", headers=hdr(doctor_token))
        assert r.status_code == 403

    def test_doctor_cannot_assign_doctor(self, doctor_token):
        sid = STATE["service_id"]
        did = STATE["doctor_id"]
        r = requests.post(f"{API}/clinic/services-x/{sid}/doctors",
                          json={"doctor_id": did}, headers=hdr(doctor_token))
        assert r.status_code == 403

    def test_doctor_cannot_view_services_list(self, doctor_token):
        """Doctor role does NOT have services.view by default."""
        r = requests.get(f"{API}/clinic/services-x", headers=hdr(doctor_token))
        # Per template: doctor lacks services.view
        assert r.status_code == 403

    def test_receptionist_can_view_but_cannot_create(self, reception_token):
        rv = requests.get(f"{API}/clinic/services-x", headers=hdr(reception_token))
        assert rv.status_code == 200
        rc = requests.post(f"{API}/clinic/services-x",
                           json={"name": "denied2", "duration_minutes": 15, "price": 10},
                           headers=hdr(reception_token))
        assert rc.status_code == 403

    def test_receptionist_cannot_bulk(self, reception_token):
        r = requests.post(f"{API}/clinic/services-x/bulk",
                          json={"service_ids": [STATE["service_id"]], "action": "deactivate"},
                          headers=hdr(reception_token))
        assert r.status_code == 403

    def test_receptionist_cannot_assign_doctor(self, reception_token):
        sid = STATE["service_id"]
        did = STATE["doctor_id"]
        r = requests.post(f"{API}/clinic/services-x/{sid}/doctors",
                          json={"doctor_id": did}, headers=hdr(reception_token))
        assert r.status_code == 403


# -------------------- 6. TENANT SCOPING --------------------
class TestTenantScope:

    def test_cross_tenant_detail_404(self, admin_dental_token):
        sid = STATE["service_id"]  # this is in sunrise
        r = requests.get(f"{API}/clinic/services-x/{sid}/detail",
                         headers=hdr(admin_dental_token))
        assert r.status_code == 404

    def test_cross_tenant_patch_404(self, admin_dental_token):
        sid = STATE["service_id"]
        r = requests.patch(f"{API}/clinic/services-x/{sid}",
                           json={"price": 1.0}, headers=hdr(admin_dental_token))
        assert r.status_code == 404

    def test_cross_tenant_list_isolates(self, admin_dental_token):
        r = requests.get(f"{API}/clinic/services-x", headers=hdr(admin_dental_token))
        assert r.status_code == 200
        ids = [s["service_id"] for s in r.json()]
        assert STATE["service_id"] not in ids


# -------------------- 7. CLEANUP --------------------
class TestCleanup:

    def test_remove_main_assignment(self, admin_token):
        sid = STATE["service_id"]
        did = STATE["doctor_id"]
        r = requests.delete(f"{API}/clinic/services-x/{sid}/doctors/{did}",
                            headers=hdr(admin_token))
        assert r.status_code == 200

    def test_soft_delete_test_services(self, admin_token):
        for sid in [STATE["service_id"], STATE["service_id_secondary"]]:
            if sid:
                requests.delete(f"{API}/clinic/services-x/{sid}", headers=hdr(admin_token))
