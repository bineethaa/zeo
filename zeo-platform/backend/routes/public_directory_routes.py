"""Public clinic and doctor discovery with explicit publication and geo scope."""
from math import ceil
from typing import Optional

from fastapi import APIRouter, HTTPException, Query

from db import db

router = APIRouter(prefix="/api/public/directory", tags=["public-directory"])

# Patient-friendly catalogue derived from the National Medical Commission's
# recognised broad and super-speciality course nomenclature. Existing custom
# values are merged at runtime so no published doctor becomes unfilterable.
MEDICAL_SPECIALTIES = [
    "Anaesthesiology", "Cardiology", "Cardiothoracic Surgery", "Clinical Haematology",
    "Clinical Immunology", "Community Medicine", "Critical Care Medicine", "Dermatology",
    "Emergency Medicine", "Endocrinology", "ENT (Otorhinolaryngology)", "Family Medicine",
    "Forensic Medicine", "Gastroenterology", "General Medicine", "General Surgery", "Geriatrics",
    "Gynaecological Oncology", "Haematopathology", "Hepatology", "Infectious Diseases",
    "Internal Medicine", "Medical Genetics", "Medical Oncology", "Microbiology", "Neonatology",
    "Nephrology", "Neurology", "Neurosurgery", "Nuclear Medicine", "Obstetrics and Gynaecology",
    "Oncology", "Ophthalmology", "Orthopaedics", "Paediatric Surgery", "Paediatrics",
    "Palliative Medicine", "Pathology", "Physical Medicine and Rehabilitation", "Plastic Surgery",
    "Psychiatry", "Pulmonology (Respiratory Medicine)", "Radiation Oncology", "Radiology",
    "Rheumatology", "Sports Medicine", "Surgical Gastroenterology", "Surgical Oncology",
    "Transfusion Medicine", "Trauma Surgery", "Urology", "Vascular Surgery",
]

CLINIC_DEPARTMENTS = [
    "General Consultation", "Dental Care", "Eye Care (Ophthalmology)", "Orthopaedics",
    "Dermatology", "Paediatrics", "Obstetrics and Gynaecology", "ENT Care",
    "Cardiology", "Neurology", "Psychiatry and Mental Health", "Physiotherapy",
    "Diabetes and Endocrinology", "Gastroenterology", "Pulmonology", "Nephrology",
    "Urology", "Oncology", "General Surgery", "Diagnostics and Laboratory",
    "Radiology and Imaging", "Emergency and Urgent Care", "Ayurveda", "Homeopathy",
]


async def ensure_public_directory_indexes():
    await db.clinics.create_index([("location", "2dsphere")], sparse=True)
    await db.clinics.create_index([("public_directory_enabled", 1), ("state", 1), ("district", 1), ("locality", 1)])
    await db.doctors.create_index([("public_directory_enabled", 1), ("specialization", 1), ("status", 1)])


def _clinic_projection() -> dict:
    return {"_id": 0, "clinic_id": 1, "organization_id": 1, "branch_id": 1,
            "name": 1, "slug": 1, "description": 1, "logo_url": 1, "address": 1,
            "state": 1, "district": 1, "city": 1, "locality": 1, "postal_code": 1,
            "landmark": 1, "location": 1, "phone": 1, "email": 1, "website": 1,
            "online_booking_enabled": 1, "departments": 1}


def _location_query(state: str, district: str, locality: str, q: str) -> dict:
    query = {"status": "active", "deleted_at": None, "public_directory_enabled": True}
    for key, value in (("state", state), ("district", district), ("locality", locality)):
        if value:
            query[key] = {"$regex": f"^{value.strip()}$", "$options": "i"}
    if q:
        query["$or"] = [{field: {"$regex": q.strip(), "$options": "i"}}
                        for field in ("name", "state", "district", "city", "locality", "postal_code", "address")]
    return query


async def _enrich_clinics(rows: list[dict]) -> None:
    """Add concise public content without exposing private clinic or staff data."""
    ids = [row["clinic_id"] for row in rows]
    if not ids:
        return
    doctors = await db.doctors.find(
        {"clinic_id": {"$in": ids}, "status": "active", "public_directory_enabled": True},
        {"_id": 0, "doctor_id": 1, "clinic_id": 1, "name": 1, "specialization": 1,
         "qualification": 1, "profile_image_path": 1},
    ).sort("name", 1).to_list(5000)
    services = await db.services.find(
        {"clinic_id": {"$in": ids}, "status": "active", "online_booking_enabled": True},
        {"_id": 0, "clinic_id": 1, "service_id": 1, "name": 1, "description": 1},
    ).sort("name", 1).to_list(5000)
    for row in rows:
        row["departments"] = row.get("departments") or []
        row["doctors"] = [doctor for doctor in doctors if doctor["clinic_id"] == row["clinic_id"]][:4]
        row["doctor_count"] = sum(1 for doctor in doctors if doctor["clinic_id"] == row["clinic_id"])
        bookable = [service for service in services if service["clinic_id"] == row["clinic_id"]]
        if row.get("online_booking_enabled", True) is False:
            bookable = []
        row["services"] = bookable[:5]
        row["online_booking_available"] = bool(bookable)


@router.get("/locations")
async def directory_locations():
    match = {"status": "active", "deleted_at": None, "public_directory_enabled": True}
    states = await db.clinics.distinct("state", {**match, "state": {"$nin": [None, ""]}})
    districts = await db.clinics.aggregate([
        {"$match": {**match, "district": {"$nin": [None, ""]}}},
        {"$group": {"_id": {"state": "$state", "district": "$district"}}},
        {"$sort": {"_id.state": 1, "_id.district": 1}},
    ]).to_list(1000)
    return {"states": sorted(states, key=lambda value: value.lower()),
            "districts": [{"state": row["_id"].get("state"), "district": row["_id"].get("district")} for row in districts]}


@router.get("/specialties")
async def directory_specialties():
    published = await db.doctors.distinct("specialization", {"status": "active", "public_directory_enabled": True,
                                                               "specialization": {"$nin": [None, ""]}})
    values = {value.strip() for value in MEDICAL_SPECIALTIES if value.strip()}
    values.update(value.strip() for value in published if isinstance(value, str) and value.strip())
    return {"items": sorted(values, key=str.casefold)}


@router.get("/departments")
async def directory_departments():
    published = await db.clinics.distinct("departments", {"status": "active", "deleted_at": None,
                                                           "public_directory_enabled": True})
    values = set(CLINIC_DEPARTMENTS)
    values.update(value.strip() for value in published if isinstance(value, str) and value.strip())
    return {"items": sorted(values, key=str.casefold)}


@router.get("/clinics")
async def directory_clinics(
    q: str = "", state: str = "", district: str = "", locality: str = "", department: str = "",
    latitude: Optional[float] = Query(default=None, ge=-90, le=90),
    longitude: Optional[float] = Query(default=None, ge=-180, le=180),
    radius_km: float = Query(default=25, gt=0, le=200),
    page: int = Query(default=1, ge=1), limit: int = Query(default=24, ge=1, le=100),
):
    query = _location_query(state, district, locality, q); skip = (page - 1) * limit
    if department:
        query["departments"] = {"$regex": f"^{department.strip()}$", "$options": "i"}
    if (latitude is None) != (longitude is None):
        raise HTTPException(422, "Latitude and longitude must be provided together")
    if latitude is not None:
        near = {"$geoNear": {"near": {"type": "Point", "coordinates": [longitude, latitude]},
                              "distanceField": "distance_meters", "maxDistance": radius_km * 1000,
                              "spherical": True, "query": query, "key": "location"}}
        rows = await db.clinics.aggregate([near, {"$project": {**_clinic_projection(), "distance_meters": 1}},
                                               {"$skip": skip}, {"$limit": limit}]).to_list(limit)
        counted = await db.clinics.aggregate([near, {"$count": "count"}]).to_list(1)
        total = counted[0]["count"] if counted else 0
    else:
        total = await db.clinics.count_documents(query)
        rows = await db.clinics.find(query, _clinic_projection()).sort([("district", 1), ("name", 1)]).skip(skip).limit(limit).to_list(limit)
    for row in rows:
        if row.get("distance_meters") is not None:
            row["distance_km"] = round(row.pop("distance_meters") / 1000, 2)
    await _enrich_clinics(rows)
    return {"items": rows, "page": page, "limit": limit, "total": total, "pages": ceil(total / limit) if total else 0}


@router.get("/doctors")
async def directory_doctors(q: str = "", specialization: str = "", state: str = "", district: str = "",
                            clinic_id: str = "", page: int = Query(default=1, ge=1),
                            limit: int = Query(default=24, ge=1, le=100)):
    clinic_query = _location_query(state, district, "", "")
    if clinic_id:
        clinic_query["clinic_id"] = clinic_id
    clinics = await db.clinics.find(clinic_query, _clinic_projection()).to_list(2000)
    clinic_map = {row["clinic_id"]: row for row in clinics}
    if not clinic_map:
        return {"items": [], "page": page, "limit": limit, "total": 0, "pages": 0}
    doctor_query = {"clinic_id": {"$in": list(clinic_map)}, "status": "active", "public_directory_enabled": True}
    if specialization:
        doctor_query["specialization"] = {"$regex": f"^{specialization.strip()}$", "$options": "i"}
    if q:
        doctor_query["$or"] = [{field: {"$regex": q.strip(), "$options": "i"}}
                                for field in ("name", "specialization", "qualification")]
    doctors = await db.doctors.find(doctor_query, {"_id": 0, "doctor_id": 1, "user_id": 1, "clinic_id": 1,
        "name": 1, "specialization": 1, "sub_specialization": 1, "qualification": 1,
        "years_of_experience": 1, "bio": 1, "languages": 1, "registration_number": 1,
        "registration_council": 1, "department": 1, "designation": 1,
        "profile_image_path": 1, "consultation_fee": 1, "online_booking_enabled": 1}).sort("name", 1).to_list(5000)
    grouped = {}
    for doctor in doctors:
        public_id = doctor.get("user_id") or doctor["doctor_id"]
        entry = grouped.setdefault(public_id, {"public_profile_id": public_id, "name": doctor.get("name"),
            "specialization": doctor.get("specialization"), "qualification": doctor.get("qualification"),
            "sub_specialization": doctor.get("sub_specialization"),
            "years_of_experience": doctor.get("years_of_experience"), "bio": doctor.get("bio"),
            "languages": doctor.get("languages") or [], "registration_number": doctor.get("registration_number"),
            "registration_council": doctor.get("registration_council"), "department": doctor.get("department"),
            "designation": doctor.get("designation"), "profile_image_path": doctor.get("profile_image_path"), "practices": []})
        entry["practices"].append({"doctor_id": doctor["doctor_id"], "clinic": clinic_map[doctor["clinic_id"]],
                                   "consultation_fee": doctor.get("consultation_fee"),
                                   "online_booking_enabled": doctor.get("online_booking_enabled", True)})
    items = list(grouped.values()); total = len(items); start = (page - 1) * limit
    return {"items": items[start:start + limit], "page": page, "limit": limit, "total": total,
            "pages": ceil(total / limit) if total else 0}


@router.get("/doctors/{public_profile_id}")
async def directory_doctor(public_profile_id: str):
    doctor = await db.doctors.find_one({"$or": [{"user_id": public_profile_id}, {"doctor_id": public_profile_id}],
                                        "status": "active", "public_directory_enabled": True}, {"_id": 0})
    if not doctor:
        raise HTTPException(404, "Public doctor profile not found")
    identity_query = {"user_id": doctor.get("user_id")} if doctor.get("user_id") else {"doctor_id": doctor["doctor_id"]}
    practices = await db.doctors.find({**identity_query, "status": "active", "public_directory_enabled": True}, {"_id": 0}).to_list(100)
    clinic_ids = [row["clinic_id"] for row in practices]
    clinics = await db.clinics.find({"clinic_id": {"$in": clinic_ids}, "status": "active", "deleted_at": None,
                                     "public_directory_enabled": True}, _clinic_projection()).to_list(100)
    clinic_map = {row["clinic_id"]: row for row in clinics}
    visible = [row for row in practices if row["clinic_id"] in clinic_map]
    if not visible: raise HTTPException(404, "Public doctor profile not found")
    primary = visible[0]
    return {"public_profile_id": public_profile_id, "name": primary.get("name"),
            "specialization": primary.get("specialization"), "sub_specialization": primary.get("sub_specialization"),
            "qualification": primary.get("qualification"), "years_of_experience": primary.get("years_of_experience"),
            "bio": primary.get("bio"), "languages": primary.get("languages") or [],
            "registration_number": primary.get("registration_number"), "registration_council": primary.get("registration_council"),
            "department": primary.get("department"), "designation": primary.get("designation"),
            "profile_image_path": primary.get("profile_image_path"),
            "practices": [{"doctor_id": row["doctor_id"], "clinic": clinic_map[row["clinic_id"]],
                           "consultation_fee": row.get("consultation_fee"),
                           "online_booking_enabled": row.get("online_booking_enabled", True)} for row in visible]}
