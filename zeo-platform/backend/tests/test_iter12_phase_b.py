"""Phase B — Super Admin Renewals + Reporting + Charts (iter 12)."""
import os
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"
PWD = "password123"


def _login(email):
    r = requests.post(f"{API}/auth/login", json={"email": email, "password": PWD}, timeout=30)
    assert r.status_code == 200, f"login {email} -> {r.status_code} {r.text}"
    j = r.json()
    return j.get("token") or j.get("access_token")


@pytest.fixture(scope="module")
def sa_headers():
    return {"Authorization": f"Bearer {_login('superadmin@medigenie.in')}"}


# -------------------- DASHBOARD STATS --------------------
class TestDashboardStats:
    def test_default(self, sa_headers):
        r = requests.get(f"{API}/admin/dashboard-stats", headers=sa_headers, timeout=30)
        assert r.status_code == 200, r.text
        d = r.json()
        for k in ["clinics", "users", "patients", "appointments", "revenue", "renewals", "ai", "range"]:
            assert k in d, f"missing top-level {k}"
        for k in ["total", "active", "trial", "suspended", "disabled", "deleted", "sub_active", "sub_cancelled"]:
            assert k in d["clinics"], f"clinics.{k}"
        for k in ["total", "active", "inactive", "platform", "clinic_users", "doctors", "active_30d"]:
            assert k in d["users"], f"users.{k}"
        assert "total" in d["patients"]
        for k in ["total", "in_range"]:
            assert k in d["appointments"]
        for k in ["month", "total", "mrr"]:
            assert k in d["revenue"]
        for k in ["upcoming_30d", "overdue", "trials_ending_7d", "trials_expired"]:
            assert k in d["renewals"]
        for k in ["enabled_clinics", "tokens_month"]:
            assert k in d["ai"]
        for k in ["start", "end", "period"]:
            assert k in d["range"]

    @pytest.mark.parametrize("period", ["today", "7d", "30d", "this_month", "last_month", "this_year"])
    def test_periods(self, sa_headers, period):
        r = requests.get(f"{API}/admin/dashboard-stats", headers=sa_headers,
                         params={"period": period}, timeout=30)
        assert r.status_code == 200
        assert r.json()["range"]["period"] == period

    def test_custom_range(self, sa_headers):
        r = requests.get(f"{API}/admin/dashboard-stats", headers=sa_headers,
                         params={"start": "2025-01-01T00:00:00Z",
                                 "end": "2025-12-31T23:59:59Z"}, timeout=30)
        assert r.status_code == 200


# -------------------- RENEWALS --------------------
class TestRenewals:
    @pytest.mark.parametrize("window", ["7", "15", "30", "overdue", "trial_ending", "all"])
    def test_windows(self, sa_headers, window):
        r = requests.get(f"{API}/admin/renewals", headers=sa_headers,
                         params={"window": window}, timeout=30)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["window"] == window
        assert "rows" in d and "count" in d and "as_of" in d
        assert isinstance(d["rows"], list)
        assert d["count"] == len(d["rows"])

    def test_row_shape_30(self, sa_headers):
        r = requests.get(f"{API}/admin/renewals", headers=sa_headers,
                         params={"window": "30"}, timeout=30)
        assert r.status_code == 200
        rows = r.json()["rows"]
        # Phase A creates ≥2 trial subs (sunrise + citydental). Skip strict if empty.
        if not rows:
            pytest.skip("No renewal rows in window=30 — data dependency.")
        keys = ["clinic_id", "clinic_name", "clinic_slug", "plan_id", "plan_name",
                "subscription_status", "is_trial", "trial_ends_at",
                "trial_remaining_days", "renewal_at", "days_to_renewal",
                "days_to_trial_end", "amount", "currency", "billing_cycle",
                "payment_status", "last_payment_at"]
        for k in keys:
            assert k in rows[0], f"renewals row missing {k}"


# -------------------- CHARTS --------------------
class TestCharts:
    def test_clinics_growth(self, sa_headers):
        r = requests.get(f"{API}/admin/charts/clinics-growth", headers=sa_headers,
                         params={"months": 6}, timeout=30)
        assert r.status_code == 200
        data = r.json()
        assert isinstance(data, list) and len(data) == 6
        for row in data:
            assert {"month", "label", "new_clinics"} <= row.keys()
            assert isinstance(row["new_clinics"], int)

    def test_revenue_trend(self, sa_headers):
        r = requests.get(f"{API}/admin/charts/revenue-trend", headers=sa_headers,
                         params={"months": 4}, timeout=30)
        assert r.status_code == 200
        data = r.json()
        assert len(data) == 4
        for row in data:
            assert {"month", "label", "revenue"} <= row.keys()

    def test_plan_distribution(self, sa_headers):
        r = requests.get(f"{API}/admin/charts/plan-distribution",
                         headers=sa_headers, timeout=30)
        assert r.status_code == 200
        data = r.json()
        assert isinstance(data, list)
        for row in data:
            assert {"plan_id", "name", "count", "visibility"} <= row.keys()
        # descending sort by count
        counts = [r["count"] for r in data]
        assert counts == sorted(counts, reverse=True)

    def test_status_distribution(self, sa_headers):
        r = requests.get(f"{API}/admin/charts/status-distribution",
                         headers=sa_headers, timeout=30)
        assert r.status_code == 200
        data = r.json()
        assert len(data) == 6
        statuses = {row["status"] for row in data}
        assert statuses == {"trial", "active", "suspended", "disabled",
                             "cancelled", "expired"}

    def test_appointment_volume(self, sa_headers):
        r = requests.get(f"{API}/admin/charts/appointment-volume", headers=sa_headers,
                         params={"months": 3}, timeout=30)
        assert r.status_code == 200
        data = r.json()
        assert len(data) == 3
        for row in data:
            assert {"month", "label", "appointments"} <= row.keys()

    def test_ai_usage(self, sa_headers):
        r = requests.get(f"{API}/admin/charts/ai-usage", headers=sa_headers,
                         params={"months": 6}, timeout=30)
        assert r.status_code == 200
        data = r.json()
        assert len(data) == 6
        for row in data:
            assert {"month", "label", "tokens"} <= row.keys()
            # tokens always int (collection may not exist -> 0)
            assert isinstance(row["tokens"], int)


# -------------------- REPORTS --------------------
class TestReports:
    def test_saas_revenue(self, sa_headers):
        r = requests.get(f"{API}/admin/reports/saas-revenue",
                         headers=sa_headers, timeout=30)
        assert r.status_code == 200
        d = r.json()
        assert {"rows", "total_mrr", "range"} <= d.keys()
        for row in d["rows"]:
            assert {"plan_id", "plan_name", "monthly_price", "visibility",
                    "subscriptions", "mrr"} <= row.keys()

    def test_clinic_summary(self, sa_headers):
        r = requests.get(f"{API}/admin/reports/clinic-summary",
                         headers=sa_headers, timeout=30)
        assert r.status_code == 200
        d = r.json()
        assert {"total", "deleted", "by_subscription_status", "by_plan"} <= d.keys()
        assert isinstance(d["by_subscription_status"], dict)
        assert isinstance(d["by_plan"], list)

    def test_user_summary(self, sa_headers):
        r = requests.get(f"{API}/admin/reports/user-summary",
                         headers=sa_headers, timeout=30)
        assert r.status_code == 200
        d = r.json()
        assert {"total", "active", "inactive", "active_30d", "by_role"} <= d.keys()
        assert isinstance(d["by_role"], dict)

    def test_usage(self, sa_headers):
        r = requests.get(f"{API}/admin/reports/usage", headers=sa_headers,
                         params={"period": "30d"}, timeout=30)
        assert r.status_code == 200
        d = r.json()
        assert {"appointments", "patients_added", "doctors_added",
                "invoices", "range"} <= d.keys()

    def test_ai_usage(self, sa_headers):
        r = requests.get(f"{API}/admin/reports/ai-usage",
                         headers=sa_headers, timeout=30)
        assert r.status_code == 200
        d = r.json()
        assert {"enabled_clinics", "tokens_total"} <= d.keys()
        assert isinstance(d["enabled_clinics"], int)
        assert isinstance(d["tokens_total"], int)

    def test_renewals_report(self, sa_headers):
        r = requests.get(f"{API}/admin/reports/renewals",
                         headers=sa_headers, timeout=30)
        assert r.status_code == 200
        d = r.json()
        assert {"upcoming_7d", "upcoming_15d", "upcoming_30d",
                "overdue", "trials_ending"} <= d.keys()


# -------------------- RBAC --------------------
ALL_ENDPOINTS = [
    "/admin/dashboard-stats",
    "/admin/renewals?window=30",
    "/admin/charts/clinics-growth",
    "/admin/charts/revenue-trend",
    "/admin/charts/plan-distribution",
    "/admin/charts/status-distribution",
    "/admin/charts/appointment-volume",
    "/admin/charts/ai-usage",
    "/admin/reports/saas-revenue",
    "/admin/reports/clinic-summary",
    "/admin/reports/user-summary",
    "/admin/reports/usage",
    "/admin/reports/ai-usage",
    "/admin/reports/renewals",
]


class TestRBAC:
    @pytest.mark.parametrize("email", [
        "admin@sunrise.in", "anjali@sunrise.in",
        "reception@sunrise.in", "arjun@example.com",
    ])
    def test_non_super_admin_blocked(self, email):
        tok = _login(email)
        h = {"Authorization": f"Bearer {tok}"}
        for ep in ALL_ENDPOINTS:
            r = requests.get(f"{API}{ep}", headers=h, timeout=15)
            assert r.status_code == 403, f"{email} GET {ep} -> {r.status_code}"
