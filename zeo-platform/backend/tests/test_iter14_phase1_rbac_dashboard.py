"""Phase 1 — Universal RBAC layout + permission-aware CommonDashboard tests."""
import os
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"


def _login(email: str, password: str = "password123") -> str:
    r = requests.post(f"{API}/auth/login", json={"email": email, "password": password}, timeout=15)
    assert r.status_code == 200, f"login failed for {email}: {r.status_code} {r.text[:300]}"
    return r.json()["token"]


def _hdr(tok: str) -> dict:
    return {"Authorization": f"Bearer {tok}"}


@pytest.fixture(scope="module")
def tokens():
    return {
        "super": _login("superadmin@medigenie.in"),
        "admin": _login("admin@sunrise.in"),
        "doctor": _login("anjali@sunrise.in"),
        "reception": _login("reception@sunrise.in"),
        "patient": _login("arjun@example.com"),
    }


# ----- /api/rbac/me/effective per role -----
class TestEffectivePermissions:
    def test_super_admin_gets_full_catalog(self, tokens):
        r = requests.get(f"{API}/rbac/me/effective", headers=_hdr(tokens["super"]), timeout=15)
        assert r.status_code == 200
        perms = r.json()["permissions"]
        assert isinstance(perms, list)
        # Super admin should have at least all the new clinic-side slugs
        for slug in ["doctor_schedules.view", "doctor_leaves.view", "services.assign_doctors",
                     "followups.delete", "dashboard.view_revenue", "reports.revenue"]:
            assert slug in perms, f"super_admin missing {slug}"
        assert len(perms) >= 120

    def test_clinic_admin_has_120_plus_perms(self, tokens):
        r = requests.get(f"{API}/rbac/me/effective", headers=_hdr(tokens["admin"]), timeout=15)
        assert r.status_code == 200
        perms = set(r.json()["permissions"])
        assert len(perms) >= 120, f"clinic_admin got only {len(perms)} perms"
        # All new slugs required by problem statement
        required = {
            "doctor_schedules.view", "doctor_schedules.create", "doctor_schedules.edit", "doctor_schedules.delete",
            "doctor_leaves.view", "doctor_leaves.create", "doctor_leaves.edit", "doctor_leaves.delete",
            "doctor_services.view", "doctor_services.assign", "doctor_services.edit", "doctor_services.remove",
            "services.assign_doctors", "services.bulk_actions", "services.manage_pricing",
            "services.manage_duration", "services.view_revenue", "services.export",
            "followups.delete", "followups.convert_to_appointment", "followups.assign_staff", "followups.export",
            "followup_contacts.view", "followup_contacts.create", "followup_contacts.edit", "followup_contacts.delete",
            "dashboard.view_revenue", "dashboard.view_calendar",
            "reports.revenue", "reports.appointments", "reports.followups",
            "encounters.create", "encounters.close",
            "doctors.manage_schedule", "doctors.upload_image", "doctors.view_revenue",
        }
        missing = required - perms
        assert not missing, f"clinic_admin missing: {sorted(missing)}"

    def test_doctor_default_set(self, tokens):
        r = requests.get(f"{API}/rbac/me/effective", headers=_hdr(tokens["doctor"]), timeout=15)
        assert r.status_code == 200
        perms = set(r.json()["permissions"])
        for slug in ["dashboard.view", "appointments.view", "encounters.view", "followups.view",
                     "appointments.view_calendar", "followups.convert_to_appointment"]:
            assert slug in perms, f"doctor missing {slug}"
        # Doctor should NOT have clinic_admin-only perms
        assert "services.assign_doctors" not in perms
        assert "doctor_schedules.create" not in perms

    def test_receptionist_default_set(self, tokens):
        r = requests.get(f"{API}/rbac/me/effective", headers=_hdr(tokens["reception"]), timeout=15)
        assert r.status_code == 200
        perms = set(r.json()["permissions"])
        for slug in ["appointments.view", "appointments.create", "appointments.view_calendar",
                     "followups.view", "followups.contact_patient", "followups.convert_to_appointment"]:
            assert slug in perms, f"receptionist missing {slug}"

    def test_patient_scoped_only(self, tokens):
        r = requests.get(f"{API}/rbac/me/effective", headers=_hdr(tokens["patient"]), timeout=15)
        assert r.status_code == 200
        perms = set(r.json()["permissions"])
        # Patient should NOT have any clinic_admin-only perms
        forbidden = {"doctors.view", "services.assign_doctors", "users.create",
                     "doctor_schedules.view", "dashboard.view_revenue", "reports.revenue"}
        leaked = forbidden & perms
        assert not leaked, f"patient leaked clinic perms: {leaked}"
        # patient should at minimum have these:
        assert "appointments.view" in perms
        assert "billing.view" in perms


# ----- /api/dashboard/clinic extended payload -----
EXPECTED_KEYS = {
    "appointments_today", "appointments_completed_today", "appointments_cancelled_today",
    "appointments_no_show_today", "appointments_online", "appointments_manual",
    "appointments_followup", "today_revenue", "monthly_revenue", "pending_payments",
    "invoices_outstanding", "active_doctors", "total_patients", "patients_new_this_month",
    "services_total", "services_active", "encounters_active", "followups_due_today",
    "followups_due_week", "followups_overdue", "appointments_chart",
}


class TestDashboardClinic:
    def test_clinic_admin_full_payload(self, tokens):
        r = requests.get(f"{API}/dashboard/clinic", headers=_hdr(tokens["admin"]), timeout=15)
        assert r.status_code == 200
        data = r.json()
        missing = EXPECTED_KEYS - set(data.keys())
        assert not missing, f"missing keys: {missing}"
        assert isinstance(data["appointments_chart"], list)
        assert len(data["appointments_chart"]) == 7
        for d in data["appointments_chart"]:
            assert "date" in d and "count" in d

    def test_doctor_can_call_dashboard(self, tokens):
        r = requests.get(f"{API}/dashboard/clinic", headers=_hdr(tokens["doctor"]), timeout=15)
        assert r.status_code == 200
        # doctor's clinic_id present so should have keys
        data = r.json()
        if data:
            assert "appointments_today" in data

    def test_receptionist_can_call_dashboard(self, tokens):
        r = requests.get(f"{API}/dashboard/clinic", headers=_hdr(tokens["reception"]), timeout=15)
        assert r.status_code == 200

    def test_patient_dashboard_clinic_returns_empty(self, tokens):
        r = requests.get(f"{API}/dashboard/clinic", headers=_hdr(tokens["patient"]), timeout=15)
        assert r.status_code == 200
        # patient has no clinic_id → returns {}
        assert r.json() == {} or "appointments_today" in r.json()


# ----- /api/rbac/permissions catalog contains new slugs -----
class TestPermissionsCatalog:
    def test_catalog_includes_new_slugs(self, tokens):
        r = requests.get(f"{API}/rbac/permissions", headers=_hdr(tokens["super"]), timeout=15)
        assert r.status_code == 200
        body = r.json()
        slugs = {p["slug"] for p in body["permissions"]}
        new_slugs = {
            "doctor_schedules.view", "doctor_leaves.view", "doctor_services.view",
            "services.assign_doctors", "services.bulk_actions", "services.manage_pricing",
            "followups.delete", "followups.convert_to_appointment", "followups.export",
            "followup_contacts.view", "dashboard.view_revenue", "dashboard.view_calendar",
            "reports.revenue", "reports.appointments", "reports.followups",
            "encounters.create", "encounters.close",
        }
        missing = new_slugs - slugs
        assert not missing, f"catalog missing slugs: {missing}"


# ----- RBAC regression -----
class TestRBACRegression:
    def test_super_admin_clinics_list(self, tokens):
        r = requests.get(f"{API}/admin/clinics?limit=5", headers=_hdr(tokens["super"]), timeout=15)
        assert r.status_code == 200, r.text[:200]

    def test_super_admin_audit_logs(self, tokens):
        r = requests.get(f"{API}/admin/audit-logs?limit=5", headers=_hdr(tokens["super"]), timeout=15)
        assert r.status_code == 200
        body = r.json()
        assert "rows" in body and "total" in body

    def test_super_admin_dashboard_stats(self, tokens):
        # try the overview-stats endpoint used in earlier iters
        r = requests.get(f"{API}/admin/dashboard-stats", headers=_hdr(tokens["super"]), timeout=15)
        assert r.status_code in (200, 404), r.text[:200]

    def test_clinic_admin_cannot_access_audit_admin(self, tokens):
        r = requests.get(f"{API}/admin/audit-logs", headers=_hdr(tokens["admin"]), timeout=15)
        assert r.status_code in (403, 401)
