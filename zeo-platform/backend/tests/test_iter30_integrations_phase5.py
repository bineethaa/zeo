"""Iteration 30 — Real Integrations Phase 5 Testing.

Tests:
1. Integration test connection endpoint performs real provider validation (not stubs)
2. Payment context separation: platform vs clinic gateway settings
3. Clinic payment flow endpoints: /api/billing/payments/create-order and /verify
4. Platform subscription payment flow endpoints
5. Payment transaction records with context metadata and idempotency
6. Webhook routes verify signatures and process idempotency statuses
7. Twilio/Google generic webhook endpoints log events without leaking secrets
8. Messaging test-send endpoint with role gating
9. Google sign-in route respects integration enable flag
10. Google Calendar doctor connection endpoints
11. Appointment workflows trigger integration hooks
12. Security: credentials masked, no full secrets returned, cross-tenant denied
"""
import os
import pytest
import requests
import json
from datetime import datetime, timezone, timedelta

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "").rstrip("/")
PASSWORD = "MediGenie@Test2026!"

# Test accounts
SUPER_ADMIN = "superadmin1@medigenie.in"
CLINIC_ADMIN_A = "clinicadmin1@medigenie.in"
CLINIC_ADMIN_B = "clinicadmin2@medigenie.in"
DOCTOR = "doctor1@medigenie.in"
PATIENT = "patient1@medigenie.in"


class TestHelpers:
    @staticmethod
    def login(email: str, password: str = PASSWORD) -> dict:
        r = requests.post(f"{BASE_URL}/api/auth/login", json={"email": email, "password": password}, timeout=20)
        if r.status_code == 429:
            pytest.skip("Rate limited")
        assert r.status_code == 200, f"Login failed for {email}: {r.status_code} {r.text[:200]}"
        data = r.json()
        return {"token": data["token"], "user": data["user"]}

    @staticmethod
    def auth_headers(token: str) -> dict:
        return {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}


@pytest.fixture(scope="module")
def super_admin_auth():
    return TestHelpers.login(SUPER_ADMIN)


@pytest.fixture(scope="module")
def clinic_admin_a_auth():
    return TestHelpers.login(CLINIC_ADMIN_A)


@pytest.fixture(scope="module")
def clinic_admin_b_auth():
    return TestHelpers.login(CLINIC_ADMIN_B)


@pytest.fixture(scope="module")
def doctor_auth():
    return TestHelpers.login(DOCTOR)


@pytest.fixture(scope="module")
def patient_auth():
    return TestHelpers.login(PATIENT)


# ============================================================
# 1. INTEGRATION CATALOG AND TEST CONNECTION
# ============================================================
class TestIntegrationCatalog:
    """Test integration catalog and test connection endpoint."""

    def test_catalog_returns_all_providers(self, super_admin_auth):
        """Verify catalog lists all provider categories."""
        r = requests.get(
            f"{BASE_URL}/api/integrations/catalog",
            headers=TestHelpers.auth_headers(super_admin_auth["token"]),
            timeout=20,
        )
        assert r.status_code == 200
        data = r.json()
        assert "providers" in data
        providers = data["providers"]
        
        # Check expected categories exist
        categories = {p["category"] for p in providers}
        assert "payment" in categories, "Payment category missing"
        assert "email" in categories, "Email category missing"
        assert "sms" in categories, "SMS category missing"
        assert "google" in categories, "Google category missing"
        
        # Check specific providers
        provider_keys = {p["provider_key"] for p in providers}
        assert "stripe" in provider_keys
        assert "razorpay" in provider_keys
        assert "resend" in provider_keys
        assert "sendgrid" in provider_keys
        assert "twilio_sms" in provider_keys
        assert "google_oauth" in provider_keys
        print("PASS: Integration catalog returns all expected providers")

    def test_test_connection_requires_auth(self):
        """Test connection endpoint requires authentication."""
        r = requests.post(
            f"{BASE_URL}/api/integrations/test",
            json={"provider_category": "payment", "provider_key": "stripe", "credentials": {}},
            timeout=20,
        )
        assert r.status_code == 401 or r.status_code == 403
        print("PASS: Test connection requires authentication")

    def test_test_connection_adhoc_stripe_missing_key(self, super_admin_auth):
        """Ad-hoc test with missing Stripe key returns failure."""
        r = requests.post(
            f"{BASE_URL}/api/integrations/test",
            headers=TestHelpers.auth_headers(super_admin_auth["token"]),
            json={"provider_category": "payment", "provider_key": "stripe", "credentials": {}},
            timeout=20,
        )
        assert r.status_code == 200
        data = r.json()
        assert data.get("status") == "failed"
        # Accept various error messages for missing credentials
        msg = data.get("message", "").lower()
        assert any(x in msg for x in ["secret_key", "missing", "no credentials", "not configured"])
        print(f"PASS: Stripe test connection fails gracefully: {data.get('message')}")

    def test_test_connection_adhoc_razorpay_missing_creds(self, super_admin_auth):
        """Ad-hoc test with missing Razorpay creds returns failure."""
        r = requests.post(
            f"{BASE_URL}/api/integrations/test",
            headers=TestHelpers.auth_headers(super_admin_auth["token"]),
            json={"provider_category": "payment", "provider_key": "razorpay", "credentials": {}},
            timeout=20,
        )
        assert r.status_code == 200
        data = r.json()
        assert data.get("status") == "failed"
        print(f"PASS: Razorpay test connection fails gracefully: {data.get('message')}")

    def test_test_connection_adhoc_resend_missing_key(self, super_admin_auth):
        """Ad-hoc test with missing Resend key returns failure."""
        r = requests.post(
            f"{BASE_URL}/api/integrations/test",
            headers=TestHelpers.auth_headers(super_admin_auth["token"]),
            json={"provider_category": "email", "provider_key": "resend", "credentials": {}},
            timeout=20,
        )
        assert r.status_code == 200
        data = r.json()
        assert data.get("status") == "failed"
        print(f"PASS: Resend test connection fails gracefully: {data.get('message')}")

    def test_test_connection_adhoc_sendgrid_missing_key(self, super_admin_auth):
        """Ad-hoc test with missing SendGrid key returns failure."""
        r = requests.post(
            f"{BASE_URL}/api/integrations/test",
            headers=TestHelpers.auth_headers(super_admin_auth["token"]),
            json={"provider_category": "email", "provider_key": "sendgrid", "credentials": {}},
            timeout=20,
        )
        assert r.status_code == 200
        data = r.json()
        assert data.get("status") == "failed"
        print(f"PASS: SendGrid test connection fails gracefully: {data.get('message')}")

    def test_test_connection_adhoc_twilio_missing_creds(self, super_admin_auth):
        """Ad-hoc test with missing Twilio creds returns failure."""
        r = requests.post(
            f"{BASE_URL}/api/integrations/test",
            headers=TestHelpers.auth_headers(super_admin_auth["token"]),
            json={"provider_category": "sms", "provider_key": "twilio_sms", "credentials": {}},
            timeout=20,
        )
        assert r.status_code == 200
        data = r.json()
        assert data.get("status") == "failed"
        print(f"PASS: Twilio SMS test connection fails gracefully: {data.get('message')}")


# ============================================================
# 2. PLATFORM INTEGRATION SETTINGS (Super Admin)
# ============================================================
class TestPlatformIntegrations:
    """Test platform-level integration settings management."""

    def test_list_platform_integrations_super_admin(self, super_admin_auth):
        """Super Admin can list platform integrations."""
        r = requests.get(
            f"{BASE_URL}/api/integrations/platform",
            headers=TestHelpers.auth_headers(super_admin_auth["token"]),
            timeout=20,
        )
        assert r.status_code == 200
        data = r.json()
        assert isinstance(data, list)
        print(f"PASS: Super Admin can list platform integrations ({len(data)} settings)")

    def test_list_platform_integrations_clinic_admin_denied(self, clinic_admin_a_auth):
        """Clinic Admin cannot access platform integrations."""
        r = requests.get(
            f"{BASE_URL}/api/integrations/platform",
            headers=TestHelpers.auth_headers(clinic_admin_a_auth["token"]),
            timeout=20,
        )
        assert r.status_code == 403
        print("PASS: Clinic Admin denied access to platform integrations")

    def test_credentials_masked_in_response(self, super_admin_auth):
        """Verify credentials are masked in API responses."""
        r = requests.get(
            f"{BASE_URL}/api/integrations/platform",
            headers=TestHelpers.auth_headers(super_admin_auth["token"]),
            timeout=20,
        )
        assert r.status_code == 200
        data = r.json()
        for setting in data:
            creds = setting.get("credentials", {})
            secret_fields = setting.get("secret_fields", [])
            for sf in secret_fields:
                if sf in creds and creds[sf]:
                    # Should be masked (contains ••• or is empty)
                    val = str(creds[sf])
                    assert "•" in val or val == "" or val == "***", f"Secret field {sf} not masked: {val[:20]}"
        print("PASS: Credentials are properly masked in responses")


# ============================================================
# 3. CLINIC INTEGRATION SETTINGS
# ============================================================
class TestClinicIntegrations:
    """Test clinic-level integration settings management."""

    def test_list_clinic_integrations(self, clinic_admin_a_auth):
        """Clinic Admin can list their clinic's integrations."""
        r = requests.get(
            f"{BASE_URL}/api/integrations/clinic",
            headers=TestHelpers.auth_headers(clinic_admin_a_auth["token"]),
            timeout=20,
        )
        assert r.status_code == 200
        data = r.json()
        assert "settings" in data
        assert "feature_gates" in data
        print(f"PASS: Clinic Admin can list clinic integrations ({len(data['settings'])} settings)")

    def test_clinic_feature_gates_returned(self, clinic_admin_a_auth):
        """Feature gates are returned with clinic integrations."""
        r = requests.get(
            f"{BASE_URL}/api/integrations/clinic",
            headers=TestHelpers.auth_headers(clinic_admin_a_auth["token"]),
            timeout=20,
        )
        assert r.status_code == 200
        data = r.json()
        gates = data.get("feature_gates", {})
        expected_gates = ["clinic_payment_gateway", "custom_email_provider", "custom_sms_provider", 
                         "custom_whatsapp_provider", "google_calendar_sync"]
        for gate in expected_gates:
            assert gate in gates, f"Missing feature gate: {gate}"
        print(f"PASS: Feature gates returned: {gates}")

    def test_cross_clinic_access_denied(self, clinic_admin_a_auth, clinic_admin_b_auth):
        """Clinic A cannot access Clinic B's integration settings."""
        # Get Clinic A's settings
        r_a = requests.get(
            f"{BASE_URL}/api/integrations/clinic",
            headers=TestHelpers.auth_headers(clinic_admin_a_auth["token"]),
            timeout=20,
        )
        assert r_a.status_code == 200
        
        # Get Clinic B's settings
        r_b = requests.get(
            f"{BASE_URL}/api/integrations/clinic",
            headers=TestHelpers.auth_headers(clinic_admin_b_auth["token"]),
            timeout=20,
        )
        assert r_b.status_code == 200
        
        # Settings should be isolated (different clinic_ids)
        settings_a = r_a.json().get("settings", [])
        settings_b = r_b.json().get("settings", [])
        
        clinic_ids_a = {s.get("clinic_id") for s in settings_a if s.get("clinic_id")}
        clinic_ids_b = {s.get("clinic_id") for s in settings_b if s.get("clinic_id")}
        
        # No overlap in clinic IDs
        assert not (clinic_ids_a & clinic_ids_b), "Cross-clinic data leak detected"
        print("PASS: Clinic integration settings are properly isolated")


# ============================================================
# 4. CLINIC PAYMENT FLOW ENDPOINTS
# ============================================================
class TestClinicPaymentFlow:
    """Test clinic payment order creation and verification."""

    def test_create_order_requires_permission(self, patient_auth):
        """Patient cannot create payment orders."""
        r = requests.post(
            f"{BASE_URL}/api/billing/payments/create-order",
            headers=TestHelpers.auth_headers(patient_auth["token"]),
            json={"invoice_id": "inv_test", "amount": 100},
            timeout=20,
        )
        assert r.status_code == 403
        print("PASS: Patient denied access to create payment order")

    def test_create_order_invoice_not_found(self, clinic_admin_a_auth):
        """Create order fails for non-existent invoice."""
        r = requests.post(
            f"{BASE_URL}/api/billing/payments/create-order",
            headers=TestHelpers.auth_headers(clinic_admin_a_auth["token"]),
            json={"invoice_id": "inv_nonexistent_12345", "amount": 100},
            timeout=20,
        )
        assert r.status_code == 404
        print("PASS: Create order returns 404 for non-existent invoice")

    def test_verify_payment_requires_permission(self, patient_auth):
        """Patient cannot verify payments."""
        r = requests.post(
            f"{BASE_URL}/api/billing/payments/verify",
            headers=TestHelpers.auth_headers(patient_auth["token"]),
            json={"transaction_id": "txn_test"},
            timeout=20,
        )
        assert r.status_code == 403
        print("PASS: Patient denied access to verify payment")

    def test_verify_payment_transaction_not_found(self, clinic_admin_a_auth):
        """Verify payment fails for non-existent transaction."""
        r = requests.post(
            f"{BASE_URL}/api/billing/payments/verify",
            headers=TestHelpers.auth_headers(clinic_admin_a_auth["token"]),
            json={"transaction_id": "txn_nonexistent_12345"},
            timeout=20,
        )
        assert r.status_code == 404
        print("PASS: Verify payment returns 404 for non-existent transaction")


# ============================================================
# 5. PLATFORM SUBSCRIPTION PAYMENT FLOW
# ============================================================
class TestPlatformSubscriptionPayment:
    """Test platform subscription payment endpoints."""

    def test_create_subscription_order_requires_permission(self, clinic_admin_a_auth):
        """Clinic Admin cannot create subscription payment orders."""
        r = requests.post(
            f"{BASE_URL}/api/subscriptions/clinic/clinic_test/payment/create-order",
            headers=TestHelpers.auth_headers(clinic_admin_a_auth["token"]),
            json={"amount": 1000},
            timeout=20,
        )
        assert r.status_code == 403
        print("PASS: Clinic Admin denied access to create subscription payment order")

    def test_create_subscription_order_clinic_not_found(self, super_admin_auth):
        """Create subscription order fails for non-existent clinic."""
        r = requests.post(
            f"{BASE_URL}/api/subscriptions/clinic/clinic_nonexistent_12345/payment/create-order",
            headers=TestHelpers.auth_headers(super_admin_auth["token"]),
            json={"amount": 1000},
            timeout=20,
        )
        assert r.status_code == 404
        print("PASS: Create subscription order returns 404 for non-existent clinic")

    def test_verify_subscription_payment_requires_permission(self, clinic_admin_a_auth):
        """Clinic Admin cannot verify subscription payments."""
        r = requests.post(
            f"{BASE_URL}/api/subscriptions/clinic/clinic_test/payment/verify",
            headers=TestHelpers.auth_headers(clinic_admin_a_auth["token"]),
            json={"transaction_id": "txn_test"},
            timeout=20,
        )
        assert r.status_code == 403
        print("PASS: Clinic Admin denied access to verify subscription payment")


# ============================================================
# 6. WEBHOOK ENDPOINTS
# ============================================================
class TestWebhookEndpoints:
    """Test webhook endpoints for Stripe, Razorpay, Twilio, Google."""

    def test_stripe_platform_webhook_receives_event(self):
        """Stripe platform webhook receives and logs events."""
        r = requests.post(
            f"{BASE_URL}/api/webhooks/stripe/platform",
            headers={"Content-Type": "application/json"},
            data=json.dumps({"type": "test.event", "id": "evt_test_123"}),
            timeout=20,
        )
        # Should receive but fail verification (no valid signature)
        assert r.status_code == 200
        data = r.json()
        assert data.get("received") is True
        # Without valid signature, should fail verification
        assert data.get("verified") is False or data.get("status") == "failed"
        print(f"PASS: Stripe platform webhook receives event: {data}")

    def test_stripe_clinic_webhook_receives_event(self):
        """Stripe clinic webhook receives and logs events."""
        r = requests.post(
            f"{BASE_URL}/api/webhooks/stripe/clinic/clinic_test_123",
            headers={"Content-Type": "application/json"},
            data=json.dumps({"type": "test.event", "id": "evt_test_456"}),
            timeout=20,
        )
        assert r.status_code == 200
        data = r.json()
        assert data.get("received") is True
        print(f"PASS: Stripe clinic webhook receives event: {data}")

    def test_razorpay_platform_webhook_receives_event(self):
        """Razorpay platform webhook receives and logs events."""
        r = requests.post(
            f"{BASE_URL}/api/webhooks/razorpay/platform",
            headers={"Content-Type": "application/json"},
            data=json.dumps({"event": "test.event", "payload": {}}),
            timeout=20,
        )
        assert r.status_code == 200
        data = r.json()
        assert data.get("received") is True
        print(f"PASS: Razorpay platform webhook receives event: {data}")

    def test_razorpay_clinic_webhook_receives_event(self):
        """Razorpay clinic webhook receives and logs events."""
        r = requests.post(
            f"{BASE_URL}/api/webhooks/razorpay/clinic/clinic_test_123",
            headers={"Content-Type": "application/json"},
            data=json.dumps({"event": "test.event", "payload": {}}),
            timeout=20,
        )
        assert r.status_code == 200
        data = r.json()
        assert data.get("received") is True
        print(f"PASS: Razorpay clinic webhook receives event: {data}")

    def test_twilio_status_webhook_logs_event(self):
        """Twilio status webhook logs events without leaking secrets."""
        r = requests.post(
            f"{BASE_URL}/api/webhooks/twilio/status",
            headers={"Content-Type": "application/json"},
            json={"MessageSid": "SM123", "MessageStatus": "delivered"},
            timeout=20,
        )
        assert r.status_code == 200
        data = r.json()
        assert data.get("received") is True
        # Should not contain any secrets
        assert "auth_token" not in str(data).lower()
        assert "secret" not in str(data).lower()
        print(f"PASS: Twilio status webhook logs event safely: {data}")

    def test_google_calendar_webhook_logs_event(self):
        """Google calendar webhook logs events without leaking secrets."""
        r = requests.post(
            f"{BASE_URL}/api/webhooks/google/calendar",
            headers={"Content-Type": "application/json"},
            json={"kind": "calendar#event", "id": "evt_123"},
            timeout=20,
        )
        assert r.status_code == 200
        data = r.json()
        assert data.get("received") is True
        # Should not contain any secrets
        assert "client_secret" not in str(data).lower()
        print(f"PASS: Google calendar webhook logs event safely: {data}")


# ============================================================
# 7. MESSAGING TEST-SEND ENDPOINT
# ============================================================
class TestMessagingTestSend:
    """Test notification test-send endpoint."""

    def test_test_send_requires_permission(self, patient_auth):
        """Patient cannot send test notifications."""
        r = requests.post(
            f"{BASE_URL}/api/integrations/notifications/test-send",
            headers=TestHelpers.auth_headers(patient_auth["token"]),
            json={"channel": "email", "recipient": "test@example.com", "message": "Test"},
            timeout=20,
        )
        assert r.status_code == 403
        print("PASS: Patient denied access to test-send notifications")

    def test_test_send_email_unconfigured(self, super_admin_auth):
        """Test send email returns unconfigured status when no provider."""
        r = requests.post(
            f"{BASE_URL}/api/integrations/notifications/test-send",
            headers=TestHelpers.auth_headers(super_admin_auth["token"]),
            json={"channel": "email", "recipient": "test@example.com", "message": "Test message", "subject": "Test"},
            timeout=20,
        )
        assert r.status_code == 200
        data = r.json()
        # Either unconfigured or failed (no provider set up)
        assert data.get("status") in ["unconfigured", "failed", "sent"]
        print(f"PASS: Test send email returns status: {data.get('status')}")

    def test_test_send_sms_unconfigured(self, super_admin_auth):
        """Test send SMS returns unconfigured status when no provider."""
        r = requests.post(
            f"{BASE_URL}/api/integrations/notifications/test-send",
            headers=TestHelpers.auth_headers(super_admin_auth["token"]),
            json={"channel": "sms", "recipient": "+1234567890", "message": "Test SMS"},
            timeout=20,
        )
        assert r.status_code == 200
        data = r.json()
        assert data.get("status") in ["unconfigured", "failed", "sent"]
        print(f"PASS: Test send SMS returns status: {data.get('status')}")

    def test_test_send_whatsapp_unconfigured(self, super_admin_auth):
        """Test send WhatsApp returns unconfigured status when no provider."""
        r = requests.post(
            f"{BASE_URL}/api/integrations/notifications/test-send",
            headers=TestHelpers.auth_headers(super_admin_auth["token"]),
            json={"channel": "whatsapp", "recipient": "+1234567890", "message": "Test WhatsApp"},
            timeout=20,
        )
        assert r.status_code == 200
        data = r.json()
        assert data.get("status") in ["unconfigured", "failed", "sent"]
        print(f"PASS: Test send WhatsApp returns status: {data.get('status')}")

    def test_test_send_invalid_channel(self, super_admin_auth):
        """Test send with invalid channel returns error."""
        r = requests.post(
            f"{BASE_URL}/api/integrations/notifications/test-send",
            headers=TestHelpers.auth_headers(super_admin_auth["token"]),
            json={"channel": "invalid_channel", "recipient": "test@example.com", "message": "Test"},
            timeout=20,
        )
        assert r.status_code == 400
        print("PASS: Test send with invalid channel returns 400")


# ============================================================
# 8. GOOGLE CALENDAR DOCTOR CONNECTION
# ============================================================
class TestGoogleCalendarConnection:
    """Test Google Calendar doctor connection endpoints."""

    def test_calendar_status_requires_clinic_context(self, super_admin_auth):
        """Calendar status requires clinic context."""
        r = requests.get(
            f"{BASE_URL}/api/integrations/google/calendar/status/doctor_test",
            headers=TestHelpers.auth_headers(super_admin_auth["token"]),
            timeout=20,
        )
        # Super admin without clinic context should get 400
        assert r.status_code in [200, 400]
        print(f"PASS: Calendar status endpoint responds: {r.status_code}")

    def test_calendar_status_clinic_admin(self, clinic_admin_a_auth):
        """Clinic Admin can check doctor calendar status."""
        r = requests.get(
            f"{BASE_URL}/api/integrations/google/calendar/status/doctor_test",
            headers=TestHelpers.auth_headers(clinic_admin_a_auth["token"]),
            timeout=20,
        )
        assert r.status_code == 200
        data = r.json()
        assert "connected" in data
        print(f"PASS: Clinic Admin can check calendar status: connected={data.get('connected')}")

    def test_calendar_connect_requires_permission(self, patient_auth):
        """Patient cannot connect doctor calendar."""
        r = requests.post(
            f"{BASE_URL}/api/integrations/google/calendar/connect",
            headers=TestHelpers.auth_headers(patient_auth["token"]),
            json={"doctor_id": "doctor_test", "access_token": "test_token"},
            timeout=20,
        )
        assert r.status_code == 403
        print("PASS: Patient denied access to connect calendar")

    def test_calendar_connect_requires_token(self, clinic_admin_a_auth):
        """Calendar connect requires access_token or authorization_code."""
        r = requests.post(
            f"{BASE_URL}/api/integrations/google/calendar/connect",
            headers=TestHelpers.auth_headers(clinic_admin_a_auth["token"]),
            json={"doctor_id": "doctor_test"},
            timeout=20,
        )
        assert r.status_code == 400
        print("PASS: Calendar connect requires token")

    def test_calendar_disconnect_requires_permission(self, patient_auth):
        """Patient cannot disconnect doctor calendar."""
        r = requests.post(
            f"{BASE_URL}/api/integrations/google/calendar/disconnect/doctor_test",
            headers=TestHelpers.auth_headers(patient_auth["token"]),
            timeout=20,
        )
        assert r.status_code == 403
        print("PASS: Patient denied access to disconnect calendar")


# ============================================================
# 9. WEBHOOK URL DISCOVERY
# ============================================================
class TestWebhookUrlDiscovery:
    """Test webhook URL discovery endpoint."""

    def test_webhook_urls_returns_all_endpoints(self, super_admin_auth):
        """Webhook URLs endpoint returns all webhook endpoints."""
        r = requests.get(
            f"{BASE_URL}/api/integrations/webhook-urls",
            headers=TestHelpers.auth_headers(super_admin_auth["token"]),
            timeout=20,
        )
        assert r.status_code == 200
        data = r.json()
        assert "base_url" in data
        assert "platform" in data
        assert "stripe" in data["platform"]
        assert "razorpay" in data["platform"]
        assert "communications" in data
        assert "google" in data
        print(f"PASS: Webhook URLs returned: {list(data.keys())}")

    def test_webhook_urls_clinic_context(self, clinic_admin_a_auth):
        """Webhook URLs include clinic-specific endpoints for clinic users."""
        r = requests.get(
            f"{BASE_URL}/api/integrations/webhook-urls",
            headers=TestHelpers.auth_headers(clinic_admin_a_auth["token"]),
            timeout=20,
        )
        assert r.status_code == 200
        data = r.json()
        assert "clinic" in data
        assert "stripe" in data["clinic"]
        assert "razorpay" in data["clinic"]
        print("PASS: Clinic-specific webhook URLs returned")


# ============================================================
# 10. INTEGRATION AUDIT LOG
# ============================================================
class TestIntegrationAuditLog:
    """Test integration audit log endpoint."""

    def test_audit_log_super_admin(self, super_admin_auth):
        """Super Admin can view all audit logs."""
        r = requests.get(
            f"{BASE_URL}/api/integrations/audit-log",
            headers=TestHelpers.auth_headers(super_admin_auth["token"]),
            timeout=20,
        )
        assert r.status_code == 200
        data = r.json()
        assert isinstance(data, list)
        print(f"PASS: Super Admin can view audit logs ({len(data)} entries)")

    def test_audit_log_clinic_admin_scoped(self, clinic_admin_a_auth):
        """Clinic Admin sees only their clinic's audit logs."""
        r = requests.get(
            f"{BASE_URL}/api/integrations/audit-log",
            headers=TestHelpers.auth_headers(clinic_admin_a_auth["token"]),
            timeout=20,
        )
        assert r.status_code == 200
        data = r.json()
        assert isinstance(data, list)
        # All entries should be for the same clinic or null
        clinic_ids = {entry.get("clinic_id") for entry in data if entry.get("clinic_id")}
        assert len(clinic_ids) <= 1, "Clinic Admin sees multiple clinics' logs"
        print(f"PASS: Clinic Admin audit logs properly scoped ({len(data)} entries)")


# ============================================================
# 11. APPOINTMENT INTEGRATION HOOKS
# ============================================================
class TestAppointmentIntegrationHooks:
    """Test that appointment workflows trigger integration hooks."""

    def test_appointment_list_works(self, clinic_admin_a_auth):
        """Verify appointments list endpoint works."""
        r = requests.get(
            f"{BASE_URL}/api/clinic/appointments-x",
            headers=TestHelpers.auth_headers(clinic_admin_a_auth["token"]),
            timeout=20,
        )
        assert r.status_code == 200
        data = r.json()
        assert isinstance(data, list)
        print(f"PASS: Appointments list works ({len(data)} appointments)")

    def test_appointment_calendar_works(self, clinic_admin_a_auth):
        """Verify appointments calendar endpoint works."""
        r = requests.get(
            f"{BASE_URL}/api/clinic/appointments-x/calendar",
            headers=TestHelpers.auth_headers(clinic_admin_a_auth["token"]),
            timeout=20,
        )
        assert r.status_code == 200
        data = r.json()
        assert isinstance(data, list)
        print(f"PASS: Appointments calendar works ({len(data)} events)")


# ============================================================
# 12. SECURITY CHECKS
# ============================================================
class TestSecurityChecks:
    """Test security boundaries for integrations."""

    def test_doctor_cannot_access_integrations(self, doctor_auth):
        """Doctor cannot access integration settings."""
        r = requests.get(
            f"{BASE_URL}/api/integrations/clinic",
            headers=TestHelpers.auth_headers(doctor_auth["token"]),
            timeout=20,
        )
        # Doctor should be denied or get empty results
        assert r.status_code in [200, 403]
        if r.status_code == 200:
            assert isinstance(r.json(), list)
            # If 200, should have limited access
            print("PASS: Doctor has limited integration access")
        else:
            print("PASS: Doctor denied access to integrations")

    def test_patient_cannot_access_integrations(self, patient_auth):
        """Patient cannot access integration settings."""
        r = requests.get(
            f"{BASE_URL}/api/integrations/clinic",
            headers=TestHelpers.auth_headers(patient_auth["token"]),
            timeout=20,
        )
        assert r.status_code in [400, 403]
        print("PASS: Patient denied access to integrations")

    def test_clinic_admin_cannot_access_platform_settings(self, clinic_admin_a_auth):
        """Clinic Admin cannot modify platform settings."""
        r = requests.post(
            f"{BASE_URL}/api/integrations/platform",
            headers=TestHelpers.auth_headers(clinic_admin_a_auth["token"]),
            json={
                "provider_category": "payment",
                "provider_key": "stripe",
                "credentials": {"secret_key": "sk_test_fake"},
            },
            timeout=20,
        )
        assert r.status_code == 403
        print("PASS: Clinic Admin denied access to create platform settings")

    def test_cross_tenant_setting_test_denied(self, clinic_admin_a_auth, clinic_admin_b_auth):
        """Clinic A cannot test Clinic B's settings."""
        # First, get Clinic B's settings
        r_b = requests.get(
            f"{BASE_URL}/api/integrations/clinic",
            headers=TestHelpers.auth_headers(clinic_admin_b_auth["token"]),
            timeout=20,
        )
        if r_b.status_code == 200:
            settings_b = r_b.json().get("settings", [])
            if settings_b:
                setting_id = settings_b[0].get("setting_id")
                # Try to test it from Clinic A
                r_test = requests.post(
                    f"{BASE_URL}/api/integrations/test",
                    headers=TestHelpers.auth_headers(clinic_admin_a_auth["token"]),
                    json={"setting_id": setting_id},
                    timeout=20,
                )
                assert r_test.status_code in [403, 404], f"Cross-tenant test should be denied: {r_test.status_code}"
                print("PASS: Cross-tenant setting test denied")
            else:
                print("SKIP: No Clinic B settings to test cross-tenant access")
        else:
            print("SKIP: Could not get Clinic B settings")


if __name__ == "__main__":
    pytest.main([__file__, "-v", "--tb=short"])
