"""Server-side idle deadlines, keyed by a non-reversible credential digest."""
import hashlib
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from db import db

IDLE_SECONDS = 60 * 60


def staff_role(role):
    return bool(role) and role not in {"patient", "guest"}


def session_key(token):
    return hashlib.sha256(token.encode()).hexdigest()


async def start_staff_session(token, user, now=None):
    if not staff_role(user.get("role")):
        return
    now = now or datetime.now(timezone.utc)
    await db.staff_idle_sessions.insert_one({
        "_id": session_key(token), "user_id": user["user_id"],
        "deadline": now + timedelta(seconds=IDLE_SECONDS),
    })


async def enforce_staff_session(token, user, *, activity=False, now=None):
    if not staff_role(user.get("role")):
        return
    now = now or datetime.now(timezone.utc)
    scope = {"_id": session_key(token), "user_id": user["user_id"], "deadline": {"$gt": now}}
    if activity:
        result = await db.staff_idle_sessions.update_one(
            scope, {"$max": {"deadline": now + timedelta(seconds=IDLE_SECONDS)}})
        valid = result.matched_count > 0
    else:
        valid = await db.staff_idle_sessions.find_one(scope, {"_id": 1})
    if not valid:
        # Old credentials without a tracked session must reauthenticate once
        # after rollout; never create a new session from an expired credential.
        raise HTTPException(401, detail="Staff session expired. Please sign in again.")


async def end_staff_session(token):
    if token:
        await db.staff_idle_sessions.delete_one({"_id": session_key(token)})
