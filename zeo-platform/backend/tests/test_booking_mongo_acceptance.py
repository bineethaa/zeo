"""Opt-in real MongoDB race/recovery tests; each test owns a disposable database.

Run with REVIEW_MONGO_URL pointing at a disposable MongoDB server.
"""
import asyncio
import os
import uuid
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException
from motor.motor_asyncio import AsyncIOMotorClient

import appointment_rescheduling as rescheduling
from booking_integrity import insert_appointment


def run_isolated(scenario):
    url = os.getenv("REVIEW_MONGO_URL")
    if not url:
        pytest.skip("REVIEW_MONGO_URL is required for disposable MongoDB acceptance")
    async def run():
        client = AsyncIOMotorClient(url, serverSelectionTimeoutMS=5000)
        name = "medigenie_review_race_" + uuid.uuid4().hex
        try:
            await scenario(client[name])
        finally:
            await client.drop_database(name)
            client.close()
    asyncio.run(run())


def appointment(index, **changes):
    return dict(appointment_id=f"a{index}", patient_id=f"p{index}", doctor_id="doctor",
                clinic_id="clinic", service_id="service", status="Scheduled",
                appointment_datetime="2099-01-01T10:00:00+00:00", duration_minutes=30) | changes


@pytest.mark.parametrize("conflict", ["same_doctor", "same_patient", "cross_branch_doctor"])
def test_competing_bookings_commit_at_most_one(conflict):
    async def scenario(db):
        rows = [appointment(i) for i in range(20)]
        if conflict == "same_patient":
            rows = [row | {"patient_id": "shared", "doctor_id": f"d{i}"} for i, row in enumerate(rows)]
        if conflict == "cross_branch_doctor":
            rows = [row | {"clinic_id": f"branch{i}"} for i, row in enumerate(rows)]
        results = await asyncio.gather(*(insert_appointment(db, row) for row in rows), return_exceptions=True)
        assert sum(not isinstance(result, Exception) for result in results) == 1
        assert all(not isinstance(result, Exception) or isinstance(result, HTTPException) and result.status_code == 409 for result in results)
        assert await db.appointments.count_documents({}) == 1
        assert await db.booking_locks.count_documents({}) == 0
    run_isolated(scenario)


def test_independent_bookings_all_commit():
    async def scenario(db):
        await asyncio.gather(*(insert_appointment(db, appointment(i, doctor_id=f"d{i}")) for i in range(20)))
        assert await db.appointments.count_documents({}) == 20
        assert await db.booking_locks.count_documents({}) == 0
    run_isolated(scenario)


def test_failed_database_insert_releases_real_locks():
    async def scenario(db):
        proxy = SimpleNamespace(booking_locks=db.booking_locks, visits=db.visits, doctor_blocked_slots=db.doctor_blocked_slots,
            appointments=SimpleNamespace(find=db.appointments.find, insert_one=AsyncMock(side_effect=RuntimeError("injected insert failure"))))
        with pytest.raises(RuntimeError):
            await insert_appointment(proxy, appointment(0))
        assert await db.booking_locks.count_documents({}) == 0
        await insert_appointment(db, appointment(0))
        assert await db.appointments.count_documents({}) == 1
    run_isolated(scenario)


def test_abandoned_lock_fails_closed_and_reviewed_recovery_allows_booking():
    async def scenario(db):
        # This fixture represents a worker known to have stopped before its write.
        key = "doctor:doctor"
        await db.booking_locks.insert_one({"_id": key, "created_at": datetime(2000, 1, 1, tzinfo=timezone.utc)})
        with pytest.raises(HTTPException) as error:
            await insert_appointment(db, appointment(0))
        assert error.value.status_code == 409
        assert await db.appointments.count_documents({}) == 0
        assert await db.booking_locks.count_documents({"_id": key}) == 1
        # Only after the synthetic owner is known stopped and writes inspected.
        await db.booking_locks.delete_one({"_id": key})
        await insert_appointment(db, appointment(0))
        assert await db.appointments.count_documents({}) == 1
    run_isolated(scenario)


@pytest.mark.parametrize("new_status", ["Checked In", "Cancelled"])
def test_reschedule_racing_status_change_rolls_back_replacement(monkeypatch, new_status):
    async def scenario(db):
        old = appointment(0, appointment_datetime="2098-12-30T10:00:00+00:00")
        await db.appointments.insert_one(old.copy())
        monkeypatch.setattr(rescheduling, "requested_slot_is_available", AsyncMock(return_value=True))
        monkeypatch.setattr(rescheduling, "doctor_has_appointment_conflict", AsyncMock(return_value=False))
        async def insert_then_competing_status(database, row, exclude):
            await insert_appointment(database, row, exclude=exclude)
            await db.appointments.update_one({"appointment_id": old["appointment_id"]}, {"$set": {"status": new_status}})
        monkeypatch.setattr(rescheduling, "insert_appointment", insert_then_competing_status)
        with pytest.raises(HTTPException) as error:
            await rescheduling.replace_appointment(db, old, {"user_id": "staff"}, "2099-01-01T10:00:00+00:00")
        assert error.value.status_code == 409
        assert await db.appointments.count_documents({}) == 1
        saved = await db.appointments.find_one({"appointment_id": old["appointment_id"]})
        assert saved["status"] == new_status
        assert "reschedule_claim_id" not in saved
        assert await db.booking_locks.count_documents({}) == 0
    run_isolated(scenario)


@pytest.mark.parametrize('booking_first', [False, True])
def test_block_and_booking_share_lock_and_recheck(monkeypatch, booking_first):
    from routes import doctor_module_routes as blocks
    async def scenario(db):
        monkeypatch.setattr(blocks, 'db', db)
        monkeypatch.setattr(blocks, 'log_audit', AsyncMock())
        await db.doctors.insert_one({'doctor_id':'doctor','clinic_id':'clinic','name':'QA'})
        await db.patients.insert_one({'patient_id':'p0','clinic_id':'clinic','name':'QA patient'})
        payload=blocks.BlockedSlotInput(start_datetime='2099-01-01T10:15:00Z',end_datetime='2099-01-01T11:00:00Z')
        user={'clinic_id':'clinic','user_id':'admin'}
        if booking_first:
            await insert_appointment(db, appointment(0))
            with pytest.raises(HTTPException) as error:
                await blocks.add_blocked_slot('doctor',payload,user)
            assert error.value.status_code==409
            assert await db.doctor_blocked_slots.count_documents({})==0
        else:
            await blocks.add_blocked_slot('doctor',payload,user)
            with pytest.raises(HTTPException) as error:
                await insert_appointment(db,appointment(0))
            assert error.value.status_code==409
            assert await db.appointments.count_documents({})==0
        assert await db.booking_locks.count_documents({})==0
    run_isolated(scenario)


def test_simultaneous_block_and_booking_cannot_both_commit(monkeypatch):
    from routes import doctor_module_routes as blocks
    async def scenario(db):
        monkeypatch.setattr(blocks,'db',db);monkeypatch.setattr(blocks,'log_audit',AsyncMock())
        await db.doctors.insert_one({'doctor_id':'doctor','clinic_id':'clinic'})
        payload=blocks.BlockedSlotInput(start_datetime='2099-01-01T10:00:00Z',end_datetime='2099-01-01T11:00:00Z')
        results=await asyncio.gather(blocks.add_blocked_slot('doctor',payload,{'clinic_id':'clinic','user_id':'admin'}),insert_appointment(db,appointment(0)),return_exceptions=True)
        assert sum(isinstance(r,HTTPException) for r in results)==1
        assert await db.appointments.count_documents({}) + await db.doctor_blocked_slots.count_documents({})==1
        assert await db.booking_locks.count_documents({})==0
    run_isolated(scenario)
