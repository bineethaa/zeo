"""Automatic appointment lifecycle policies."""
import asyncio
import logging
from datetime import datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from db import db
from models import utcnow


EXPIRABLE_STATUSES = ["Scheduled", "Confirmed", "scheduled", "confirmed"]


def _parse_appointment_datetime(value) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            return None
        return parsed
    except (TypeError, ValueError):
        return None


async def expire_past_appointments(now: datetime | None = None, clinic_id: str | None = None) -> int:
    """Expire unattended appointments after their clinic-local calendar day.

    Only Scheduled and Confirmed records are eligible.  Checked-in and
    clinical states are never changed automatically.  Staff can later mark an
    Expired record as No Show when that is the correct operational outcome.
    """
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    clinic_filter = {"clinic_id": clinic_id} if clinic_id else {"status": "active"}
    clinics = await db.clinics.find(
        clinic_filter, {"_id": 0, "clinic_id": 1, "timezone": 1}
    ).to_list(5000)
    expired_count = 0
    for clinic in clinics:
        try:
            clinic_tz = ZoneInfo(clinic.get("timezone") or "Asia/Kolkata")
        except ZoneInfoNotFoundError:
            clinic_tz = ZoneInfo("Asia/Kolkata")
        today = current.astimezone(clinic_tz).date()
        rows = await db.appointments.find(
            {"clinic_id": clinic["clinic_id"], "status": {"$in": EXPIRABLE_STATUSES}},
            {"_id": 0, "appointment_id": 1, "appointment_datetime": 1, "status": 1},
        ).to_list(10000)
        for appointment in rows:
            scheduled = _parse_appointment_datetime(appointment.get("appointment_datetime"))
            if not scheduled or scheduled.astimezone(clinic_tz).date() >= today:
                continue
            changed = await db.appointments.update_one(
                {"appointment_id": appointment["appointment_id"],
                 "clinic_id": clinic["clinic_id"], "status": appointment["status"]},
                {"$set": {"status": "Expired", "expired_at": utcnow(),
                          "expiration_reason": "clinic_day_ended",
                          "updated_at": utcnow(), "updated_by": "system"}},
            )
            if changed.modified_count:
                expired_count += 1
                from calendar_sync_worker import enqueue_calendar_sync
                await enqueue_calendar_sync(appointment["appointment_id"], "cancel")
                await db.audit_logs.insert_one({
                    "action": "appointment_auto_expired", "actor_user_id": "system",
                    "clinic_id": clinic["clinic_id"], "entity_type": "appointment",
                    "entity_id": appointment["appointment_id"], "created_at": utcnow(),
                    "metadata": {"reason": "clinic_day_ended"},
                })
    return expired_count


async def appointment_expiry_loop(interval_seconds: int = 300) -> None:
    """Continuously apply the expiry policy without blocking application startup."""
    while True:
        try:
            await expire_past_appointments()
        except Exception:
            logging.exception("Appointment expiry sweep failed")
        await asyncio.sleep(interval_seconds)
