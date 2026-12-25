"""Iteration 4 — Integrations layer backend tests.

Covers:
  - Catalog
  - Platform CRUD (Super Admin) with masking + Fernet-at-rest
  - Clinic CRUD with feature gating
  - RBAC negative cases
  - Cross-tenant isolation
  - Test connection (stub) + audit log
  - Webhook URLs + base URL override
  - Webhook receivers
"""
import os
import time
import pytest
import requests
from pymongo import MongoClient

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "https://healthcare-cms-4.preview.emergentagent.com").rstrip("/")
API = f"{BASE_URL}/api"

# Direct mongo handle for at-rest checks
MONGO_URL = os.environ.get("MONGO_URL", "mongodb://localhost:27017")
DB_NAME = os.environ.get("DB_NAME", "test_database")
mongo = MongoClient(MONGO_URL)[DB_NAME]


def _login(email, password):
    last_response = None
    for _ in range(5):
        r = requests.post(f"{API}/auth/login", json={"email": email, "password": password}, timeout=20)
        last_response = r
        if r.status_code == 429:
            retry_after = r.headers.get("Retry-After")
            try:
                wait_s = max(1, min(int(retry_after), 3)) if retry_after else 1
            except ValueError:
                wait_s = 1
            time.sleep(wait_s)
            continue
        assert r.status_code == 200, f"login failed for {email}: {r.status_code} {r.text}"
        return r.json()["token"]
    assert last_response is not None
    assert last_response.status_code == 200, f"login failed for {email}: {last_response.status_code} {last_response.text}"
    return last_response.json()["token"]


def _h(tok):
    return {"Authorization": f"Bearer {tok}", "Content-Type": "application/json"}


# -------- fixtures --------
@pytest.fixture(scope="module")
def tokens(test_user_password):
    return {
        "super": _login("superadmin@medigenie.in", test_user_password),
        "sunrise_admin": _login("admin@sunrise.in", test_user_password),
        "dental_admin": _login("admin@citydental.in", test_user_password),
        "doctor": _login("anjali@sunrise.in", test_user_password),
        "reception": _login("reception@sunrise.in", test_user_password),
        "patient": _login("arjun@example.com", test_user_password),
    }


@pytest.fixture(scope="module", autouse=True)
def cleanup():
    yield
    # Remove TEST_ marker settings
    mongo.integration_settings.delete_many({"display_name": {"$regex": "^TEST_"}})


# -------- 1. CATALOG --------
class TestCatalog:
    def test_catalog_requires_auth(self):
        r = requests.get(f"{API}/integrations/catalog", timeout=15)
        assert r.status_code in (401, 403)

    def test_catalog_shape(self, tokens):
        r = requests.get(f"{API}/integrations/catalog", headers=_h(tokens["super"]), timeout=15)
        assert r.status_code == 200
        data = r.json()
        assert "providers" in data
        cats = {(p["category"], p["provider_key"]) for p in data["providers"]}
        # required entries
        for need in [("payment", "stripe"), ("payment", "razorpay"),
                     ("email", "resend"), ("email", "sendgrid"),
                     ("sms", "twilio_sms"), ("whatsapp", "twilio_whatsapp"),
                     ("google", "google_oauth"), ("ai", "openai")]:
            assert need in cats, f"missing {need} in catalog"
        # field shape
        for p in data["providers"]:
            assert "secret_fields" in p and "public_fields" in p


# -------- 2. PLATFORM CRUD --------
class TestPlatformCrud:
    SETTING_ID = None

    def test_super_admin_create_stripe(self, tokens, test_platform_secret_value):
        # Clean any previous stripe platform
        mongo.integration_settings.delete_many({"owner_type": "platform", "provider_key": "stripe"})
        payload = {
            "provider_category": "payment",
            "provider_key": "stripe",
            "display_name": "TEST_PlatformStripe",
            "is_enabled": True, "is_default": True, "mode": "test",
            "credentials": {"secret_key": test_platform_secret_value,
                            "publishable_key": "pk_test_pub", "webhook_secret": "whsec_x"},
            "public_config": {"account_label": "Platform Stripe"},
        }
        r = requests.post(f"{API}/integrations/platform", headers=_h(tokens["super"]),
                          json=payload, timeout=20)
        assert r.status_code == 200, r.text
        data = r.json()
        TestPlatformCrud.SETTING_ID = data["setting_id"]
        # Masking check — secret should not be plaintext
        sk_returned = data["credentials"].get("secret_key", "")
        assert test_platform_secret_value not in sk_returned

    def test_fernet_at_rest(self, tokens, test_platform_secret_value):
        assert TestPlatformCrud.SETTING_ID is not None
        doc = mongo.integration_settings.find_one({"setting_id": TestPlatformCrud.SETTING_ID})
        assert doc is not None
        enc = doc.get("encrypted_credentials")
        assert enc is not None
        assert test_platform_secret_value not in (enc or "")  # NOT plaintext
        assert isinstance(enc, str) and len(enc) > 30  # Looks like Fernet base64 blob

    def test_list_platform(self, tokens):
        r = requests.get(f"{API}/integrations/platform", headers=_h(tokens["super"]), timeout=15)
        assert r.status_code == 200
        rows = r.json()
        assert any(r0["setting_id"] == TestPlatformCrud.SETTING_ID for r0 in rows)

    def test_update_platform(self, tokens):
        payload = {
            "provider_category": "payment", "provider_key": "stripe",
            "display_name": "TEST_PlatformStripe_v2",
            "is_enabled": True, "is_default": True, "mode": "live",
            "credentials": {"publishable_key": "pk_test_pub_v2"},  # secret intentionally omitted
            "public_config": {"account_label": "Platform Stripe v2"},
        }
        r = requests.put(f"{API}/integrations/platform/{TestPlatformCrud.SETTING_ID}",
                         headers=_h(tokens["super"]), json=payload, timeout=20)
        assert r.status_code == 200, r.text
        data = r.json()
        assert data["display_name"] == "TEST_PlatformStripe_v2"
        assert data["mode"] == "live"

    def test_clinic_admin_cannot_touch_platform(self, tokens):
        # GET
        r = requests.get(f"{API}/integrations/platform", headers=_h(tokens["sunrise_admin"]), timeout=15)
        assert r.status_code == 403
        # PUT
        r = requests.put(f"{API}/integrations/platform/{TestPlatformCrud.SETTING_ID}",
                        headers=_h(tokens["sunrise_admin"]),
                        json={"provider_category": "payment", "provider_key": "stripe",
                              "credentials": {}}, timeout=15)
        assert r.status_code == 403
        # POST
        r = requests.post(f"{API}/integrations/platform", headers=_h(tokens["sunrise_admin"]),
                          json={"provider_category": "email", "provider_key": "resend",
                                "credentials": {}}, timeout=15)
        assert r.status_code == 403
        # DELETE
        r = requests.delete(f"{API}/integrations/platform/{TestPlatformCrud.SETTING_ID}",
                            headers=_h(tokens["sunrise_admin"]), timeout=15)
        assert r.status_code == 403


# -------- 3. RBAC NEGATIVE --------
class TestRbacNegative:
    @pytest.mark.parametrize("role", ["doctor", "reception", "patient"])
    def test_role_blocked_from_platform(self, tokens, role):
        r = requests.get(f"{API}/integrations/platform", headers=_h(tokens[role]), timeout=15)
        assert r.status_code == 403, f"{role} got {r.status_code}"

    @pytest.mark.parametrize("role", ["doctor", "reception", "patient"])
    def test_role_blocked_from_clinic(self, tokens, role):
        r = requests.get(f"{API}/integrations/clinic", headers=_h(tokens[role]), timeout=15)
        assert r.status_code == 403, f"{role} got {r.status_code}"


# -------- 4. CLINIC CRUD + gating + isolation --------
class TestClinicCrud:
    SUNRISE_SETTING_ID = None
    DENTAL_SETTING_ID = None
    SUNRISE_GATES = None

    def test_list_clinic_returns_feature_gates(self, tokens):
        r = requests.get(f"{API}/integrations/clinic", headers=_h(tokens["sunrise_admin"]), timeout=15)
        assert r.status_code == 200
        data = r.json()
        assert "settings" in data and "feature_gates" in data
        gates = data["feature_gates"]
        for key in ["clinic_payment_gateway", "custom_email_provider",
                    "custom_sms_provider", "custom_whatsapp_provider", "google_calendar_sync"]:
            assert key in gates and isinstance(gates[key], bool)
        TestClinicCrud.SUNRISE_GATES = gates

    def test_create_clinic_setting_or_gate_blocks(self, tokens):
        gates = TestClinicCrud.SUNRISE_GATES or {}
        payload = {
            "provider_category": "payment", "provider_key": "stripe",
            "display_name": "TEST_SunriseStripe",
            "is_enabled": True, "is_default": True, "mode": "test",
            "credentials": {"secret_key": "sk_test_CLINIC_SECRET", "publishable_key": "pk_test_c",
                            "webhook_secret": "whsec_c"},
            "public_config": {"account_label": "Sunrise Patient Payments"},
        }
        # Clean
        mongo.integration_settings.delete_many({"owner_type": "clinic", "display_name": "TEST_SunriseStripe"})
        r = requests.post(f"{API}/integrations/clinic", headers=_h(tokens["sunrise_admin"]),
                          json=payload, timeout=20)
        if gates.get("clinic_payment_gateway"):
            assert r.status_code == 200, r.text
            data = r.json()
            TestClinicCrud.SUNRISE_SETTING_ID = data["setting_id"]
            # secret masking
            assert data["credentials"].get("secret_key") != "sk_test_CLINIC_SECRET"
        else:
            assert r.status_code == 403
            assert "plan does not include" in r.text.lower() or "upgrade" in r.text.lower()

    def test_plan_gate_blocks_unsupported_category(self, tokens):
        gates = TestClinicCrud.SUNRISE_GATES or {}
        # Find any category that is locked, attempt to POST → expect 403
        category_to_feature = {"email": "custom_email_provider",
                               "sms": "custom_sms_provider",
                               "whatsapp": "custom_whatsapp_provider",
                               "payment": "clinic_payment_gateway",
                               "google": "google_calendar_sync"}
        locked = None
        for cat, feat in category_to_feature.items():
            if gates.get(feat) is False:
                locked = cat
                break
        if not locked:
            pytest.skip("All clinic categories unlocked on current plan; gate cannot be exercised.")
        provider_map = {"email": "resend", "sms": "twilio_sms", "whatsapp": "twilio_whatsapp",
                        "payment": "stripe", "google": "google_oauth"}
        payload = {"provider_category": locked, "provider_key": provider_map[locked],
                   "display_name": f"TEST_Locked_{locked}",
                   "credentials": {"api_key": "x", "secret_key": "x", "publishable_key": "y",
                                   "auth_token": "y", "account_sid": "ACxxx", "client_id": "x",
                                   "client_secret": "y"}}
        r = requests.post(f"{API}/integrations/clinic", headers=_h(tokens["sunrise_admin"]),
                          json=payload, timeout=20)
        assert r.status_code == 403, f"expected 403 for locked={locked}, got {r.status_code} {r.text}"
        assert "plan" in r.text.lower() or "upgrade" in r.text.lower()

    def test_cross_tenant_isolation(self, tokens):
        gates_dental = requests.get(f"{API}/integrations/clinic",
                                    headers=_h(tokens["dental_admin"]), timeout=15).json()["feature_gates"]
        if not gates_dental.get("clinic_payment_gateway"):
            pytest.skip("Dental clinic plan doesn't unlock payment gateway; cannot create cross-tenant fixture.")
        # Create as dental
        mongo.integration_settings.delete_many({"owner_type": "clinic", "display_name": "TEST_DentalStripe"})
        payload = {"provider_category": "payment", "provider_key": "stripe",
                   "display_name": "TEST_DentalStripe", "is_enabled": True, "mode": "test",
                   "credentials": {"secret_key": "sk_test_DENTAL", "publishable_key": "pk_test_d",
                                   "webhook_secret": "w"}, "public_config": {}}
        r = requests.post(f"{API}/integrations/clinic", headers=_h(tokens["dental_admin"]),
                          json=payload, timeout=20)
        assert r.status_code == 200, r.text
        dental_sid = r.json()["setting_id"]
        TestClinicCrud.DENTAL_SETTING_ID = dental_sid
        # Sunrise admin tries to PUT/DELETE → should be 404 or 403
        r = requests.put(f"{API}/integrations/clinic/{dental_sid}",
                        headers=_h(tokens["sunrise_admin"]),
                        json={"provider_category": "payment", "provider_key": "stripe",
                              "credentials": {}}, timeout=15)
        assert r.status_code in (403, 404), f"cross-tenant PUT got {r.status_code}"
        r = requests.delete(f"{API}/integrations/clinic/{dental_sid}",
                            headers=_h(tokens["sunrise_admin"]), timeout=15)
        assert r.status_code in (403, 404), f"cross-tenant DELETE got {r.status_code}"
        # Sunrise list should NOT include dental's id
        r = requests.get(f"{API}/integrations/clinic", headers=_h(tokens["sunrise_admin"]), timeout=15)
        assert all(s["setting_id"] != dental_sid for s in r.json()["settings"])


# -------- 5. TEST CONNECTION + AUDIT --------
class TestConnAndAudit:
    def test_test_connection_via_setting_id(self, tokens):
        sid = TestPlatformCrud.SETTING_ID
        if not sid:
            pytest.skip("no platform stripe to test")
        r = requests.post(f"{API}/integrations/test", headers=_h(tokens["super"]),
                          json={"setting_id": sid}, timeout=20)
        assert r.status_code == 200, r.text
        data = r.json()
        assert data["status"] in ("success", "failed")
        # Verify last_tested_at + last_test_status persisted
        r2 = requests.get(f"{API}/integrations/platform", headers=_h(tokens["super"]), timeout=15)
        doc = next((x for x in r2.json() if x["setting_id"] == sid), None)
        assert doc and doc["last_tested_at"] and doc["last_test_status"]

    def test_test_connection_ad_hoc(self, tokens):
        r = requests.post(f"{API}/integrations/test", headers=_h(tokens["super"]),
                          json={"provider_category": "payment", "provider_key": "stripe",
                                "credentials": {"secret_key": "sk_test_xx", "publishable_key": "pk_test_y"}},
                          timeout=15)
        assert r.status_code == 200
        assert r.json()["status"] in ("success", "failed")

    def test_audit_log_super_sees_entries(self, tokens):
        r = requests.get(f"{API}/integrations/audit-log", headers=_h(tokens["super"]), timeout=15)
        assert r.status_code == 200
        rows = r.json()
        assert isinstance(rows, list) and len(rows) > 0
        sample = rows[0]
        for key in ["actor_user_id", "owner_type", "provider_category", "provider_key", "action", "created_at"]:
            assert key in sample

    def test_audit_log_clinic_scoped(self, tokens):
        r = requests.get(f"{API}/integrations/audit-log", headers=_h(tokens["sunrise_admin"]), timeout=15)
        assert r.status_code == 200
        rows = r.json()
        # All rows must have either no clinic_id (platform) excluded OR sunrise clinic_id
        # Sunrise should see only their own clinic entries
        sunrise_user = mongo.users.find_one({"email": "admin@sunrise.in"})
        sunrise_cid = sunrise_user["clinic_id"]
        for r0 in rows:
            assert r0.get("clinic_id") == sunrise_cid, f"leak: {r0}"


# -------- 6. WEBHOOK URLS + base URL override --------
class TestWebhooks:
    def test_webhook_urls_super(self, tokens):
        r = requests.get(f"{API}/integrations/webhook-urls", headers=_h(tokens["super"]), timeout=15)
        assert r.status_code == 200
        d = r.json()
        assert "base_url" in d
        assert "stripe" in d["platform"] and "razorpay" in d["platform"]
        assert "twilio_status" in d["communications"]
        assert "calendar" in d["google"]

    def test_webhook_urls_clinic_has_clinic_block(self, tokens):
        r = requests.get(f"{API}/integrations/webhook-urls", headers=_h(tokens["sunrise_admin"]), timeout=15)
        assert r.status_code == 200
        d = r.json()
        assert "clinic" in d
        sunrise_cid = mongo.users.find_one({"email": "admin@sunrise.in"})["clinic_id"]
        assert sunrise_cid in d["clinic"]["stripe"]
        assert sunrise_cid in d["clinic"]["razorpay"]

    def test_set_webhook_base_url_super(self, tokens):
        # Snapshot existing
        prev = mongo.integration_settings.find_one({"provider_key": "webhook_base"}, {"_id": 0})
        new_url = "https://healthcare-cms-4.preview.emergentagent.com"
        r = requests.post(f"{API}/integrations/webhook-base-url", headers=_h(tokens["super"]),
                          json={"base_url": new_url}, timeout=15)
        assert r.status_code == 200, r.text
        # Confirm reflected
        r2 = requests.get(f"{API}/integrations/webhook-urls", headers=_h(tokens["super"]), timeout=15)
        assert r2.json()["base_url"].startswith(new_url)
        # Restore if needed
        if prev and prev.get("public_config", {}).get("base_url"):
            requests.post(f"{API}/integrations/webhook-base-url", headers=_h(tokens["super"]),
                          json={"base_url": prev["public_config"]["base_url"]}, timeout=15)

    def test_set_webhook_base_url_invalid(self, tokens):
        r = requests.post(f"{API}/integrations/webhook-base-url", headers=_h(tokens["super"]),
                          json={"base_url": "not-a-url"}, timeout=15)
        assert r.status_code == 400

    def test_set_webhook_base_url_non_super_blocked(self, tokens):
        r = requests.post(f"{API}/integrations/webhook-base-url", headers=_h(tokens["sunrise_admin"]),
                          json={"base_url": "https://x.example.com"}, timeout=15)
        assert r.status_code == 403

    @pytest.mark.parametrize("path", [
        "/webhooks/stripe/platform", "/webhooks/razorpay/platform",
        "/webhooks/twilio/status", "/webhooks/google/calendar",
    ])
    def test_webhook_receivers_respond(self, path):
        r = requests.post(f"{API}{path}", json={"id": "evt_test_1", "type": "ping"}, timeout=15)
        assert r.status_code in (200, 202), f"{path}: {r.status_code} {r.text}"
        data = r.json()
        assert data.get("received") is True

    def test_clinic_webhook_receivers(self, tokens):
        cid = mongo.users.find_one({"email": "admin@sunrise.in"})["clinic_id"]
        for prov in ("stripe", "razorpay"):
            r = requests.post(f"{API}/webhooks/{prov}/clinic/{cid}",
                              json={"id": "evt_test_clinic", "type": "ping"}, timeout=15)
            assert r.status_code in (200, 202), r.text
        # Verify webhook_events row created
        ev = mongo.webhook_events.find_one({"event_id": "evt_test_clinic"})
        assert ev is not None and ev["owner_id"] == cid


# -------- 7. PLATFORM DELETE (last so it doesn't blow up other tests) --------
class TestZDelete:
    def test_delete_platform(self, tokens):
        sid = TestPlatformCrud.SETTING_ID
        if not sid:
            pytest.skip()
        r = requests.delete(f"{API}/integrations/platform/{sid}",
                            headers=_h(tokens["super"]), timeout=15)
        assert r.status_code == 200, r.text
        # Verify gone
        r2 = requests.get(f"{API}/integrations/platform", headers=_h(tokens["super"]), timeout=15)
        assert all(x["setting_id"] != sid for x in r2.json())

    def test_delete_dental_setting(self, tokens):
        sid = TestClinicCrud.DENTAL_SETTING_ID
        if not sid:
            pytest.skip()
        r = requests.delete(f"{API}/integrations/clinic/{sid}",
                            headers=_h(tokens["dental_admin"]), timeout=15)
        assert r.status_code == 200, r.text

    def test_delete_sunrise_setting(self, tokens):
        sid = TestClinicCrud.SUNRISE_SETTING_ID
        if not sid:
            pytest.skip()
        r = requests.delete(f"{API}/integrations/clinic/{sid}",
                            headers=_h(tokens["sunrise_admin"]), timeout=15)
        assert r.status_code == 200, r.text
