"""Idempotent migrations and indexes for the branch schedule schema."""
from db import db
from models import utcnow


async def migrate_schedule_periods() -> dict:
    migrated = 0
    async for row in db.doctor_schedules.find({"periods": {"$exists": False}}, {"_id": 0}):
        periods = []
        start, end = row.get("start_time"), row.get("end_time")
        break_start, break_end = row.get("break_start_time"), row.get("break_end_time")
        if row.get("is_working_day") and start and end:
            if break_start and break_end and start < break_start < break_end < end:
                periods = [{"start_time": start, "end_time": break_start},
                           {"start_time": break_end, "end_time": end}]
            else:
                periods = [{"start_time": start, "end_time": end}]
        await db.doctor_schedules.update_one(
            {"schedule_id": row["schedule_id"], "periods": {"$exists": False}},
            {"$set": {"periods": periods, "schedule_schema_version": 2, "updated_at": utcnow()}},
        )
        migrated += 1
    await db.doctor_schedules.create_index([("doctor_id", 1), ("clinic_id", 1), ("day_of_week", 1)])
    await db.doctor_leaves.create_index([("doctor_id", 1), ("clinic_id", 1), ("leave_date", 1)])
    await db.doctor_blocked_slots.create_index([("doctor_id", 1), ("clinic_id", 1), ("start_datetime", 1)])
    await db.appointments.create_index([("doctor_id", 1), ("appointment_datetime", 1), ("status", 1)])
    return {"schedules_migrated": migrated}
