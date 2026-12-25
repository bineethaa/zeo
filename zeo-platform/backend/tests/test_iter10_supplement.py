"""Iter10 supplement: explicit PUT + test-connection coverage for clinic_admin
after permission fix. Reuses test_integrations_iter4 conventions.
"""
import os
import pytest
import requests

BASE_URL = (os.environ.get("REACT_APP_BACKEND_URL") or "https://healthcare-cms-4.preview.emergentagent.com").rstrip("/")
API = f"{BASE_URL}/api"


def _login(email, pw="password123"):
    r = requests.post(f"{API}/auth/login", json={"email": email, "password": pw}, timeout=20)
    assert r.status_code == 200, f"{email}: {r.status_code} {r.text}"
    return r.json()["token"]


def _h(t):
    return {"Authorization": f"Bearer {t}", "Content-Type": "application/json"}


@pytest.fixture(scope="module")
def tokens():
    return {
        "sunrise": _login("admin@sunrise.in"),
        "dental": _login("admin@citydental.in"),
        "doctor": _login("anjali@sunrise.in"),
        "reception": _login("reception@sunrise.in"),
        "patient": _login("arjun@example.com"),
    }


@pytest.mark.parametrize("who", ["sunrise", "dental"])
def test_full_clinic_lifecycle(tokens, who):
    """GET → POST → PUT → POST /test → DELETE for clinic_admin."""
    tok = tokens[who]
    # GET
    r = requests.get(f"{API}/integrations/clinic", headers=_h(tok), timeout=15)
    assert r.status_code == 200, r.text
    body = r.json()
    assert "settings" in body and "feature_gates" in body
    if not body["feature_gates"].get("clinic_payment_gateway"):
        pytest.skip(f"{who} plan does not allow payment gateway")

    name = f"TEST_Iter10_{who}_Stripe"
    # POST
    create = requests.post(f"{API}/integrations/clinic", headers=_h(tok), json={
        "provider_category": "payment", "provider_key": "stripe",
        "display_name": name, "is_enabled": True, "is_default": False, "mode": "test",
        "credentials": {"secret_key": "sk_test_SUPP", "publishable_key": "pk_test_supp",
                        "webhook_secret": "whsec_supp"},
        "public_config": {"account_label": f"{who} supp"},
    }, timeout=20)
    assert create.status_code == 200, create.text
    sid = create.json()["setting_id"]
    # Mask check
    assert create.json()["credentials"].get("secret_key") != "sk_test_SUPP"

    # PUT
    upd = requests.put(f"{API}/integrations/clinic/{sid}", headers=_h(tok), json={
        "provider_category": "payment", "provider_key": "stripe",
        "display_name": name + "_v2", "is_enabled": True, "mode": "test",
        "credentials": {"publishable_key": "pk_test_supp_v2"},
        "public_config": {"account_label": "v2"},
    }, timeout=20)
    assert upd.status_code == 200, upd.text
    assert upd.json()["display_name"].endswith("_v2")

    # POST /test
    tst = requests.post(f"{API}/integrations/test", headers=_h(tok),
                       json={"setting_id": sid}, timeout=20)
    assert tst.status_code == 200, tst.text
    assert tst.json()["status"] in ("success", "failed")

    # DELETE
    d = requests.delete(f"{API}/integrations/clinic/{sid}", headers=_h(tok), timeout=15)
    assert d.status_code == 200, d.text
    # Verify gone
    lst = requests.get(f"{API}/integrations/clinic", headers=_h(tok), timeout=15)
    assert all(s["setting_id"] != sid for s in lst.json()["settings"])


@pytest.mark.parametrize("role", ["doctor", "reception", "patient"])
def test_rbac_negatives_clinic(tokens, role):
    r = requests.get(f"{API}/integrations/clinic", headers=_h(tokens[role]), timeout=15)
    assert r.status_code == 403, f"{role}: {r.status_code}"
    r = requests.post(f"{API}/integrations/clinic", headers=_h(tokens[role]),
                     json={"provider_category": "payment", "provider_key": "stripe",
                           "credentials": {}}, timeout=15)
    assert r.status_code == 403


def test_clinic_admin_blocked_from_platform(tokens):
    r = requests.get(f"{API}/integrations/platform", headers=_h(tokens["sunrise"]), timeout=15)
    assert r.status_code == 403
    r = requests.post(f"{API}/integrations/platform", headers=_h(tokens["sunrise"]),
                     json={"provider_category": "payment", "provider_key": "stripe",
                           "credentials": {}}, timeout=15)
    assert r.status_code == 403
