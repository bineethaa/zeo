"""Isolated regressions: never connect to a live API or database."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException
from clinical_scope import doctor_self_filter
from appointment_policy import is_terminal_appointment
from routes import appointment_routes as appointments
from routes import appointments_module_routes as module
from routes import encounter_routes as clinical
from routes import visit_routes as visits
import services

DOCTOR = {"role": "doctor", "user_id": "u", "clinic_id": "c"}
ADMIN = {"role": "clinic_admin", "user_id": "a", "clinic_id": "c"}


def database(profile=None):
    db = SimpleNamespace()
    for name in ("doctors", "patients", "appointments", "encounters", "prescriptions", "followups", "visits", "treatment_chains"):
        collection = MagicMock()
        collection.find_one = AsyncMock(return_value=None)
        collection.insert_one = AsyncMock()
        collection.update_one = AsyncMock()
        collection.find.return_value.sort.return_value.to_list = AsyncMock(return_value=[])
        setattr(db, name, collection)
    db.doctors.find_one.return_value = profile
    return db


@pytest.mark.parametrize("owner,handler", [
    (appointments, appointments.list_appointments),
    (clinical, clinical.list_encounters),
    (clinical, clinical.list_prescriptions),
    (clinical, clinical.list_followups),
    (module, module.list_appointments),
    (visits, visits.visit_options),
])
def test_missing_doctor_profile_fails_closed(monkeypatch, owner, handler):
    db = database()
    monkeypatch.setattr(owner, "db", db)
    with pytest.raises(HTTPException) as error:
        asyncio.run(handler(user=DOCTOR))
    assert error.value.status_code == 403
    for name in ("appointments", "encounters", "prescriptions", "followups"):
        getattr(db, name).find.assert_not_called()


def test_doctor_scope_requires_active_profile_in_same_branch():
    db = database({"doctor_id": "d"})
    assert asyncio.run(doctor_self_filter(db, DOCTOR)) == {"doctor_id": "d"}
    query = db.doctors.find_one.call_args.args[0]
    assert query["clinic_id"] == "c"
    assert "inactive" in query["status"]["$nin"]
    with pytest.raises(HTTPException):
        asyncio.run(doctor_self_filter(db, DOCTOR, "other"))


@pytest.mark.parametrize("owner,handler", [(appointments, appointments.list_appointments), (clinical, clinical.list_encounters)])
def test_requested_doctor_cannot_override_self(monkeypatch, owner, handler):
    db = database({"doctor_id": "d"})
    monkeypatch.setattr(owner, "db", db)
    with pytest.raises(HTTPException) as error:
        asyncio.run(handler(doctor_id="other", user=DOCTOR))
    assert error.value.status_code == 403


def test_patient_cannot_override_own_appointment_filter(monkeypatch):
    db = database()
    db.patients.find_one.return_value = {"patient_id": "self", "clinic_id": "c"}
    monkeypatch.setattr(appointments, "db", db)
    with pytest.raises(HTTPException) as error:
        asyncio.run(appointments.list_appointments(patient_id="other", user={"role": "patient", "user_id": "p"}))
    assert error.value.status_code == 403
    db.appointments.find.assert_not_called()


def test_admin_filters_and_linked_doctor_still_work(monkeypatch):
    db = database({"doctor_id": "d"})
    monkeypatch.setattr(appointments, "db", db)
    assert asyncio.run(appointments.list_appointments(doctor_id="other", user=ADMIN)) == []
    assert db.appointments.find.call_args.args[0] == {"clinic_id": "c", "doctor_id": "other"}
    assert asyncio.run(appointments.list_appointments(user=DOCTOR)) == []
    assert db.appointments.find.call_args.args[0]["doctor_id"] == "d"


@pytest.mark.parametrize("status", ["Rescheduled", " rescheduled ", "Expired", "Completed", "No_Show", "Cancelled", "Deleted"])
@pytest.mark.parametrize("owner,handler", [(visits, visits.check_in_appointment), (module, module.check_in)])
def test_terminal_checkin_never_creates_encounter(monkeypatch, status, owner, handler):
    db = database()
    db.appointments.find_one.return_value = {"status": status, "clinic_id": "c"}
    monkeypatch.setattr(owner, "db", db)
    with pytest.raises(HTTPException) as error:
        asyncio.run(handler("appt", user=ADMIN))
    assert error.value.status_code == 409
    db.encounters.insert_one.assert_not_called()
    db.appointments.update_one.assert_not_called()


def test_rescheduled_encounter_rejected_before_resume_or_chain_writes(monkeypatch):
    db = database({"doctor_id": "d", "user_id": "u"})
    db.patients.find_one.return_value = {"patient_id": "p"}
    db.appointments.find_one.return_value = {"status": "Rescheduled", "patient_id": "p", "doctor_id": "d"}
    monkeypatch.setattr(clinical, "db", db)
    payload = clinical.StartEncounterInput(patient_id="p", doctor_id="d", appointment_id="appt", chain_decision="start_new", chain_title="Test")
    with pytest.raises(HTTPException) as error:
        asyncio.run(clinical.start_encounter(payload, user=DOCTOR))
    assert error.value.status_code == 409
    db.encounters.find_one.assert_not_called()
    db.encounters.update_one.assert_not_called()
    db.treatment_chains.insert_one.assert_not_called()


class Records:
    def __init__(self, rows=()):
        self.rows = list(rows)

    def selected(self, query):
        return [row for row in self.rows if all(row.get(key) == value for key, value in query.items())]

    async def count_documents(self, query):
        return len(self.selected(query))

    async def find_one(self, query, projection=None):
        return next(iter(self.selected(query)), None)

    def find(self, query, projection=None):
        return SimpleNamespace(to_list=AsyncMock(return_value=self.selected(query)))


@pytest.mark.parametrize("action", ["edit", "reschedule"])
def test_rescheduled_record_cannot_be_reopened_by_alternate_paths(monkeypatch, action):
    db = database()
    db.appointments.find_one.return_value = {"status": "Rescheduled", "clinic_id": "c"}
    monkeypatch.setattr(module, "db", db)
    with pytest.raises(HTTPException) as error:
        if action == "edit":
            asyncio.run(module.update_appointment("appt", module.ApptUpdate(status="Scheduled"), user=ADMIN))
        else:
            asyncio.run(module.reschedule("appt", module.RescheduleInput(new_datetime="2030-01-01T10:00:00Z"), user=ADMIN))
    assert error.value.status_code == 409
    db.appointments.update_one.assert_not_called()


@pytest.mark.parametrize("assignment,scheduled_doctor,service_active,expected", [
    (False, "d", True, False), (True, "other", True, False),
    (True, "d", False, False), (True, "d", True, True),
])
def test_readiness_requires_matching_active_assignment_and_hours(monkeypatch, assignment, scheduled_doctor, service_active, expected):
    db = SimpleNamespace(
        clinics=Records([{"clinic_id": "c", "slug": "qa"}]),
        doctors=Records([{"clinic_id": "c", "doctor_id": "d", "status": "active"}]),
        services=Records([{"clinic_id": "c", "service_id": "s", "status": "active" if service_active else "inactive", "online_booking_enabled": True}]),
        doctor_services=Records([{"clinic_id": "c", "doctor_id": "d", "service_id": "s", "status": "active"}] if assignment else []),
        doctor_schedules=Records([{"clinic_id": "c", "doctor_id": scheduled_doctor, "day_of_week": 0, "is_working_day": True, "start_time": "09:00", "end_time": "17:00"}]),
        doctor_availability=Records(), users=Records(),
    )
    monkeypatch.setattr(services, "db", db)
    result = asyncio.run(services.compute_setup_checklist("c"))
    steps = {step["id"]: step for step in result["steps"]}
    assert steps["booking"]["done"] is expected
    assert steps["doctor_services"]["done"] is (assignment and service_active)


@pytest.mark.parametrize("status", ["Scheduled", "Confirmed", "Checked In", "In Consultation"])
def test_active_statuses_are_not_terminal(status):
    assert not is_terminal_appointment(status)
