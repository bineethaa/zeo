"""Slot-based scheduling regressions using fake data only."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
import pytest
from fastapi import HTTPException
import appointment_rescheduling as rescheduling
from routes import followups_module_routes as followups

USER = {"role": "clinic_admin", "user_id": "u", "clinic_id": "c"}
FUTURE = "2099-01-01T10:00:00+00:00"


def test_doctor_default_allows_rescheduling():
    from permissions import DEFAULT_ROLE_PERMISSIONS
    assert "appointments.reschedule" in DEFAULT_ROLE_PERMISSIONS["doctor"]


def test_doctor_reschedule_query_is_self_scoped(monkeypatch):
    from routes import appointments_module_routes as appointments
    db = fake_db(); monkeypatch.setattr(appointments, "db", db)
    monkeypatch.setattr(appointments, "_doctor_self_filter", AsyncMock(return_value={"doctor_id": "own"}))
    with pytest.raises(HTTPException) as error:
        asyncio.run(appointments.reschedule("other", appointments.RescheduleInput(new_datetime=FUTURE),
            {"role": "doctor", "clinic_id": "c", "user_id": "u"}))
    assert error.value.status_code == 404
    assert db.appointments.find_one.call_args.args[0] == {"clinic_id": "c", "doctor_id": "own", "appointment_id": "other"}
    db.appointments.insert_one.assert_not_called()


def fake_db():
    db = SimpleNamespace()
    for name in ("appointments", "patients", "doctors", "clinics", "followups", "encounters", "treatment_chains", "services", "booking_locks", "visits", "doctor_blocked_slots"):
        collection = MagicMock()
        collection.find_one = AsyncMock(return_value=None)
        collection.update_one = AsyncMock(return_value=SimpleNamespace(modified_count=1))
        collection.insert_one = AsyncMock()
        collection.delete_one = AsyncMock()
        collection.find.return_value.to_list = AsyncMock(return_value=[])
        setattr(db, name, collection)
    db.clinics.find_one.return_value = {"timezone": "Asia/Kolkata"}
    return db


def original():
    return {"appointment_id": "old", "clinic_id": "c", "patient_id": "p", "doctor_id": "d",
            "service_id": "s", "appointment_datetime": "2098-12-30T10:00:00+00:00", "status": "Scheduled",
            "price": 450, "price_source": "doctor_service_custom_fee", "duration_minutes": 30,
            "followup_id": "fu", "treatment_chain_id": "chain", "encounter_id": "must-not-copy",
            "invoice_id": "must-not-copy", "checked_in_at": "must-not-copy"}


def stub_reschedule(monkeypatch):
    for name in ("enqueue_calendar_sync", "revoke_meeting", "log_audit"):
        monkeypatch.setattr(rescheduling, name, AsyncMock())
    monkeypatch.setattr(rescheduling, "requested_slot_is_available", AsyncMock(return_value=True))
    monkeypatch.setattr(rescheduling, "doctor_has_appointment_conflict", AsyncMock(return_value=False))
    monkeypatch.setattr(rescheduling.NotificationService, "send_appointment_update", AsyncMock())


def test_reschedule_creates_new_scheduled_record_preserving_history(monkeypatch):
    db = fake_db(); stub_reschedule(monkeypatch)
    old = original()
    result = asyncio.run(rescheduling.replace_appointment(db, old, USER, FUTURE))
    new = db.appointments.insert_one.call_args.args[0]
    assert new["appointment_id"] != old["appointment_id"]
    assert new["status"] == "Scheduled" and new["appointment_datetime"] == FUTURE
    assert new["rescheduled_from_appointment_id"] == "old"
    assert new["price"] == 450 and new["treatment_chain_id"] == "chain"
    assert not any(k in new for k in ("encounter_id", "invoice_id", "checked_in_at"))
    old_update = db.appointments.update_one.call_args_list[1].args[1]["$set"]
    assert old_update["status"] == "Rescheduled"
    assert "appointment_datetime" not in old_update
    assert old_update["replacement_appointment_id"] == result["appointment_id"]
    assert rescheduling.enqueue_calendar_sync.await_args_list[0].args == ("old", "cancel")
    assert rescheduling.enqueue_calendar_sync.await_args_list[1].args == (new["appointment_id"], "create")
    assert db.followups.update_one.call_args.args[1]["$set"]["appointment_id"] == new["appointment_id"]


@pytest.mark.parametrize("mode", ["unavailable", "conflict", "duplicate", "terminal", "past"])
def test_reschedule_rejects_without_creating_replacement(monkeypatch, mode):
    db = fake_db(); stub_reschedule(monkeypatch); old = original()
    when = FUTURE
    if mode == "unavailable": rescheduling.requested_slot_is_available.return_value = False
    if mode == "conflict": rescheduling.doctor_has_appointment_conflict.return_value = True
    if mode == "duplicate": db.appointments.update_one.return_value.modified_count = 0
    if mode == "terminal": old["status"] = "Rescheduled"
    if mode == "past": when = "2000-01-01T10:00:00+00:00"
    with pytest.raises(HTTPException):
        asyncio.run(rescheduling.replace_appointment(db, old, USER, when))
    db.appointments.insert_one.assert_not_called()


def test_failed_insert_releases_original_claim(monkeypatch):
    db = fake_db(); stub_reschedule(monkeypatch)
    db.appointments.insert_one.side_effect = RuntimeError("simulated database failure")
    with pytest.raises(RuntimeError):
        asyncio.run(rescheduling.replace_appointment(db, original(), USER, FUTURE))
    assert "$unset" in db.appointments.update_one.call_args.args[1]
    assert not any("status" in c.args[1].get("$set", {}) for c in db.appointments.update_one.call_args_list)


@pytest.mark.parametrize("missing", ["slot", "service", "confirmation"])
def test_date_only_followup_cannot_be_added(monkeypatch, missing):
    db = fake_db(); monkeypatch.setattr(followups, "db", db)
    db.patients.find_one.return_value = {"patient_id": "p", "clinic_id": "c"}
    db.doctors.find_one.return_value = {"doctor_id": "d", "clinic_id": "c"}
    values = dict(patient_id="p", doctor_id="d", reason="QA", service_id="s", appointment_datetime=FUTURE, patient_confirmed=True)
    values.pop({"slot": "appointment_datetime", "service": "service_id", "confirmation": "patient_confirmed"}[missing])
    with pytest.raises(HTTPException) as error:
        asyncio.run(followups.create_followup(followups.FollowUpCreate(**values), USER))
    assert error.value.status_code == 422
    db.followups.insert_one.assert_not_called()


def test_followup_date_comes_from_selected_branch_slot_not_free_date(monkeypatch):
    db = fake_db(); monkeypatch.setattr(followups, "db", db)
    db.patients.find_one.return_value = {"name": "QA", "patient_id": "p"}
    db.doctors.find_one.return_value = {"doctor_id": "d"}
    monkeypatch.setattr(followups, "requested_slot_is_available", AsyncMock(return_value=True))
    monkeypatch.setattr(followups, "convert_to_appointment", AsyncMock(return_value={"appointment_id": "booked"}))
    monkeypatch.setattr(followups, "log_audit", AsyncMock())
    monkeypatch.setattr(followups, "_log_source_encounter", AsyncMock())
    payload = followups.FollowUpCreate(patient_id="p", doctor_id="d", reason="QA", service_id="s",
        appointment_datetime="2099-01-01T20:00:00+00:00", due_date="2099-12-31", patient_confirmed=True)
    result = asyncio.run(followups.create_followup(payload, USER))
    assert result["due_date"] == "2099-01-02"
    assert result["appointment_id"] == "booked"
    assert result["status"] == "converted_to_appointment"
    assert followups.requested_slot_is_available.call_args.kwargs["strict_assignment"] is True


def test_booked_followup_cannot_bypass_availability_by_editing_date(monkeypatch):
    db = fake_db(); monkeypatch.setattr(followups, "db", db)
    db.followups.find_one.return_value = {"appointment_id": "a", "due_date": "2099-01-01"}
    with pytest.raises(HTTPException) as error:
        asyncio.run(followups.update_followup("fu", followups.FollowUpUpdate(due_date="2099-02-02"), USER))
    assert error.value.status_code == 409
    db.followups.update_one.assert_not_called()


def test_conversion_creates_scheduled_calendar_booking(monkeypatch):
    db = fake_db(); monkeypatch.setattr(followups, "db", db)
    db.followups.find_one.return_value = {"followup_id": "fu", "clinic_id": "c", "doctor_id": "d",
        "patient_id": "p", "status": "confirmed_pending_booking", "treatment_chain_id": "chain"}
    db.services.find_one.return_value = {"service_id": "s", "service_mode": "in_person"}
    for name in ("log_audit", "_log_source_encounter", "enqueue_calendar_sync"):
        monkeypatch.setattr(followups, name, AsyncMock())
    monkeypatch.setattr(followups, "resolve_duration", AsyncMock(return_value=30))
    monkeypatch.setattr(followups, "resolve_price", AsyncMock(return_value={"amount": 300, "source": "standard"}))
    monkeypatch.setattr(followups, "requested_slot_is_available", AsyncMock(return_value=True))
    monkeypatch.setattr(followups, "doctor_has_appointment_conflict", AsyncMock(return_value=False))
    result = asyncio.run(followups.convert_to_appointment("fu", followups.ConvertInput(
        service_id="s", appointment_datetime=FUTURE), USER))
    appointment = db.appointments.insert_one.call_args.args[0]
    assert appointment["status"] == "Scheduled"
    assert appointment["followup_id"] == "fu" and appointment["treatment_chain_id"] == "chain"
    assert appointment["price"] == 300
    followups.enqueue_calendar_sync.assert_awaited_once_with(result["appointment_id"], "create")


@pytest.mark.parametrize("updates", [{"status": "Rescheduled"}, {"appointment_datetime": FUTURE}])
def test_generic_edit_cannot_bypass_replacement_workflow(monkeypatch, updates):
    from routes import appointments_module_routes as appointments
    db = fake_db(); monkeypatch.setattr(appointments, "db", db)
    db.appointments.find_one.return_value = original()
    with pytest.raises(HTTPException) as error:
        asyncio.run(appointments.update_appointment("old", appointments.ApptUpdate(**updates), USER))
    assert error.value.status_code == 422
    db.appointments.update_one.assert_not_called()
