"""Iteration 4 security tests — SEC-001..SEC-005 + P3 hardening.

Covers:
- SEC-001 JWT secret hardening + iss enforcement
- SEC-002 CORS allowlist
- SEC-003 appointment status authz (role + tenant + doctor-ownership)
- SEC-004 no shared default password
- SEC-005 CSV formula-injection guard
- P3 rate-limit + regex escape
"""
import os
import time
import uuid
import jwt
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "https://healthcare-cms-4.preview.emergentagent.com").rstrip("/")
ALLOWED_ORIGIN = "https://healthcare-cms-4.preview.emergentagent.com"

# ---- helpers --------------------------------------------------------------

def _login(email, password, ip=None):
    headers = {"Content-Type": "application/json"}
    if ip:
        headers["X-Forwarded-For"] = ip
    r = requests.post(f"{BASE_URL}/api/auth/login",
                      json={"email": email, "password": password},
                      headers=headers, timeout=15)
    return r


@pytest.fixture(scope="module")
def fake_ip():
    # unique per-test-module IP so rate-limit buckets do not collide with other suites
    return f"10.99.{int(time.time()) % 250}.{os.getpid() % 250}"


@pytest.fixture(scope="module")
def super_token(fake_ip, test_user_password):
    r = _login("superadmin@medigenie.in", password=test_user_password, ip=fake_ip)
    assert r.status_code == 200, r.text
    return r.json()["token"]


@pytest.fixture(scope="module")
def sunrise_admin_token(fake_ip, test_user_password):
    r = _login("admin@sunrise.in", password=test_user_password, ip=fake_ip)
    assert r.status_code == 200, r.text
    return r.json()["token"]


@pytest.fixture(scope="module")
def citydental_admin_token(fake_ip, test_user_password):
    r = _login("admin@citydental.in", password=test_user_password, ip=fake_ip)
    assert r.status_code == 200, r.text
    return r.json()["token"]


@pytest.fixture(scope="module")
def doctor_token(fake_ip, test_user_password):
    r = _login("anjali@sunrise.in", password=test_user_password, ip=fake_ip)
    assert r.status_code == 200, r.text
    return r.json()["token"]


@pytest.fixture(scope="module")
def patient_token(fake_ip, test_user_password):
    r = _login("arjun@example.com", password=test_user_password, ip=fake_ip)
    assert r.status_code == 200, r.text
    return r.json()["token"]


def _auth(token, ip=None):
    h = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    if ip:
        h["X-Forwarded-For"] = ip
    return h


# ---- SEC-001 --------------------------------------------------------------

class TestSEC001JWTSecret:
    def test_app_booted_ok(self):
        r = requests.get(f"{BASE_URL}/api/health", timeout=10)
        assert r.status_code == 200

    def test_forged_token_with_old_fallback_rejected(self, fake_ip, test_legacy_jwt_secret):
        forged = jwt.encode(
            {"sub": "user_super", "iss": "medigenie",
             "iat": int(time.time()), "exp": int(time.time()) + 3600},
            test_legacy_jwt_secret, algorithm="HS256",
        )
        r = requests.get(f"{BASE_URL}/api/auth/me",
                         headers=_auth(forged, ip=fake_ip), timeout=10)
        assert r.status_code == 401

    def test_valid_token_works(self, super_token, fake_ip):
        r = requests.get(f"{BASE_URL}/api/auth/me",
                         headers=_auth(super_token, ip=fake_ip), timeout=10)
        assert r.status_code == 200
        assert r.json().get("email") == "superadmin@medigenie.in"

    def test_token_missing_iss_rejected(self, fake_ip):
        # Sign with the right secret but wrong issuer — decode_jwt must reject
        secret = os.environ.get("JWT_SECRET", "")
        if not secret:
            pytest.skip("JWT_SECRET not in test env; iss check exercised via login-token roundtrip")
        bad = jwt.encode(
            {"sub": "user_super", "iss": "evil",
             "iat": int(time.time()), "exp": int(time.time()) + 3600},
            secret, algorithm="HS256",
        )
        r = requests.get(f"{BASE_URL}/api/auth/me",
                         headers=_auth(bad, ip=fake_ip), timeout=10)
        assert r.status_code == 401


# ---- SEC-002 CORS ---------------------------------------------------------

class TestSEC002CORS:
    def test_disallowed_origin_not_reflected(self):
        r = requests.options(
            f"{BASE_URL}/api/health",
            headers={
                "Origin": "https://evil.com",
                "Access-Control-Request-Method": "GET",
                "Access-Control-Request-Headers": "authorization",
            }, timeout=10,
        )
        acao = r.headers.get("access-control-allow-origin", "")
        assert acao != "https://evil.com"
        assert acao != "*"

    def test_allowed_origin_reflected(self):
        r = requests.options(
            f"{BASE_URL}/api/health",
            headers={
                "Origin": ALLOWED_ORIGIN,
                "Access-Control-Request-Method": "GET",
                "Access-Control-Request-Headers": "authorization",
            }, timeout=10,
        )
        # CORSMiddleware returns 200 for valid preflight
        assert r.status_code in (200, 204)
        assert r.headers.get("access-control-allow-origin") == ALLOWED_ORIGIN


# ---- SEC-003 appointment status authz -------------------------------------

def _find_sunrise_appt(token, ip):
    r = requests.get(f"{BASE_URL}/api/appointments",
                     headers=_auth(token, ip=ip), timeout=10)
    assert r.status_code == 200, r.text
    return r.json()


class TestSEC003ApptStatusAuthz:
    @pytest.fixture(scope="class")
    def sunrise_appt(self, sunrise_admin_token, fake_ip):
        appts = _find_sunrise_appt(sunrise_admin_token, fake_ip)
        if not appts:
            pytest.skip("No sunrise appointment fixtures available")
        return appts[0]

    def test_patient_forbidden(self, sunrise_appt, patient_token, fake_ip):
        aid = sunrise_appt["appointment_id"]
        r = requests.patch(
            f"{BASE_URL}/api/appointments/{aid}/status?status=Cancelled",
            headers=_auth(patient_token, ip=fake_ip), timeout=10,
        )
        assert r.status_code == 403

    def test_cross_tenant_admin_forbidden(self, sunrise_appt, citydental_admin_token, fake_ip):
        aid = sunrise_appt["appointment_id"]
        r = requests.patch(
            f"{BASE_URL}/api/appointments/{aid}/status?status=Cancelled",
            headers=_auth(citydental_admin_token, ip=fake_ip), timeout=10,
        )
        assert r.status_code == 403

    def test_owning_clinic_admin_succeeds(self, sunrise_appt, sunrise_admin_token, fake_ip):
        aid = sunrise_appt["appointment_id"]
        r = requests.patch(
            f"{BASE_URL}/api/appointments/{aid}/status?status=Confirmed",
            headers=_auth(sunrise_admin_token, ip=fake_ip), timeout=10,
        )
        assert r.status_code == 200, r.text

    def test_doctor_non_owner_forbidden(self, sunrise_admin_token, doctor_token, fake_ip):
        # find appt NOT belonging to doctor anjali (use a different doctor's appt if available)
        appts = _find_sunrise_appt(sunrise_admin_token, fake_ip)
        # Find anjali's doctor_id
        # Get profile via /api/auth/me for doctor — clinic doctors collection
        r_docs = requests.get(f"{BASE_URL}/api/clinic/doctors",
                              headers=_auth(sunrise_admin_token, ip=fake_ip), timeout=10)
        if r_docs.status_code != 200:
            pytest.skip("cannot enumerate doctors")
        docs = r_docs.json() if isinstance(r_docs.json(), list) else r_docs.json().get("doctors", [])
        # anjali doctor_id
        anjali = next((d for d in docs if (d.get("email") or "").lower() == "anjali@sunrise.in"), None)
        if not anjali:
            pytest.skip("anjali doctor profile not found")
        other_appt = next(
            (a for a in appts if a.get("doctor_id") != anjali.get("doctor_id")),
            None,
        )
        if not other_appt:
            pytest.skip("no appointment owned by a different doctor")
        r = requests.patch(
            f"{BASE_URL}/api/appointments/{other_appt['appointment_id']}/status?status=Cancelled",
            headers=_auth(doctor_token, ip=fake_ip), timeout=10,
        )
        assert r.status_code == 403


# ---- SEC-004 no shared default password -----------------------------------

class TestSEC004NoSharedPassword:
    def test_rbac_create_user_returns_temp_password(self, super_token, fake_ip):
        email = f"TEST_sec4_{uuid.uuid4().hex[:8]}@example.com"
        r = requests.post(
            f"{BASE_URL}/api/rbac/users",
            json={"name": "TEST SEC4", "email": email,
                  "role_slug_fallback": "receptionist"},
            headers=_auth(super_token, ip=fake_ip), timeout=15,
        )
        assert r.status_code == 200, r.text
        body = r.json()
        assert "temp_password" in body and isinstance(body["temp_password"], str)
        assert len(body["temp_password"]) == 14
        assert body.get("must_change_password") is True
        # Login with temp password must work
        lr = _login(email, password=body["temp_password"], ip=fake_ip)
        assert lr.status_code == 200, lr.text
        # Login with a known invalid seeded-password candidate must NOT work
        bad = _login(email, password="__invalid_test_password__", ip=fake_ip)
        assert bad.status_code == 401

    def test_rbac_create_user_with_explicit_password_no_temp(self, super_token, fake_ip):
        email = f"TEST_sec4b_{uuid.uuid4().hex[:8]}@example.com"
        r = requests.post(
            f"{BASE_URL}/api/rbac/users",
            json={"name": "TEST SEC4B", "email": email,
                  "password": "MyOwnStrongPw!9",
                  "role_slug_fallback": "receptionist"},
            headers=_auth(super_token, ip=fake_ip), timeout=15,
        )
        assert r.status_code == 200, r.text
        body = r.json()
        assert "temp_password" not in body


# ---- SEC-005 CSV formula injection ----------------------------------------

class TestSEC005CSVFormula:
    def test_patients_csv_neutralizes_formula(self, sunrise_admin_token, fake_ip):
        # Create patient with formula name via clinic API
        evil_name = "=cmd|calc"
        r = requests.post(
            f"{BASE_URL}/api/clinic/patients",
            json={"name": evil_name, "phone": f"9{int(time.time())%10000000:07d}",
                  "gender": "Male"},
            headers=_auth(sunrise_admin_token, ip=fake_ip), timeout=15,
        )
        assert r.status_code in (200, 201), r.text
        # Now export
        ex = requests.get(f"{BASE_URL}/api/export/patients.csv",
                          headers=_auth(sunrise_admin_token, ip=fake_ip), timeout=20)
        assert ex.status_code == 200, ex.text
        body = ex.text
        # The evil_name itself must not appear unescaped (without leading apostrophe)
        assert "'=cmd|calc" in body or "'=cmd" in body
        # Bare formula prefix should NOT be present as first char of a name cell
        # A simple line scan: any line containing the marker must use the quoted form
        for line in body.splitlines():
            if "cmd|calc" in line:
                # this row must have the apostrophe-prefixed cell
                assert "'=cmd|calc" in line, f"Unsafe row: {line}"

    def test_patients_csv_neutralizes_formula_with_leading_whitespace(self, sunrise_admin_token, fake_ip):
        # Excel also evaluates cells that start with whitespace then '=';
        # _safe_cell must lstrip first then check trigger.
        evil_name = " =wscmd|wscalc"
        r = requests.post(
            f"{BASE_URL}/api/clinic/patients",
            json={"name": evil_name, "phone": f"8{int(time.time())%10000000:07d}",
                  "gender": "Male"},
            headers=_auth(sunrise_admin_token, ip=fake_ip), timeout=15,
        )
        assert r.status_code in (200, 201), r.text
        ex = requests.get(f"{BASE_URL}/api/export/patients.csv",
                          headers=_auth(sunrise_admin_token, ip=fake_ip), timeout=20)
        assert ex.status_code == 200, ex.text
        body = ex.text
        # Find the row that contains our specific marker
        found = False
        for line in body.splitlines():
            if "wscmd|wscalc" in line:
                found = True
                # The cell must be apostrophe-prefixed (leading-whitespace formula neutralized)
                assert "' =wscmd|wscalc" in line or "'=wscmd|wscalc" in line, f"Unsafe row: {line}"
        assert found, "Created patient with leading-whitespace formula not found in export"


# ---- P3 rate-limit --------------------------------------------------------

class TestRateLimit:
    def test_login_rate_limit_429(self):
        ip = f"203.0.113.{int(time.time()) % 250}"
        statuses = []
        for _ in range(12):
            r = _login("noone@example.com", password="__wrong_test_password__", ip=ip)
            statuses.append(r.status_code)
            if r.status_code == 429:
                assert "Retry-After" in {k.title() for k in r.headers.keys()} or \
                       "retry-after" in {k.lower() for k in r.headers.keys()}
                break
        assert 429 in statuses, f"Did not hit 429 — statuses={statuses}"


# ---- P3 regex escape ------------------------------------------------------

class TestRegexEscape:
    def test_rbac_users_regex_safe(self, super_token, fake_ip):
        r = requests.get(
            f"{BASE_URL}/api/rbac/users",
            params={"q": "*+special.chars.[regex]"},
            headers=_auth(super_token, ip=fake_ip), timeout=10,
        )
        assert r.status_code == 200, r.text
        assert isinstance(r.json(), list)

    def test_clinic_patients_regex_safe(self, sunrise_admin_token, fake_ip):
        r = requests.get(
            f"{BASE_URL}/api/clinic/patients",
            params={"q": "^.*$"},
            headers=_auth(sunrise_admin_token, ip=fake_ip), timeout=10,
        )
        assert r.status_code == 200, r.text
