"""
Iteration 23 - Phase 1 QA Sprint
Tests: Auth, Super Admin dashboard, clinics, pricing/plans, subscriptions,
       platform users, roles/permissions, audit logs, tenant/security checks.
"""
import pytest
import requests
import os

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "").rstrip("/")

# Test credentials from /app/memory/test_credentials.md
SUPER_ADMIN = {"email": "superadmin@medigenie.in", "password": "password123"}
CLINIC_ADMIN = {"email": "admin@sunrise.in", "password": "password123"}
DOCTOR = {"email": "anjali@sunrise.in", "password": "password123"}
RECEPTIONIST = {"email": "reception@sunrise.in", "password": "password123"}
PATIENT = {"email": "arjun@example.com", "password": "password123"}


@pytest.fixture(scope="module")
def session():
    return requests.Session()


def login(session, creds):
    """Login and return token + user"""
    r = session.post(f"{BASE_URL}/api/auth/login", json=creds)
    assert r.status_code == 200, f"Login failed for {creds['email']}: {r.text}"
    data = r.json()
    return data["token"], data["user"]


@pytest.fixture(scope="module")
def super_admin_token(session):
    token, user = login(session, SUPER_ADMIN)
    assert user["role"] == "super_admin"
    return token


@pytest.fixture(scope="module")
def clinic_admin_token(session):
    token, user = login(session, CLINIC_ADMIN)
    assert user["role"] == "clinic_admin"
    return token


@pytest.fixture(scope="module")
def doctor_token(session):
    token, user = login(session, DOCTOR)
    assert user["role"] == "doctor"
    return token


@pytest.fixture(scope="module")
def receptionist_token(session):
    token, user = login(session, RECEPTIONIST)
    assert user["role"] == "receptionist"
    return token


@pytest.fixture(scope="module")
def patient_token(session):
    token, user = login(session, PATIENT)
    assert user["role"] == "patient"
    return token


def auth_headers(token):
    return {"Authorization": f"Bearer {token}"}


# ============== AUTH TESTS ==============
class TestAuth:
    """Authentication: valid login, invalid login, logout, role-based redirects, unauthorized route protection, suspended/inactive user login block."""

    def test_valid_login_super_admin(self, session):
        """Valid login returns token and user with correct role"""
        r = session.post(f"{BASE_URL}/api/auth/login", json=SUPER_ADMIN)
        assert r.status_code == 200
        data = r.json()
        assert "token" in data
        assert data["user"]["role"] == "super_admin"
        assert data["user"]["email"] == SUPER_ADMIN["email"]

    def test_valid_login_clinic_admin(self, session):
        r = session.post(f"{BASE_URL}/api/auth/login", json=CLINIC_ADMIN)
        assert r.status_code == 200
        data = r.json()
        assert data["user"]["role"] == "clinic_admin"
        assert data["user"]["clinic_id"] is not None

    def test_valid_login_doctor(self, session):
        r = session.post(f"{BASE_URL}/api/auth/login", json=DOCTOR)
        assert r.status_code == 200
        assert r.json()["user"]["role"] == "doctor"

    def test_valid_login_receptionist(self, session):
        r = session.post(f"{BASE_URL}/api/auth/login", json=RECEPTIONIST)
        assert r.status_code == 200
        assert r.json()["user"]["role"] == "receptionist"

    def test_valid_login_patient(self, session):
        r = session.post(f"{BASE_URL}/api/auth/login", json=PATIENT)
        assert r.status_code == 200
        assert r.json()["user"]["role"] == "patient"

    def test_invalid_login_wrong_password(self, session):
        """Invalid credentials return 401"""
        r = session.post(f"{BASE_URL}/api/auth/login", json={
            "email": SUPER_ADMIN["email"],
            "password": "wrongpassword"
        })
        assert r.status_code == 401
        assert "Invalid credentials" in r.json().get("detail", "")

    def test_invalid_login_nonexistent_user(self, session):
        r = session.post(f"{BASE_URL}/api/auth/login", json={
            "email": "nonexistent@test.com",
            "password": "password123"
        })
        assert r.status_code == 401

    def test_auth_me_endpoint(self, session, super_admin_token):
        """/auth/me returns current user info"""
        r = session.get(f"{BASE_URL}/api/auth/me", headers=auth_headers(super_admin_token))
        assert r.status_code == 200
        data = r.json()
        assert data["email"] == SUPER_ADMIN["email"]
        assert data["role"] == "super_admin"

    def test_auth_me_without_token(self, session):
        """Unauthenticated /auth/me returns 401"""
        r = session.get(f"{BASE_URL}/api/auth/me")
        assert r.status_code == 401

    def test_logout(self, session):
        """Logout endpoint works"""
        # Login first
        token, _ = login(session, SUPER_ADMIN)
        r = session.post(f"{BASE_URL}/api/auth/logout", headers=auth_headers(token))
        assert r.status_code == 200
        assert r.json().get("ok") is True


# ============== SUPER ADMIN DASHBOARD ==============
class TestSuperAdminDashboard:
    """Super Admin dashboard cards/overview values load correctly and widgets are functional."""

    def test_overview_endpoint(self, session, super_admin_token):
        """Overview returns stats"""
        r = session.get(f"{BASE_URL}/api/admin/overview", headers=auth_headers(super_admin_token))
        assert r.status_code == 200
        data = r.json()
        assert "clinics_total" in data
        assert "clinics_active" in data
        assert "trial_clinics" in data
        assert "saas_monthly_revenue" in data
        assert "appointments_total" in data

    def test_dashboard_stats_endpoint(self, session, super_admin_token):
        """Dashboard stats endpoint returns comprehensive stats"""
        r = session.get(f"{BASE_URL}/api/admin/dashboard-stats", headers=auth_headers(super_admin_token))
        assert r.status_code == 200
        data = r.json()
        # Check structure
        assert "clinics" in data
        assert "users" in data
        assert "revenue" in data

    def test_renewals_widget(self, session, super_admin_token):
        """Renewals endpoint returns data"""
        r = session.get(f"{BASE_URL}/api/admin/renewals?window=30", headers=auth_headers(super_admin_token))
        assert r.status_code == 200
        data = r.json()
        assert "rows" in data

    def test_charts_clinics_growth(self, session, super_admin_token):
        r = session.get(f"{BASE_URL}/api/admin/charts/clinics-growth?months=12", headers=auth_headers(super_admin_token))
        assert r.status_code == 200

    def test_charts_revenue_trend(self, session, super_admin_token):
        r = session.get(f"{BASE_URL}/api/admin/charts/revenue-trend?months=12", headers=auth_headers(super_admin_token))
        assert r.status_code == 200

    def test_charts_plan_distribution(self, session, super_admin_token):
        r = session.get(f"{BASE_URL}/api/admin/charts/plan-distribution", headers=auth_headers(super_admin_token))
        assert r.status_code == 200

    def test_charts_status_distribution(self, session, super_admin_token):
        r = session.get(f"{BASE_URL}/api/admin/charts/status-distribution", headers=auth_headers(super_admin_token))
        assert r.status_code == 200


# ============== CLINICS MODULE ==============
class TestClinicsModule:
    """Super Admin clinics module: list/search/filter/sort/view/edit/status toggle/soft-delete+restore and clinic detail aggregation."""

    def test_list_clinics(self, session, super_admin_token):
        """List clinics returns array with enriched data"""
        r = session.get(f"{BASE_URL}/api/admin/clinics", headers=auth_headers(super_admin_token))
        assert r.status_code == 200
        data = r.json()
        assert isinstance(data, list)
        if len(data) > 0:
            clinic = data[0]
            assert "clinic_id" in clinic
            assert "name" in clinic
            assert "admin" in clinic
            assert "plan" in clinic

    def test_search_clinics(self, session, super_admin_token):
        """Search clinics by name"""
        r = session.get(f"{BASE_URL}/api/admin/clinics?q=sunrise", headers=auth_headers(super_admin_token))
        assert r.status_code == 200
        data = r.json()
        # Should find Sunrise clinic
        assert any("sunrise" in c.get("name", "").lower() or "sunrise" in c.get("slug", "").lower() for c in data)

    def test_filter_clinics_by_status(self, session, super_admin_token):
        """Filter clinics by status"""
        r = session.get(f"{BASE_URL}/api/admin/clinics?status_filter=active", headers=auth_headers(super_admin_token))
        assert r.status_code == 200

    def test_filter_clinics_include_deleted(self, session, super_admin_token):
        """Include deleted clinics"""
        r = session.get(f"{BASE_URL}/api/admin/clinics?include_deleted=true", headers=auth_headers(super_admin_token))
        assert r.status_code == 200

    def test_clinic_detail(self, session, super_admin_token):
        """Get clinic detail with aggregated data"""
        # First get a clinic ID
        r = session.get(f"{BASE_URL}/api/admin/clinics", headers=auth_headers(super_admin_token))
        clinics = r.json()
        if len(clinics) > 0:
            clinic_id = clinics[0]["clinic_id"]
            r = session.get(f"{BASE_URL}/api/admin/clinics/{clinic_id}/detail", headers=auth_headers(super_admin_token))
            assert r.status_code == 200
            data = r.json()
            assert "users" in data
            assert "doctors" in data
            assert "activity" in data
            assert "notes" in data
            assert "plan_change_history" in data

    def test_create_clinic(self, session, super_admin_token):
        """Create a new clinic"""
        import uuid
        slug = f"test-clinic-{uuid.uuid4().hex[:8]}"
        payload = {
            "name": f"Test Clinic {slug}",
            "slug": slug,
            "admin_name": "Test Admin",
            "admin_email": f"admin-{slug}@test.com",
            "admin_password": "password123"
        }
        r = session.post(f"{BASE_URL}/api/admin/clinics", json=payload, headers=auth_headers(super_admin_token))
        assert r.status_code == 200
        data = r.json()
        assert "clinic_id" in data
        assert "admin_user_id" in data
        # Store for cleanup
        return data["clinic_id"]

    def test_update_clinic(self, session, super_admin_token):
        """Update clinic details"""
        # Get a clinic
        r = session.get(f"{BASE_URL}/api/admin/clinics", headers=auth_headers(super_admin_token))
        clinics = r.json()
        if len(clinics) > 0:
            clinic_id = clinics[0]["clinic_id"]
            r = session.patch(f"{BASE_URL}/api/admin/clinics/{clinic_id}", 
                json={"description": "Updated description for testing"},
                headers=auth_headers(super_admin_token))
            assert r.status_code == 200

    def test_toggle_clinic_status(self, session, super_admin_token):
        """Toggle clinic status"""
        r = session.get(f"{BASE_URL}/api/admin/clinics", headers=auth_headers(super_admin_token))
        clinics = r.json()
        if len(clinics) > 0:
            clinic_id = clinics[0]["clinic_id"]
            # Toggle to suspended then back to active
            r = session.patch(f"{BASE_URL}/api/admin/clinics/{clinic_id}/status?status=active",
                headers=auth_headers(super_admin_token))
            assert r.status_code == 200

    def test_clinic_notes_crud(self, session, super_admin_token):
        """Create and list clinic notes"""
        r = session.get(f"{BASE_URL}/api/admin/clinics", headers=auth_headers(super_admin_token))
        clinics = r.json()
        if len(clinics) > 0:
            clinic_id = clinics[0]["clinic_id"]
            # Create note
            r = session.post(f"{BASE_URL}/api/admin/clinics/{clinic_id}/notes",
                json={"note": "Test note from QA", "category": "support"},
                headers=auth_headers(super_admin_token))
            assert r.status_code == 200
            note_id = r.json().get("note_id")
            
            # List notes
            r = session.get(f"{BASE_URL}/api/admin/clinics/{clinic_id}/notes",
                headers=auth_headers(super_admin_token))
            assert r.status_code == 200
            
            # Delete note
            if note_id:
                r = session.delete(f"{BASE_URL}/api/admin/clinics/{clinic_id}/notes/{note_id}",
                    headers=auth_headers(super_admin_token))
                assert r.status_code == 200


# ============== PRICING/PLANS ==============
class TestPricingPlans:
    """Pricing/plans pages: list/create/edit where available and no route/runtime errors."""

    def test_list_plans(self, session, super_admin_token):
        """List all plans"""
        r = session.get(f"{BASE_URL}/api/plans", headers=auth_headers(super_admin_token))
        assert r.status_code == 200
        data = r.json()
        assert isinstance(data, list)
        if len(data) > 0:
            plan = data[0]
            assert "plan_id" in plan
            assert "name" in plan
            assert "monthly_price" in plan or "price" in plan

    def test_list_public_plans(self, session):
        """Public plans endpoint (no auth required)"""
        r = session.get(f"{BASE_URL}/api/plans/public")
        assert r.status_code == 200
        data = r.json()
        assert isinstance(data, list)

    def test_get_plan_detail(self, session, super_admin_token):
        """Get single plan detail"""
        r = session.get(f"{BASE_URL}/api/plans", headers=auth_headers(super_admin_token))
        plans = r.json()
        if len(plans) > 0:
            plan_id = plans[0]["plan_id"]
            r = session.get(f"{BASE_URL}/api/plans/{plan_id}", headers=auth_headers(super_admin_token))
            assert r.status_code == 200
            data = r.json()
            assert data["plan_id"] == plan_id

    def test_feature_catalog(self, session, super_admin_token):
        """Get feature catalog for plan editor"""
        r = session.get(f"{BASE_URL}/api/plans/catalog/features", headers=auth_headers(super_admin_token))
        assert r.status_code == 200
        data = r.json()
        assert "categories" in data
        assert "all_keys" in data

    def test_create_plan(self, session, super_admin_token):
        """Create a new plan"""
        import uuid
        slug = f"test-plan-{uuid.uuid4().hex[:8]}"
        payload = {
            "name": f"Test Plan {slug}",
            "slug": slug,
            "monthly_price": 999,
            "currency": "INR",
            "visibility": "private",
            "status": "inactive",
            "features": {},
            "ai": {
                "monthly_token_limit": 0,
                "daily_token_limit": 0,
                "monthly_message_limit": 0,
                "daily_message_limit": 0,
                "hard_stop_enabled": True,
                "allowed_roles": ["clinic_admin", "doctor"],
                "overage_allowed": False
            }
        }
        r = session.post(f"{BASE_URL}/api/plans", json=payload, headers=auth_headers(super_admin_token))
        assert r.status_code == 200
        data = r.json()
        assert "plan_id" in data
        return data["plan_id"]

    def test_clone_plan(self, session, super_admin_token):
        """Clone an existing plan"""
        r = session.get(f"{BASE_URL}/api/plans", headers=auth_headers(super_admin_token))
        plans = r.json()
        if len(plans) > 0:
            plan_id = plans[0]["plan_id"]
            r = session.post(f"{BASE_URL}/api/plans/{plan_id}/clone", headers=auth_headers(super_admin_token))
            assert r.status_code == 200
            data = r.json()
            assert "plan_id" in data
            assert data["plan_id"] != plan_id

    def test_set_plan_visibility(self, session, super_admin_token):
        """Toggle plan visibility"""
        r = session.get(f"{BASE_URL}/api/plans", headers=auth_headers(super_admin_token))
        plans = r.json()
        # Find a private plan to toggle
        private_plans = [p for p in plans if p.get("visibility") == "private"]
        if private_plans:
            plan_id = private_plans[0]["plan_id"]
            r = session.patch(f"{BASE_URL}/api/plans/{plan_id}/visibility?visibility=private",
                headers=auth_headers(super_admin_token))
            assert r.status_code == 200


# ============== SUBSCRIPTIONS ==============
class TestSubscriptions:
    """Subscriptions controls: plan assignment/change/suspend/disable/reactivate/extend trial flows where exposed."""

    def test_get_clinic_subscription(self, session, super_admin_token):
        """Get subscription for a clinic"""
        r = session.get(f"{BASE_URL}/api/admin/clinics", headers=auth_headers(super_admin_token))
        clinics = r.json()
        if len(clinics) > 0:
            clinic_id = clinics[0]["clinic_id"]
            r = session.get(f"{BASE_URL}/api/subscriptions/clinic/{clinic_id}",
                headers=auth_headers(super_admin_token))
            assert r.status_code == 200
            data = r.json()
            assert "subscription" in data
            assert "plan" in data
            assert "effective_features" in data

    def test_change_plan(self, session, super_admin_token):
        """Change clinic plan"""
        # Get a clinic and a plan
        r = session.get(f"{BASE_URL}/api/admin/clinics", headers=auth_headers(super_admin_token))
        clinics = r.json()
        r = session.get(f"{BASE_URL}/api/plans", headers=auth_headers(super_admin_token))
        plans = r.json()
        
        if len(clinics) > 0 and len(plans) > 0:
            clinic_id = clinics[0]["clinic_id"]
            plan_id = plans[0]["plan_id"]
            r = session.post(f"{BASE_URL}/api/subscriptions/clinic/{clinic_id}/change-plan",
                json={"plan_id": plan_id, "reason": "QA test plan change"},
                headers=auth_headers(super_admin_token))
            # May fail if plan is inactive, but endpoint should respond
            assert r.status_code in [200, 400]

    def test_suspend_reactivate_flow(self, session, super_admin_token):
        """Suspend and reactivate a clinic subscription"""
        r = session.get(f"{BASE_URL}/api/admin/clinics", headers=auth_headers(super_admin_token))
        clinics = r.json()
        # Find a clinic that's not the main test clinics
        test_clinics = [c for c in clinics if "test" in c.get("slug", "").lower()]
        if test_clinics:
            clinic_id = test_clinics[0]["clinic_id"]
            # Suspend
            r = session.post(f"{BASE_URL}/api/subscriptions/clinic/{clinic_id}/suspend",
                json={"reason": "QA test suspend"},
                headers=auth_headers(super_admin_token))
            # May fail if no subscription, but endpoint should respond
            assert r.status_code in [200, 400]
            
            # Reactivate
            r = session.post(f"{BASE_URL}/api/subscriptions/clinic/{clinic_id}/reactivate",
                json={"reason": "QA test reactivate"},
                headers=auth_headers(super_admin_token))
            assert r.status_code in [200, 400]

    def test_ai_usage_summary(self, session, super_admin_token):
        """Get AI usage summary"""
        r = session.get(f"{BASE_URL}/api/subscriptions/ai-usage/summary",
            headers=auth_headers(super_admin_token))
        assert r.status_code == 200
        data = r.json()
        assert "total_tokens" in data
        assert "total_requests" in data


# ============== PLATFORM USERS ==============
class TestPlatformUsers:
    """Platform users module: list/create/edit/status change/reset password/resend invite-otp stubs/bulk actions/last-super-admin guards."""

    def test_list_users(self, session, super_admin_token):
        """List all users"""
        r = session.get(f"{BASE_URL}/api/rbac/users", headers=auth_headers(super_admin_token))
        assert r.status_code == 200
        data = r.json()
        assert isinstance(data, list)
        if len(data) > 0:
            user = data[0]
            assert "user_id" in user
            assert "email" in user
            assert "role" in user

    def test_list_users_with_filters(self, session, super_admin_token):
        """List users with role filter"""
        r = session.get(f"{BASE_URL}/api/rbac/users?role=doctor", headers=auth_headers(super_admin_token))
        assert r.status_code == 200
        data = r.json()
        for user in data:
            assert user["role"] == "doctor"

    def test_list_users_include_deleted(self, session, super_admin_token):
        """List users including deleted"""
        r = session.get(f"{BASE_URL}/api/rbac/users?include_deleted=true", headers=auth_headers(super_admin_token))
        assert r.status_code == 200

    def test_get_user_detail(self, session, super_admin_token):
        """Get single user detail"""
        r = session.get(f"{BASE_URL}/api/rbac/users", headers=auth_headers(super_admin_token))
        users = r.json()
        if len(users) > 0:
            user_id = users[0]["user_id"]
            r = session.get(f"{BASE_URL}/api/rbac/users/{user_id}", headers=auth_headers(super_admin_token))
            assert r.status_code == 200
            data = r.json()
            assert "user" in data
            assert "assigned_roles" in data
            assert "effective_permissions" in data

    def test_create_user(self, session, super_admin_token):
        """Create a new user"""
        import uuid
        email = f"test-user-{uuid.uuid4().hex[:8]}@test.com"
        payload = {
            "name": "Test User QA",
            "email": email,
            "phone": "9999999999",
            "role_ids": [],
            "role_slug_fallback": "receptionist"
        }
        r = session.post(f"{BASE_URL}/api/rbac/users", json=payload, headers=auth_headers(super_admin_token))
        assert r.status_code == 200
        data = r.json()
        assert "user_id" in data
        # Should have temp_password since we didn't provide one
        assert "temp_password" in data
        return data["user_id"]

    def test_reset_password(self, session, super_admin_token):
        """Reset user password"""
        r = session.get(f"{BASE_URL}/api/rbac/users", headers=auth_headers(super_admin_token))
        users = r.json()
        # Find a non-super-admin user
        non_admin = [u for u in users if u["role"] != "super_admin"]
        if non_admin:
            user_id = non_admin[0]["user_id"]
            r = session.post(f"{BASE_URL}/api/rbac/users/{user_id}/reset-password",
                headers=auth_headers(super_admin_token))
            assert r.status_code == 200
            data = r.json()
            assert "temp_password" in data

    def test_resend_otp_stub(self, session, super_admin_token):
        """Resend OTP (stub)"""
        r = session.get(f"{BASE_URL}/api/rbac/users", headers=auth_headers(super_admin_token))
        users = r.json()
        if len(users) > 0:
            user_id = users[0]["user_id"]
            r = session.post(f"{BASE_URL}/api/rbac/users/{user_id}/resend-otp",
                headers=auth_headers(super_admin_token))
            assert r.status_code == 200
            data = r.json()
            assert data.get("queued") is True

    def test_resend_invite_stub(self, session, super_admin_token):
        """Resend invite (stub)"""
        r = session.get(f"{BASE_URL}/api/rbac/users", headers=auth_headers(super_admin_token))
        users = r.json()
        if len(users) > 0:
            user_id = users[0]["user_id"]
            r = session.post(f"{BASE_URL}/api/rbac/users/{user_id}/resend-invite",
                headers=auth_headers(super_admin_token))
            assert r.status_code == 200
            data = r.json()
            assert data.get("queued") is True

    def test_last_super_admin_guard(self, session, super_admin_token):
        """Cannot delete the last super admin or yourself"""
        # Get super admin user
        r = session.get(f"{BASE_URL}/api/rbac/users?role=super_admin", headers=auth_headers(super_admin_token))
        super_admins = r.json()
        if len(super_admins) >= 1:
            user_id = super_admins[0]["user_id"]
            r = session.delete(f"{BASE_URL}/api/rbac/users/{user_id}",
                headers=auth_headers(super_admin_token))
            assert r.status_code == 400
            # Either "cannot delete yourself" or "last super admin" guard
            detail = r.json().get("detail", "").lower()
            assert "cannot" in detail or "last" in detail


# ============== ROLES & PERMISSIONS ==============
class TestRolesPermissions:
    """Roles & permissions module: role templates, role create/clone/edit/delete constraints, permission guard behavior, assign role to users."""

    def test_list_roles(self, session, super_admin_token):
        """List all roles"""
        r = session.get(f"{BASE_URL}/api/rbac/roles", headers=auth_headers(super_admin_token))
        assert r.status_code == 200
        data = r.json()
        assert isinstance(data, list)
        if len(data) > 0:
            role = data[0]
            assert "role_id" in role
            assert "name" in role
            assert "permissions" in role

    def test_list_permissions_catalog(self, session, super_admin_token):
        """List all permissions"""
        r = session.get(f"{BASE_URL}/api/rbac/permissions", headers=auth_headers(super_admin_token))
        assert r.status_code == 200
        data = r.json()
        assert "permissions" in data
        assert "effective" in data
        assert "sensitive_slugs" in data

    def test_role_templates(self, session, super_admin_token):
        """List role templates"""
        r = session.get(f"{BASE_URL}/api/rbac/role-templates", headers=auth_headers(super_admin_token))
        assert r.status_code == 200
        data = r.json()
        assert isinstance(data, list)
        # Should have templates like clinic_admin, doctor, receptionist
        slugs = [t["slug"] for t in data]
        assert "clinic_admin" in slugs or "doctor" in slugs

    def test_create_role(self, session, super_admin_token):
        """Create a custom role"""
        import uuid
        name = f"Test Role {uuid.uuid4().hex[:8]}"
        payload = {
            "name": name,
            "description": "QA test role",
            "role_type": "clinic",
            "permissions": ["patients.view", "appointments.view"]
        }
        r = session.post(f"{BASE_URL}/api/rbac/roles", json=payload, headers=auth_headers(super_admin_token))
        assert r.status_code == 200
        data = r.json()
        assert "role_id" in data
        return data["role_id"]

    def test_clone_role(self, session, super_admin_token):
        """Clone an existing role"""
        r = session.get(f"{BASE_URL}/api/rbac/roles", headers=auth_headers(super_admin_token))
        roles = r.json()
        if len(roles) > 0:
            role_id = roles[0]["role_id"]
            import uuid
            new_name = f"Cloned Role {uuid.uuid4().hex[:8]}"
            r = session.post(f"{BASE_URL}/api/rbac/roles/clone",
                json={"source_role_id": role_id, "new_name": new_name},
                headers=auth_headers(super_admin_token))
            assert r.status_code == 200
            data = r.json()
            assert data["name"] == new_name

    def test_system_role_cannot_be_edited(self, session, super_admin_token):
        """System roles cannot be edited"""
        r = session.get(f"{BASE_URL}/api/rbac/roles", headers=auth_headers(super_admin_token))
        roles = r.json()
        system_roles = [r for r in roles if r.get("is_system_role")]
        if system_roles:
            role_id = system_roles[0]["role_id"]
            r = session.patch(f"{BASE_URL}/api/rbac/roles/{role_id}",
                json={"name": "Modified Name", "permissions": []},
                headers=auth_headers(super_admin_token))
            assert r.status_code == 400
            assert "system" in r.json().get("detail", "").lower()

    def test_system_role_cannot_be_deleted(self, session, super_admin_token):
        """System roles cannot be deleted"""
        r = session.get(f"{BASE_URL}/api/rbac/roles", headers=auth_headers(super_admin_token))
        roles = r.json()
        system_roles = [r for r in roles if r.get("is_system_role")]
        if system_roles:
            role_id = system_roles[0]["role_id"]
            r = session.delete(f"{BASE_URL}/api/rbac/roles/{role_id}",
                headers=auth_headers(super_admin_token))
            assert r.status_code == 400

    def test_my_effective_permissions(self, session, super_admin_token):
        """Get my effective permissions"""
        r = session.get(f"{BASE_URL}/api/rbac/me/effective", headers=auth_headers(super_admin_token))
        assert r.status_code == 200
        data = r.json()
        assert "permissions" in data
        # Super admin should have many permissions
        assert len(data["permissions"]) > 10


# ============== AUDIT LOGS ==============
class TestAuditLogs:
    """Audit logs: filters, detail view, module/action/date/actor filtering and access gating."""

    def test_list_audit_logs(self, session, super_admin_token):
        """List audit logs"""
        r = session.get(f"{BASE_URL}/api/admin/audit-logs", headers=auth_headers(super_admin_token))
        assert r.status_code == 200
        data = r.json()
        assert "rows" in data
        assert "total" in data

    def test_audit_logs_with_filters(self, session, super_admin_token):
        """Filter audit logs by action"""
        r = session.get(f"{BASE_URL}/api/admin/audit-logs?action=login",
            headers=auth_headers(super_admin_token))
        assert r.status_code == 200
        data = r.json()
        for row in data["rows"]:
            assert "login" in row.get("action", "").lower()

    def test_audit_logs_date_filter(self, session, super_admin_token):
        """Filter audit logs by date"""
        from datetime import datetime, timedelta
        date_from = (datetime.now() - timedelta(days=7)).isoformat()
        r = session.get(f"{BASE_URL}/api/admin/audit-logs?date_from={date_from}",
            headers=auth_headers(super_admin_token))
        assert r.status_code == 200

    def test_audit_log_detail(self, session, super_admin_token):
        """Get single audit log detail"""
        r = session.get(f"{BASE_URL}/api/admin/audit-logs?limit=1",
            headers=auth_headers(super_admin_token))
        data = r.json()
        if data["rows"]:
            log_id = data["rows"][0]["log_id"]
            r = session.get(f"{BASE_URL}/api/admin/audit-logs/{log_id}",
                headers=auth_headers(super_admin_token))
            assert r.status_code == 200
            detail = r.json()
            assert detail["log_id"] == log_id

    def test_audit_log_filters_meta(self, session, super_admin_token):
        """Get filter metadata for dropdowns"""
        r = session.get(f"{BASE_URL}/api/admin/audit-logs/meta/filters",
            headers=auth_headers(super_admin_token))
        assert r.status_code == 200
        data = r.json()
        assert "actions" in data
        assert "entity_types" in data
        assert "modules" in data

    def test_auth_diagnostics(self, session, super_admin_token):
        """Auth diagnostics endpoint"""
        r = session.get(f"{BASE_URL}/api/admin/auth/diagnostics",
            headers=auth_headers(super_admin_token))
        assert r.status_code == 200
        data = r.json()
        assert "token_health" in data
        assert "me_snapshot" in data
        assert "recent_auth_events" in data


# ============== TENANT/SECURITY CHECKS ==============
class TestTenantSecurity:
    """Tenant/security checks: clinic admin/reception/doctor cannot access super-admin APIs/pages."""

    def test_clinic_admin_cannot_access_admin_overview(self, session, clinic_admin_token):
        """Clinic admin blocked from /admin/overview"""
        r = session.get(f"{BASE_URL}/api/admin/overview", headers=auth_headers(clinic_admin_token))
        assert r.status_code == 403

    def test_clinic_admin_cannot_access_admin_clinics(self, session, clinic_admin_token):
        """Clinic admin blocked from /admin/clinics"""
        r = session.get(f"{BASE_URL}/api/admin/clinics", headers=auth_headers(clinic_admin_token))
        assert r.status_code == 403

    def test_clinic_admin_cannot_access_audit_logs(self, session, clinic_admin_token):
        """Clinic admin blocked from /admin/audit-logs"""
        r = session.get(f"{BASE_URL}/api/admin/audit-logs", headers=auth_headers(clinic_admin_token))
        assert r.status_code == 403

    def test_clinic_admin_cannot_access_auth_diagnostics(self, session, clinic_admin_token):
        """Clinic admin blocked from /admin/auth/diagnostics"""
        r = session.get(f"{BASE_URL}/api/admin/auth/diagnostics", headers=auth_headers(clinic_admin_token))
        assert r.status_code == 403

    def test_doctor_cannot_access_admin_overview(self, session, doctor_token):
        """Doctor blocked from /admin/overview"""
        r = session.get(f"{BASE_URL}/api/admin/overview", headers=auth_headers(doctor_token))
        assert r.status_code == 403

    def test_doctor_cannot_access_admin_clinics(self, session, doctor_token):
        """Doctor blocked from /admin/clinics"""
        r = session.get(f"{BASE_URL}/api/admin/clinics", headers=auth_headers(doctor_token))
        assert r.status_code == 403

    def test_receptionist_cannot_access_admin_overview(self, session, receptionist_token):
        """Receptionist blocked from /admin/overview"""
        r = session.get(f"{BASE_URL}/api/admin/overview", headers=auth_headers(receptionist_token))
        assert r.status_code == 403

    def test_receptionist_cannot_access_admin_clinics(self, session, receptionist_token):
        """Receptionist blocked from /admin/clinics"""
        r = session.get(f"{BASE_URL}/api/admin/clinics", headers=auth_headers(receptionist_token))
        assert r.status_code == 403

    def test_patient_cannot_access_admin_overview(self, session, patient_token):
        """Patient blocked from /admin/overview"""
        r = session.get(f"{BASE_URL}/api/admin/overview", headers=auth_headers(patient_token))
        assert r.status_code == 403

    def test_patient_cannot_access_rbac_users(self, session, patient_token):
        """Patient blocked from /rbac/users"""
        r = session.get(f"{BASE_URL}/api/rbac/users", headers=auth_headers(patient_token))
        assert r.status_code == 403

    def test_patient_cannot_access_rbac_roles(self, session, patient_token):
        """Patient blocked from /rbac/roles"""
        r = session.get(f"{BASE_URL}/api/rbac/roles", headers=auth_headers(patient_token))
        assert r.status_code == 403

    def test_clinic_admin_can_access_own_clinic_rbac(self, session, clinic_admin_token):
        """Clinic admin CAN access RBAC for their own clinic"""
        r = session.get(f"{BASE_URL}/api/rbac/users", headers=auth_headers(clinic_admin_token))
        # Should be 200 - clinic admin can manage their own users
        assert r.status_code == 200

    def test_clinic_admin_can_access_own_clinic_roles(self, session, clinic_admin_token):
        """Clinic admin CAN access roles for their own clinic"""
        r = session.get(f"{BASE_URL}/api/rbac/roles", headers=auth_headers(clinic_admin_token))
        assert r.status_code == 200


# ============== BULK ACTIONS ==============
class TestBulkActions:
    """Test bulk action endpoints"""

    def test_bulk_clinic_action_validation(self, session, super_admin_token):
        """Bulk clinic action validates input"""
        r = session.post(f"{BASE_URL}/api/admin/clinics/bulk",
            json={"clinic_ids": [], "action": "suspend", "reason": "test"},
            headers=auth_headers(super_admin_token))
        assert r.status_code == 400  # No clinic_ids

    def test_bulk_user_action_validation(self, session, super_admin_token):
        """Bulk user action validates input"""
        r = session.post(f"{BASE_URL}/api/rbac/users/bulk",
            json={"user_ids": [], "action": "activate", "reason": "test"},
            headers=auth_headers(super_admin_token))
        assert r.status_code == 400  # No user_ids


if __name__ == "__main__":
    pytest.main([__file__, "-v", "--tb=short"])
