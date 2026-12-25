"""Public Website Rendering Routes."""
from datetime import datetime, timezone, timedelta
from fastapi import APIRouter, HTTPException, Depends, Response
from db import db
from models import gen_id, utcnow

router = APIRouter(prefix="/api/public", tags=["public_website"])

@router.get("/clinics")
async def public_get_clinics():
    return await db.clinics.find({"status": "active"}, {"_id": 0, "clinic_id": 1, "name": 1, "slug": 1, "address": 1}).to_list(100)

@router.get("/website/{slug}")
async def get_public_website(slug: str):
    clinic = await db.clinics.find_one({"slug": slug, "status": "active"}, {"_id": 0})
    if not clinic:
        raise HTTPException(404, "Clinic not found")
    cid = clinic["clinic_id"]

    web = await db.clinic_websites.find_one({"clinic_id": cid}, {"_id": 0})
    if not web:
        return {"mode": "basic", "clinic": clinic}
    
    if web.get("status") != "published" or web.get("mode") != "advanced":
        return {"mode": "basic", "clinic": clinic}

    # Fetch active doctors
    doctors = await db.doctors.find({"clinic_id": cid, "status": "active"}, {"_id": 0, "doctor_id": 1, "name": 1, "specialization": 1, "qualification": 1, "experience_years": 1}).to_list(100)
    
    # Fetch active services
    services = await db.services.find({"clinic_id": cid, "status": "active", "online_booking_enabled": True}, {"_id": 0, "service_id": 1, "name": 1, "description": 1, "duration_minutes": 1, "fee": 1}).to_list(100)
    
    # Fetch active pages
    pages = await db.clinic_website_pages.find({"clinic_id": cid, "is_enabled": True}, {"_id": 0}).sort("display_order", 1).to_list(100)
    
    # Fetch FAQs
    faqs = await db.clinic_website_faqs.find({"clinic_id": cid, "is_enabled": True}, {"_id": 0}).sort("display_order", 1).to_list(100)

    # Fetch Testimonials
    testimonials = await db.clinic_website_testimonials.find({"clinic_id": cid, "is_published": True}, {"_id": 0}).sort("display_order", 1).to_list(100)

    # Fetch Gallery
    gallery = await db.clinic_website_gallery.find({"clinic_id": cid, "is_enabled": True}, {"_id": 0}).sort("display_order", 1).to_list(100)

    return {
        "mode": "advanced",
        "clinic": clinic,
        "website": web,
        "pages": pages,
        "doctors": doctors,
        "services": services,
        "faqs": faqs,
        "testimonials": testimonials,
        "gallery": gallery
    }


@router.get("/calendar/{doctor_id}/{token}.ics")
async def doctor_ical_feed(doctor_id: str, token: str):
    """Read-only iCal subscription feed for a doctor's upcoming appointments.
    Token-gated (no login) so it can be added directly to Google/Apple
    Calendar as a subscribed URL."""
    doctor = await db.doctors.find_one({"doctor_id": doctor_id}, {"_id": 0})
    if not doctor or not doctor.get("ical_token") or doctor["ical_token"] != token:
        raise HTTPException(404, "Feed not found")
    clinic = await db.clinics.find_one({"clinic_id": doctor["clinic_id"]}, {"_id": 0, "name": 1})
    clinic_name = clinic.get("name", "Clinic") if clinic else "Clinic"
    cutoff = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    appts = await db.appointments.find(
        {"doctor_id": doctor_id, "appointment_datetime": {"$gte": cutoff}, "status": {"$nin": ["Cancelled"]}},
        {"_id": 0},
    ).sort("appointment_datetime", 1).limit(300).to_list(300)

    def _fmt(dt_str: str) -> str:
        dt = datetime.fromisoformat(dt_str)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")

    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//MediGenie//Doctor Calendar//EN",
              "CALSCALE:GREGORIAN", f"X-WR-CALNAME:{doctor.get('name', 'Doctor')} — {clinic_name}"]
    for a in appts:
        try:
            start_dt = datetime.fromisoformat(a["appointment_datetime"])
        except Exception:
            continue
        end_dt = start_dt + timedelta(minutes=a.get("duration_minutes", 30))
        patient = await db.patients.find_one({"patient_id": a["patient_id"]}, {"_id": 0, "name": 1})
        service = await db.services.find_one({"service_id": a.get("service_id")}, {"_id": 0, "name": 1})
        summary = f"{service.get('name') if service else 'Appointment'} — {patient.get('name') if patient else 'Patient'}"
        lines += [
            "BEGIN:VEVENT",
            f"UID:{a['appointment_id']}@medigenie",
            f"DTSTAMP:{_fmt(utcnow())}",
            f"DTSTART:{_fmt(a['appointment_datetime'])}",
            f"DTEND:{end_dt.strftime('%Y%m%dT%H%M%SZ') if end_dt.tzinfo is None else _fmt(end_dt.isoformat())}",
            f"SUMMARY:{summary}",
            f"STATUS:{'CONFIRMED' if a.get('status') not in ('Cancelled', 'No Show', 'Expired') else 'CANCELLED'}",
            f"DESCRIPTION:Status: {a.get('status', 'Scheduled')}",
            "END:VEVENT",
        ]
    lines.append("END:VCALENDAR")
    ics_content = "\r\n".join(lines) + "\r\n"
    return Response(content=ics_content, media_type="text/calendar; charset=utf-8")
