"""Dashboard stats for each role."""
from datetime import datetime, timezone, timedelta
from fastapi import APIRouter, Depends
from db import db
from auth import get_current_user
from permissions import require_permission, has_permission
from clinic_workspace_scope import clinic_workspace_scope
from dashboard_financials import clinic_days, dashboard_money

router = APIRouter(prefix="/api/dashboard", tags=["dashboard"])


@router.get("/clinic")
async def clinic_dashboard(user=Depends(require_permission("dashboard.view"))):
    cid = clinic_workspace_scope(user)["clinic_id"]
    clinic = await db.clinics.find_one({"clinic_id": cid}, {"_id": 0}) or {}
    local_now, start, end = clinic_days(clinic)
    today_iso = local_now.date().isoformat()
    day_start = start.isoformat()
    day_end = (end - timedelta(microseconds=1)).isoformat()
    appts_today = await db.appointments.count_documents({"clinic_id": cid, "appointment_datetime": {"$gte": day_start, "$lte": day_end}})
    patients_total = await db.patients.count_documents({"clinic_id": cid})
    doctors_active = await db.doctors.count_documents({"clinic_id": cid, "status": "active"})
    financial_access = await has_permission(user, 'billing.view')
    money = await dashboard_money(db, cid, clinic) if financial_access else {'today':0,'month':0,'pending':0,'count':0}
    today_rev, month_rev, pending = money["today"], money["month"], money["pending"]
    week_ahead = (datetime.now(timezone.utc) + timedelta(days=7)).isoformat()
    pending_statuses = {"$in": ["Pending", "pending", "contacted"]}
    followups_due_week = await db.followups.count_documents({"clinic_id": cid, "recommended_date": {"$lte": week_ahead}, "status": pending_statuses})
    now_iso = datetime.now(timezone.utc).isoformat()
    followups_due_today = await db.followups.count_documents(
        {"clinic_id": cid, "recommended_date": {"$gte": day_start, "$lte": day_end}, "status": pending_statuses})
    followups_overdue = await db.followups.count_documents(
        {"clinic_id": cid, "recommended_date": {"$lt": now_iso}, "status": pending_statuses})
    appts_online = await db.appointments.count_documents({"clinic_id": cid, "source": "online"})
    appts_manual = await db.appointments.count_documents({"clinic_id": cid, "source": {"$in": ["manual", None]}})
    appts_followup = await db.appointments.count_documents({"clinic_id": cid, "source": "followup"})
    appts_completed_today = await db.appointments.count_documents(
        {"clinic_id": cid, "status": {"$in": ["Completed", "completed"]}, "appointment_datetime": {"$gte": day_start, "$lte": day_end}})
    appts_cancelled_today = await db.appointments.count_documents(
        {"clinic_id": cid, "status": {"$in": ["Cancelled", "cancelled"]}, "appointment_datetime": {"$gte": day_start, "$lte": day_end}})
    appts_no_show_today = await db.appointments.count_documents(
        {"clinic_id": cid, "status": {"$in": ["No Show", "no_show"]}, "appointment_datetime": {"$gte": day_start, "$lte": day_end}})
    services_total = await db.services.count_documents({"clinic_id": cid, "status": {"$ne": "deleted"}})
    services_active = await db.services.count_documents({"clinic_id": cid, "status": "active"})
    encounters_active = await db.encounters.count_documents({"clinic_id": cid, "status": {"$in": ["active", "Open", "In Progress", "in_consultation"]}})
    invoices_outstanding = money["count"]
    month_start = local_now.replace(day=1, hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc).isoformat()
    patients_new_month = await db.patients.count_documents(
        {"clinic_id": cid, "created_at": {"$gte": month_start}})
    # appointments next 7 days by date
    appt_chart = []
    for i in range(7):
        local_day = local_now.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=i)
        d = local_day.date().isoformat()
        ds = local_day.astimezone(timezone.utc).isoformat()
        de = (local_day + timedelta(days=1) - timedelta(microseconds=1)).astimezone(timezone.utc).isoformat()
        n = await db.appointments.count_documents({"clinic_id": cid, "appointment_datetime": {"$gte": ds, "$lte": de}})
        appt_chart.append({"date": d, "count": n})
    result = {
        "appointments_today": appts_today,
        "appointments_completed_today": appts_completed_today,
        "appointments_cancelled_today": appts_cancelled_today,
        "appointments_no_show_today": appts_no_show_today,
        "appointments_online": appts_online,
        "appointments_manual": appts_manual,
        "appointments_followup": appts_followup,
        "today_revenue": round(today_rev, 2),
        "monthly_revenue": round(month_rev, 2),
        "pending_payments": round(pending, 2),
        "invoices_outstanding": invoices_outstanding,
        "active_doctors": doctors_active,
        "total_patients": patients_total,
        "patients_new_this_month": patients_new_month,
        "services_total": services_total,
        "services_active": services_active,
        "encounters_active": encounters_active,
        "followups_due_today": followups_due_today,
        "followups_due_week": followups_due_week,
        "followups_overdue": followups_overdue,
        "appointments_chart": appt_chart,
    }
    if not financial_access:
        for key in ('today_revenue','monthly_revenue','pending_payments','invoices_outstanding'):
            result.pop(key, None)
    return result


@router.get("/doctor")
async def doctor_dashboard(user=Depends(get_current_user)):
    if user["role"] != "doctor":
        return {}
    cid = user.get("clinic_id")
    prof = await db.doctors.find_one({"user_id": user["user_id"]}, {"_id": 0})
    if not prof:
        return {}
    today_iso = datetime.now(timezone.utc).isoformat()[:10]
    day_start = today_iso + "T00:00:00+00:00"
    day_end = today_iso + "T23:59:59+00:00"
    appts_today = await db.appointments.count_documents({"clinic_id": cid, "doctor_id": prof["doctor_id"], "appointment_datetime": {"$gte": day_start, "$lte": day_end}})
    open_encounters = await db.encounters.count_documents({"clinic_id": cid, "doctor_id": prof["doctor_id"], "status": "In Progress"})
    followups = await db.followups.count_documents({"clinic_id": cid, "doctor_id": prof["doctor_id"], "status": {"$in": ["Pending", "pending", "contacted"]}})
    week_ago = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat()
    completed_week = await db.encounters.count_documents({"clinic_id": cid, "doctor_id": prof["doctor_id"], "status": "Completed", "encounter_datetime": {"$gte": week_ago}})
    return {
        "appointments_today": appts_today,
        "open_encounters": open_encounters,
        "followups_pending": followups,
        "completed_week": completed_week,
        "doctor_profile": prof,
    }


@router.get("/reception")
async def reception_dashboard(user=Depends(get_current_user)):
    cid = user.get("clinic_id")
    today_iso = datetime.now(timezone.utc).isoformat()[:10]
    day_start = today_iso + "T00:00:00+00:00"
    day_end = today_iso + "T23:59:59+00:00"
    appts_today = await db.appointments.count_documents({"clinic_id": cid, "appointment_datetime": {"$gte": day_start, "$lte": day_end}})
    waiting = await db.appointments.count_documents({"clinic_id": cid, "status": "Checked In"})
    in_consult = await db.appointments.count_documents({"clinic_id": cid, "status": "In Consultation"})
    pending_inv = await db.invoices.count_documents({"clinic_id": cid, "status": {"$in": ["Pending", "Partial"]}})
    return {
        "appointments_today": appts_today,
        "waiting": waiting,
        "in_consultation": in_consult,
        "pending_invoices": pending_inv,
    }


@router.get("/patient")
async def patient_dashboard(user=Depends(get_current_user)):
    if user["role"] != "patient":
        return {}
    p = await db.patients.find_one({"user_id": user["user_id"]}, {"_id": 0})
    if not p:
        return {"upcoming_appointments": 0, "prescriptions": 0, "pending_invoices": 0, "patient_profile": None}
    now = datetime.now(timezone.utc).isoformat()
    upcoming = await db.appointments.count_documents({"patient_id": p["patient_id"], "appointment_datetime": {"$gte": now}, "status": {"$nin": ["Cancelled", "No Show"]}})
    rx = await db.prescriptions.count_documents({"patient_id": p["patient_id"]})
    pending_inv = await db.invoices.count_documents({"patient_id": p["patient_id"], "status": {"$in": ["Pending", "Partial"]}})
    followups = await db.followups.count_documents({"patient_id": p["patient_id"], "status": {"$in": ["Pending", "pending", "contacted"]}})
    return {
        "upcoming_appointments": upcoming,
        "prescriptions": rx,
        "pending_invoices": pending_inv,
        "followups_pending": followups,
        "patient_profile": p,
    }
