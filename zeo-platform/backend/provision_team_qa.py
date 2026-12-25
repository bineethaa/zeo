"""Explicit, additive team QA fixture. Never reseeds or deletes existing tenants.

Run with --apply only after authorization. Stops if the dedicated slug exists.
Prints generated credentials once: capture privately, never commit its output.
"""
import argparse
import asyncio
import json
import secrets
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from db import db
from auth import hash_password
from models import gen_id, utcnow, DoctorInput, StaffInput, PatientInput, ServiceInput, AppointmentInput, EncounterUpdate
from permissions import ensure_default_role_assignment
from routes.admin_routes import create_clinic, CreateClinicInput
from routes.clinic_routes import create_doctor, create_staff, create_patient, create_service
from routes.doctor_module_routes import set_schedule, ScheduleDayInput
from routes.services_module_routes import assign_doctor, DoctorServiceInput, get_available_slots
from routes.appointment_routes import create_appointment
from routes.visit_routes import register_walk_in, WalkInInput, start_or_resume_visit_encounter, StartVisitEncounterInput
from routes.encounter_routes import update_encounter
from routes.followups_module_routes import create_followup, FollowUpCreate

SLUG = "medigenie-team-qa-20260831"


async def main():
    if await db.clinics.find_one({"slug": SLUG}):
        raise RuntimeError("QA clinic already exists. Inspect it; do not overwrite or reseed.")
    actor = await db.users.find_one({"email": "superadmin1@medigenie.in", "role": "super_admin", "status": "active"}, {"_id": 0})
    if not actor:
        raise RuntimeError("Expected authorized provisioning actor is unavailable")
    plan = await db.plans.find_one({"status": "active", "name": "Pro"}, {"_id": 0})
    if not plan:
        raise RuntimeError("Active Pro trial plan unavailable; review before provisioning")
    accounts = {role: {"email": f"medigenie.qa.{role}.20260831@example.com", "password": secrets.token_urlsafe(20)}
                for role in ("admin", "doctor", "reception", "patient")}
    for account in accounts.values():
        if await db.users.find_one({"email": account["email"]}):
            raise RuntimeError("QA email already exists; refusing to overwrite credentials")
    result = await create_clinic(CreateClinicInput(
        name="DEMO ONLY — MediGenie Team QA", slug=SLUG,
        admin_name="DEMO QA Clinic Admin", admin_email=accounts["admin"]["email"],
        admin_password=accounts["admin"]["password"], plan_id=plan["plan_id"],
        address="Synthetic QA clinic — not a healthcare location",
        description="Team software testing only. All records are synthetic; no clinical care or real payments.",
    ), actor)
    cid = result["clinic_id"]
    oid = gen_id("org")
    await db.organizations.insert_one({"organization_id": oid, "name": "DEMO Team QA", "primary_branch_id": cid,
                                       "status": "active", "created_at": utcnow(), "qa_fixture": SLUG})
    await db.clinics.update_one({"clinic_id": cid}, {"$set": {
        "qa_fixture": SLUG, "public_directory_enabled": False, "organization_id": oid,
        "branch_id": cid, "is_primary_branch": True, "branch_code": "TEAM-QA", "timezone": "Asia/Kolkata",
    }})
    admin = await db.users.find_one({"user_id": result["admin_user_id"]}, {"_id": 0})
    doctor = await create_doctor(DoctorInput(name="DEMO QA Doctor", email=accounts["doctor"]["email"],
        password=accounts["doctor"]["password"], specialization="General Medicine", bio="Fictional test profile, not a real doctor"), admin)
    await db.doctors.update_one({"doctor_id": doctor["doctor_id"], "clinic_id": cid},
                                {"$set": {"public_directory_enabled": False, "qa_fixture": SLUG}})
    await create_staff(StaffInput(name="DEMO QA Reception", email=accounts["reception"]["email"], password=accounts["reception"]["password"]), admin)
    patients = []
    for label in ("Portal Patient", "Walk-in Patient", "Booked Patient", "Follow-up Patient"):
        patient = await create_patient(PatientInput(name="DEMO QA " + label, gender="other", age=30,
                                                   medical_history_text="SYNTHETIC SOFTWARE TEST DATA — NOT CLINICAL ADVICE", status="active"), admin)
        await db.patients.update_one({"patient_id": patient["patient_id"], "clinic_id": cid},
                                    {"$set": {"notifications_opt_out": True, "qa_fixture": SLUG}})
        patients.append(patient)
    patient_uid = gen_id("user")
    await db.users.insert_one({"user_id": patient_uid, "name": "DEMO QA Portal Patient", "email": accounts["patient"]["email"],
        "password_hash": hash_password(accounts["patient"]["password"]), "role": "patient", "clinic_id": cid,
        "status": "active", "created_at": utcnow(), "qa_fixture": SLUG})
    await ensure_default_role_assignment(patient_uid, "patient", cid, admin["user_id"])
    await db.patients.update_one({"patient_id": patients[0]["patient_id"], "clinic_id": cid},
                                {"$set": {"user_id": patient_uid, "portal_enabled": True}})
    await db.users.update_many({"clinic_id": cid}, {"$set": {"qa_fixture": SLUG}})
    await db.user_clinic_memberships.update_many({"clinic_id": cid}, {"$set": {"organization_id": oid, "branch_id": cid}})
    service_rows = []
    for name, price, fee in (("DEMO General Consultation", 500, 450), ("DEMO Follow-up Consultation", 300, None)):
        service = await create_service(ServiceInput(name=name, price=price, duration_minutes=30, online_booking_enabled=True), admin)
        await assign_doctor(service["service_id"], DoctorServiceInput(doctor_id=doctor["doctor_id"], custom_fee=fee), admin)
        service_rows.append(service)
    await set_schedule(doctor["doctor_id"], [ScheduleDayInput(day_of_week=day, start_time="08:00", end_time="22:00") for day in range(7)], admin)
    doctor_user = await db.users.find_one({"user_id": doctor["user_id"]}, {"_id": 0})
    reception = await db.users.find_one({"email": accounts["reception"]["email"]}, {"_id": 0})
    today = datetime.now(ZoneInfo("Asia/Kolkata")).date()
    appointments = []
    for index in range(3):
        for offset in range(3):
            slots = await get_available_slots(doctor["doctor_id"], service_rows[0]["service_id"], today + timedelta(days=offset), cid)
            usable = [slot for slot in slots["slots"] if datetime.fromisoformat(slot["start"].replace("Z", "+00:00")) > datetime.now(timezone.utc) + timedelta(minutes=15)]
            if usable:
                break
        if not usable:
            raise RuntimeError("No QA booking slots available; stop and inspect the newly created clinic")
        appointment = await create_appointment(AppointmentInput(patient_id=patients[index]["patient_id"], doctor_id=doctor["doctor_id"],
            service_id=service_rows[0]["service_id"], appointment_datetime=usable[0]["start"], notes="DEMO ONLY — team workflow practice"), reception)
        appointments.append(appointment["appointment_id"])
    # Keep a separate walk-in waiting for the team's check-in/start exercise.
    waiting = await register_walk_in(WalkInInput(patient_id=patients[1]["patient_id"], doctor_id=doctor["doctor_id"],
        service_id=service_rows[0]["service_id"], visit_reason="DEMO ONLY — waiting walk-in workflow"), reception)
    # A completed synthetic encounter with a treatment chain and a due follow-up.
    walkin = await register_walk_in(WalkInInput(patient_id=patients[3]["patient_id"], doctor_id=doctor["doctor_id"],
        service_id=service_rows[1]["service_id"], visit_reason="DEMO ONLY — follow-up continuity exercise"), reception)
    started = await start_or_resume_visit_encounter(walkin["visit_id"], StartVisitEncounterInput(
        chain_decision="start_new", chain_title="DEMO treatment continuity", chief_complaint="Synthetic consultation for software testing"), doctor_user)
    eid = started["encounter"]["encounter_id"]
    await update_encounter(eid, EncounterUpdate(vitals={"blood_pressure": "120/80", "pulse": 72, "temperature": 98.6,
        "spo2": 98, "weight": 70, "height": 170, "respiratory_rate": 16}, diagnosis="DEMO DATA — no clinical diagnosis",
        clinical_notes="Synthetic training encounter. Do not use for medical care.", status="Completed"), doctor_user)
    followup_slots = await get_available_slots(doctor["doctor_id"], service_rows[1]["service_id"], today + timedelta(days=7), cid)
    if not followup_slots["slots"]:
        raise RuntimeError("No QA follow-up slot available; inspect the newly created clinic")
    await create_followup(FollowUpCreate(patient_id=patients[3]["patient_id"], doctor_id=doctor["doctor_id"],
        service_id=service_rows[1]["service_id"], appointment_datetime=followup_slots["slots"][0]["start"],
        source_encounter_id=eid, treatment_chain_id=started["encounter"].get("treatment_chain_id"),
        patient_confirmed=True, reason="DEMO slot-booked follow-up exercise"), doctor_user)
    print(json.dumps({"clinic_id": cid, "slug": SLUG, "accounts": accounts, "doctor_id": doctor["doctor_id"],
        "patients": [p["patient_id"] for p in patients], "appointments": appointments, "waiting_visit": waiting["visit_id"],
        "completed_encounter": eid, "services": [s["service_id"] for s in service_rows]}, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    if not args.apply:
        parser.error("Explicit --apply required; creates only the dedicated QA clinic")
    asyncio.run(main())
