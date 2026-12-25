"""Seed sample data for MediGenie."""
import asyncio
from datetime import datetime, timezone, timedelta
from db import db
from models import gen_id, utcnow
from auth import hash_password


async def seed():
    # Wipe existing test seed entities first (idempotent)
    await db.users.delete_many({})
    await db.clinics.delete_many({})
    await db.plans.delete_many({})
    await db.services.delete_many({})
    await db.doctors.delete_many({})
    await db.doctor_availability.delete_many({})
    await db.patients.delete_many({})
    await db.appointments.delete_many({})
    await db.encounters.delete_many({})
    await db.treatment_chains.delete_many({})
    await db.prescriptions.delete_many({})
    await db.followups.delete_many({})
    await db.invoices.delete_many({})
    await db.payments.delete_many({})
    await db.audit_logs.delete_many({})
    await db.impersonation_sessions.delete_many({})
    await db.user_sessions.delete_many({})
    await db.notifications.delete_many({})

    # Plans
    plans = [
        {"plan_id": gen_id("plan"), "name": "Starter", "price": 999, "billing_cycle": "monthly",
         "features": ["1 clinic", "3 doctors", "Online booking", "Basic patient management"], "limits": {"doctors": 3}, "status": "active"},
        {"plan_id": gen_id("plan"), "name": "Growth", "price": 2999, "billing_cycle": "monthly",
         "features": ["10 doctors", "Billing/invoicing", "Follow-ups", "Reports", "MediGenie assistant"], "limits": {"doctors": 10}, "status": "active"},
        {"plan_id": gen_id("plan"), "name": "Pro", "price": 5999, "billing_cycle": "monthly",
         "features": ["Unlimited doctors", "Advanced reports", "Treatment chains", "Prescriptions"], "limits": {"doctors": 999}, "status": "active"},
        {"plan_id": gen_id("plan"), "name": "Enterprise", "price": 14999, "billing_cycle": "monthly",
         "features": ["Multi-location", "Custom integrations", "Dedicated support", "Custom branding"], "limits": {}, "status": "active"},
    ]
    await db.plans.insert_many(plans)
    growth_plan = plans[1]

    # Super admin
    super_id = gen_id("user")
    await db.users.insert_one({
        "user_id": super_id, "name": "Akshay Manoj", "email": "superadmin@medigenie.in",
        "phone": "+919000000000", "role": "super_admin", "clinic_id": None, "status": "active",
        "password_hash": hash_password("password123"), "created_at": utcnow(),
    })

    # Clinics
    clinics_data = [
        ("Sunrise Family Clinic", "sunrise", "Anita Kumar", "admin@sunrise.in"),
        ("City Dental Care", "citydental", "Vikram Sethi", "admin@citydental.in"),
        ("Prime Health Centre", "primehealth", "Lakshmi Iyer", "admin@primehealth.in"),
    ]
    clinic_ids = {}
    for name, slug, admin_name, admin_email in clinics_data:
        cid = gen_id("clinic")
        clinic_ids[slug] = cid
        await db.clinics.insert_one({
            "clinic_id": cid, "name": name, "slug": slug,
            "address": "MG Road, Bangalore", "phone": "+918000000000",
            "email": admin_email, "description": f"Welcome to {name} — providing quality healthcare since 2018.",
            "status": "active", "plan_id": growth_plan["plan_id"],
            "trial_ends_at": (datetime.now(timezone.utc) + timedelta(days=14)).isoformat(),
            "created_at": utcnow(),
        })
        admin_id = gen_id("user")
        await db.users.insert_one({
            "user_id": admin_id, "name": admin_name, "email": admin_email,
            "phone": "+918111111111", "role": "clinic_admin", "clinic_id": cid, "status": "active",
            "password_hash": hash_password("password123"), "created_at": utcnow(),
        })

    sunrise_cid = clinic_ids["sunrise"]
    dental_cid = clinic_ids["citydental"]

    # Services for Sunrise
    svc_consult_id = gen_id("svc")
    svc_followup_id = gen_id("svc")
    svc_pediatric_id = gen_id("svc")
    sunrise_services = [
        {"service_id": svc_consult_id, "clinic_id": sunrise_cid, "name": "General Consultation",
         "description": "General physician consultation", "duration_minutes": 30, "price": 500,
         "tax_applicable": False, "category": "Consultation", "color": "#2090CF",
         "online_booking_enabled": True, "status": "active"},
        {"service_id": svc_followup_id, "clinic_id": sunrise_cid, "name": "Follow-up Consultation",
         "description": "Follow-up visit", "duration_minutes": 15, "price": 300,
         "tax_applicable": False, "category": "Consultation", "color": "#66C32C",
         "online_booking_enabled": True, "status": "active"},
        {"service_id": svc_pediatric_id, "clinic_id": sunrise_cid, "name": "Pediatric Consultation",
         "description": "Child healthcare", "duration_minutes": 30, "price": 600,
         "tax_applicable": False, "category": "Pediatrics", "color": "#F4B000",
         "online_booking_enabled": True, "status": "active"},
    ]
    await db.services.insert_many(sunrise_services)

    # Dental service
    svc_dental_id = gen_id("svc")
    await db.services.insert_one({
        "service_id": svc_dental_id, "clinic_id": dental_cid, "name": "Dental Cleaning",
        "description": "Comprehensive dental cleaning", "duration_minutes": 45, "price": 1200,
        "tax_applicable": True, "category": "Dental", "color": "#00A2E8",
        "online_booking_enabled": True, "status": "active"
    })

    # Doctors for Sunrise
    def _doc(clinic_id, name, email, spec, qual, fee):
        uid = gen_id("user")
        did = gen_id("doc")
        return (uid, did, {
            "user_id": uid, "name": name, "email": email, "phone": "+919812345678",
            "role": "doctor", "clinic_id": clinic_id, "status": "active",
            "password_hash": hash_password("password123"), "created_at": utcnow(),
        }, {
            "doctor_id": did, "user_id": uid, "clinic_id": clinic_id, "name": name,
            "email": email, "phone": "+919812345678", "specialization": spec,
            "qualification": qual, "consultation_fee": fee, "bio": f"{spec} with 10+ years experience",
            "services": [], "calendar_connected": False, "status": "active",
        })

    anjali_uid, anjali_did, anjali_user, anjali_doc = _doc(sunrise_cid, "Dr. Anjali Menon", "anjali@sunrise.in", "General Physician", "MBBS, MD", 500)
    priya_uid, priya_did, priya_user, priya_doc = _doc(sunrise_cid, "Dr. Priya Sharma", "priya@sunrise.in", "Pediatrician", "MBBS, DCH", 600)
    rahul_uid, rahul_did, rahul_user, rahul_doc = _doc(dental_cid, "Dr. Rahul Nair", "rahul@citydental.in", "Dentist", "BDS, MDS", 800)
    anjali_doc["services"] = [svc_consult_id, svc_followup_id]
    priya_doc["services"] = [svc_pediatric_id, svc_followup_id]
    rahul_doc["services"] = [svc_dental_id]

    await db.users.insert_many([anjali_user, priya_user, rahul_user])
    await db.doctors.insert_many([anjali_doc, priya_doc, rahul_doc])

    # Availability (Mon-Fri 9-13, 14-17)
    for did, cid in [(anjali_did, sunrise_cid), (priya_did, sunrise_cid), (rahul_did, dental_cid)]:
        for dow in range(0, 6):  # Mon-Sat
            await db.doctor_availability.insert_one({
                "availability_id": gen_id("av"), "doctor_id": did, "clinic_id": cid,
                "day_of_week": dow, "start_time": "09:00", "end_time": "17:00",
                "break_start": "13:00", "break_end": "14:00", "is_available": True,
            })

    # Receptionist
    recept_uid = gen_id("user")
    await db.users.insert_one({
        "user_id": recept_uid, "name": "Reema D'Souza", "email": "reception@sunrise.in",
        "phone": "+918001112222", "role": "receptionist", "clinic_id": sunrise_cid, "status": "active",
        "password_hash": hash_password("password123"), "created_at": utcnow(),
    })

    # Patients
    arjun_uid = gen_id("user")
    await db.users.insert_one({
        "user_id": arjun_uid, "name": "Arjun Kumar", "email": "arjun@example.com",
        "phone": "+919900112233", "role": "patient", "clinic_id": None, "status": "active",
        "password_hash": hash_password("password123"), "created_at": utcnow(),
    })
    arjun_pid = gen_id("pat")
    meera_pid = gen_id("pat")
    riya_pid = gen_id("pat")
    await db.patients.insert_many([
        {"patient_id": arjun_pid, "clinic_id": sunrise_cid, "user_id": arjun_uid,
         "name": "Arjun Kumar", "phone": "+919900112233", "email": "arjun@example.com",
         "gender": "Male", "date_of_birth": "1992-04-15", "address": "Indiranagar, Bangalore",
         "blood_group": "O+", "allergies": "None", "medical_history": "No major history",
         "emergency_contact": "+919900112299", "created_at": utcnow()},
        {"patient_id": meera_pid, "clinic_id": sunrise_cid, "user_id": None,
         "name": "Meera Nair", "phone": "+919901223344", "email": "meera@example.com",
         "gender": "Female", "date_of_birth": "1988-09-21", "address": "Koramangala, Bangalore",
         "blood_group": "A+", "allergies": "Penicillin", "medical_history": "Hypertension",
         "emergency_contact": "+919901223399", "created_at": utcnow()},
        {"patient_id": riya_pid, "clinic_id": sunrise_cid, "user_id": None,
         "name": "Riya Thomas", "phone": "+919902334455", "email": "riya@example.com",
         "gender": "Female", "date_of_birth": "2018-01-05", "address": "Whitefield, Bangalore",
         "blood_group": "B+", "allergies": "None", "medical_history": "Pediatric",
         "emergency_contact": "+919902334499", "created_at": utcnow()},
    ])

    # Appointments
    now = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    today_10 = now.replace(hour=10)
    today_11 = now.replace(hour=11)
    tomorrow_10 = today_10 + timedelta(days=1)
    next_week = today_10 + timedelta(days=7)
    appts = [
        ("Confirmed", arjun_pid, anjali_did, svc_consult_id, today_10, 30),
        ("Scheduled", meera_pid, anjali_did, svc_followup_id, today_11, 15),
        ("Scheduled", riya_pid, priya_did, svc_pediatric_id, tomorrow_10, 30),
        ("Scheduled", arjun_pid, anjali_did, svc_followup_id, next_week, 15),
    ]
    for status, pid, did, sid, dt, dur in appts:
        await db.appointments.insert_one({
            "appointment_id": gen_id("appt"), "clinic_id": sunrise_cid, "patient_id": pid,
            "doctor_id": did, "service_id": sid,
            "appointment_datetime": dt.isoformat(), "duration_minutes": dur,
            "status": status, "source": "Patient Online",
            "created_at": utcnow(),
        })

    # One completed encounter + prescription + invoice (paid) for sample reports
    chain_id = gen_id("chain")
    await db.treatment_chains.insert_one({
        "chain_id": chain_id, "clinic_id": sunrise_cid, "patient_id": meera_pid,
        "primary_doctor_id": anjali_did, "title": "Hypertension Management",
        "main_problem": "Elevated BP", "status": "Active",
        "start_date": utcnow(),
    })
    enc_id = gen_id("enc")
    await db.encounters.insert_one({
        "encounter_id": enc_id, "clinic_id": sunrise_cid, "patient_id": meera_pid,
        "doctor_id": anjali_did, "appointment_id": None, "treatment_chain_id": chain_id,
        "encounter_datetime": (now - timedelta(days=2)).isoformat(),
        "chief_complaint": "Headache and dizziness", "symptoms": "Headache for 3 days, mild dizziness",
        "vitals": {"bp": "150/95", "pulse": "82", "temp": "98.4", "spo2": "98"},
        "observations": "BP elevated", "diagnosis": "Stage 1 Hypertension",
        "clinical_notes": "Start anti-hypertensive medication. Follow up in 1 week.",
        "internal_notes": "Patient is anxious about diagnosis",
        "status": "Completed",
        "created_at": utcnow(), "updated_at": utcnow(),
    })
    await db.prescriptions.insert_one({
        "prescription_id": gen_id("rx"), "clinic_id": sunrise_cid, "encounter_id": enc_id,
        "patient_id": meera_pid, "doctor_id": anjali_did,
        "items": [
            {"medicine_name": "Amlodipine", "strength": "5mg", "dosage": "1 tablet", "frequency": "Once daily", "duration": "30 days", "timing": "Morning after breakfast", "instructions": "Take with water"},
            {"medicine_name": "Paracetamol", "strength": "500mg", "dosage": "1 tablet", "frequency": "As needed", "duration": "5 days", "timing": "When headache", "instructions": "Max 4 per day"},
        ],
        "notes": "Avoid salt. Monitor BP at home.",
        "created_at": utcnow(),
    })
    # Follow-up
    await db.followups.insert_one({
        "followup_id": gen_id("fu"), "clinic_id": sunrise_cid, "patient_id": meera_pid,
        "doctor_id": anjali_did, "treatment_chain_id": chain_id, "previous_encounter_id": enc_id,
        "recommended_date": (now + timedelta(days=5)).isoformat(),
        "reason": "BP check", "notes": "Bring home BP readings", "status": "Pending",
    })
    # Invoice (paid)
    inv_id = gen_id("inv")
    await db.invoices.insert_one({
        "invoice_id": inv_id, "clinic_id": sunrise_cid, "patient_id": meera_pid,
        "encounter_id": enc_id, "invoice_number": "INV-00001",
        "items": [{"description": "General Consultation", "service_id": svc_consult_id, "quantity": 1, "unit_price": 500, "tax_rate": 0, "total": 500}],
        "subtotal": 500, "discount": 0, "tax_amount": 0, "total": 500,
        "paid_amount": 500, "balance_amount": 0, "status": "Paid",
        "invoice_date": utcnow(), "notes": None,
    })
    await db.payments.insert_one({
        "payment_id": gen_id("pay"), "clinic_id": sunrise_cid, "invoice_id": inv_id,
        "patient_id": meera_pid, "amount": 500, "method": "Cash",
        "status": "Success", "collected_by": recept_uid, "payment_date": utcnow(),
    })

    # Pending invoice for Arjun
    inv_id2 = gen_id("inv")
    await db.invoices.insert_one({
        "invoice_id": inv_id2, "clinic_id": sunrise_cid, "patient_id": arjun_pid,
        "invoice_number": "INV-00002",
        "items": [{"description": "General Consultation", "service_id": svc_consult_id, "quantity": 1, "unit_price": 500, "tax_rate": 0, "total": 500}],
        "subtotal": 500, "discount": 0, "tax_amount": 0, "total": 500,
        "paid_amount": 0, "balance_amount": 500, "status": "Pending",
        "invoice_date": utcnow(), "notes": None,
    })

    print("Seed complete!")
    print("Super Admin: superadmin@medigenie.in / password123")
    print("Clinic Admin (Sunrise): admin@sunrise.in / password123")
    print("Doctor: anjali@sunrise.in / password123")
    print("Receptionist: reception@sunrise.in / password123")
    print("Patient: arjun@example.com / password123")


if __name__ == "__main__":
    asyncio.run(seed())
