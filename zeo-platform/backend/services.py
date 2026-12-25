"""Shared service helpers used across routes (avoid circular imports)."""
from db import db


async def compute_setup_checklist(clinic_id: str) -> dict:
    """Compute clinic onboarding checklist status from DB state.

    Returns same shape as GET /api/clinic/setup-checklist.
    """
    if not clinic_id:
        return {"steps": [], "completed": 0, "total": 0, "percent": 0, "clinic_slug": None}

    clinic = await db.clinics.find_one({"clinic_id": clinic_id}, {"_id": 0}) or {}
    profile_done = bool(clinic.get("address") and clinic.get("phone") and clinic.get("description"))

    doctors_count = await db.doctors.count_documents({"clinic_id": clinic_id, "status": "active"})
    services_count = await db.services.count_documents({"clinic_id": clinic_id, "status": "active"})
    availability_count = await db.doctor_schedules.count_documents(
        {"clinic_id": clinic_id, "is_working_day": True}
    )
    if not availability_count:
        availability_count = await db.doctor_availability.count_documents(
            {"clinic_id": clinic_id, "is_available": True}
        )
    first_doctor = await db.doctors.find_one(
        {"clinic_id": clinic_id, "status": "active"}, {"_id": 0, "doctor_id": 1}
    )
    assignments = await db.doctor_services.find(
        {"clinic_id": clinic_id, "status": "active"}, {"_id": 0}
    ).to_list(2000)
    assigned_pairs = 0
    booking_ready = False
    for assignment in assignments:
        doctor = await db.doctors.find_one(
            {"clinic_id": clinic_id, "doctor_id": assignment.get("doctor_id"), "status": "active"},
            {"_id": 0, "doctor_id": 1},
        )
        service = await db.services.find_one(
            {"clinic_id": clinic_id, "service_id": assignment.get("service_id"), "status": "active"},
            {"_id": 0, "online_booking_enabled": 1},
        )
        if not doctor or not service:
            continue
        assigned_pairs += 1
        # Modern off-days override legacy availability for the same weekday.
        schedules = await db.doctor_schedules.find(
            {"clinic_id": clinic_id, "doctor_id": doctor["doctor_id"]}, {"_id": 0}
        ).to_list(7)
        legacy = await db.doctor_availability.find(
            {"clinic_id": clinic_id, "doctor_id": doctor["doctor_id"], "is_available": True}, {"_id": 0}
        ).to_list(7)
        modern_days = {row.get("day_of_week") for row in schedules}
        working = [row for row in schedules if row.get("is_working_day")]
        working += [row for row in legacy if row.get("day_of_week") not in modern_days]
        has_hours = any(row.get("start_time") and row.get("end_time")
                        and row["start_time"] < row["end_time"] for row in working)
        if service.get("online_booking_enabled") and assignment.get("online_booking_enabled") is not False and has_hours:
            booking_ready = True
    receptionists = await db.users.count_documents(
        {"clinic_id": clinic_id, "role": "receptionist", "status": "active"}
    )

    steps = [
        {
            "id": "profile",
            "title": "Complete your clinic profile",
            "description": "Add your address, phone, and a short description.",
            "cta": "Edit profile",
            "link": "/clinic-admin/profile",
            "done": profile_done,
        },
        {
            "id": "doctors",
            "title": "Add your first doctor",
            "description": "Doctors power your appointment calendar.",
            "cta": "Add doctor",
            "link": "/clinic-admin/doctors/new",
            "done": doctors_count > 0,
            "count": doctors_count,
        },
        {
            "id": "services",
            "title": "Set up services",
            "description": "Define service names, durations and prices.",
            "cta": "Add service",
            "link": "/clinic-admin/services/new",
            "done": services_count > 0,
            "count": services_count,
        },
        {
            "id": "doctor_services",
            "title": "Assign services to doctors",
            "description": "Link active services to the doctors who provide them, and confirm their fees.",
            "cta": "Configure doctor services",
            "link": "/clinic-admin/doctors",
            "done": assigned_pairs > 0,
            "count": assigned_pairs,
        },
        {
            "id": "availability",
            "title": "Configure doctor availability",
            "description": "Set the days and hours each doctor is available.",
            "cta": "Set hours",
            "link": (f"/clinic-admin/doctors/{first_doctor['doctor_id']}?tab=schedule" if first_doctor else "/clinic-admin/doctors/new"),
            "done": availability_count > 0,
        },
        {
            "id": "booking",
            "title": "Publish your booking page",
            "description": "Share your MediGenie booking link with patients." if booking_ready else "Assign an online-bookable service to an active doctor with working hours before sharing the booking page.",
            "cta": "Open booking page" if booking_ready else "Complete booking setup",
            "link": (clinic.get("slug") and f"/clinic/{clinic['slug']}") if booking_ready else "/clinic-admin/doctors",
            "done": booking_ready,
        },
        {
            "id": "staff",
            "title": "Invite reception staff",
            "description": "Let your front desk manage check-ins and payments.",
            "cta": "Add staff",
            "link": "/clinic-admin/staff/new",
            "done": receptionists > 0,
            "count": receptionists,
        },
    ]
    completed = sum(1 for s in steps if s["done"])
    total = len(steps)
    return {
        "steps": steps,
        "completed": completed,
        "total": total,
        "percent": round(completed * 100 / total) if total else 0,
        "clinic_slug": clinic.get("slug"),
    }
