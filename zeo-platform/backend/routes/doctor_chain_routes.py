"""Paginated, doctor-scoped treatment-chain workspace (not a patient API)."""
import re
from datetime import date, time
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from fastapi import APIRouter, Depends, HTTPException, Query
from db import db
from permissions import require_permission
from clinical_scope import doctor_profile_for_user

router = APIRouter(prefix="/doctor-treatment-chains", tags=["clinical"])


async def context(user):
    if user.get("role") != "doctor":
        raise HTTPException(403, "Doctor workspace only")
    doctor = await doctor_profile_for_user(db, user)
    clinic = await db.clinics.find_one({"clinic_id": user["clinic_id"]}, {"_id": 0, "timezone": 1}) or {}
    tz = clinic.get("timezone") or "Asia/Kolkata"
    try:
        ZoneInfo(tz)
    except ZoneInfoNotFoundError:
        tz = "UTC"
    return doctor, tz


def date_time_filter(tz, date_from=None, date_to=None, time_from=None, time_to=None):
    try:
        for value in (date_from, date_to):
            if value: date.fromisoformat(value)
        for value in (time_from, time_to):
            if value: time.fromisoformat(value)
        if date_from and date_to and date_from > date_to: raise ValueError
        if time_from and time_to and time_from > time_to: raise ValueError
    except ValueError:
        raise HTTPException(422, "Use a valid date/time range with From before To")
    converted = {"$convert": {"input": "$start_date", "to": "date", "onError": None, "onNull": None}}
    clauses = []
    for fmt, low, high in (("%Y-%m-%d", date_from, date_to), ("%H:%M", time_from, time_to)):
        local = {"$dateToString": {"date": converted, "format": fmt, "timezone": tz, "onNull": ""}}
        if low: clauses.append({"$gte": [local, low]})
        if high: clauses.append({"$and": [{"$ne": [local, ""]}, {"$lte": [local, high]}]})
    return {"$expr": {"$and": clauses}} if clauses else {}


@router.get("")
async def chains(user=Depends(require_permission("chains.view")), q: str = "", doctor_id: str = "",
                 date_from: str = "", date_to: str = "", time_from: str = "", time_to: str = "",
                 page: int = Query(1, ge=1), limit: int = Query(25, ge=1, le=100)):
    doctor, tz = await context(user)
    if doctor_id and doctor_id != doctor["doctor_id"]:
        raise HTTPException(403, "Only your authorized doctor records are available")
    flt = {"clinic_id": user["clinic_id"], "primary_doctor_id": doctor["doctor_id"],
           **date_time_filter(tz, date_from, date_to, time_from, time_to)}
    if q.strip():
        rx = {"$regex": re.escape(q.strip()[:120]), "$options": "i"}
        ids = await db.patients.distinct("patient_id", {"clinic_id": user["clinic_id"],
            "$or": [{key: rx} for key in ("name", "phone", "email", "patient_id")]})
        flt["patient_id"] = {"$in": ids}
    total = await db.treatment_chains.count_documents(flt)
    rows = await db.treatment_chains.find(flt, {"_id": 0}).sort([("start_date", -1), ("chain_id", 1)]).skip((page-1)*limit).limit(limit).to_list(limit)
    for row in rows:
        row["patient"] = await db.patients.find_one({"patient_id": row["patient_id"], "clinic_id": user["clinic_id"]}, {"_id": 0, "name": 1, "phone": 1})
        row["doctor_name"] = doctor.get("name")
        row["encounter_count"] = await db.encounters.count_documents({"clinic_id": user["clinic_id"], "patient_id": row["patient_id"], "treatment_chain_id": row["chain_id"], "doctor_id": doctor["doctor_id"]})
    return {"items": rows, "total": total, "page": page, "limit": limit, "timezone": tz, "doctor": doctor}


@router.get("/{chain_id}")
async def detail(chain_id: str, user=Depends(require_permission("chains.view")),
                 page: int = Query(1, ge=1), limit: int = Query(25, ge=1, le=100)):
    doctor, tz = await context(user)
    chain = await db.treatment_chains.find_one({"chain_id": chain_id, "clinic_id": user["clinic_id"], "primary_doctor_id": doctor["doctor_id"]}, {"_id": 0})
    if chain is None: raise HTTPException(404, "Treatment chain not found")
    patient = await db.patients.find_one({"patient_id": chain["patient_id"], "clinic_id": user["clinic_id"]},
        {"_id": 0, "patient_id": 1, "name": 1, "phone": 1, "email": 1, "gender": 1, "dob": 1})
    flt = {"clinic_id": user["clinic_id"], "patient_id": chain["patient_id"], "treatment_chain_id": chain_id, "doctor_id": doctor["doctor_id"]}
    total = await db.encounters.count_documents(flt)
    encounters = await db.encounters.find(flt, {"_id": 0, "encounter_id": 1, "encounter_datetime": 1,
        "created_at": 1, "chief_complaint": 1, "diagnosis": 1, "status": 1, "appointment_id": 1}).sort([("encounter_datetime", -1), ("encounter_id", 1)]).skip((page-1)*limit).limit(limit).to_list(limit)
    return {"chain": chain, "patient": patient, "doctor": doctor, "timezone": tz, "encounters": encounters, "total": total, "page": page, "limit": limit}
