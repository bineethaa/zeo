"""Serialize competing bookings and check patient/doctor interval conflicts."""
from contextlib import asynccontextmanager, AsyncExitStack
from datetime import datetime, timedelta, timezone
from fastapi import HTTPException
from pymongo.errors import DuplicateKeyError
from appointment_policy import is_terminal_appointment
from blocked_periods import assert_not_blocked


@asynccontextmanager
async def booking_lock(database, key):
    # Deliberately fail closed after a crashed worker; never expire a live lock
    # while its database write might still finish. Stale locks require review.
    try:
        await database.booking_locks.insert_one({"_id": key, "created_at": datetime.now(timezone.utc)})
    except DuplicateKeyError:
        raise HTTPException(409, "Another booking is being processed. Refresh and try again.")
    try:
        yield
    finally:
        await database.booking_locks.delete_one({"_id": key})


def interval(row):
    start = row.get("appointment_datetime")
    if isinstance(start, str):
        start = datetime.fromisoformat(start.replace("Z", "+00:00"))
    if start.tzinfo is None:
        start = start.replace(tzinfo=timezone.utc)
    return start, start + timedelta(minutes=int(row.get("duration_minutes") or 30))


async def assert_patient_available(database, clinic_id, patient_id, start, duration, exclude=None):
    end = start + timedelta(minutes=duration)
    rows = await database.appointments.find({"clinic_id": clinic_id, "patient_id": patient_id}, {"_id": 0}).to_list(None)
    for row in rows:
        if row.get("appointment_id") == exclude or is_terminal_appointment(row.get("status")):
            continue
        a, b = interval(row)
        if start < b and a < end:
            raise HTTPException(409, "This patient already has an overlapping appointment in this clinic")


async def insert_appointment(database, row, exclude=None):
    cid, pid = row["clinic_id"], row["patient_id"]
    start, end = interval(row)
    # Patient and doctor keys are shared across staff, public and follow-up paths.
    async with AsyncExitStack() as stack:
        for key in sorted([f"patient:{cid}:{pid}", f"doctor:{row['doctor_id']}"]):
            await stack.enter_async_context(booking_lock(database, key))
        await assert_not_blocked(database, cid, row["doctor_id"], start, end)
        await assert_patient_available(database, cid, pid, start, int((end-start).total_seconds()/60), exclude)
        rows = await database.appointments.find({"doctor_id": row["doctor_id"]}, {"_id": 0}).to_list(None)
        for other in rows:
            if other.get("appointment_id") == exclude or is_terminal_appointment(other.get("status")):
                continue
            a, b = interval(other)
            if start < b and a < end:
                raise HTTPException(409, "Doctor is already booked at this time")
        active = await database.visits.find_one({"clinic_id": cid, "patient_id": pid,
            "state": {"$in": ["checked_in", "waiting", "in_consultation"]}})
        now = datetime.now(timezone.utc)
        if active and start <= now < end:
            raise HTTPException(409, "This patient already has an active visit in this clinic")
        return await database.appointments.insert_one(row)
