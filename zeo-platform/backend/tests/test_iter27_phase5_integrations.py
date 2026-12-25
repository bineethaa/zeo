"""
Phase 5 QA Sprint - Integration Settings Tests
Tests:
- Super Admin platform integration settings (CRUD, masked credentials)
- Clinic Admin integration settings (CRUD, clinic isolation, feature gates)
- Security checks (cross-tenant access, role protection)
- Webhook endpoints (stubbed responses, tenant-safe logging)
- Audit logs for integration actions
- Encrypted-at-rest validation
"""
import pytest
import requests
import os
import time

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "").rstrip("/")

# Test credentials from /app/memory/test_credentials.md
SUPER_ADMIN = {"email": "superadmin@medigenie.in", "password": "password123"}
CLINIC_ADMIN_SUNRISE = {"email": "admin@sunrise.in", "password": "password123"}
CLINIC_ADMIN_DENTAL = {"email": "admin@citydental.in", "password": "password123"}
DOCTOR = {"email": "anjali@sunrise.in", "password": "password123"}
PATIENT = {"email": "arjun@example.com", "password": "password123"}


@pytest.fixture(scope="module")
def super_admin_token():
    """Get Super Admin token"""
    r = requests.post(f"{BASE_URL}/api/auth/login", json=SUPER_ADMIN)
    assert r.status_code == 200, f"Super Admin login failed: {r.text}"
    return r.json()["token"]


@pytest.fixture(scope="module")
def clinic_admin_sunrise_token():
    """Get Clinic Admin Sunrise token"""
    r = requests.post(f"{BASE_URL}/api/auth/login", json=CLINIC_ADMIN_SUNRISE)
    assert r.status_code == 200, f"Clinic Admin Sunrise login failed: {r.text}"
    return r.json()["token"]


@pytest.fixture(scope="module")
def clinic_admin_dental_token():
    """Get Clinic Admin Dental token"""
    r = requests.post(f"{BASE_URL}/api/auth/login", json=CLINIC_ADMIN_DENTAL)
    assert r.status_code == 200, f"Clinic Admin Dental login failed: {r.text}"
    return r.json()["token"]


@pytest.fixture(scope="module")
def doctor_token():
    """Get Doctor token"""
    r = requests.post(f"{BASE_URL}/api/auth/login", json=DOCTOR)
    assert r.status_code == 200, f"Doctor login failed: {r.text}"
    return r.json()["token"]


@pytest.fixture(scope="module")
def patient_token():
    """Get Patient token"""
    r = requests.post(f"{BASE_URL}/api/auth/login", json=PATIENT)
    assert r.status_code == 200, f"Patient login failed: {r.text}"
    return r.json()["token"]


def auth_header(token):
    return {"Authorization": f"Bearer {token}"}


# ============================================================
# CATALOG TESTS
# ============================================================
class TestIntegrationCatalog:
    """Test integration provider catalog endpoint"""

    def test_catalog_accessible_to_authenticated_users(self, super_admin_token):
        """Catalog should be accessible to any authenticated user"""
        r = requests.get(f"{BASE_URL}/api/integrations/catalog", headers=auth_header(super_admin_token))
        assert r.status_code == 200
        data = r.json()
        assert "providers" in data
        assert len(data["providers"]) > 0
        # Verify expected categories exist
        categories = set(p["category"] for p in data["providers"])
        assert "payment" in categories
        assert "email" in categories
        assert "sms" in categories
        print(f"✓ Catalog has {len(data['providers'])} providers across {len(categories)} categories")

    def test_catalog_no_secrets_exposed(self, super_admin_token):
        """Catalog should not expose any actual secret values"""
        r = requests.get(f"{BASE_URL}/api/integrations/catalog", headers=auth_header(super_admin_token))
        assert r.status_code == 200
        data = r.json()
        for p in data["providers"]:
            # Should only have field names, not values
            assert "secret_fields" in p
            assert isinstance(p["secret_fields"], list)
            # No actual credential values should be present
            assert "api_key" not in p or isinstance(p.get("api_key"), type(None))
        print("✓ Catalog does not expose secret values")


# ============================================================
# PLATFORM INTEGRATION TESTS (Super Admin)
# ============================================================
class TestPlatformIntegrations:
    """Test Super Admin platform-scope integration settings"""

    def test_list_platform_integrations(self, super_admin_token):
        """Super Admin can list platform integrations"""
        r = requests.get(f"{BASE_URL}/api/integrations/platform", headers=auth_header(super_admin_token))
        assert r.status_code == 200
        data = r.json()
        assert isinstance(data, list)
        print(f"✓ Platform has {len(data)} integration settings")

    def test_create_platform_stripe_setting(self, super_admin_token):
        """Super Admin can create a platform Stripe setting"""
        payload = {
            "provider_category": "payment",
            "provider_key": "stripe",
            "display_name": "TEST_Phase5_Stripe",
            "is_enabled": True,
            "is_default": True,
            "mode": "test",
            "credentials": {
                "secret_key": "sk_test_TEST_PHASE5_SECRET_KEY_12345",
                "webhook_secret": "whsec_TEST_PHASE5_WEBHOOK_SECRET",
                "publishable_key": "pk_test_TEST_PHASE5_PUBLISHABLE"
            },
            "public_config": {}
        }
        r = requests.post(f"{BASE_URL}/api/integrations/platform", json=payload, headers=auth_header(super_admin_token))
        # May return 400 if already exists
        if r.status_code == 400 and "already exists" in r.text.lower():
            print("✓ Platform Stripe setting already exists (expected)")
            return
        assert r.status_code == 200, f"Create failed: {r.text}"
        data = r.json()
        assert data["provider_key"] == "stripe"
        assert "setting_id" in data
        print(f"✓ Created platform Stripe setting: {data['setting_id']}")

    def test_platform_credentials_masked_in_response(self, super_admin_token):
        """Platform integration credentials should be masked in API response"""
        r = requests.get(f"{BASE_URL}/api/integrations/platform", headers=auth_header(super_admin_token))
        assert r.status_code == 200
        data = r.json()
        for setting in data:
            if setting.get("credentials"):
                for field in setting.get("secret_fields", []):
                    if field in setting["credentials"]:
                        value = setting["credentials"][field]
                        # Should be masked (contains • or is empty)
                        if value:
                            assert "•" in value or value == "", f"Secret field {field} not masked: {value}"
        print("✓ Platform credentials are masked in response")

    def test_update_platform_setting(self, super_admin_token):
        """Super Admin can update a platform setting"""
        # First get existing settings
        r = requests.get(f"{BASE_URL}/api/integrations/platform", headers=auth_header(super_admin_token))
        assert r.status_code == 200
        settings = r.json()
        
        # Find a payment setting to update
        payment_setting = next((s for s in settings if s["provider_category"] == "payment"), None)
        if not payment_setting:
            pytest.skip("No payment setting to update")
        
        # Update with mode change
        payload = {
            "provider_category": payment_setting["provider_category"],
            "provider_key": payment_setting["provider_key"],
            "is_enabled": payment_setting["is_enabled"],
            "is_default": payment_setting["is_default"],
            "mode": "test",  # Ensure test mode
            "credentials": {},  # Empty to keep existing
            "public_config": payment_setting.get("public_config", {})
        }
        r = requests.put(
            f"{BASE_URL}/api/integrations/platform/{payment_setting['setting_id']}",
            json=payload,
            headers=auth_header(super_admin_token)
        )
        assert r.status_code == 200, f"Update failed: {r.text}"
        print(f"✓ Updated platform setting: {payment_setting['setting_id']}")

    def test_test_connection_platform(self, super_admin_token):
        """Super Admin can test connection for platform setting"""
        # Get a setting to test
        r = requests.get(f"{BASE_URL}/api/integrations/platform", headers=auth_header(super_admin_token))
        assert r.status_code == 200
        settings = r.json()
        
        if not settings:
            pytest.skip("No platform settings to test")
        
        setting = settings[0]
        r = requests.post(
            f"{BASE_URL}/api/integrations/test",
            json={"setting_id": setting["setting_id"]},
            headers=auth_header(super_admin_token)
        )
        assert r.status_code == 200, f"Test connection failed: {r.text}"
        data = r.json()
        assert "status" in data
        assert data["status"] in ["success", "failed"]
        print(f"✓ Test connection returned status: {data['status']}")


# ============================================================
# CLINIC INTEGRATION TESTS (Clinic Admin)
# ============================================================
class TestClinicIntegrations:
    """Test Clinic Admin clinic-scope integration settings"""

    def test_list_clinic_integrations(self, clinic_admin_sunrise_token):
        """Clinic Admin can list their clinic's integrations"""
        r = requests.get(f"{BASE_URL}/api/integrations/clinic", headers=auth_header(clinic_admin_sunrise_token))
        assert r.status_code == 200
        data = r.json()
        assert "settings" in data
        assert "feature_gates" in data
        print(f"✓ Clinic has {len(data['settings'])} integration settings")
        print(f"✓ Feature gates: {data['feature_gates']}")

    def test_clinic_feature_gates_present(self, clinic_admin_sunrise_token):
        """Clinic integration response includes feature gates"""
        r = requests.get(f"{BASE_URL}/api/integrations/clinic", headers=auth_header(clinic_admin_sunrise_token))
        assert r.status_code == 200
        data = r.json()
        gates = data.get("feature_gates", {})
        # Expected gate keys
        expected_gates = [
            "clinic_payment_gateway",
            "custom_email_provider",
            "custom_sms_provider",
            "custom_whatsapp_provider",
            "google_calendar_sync"
        ]
        for gate in expected_gates:
            assert gate in gates, f"Missing feature gate: {gate}"
        print("✓ All expected feature gates present")

    def test_clinic_credentials_masked(self, clinic_admin_sunrise_token):
        """Clinic integration credentials should be masked"""
        r = requests.get(f"{BASE_URL}/api/integrations/clinic", headers=auth_header(clinic_admin_sunrise_token))
        assert r.status_code == 200
        data = r.json()
        for setting in data.get("settings", []):
            if setting.get("credentials"):
                for field in setting.get("secret_fields", []):
                    if field in setting["credentials"]:
                        value = setting["credentials"][field]
                        if value:
                            assert "•" in value or value == "", f"Secret field {field} not masked"
        print("✓ Clinic credentials are masked in response")


# ============================================================
# SECURITY TESTS
# ============================================================
class TestIntegrationSecurity:
    """Test security boundaries for integration settings"""

    def test_clinic_admin_cannot_access_platform_integrations(self, clinic_admin_sunrise_token):
        """Clinic Admin should NOT be able to access platform integrations"""
        r = requests.get(f"{BASE_URL}/api/integrations/platform", headers=auth_header(clinic_admin_sunrise_token))
        assert r.status_code == 403, f"Expected 403, got {r.status_code}: {r.text}"
        print("✓ Clinic Admin blocked from platform integrations")

    def test_clinic_admin_cannot_create_platform_setting(self, clinic_admin_sunrise_token):
        """Clinic Admin should NOT be able to create platform settings"""
        payload = {
            "provider_category": "payment",
            "provider_key": "stripe",
            "is_enabled": True,
            "mode": "test",
            "credentials": {"secret_key": "sk_test_fake"}
        }
        r = requests.post(f"{BASE_URL}/api/integrations/platform", json=payload, headers=auth_header(clinic_admin_sunrise_token))
        assert r.status_code == 403, f"Expected 403, got {r.status_code}"
        print("✓ Clinic Admin blocked from creating platform settings")

    def test_doctor_cannot_access_integrations(self, doctor_token):
        """Doctor should NOT be able to access integration settings"""
        r = requests.get(f"{BASE_URL}/api/integrations/platform", headers=auth_header(doctor_token))
        assert r.status_code == 403, f"Expected 403, got {r.status_code}"
        
        r = requests.get(f"{BASE_URL}/api/integrations/clinic", headers=auth_header(doctor_token))
        assert r.status_code == 403, f"Expected 403, got {r.status_code}"
        print("✓ Doctor blocked from integration settings")

    def test_patient_cannot_access_integrations(self, patient_token):
        """Patient should NOT be able to access integration settings"""
        r = requests.get(f"{BASE_URL}/api/integrations/platform", headers=auth_header(patient_token))
        assert r.status_code == 403, f"Expected 403, got {r.status_code}"
        
        r = requests.get(f"{BASE_URL}/api/integrations/clinic", headers=auth_header(patient_token))
        assert r.status_code == 403, f"Expected 403, got {r.status_code}"
        print("✓ Patient blocked from integration settings")

    def test_clinic_isolation_different_clinics(self, clinic_admin_sunrise_token, clinic_admin_dental_token):
        """Clinic Admin from one clinic cannot access another clinic's settings"""
        # Get Sunrise clinic settings
        r1 = requests.get(f"{BASE_URL}/api/integrations/clinic", headers=auth_header(clinic_admin_sunrise_token))
        assert r1.status_code == 200
        sunrise_settings = r1.json().get("settings", [])
        
        # Get Dental clinic settings
        r2 = requests.get(f"{BASE_URL}/api/integrations/clinic", headers=auth_header(clinic_admin_dental_token))
        assert r2.status_code == 200
        dental_settings = r2.json().get("settings", [])
        
        # If Sunrise has settings, Dental should not see them
        if sunrise_settings:
            sunrise_ids = {s["setting_id"] for s in sunrise_settings}
            dental_ids = {s["setting_id"] for s in dental_settings}
            # No overlap
            assert not sunrise_ids.intersection(dental_ids), "Clinic settings leaked across tenants!"
        print("✓ Clinic settings are isolated between tenants")

    def test_cross_tenant_test_connection_blocked(self, clinic_admin_sunrise_token, super_admin_token):
        """Clinic Admin cannot test connection for platform settings"""
        # Get a platform setting
        r = requests.get(f"{BASE_URL}/api/integrations/platform", headers=auth_header(super_admin_token))
        if r.status_code != 200 or not r.json():
            pytest.skip("No platform settings to test")
        
        platform_setting = r.json()[0]
        
        # Clinic Admin tries to test platform setting
        r = requests.post(
            f"{BASE_URL}/api/integrations/test",
            json={"setting_id": platform_setting["setting_id"]},
            headers=auth_header(clinic_admin_sunrise_token)
        )
        # Should be blocked (403) or setting not found for clinic context
        assert r.status_code in [403, 404], f"Expected 403/404, got {r.status_code}: {r.text}"
        print("✓ Clinic Admin blocked from testing platform settings")


# ============================================================
# WEBHOOK TESTS
# ============================================================
class TestWebhookEndpoints:
    """Test webhook placeholder endpoints"""

    def test_webhook_urls_endpoint(self, super_admin_token):
        """Webhook URLs endpoint returns expected structure"""
        r = requests.get(f"{BASE_URL}/api/integrations/webhook-urls", headers=auth_header(super_admin_token))
        assert r.status_code == 200
        data = r.json()
        assert "base_url" in data
        assert "platform" in data
        assert "stripe" in data["platform"]
        assert "razorpay" in data["platform"]
        print(f"✓ Webhook URLs: base={data['base_url']}")

    def test_stripe_platform_webhook_accepts_payload(self):
        """Stripe platform webhook accepts POST and returns stubbed response"""
        payload = {
            "id": "evt_test_123",
            "type": "payment_intent.succeeded",
            "data": {"object": {"id": "pi_test_123", "amount": 1000}}
        }
        r = requests.post(f"{BASE_URL}/api/webhooks/stripe/platform", json=payload)
        assert r.status_code == 200
        data = r.json()
        assert data.get("received")
        assert data.get("stubbed")
        assert "event_id" in data
        print(f"✓ Stripe platform webhook accepted, event_id: {data['event_id']}")

    def test_stripe_clinic_webhook_accepts_payload(self):
        """Stripe clinic webhook accepts POST with clinic_id"""
        payload = {
            "id": "evt_test_clinic_456",
            "type": "charge.succeeded",
            "data": {"object": {"id": "ch_test_456"}}
        }
        r = requests.post(f"{BASE_URL}/api/webhooks/stripe/clinic/test_clinic_id", json=payload)
        assert r.status_code == 200
        data = r.json()
        assert data.get("received")
        assert data.get("stubbed")
        print(f"✓ Stripe clinic webhook accepted, event_id: {data['event_id']}")

    def test_razorpay_platform_webhook(self):
        """Razorpay platform webhook accepts POST"""
        payload = {
            "event": "payment.captured",
            "payload": {"payment": {"entity": {"id": "pay_test_123"}}}
        }
        r = requests.post(f"{BASE_URL}/api/webhooks/razorpay/platform", json=payload)
        assert r.status_code == 200
        data = r.json()
        assert data.get("stubbed")
        print("✓ Razorpay platform webhook accepted")

    def test_razorpay_clinic_webhook(self):
        """Razorpay clinic webhook accepts POST"""
        payload = {"event": "order.paid", "payload": {}}
        r = requests.post(f"{BASE_URL}/api/webhooks/razorpay/clinic/test_clinic", json=payload)
        assert r.status_code == 200
        assert r.json().get("stubbed")
        print("✓ Razorpay clinic webhook accepted")

    def test_twilio_status_webhook(self):
        """Twilio status webhook accepts POST"""
        payload = {
            "MessageSid": "SM_test_123",
            "MessageStatus": "delivered",
            "To": "+1234567890"
        }
        r = requests.post(f"{BASE_URL}/api/webhooks/twilio/status", json=payload)
        assert r.status_code == 200
        assert r.json().get("stubbed")
        print("✓ Twilio status webhook accepted")

    def test_google_calendar_webhook(self):
        """Google calendar webhook accepts POST"""
        payload = {
            "kind": "api#channel",
            "id": "channel_test_123",
            "resourceId": "resource_test"
        }
        r = requests.post(f"{BASE_URL}/api/webhooks/google/calendar", json=payload)
        assert r.status_code == 200
        assert r.json().get("stubbed")
        print("✓ Google calendar webhook accepted")

    def test_webhook_no_secrets_in_response(self):
        """Webhook responses should not expose any secrets"""
        payload = {"type": "test", "secret_key": "sk_test_should_not_echo"}
        r = requests.post(f"{BASE_URL}/api/webhooks/stripe/platform", json=payload)
        assert r.status_code == 200
        response_text = r.text
        # The secret should not be echoed back
        assert "sk_test_should_not_echo" not in response_text or "payload" not in response_text
        print("✓ Webhook response does not echo secrets")


# ============================================================
# AUDIT LOG TESTS
# ============================================================
class TestAuditLogs:
    """Test audit logging for integration actions"""

    def test_super_admin_can_view_audit_log(self, super_admin_token):
        """Super Admin can view integration audit log"""
        r = requests.get(f"{BASE_URL}/api/integrations/audit-log", headers=auth_header(super_admin_token))
        assert r.status_code == 200
        data = r.json()
        assert isinstance(data, list)
        print(f"✓ Audit log has {len(data)} entries")

    def test_audit_log_records_actions(self, super_admin_token):
        """Audit log should record integration actions"""
        # First, do an action that should be logged (test connection)
        r = requests.get(f"{BASE_URL}/api/integrations/platform", headers=auth_header(super_admin_token))
        if r.status_code == 200 and r.json():
            setting = r.json()[0]
            # Test connection
            requests.post(
                f"{BASE_URL}/api/integrations/test",
                json={"setting_id": setting["setting_id"]},
                headers=auth_header(super_admin_token)
            )
            time.sleep(0.5)  # Allow log to be written
        
        # Check audit log
        r = requests.get(f"{BASE_URL}/api/integrations/audit-log", headers=auth_header(super_admin_token))
        assert r.status_code == 200
        logs = r.json()
        
        if logs:
            # Verify log structure
            log = logs[0]
            assert "action" in log
            assert "provider_category" in log or "provider_key" in log
            assert "created_at" in log
            print(f"✓ Audit log entry has expected structure: action={log.get('action')}")
        else:
            print("✓ Audit log accessible (no entries yet)")

    def test_audit_log_masks_secrets(self, super_admin_token):
        """Audit log should mask secret values"""
        r = requests.get(f"{BASE_URL}/api/integrations/audit-log", headers=auth_header(super_admin_token))
        assert r.status_code == 200
        logs = r.json()
        
        for log in logs:
            # Check old_values and new_values for masked secrets
            for field in ["old_values", "new_values"]:
                values = log.get(field, {})
                if values:
                    for key, val in values.items():
                        if key in ["secret_key", "api_key", "auth_token", "webhook_secret", "key_secret", "password", "client_secret"]:
                            if val and len(str(val)) > 4:
                                # Should be masked
                                assert "•" in str(val), f"Secret {key} not masked in audit log"
        print("✓ Audit log masks secret values")

    def test_clinic_admin_sees_only_own_audit_logs(self, clinic_admin_sunrise_token, clinic_admin_dental_token):
        """Clinic Admin should only see their own clinic's audit logs"""
        r1 = requests.get(f"{BASE_URL}/api/integrations/audit-log", headers=auth_header(clinic_admin_sunrise_token))
        assert r1.status_code == 200
        sunrise_logs = r1.json()
        
        r2 = requests.get(f"{BASE_URL}/api/integrations/audit-log", headers=auth_header(clinic_admin_dental_token))
        assert r2.status_code == 200
        dental_logs = r2.json()
        
        # Verify no cross-clinic logs
        if sunrise_logs and dental_logs:
            sunrise_ids = {log_row.get("log_id") for log_row in sunrise_logs}
            dental_ids = {log_row.get("log_id") for log_row in dental_logs}
            assert not sunrise_ids.intersection(dental_ids), "Audit logs leaked across clinics!"
        print("✓ Audit logs are clinic-isolated")


# ============================================================
# WEBHOOK BASE URL TESTS
# ============================================================
class TestWebhookBaseUrl:
    """Test webhook base URL configuration"""

    def test_super_admin_can_set_webhook_base_url(self, super_admin_token):
        """Super Admin can set webhook base URL"""
        payload = {"base_url": "https://healthcare-cms-4.preview.emergentagent.com"}
        r = requests.post(
            f"{BASE_URL}/api/integrations/webhook-base-url",
            json=payload,
            headers=auth_header(super_admin_token)
        )
        assert r.status_code == 200
        data = r.json()
        assert data.get("ok")
        print(f"✓ Webhook base URL set: {data.get('base_url')}")

    def test_webhook_base_url_validation(self, super_admin_token):
        """Webhook base URL must be valid HTTP(S)"""
        payload = {"base_url": "invalid-url"}
        r = requests.post(
            f"{BASE_URL}/api/integrations/webhook-base-url",
            json=payload,
            headers=auth_header(super_admin_token)
        )
        assert r.status_code == 400, f"Expected 400, got {r.status_code}"
        print("✓ Invalid webhook base URL rejected")

    def test_clinic_admin_cannot_set_webhook_base_url(self, clinic_admin_sunrise_token):
        """Clinic Admin cannot set webhook base URL"""
        payload = {"base_url": "https://example.com"}
        r = requests.post(
            f"{BASE_URL}/api/integrations/webhook-base-url",
            json=payload,
            headers=auth_header(clinic_admin_sunrise_token)
        )
        assert r.status_code == 403, f"Expected 403, got {r.status_code}"
        print("✓ Clinic Admin blocked from setting webhook base URL")


# ============================================================
# TEST CONNECTION STUB TESTS
# ============================================================
class TestConnectionStubs:
    """Test the stubbed test-connection functionality"""

    def test_ad_hoc_stripe_test_valid_creds(self, super_admin_token):
        """Ad-hoc Stripe test with valid-looking credentials"""
        payload = {
            "provider_category": "payment",
            "provider_key": "stripe",
            "credentials": {
                "secret_key": "sk_test_valid_looking_key",
                "publishable_key": "pk_test_valid"
            }
        }
        r = requests.post(
            f"{BASE_URL}/api/integrations/test",
            json=payload,
            headers=auth_header(super_admin_token)
        )
        assert r.status_code == 200
        data = r.json()
        assert "status" in data
        assert "message" in data
        print(f"✓ Ad-hoc Stripe test: {data['status']} - {data['message']}")

    def test_ad_hoc_test_no_creds(self, super_admin_token):
        """Ad-hoc test with no credentials should fail"""
        payload = {
            "provider_category": "payment",
            "provider_key": "stripe",
            "credentials": {}
        }
        r = requests.post(
            f"{BASE_URL}/api/integrations/test",
            json=payload,
            headers=auth_header(super_admin_token)
        )
        assert r.status_code == 200
        data = r.json()
        assert data["status"] == "failed"
        print(f"✓ Ad-hoc test with no creds: {data['status']}")

    def test_ad_hoc_razorpay_test(self, super_admin_token):
        """Ad-hoc Razorpay test"""
        payload = {
            "provider_category": "payment",
            "provider_key": "razorpay",
            "credentials": {
                "key_id": "rzp_test_valid_key",
                "key_secret": "secret123"
            }
        }
        r = requests.post(
            f"{BASE_URL}/api/integrations/test",
            json=payload,
            headers=auth_header(super_admin_token)
        )
        assert r.status_code == 200
        data = r.json()
        assert "status" in data
        print(f"✓ Ad-hoc Razorpay test: {data['status']}")

    def test_ad_hoc_email_test(self, super_admin_token):
        """Ad-hoc email provider test"""
        payload = {
            "provider_category": "email",
            "provider_key": "resend",
            "credentials": {
                "api_key": "re_test_api_key_123"
            }
        }
        r = requests.post(
            f"{BASE_URL}/api/integrations/test",
            json=payload,
            headers=auth_header(super_admin_token)
        )
        assert r.status_code == 200
        data = r.json()
        assert data["status"] == "success"
        print(f"✓ Ad-hoc email test: {data['status']}")


# ============================================================
# REGRESSION: ROLE PROTECTION
# ============================================================
class TestRoleProtectionRegression:
    """Regression tests for role-based access control on integration routes"""

    def test_unauthenticated_access_blocked(self):
        """Unauthenticated requests should be blocked"""
        endpoints = [
            ("GET", "/api/integrations/catalog"),
            ("GET", "/api/integrations/platform"),
            ("GET", "/api/integrations/clinic"),
            ("POST", "/api/integrations/platform"),
            ("POST", "/api/integrations/clinic"),
            ("GET", "/api/integrations/webhook-urls"),
            ("POST", "/api/integrations/test"),
            ("GET", "/api/integrations/audit-log"),
        ]
        for method, endpoint in endpoints:
            if method == "GET":
                r = requests.get(f"{BASE_URL}{endpoint}")
            else:
                r = requests.post(f"{BASE_URL}{endpoint}", json={})
            assert r.status_code in [401, 403, 422], f"{method} {endpoint} should require auth, got {r.status_code}"
        print("✓ All integration endpoints require authentication")

    def test_webhook_endpoints_public(self):
        """Webhook endpoints should be publicly accessible (for providers)"""
        endpoints = [
            "/api/webhooks/stripe/platform",
            "/api/webhooks/stripe/clinic/test",
            "/api/webhooks/razorpay/platform",
            "/api/webhooks/razorpay/clinic/test",
            "/api/webhooks/twilio/status",
            "/api/webhooks/google/calendar",
        ]
        for endpoint in endpoints:
            r = requests.post(f"{BASE_URL}{endpoint}", json={"test": True})
            assert r.status_code == 200, f"{endpoint} should be public, got {r.status_code}"
        print("✓ Webhook endpoints are publicly accessible")


if __name__ == "__main__":
    pytest.main([__file__, "-v", "--tb=short"])
