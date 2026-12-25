"""Async queue + retry worker for Google Calendar sync jobs.

Calendar sync used to run inline (blocking the appointment request) with no
retry on failure. This module decouples sync from the request/response cycle:
`enqueue_calendar_sync()` records a job and fires the first attempt as a
background asyncio task; a periodic sweep (`retry_sweep_loop`, started from
server.py's startup event) retries failed jobs with exponential backoff.
"""
import asyncio
import logging
from datetime import timedelta

from db import db
from models import gen_id, utcnow

logger = logging.getLogger("calendar_sync_worker")

MAX_ATTEMPTS = 5
BACKOFF_MINUTES = [1, 5, 15, 30, 60]  # index = attempts already made


def _next_retry_at(attempts: int) -> str:
    minutes = BACKOFF_MINUTES[min(attempts, len(BACKOFF_MINUTES) - 1)]
    from datetime import datetime, timezone
    return (datetime.now(timezone.utc) + timedelta(minutes=minutes)).isoformat()


async def enqueue_calendar_sync(appointment_id: str, action: str) -> str:
    """Record a sync job and kick off the first attempt in the background
    (does not block the caller)."""
    job_id = gen_id("csj")
    job = {
        "job_id": job_id,
        "appointment_id": appointment_id,
        "action": action,
        "status": "pending",
        "attempts": 0,
        "max_attempts": MAX_ATTEMPTS,
        "last_error": None,
        "next_retry_at": utcnow(),
        "created_at": utcnow(),
        "updated_at": utcnow(),
    }
    await db.calendar_sync_jobs.insert_one(job.copy())
    asyncio.create_task(_attempt_job(job_id))
    return job_id


async def _attempt_job(job_id: str):
    from integration_engine import CalendarSyncService  # local import avoids circular import at module load

    job = await db.calendar_sync_jobs.find_one({"job_id": job_id}, {"_id": 0})
    if not job:
        return
    appointment = await db.appointments.find_one({"appointment_id": job["appointment_id"]}, {"_id": 0})
    if not appointment:
        await db.calendar_sync_jobs.update_one(
            {"job_id": job_id},
            {"$set": {"status": "skipped", "last_error": "appointment_not_found", "updated_at": utcnow()}},
        )
        return
    attempts = job["attempts"] + 1
    try:
        result = await CalendarSyncService.sync_appointment(appointment, job["action"])
        if result.get("status") in {"created", "updated", "cancelled", "skipped"}:
            await db.calendar_sync_jobs.update_one(
                {"job_id": job_id},
                {"$set": {
                    "status": "success" if result.get("status") != "skipped" else "skipped",
                    "attempts": attempts, "last_error": result.get("reason"), "updated_at": utcnow(),
                }},
            )
        else:
            await _mark_job_failed(job_id, attempts, result.get("reason") or "sync_failed")
    except Exception as e:
        logger.warning(f"Calendar sync job {job_id} attempt {attempts} raised: {e}")
        await _mark_job_failed(job_id, attempts, str(e))


async def _mark_job_failed(job_id: str, attempts: int, error: str):
    status = "failed" if attempts < MAX_ATTEMPTS else "exhausted"
    await db.calendar_sync_jobs.update_one(
        {"job_id": job_id},
        {"$set": {
            "status": status, "attempts": attempts, "last_error": error,
            "next_retry_at": _next_retry_at(attempts), "updated_at": utcnow(),
        }},
    )


async def retry_sweep_loop(interval_seconds: int = 90):
    """Background loop: periodically re-attempts jobs whose retry window has
    elapsed. Run as a fire-and-forget asyncio task from server startup."""
    while True:
        try:
            due = await db.calendar_sync_jobs.find(
                {"status": "failed", "next_retry_at": {"$lte": utcnow()}},
                {"_id": 0, "job_id": 1},
            ).to_list(50)
            for j in due:
                await _attempt_job(j["job_id"])
        except Exception as e:
            logger.warning(f"Calendar sync retry sweep error: {e}")
        await asyncio.sleep(interval_seconds)
