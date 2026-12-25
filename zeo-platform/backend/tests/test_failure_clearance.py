import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
import pytest
from fastapi import HTTPException
from routes import doctor_chain_routes as chains, patients_module_routes as patients, profile_routes as profiles, followups_module_routes as followups
from dashboard_financials import clinic_days, dashboard_money


def cursor(rows):
    value = MagicMock()
    value.sort.return_value = value
    value.skip.return_value = value
    value.limit.return_value = value
    value.to_list = AsyncMock(return_value=rows)
    return value


@pytest.mark.parametrize("role", ["patient", "guest", "receptionist", None])
def test_chain_detail_denies_non_doctor_before_read(monkeypatch, role):
    database = MagicMock(); monkeypatch.setattr(chains, "db", database)
    with pytest.raises(HTTPException) as error:
        asyncio.run(chains.detail("chain", {"role": role}, 1, 25))
    assert error.value.status_code == 403
    assert not database.mock_calls


@pytest.mark.parametrize("args", [("2026-09-04", "2026-09-01", "", ""), ("bad", "", "", ""), ("", "", "18:00", "09:00")])
def test_chain_filter_invalid_range(args):
    with pytest.raises(HTTPException): chains.date_time_filter("Asia/Kolkata", *args)


def test_chain_filters_convert_in_clinic_timezone():
    value = chains.date_time_filter("Asia/Kolkata", "2026-09-01", "2026-09-03", "09:00", "18:00")
    assert "Asia/Kolkata" in str(value) and "$convert" in str(value)


def test_chain_detail_restricts_clinic_doctor_and_patient(monkeypatch):
    monkeypatch.setattr(chains, "context", AsyncMock(return_value=({"doctor_id": "d", "name": "Doctor"}, "Asia/Kolkata")))
    database = SimpleNamespace(treatment_chains=SimpleNamespace(find_one=AsyncMock(return_value={"chain_id": "c", "patient_id": "p"})),
        patients=SimpleNamespace(find_one=AsyncMock(return_value={"patient_id": "p"})),
        encounters=SimpleNamespace(count_documents=AsyncMock(return_value=1), find=MagicMock(return_value=cursor([{"encounter_id": "e"}]))))
    monkeypatch.setattr(chains, "db", database)
    result = asyncio.run(chains.detail("c", {"role": "doctor", "clinic_id": "clinic"}, 1, 25))
    assert result["total"] == 1
    assert database.treatment_chains.find_one.call_args.args[0] == {"chain_id": "c", "clinic_id": "clinic", "primary_doctor_id": "d"}
    assert database.encounters.find.call_args.args[0] == {"clinic_id": "clinic", "patient_id": "p", "treatment_chain_id": "c", "doctor_id": "d"}


def test_archive_without_deleted_at_preserves_patient(monkeypatch):
    monkeypatch.setattr(patients, "resolve_patient_scope", AsyncMock(return_value=("p", "clinic")))
    collection = SimpleNamespace(find_one=AsyncMock(return_value={"patient_id": "p"}), update_one=AsyncMock())
    monkeypatch.setattr(patients, "db", SimpleNamespace(patients=collection))
    monkeypatch.setattr("auth.log_audit", AsyncMock())
    result = asyncio.run(patients.soft_delete_patient_x("p", {"user_id": "u", "clinic_id": "clinic"}))
    assert result["success"]
    assert collection.find_one.call_args.args[1]["patient_id"] == 1
    assert collection.update_one.call_args.args[1]["$set"]["status"] == "Deleted"


def test_profile_sync_matches_authenticated_user_only(monkeypatch):
    database = SimpleNamespace(users=SimpleNamespace(update_one=AsyncMock()), patients=SimpleNamespace(update_many=AsyncMock()))
    monkeypatch.setattr(profiles, "db", database); monkeypatch.setattr(profiles, "log_audit", AsyncMock())
    asyncio.run(profiles.update_profile(profiles.PersonalProfile(name="QA patient", phone="123"), {"user_id": "u", "role": "patient", "clinic_id": "clinic"}))
    query, change = database.patients.update_many.call_args.args
    assert query == {"user_id": "u"}
    assert set(change["$set"]) == {"name", "phone", "updated_at"}


def test_clinic_day_uses_local_midnight():
    local, start, end = clinic_days({"timezone": "Asia/Kolkata"}, datetime(2026, 9, 2, 20, tzinfo=timezone.utc))
    assert local.day == 3 and start.isoformat() == "2026-09-02T18:30:00+00:00"
    assert (end-start).total_seconds() == 86400


def test_dashboard_deducts_refunds_and_uses_minor_units(monkeypatch):
    database = SimpleNamespace(payments=SimpleNamespace(aggregate=MagicMock(return_value=cursor([{"today": 60000, "month": 147000}]))),
        payment_refunds=SimpleNamespace(aggregate=MagicMock(return_value=cursor([{"today": 2500, "month": 5500}]))),
        invoices=SimpleNamespace(aggregate=MagicMock(return_value=cursor([{"amount": 169500, "count": 5}]))))
    result = asyncio.run(dashboard_money(database, "clinic", {"timezone": "Asia/Kolkata", "currency": "INR"}))
    assert result == {"today": 575, "month": 1415, "pending": 1695, "count": 5}
    pipeline = str(database.invoices.aggregate.call_args)
    assert "balance_minor" in pipeline and "Draft" in pipeline and "Cancelled" in pipeline


def test_unconfirmed_reminder_never_checks_or_reserves_slot(monkeypatch):
    database = SimpleNamespace(patients=SimpleNamespace(find_one=AsyncMock(return_value={"name": "QA"})),
        doctors=SimpleNamespace(find_one=AsyncMock(return_value={"doctor_id": "d"})),
        clinics=SimpleNamespace(find_one=AsyncMock(return_value={"timezone": "Asia/Kolkata"})),
        followups=SimpleNamespace(insert_one=AsyncMock()))
    monkeypatch.setattr(followups, "db", database)
    for key in ("doctor_self_filter", "log_audit", "_log_source_encounter", "requested_slot_is_available", "convert_to_appointment"):
        monkeypatch.setattr(followups, key, AsyncMock())
    payload = followups.FollowUpCreate(patient_id="p", doctor_id="d", due_date="2099-01-01", reason="QA", patient_confirmed=False)
    result = asyncio.run(followups.create_followup(payload, {"clinic_id": "clinic", "user_id": "u"}))
    assert result["status"] == "pending" and result["appointment_datetime"] is None and result["confirmed_at"] is None
    followups.requested_slot_is_available.assert_not_called()
    followups.convert_to_appointment.assert_not_called()
