"""Onboarding setup checklist for clinic admin dashboard."""
from fastapi import APIRouter, Depends
from auth import require_role
from services import compute_setup_checklist

router = APIRouter(prefix="/api/clinic", tags=["clinic"])


@router.get("/setup-checklist")
async def setup_checklist(user=Depends(require_role("clinic_admin", "super_admin"))):
    return await compute_setup_checklist(user.get("clinic_id"))
