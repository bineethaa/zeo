"""Role-aware rule-based MediGenie mascot assistant."""
import re
from datetime import datetime, timezone, timedelta
from fastapi import APIRouter, Depends
from pydantic import BaseModel
from db import db
from auth import get_current_user
from services import compute_setup_checklist

router = APIRouter(prefix="/api/assistant", tags=["assistant"])


SUGGESTED_PROMPTS = {
    "super_admin": [
        "What is my total SaaS revenue this month?",
        "How many clinics are active?",
        "Show top performing clinics",
        "How many appointments happened across all clinics today?",
    ],
    "clinic_admin": [
        "How is my clinic setup going?",
        "What is my clinic's total sales today?",
        "Show revenue by doctor this month",
        "How many appointments are scheduled today?",
        "Which patients have pending payments?",
        "What are the most booked services?",
    ],
    "doctor": [
        "Show my appointments today",
        "Which patients need follow-up?",
        "Summarize my open encounters",
        "Show my completed consultations this week",
    ],
    "receptionist": [
        "Who is waiting now?",
        "Show pending payments",
        "Show today's appointments",
        "Show follow-ups due this week",
    ],
    "patient": [
        "Show my upcoming appointment",
        "Show my latest prescription",
        "Do I have any pending invoice?",
        "Show my follow-up plan",
    ],
}


class AssistantQuery(BaseModel):
    message: str


@router.get("/suggestions")
async def suggestions(user=Depends(get_current_user)):
    role = user.get("role", "patient")
    suggestions_list = list(SUGGESTED_PROMPTS.get(role, []))
    checklist = None
    badge = None

    # For clinic admins (and super-admins impersonating), surface setup-aware prompts
    if role == "clinic_admin" or (role == "super_admin" and user.get("_impersonated_by")):
        cid = user.get("clinic_id")
        if cid:
            checklist = await compute_setup_checklist(cid)
            if checklist["percent"] < 100:
                # Find next undone step
                next_step = next((s for s in checklist["steps"] if not s["done"]), None)
                # Prepend setup-related prompts
                setup_prompts = ["What's next in my setup?"]
                if next_step:
                    title_lower = next_step["title"].lower()
                    # Convert "Complete your clinic profile" -> "Complete my clinic profile"
                    setup_prompts.append("Help me " + title_lower.replace("your ", "my "))
                suggestions_list = setup_prompts + suggestions_list
                badge = {"label": f"{checklist['completed']}/{checklist['total']}", "kind": "setup"}

    return {
        "role": role,
        "greeting": await _greeting(user, checklist=checklist),
        "suggestions": suggestions_list,
        "badge": badge,
        "disclaimer": "MediGenie is a friendly assistant and not a substitute for professional medical advice. Please consult a qualified doctor for clinical decisions.",
    }


async def _greeting(user: dict, checklist: dict | None = None) -> str:
    name = user.get("name", "there").split()[0]
    role = user.get("role")
    if role == "super_admin" and not user.get("_impersonated_by"):
        return f"Hi {name}! ✨ I'm MediGenie. Ask me about platform revenue, clinics, or appointments."
    if role == "clinic_admin" or (role == "super_admin" and user.get("_impersonated_by")):
        if checklist and checklist["percent"] < 100:
            next_step = next((s for s in checklist["steps"] if not s["done"]), None)
            tip = f" Your setup is {checklist['completed']} of {checklist['total']} — next up: **{next_step['title']}**." if next_step else ""
            return f"Welcome back, {name}!{tip} Ask me about setup, revenue, doctors, patients, or appointments."
        if checklist and checklist["percent"] >= 100:
            return f"Welcome back, {name}! 🎉 Your clinic is fully set up. Ask me about revenue, doctors, patients, or appointments."
        return f"Welcome back, {name}! Ask me about revenue, doctors, patients, or appointments."
    if role == "doctor":
        return f"Hello Dr. {name} — I'm here to help with your schedule, encounters, and follow-ups."
    if role == "receptionist":
        return f"Hi {name}! I can help you with the queue, check-ins, and payments today."
    return f"Hi {name}! I'm MediGenie, your healthcare buddy. Ask about appointments, prescriptions, or invoices."


@router.post("/ask")
async def ask(payload: AssistantQuery, user=Depends(get_current_user)):
    msg = payload.message.lower()
    role = user.get("role")
    cid = user.get("clinic_id")
    today_iso = datetime.now(timezone.utc).isoformat()[:10]

    # ---- Super Admin ----
    if role == "super_admin" and not user.get("_impersonated_by"):
        if "revenue" in msg or "sales" in msg or "earning" in msg:
            saas = 0.0
            plans = {p["plan_id"]: p async for p in db.plans.find({}, {"_id": 0})}
            async for c in db.clinics.find({"status": "active"}, {"_id": 0}):
                p = plans.get(c.get("plan_id"))
                if p:
                    saas += float(p.get("price", 0))
            return _reply(f"Your estimated **SaaS monthly revenue** from active clinic subscriptions is **₹{saas:,.2f}**. This includes all active clinic plans.")
        if "clinic" in msg and ("active" in msg or "how many" in msg):
            n = await db.clinics.count_documents({"status": "active"})
            tot = await db.clinics.count_documents({})
            return _reply(f"There are **{n} active clinics** out of {tot} total on the platform.")
        if "appointment" in msg and ("today" in msg or "all" in msg):
            day_start = today_iso + "T00:00:00+00:00"
            day_end = today_iso + "T23:59:59+00:00"
            n = await db.appointments.count_documents({"appointment_datetime": {"$gte": day_start, "$lte": day_end}})
            return _reply(f"Across all clinics today, **{n} appointments** are scheduled.")
        if "top" in msg and "clinic" in msg:
            agg = db.invoices.aggregate([
                {"$group": {"_id": "$clinic_id", "total": {"$sum": "$paid_amount"}}},
                {"$sort": {"total": -1}},
                {"$limit": 5},
            ])
            lines = []
            async for row in agg:
                c = await db.clinics.find_one({"clinic_id": row["_id"]}, {"_id": 0})
                if c:
                    lines.append(f"• **{c['name']}** — ₹{row['total']:,.2f}")
            if lines:
                return _reply("Here are your **top performing clinics by payment volume**:\n" + "\n".join(lines))
            return _reply("No payment data yet across clinics.")

    # ---- Clinic Admin (or impersonating) ----
    if role == "clinic_admin" or (role == "super_admin" and user.get("_impersonated_by")):
        # Setup / onboarding checklist intent
        if any(k in msg for k in ("setup", "onboard", "checklist", "ready", "what's next", "whats next", "next step", "get started", "started")):
            checklist = await compute_setup_checklist(cid)
            if not checklist["steps"]:
                return _reply("I couldn't find your clinic to look up the setup progress.")
            if checklist["percent"] >= 100:
                return _reply(
                    f"🎉 Your clinic is **fully set up** ({checklist['completed']}/{checklist['total']})! "
                    "Your booking page is live and you're ready to accept patients."
                )
            done_items = [s for s in checklist["steps"] if s["done"]]
            todo_items = [s for s in checklist["steps"] if not s["done"]]
            next_step = todo_items[0]
            lines = [
                f"You're **{checklist['completed']} of {checklist['total']}** through your setup ({checklist['percent']}%).",
                "",
                f"**Up next:** {next_step['title']} — _{next_step['description']}_",
            ]
            if len(todo_items) > 1:
                lines.append("")
                lines.append("**Still to do:**")
                for s in todo_items[1:]:
                    lines.append(f"• {s['title']}")
            if done_items:
                lines.append("")
                lines.append(f"_Already done: {', '.join(s['title'] for s in done_items)}._")
            return _reply("\n".join(lines))

        if "revenue" in msg or "sales" in msg or "earning" in msg:
            if "today" in msg:
                agg = db.invoices.aggregate([
                    {"$match": {"clinic_id": cid}},
                    {"$match": {"$expr": {"$eq": [{"$substr": ["$invoice_date", 0, 10]}, today_iso]}}},
                    {"$group": {"_id": None, "total": {"$sum": "$paid_amount"}}},
                ])
                t = 0
                async for r in agg:
                    t = r["total"]
                return _reply(f"Your clinic's **revenue today** is **₹{t:,.2f}**.")
            if "doctor" in msg:
                rows = await _revenue_by_doctor(cid)
                if not rows:
                    return _reply("No doctor-level revenue recorded yet.")
                lines = [f"• **{r['name']}** — ₹{r['revenue']:,.2f}" for r in rows[:5]]
                return _reply("**Revenue by doctor (this month):**\n" + "\n".join(lines))
            agg = db.invoices.aggregate([
                {"$match": {"clinic_id": cid}},
                {"$group": {"_id": None, "total": {"$sum": "$paid_amount"}}},
            ])
            t = 0
            async for r in agg:
                t = r["total"]
            return _reply(f"Your clinic's **total revenue** is **₹{t:,.2f}**.")
        if "appointment" in msg and "today" in msg:
            day_start = today_iso + "T00:00:00+00:00"
            day_end = today_iso + "T23:59:59+00:00"
            n = await db.appointments.count_documents({"clinic_id": cid, "appointment_datetime": {"$gte": day_start, "$lte": day_end}})
            return _reply(f"Today you have **{n} appointments** scheduled.")
        if "pending" in msg or "outstanding" in msg or "unpaid" in msg:
            agg = db.invoices.aggregate([
                {"$match": {"clinic_id": cid, "status": {"$in": ["Pending", "Partial"]}}},
                {"$group": {"_id": None, "total": {"$sum": "$balance_amount"}, "count": {"$sum": 1}}},
            ])
            t, c = 0, 0
            async for r in agg:
                t = r["total"]
                c = r["count"]
            return _reply(f"You have **{c} invoices** with **₹{t:,.2f} pending**.")
        if "most booked" in msg or "popular" in msg or "service" in msg:
            agg = db.appointments.aggregate([
                {"$match": {"clinic_id": cid}},
                {"$group": {"_id": "$service_id", "count": {"$sum": 1}}},
                {"$sort": {"count": -1}},
                {"$limit": 5},
            ])
            lines = []
            async for row in agg:
                s = await db.services.find_one({"service_id": row["_id"]}, {"_id": 0})
                if s:
                    lines.append(f"• **{s['name']}** — {row['count']} bookings")
            if lines:
                return _reply("**Most booked services:**\n" + "\n".join(lines))

    # ---- Doctor ----
    if role == "doctor":
        prof = await db.doctors.find_one({"user_id": user["user_id"]}, {"_id": 0})
        if not prof:
            return _reply("I couldn't find your doctor profile. Please contact your clinic admin.")
        if "today" in msg and "appointment" in msg:
            day_start = today_iso + "T00:00:00+00:00"
            day_end = today_iso + "T23:59:59+00:00"
            n = await db.appointments.count_documents({"clinic_id": cid, "doctor_id": prof["doctor_id"], "appointment_datetime": {"$gte": day_start, "$lte": day_end}})
            return _reply(f"You have **{n} appointments today**.")
        if "follow" in msg:
            n = await db.followups.count_documents({"clinic_id": cid, "doctor_id": prof["doctor_id"], "status": "Pending"})
            return _reply(f"You have **{n} pending follow-ups**.")
        if "encounter" in msg or "open" in msg:
            n = await db.encounters.count_documents({"clinic_id": cid, "doctor_id": prof["doctor_id"], "status": "In Progress"})
            return _reply(f"You have **{n} open encounters** in progress.")
        if "completed" in msg or "this week" in msg:
            week_ago = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat()
            n = await db.encounters.count_documents({"clinic_id": cid, "doctor_id": prof["doctor_id"], "status": "Completed", "encounter_datetime": {"$gte": week_ago}})
            return _reply(f"You completed **{n} consultations** in the last 7 days.")

    # ---- Receptionist ----
    if role == "receptionist":
        if "waiting" in msg or "queue" in msg or "now" in msg:
            n = await db.appointments.count_documents({"clinic_id": cid, "status": "Checked In"})
            return _reply(f"There are **{n} patients waiting** (checked in).")
        if "pending" in msg or "payment" in msg:
            n = await db.invoices.count_documents({"clinic_id": cid, "status": {"$in": ["Pending", "Partial"]}})
            return _reply(f"There are **{n} invoices** with pending payment.")
        if "appointment" in msg and "today" in msg:
            day_start = today_iso + "T00:00:00+00:00"
            day_end = today_iso + "T23:59:59+00:00"
            n = await db.appointments.count_documents({"clinic_id": cid, "appointment_datetime": {"$gte": day_start, "$lte": day_end}})
            return _reply(f"Today's queue has **{n} appointments** scheduled.")
        if "follow" in msg:
            week_ahead = (datetime.now(timezone.utc) + timedelta(days=7)).isoformat()
            n = await db.followups.count_documents({"clinic_id": cid, "recommended_date": {"$lte": week_ahead}, "status": "Pending"})
            return _reply(f"There are **{n} follow-ups** due this week.")

    # ---- Patient ----
    if role == "patient":
        p = await db.patients.find_one({"user_id": user["user_id"]}, {"_id": 0})
        if not p:
            return _reply("You don't have a patient profile yet. Book your first appointment through any clinic page!")
        if "upcoming" in msg or "next" in msg or "appointment" in msg:
            now = datetime.now(timezone.utc).isoformat()
            a = await db.appointments.find_one(
                {"patient_id": p["patient_id"], "appointment_datetime": {"$gte": now}, "status": {"$nin": ["Cancelled", "No Show"]}},
                {"_id": 0},
                sort=[("appointment_datetime", 1)],
            )
            if not a:
                return _reply("You don't have any upcoming appointments. Want me to help you book one?")
            d = await db.doctors.find_one({"doctor_id": a["doctor_id"]}, {"_id": 0})
            dn = d["name"] if d else "Doctor"
            return _reply(f"Your next appointment is on **{a['appointment_datetime']}** with **{dn}**. Status: _{a['status']}_.")
        if "prescription" in msg:
            rx = await db.prescriptions.find_one({"patient_id": p["patient_id"]}, {"_id": 0}, sort=[("created_at", -1)])
            if not rx:
                return _reply("No prescriptions on file yet.")
            items = "\n".join([f"• {it.get('medicine_name')} {it.get('strength','')} — {it.get('dosage','')} {it.get('frequency','')} for {it.get('duration','')}" for it in rx.get("items", [])])
            return _reply(f"**Your latest prescription:**\n{items}\n\n_Always follow your doctor's instructions._")
        if "invoice" in msg or "pending" in msg or "payment" in msg:
            n = await db.invoices.count_documents({"patient_id": p["patient_id"], "status": {"$in": ["Pending", "Partial"]}})
            agg = db.invoices.aggregate([
                {"$match": {"patient_id": p["patient_id"], "status": {"$in": ["Pending", "Partial"]}}},
                {"$group": {"_id": None, "total": {"$sum": "$balance_amount"}}},
            ])
            t = 0
            async for r in agg:
                t = r["total"]
            return _reply(f"You have **{n} pending invoice(s)** totalling **₹{t:,.2f}**.")
        if "follow" in msg:
            n = await db.followups.count_documents({"patient_id": p["patient_id"], "status": "Pending"})
            return _reply(f"You have **{n} follow-up(s)** scheduled by your doctor.")

    return _reply("I didn't quite understand that. Try one of the suggested questions, or ask about appointments, revenue, patients, or follow-ups.")


def _reply(text: str) -> dict:
    return {
        "reply": text,
        "disclaimer": "MediGenie answers are based on your role and clinic data. Not medical advice.",
    }


async def _revenue_by_doctor(clinic_id: str) -> list:
    out = []
    async for r in db.invoices.aggregate([
        {"$match": {"clinic_id": clinic_id, "encounter_id": {"$ne": None}}},
        {"$lookup": {"from": "encounters", "localField": "encounter_id", "foreignField": "encounter_id", "as": "enc"}},
        {"$unwind": "$enc"},
        {"$group": {"_id": "$enc.doctor_id", "total": {"$sum": "$paid_amount"}}},
        {"$sort": {"total": -1}},
    ]):
        d = await db.doctors.find_one({"doctor_id": r["_id"]}, {"_id": 0})
        if d:
            out.append({"doctor_id": d["doctor_id"], "name": d["name"], "revenue": round(r["total"], 2)})
    return out
