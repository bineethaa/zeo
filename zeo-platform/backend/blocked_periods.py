"""Shared interval checks for explicit doctor blocks (including legacy offsets)."""
from datetime import datetime, timezone
from fastapi import HTTPException


def block_interval(row):
    values = []
    for key in ("start_datetime", "end_datetime"):
        value = row[key]
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00")) if isinstance(value, str) else value
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        values.append(parsed.astimezone(timezone.utc))
    return tuple(values)


async def overlapping_blocks(database, clinic_id, doctor_id, start, end):
    # Older records contain different UTC offsets. String range comparisons
    # cannot reliably compare these instants, and must not truncate the result.
    rows = await database.doctor_blocked_slots.find(
        {"clinic_id": clinic_id, "doctor_id": doctor_id}, {"_id": 0}).to_list(None)
    result = []
    for row in rows:
        a, b = block_interval(row)
        if start < b and a < end:
            result.append(row)
    return result


async def assert_not_blocked(database, clinic_id, doctor_id, start, end):
    if await overlapping_blocks(database, clinic_id, doctor_id, start, end):
        raise HTTPException(409, "Doctor is unavailable during this period. Choose another slot.")
