"""Spread generated Final Location QA clinics across Kottayam for map testing."""
import asyncio

from db import db
from models import utcnow


LOCATIONS = [
    {"locality": "Kumarakom", "city": "Kottayam", "address": "Kumarakom Boat Jetty Road", "postal_code": "686563", "latitude": 9.6175, "longitude": 76.4301, "departments": ["Dental Care", "Dermatology"], "description": "Multispeciality outpatient care near Kumarakom with convenient online appointment booking."},
    {"locality": "Ettumanoor", "city": "Ettumanoor", "address": "MC Road, Ettumanoor", "postal_code": "686631", "latitude": 9.6682, "longitude": 76.5581, "departments": ["General Consultation", "Paediatrics"], "description": "Family-focused consultations, preventive care and paediatric services in Ettumanoor."},
    {"locality": "Pala", "city": "Pala", "address": "Hospital Junction, Pala", "postal_code": "686575", "latitude": 9.7135, "longitude": 76.6836, "departments": ["Cardiology", "Diagnostics and Laboratory"], "description": "Specialist consultations and diagnostic support serving Pala and nearby communities."},
    {"locality": "Changanassery", "city": "Changanassery", "address": "Central Junction, Changanassery", "postal_code": "686101", "latitude": 9.4459, "longitude": 76.5400, "departments": ["Orthopaedics", "Physiotherapy"], "description": "Orthopaedic assessment, rehabilitation and physiotherapy with online booking."},
    {"locality": "Kottayam", "city": "Kottayam", "address": "Nagampadam, Kottayam", "postal_code": "686001", "latitude": 9.5916, "longitude": 76.5222, "departments": ["Eye Care (Ophthalmology)", "ENT Care"], "description": "Eye and ENT consultations at a centrally located Kottayam clinic."},
]


async def main():
    clinics = await db.clinics.find({"name": {"$regex": "^Final Location Clinic "}}, {"_id": 0, "clinic_id": 1}).sort("created_at", 1).to_list(100)
    for index, clinic in enumerate(clinics):
        location = LOCATIONS[index % len(LOCATIONS)]
        await db.clinics.update_one({"clinic_id": clinic["clinic_id"]}, {"$set": {
            **location, "state": "Kerala", "district": "Kottayam", "public_directory_enabled": True,
            "location": {"type": "Point", "coordinates": [location["longitude"], location["latitude"]]},
            "location_confirmed_at": utcnow(), "updated_at": utcnow(),
        }})
    print(f"Updated {len(clinics)} directory QA clinics across {len(LOCATIONS)} locations")


if __name__ == "__main__":
    asyncio.run(main())
