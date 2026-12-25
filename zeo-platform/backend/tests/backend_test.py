"""MediGenie backend pytest suite — covers auth, multi-tenant isolation,
public booking, clinical, billing, assistant, dashboards, super admin & impersonation."""
import os
import time
import uuid
from datetime import datetime, timedelta, timezone

import pytest
import requests

BASE_URL = os.environ.get(
    "REACT_APP_BACKEND_URL",
    # fallback to frontend/.env value at test start (do not hardcode in prod)
).rstrip("/") if os.environ.get("REACT_APP_BACKEND_URL") else "https://healthcare-cms-4.preview.emergentagent.com"

API = f"{BASE_URL}/api"

CREDS = {
    "super_admin":    ("superadmin@medigenie.in", "password123"),
    "clinic_admin":   ("admin@sunrise.in",        "password123"),
    "doctor":         ("anjali@sunrise.in",       "password123"),
    "receptionist":   ("reception@sunrise.in",    "password123"),
    "patient":        ("arjun@example.com",       "password123"),
    "clinic_admin_b": ("admin@citydental.in",     "password123"),
}


# ---------- helpers / fixtures ----------
def _login(email, password):
    r = requests.post(f"{API}/auth/login", json={"email": email, "password": password}, timeout=15)
    assert r.status_code == 200, f"login {email}: {r.status_code} {r.text}"
    return r.json()


def _hdr(token):
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture(scope="session")
def tokens():
    out = {}
    for role, (email, pw) in CREDS.items():
        out[role] = _login(email, pw)
    return out


def _next_weekday(days_ahead_min=1):
    """Get next Mon-Sat date (not Sunday=6) ahead at least N days."""
    d = (datetime.now(timezone.utc) + timedelta(days=days_ahead_min)).date()
    for _ in range(7):
        if d.weekday() != 6:
            return d
        d = d + timedelta(days=1)
    return d


# ---------- 1. Health ----------
def test_health():
    r = requests.get(f"{API}/health", timeout=10)
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}


# ---------- 2. Auth ----------
class TestAuth:
    @pytest.mark.parametrize("role", list(CREDS.keys()))
    def test_login_seeded(self, role):
        email, pw = CREDS[role]
        data = _login(email, pw)
        assert "token" in data and isinstance(data["token"], str) and data["token"]
        assert "user" in data
        assert data["user"]["email"] == email
        assert data["user"]["role"] in {"super_admin", "clinic_admin", "doctor", "receptionist", "patient"}

    def test_login_invalid(self):
        r = requests.post(f"{API}/auth/login", json={"email": "no@no.in", "password": "x"})
        assert r.status_code == 401

    def test_me(self, tokens):
        # clinic_admin should include clinic
        ca = tokens["clinic_admin"]
        r = requests.get(f"{API}/auth/me", headers=_hdr(ca["token"]))
        assert r.status_code == 200
        body = r.json()
        assert body["email"] == CREDS["clinic_admin"][0]
        assert body.get("clinic"), "clinic_admin /me should embed clinic"
        assert body["clinic"]["slug"] == "sunrise"
        # super admin (no clinic)
        sa = tokens["super_admin"]
        r2 = requests.get(f"{API}/auth/me", headers=_hdr(sa["token"]))
        assert r2.status_code == 200 and r2.json()["role"] == "super_admin"

    def test_register_clinic_unique(self):
        slug = f"testclinic{uuid.uuid4().hex[:6]}"
        email = f"admin+{uuid.uuid4().hex[:6]}@testclinic.in"
        payload = {
            "clinic_name": "Test Clinic",
            "clinic_slug": slug,
            "admin_name": "Test Admin",
            "admin_email": email,
            "admin_password": "password123",
            "admin_phone": "+910000000000",
        }
        r = requests.post(f"{API}/auth/register-clinic", json=payload)
        assert r.status_code == 200, r.text
        data = r.json()
        assert data["user"]["email"] == email and data["user"]["role"] == "clinic_admin"
        assert data["clinic_id"]
        # duplicate slug → 400
        r2 = requests.post(f"{API}/auth/register-clinic", json=payload)
        assert r2.status_code == 400


# ---------- 3. Public clinic + slots + book ----------
class TestPublicBooking:
    def test_public_clinic(self):
        r = requests.get(f"{API}/appointments/public/clinic/sunrise")
        assert r.status_code == 200
        body = r.json()
        assert body["clinic"]["slug"] == "sunrise"
        assert isinstance(body["services"], list) and body["services"]
        assert isinstance(body["doctors"], list) and body["doctors"]
        # Stash for re-use
        TestPublicBooking._svc = body["services"][0]["service_id"]
        TestPublicBooking._doc = body["doctors"][0]["doctor_id"]

    def test_public_clinic_not_found(self):
        r = requests.get(f"{API}/appointments/public/clinic/no-such-clinic-xyz")
        assert r.status_code == 404

    def test_public_slots(self):
        # use Anjali (general physician) availability Mon-Sat
        d = _next_weekday(1)
        r = requests.get(
            f"{API}/appointments/public/slots",
            params={
                "slug": "sunrise",
                "doctor_id": TestPublicBooking._doc,
                "service_id": TestPublicBooking._svc,
                "date": d.isoformat(),
            },
        )
        assert r.status_code == 200, r.text
        slots = r.json()["slots"]
        assert isinstance(slots, list)
        assert len(slots) > 0, f"Expected slots for {d} (weekday {d.weekday()})"
        TestPublicBooking._slot = slots[0]
        TestPublicBooking._all_slots_count = len(slots)
        TestPublicBooking._slot_date = d.isoformat()

    def test_public_book_consent_required(self):
        r = requests.post(
            f"{API}/appointments/public/book",
            params={"slug": "sunrise"},
            json={
                "doctor_id": TestPublicBooking._doc,
                "service_id": TestPublicBooking._svc,
                "appointment_datetime": TestPublicBooking._slot["start"],
                "patient_name": "Test Patient",
                "patient_phone": f"+9199{uuid.uuid4().int % 10**8:08d}",
                "consent": False,
            },
        )
        assert r.status_code == 400

    def test_public_book_success_and_slot_excluded(self):
        phone = f"+9199{uuid.uuid4().int % 10**8:08d}"
        r = requests.post(
            f"{API}/appointments/public/book",
            params={"slug": "sunrise"},
            json={
                "doctor_id": TestPublicBooking._doc,
                "service_id": TestPublicBooking._svc,
                "appointment_datetime": TestPublicBooking._slot["start"],
                "patient_name": "Test Patient Book",
                "patient_phone": phone,
                "patient_email": f"tb+{uuid.uuid4().hex[:6]}@x.in",
                "consent": True,
            },
        )
        assert r.status_code == 200, r.text
        assert r.json().get("appointment_id")
        # Re-fetch slots; booked one removed
        r2 = requests.get(
            f"{API}/appointments/public/slots",
            params={
                "slug": "sunrise",
                "doctor_id": TestPublicBooking._doc,
                "service_id": TestPublicBooking._svc,
                "date": TestPublicBooking._slot_date,
            },
        )
        slots2 = r2.json()["slots"]
        starts = {s["start"] for s in slots2}
        assert TestPublicBooking._slot["start"] not in starts, "Booked slot should be excluded"


# ---------- 4. Super Admin ----------
class TestSuperAdmin:
    def test_overview(self, tokens):
        r = requests.get(f"{API}/admin/overview", headers=_hdr(tokens["super_admin"]["token"]))
        assert r.status_code == 200
        body = r.json()
        for k in ("clinics_total", "clinics_active", "appointments_total",
                  "saas_monthly_revenue", "total_clinic_payment_volume"):
            assert k in body
        assert body["clinics_total"] >= 1

    def test_clinics_list(self, tokens):
        r = requests.get(f"{API}/admin/clinics", headers=_hdr(tokens["super_admin"]["token"]))
        assert r.status_code == 200
        body = r.json()
        assert isinstance(body, list) and body
        sunrise = next((c for c in body if c["slug"] == "sunrise"), None)
        assert sunrise is not None
        assert "admin" in sunrise and "appointments_count" in sunrise and "revenue" in sunrise

    def test_overview_forbidden_non_super(self, tokens):
        r = requests.get(f"{API}/admin/overview", headers=_hdr(tokens["clinic_admin"]["token"]))
        assert r.status_code == 403

    def test_impersonation_start_me_stop(self, tokens):
        sa_tok = tokens["super_admin"]["token"]
        # find sunrise admin
        clinics = requests.get(f"{API}/admin/clinics", headers=_hdr(sa_tok)).json()
        sunrise = next(c for c in clinics if c["slug"] == "sunrise")
        target_uid = sunrise["admin"]["user_id"]

        r = requests.post(
            f"{API}/admin/impersonate/start",
            json={"impersonated_user_id": target_uid, "reason": "support-test"},
            headers=_hdr(sa_tok),
        )
        assert r.status_code == 200, r.text
        imp_id = r.json()["impersonation_id"]
        assert imp_id

        # Same super-admin token now resolves to impersonated user
        me = requests.get(f"{API}/auth/me", headers=_hdr(sa_tok)).json()
        assert me["email"] == CREDS["clinic_admin"][0]
        assert me.get("impersonated_by") and me.get("impersonator")

        # Stop
        r2 = requests.post(f"{API}/admin/impersonate/stop", headers=_hdr(sa_tok))
        assert r2.status_code == 200 and r2.json()["ok"]

        me2 = requests.get(f"{API}/auth/me", headers=_hdr(sa_tok)).json()
        assert me2["email"] == CREDS["super_admin"][0]
        assert "impersonated_by" not in me2


# ---------- 5. Multi-tenant isolation ----------
class TestTenantIsolation:
    def test_clinic_admin_patients_only_own_clinic(self, tokens):
        a = requests.get(f"{API}/clinic/patients", headers=_hdr(tokens["clinic_admin"]["token"]))
        b = requests.get(f"{API}/clinic/patients", headers=_hdr(tokens["clinic_admin_b"]["token"]))
        assert a.status_code == 200 and b.status_code == 200
        # Their clinic_id should not appear in each other's result
        ca_cid = requests.get(f"{API}/auth/me", headers=_hdr(tokens["clinic_admin"]["token"])).json()["clinic_id"]
        cb_cid = requests.get(f"{API}/auth/me", headers=_hdr(tokens["clinic_admin_b"]["token"])).json()["clinic_id"]
        assert ca_cid != cb_cid
        for p in a.json():
            assert p["clinic_id"] == ca_cid
        for p in b.json():
            assert p["clinic_id"] == cb_cid


# ---------- 6. Clinic Admin: create doctor & service ----------
class TestClinicAdminCRUD:
    def test_create_doctor_and_login(self, tokens):
        email = f"doc+{uuid.uuid4().hex[:6]}@sunrise.in"
        r = requests.post(
            f"{API}/clinic/doctors",
            json={"name": "Dr Test", "email": email, "specialization": "General",
                  "consultation_fee": 500, "password": "password123"},
            headers=_hdr(tokens["clinic_admin"]["token"]),
        )
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["doctor_id"] and body["user_id"]
        # the new doctor can login
        d = _login(email, "password123")
        assert d["user"]["role"] == "doctor"

    def test_create_service(self, tokens):
        r = requests.post(
            f"{API}/clinic/services",
            json={"name": f"Test-Svc-{uuid.uuid4().hex[:4]}",
                  "duration_minutes": 20, "price": 300},
            headers=_hdr(tokens["clinic_admin"]["token"]),
        )
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["service_id"] and body["clinic_id"]


# ---------- 7. Doctor clinical flow ----------
class TestDoctorFlow:
    def test_doctor_lists_only_own_encounters(self, tokens):
        r = requests.get(f"{API}/encounters", headers=_hdr(tokens["doctor"]["token"]))
        assert r.status_code == 200
        rows = r.json()
        # All encounters should belong to Anjali (the logged-in doctor)
        me = requests.get(f"{API}/auth/me", headers=_hdr(tokens["doctor"]["token"])).json()
        # find anjali's doctor profile via clinic doctor list
        docs = requests.get(f"{API}/clinic/doctors", headers=_hdr(tokens["doctor"]["token"])).json()
        anjali = next((d for d in docs if d["user_id"] == me["user_id"]), None)
        assert anjali is not None
        for e in rows:
            assert e["doctor_id"] == anjali["doctor_id"]

    def test_update_encounter_and_prescribe_and_followup(self, tokens):
        tok = tokens["doctor"]["token"]
        rows = requests.get(f"{API}/encounters", headers=_hdr(tok)).json()
        if not rows:
            pytest.skip("No seeded encounters for doctor")
        enc = rows[0]
        # PATCH encounter
        r = requests.patch(
            f"{API}/encounters/{enc['encounter_id']}",
            json={
                "vitals": {"bp": "120/80", "pulse": "72", "temp": "98.6"},
                "diagnosis": "Viral fever (test)",
                "status": "Completed",
            },
            headers=_hdr(tok),
        )
        assert r.status_code == 200, r.text
        # GET back & verify
        g = requests.get(f"{API}/encounters/{enc['encounter_id']}", headers=_hdr(tok)).json()
        assert g["encounter"]["status"] == "Completed"
        assert g["encounter"]["diagnosis"] == "Viral fever (test)"
        assert g["encounter"]["vitals"].get("bp") == "120/80"

        # Prescription
        rx = requests.post(
            f"{API}/prescriptions",
            json={
                "encounter_id": enc["encounter_id"],
                "items": [{"medicine_name": "Paracetamol", "strength": "500mg",
                           "dosage": "1 tab", "frequency": "TID", "duration": "5d"}],
                "notes": "After food",
            },
            headers=_hdr(tok),
        )
        assert rx.status_code == 200, rx.text
        assert rx.json()["prescription_id"]

        # Followup
        fu_date = (datetime.now(timezone.utc) + timedelta(days=7)).date().isoformat()
        fu = requests.post(
            f"{API}/followups",
            json={
                "patient_id": enc["patient_id"],
                "doctor_id": enc["doctor_id"],
                "previous_encounter_id": enc["encounter_id"],
                "recommended_date": fu_date,
                "reason": "Review",
            },
            headers=_hdr(tok),
        )
        assert fu.status_code == 200, fu.text
        assert fu.json()["followup_id"]


# ---------- 8. Receptionist ----------
class TestReceptionist:
    def test_status_update_and_create_appointment(self, tokens):
        rt = tokens["receptionist"]["token"]
        # find an appointment in this clinic
        rows = requests.get(f"{API}/appointments", headers=_hdr(rt)).json()
        assert isinstance(rows, list)
        if rows:
            a = rows[0]
            # status update
            r = requests.patch(
                f"{API}/appointments/{a['appointment_id']}/status",
                params={"status": "Checked In"},
                headers=_hdr(rt),
            )
            assert r.status_code == 200, r.text

        # create new appointment using existing patient + service + doctor
        patients = requests.get(f"{API}/clinic/patients", headers=_hdr(rt)).json()
        services = requests.get(f"{API}/clinic/services", headers=_hdr(rt)).json()
        doctors = requests.get(f"{API}/clinic/doctors", headers=_hdr(rt)).json()
        assert patients and services and doctors
        d = _next_weekday(2)
        when = datetime.combine(d, datetime.min.time(),
                                tzinfo=timezone.utc).replace(hour=11, minute=30).isoformat()
        r2 = requests.post(
            f"{API}/appointments",
            json={
                "patient_id": patients[0]["patient_id"],
                "doctor_id": doctors[0]["doctor_id"],
                "service_id": services[0]["service_id"],
                "appointment_datetime": when,
                "notes": "Test booking by receptionist",
            },
            headers=_hdr(rt),
        )
        assert r2.status_code == 200, r2.text
        assert r2.json()["appointment_id"]


# ---------- 9. Billing ----------
class TestBilling:
    def test_create_invoice_and_payment(self, tokens):
        tok = tokens["clinic_admin"]["token"]
        patients = requests.get(f"{API}/clinic/patients", headers=_hdr(tok)).json()
        services = requests.get(f"{API}/clinic/services", headers=_hdr(tok)).json()
        assert patients and services
        # Build items: 2 * 100 with 10% tax (=20) + discount 5 → total 215
        items = [{
            "description": services[0]["name"],
            "service_id": services[0]["service_id"],
            "quantity": 2, "unit_price": 100, "tax_rate": 10, "total": 0,
        }]
        r = requests.post(
            f"{API}/billing/invoices",
            json={"patient_id": patients[0]["patient_id"], "items": items, "discount": 5},
            headers=_hdr(tok),
        )
        assert r.status_code == 200, r.text
        inv = r.json()
        assert inv["subtotal"] == 200
        assert inv["tax_amount"] == 20
        assert inv["total"] == 215
        assert inv["status"] == "Pending"

        # Partial payment
        r2 = requests.post(
            f"{API}/billing/invoices/{inv['invoice_id']}/payments",
            json={"amount": 100, "method": "Cash"},
            headers=_hdr(tok),
        )
        assert r2.status_code == 200, r2.text
        got = requests.get(f"{API}/billing/invoices/{inv['invoice_id']}", headers=_hdr(tok)).json()["invoice"]
        assert got["status"] == "Partial"
        assert got["paid_amount"] == 100

        # Settle
        r3 = requests.post(
            f"{API}/billing/invoices/{inv['invoice_id']}/payments",
            json={"amount": 115, "method": "UPI"},
            headers=_hdr(tok),
        )
        assert r3.status_code == 200
        got2 = requests.get(f"{API}/billing/invoices/{inv['invoice_id']}", headers=_hdr(tok)).json()["invoice"]
        assert got2["status"] == "Paid"
        assert got2["balance_amount"] == 0


# ---------- 10. Assistant ----------
class TestAssistant:
    @pytest.mark.parametrize("role,prompt", [
        ("super_admin",   "total revenue"),
        ("clinic_admin",  "sales today"),
        ("doctor",        "appointments today"),
        ("patient",       "next appointment"),
        ("receptionist",  "who is waiting"),
    ])
    def test_role_aware_ask(self, tokens, role, prompt):
        r = requests.post(
            f"{API}/assistant/ask",
            json={"message": prompt},
            headers=_hdr(tokens[role]["token"]),
        )
        assert r.status_code == 200, f"{role}/{prompt}: {r.status_code} {r.text}"
        body = r.json()
        # Accept either {answer/response/reply/text}
        text = body.get("answer") or body.get("response") or body.get("reply") or body.get("text") or ""
        assert isinstance(body, dict)
        assert text or any(isinstance(v, str) and v.strip() for v in body.values()), f"empty response for {role}"

    def test_suggestions(self, tokens):
        for role in ("super_admin", "clinic_admin", "doctor", "receptionist", "patient"):
            r = requests.get(f"{API}/assistant/suggestions", headers=_hdr(tokens[role]["token"]))
            assert r.status_code == 200, f"{role}: {r.text}"
            body = r.json()
            # body likely a list of suggested prompts
            assert (isinstance(body, list) and body) or (isinstance(body, dict) and body), f"no suggestions for {role}"

    def test_patient_pending_invoice(self, tokens):
        r = requests.post(
            f"{API}/assistant/ask",
            json={"message": "do I have any pending invoice"},
            headers=_hdr(tokens["patient"]["token"]),
        )
        assert r.status_code == 200, r.text
        body = r.json()
        text = (body.get("answer") or body.get("response") or body.get("reply") or body.get("text") or
                str(body)).lower()
        # Should mention invoice / pending / amount info
        assert ("invoice" in text or "pending" in text or "₹" in text or "inr" in text or "amount" in text), \
            f"Patient pending-invoice answer suspicious: {text[:300]}"


# ---------- 11. Dashboards ----------
class TestDashboards:
    @pytest.mark.parametrize("role,path", [
        ("clinic_admin", "clinic"),
        ("doctor",       "doctor"),
        ("receptionist", "reception"),
        ("patient",      "patient"),
    ])
    def test_dashboard(self, tokens, role, path):
        r = requests.get(f"{API}/dashboard/{path}", headers=_hdr(tokens[role]["token"]))
        assert r.status_code == 200, f"{path}: {r.text}"
        body = r.json()
        assert isinstance(body, dict) and body
