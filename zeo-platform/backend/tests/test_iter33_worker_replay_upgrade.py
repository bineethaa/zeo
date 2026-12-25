"""Regression tests for iteration 33: async calendar sync worker, webhook
replay dashboard, per-doctor iCal subscription, and Clinic Admin
subscription self-upgrade (with tenant isolation)."""
import os
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "https://healthcare-cms-4.preview.emergentagent.com").rstrip("/")
API = f"{BASE_URL}/api"
PASSWORD = "MediGenie@Test2026!"


def _login(email):
    r = requests.post(f"{API}/auth/login", json={"email": email, "password": PASSWORD})
    r.raise_for_status()
    return r.json()["token"]


@pytest.fixture(scope="module")
def clinicadmin1_token():
    return _login("clinicadmin1@medigenie.in")


@pytest.fixture(scope="module")
def clinicadmin2_token():
    return _login("clinicadmin2@medigenie.in")


@pytest.fixture(scope="module")
def superadmin_token():
    return _login("superadmin1@medigenie.in")


def _clinic_id(token):
    r = requests.get(f"{API}/auth/me", headers={"Authorization": f"Bearer {token}"})
    r.raise_for_status()
    return r.json()["clinic_id"]


class TestSelfUpgradePlans:
    def test_plans_catalog_hides_private_plans(self, clinicadmin1_token):
        r = requests.get(f"{API}/subscriptions/plans", headers={"Authorization": f"Bearer {clinicadmin1_token}"})
        assert r.status_code == 200
        names = [p["name"] for p in r.json()]
        assert "Legacy (Internal)" not in names
        assert "Enterprise" not in names  # private/sales-assisted tier
        assert any(n in names for n in ("Starter", "Growth", "Pro"))

    def test_clinic_admin_cannot_view_other_clinic_subscription(self, clinicadmin1_token, clinicadmin2_token):
        other_clinic_id = _clinic_id(clinicadmin2_token)
        r = requests.get(
            f"{API}/subscriptions/clinic/{other_clinic_id}",
            headers={"Authorization": f"Bearer {clinicadmin1_token}"},
        )
        assert r.status_code == 403

    def test_clinic_admin_cannot_change_other_clinic_plan(self, clinicadmin1_token, clinicadmin2_token):
        other_clinic_id = _clinic_id(clinicadmin2_token)
        r = requests.post(
            f"{API}/subscriptions/clinic/{other_clinic_id}/change-plan",
            headers={"Authorization": f"Bearer {clinicadmin1_token}"},
            json={"plan_id": "plan_does_not_matter", "reason": "malicious attempt"},
        )
        assert r.status_code == 403

    def test_clinic_admin_can_view_own_subscription(self, clinicadmin1_token):
        own_clinic_id = _clinic_id(clinicadmin1_token)
        r = requests.get(
            f"{API}/subscriptions/clinic/{own_clinic_id}",
            headers={"Authorization": f"Bearer {clinicadmin1_token}"},
        )
        assert r.status_code == 200
        assert r.json().get("plan") is not None


class TestWebhookReplayDashboard:
    def test_non_super_admin_forbidden(self, clinicadmin1_token):
        r = requests.get(f"{API}/admin/webhooks/events", headers={"Authorization": f"Bearer {clinicadmin1_token}"})
        assert r.status_code == 403

    def test_super_admin_can_list_events(self, superadmin_token):
        r = requests.get(f"{API}/admin/webhooks/events", headers={"Authorization": f"Bearer {superadmin_token}"})
        assert r.status_code == 200
        assert isinstance(r.json(), list)

    def test_replay_nonexistent_event_404(self, superadmin_token):
        r = requests.post(
            f"{API}/admin/webhooks/events/whev_doesnotexist/replay",
            headers={"Authorization": f"Bearer {superadmin_token}"},
        )
        assert r.status_code == 404


class TestDoctorIcalSubscription:
    def test_wrong_token_returns_404(self):
        r = requests.get(f"{API}/public/calendar/doc_nonexistent/wrongtoken.ics")
        assert r.status_code == 404

    def test_doctor_can_fetch_own_token(self, clinicadmin1_token):
        # Use an existing doctor in clinic A via the doctors list.
        r = requests.get(f"{API}/clinic/doctors-x", headers={"Authorization": f"Bearer {clinicadmin1_token}"})
        assert r.status_code == 200
        doctors = r.json()
        if not doctors:
            pytest.skip("No doctors seeded for clinic A")
        doctor_id = doctors[0]["doctor_id"]
        r2 = requests.get(
            f"{API}/clinic/doctors-x/{doctor_id}/ical-token",
            headers={"Authorization": f"Bearer {clinicadmin1_token}"},
        )
        assert r2.status_code == 200
        assert "feed_path" in r2.json()
        # The generated feed URL must be publicly fetchable without auth.
        feed_resp = requests.get(f"{BASE_URL}{r2.json()['feed_path']}")
        assert feed_resp.status_code == 200
        assert "BEGIN:VCALENDAR" in feed_resp.text
