"""Hard portal/staff boundary, independent of shared permission grants."""
from fastapi import HTTPException


def clinic_workspace_scope(user: dict) -> dict:
    # Patient permissions grant access to self-service data, never a staff-wide
    # collection. Keep permission-based delegation for custom staff roles.
    if not user.get("role") or user["role"] in {"patient", "guest"}:
        raise HTTPException(403, "Clinic staff workspace is not available to this role")
    if not user.get("clinic_id"):
        raise HTTPException(403, "No active clinic branch")
    return {"clinic_id": user["clinic_id"]}
