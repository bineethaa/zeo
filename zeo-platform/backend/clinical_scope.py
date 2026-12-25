"""Fail-closed doctor scope shared by clinical list and queue endpoints."""
from fastapi import HTTPException


async def doctor_profile_for_user(database, user):
    if user.get("role") != "doctor":
        return None
    if not user.get("clinic_id") or not user.get("user_id"):
        raise HTTPException(403, "No active doctor profile is linked to this account")
    profile = await database.doctors.find_one(
        {"user_id": user["user_id"], "clinic_id": user["clinic_id"],
         "status": {"$nin": ["deleted", "inactive", "suspended"]}},
        {"_id": 0, "doctor_id": 1, "name": 1},
    )
    if not profile or not profile.get("doctor_id"):
        raise HTTPException(403, "No active doctor profile is linked to this account")
    return profile


async def doctor_self_filter(database, user, requested_doctor_id=None):
    profile = await doctor_profile_for_user(database, user)
    if profile is None:
        return {"doctor_id": requested_doctor_id} if requested_doctor_id else {}
    if requested_doctor_id and requested_doctor_id != profile["doctor_id"]:
        raise HTTPException(403, "Doctors can only access their own appointment and clinical lists")
    return {"doctor_id": profile["doctor_id"]}
