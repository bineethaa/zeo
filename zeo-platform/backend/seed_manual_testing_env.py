"""Phase 6 cleanup + manual testing seed for MediGenie preview environment.

Creates exactly 2 demo clinics and deterministic role accounts requested by QA sprint.
"""

from __future__ import annotations

import os
import uuid
from datetime import datetime, timedelta, timezone

import bcrypt
from pymongo import MongoClient
from permissions import DEFAULT_ROLE_PERMISSIONS


PASSWORD = "MediGenie@Test2026!"


def gen_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


def hash_password(plain: str) -> str:
    return bcrypt.hashpw(plain.encode(), bcrypt.gensalt()).decode()


def pick_plan_ids(db):
    plans = list(db.plans.find({"status": "active"}, {"_id": 0}))
    if not plans:
        raise RuntimeError("No active plans found. Seed plans first.")
    by_price = sorted(plans, key=lambda p: float(p.get("monthly_price", p.get("price", 0)) or 0))
    basic = next((p for p in by_price if p.get("slug") in {"starter", "growth"}), by_price[0])
    premium = next((p for p in reversed(by_price) if p.get("slug") in {"enterprise", "pro"}), by_price[-1])
    return premium, basic


def ensure_role(db, slug: str, name: str, permissions: list[str], is_system_role: bool = True):
    role = db.roles.find_one({"slug": slug}, {"_id": 0})
    now = utcnow()
    if role:
        db.roles.update_one(
            {"role_id": role["role_id"]},
            {
                "$set": {
                    "name": name,
                    "permissions": permissions,
                    "status": "active",
                    "updated_at": now,
                    "is_system_role": is_system_role,
                },
                "$unset": {"deleted_at": ""},
            },
        )
        return role["role_id"]

    role_id = gen_id("role")
    db.roles.insert_one(
        {
            "role_id": role_id,
            "clinic_id": None,
            "name": name,
            "slug": slug,
            "description": f"Auto-seeded role: {name}",
            "role_type": "clinic" if slug != "patient" else "patient",
            "is_system_role": is_system_role,
            "is_default": True,
            "permissions": permissions,
            "status": "active",
            "created_by": "system",
            "created_at": now,
            "updated_at": now,
        }
    )
    return role_id


def seed():
    mongo_url = os.environ.get("MONGO_URL")
    db_name = os.environ.get("DB_NAME")
    if not mongo_url or not db_name:
        raise RuntimeError("MONGO_URL and DB_NAME are required")

    client = MongoClient(mongo_url)
    db = client[db_name]

    # Preserve platform integration settings only.
    platform_integrations = list(db.integration_settings.find({"owner_type": "platform"}, {"_id": 0}))

    # Remove old noisy custom roles but preserve system templates.
    db.roles.delete_many({"is_system_role": {"$ne": True}})

    # Clear tenant and user data.
    clear_collections = [
        "users",
        "user_roles",
        "user_perm_overrides",
        "user_sessions",
        "impersonation_sessions",
        "clinics",
        "clinic_subscriptions",
        "doctors",
        "services",
        "doctor_services",
        "doctor_schedules",
        "doctor_leaves",
        "doctor_blocked_slots",
        "doctor_availability",
        "patients",
        "appointments",
        "encounters",
        "treatment_chains",
        "prescriptions",
        "followups",
        "followup_contacts",
        "invoices",
        "payments",
        "audit_logs",
        "notifications",
        "notification_logs",
        "webhook_events",
        "integration_settings",
    ]
    for name in clear_collections:
        db[name].delete_many({})

    if platform_integrations:
        db.integration_settings.insert_many(platform_integrations)

    premium_plan, basic_plan = pick_plan_ids(db)

    now = datetime.now(timezone.utc)

    clinics = {
        "A": {
            "clinic_id": gen_id("clinic"),
            "name": "MediGenie Demo Clinic A",
            "slug": "medigenie-demo-clinic-a",
            "plan": premium_plan,
            "assistant_enabled": True,
        },
        "B": {
            "clinic_id": gen_id("clinic"),
            "name": "MediGenie Demo Clinic B",
            "slug": "medigenie-demo-clinic-b",
            "plan": basic_plan,
            "assistant_enabled": True,
        },
    }

    for c in clinics.values():
        db.clinics.insert_one(
            {
                "clinic_id": c["clinic_id"],
                "name": c["name"],
                "slug": c["slug"],
                "status": "active",
                "plan_id": c["plan"].get("plan_id"),
                "plan_slug": c["plan"].get("slug"),
                "online_booking_enabled": True,
                "patient_portal_enabled": True,
                "assistant_enabled": c["assistant_enabled"],
                "default_slot_duration": 15,
                "address": "Bangalore",
                "phone": "+91-9000000000",
                "created_at": utcnow(),
            }
        )
        db.clinic_subscriptions.insert_one(
            {
                "subscription_id": gen_id("sub"),
                "clinic_id": c["clinic_id"],
                "plan_id": c["plan"].get("plan_id"),
                "status": "active",
                "billing_cycle": "monthly",
                "price": float(c["plan"].get("monthly_price", c["plan"].get("price", 0)) or 0),
                "trial_ends_at": (now + timedelta(days=14)).isoformat(),
                "renewal_due_at": (now + timedelta(days=30)).isoformat(),
                "created_at": utcnow(),
                "updated_at": utcnow(),
            }
        )

    # Ensure clinic operational roles (create missing role templates if absent)
    role_ids: dict[str, str] = {}
    role_defaults = {
        "super_admin": ["*"],
        "clinic_admin": ["dashboard.view", "users.view", "users.create", "users.edit", "roles.view", "patients.view", "doctors.view", "services.view", "appointments.view", "followups.view", "billing.view", "reports.view", "clinic_integrations.view", "assistant.use"],
        "doctor": ["dashboard.view", "appointments.view", "appointments.view_own", "patients.view", "patients.view_details", "encounters.view", "encounters.create", "encounters.edit", "encounters.close", "prescriptions.view", "prescriptions.create", "followups.view", "followups.create", "assistant.use"],
        "nurse": ["dashboard.view", "patients.view", "appointments.view", "appointments.check_in", "encounters.view", "assistant.use"],
        "receptionist": ["dashboard.view", "patients.view", "patients.create", "patients.edit", "patients.view_details", "appointments.view", "appointments.create", "appointments.edit", "appointments.cancel", "appointments.reschedule", "appointments.check_in", "encounters.view", "followups.view", "followups.create", "followups.convert_to_appointment", "billing.view", "billing.create_invoice", "billing.collect_payment", "assistant.use"],
        "billing_staff": ["dashboard.view", "patients.view", "billing.view", "billing.create_invoice", "billing.edit_invoice", "billing.collect_payment", "reports.view", "assistant.use"],
        "lab_staff": ["dashboard.view", "patients.view", "appointments.view", "assistant.use"],
        "support_staff": ["dashboard.view", "patients.view", "appointments.view", "followups.view", "assistant.use"],
        "patient": ["dashboard.view", "appointments.view", "prescriptions.view", "billing.view", "patient_portal.view_profile", "patient_portal.view_appointments", "patient_portal.view_followups", "patient_portal.view_prescriptions", "patient_portal.view_encounter_summaries", "patient_portal.view_invoices", "assistant.use"],
    }
    # Keep the manual QA environment aligned with the application's canonical
    # RBAC catalog. The former abbreviated admin list omitted create/edit
    # permissions and made a cleanly seeded clinic look partially read-only.
    role_defaults.update({
        slug: list(perms) if perms != "*" else ["*"]
        for slug, perms in DEFAULT_ROLE_PERMISSIONS.items()
    })

    for slug, perms in role_defaults.items():
        role_ids[slug] = ensure_role(
            db,
            slug=slug,
            name=slug.replace("_", " ").title(),
            permissions=perms,
            is_system_role=(slug != "support_staff"),
        )

    account_specs = [
        ("superadmin1@medigenie.in", "Super Admin 1", "super_admin", None),
        ("superadmin2@medigenie.in", "Super Admin 2", "super_admin", None),
        ("clinicadmin1@medigenie.in", "Clinic Admin 1", "clinic_admin", clinics["A"]["clinic_id"]),
        ("clinicadmin2@medigenie.in", "Clinic Admin 2", "clinic_admin", clinics["B"]["clinic_id"]),
        ("doctor1@medigenie.in", "Doctor 1", "doctor", clinics["A"]["clinic_id"]),
        ("doctor2@medigenie.in", "Doctor 2", "doctor", clinics["B"]["clinic_id"]),
        ("nurse1@medigenie.in", "Nurse 1", "nurse", clinics["A"]["clinic_id"]),
        ("nurse2@medigenie.in", "Nurse 2", "nurse", clinics["B"]["clinic_id"]),
        ("receptionist1@medigenie.in", "Receptionist 1", "receptionist", clinics["A"]["clinic_id"]),
        ("receptionist2@medigenie.in", "Receptionist 2", "receptionist", clinics["B"]["clinic_id"]),
        ("billing1@medigenie.in", "Billing Staff 1", "billing_staff", clinics["A"]["clinic_id"]),
        ("billing2@medigenie.in", "Billing Staff 2", "billing_staff", clinics["B"]["clinic_id"]),
        ("lab1@medigenie.in", "Lab Staff 1", "lab_staff", clinics["A"]["clinic_id"]),
        ("lab2@medigenie.in", "Lab Staff 2", "lab_staff", clinics["B"]["clinic_id"]),
        ("support1@medigenie.in", "Support Staff 1", "support_staff", clinics["A"]["clinic_id"]),
        ("support2@medigenie.in", "Support Staff 2", "support_staff", clinics["B"]["clinic_id"]),
        ("patient1@medigenie.in", "Patient 1", "patient", None),
        ("patient2@medigenie.in", "Patient 2", "patient", None),
    ]

    user_ids: dict[str, str] = {}
    password_hash = hash_password(PASSWORD)

    for email, name, role, clinic_id in account_specs:
        user_id = gen_id("user")
        user_ids[email] = user_id
        db.users.insert_one(
            {
                "user_id": user_id,
                "name": name,
                "email": email,
                "phone": "+919000000000",
                "role": role,
                "clinic_id": clinic_id,
                "status": "active",
                "password_hash": password_hash,
                "must_change_password": False,
                "created_at": utcnow(),
            }
        )
        db.user_roles.insert_one(
            {
                "user_role_id": gen_id("ur"),
                "user_id": user_id,
                "role_id": role_ids[role],
                "clinic_id": clinic_id,
                "assigned_by": "system",
                "created_at": utcnow(),
            }
        )

    # Doctors: 2 per clinic (one login-backed + one non-login profile)
    doctor_profiles = []
    doc_a1 = gen_id("doc")
    doc_b1 = gen_id("doc")
    doc_a2 = gen_id("doc")
    doc_b2 = gen_id("doc")

    doctor_profiles.extend(
        [
            {
                "doctor_id": doc_a1,
                "user_id": user_ids["doctor1@medigenie.in"],
                "clinic_id": clinics["A"]["clinic_id"],
                "name": "Dr. Asha Rao",
                "email": "doctor1@medigenie.in",
                "phone": "+919100000001",
                "specialization": "General Physician",
                "qualification": "MBBS, MD",
                "consultation_fee": 700,
                "default_consultation_duration": 30,
                "services": [],
                "status": "active",
                "created_at": utcnow(),
                "updated_at": utcnow(),
            },
            {
                "doctor_id": doc_a2,
                "user_id": None,
                "clinic_id": clinics["A"]["clinic_id"],
                "name": "Dr. Neha Kapoor",
                "email": "demo-doctor-a2@medigenie.local",
                "phone": "+919100000002",
                "specialization": "Internal Medicine",
                "qualification": "MBBS, DNB",
                "consultation_fee": 650,
                "default_consultation_duration": 25,
                "services": [],
                "status": "active",
                "created_at": utcnow(),
                "updated_at": utcnow(),
            },
            {
                "doctor_id": doc_b1,
                "user_id": user_ids["doctor2@medigenie.in"],
                "clinic_id": clinics["B"]["clinic_id"],
                "name": "Dr. Vikram Sen",
                "email": "doctor2@medigenie.in",
                "phone": "+919200000001",
                "specialization": "Family Medicine",
                "qualification": "MBBS",
                "consultation_fee": 500,
                "default_consultation_duration": 30,
                "services": [],
                "status": "active",
                "created_at": utcnow(),
                "updated_at": utcnow(),
            },
            {
                "doctor_id": doc_b2,
                "user_id": None,
                "clinic_id": clinics["B"]["clinic_id"],
                "name": "Dr. Isha Menon",
                "email": "demo-doctor-b2@medigenie.local",
                "phone": "+919200000002",
                "specialization": "General Medicine",
                "qualification": "MBBS",
                "consultation_fee": 480,
                "default_consultation_duration": 20,
                "services": [],
                "status": "active",
                "created_at": utcnow(),
                "updated_at": utcnow(),
            },
        ]
    )
    db.doctors.insert_many(doctor_profiles)

    # Services (2 per clinic)
    svc_a1, svc_a2, svc_b1, svc_b2 = gen_id("svc"), gen_id("svc"), gen_id("svc"), gen_id("svc")
    db.services.insert_many(
        [
            {
                "service_id": svc_a1,
                "clinic_id": clinics["A"]["clinic_id"],
                "name": "General Consultation",
                "description": "Primary consultation",
                "duration_minutes": 30,
                "price": 700,
                "tax_applicable": False,
                "category": "Consultation",
                "color": "#0EA5E9",
                "online_booking_enabled": True,
                "status": "active",
                "created_at": utcnow(),
                "updated_at": utcnow(),
            },
            {
                "service_id": svc_a2,
                "clinic_id": clinics["A"]["clinic_id"],
                "name": "Follow-up Consultation",
                "description": "Follow-up visit",
                "duration_minutes": 20,
                "price": 450,
                "tax_applicable": False,
                "category": "Follow-up",
                "color": "#22C55E",
                "online_booking_enabled": True,
                "status": "active",
                "created_at": utcnow(),
                "updated_at": utcnow(),
            },
            {
                "service_id": svc_b1,
                "clinic_id": clinics["B"]["clinic_id"],
                "name": "General Consultation",
                "description": "Primary consultation",
                "duration_minutes": 30,
                "price": 500,
                "tax_applicable": False,
                "category": "Consultation",
                "color": "#38BDF8",
                "online_booking_enabled": True,
                "status": "active",
                "created_at": utcnow(),
                "updated_at": utcnow(),
            },
            {
                "service_id": svc_b2,
                "clinic_id": clinics["B"]["clinic_id"],
                "name": "Review Consultation",
                "description": "Review and treatment adjustment",
                "duration_minutes": 25,
                "price": 400,
                "tax_applicable": False,
                "category": "Follow-up",
                "color": "#34D399",
                "online_booking_enabled": True,
                "status": "active",
                "created_at": utcnow(),
                "updated_at": utcnow(),
            },
        ]
    )

    # Doctor-service assignments + custom duration override.
    assignments = [
        (clinics["A"]["clinic_id"], svc_a1, doc_a1, None, None),
        (clinics["A"]["clinic_id"], svc_a2, doc_a1, None, 15),
        (clinics["A"]["clinic_id"], svc_a1, doc_a2, 650, None),
        (clinics["B"]["clinic_id"], svc_b1, doc_b1, None, None),
        (clinics["B"]["clinic_id"], svc_b2, doc_b1, None, 20),
        (clinics["B"]["clinic_id"], svc_b1, doc_b2, 450, None),
    ]
    for cid, sid, did, fee, dur in assignments:
        db.doctor_services.insert_one(
            {
                "doctor_service_id": gen_id("ds"),
                "clinic_id": cid,
                "service_id": sid,
                "doctor_id": did,
                "custom_fee": fee,
                "custom_duration_minutes": dur,
                "online_booking_enabled": True,
                "status": "active",
                "created_at": utcnow(),
                "updated_at": utcnow(),
            }
        )

    # Weekly schedules for all doctors.
    for d in [doc_a1, doc_a2, doc_b1, doc_b2]:
        cid = clinics["A"]["clinic_id"] if d in {doc_a1, doc_a2} else clinics["B"]["clinic_id"]
        for day in range(7):
            db.doctor_schedules.insert_one(
                {
                    "schedule_id": gen_id("sch"),
                    "doctor_id": d,
                    "clinic_id": cid,
                    "day_of_week": day,
                    "is_working_day": day != 6,
                    "start_time": "09:00",
                    "end_time": "17:00",
                    "break_start_time": "13:00",
                    "break_end_time": "14:00",
                    "buffer_minutes": 5,
                    "max_appointments_per_day": 20,
                    "created_at": utcnow(),
                    "updated_at": utcnow(),
                }
            )

    tomorrow = (now + timedelta(days=1)).date().isoformat()
    block_day = now + timedelta(days=2)

    db.doctor_leaves.insert_many(
        [
            {
                "leave_id": gen_id("leave"),
                "doctor_id": doc_a1,
                "clinic_id": clinics["A"]["clinic_id"],
                "leave_date": tomorrow,
                "is_full_day": True,
                "start_time": None,
                "end_time": None,
                "leave_type": "personal",
                "reason": "Seed test leave",
                "status": "active",
                "created_by": "system",
                "created_at": utcnow(),
                "updated_at": utcnow(),
            },
            {
                "leave_id": gen_id("leave"),
                "doctor_id": doc_b1,
                "clinic_id": clinics["B"]["clinic_id"],
                "leave_date": tomorrow,
                "is_full_day": False,
                "start_time": "15:00",
                "end_time": "17:00",
                "leave_type": "training",
                "reason": "Seed half-day leave",
                "status": "active",
                "created_by": "system",
                "created_at": utcnow(),
                "updated_at": utcnow(),
            },
        ]
    )

    db.doctor_blocked_slots.insert_many(
        [
            {
                "block_id": gen_id("blk"),
                "doctor_id": doc_a2,
                "clinic_id": clinics["A"]["clinic_id"],
                "start_datetime": block_day.replace(hour=11, minute=0, second=0, microsecond=0).isoformat(),
                "end_datetime": block_day.replace(hour=12, minute=0, second=0, microsecond=0).isoformat(),
                "reason": "Seed blocked slot",
                "created_by": "system",
                "created_at": utcnow(),
                "updated_at": utcnow(),
            },
            {
                "block_id": gen_id("blk"),
                "doctor_id": doc_b2,
                "clinic_id": clinics["B"]["clinic_id"],
                "start_datetime": block_day.replace(hour=10, minute=30, second=0, microsecond=0).isoformat(),
                "end_datetime": block_day.replace(hour=11, minute=15, second=0, microsecond=0).isoformat(),
                "reason": "Seed blocked slot",
                "created_by": "system",
                "created_at": utcnow(),
                "updated_at": utcnow(),
            },
        ]
    )

    # Patients (2 per clinic; one linked login per clinic)
    pat_a1 = gen_id("pat")
    pat_a2 = gen_id("pat")
    pat_b1 = gen_id("pat")
    pat_b2 = gen_id("pat")

    db.patients.insert_many(
        [
            {
                "patient_id": pat_a1,
                "clinic_id": clinics["A"]["clinic_id"],
                "user_id": user_ids["patient1@medigenie.in"],
                "name": "Patient 1",
                "phone": "+919811111111",
                "email": "patient1@medigenie.in",
                "gender": "Male",
                "date_of_birth": "1992-05-14",
                "status": "active",
                "created_at": utcnow(),
            },
            {
                "patient_id": pat_a2,
                "clinic_id": clinics["A"]["clinic_id"],
                "user_id": None,
                "name": "Demo Patient A2",
                "phone": "+919811111112",
                "email": "demo-patient-a2@medigenie.in",
                "gender": "Female",
                "date_of_birth": "1988-11-08",
                "status": "active",
                "created_at": utcnow(),
            },
            {
                "patient_id": pat_b1,
                "clinic_id": clinics["B"]["clinic_id"],
                "user_id": user_ids["patient2@medigenie.in"],
                "name": "Patient 2",
                "phone": "+919822222221",
                "email": "patient2@medigenie.in",
                "gender": "Female",
                "date_of_birth": "1995-03-22",
                "status": "active",
                "created_at": utcnow(),
            },
            {
                "patient_id": pat_b2,
                "clinic_id": clinics["B"]["clinic_id"],
                "user_id": None,
                "name": "Demo Patient B2",
                "phone": "+919822222222",
                "email": "demo-patient-b2@medigenie.in",
                "gender": "Male",
                "date_of_birth": "1986-09-02",
                "status": "active",
                "created_at": utcnow(),
            },
        ]
    )

    # Appointments (2 per clinic)
    past = now - timedelta(days=2)
    future1 = now + timedelta(days=2)
    future2 = now + timedelta(days=3)

    appt_a1 = gen_id("appt")
    appt_a2 = gen_id("appt")
    appt_b1 = gen_id("appt")
    appt_b2 = gen_id("appt")

    db.appointments.insert_many(
        [
            {
                "appointment_id": appt_a1,
                "clinic_id": clinics["A"]["clinic_id"],
                "patient_id": pat_a1,
                "doctor_id": doc_a1,
                "service_id": svc_a1,
                "appointment_datetime": past.replace(hour=10, minute=0, second=0, microsecond=0).isoformat(),
                "duration_minutes": 30,
                "status": "Completed",
                "source": "manual",
                "created_at": utcnow(),
            },
            {
                "appointment_id": appt_a2,
                "clinic_id": clinics["A"]["clinic_id"],
                "patient_id": pat_a2,
                "doctor_id": doc_a2,
                "service_id": svc_a2,
                "appointment_datetime": future1.replace(hour=11, minute=0, second=0, microsecond=0).isoformat(),
                "duration_minutes": 20,
                "status": "Scheduled",
                "source": "followup",
                "created_at": utcnow(),
            },
            {
                "appointment_id": appt_b1,
                "clinic_id": clinics["B"]["clinic_id"],
                "patient_id": pat_b1,
                "doctor_id": doc_b1,
                "service_id": svc_b1,
                "appointment_datetime": past.replace(hour=9, minute=30, second=0, microsecond=0).isoformat(),
                "duration_minutes": 30,
                "status": "Completed",
                "source": "manual",
                "created_at": utcnow(),
            },
            {
                "appointment_id": appt_b2,
                "clinic_id": clinics["B"]["clinic_id"],
                "patient_id": pat_b2,
                "doctor_id": doc_b2,
                "service_id": svc_b2,
                "appointment_datetime": future2.replace(hour=10, minute=30, second=0, microsecond=0).isoformat(),
                "duration_minutes": 25,
                "status": "Scheduled",
                "source": "Patient Online",
                "created_at": utcnow(),
            },
        ]
    )

    # Encounters + prescriptions + treatment chains + followups.
    chain_a = gen_id("chain")
    chain_b = gen_id("chain")
    enc_a = gen_id("enc")
    enc_b = gen_id("enc")

    db.treatment_chains.insert_many(
        [
            {
                "chain_id": chain_a,
                "clinic_id": clinics["A"]["clinic_id"],
                "patient_id": pat_a1,
                "primary_doctor_id": doc_a1,
                "title": "Hypertension Monitoring",
                "main_problem": "Blood pressure follow-up",
                "status": "Active",
                "start_date": utcnow(),
            },
            {
                "chain_id": chain_b,
                "clinic_id": clinics["B"]["clinic_id"],
                "patient_id": pat_b1,
                "primary_doctor_id": doc_b1,
                "title": "General Recovery Plan",
                "main_problem": "Post-fever review",
                "status": "Active",
                "start_date": utcnow(),
            },
        ]
    )

    db.encounters.insert_many(
        [
            {
                "encounter_id": enc_a,
                "clinic_id": clinics["A"]["clinic_id"],
                "patient_id": pat_a1,
                "doctor_id": doc_a1,
                "appointment_id": appt_a1,
                "treatment_chain_id": chain_a,
                "encounter_datetime": past.replace(hour=10, minute=0, second=0, microsecond=0).isoformat(),
                "chief_complaint": "Headache",
                "diagnosis": "Mild hypertension",
                "clinical_notes": "Continue monitoring and medication",
                "internal_notes": "Internal note A",
                "status": "Completed",
                "created_at": utcnow(),
                "updated_at": utcnow(),
            },
            {
                "encounter_id": enc_b,
                "clinic_id": clinics["B"]["clinic_id"],
                "patient_id": pat_b1,
                "doctor_id": doc_b1,
                "appointment_id": appt_b1,
                "treatment_chain_id": chain_b,
                "encounter_datetime": past.replace(hour=9, minute=30, second=0, microsecond=0).isoformat(),
                "chief_complaint": "Weakness",
                "diagnosis": "Viral recovery",
                "clinical_notes": "Hydration and rest",
                "internal_notes": "Internal note B",
                "status": "Completed",
                "created_at": utcnow(),
                "updated_at": utcnow(),
            },
        ]
    )

    db.prescriptions.insert_many(
        [
            {
                "prescription_id": gen_id("rx"),
                "clinic_id": clinics["A"]["clinic_id"],
                "encounter_id": enc_a,
                "patient_id": pat_a1,
                "doctor_id": doc_a1,
                "items": [
                    {
                        "medicine_name": "Amlodipine",
                        "strength": "5mg",
                        "dosage": "1 tab",
                        "frequency": "Once daily",
                        "duration": "30 days",
                    }
                ],
                "notes": "Reduce salt",
                "created_at": utcnow(),
            },
            {
                "prescription_id": gen_id("rx"),
                "clinic_id": clinics["B"]["clinic_id"],
                "encounter_id": enc_b,
                "patient_id": pat_b1,
                "doctor_id": doc_b1,
                "items": [
                    {
                        "medicine_name": "Paracetamol",
                        "strength": "500mg",
                        "dosage": "1 tab",
                        "frequency": "SOS",
                        "duration": "5 days",
                    }
                ],
                "notes": "Hydration",
                "created_at": utcnow(),
            },
        ]
    )

    db.followups.insert_many(
        [
            {
                "followup_id": gen_id("fu"),
                "clinic_id": clinics["A"]["clinic_id"],
                "patient_id": pat_a1,
                "doctor_id": doc_a1,
                "due_date": (now + timedelta(days=5)).date().isoformat(),
                "recommended_date": (now + timedelta(days=5)).date().isoformat(),
                "reason": "Blood pressure review",
                "priority": "normal",
                "status": "pending",
                "source_encounter_id": enc_a,
                "created_at": utcnow(),
                "updated_at": utcnow(),
            },
            {
                "followup_id": gen_id("fu"),
                "clinic_id": clinics["B"]["clinic_id"],
                "patient_id": pat_b1,
                "doctor_id": doc_b1,
                "due_date": (now + timedelta(days=6)).date().isoformat(),
                "recommended_date": (now + timedelta(days=6)).date().isoformat(),
                "reason": "Recovery check",
                "priority": "normal",
                "status": "pending",
                "source_encounter_id": enc_b,
                "created_at": utcnow(),
                "updated_at": utcnow(),
            },
        ]
    )

    # Billing seed: one invoice/payment each clinic.
    inv_a = gen_id("inv")
    inv_b = gen_id("inv")
    db.invoices.insert_many(
        [
            {
                "invoice_id": inv_a,
                "invoice_number": "INV-A-0001",
                "clinic_id": clinics["A"]["clinic_id"],
                "patient_id": pat_a1,
                "appointment_id": appt_a1,
                "encounter_id": enc_a,
                "items": [{"description": "Consultation", "quantity": 1, "unit_price": 700, "tax_rate": 0, "total": 700}],
                "subtotal": 700,
                "discount": 0,
                "tax_amount": 0,
                "total": 700,
                "paid_amount": 700,
                "balance_amount": 0,
                "status": "Paid",
                "invoice_date": utcnow(),
            },
            {
                "invoice_id": inv_b,
                "invoice_number": "INV-B-0001",
                "clinic_id": clinics["B"]["clinic_id"],
                "patient_id": pat_b1,
                "appointment_id": appt_b1,
                "encounter_id": enc_b,
                "items": [{"description": "Consultation", "quantity": 1, "unit_price": 500, "tax_rate": 0, "total": 500}],
                "subtotal": 500,
                "discount": 0,
                "tax_amount": 0,
                "total": 500,
                "paid_amount": 500,
                "balance_amount": 0,
                "status": "Paid",
                "invoice_date": utcnow(),
            },
        ]
    )
    db.payments.insert_many(
        [
            {
                "payment_id": gen_id("pay"),
                "clinic_id": clinics["A"]["clinic_id"],
                "invoice_id": inv_a,
                "patient_id": pat_a1,
                "amount": 700,
                "method": "Cash",
                "status": "Success",
                "collected_by": user_ids["billing1@medigenie.in"],
                "payment_date": utcnow(),
            },
            {
                "payment_id": gen_id("pay"),
                "clinic_id": clinics["B"]["clinic_id"],
                "invoice_id": inv_b,
                "patient_id": pat_b1,
                "amount": 500,
                "method": "UPI",
                "status": "Success",
                "collected_by": user_ids["billing2@medigenie.in"],
                "payment_date": utcnow(),
            },
        ]
    )

    print("✅ Manual testing seed complete")
    print("Clinics:")
    print(f" - {clinics['A']['name']} ({clinics['A']['clinic_id']})")
    print(f" - {clinics['B']['name']} ({clinics['B']['clinic_id']})")
    print(f"Users seeded: {len(account_specs)}")


if __name__ == "__main__":
    seed()
