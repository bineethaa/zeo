"""Phase A — Super Admin Clinic CRUD + Notes + Bulk + RBAC tests (iter 11)."""
import os
import time
import uuid
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "https://healthcare-cms-4.preview.emergentagent.com").rstrip("/")
API = f"{BASE_URL}/api"
PWD = "password123"


def _login(email):
    r = requests.post(f"{API}/auth/login", json={"email": email, "password": PWD}, timeout=30)
    assert r.status_code == 200, f"login {email} -> {r.status_code} {r.text}"
    j = r.json()
    return j.get("token") or j.get("access_token")


@pytest.fixture(scope="module")
def sa_token():
    return _login("superadmin@medigenie.in")


@pytest.fixture(scope="module")
def sa_headers(sa_token):
    return {"Authorization": f"Bearer {sa_token}"}


@pytest.fixture(scope="module")
def created_clinic(sa_headers):
    slug = f"sprinta-{uuid.uuid4().hex[:8]}"
    payload = {
        "name": f"SPRINT_A_{slug}",
        "slug": slug,
        "admin_name": "Sprint A Admin",
        "admin_email": f"sprintA_{uuid.uuid4().hex[:6]}@example.com",
        "admin_password": PWD,
        "phone": "+911234567890",
        "email": f"contact_{slug}@example.com",
        "description": "Phase A test clinic",
    }
    r = requests.post(f"{API}/admin/clinics", headers=sa_headers, json=payload, timeout=30)
    assert r.status_code == 200, r.text
    data = r.json()
    assert "clinic_id" in data and "admin_user_id" in data and data["slug"] == slug
    yield {**data, "payload": payload}
    # cleanup soft-delete (idempotent)
    requests.delete(f"{API}/admin/clinics/{data['clinic_id']}", headers=sa_headers, timeout=15)


# ----- LIST -----
class TestListClinics:
    def test_list_basic_enrichment(self, sa_headers, created_clinic):
        r = requests.get(f"{API}/admin/clinics", headers=sa_headers, timeout=30)
        assert r.status_code == 200
        rows = r.json()
        assert isinstance(rows, list) and len(rows) > 0
        # find our clinic
        ours = next((c for c in rows if c["clinic_id"] == created_clinic["clinic_id"]), None)
        assert ours is not None
        # enrichment keys
        for key in ["clinic_id", "name", "slug", "status", "admin", "plan",
                    "subscription_status", "is_trial", "trial_remaining_days",
                    "next_renewal_date", "renewal_days_remaining",
                    "payment_status", "currency", "users_count", "doctors_count",
                    "staff_count", "patients_count", "appointments_count",
                    "appointments_this_month", "revenue", "revenue_this_month"]:
            assert key in ours, f"missing key {key}"
        # admin block
        if ours["admin"]:
            for k in ["user_id", "name", "email"]:
                assert k in ours["admin"]
        # plan block (auto-defaults to Starter)
        assert ours["plan"] is not None
        assert "plan_id" in ours["plan"] and "monthly_price" in ours["plan"]

    def test_filter_search_q(self, sa_headers, created_clinic):
        slug = created_clinic["slug"]
        r = requests.get(f"{API}/admin/clinics", headers=sa_headers,
                         params={"q": slug}, timeout=30)
        assert r.status_code == 200
        rows = r.json()
        assert any(c["clinic_id"] == created_clinic["clinic_id"] for c in rows)
        # narrows
        assert all(slug in (c.get("slug") or "") or slug in (c.get("name") or "")
                   for c in rows)

    def test_filter_status_active(self, sa_headers):
        r = requests.get(f"{API}/admin/clinics", headers=sa_headers,
                         params={"status_filter": "active"}, timeout=30)
        assert r.status_code == 200
        for c in r.json():
            assert c["status"] == "active"

    def test_filter_include_deleted_false_excludes(self, sa_headers, created_clinic):
        # Soft delete
        cid = created_clinic["clinic_id"]
        requests.delete(f"{API}/admin/clinics/{cid}", headers=sa_headers, timeout=15)
        r = requests.get(f"{API}/admin/clinics", headers=sa_headers, timeout=30)
        assert r.status_code == 200
        assert not any(c["clinic_id"] == cid for c in r.json())
        # With include_deleted=true should be there
        r2 = requests.get(f"{API}/admin/clinics", headers=sa_headers,
                          params={"include_deleted": "true"}, timeout=30)
        assert r2.status_code == 200
        assert any(c["clinic_id"] == cid for c in r2.json())
        # restore for subsequent tests
        requests.post(f"{API}/admin/clinics/{cid}/restore", headers=sa_headers, timeout=15)


# ----- CREATE negatives -----
class TestCreateValidation:
    def test_duplicate_slug(self, sa_headers, created_clinic):
        payload = {**created_clinic["payload"],
                   "admin_email": f"new_{uuid.uuid4().hex[:6]}@example.com"}
        r = requests.post(f"{API}/admin/clinics", headers=sa_headers, json=payload, timeout=30)
        assert r.status_code == 400

    def test_duplicate_email(self, sa_headers, created_clinic):
        payload = {**created_clinic["payload"], "slug": f"new-{uuid.uuid4().hex[:6]}"}
        r = requests.post(f"{API}/admin/clinics", headers=sa_headers, json=payload, timeout=30)
        assert r.status_code == 400


# ----- DETAIL -----
class TestDetail:
    def test_detail_404(self, sa_headers):
        r = requests.get(f"{API}/admin/clinics/clinic_nonexistent/detail",
                         headers=sa_headers, timeout=15)
        assert r.status_code == 404

    def test_detail_aggregate(self, sa_headers, created_clinic):
        cid = created_clinic["clinic_id"]
        r = requests.get(f"{API}/admin/clinics/{cid}/detail", headers=sa_headers, timeout=30)
        assert r.status_code == 200
        d = r.json()
        for key in ["clinic_id", "name", "admin", "plan", "users", "doctors",
                    "activity", "notes", "plan_change_history", "payment_history",
                    "patients_new_this_month", "appointments_breakdown",
                    "last_active_at"]:
            assert key in d, f"missing {key}"
        assert isinstance(d["users"], list)
        assert isinstance(d["activity"], list)
        # creation audit log present
        actions = [a.get("action") for a in d["activity"]]
        assert "clinic_create" in actions


# ----- PATCH -----
class TestPatch:
    def test_update_fields_and_audit(self, sa_headers, created_clinic):
        cid = created_clinic["clinic_id"]
        new_name = f"SPRINT_A_Updated_{uuid.uuid4().hex[:6]}"
        r = requests.patch(f"{API}/admin/clinics/{cid}", headers=sa_headers,
                           json={"name": new_name, "description": "updated desc"},
                           timeout=15)
        assert r.status_code == 200
        # verify GET
        d = requests.get(f"{API}/admin/clinics/{cid}/detail", headers=sa_headers,
                        timeout=15).json()
        assert d["name"] == new_name
        # audit log includes clinic_update
        assert any(a.get("action") == "clinic_update" for a in d["activity"])

    def test_empty_patch_noop(self, sa_headers, created_clinic):
        cid = created_clinic["clinic_id"]
        r = requests.patch(f"{API}/admin/clinics/{cid}", headers=sa_headers, json={}, timeout=15)
        assert r.status_code == 200

    def test_slug_uniqueness_cross_clinic(self, sa_headers, created_clinic):
        # Try renaming to an existing slug
        cid = created_clinic["clinic_id"]
        r = requests.patch(f"{API}/admin/clinics/{cid}", headers=sa_headers,
                           json={"slug": "sunrise"}, timeout=15)
        assert r.status_code == 400


# ----- DELETE / RESTORE -----
class TestDeleteRestore:
    def test_full_cycle(self, sa_headers, created_clinic):
        cid = created_clinic["clinic_id"]
        # ensure active
        requests.post(f"{API}/admin/clinics/{cid}/restore", headers=sa_headers, timeout=15)
        # delete
        r = requests.delete(f"{API}/admin/clinics/{cid}", headers=sa_headers, timeout=15)
        assert r.status_code == 200
        # second delete -> 400
        r2 = requests.delete(f"{API}/admin/clinics/{cid}", headers=sa_headers, timeout=15)
        assert r2.status_code == 400
        # restore
        r3 = requests.post(f"{API}/admin/clinics/{cid}/restore", headers=sa_headers, timeout=15)
        assert r3.status_code == 200
        # restore again on non-deleted -> 400
        r4 = requests.post(f"{API}/admin/clinics/{cid}/restore", headers=sa_headers, timeout=15)
        assert r4.status_code == 400


# ----- NOTES -----
class TestNotes:
    def test_notes_crud(self, sa_headers, created_clinic):
        cid = created_clinic["clinic_id"]
        # create
        r = requests.post(f"{API}/admin/clinics/{cid}/notes", headers=sa_headers,
                          json={"note": "TEST internal note", "category": "support"},
                          timeout=15)
        assert r.status_code == 200
        note_id = r.json()["note_id"]
        assert r.json()["created_by_name"]
        # invalid category
        r_bad = requests.post(f"{API}/admin/clinics/{cid}/notes", headers=sa_headers,
                              json={"note": "x", "category": "INVALID"}, timeout=15)
        assert r_bad.status_code == 400
        # empty note
        r_empty = requests.post(f"{API}/admin/clinics/{cid}/notes", headers=sa_headers,
                                json={"note": "   ", "category": "support"}, timeout=15)
        assert r_empty.status_code == 400
        # list
        r_list = requests.get(f"{API}/admin/clinics/{cid}/notes", headers=sa_headers, timeout=15)
        assert r_list.status_code == 200
        assert any(n["note_id"] == note_id for n in r_list.json())
        # delete
        r_del = requests.delete(f"{API}/admin/clinics/{cid}/notes/{note_id}",
                                headers=sa_headers, timeout=15)
        assert r_del.status_code == 200


# ----- BULK -----
class TestBulkActions:
    def test_invalid_action(self, sa_headers, created_clinic):
        r = requests.post(f"{API}/admin/clinics/bulk", headers=sa_headers,
                          json={"clinic_ids": [created_clinic["clinic_id"]],
                                "action": "nuke"}, timeout=15)
        assert r.status_code == 400

    def test_empty_clinic_ids(self, sa_headers):
        r = requests.post(f"{API}/admin/clinics/bulk", headers=sa_headers,
                          json={"clinic_ids": [], "action": "suspend"}, timeout=15)
        assert r.status_code == 400

    def test_too_many(self, sa_headers):
        ids = [f"clinic_{i}" for i in range(201)]
        r = requests.post(f"{API}/admin/clinics/bulk", headers=sa_headers,
                          json={"clinic_ids": ids, "action": "suspend"}, timeout=15)
        assert r.status_code == 400

    def test_bulk_suspend_and_reactivate(self, sa_headers, created_clinic):
        cid = created_clinic["clinic_id"]
        # ensure active
        requests.post(f"{API}/admin/clinics/{cid}/restore", headers=sa_headers, timeout=15)
        # suspend
        r = requests.post(f"{API}/admin/clinics/bulk", headers=sa_headers,
                          json={"clinic_ids": [cid], "action": "suspend",
                                "reason": "SPRINT_A bulk test"}, timeout=20)
        assert r.status_code == 200
        body = r.json()
        assert "ok" in body and "failed" in body
        # reactivate
        r2 = requests.post(f"{API}/admin/clinics/bulk", headers=sa_headers,
                           json={"clinic_ids": [cid], "action": "reactivate",
                                 "reason": "SPRINT_A bulk test"}, timeout=20)
        assert r2.status_code == 200

    def test_bulk_soft_delete_already_deleted(self, sa_headers, created_clinic):
        cid = created_clinic["clinic_id"]
        # soft delete first
        requests.delete(f"{API}/admin/clinics/{cid}", headers=sa_headers, timeout=15)
        r = requests.post(f"{API}/admin/clinics/bulk", headers=sa_headers,
                         json={"clinic_ids": [cid], "action": "soft_delete"}, timeout=15)
        assert r.status_code == 200
        assert any(f.get("error") == "already_deleted" for f in r.json()["failed"])
        # restore for cleanup
        requests.post(f"{API}/admin/clinics/{cid}/restore", headers=sa_headers, timeout=15)

    def test_bulk_restore_not_deleted(self, sa_headers, created_clinic):
        cid = created_clinic["clinic_id"]
        r = requests.post(f"{API}/admin/clinics/bulk", headers=sa_headers,
                          json={"clinic_ids": [cid], "action": "restore"}, timeout=15)
        assert r.status_code == 200
        assert any(f.get("error") == "not_deleted" for f in r.json()["failed"])


# ----- RBAC -----
class TestRBAC:
    @pytest.mark.parametrize("email", [
        "admin@sunrise.in", "anjali@sunrise.in",
        "reception@sunrise.in", "arjun@example.com",
    ])
    def test_non_super_admin_blocked(self, email, created_clinic):
        tok = _login(email)
        h = {"Authorization": f"Bearer {tok}"}
        cid = created_clinic["clinic_id"]
        endpoints = [
            ("GET", f"{API}/admin/clinics", None),
            ("POST", f"{API}/admin/clinics", {"name": "x", "slug": "x",
                                              "admin_name": "x", "admin_email": "x@x.com"}),
            ("GET", f"{API}/admin/clinics/{cid}/detail", None),
            ("PATCH", f"{API}/admin/clinics/{cid}", {"name": "y"}),
            ("DELETE", f"{API}/admin/clinics/{cid}", None),
            ("POST", f"{API}/admin/clinics/{cid}/restore", None),
            ("GET", f"{API}/admin/clinics/{cid}/notes", None),
            ("POST", f"{API}/admin/clinics/{cid}/notes", {"note": "x", "category": "support"}),
            ("POST", f"{API}/admin/clinics/bulk", {"clinic_ids": [cid], "action": "suspend"}),
        ]
        for method, url, body in endpoints:
            r = requests.request(method, url, headers=h, json=body, timeout=15)
            assert r.status_code == 403, f"{email} {method} {url} -> {r.status_code}"
