"""Phase 2 QA Sprint — Clinic-side modules comprehensive testing.

Covers:
- Clinic Admin dashboard role-based cards
- Doctor dashboard and Reception dashboard
- Appointments module (/api/clinic/appointments-x): filters, search, sort, pagination, actions
- Calendar feed (/api/clinic/appointments-x/calendar)
- Doctor module (/api/clinic/doctors-x): CRUD, schedules, leaves, blocked slots
- Services module (/api/clinic/services-x): CRUD, doctor assignments
- Slot generation (/api/clinic/slots/available)
- Role gates and tenant isolation
"""
import os
import pytest
import requests
from datetime import datetime, timezone, timedelta

BASE = os.environ.get("REACT_APP_BACKEND_URL", "").rstrip("/")
API = f"{BASE}/api"

CREDS = {
    "super":   ("superadmin@medigenie.in", "password123"),
    "admin":   ("admin@sunrise.in", "password123"),
    "doctor":  ("anjali@sunrise.in", "password123"),
    "recept":  ("reception@sunrise.in", "password123"),
    "patient": ("arjun@example.com", "password123"),
    "other":   ("admin@citydental.in", "password123"),  # Different clinic
}


def login(email, password, retries=3):
    import time
    for attempt in range(retries):
        r = requests.post(f"{API}/auth/login", json={"email": email, "password": password}, timeout=15)
        if r.status_code == 200:
            return r.json()["token"]
        if r.status_code == 429:
            # Rate limited - wait and retry
            wait_time = 60 if attempt == 0 else 30
            print(f"Rate limited for {email}, waiting {wait_time}s...")
            time.sleep(wait_time)
            continue
        break
    assert r.status_code == 200, f"Login failed for {email}: {r.status_code} {r.text}"
    return r.json()["token"]


def H(tok):
    return {"Authorization": f"Bearer {tok}", "Content-Type": "application/json"}


@pytest.fixture(scope="module")
def ctx():
    """Setup context with tokens and seed data references."""
    tokens = {k: login(*v) for k, v in CREDS.items()}
    
    # Get seed data for Sunrise clinic
    pats = requests.get(f"{API}/clinic/patients", headers=H(tokens["admin"]), timeout=15).json()
    docs = requests.get(f"{API}/clinic/doctors-x", headers=H(tokens["admin"]), timeout=15).json()
    svcs = requests.get(f"{API}/clinic/services-x", headers=H(tokens["admin"]), timeout=15).json()
    appts = requests.get(f"{API}/clinic/appointments-x", headers=H(tokens["admin"]), timeout=20).json()
    
    return {
        "tokens": tokens,
        "patients": pats,
        "doctors": docs,
        "services": svcs,
        "appointments": appts,
        "patient_id": pats[0]["patient_id"] if pats else None,
        "doctor_id": docs[0]["doctor_id"] if docs else None,
        "service_id": svcs[0]["service_id"] if svcs else None,
    }


# ============================================================
# DASHBOARD TESTS
# ============================================================
class TestDashboards:
    """Test dashboard endpoints for different roles."""
    
    def test_clinic_dashboard_admin(self, ctx):
        """Clinic admin can access clinic dashboard with all stats."""
        r = requests.get(f"{API}/dashboard/clinic", headers=H(ctx["tokens"]["admin"]), timeout=15)
        assert r.status_code == 200, r.text
        data = r.json()
        # Verify expected keys
        expected_keys = [
            "appointments_today", "today_revenue", "monthly_revenue",
            "active_doctors", "total_patients", "services_total",
            "followups_due_today", "appointments_chart"
        ]
        for key in expected_keys:
            assert key in data, f"Missing key: {key}"
    
    def test_doctor_dashboard(self, ctx):
        """Doctor can access their own dashboard."""
        r = requests.get(f"{API}/dashboard/doctor", headers=H(ctx["tokens"]["doctor"]), timeout=15)
        assert r.status_code == 200, r.text
        data = r.json()
        expected_keys = ["appointments_today", "open_encounters", "followups_pending", "completed_week"]
        for key in expected_keys:
            assert key in data, f"Missing key: {key}"
    
    def test_reception_dashboard(self, ctx):
        """Receptionist can access reception dashboard."""
        r = requests.get(f"{API}/dashboard/reception", headers=H(ctx["tokens"]["recept"]), timeout=15)
        assert r.status_code == 200, r.text
        data = r.json()
        expected_keys = ["appointments_today", "waiting", "in_consultation", "pending_invoices"]
        for key in expected_keys:
            assert key in data, f"Missing key: {key}"
    
    def test_patient_dashboard(self, ctx):
        """Patient can access patient dashboard."""
        r = requests.get(f"{API}/dashboard/patient", headers=H(ctx["tokens"]["patient"]), timeout=15)
        assert r.status_code == 200, r.text
        data = r.json()
        expected_keys = ["upcoming_appointments", "prescriptions", "pending_invoices"]
        for key in expected_keys:
            assert key in data, f"Missing key: {key}"


# ============================================================
# APPOINTMENTS MODULE TESTS
# ============================================================
class TestAppointmentsList:
    """Test appointments list with filters, search, sort."""
    
    def test_list_basic(self, ctx):
        """Basic list returns enriched appointments."""
        r = requests.get(f"{API}/clinic/appointments-x", headers=H(ctx["tokens"]["admin"]), timeout=20)
        assert r.status_code == 200, r.text
        rows = r.json()
        assert isinstance(rows, list)
        if rows:
            row = rows[0]
            for k in ("appointment_id", "patient", "doctor", "service", "has_encounter", "payment_status"):
                assert k in row, f"Missing key: {k}"
    
    def test_list_status_filter(self, ctx):
        """Filter by status works."""
        for status in ["Scheduled", "Completed", "Cancelled"]:
            r = requests.get(f"{API}/clinic/appointments-x",
                           params={"status_filter": status},
                           headers=H(ctx["tokens"]["admin"]), timeout=20)
            assert r.status_code == 200, r.text
            for row in r.json():
                assert row["status"] == status
    
    def test_list_source_filter(self, ctx):
        """Filter by source works."""
        for source in ["online", "manual", "followup"]:
            r = requests.get(f"{API}/clinic/appointments-x",
                           params={"source": source},
                           headers=H(ctx["tokens"]["admin"]), timeout=20)
            assert r.status_code == 200, r.text
            for row in r.json():
                assert row.get("source") == source
    
    def test_list_date_range(self, ctx):
        """Filter by date range works."""
        date_from = (datetime.now(timezone.utc) - timedelta(days=30)).date().isoformat()
        date_to = (datetime.now(timezone.utc) + timedelta(days=30)).date().isoformat()
        r = requests.get(f"{API}/clinic/appointments-x",
                        params={"date_from": date_from, "date_to": date_to},
                        headers=H(ctx["tokens"]["admin"]), timeout=20)
        assert r.status_code == 200, r.text
    
    def test_list_slot_window_filter(self, ctx):
        """Filter by slot window (morning/afternoon/evening)."""
        r = requests.get(f"{API}/clinic/appointments-x",
                        params={"slot_window": "morning"},
                        headers=H(ctx["tokens"]["admin"]), timeout=20)
        assert r.status_code == 200, r.text
        for row in r.json():
            h = datetime.fromisoformat(row["appointment_datetime"]).astimezone(timezone.utc).hour
            assert 6 <= h < 12, f"slot_window=morning returned hour {h}"
    
    def test_list_search_patient(self, ctx):
        """Search by patient name/phone."""
        if not ctx["appointments"]:
            pytest.skip("No appointments")
        target = ctx["appointments"][0].get("patient", {}).get("name", "")[:3].lower()
        if not target:
            pytest.skip("No patient name")
        r = requests.get(f"{API}/clinic/appointments-x",
                        params={"q": target},
                        headers=H(ctx["tokens"]["admin"]), timeout=20)
        assert r.status_code == 200, r.text
    
    def test_list_has_encounter_filter(self, ctx):
        """Filter by has_encounter."""
        r = requests.get(f"{API}/clinic/appointments-x",
                        params={"has_encounter": "true"},
                        headers=H(ctx["tokens"]["admin"]), timeout=20)
        assert r.status_code == 200, r.text
        for row in r.json():
            assert row["has_encounter"] is True
    
    def test_list_is_followup_filter(self, ctx):
        """Filter by is_followup."""
        r = requests.get(f"{API}/clinic/appointments-x",
                        params={"is_followup": "false"},
                        headers=H(ctx["tokens"]["admin"]), timeout=20)
        assert r.status_code == 200, r.text
        for row in r.json():
            assert not row.get("followup_id")


class TestAppointmentDetail:
    """Test appointment detail endpoint."""
    
    def test_detail_enriched(self, ctx):
        """Detail returns enriched data with related entities."""
        if not ctx["appointments"]:
            pytest.skip("No appointments")
        aid = ctx["appointments"][0]["appointment_id"]
        r = requests.get(f"{API}/clinic/appointments-x/{aid}/detail",
                        headers=H(ctx["tokens"]["admin"]), timeout=15)
        assert r.status_code == 200, r.text
        body = r.json()
        for k in ("patient", "doctor", "service", "encounter", "invoice", "followup", "activity"):
            assert k in body, f"Missing key: {k}"
    
    def test_detail_tenant_isolation(self, ctx):
        """Other clinic cannot access appointment detail."""
        if not ctx["appointments"]:
            pytest.skip("No appointments")
        aid = ctx["appointments"][0]["appointment_id"]
        r = requests.get(f"{API}/clinic/appointments-x/{aid}/detail",
                        headers=H(ctx["tokens"]["other"]), timeout=15)
        assert r.status_code == 404


class TestAppointmentActions:
    """Test appointment status transitions and actions."""
    
    def _create_appt(self, ctx, days_ahead=2):
        """Helper to create a test appointment."""
        dt = (datetime.now(timezone.utc) + timedelta(days=days_ahead)).replace(microsecond=0).isoformat()
        payload = {
            "patient_id": ctx["patient_id"],
            "doctor_id": ctx["doctor_id"],
            "service_id": ctx["service_id"],
            "appointment_datetime": dt,
            "source": "manual",
            "notes": "TEST_iter24_phase2",
        }
        r = requests.post(f"{API}/appointments", headers=H(ctx["tokens"]["admin"]), json=payload, timeout=15)
        assert r.status_code in (200, 201), r.text
        return r.json()
    
    def test_check_in(self, ctx):
        """Check-in action works."""
        if not ctx["patient_id"]:
            pytest.skip("No patient")
        a = self._create_appt(ctx, days_ahead=3)
        aid = a["appointment_id"]
        r = requests.post(f"{API}/clinic/appointments-x/{aid}/check-in",
                         headers=H(ctx["tokens"]["admin"]), timeout=15)
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "Checked In"
    
    def test_complete(self, ctx):
        """Complete action works."""
        if not ctx["patient_id"]:
            pytest.skip("No patient")
        a = self._create_appt(ctx, days_ahead=4)
        aid = a["appointment_id"]
        # First check-in
        requests.post(f"{API}/clinic/appointments-x/{aid}/check-in",
                     headers=H(ctx["tokens"]["admin"]), timeout=15)
        # Then complete
        r = requests.post(f"{API}/clinic/appointments-x/{aid}/complete",
                         headers=H(ctx["tokens"]["admin"]),
                         json={"reason": "TEST complete"}, timeout=15)
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "Completed"
    
    def test_cancel(self, ctx):
        """Cancel action works."""
        if not ctx["patient_id"]:
            pytest.skip("No patient")
        a = self._create_appt(ctx, days_ahead=5)
        aid = a["appointment_id"]
        r = requests.post(f"{API}/clinic/appointments-x/{aid}/cancel",
                         headers=H(ctx["tokens"]["admin"]),
                         json={"reason": "TEST cancel"}, timeout=15)
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "Cancelled"
    
    def test_no_show(self, ctx):
        """No-show action works."""
        if not ctx["patient_id"]:
            pytest.skip("No patient")
        a = self._create_appt(ctx, days_ahead=6)
        aid = a["appointment_id"]
        r = requests.post(f"{API}/clinic/appointments-x/{aid}/no-show",
                         headers=H(ctx["tokens"]["admin"]),
                         json={"reason": "TEST no-show"}, timeout=15)
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "No Show"
    
    def test_reschedule(self, ctx):
        """Reschedule action works."""
        if not ctx["patient_id"]:
            pytest.skip("No patient")
        a = self._create_appt(ctx, days_ahead=7)
        aid = a["appointment_id"]
        new_dt = (datetime.now(timezone.utc) + timedelta(days=10)).isoformat()
        r = requests.post(f"{API}/clinic/appointments-x/{aid}/reschedule",
                         headers=H(ctx["tokens"]["admin"]),
                         json={"new_datetime": new_dt, "reason": "TEST reschedule"}, timeout=15)
        assert r.status_code == 200, r.text
        # Verify via detail
        d = requests.get(f"{API}/clinic/appointments-x/{aid}/detail",
                        headers=H(ctx["tokens"]["admin"]), timeout=15).json()
        assert d["status"] == "Rescheduled"
        assert d.get("previous_datetime")
    
    def test_terminal_state_blocks_transition(self, ctx):
        """Cannot transition from terminal state."""
        if not ctx["patient_id"]:
            pytest.skip("No patient")
        a = self._create_appt(ctx, days_ahead=8)
        aid = a["appointment_id"]
        # Cancel first
        requests.post(f"{API}/clinic/appointments-x/{aid}/cancel",
                     headers=H(ctx["tokens"]["admin"]),
                     json={"reason": "TEST"}, timeout=15)
        # Try to check-in (should fail)
        r = requests.post(f"{API}/clinic/appointments-x/{aid}/check-in",
                         headers=H(ctx["tokens"]["admin"]), timeout=15)
        assert r.status_code == 400


class TestAppointmentCalendar:
    """Test calendar feed endpoint."""
    
    def test_calendar_feed(self, ctx):
        """Calendar feed returns events with correct shape."""
        date_from = (datetime.now(timezone.utc) - timedelta(days=30)).date().isoformat()
        date_to = (datetime.now(timezone.utc) + timedelta(days=60)).date().isoformat()
        r = requests.get(f"{API}/clinic/appointments-x/calendar",
                        params={"date_from": date_from, "date_to": date_to},
                        headers=H(ctx["tokens"]["admin"]), timeout=20)
        assert r.status_code == 200, r.text
        events = r.json()
        if events:
            for k in ("id", "start", "duration_minutes", "title", "doctor_id", "color", "status"):
                assert k in events[0], f"Missing key: {k}"
    
    def test_calendar_doctor_filter(self, ctx):
        """Calendar can filter by doctor."""
        if not ctx["doctor_id"]:
            pytest.skip("No doctor")
        r = requests.get(f"{API}/clinic/appointments-x/calendar",
                        params={"doctor_id": ctx["doctor_id"]},
                        headers=H(ctx["tokens"]["admin"]), timeout=20)
        assert r.status_code == 200, r.text


class TestAppointmentBulk:
    """Test bulk actions on appointments."""
    
    def test_bulk_cancel(self, ctx):
        """Bulk cancel works."""
        if not ctx["patient_id"]:
            pytest.skip("No patient")
        # Create 2 appointments
        a1 = TestAppointmentActions()._create_appt(ctx, days_ahead=20)
        a2 = TestAppointmentActions()._create_appt(ctx, days_ahead=21)
        r = requests.post(f"{API}/clinic/appointments-x/bulk",
                         headers=H(ctx["tokens"]["admin"]),
                         json={
                             "appointment_ids": [a1["appointment_id"], a2["appointment_id"]],
                             "action": "cancel",
                             "reason": "TEST bulk cancel"
                         }, timeout=15)
        assert r.status_code == 200, r.text
        result = r.json()
        assert len(result["ok"]) == 2


# ============================================================
# DOCTOR MODULE TESTS
# ============================================================
class TestDoctorsList:
    """Test doctors list with filters."""
    
    def test_list_basic(self, ctx):
        """Basic list returns enriched doctors."""
        r = requests.get(f"{API}/clinic/doctors-x", headers=H(ctx["tokens"]["admin"]), timeout=15)
        assert r.status_code == 200, r.text
        rows = r.json()
        assert isinstance(rows, list)
        if rows:
            row = rows[0]
            for k in ("doctor_id", "name", "email", "specialization", "status"):
                assert k in row, f"Missing key: {k}"
    
    def test_list_status_filter(self, ctx):
        """Filter by status works."""
        r = requests.get(f"{API}/clinic/doctors-x",
                        params={"status_filter": "active"},
                        headers=H(ctx["tokens"]["admin"]), timeout=15)
        assert r.status_code == 200, r.text
        for row in r.json():
            assert row["status"] == "active"
    
    def test_list_specialization_filter(self, ctx):
        """Filter by specialization works."""
        if not ctx["doctors"]:
            pytest.skip("No doctors")
        spec = ctx["doctors"][0].get("specialization", "")[:3]
        if not spec:
            pytest.skip("No specialization")
        r = requests.get(f"{API}/clinic/doctors-x",
                        params={"specialization": spec},
                        headers=H(ctx["tokens"]["admin"]), timeout=15)
        assert r.status_code == 200, r.text
    
    def test_list_search(self, ctx):
        """Search by name/email works."""
        if not ctx["doctors"]:
            pytest.skip("No doctors")
        q = ctx["doctors"][0]["name"][:3]
        r = requests.get(f"{API}/clinic/doctors-x",
                        params={"q": q},
                        headers=H(ctx["tokens"]["admin"]), timeout=15)
        assert r.status_code == 200, r.text


class TestDoctorDetail:
    """Test doctor detail endpoint."""
    
    def test_detail_enriched(self, ctx):
        """Detail returns enriched data."""
        if not ctx["doctor_id"]:
            pytest.skip("No doctor")
        r = requests.get(f"{API}/clinic/doctors-x/{ctx['doctor_id']}/detail",
                        headers=H(ctx["tokens"]["admin"]), timeout=15)
        assert r.status_code == 200, r.text
        body = r.json()
        for k in ("schedule", "leaves", "blocked_slots", "appointment_stats", "activity"):
            assert k in body, f"Missing key: {k}"
    
    def test_detail_tenant_isolation(self, ctx):
        """Other clinic cannot access doctor detail."""
        if not ctx["doctor_id"]:
            pytest.skip("No doctor")
        r = requests.get(f"{API}/clinic/doctors-x/{ctx['doctor_id']}/detail",
                        headers=H(ctx["tokens"]["other"]), timeout=15)
        assert r.status_code == 404


class TestDoctorSchedule:
    """Test doctor schedule endpoints."""
    
    def test_get_schedule(self, ctx):
        """Get schedule returns 7-day schedule."""
        if not ctx["doctor_id"]:
            pytest.skip("No doctor")
        r = requests.get(f"{API}/clinic/doctors-x/{ctx['doctor_id']}/schedule",
                        headers=H(ctx["tokens"]["admin"]), timeout=15)
        assert r.status_code == 200, r.text
        schedule = r.json()
        assert isinstance(schedule, list)
    
    def test_set_schedule(self, ctx):
        """Set schedule works."""
        if not ctx["doctor_id"]:
            pytest.skip("No doctor")
        schedule = [
            {"day_of_week": i, "is_working_day": i < 5, "start_time": "09:00", "end_time": "17:00"}
            for i in range(7)
        ]
        r = requests.put(f"{API}/clinic/doctors-x/{ctx['doctor_id']}/schedule",
                        headers=H(ctx["tokens"]["admin"]),
                        json=schedule, timeout=15)
        assert r.status_code == 200, r.text


class TestDoctorLeaves:
    """Test doctor leaves endpoints."""
    
    def test_list_leaves(self, ctx):
        """List leaves works."""
        if not ctx["doctor_id"]:
            pytest.skip("No doctor")
        r = requests.get(f"{API}/clinic/doctors-x/{ctx['doctor_id']}/leaves",
                        headers=H(ctx["tokens"]["admin"]), timeout=15)
        assert r.status_code == 200, r.text
        assert isinstance(r.json(), list)
    
    def test_add_leave(self, ctx):
        """Add leave works."""
        if not ctx["doctor_id"]:
            pytest.skip("No doctor")
        leave_date = (datetime.now(timezone.utc) + timedelta(days=30)).date().isoformat()
        r = requests.post(f"{API}/clinic/doctors-x/{ctx['doctor_id']}/leaves",
                         headers=H(ctx["tokens"]["admin"]),
                         json={
                             "leave_date": leave_date,
                             "is_full_day": True,
                             "reason": "TEST leave",
                             "leave_type": "personal"
                         }, timeout=15)
        assert r.status_code == 200, r.text
        leave = r.json()
        assert leave["leave_id"]
        # Cleanup
        requests.delete(f"{API}/clinic/doctors-x/{ctx['doctor_id']}/leaves/{leave['leave_id']}",
                       headers=H(ctx["tokens"]["admin"]), timeout=15)


class TestDoctorBlockedSlots:
    """Test doctor blocked slots endpoints."""
    
    def test_list_blocked_slots(self, ctx):
        """List blocked slots works."""
        if not ctx["doctor_id"]:
            pytest.skip("No doctor")
        r = requests.get(f"{API}/clinic/doctors-x/{ctx['doctor_id']}/blocked-slots",
                        headers=H(ctx["tokens"]["admin"]), timeout=15)
        assert r.status_code == 200, r.text
        assert isinstance(r.json(), list)
    
    def test_add_blocked_slot(self, ctx):
        """Add blocked slot works."""
        if not ctx["doctor_id"]:
            pytest.skip("No doctor")
        start = (datetime.now(timezone.utc) + timedelta(days=25)).isoformat()
        end = (datetime.now(timezone.utc) + timedelta(days=25, hours=2)).isoformat()
        r = requests.post(f"{API}/clinic/doctors-x/{ctx['doctor_id']}/blocked-slots",
                         headers=H(ctx["tokens"]["admin"]),
                         json={
                             "start_datetime": start,
                             "end_datetime": end,
                             "reason": "TEST blocked"
                         }, timeout=15)
        assert r.status_code == 200, r.text
        block = r.json()
        assert block["block_id"]
        # Cleanup
        requests.delete(f"{API}/clinic/doctors-x/{ctx['doctor_id']}/blocked-slots/{block['block_id']}",
                       headers=H(ctx["tokens"]["admin"]), timeout=15)


# ============================================================
# SERVICES MODULE TESTS
# ============================================================
class TestServicesList:
    """Test services list with filters."""
    
    def test_list_basic(self, ctx):
        """Basic list returns enriched services."""
        r = requests.get(f"{API}/clinic/services-x", headers=H(ctx["tokens"]["admin"]), timeout=15)
        assert r.status_code == 200, r.text
        rows = r.json()
        assert isinstance(rows, list)
        if rows:
            row = rows[0]
            for k in ("service_id", "name", "duration_minutes", "price", "status"):
                assert k in row, f"Missing key: {k}"
    
    def test_list_status_filter(self, ctx):
        """Filter by status works."""
        r = requests.get(f"{API}/clinic/services-x",
                        params={"status_filter": "active"},
                        headers=H(ctx["tokens"]["admin"]), timeout=15)
        assert r.status_code == 200, r.text
        for row in r.json():
            assert row["status"] == "active"
    
    def test_list_search(self, ctx):
        """Search by name works."""
        if not ctx["services"]:
            pytest.skip("No services")
        q = ctx["services"][0]["name"][:3]
        r = requests.get(f"{API}/clinic/services-x",
                        params={"q": q},
                        headers=H(ctx["tokens"]["admin"]), timeout=15)
        assert r.status_code == 200, r.text


class TestServiceDetail:
    """Test service detail endpoint."""
    
    def test_detail_enriched(self, ctx):
        """Detail returns enriched data."""
        if not ctx["service_id"]:
            pytest.skip("No service")
        r = requests.get(f"{API}/clinic/services-x/{ctx['service_id']}/detail",
                        headers=H(ctx["tokens"]["admin"]), timeout=15)
        assert r.status_code == 200, r.text
        body = r.json()
        for k in ("assignments", "appointment_stats", "revenue", "activity"):
            assert k in body, f"Missing key: {k}"
    
    def test_detail_tenant_isolation(self, ctx):
        """Other clinic cannot access service detail."""
        if not ctx["service_id"]:
            pytest.skip("No service")
        r = requests.get(f"{API}/clinic/services-x/{ctx['service_id']}/detail",
                        headers=H(ctx["tokens"]["other"]), timeout=15)
        assert r.status_code == 404


class TestServiceCRUD:
    """Test service CRUD operations."""
    
    def test_create_service(self, ctx):
        """Create service works."""
        r = requests.post(f"{API}/clinic/services-x",
                         headers=H(ctx["tokens"]["admin"]),
                         json={
                             "name": "TEST_iter24_service",
                             "duration_minutes": 30,
                             "price": 500,
                             "online_booking_enabled": True
                         }, timeout=15)
        assert r.status_code == 200, r.text
        svc = r.json()
        assert svc["service_id"]
        # Cleanup - soft delete
        requests.delete(f"{API}/clinic/services-x/{svc['service_id']}",
                       headers=H(ctx["tokens"]["admin"]), timeout=15)
    
    def test_update_service(self, ctx):
        """Update service works."""
        # Create first
        r = requests.post(f"{API}/clinic/services-x",
                         headers=H(ctx["tokens"]["admin"]),
                         json={
                             "name": "TEST_iter24_update",
                             "duration_minutes": 30,
                             "price": 500
                         }, timeout=15)
        svc = r.json()
        # Update
        r = requests.patch(f"{API}/clinic/services-x/{svc['service_id']}",
                          headers=H(ctx["tokens"]["admin"]),
                          json={"price": 600}, timeout=15)
        assert r.status_code == 200, r.text
        # Verify
        detail = requests.get(f"{API}/clinic/services-x/{svc['service_id']}/detail",
                             headers=H(ctx["tokens"]["admin"]), timeout=15).json()
        assert detail["price"] == 600
        # Cleanup
        requests.delete(f"{API}/clinic/services-x/{svc['service_id']}",
                       headers=H(ctx["tokens"]["admin"]), timeout=15)


class TestDoctorServiceAssignment:
    """Test doctor-service assignment endpoints."""
    
    def test_list_service_doctors(self, ctx):
        """List doctors assigned to a service."""
        if not ctx["service_id"]:
            pytest.skip("No service")
        r = requests.get(f"{API}/clinic/services-x/{ctx['service_id']}/doctors",
                        headers=H(ctx["tokens"]["admin"]), timeout=15)
        assert r.status_code == 200, r.text
        assert isinstance(r.json(), list)
    
    def test_list_doctor_services(self, ctx):
        """List services assigned to a doctor."""
        if not ctx["doctor_id"]:
            pytest.skip("No doctor")
        r = requests.get(f"{API}/clinic/doctor-service/{ctx['doctor_id']}/services",
                        headers=H(ctx["tokens"]["admin"]), timeout=15)
        assert r.status_code == 200, r.text
        assert isinstance(r.json(), list)


# ============================================================
# SLOT GENERATION TESTS
# ============================================================
class TestSlotGeneration:
    """Test slot generation endpoint."""
    
    def test_available_slots(self, ctx):
        """Get available slots for doctor+service+date."""
        if not ctx["doctor_id"] or not ctx["service_id"]:
            pytest.skip("No doctor or service")
        date = (datetime.now(timezone.utc) + timedelta(days=1)).date().isoformat()
        r = requests.get(f"{API}/clinic/slots/available",
                        params={
                            "doctor_id": ctx["doctor_id"],
                            "service_id": ctx["service_id"],
                            "date": date
                        },
                        headers=H(ctx["tokens"]["admin"]), timeout=15)
        assert r.status_code == 200, r.text
        body = r.json()
        assert "slots" in body
        assert "reason" in body
        assert "duration_minutes" in body


# ============================================================
# ROLE GATES AND TENANT ISOLATION
# ============================================================
class TestRoleGates:
    """Test role-based access control."""
    
    def test_doctor_self_scope_appointments(self, ctx):
        """Doctor can only see their own appointments."""
        r = requests.get(f"{API}/clinic/appointments-x",
                        headers=H(ctx["tokens"]["doctor"]), timeout=20)
        assert r.status_code == 200, r.text
        # All appointments should be for this doctor
        rows = r.json()
        if rows:
            # Get doctor's doctor_id
            me = requests.get(f"{API}/auth/me", headers=H(ctx["tokens"]["doctor"]), timeout=15).json()
            doc = requests.get(f"{API}/clinic/doctors-x", headers=H(ctx["tokens"]["admin"]), timeout=15).json()
            my_doc = next((d for d in doc if d.get("user_id") == me.get("user_id")), None)
            if my_doc:
                for row in rows:
                    assert row["doctor_id"] == my_doc["doctor_id"]
    
    def test_receptionist_can_view_appointments(self, ctx):
        """Receptionist can view appointments."""
        r = requests.get(f"{API}/clinic/appointments-x",
                        headers=H(ctx["tokens"]["recept"]), timeout=20)
        assert r.status_code == 200, r.text
    
    def test_patient_cannot_access_clinic_appointments(self, ctx):
        """Patient cannot access clinic appointments endpoint."""
        r = requests.get(f"{API}/clinic/appointments-x",
                        headers=H(ctx["tokens"]["patient"]), timeout=20)
        assert r.status_code in (403, 401), f"Expected 403/401, got {r.status_code}"
    
    def test_tenant_isolation_doctors(self, ctx):
        """Other clinic cannot see doctors."""
        r = requests.get(f"{API}/clinic/doctors-x",
                        headers=H(ctx["tokens"]["other"]), timeout=15)
        assert r.status_code == 200
        # Should return different clinic's doctors, not Sunrise's
        other_docs = r.json()
        sunrise_doc_ids = {d["doctor_id"] for d in ctx["doctors"]}
        for d in other_docs:
            assert d["doctor_id"] not in sunrise_doc_ids
    
    def test_tenant_isolation_services(self, ctx):
        """Other clinic cannot see services."""
        r = requests.get(f"{API}/clinic/services-x",
                        headers=H(ctx["tokens"]["other"]), timeout=15)
        assert r.status_code == 200
        # Should return different clinic's services
        other_svcs = r.json()
        sunrise_svc_ids = {s["service_id"] for s in ctx["services"]}
        for s in other_svcs:
            assert s["service_id"] not in sunrise_svc_ids


# ============================================================
# AUDIT LOGGING
# ============================================================
class TestAuditLogging:
    """Test that actions create audit logs."""
    
    def test_appointment_action_creates_audit(self, ctx):
        """Appointment actions create audit logs."""
        if not ctx["patient_id"]:
            pytest.skip("No patient")
        # Create appointment
        dt = (datetime.now(timezone.utc) + timedelta(days=15)).isoformat()
        payload = {
            "patient_id": ctx["patient_id"],
            "doctor_id": ctx["doctor_id"],
            "service_id": ctx["service_id"],
            "appointment_datetime": dt,
            "source": "manual",
            "notes": "TEST_audit",
        }
        r = requests.post(f"{API}/appointments", headers=H(ctx["tokens"]["admin"]), json=payload, timeout=15)
        assert r.status_code in (200, 201), r.text
        aid = r.json()["appointment_id"]
        
        # Cancel it
        requests.post(f"{API}/clinic/appointments-x/{aid}/cancel",
                     headers=H(ctx["tokens"]["admin"]),
                     json={"reason": "TEST audit"}, timeout=15)
        
        # Check detail for activity
        detail = requests.get(f"{API}/clinic/appointments-x/{aid}/detail",
                             headers=H(ctx["tokens"]["admin"]), timeout=15).json()
        assert len(detail.get("activity", [])) > 0
