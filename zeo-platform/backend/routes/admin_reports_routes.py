"""Super Admin reporting + dashboard analytics + renewals.

Endpoints:
  GET /api/admin/dashboard-stats           — top-level metric cards
  GET /api/admin/renewals                  — upcoming/overdue renewals + trial endings
  GET /api/admin/charts/clinics-growth     — new clinics per month
  GET /api/admin/charts/revenue-trend      — MRR + paid invoice revenue by month
  GET /api/admin/charts/plan-distribution  — clinics by plan
  GET /api/admin/charts/status-distribution — clinics by subscription status
  GET /api/admin/charts/appointment-volume — appointments per month
  GET /api/admin/charts/ai-usage           — LLM token usage per month
  GET /api/admin/reports/saas-revenue
  GET /api/admin/reports/clinic-summary
  GET /api/admin/reports/user-summary
  GET /api/admin/reports/usage
  GET /api/admin/reports/ai-usage
  GET /api/admin/reports/renewals
"""
from datetime import datetime, timezone, timedelta
from fastapi import APIRouter, Depends, Query, HTTPException
from typing import Optional
from db import db
from auth import require_role
from billing_engine import trial_remaining_days

router = APIRouter(prefix="/api/admin", tags=["super-admin-reports"])


# -------------------- helpers --------------------
def _now():
    return datetime.now(timezone.utc)


def _month_start(dt: datetime) -> datetime:
    return dt.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def _parse_iso(value):
    if not value:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except Exception:
        return None


def _range_from(period: Optional[str], start: Optional[str], end: Optional[str]):
    now = _now()
    if start and end:
        return _parse_iso(start), _parse_iso(end)
    period = (period or "30d").lower()
    if period == "today":
        return now.replace(hour=0, minute=0, second=0, microsecond=0), now
    if period in ("7d", "last7", "week"):
        return now - timedelta(days=7), now
    if period in ("30d", "last30", "month"):
        return now - timedelta(days=30), now
    if period == "this_month":
        return _month_start(now), now
    if period == "last_month":
        ms = _month_start(now)
        last_end = ms - timedelta(seconds=1)
        last_start = _month_start(last_end)
        return last_start, last_end
    if period in ("this_year", "year"):
        return now.replace(month=1, day=1, hour=0, minute=0, second=0, microsecond=0), now
    return now - timedelta(days=30), now

def _dashboard_period(period: str):
    now=_now(); period=period.lower()
    days={"7d":7,"30d":30,"90d":90}.get(period)
    if days: return now-timedelta(days=days),now,"day"
    if period=="12m": return now-timedelta(days=365),now,"month"
    raise HTTPException(422,"period must be 7d, 30d, 90d, or 12m")

def _buckets(start:datetime,end:datetime,grain:str):
    out=[]; cursor=start.replace(hour=0,minute=0,second=0,microsecond=0)
    if grain=="month": cursor=cursor.replace(day=1)
    while cursor<end:
        if grain=="day": nxt=cursor+timedelta(days=1); label=cursor.strftime("%d %b")
        else:
            nxt=(cursor.replace(day=28)+timedelta(days=4)).replace(day=1); label=cursor.strftime("%b %y")
        out.append((cursor,min(nxt,end),label)); cursor=nxt
    return out

async def _metric_value(metric:str,start:datetime,end:datetime):
    flt={"created_at":{"$gte":start.isoformat(),"$lt":end.isoformat()}}
    if metric=="platform_revenue":
        total=0
        async for row in db.platform_billing_payments.aggregate([{"$match":{"recorded_at":flt["created_at"]}},{"$group":{"_id":None,"value":{"$sum":"$amount_minor"}}}]): total=row.get("value",0) or 0
        async for row in db.platform_billing_refunds.aggregate([{"$match":{"status":"recorded","recorded_at":flt["created_at"]}},{"$group":{"_id":None,"value":{"$sum":"$amount_minor"}}}]): total-=row.get("value",0) or 0
        async for row in db.platform_billing_subscriptions.aggregate([{"$match":{"initial_payment.status":"approved","initial_payment.approved_at":flt["created_at"]}},{"$group":{"_id":None,"value":{"$sum":"$initial_payment.amount_minor"}}}]): total+=row.get("value",0) or 0
        return total
    collection={"clinics":db.clinics,"patients":db.patients,"users":db.users,"appointments":db.appointments}.get(metric)
    if collection is not None:
        if metric in {"clinics","patients","users"}: flt["status"]={"$ne":"deleted"}
        return await collection.count_documents(flt)
    if metric=="receptionists":
        legacy=await db.users.distinct("user_id",{**flt,"role":"receptionist","status":{"$ne":"deleted"}})
        role_ids=await db.roles.distinct("role_id",{"slug":"receptionist"})
        memberships=await db.user_clinic_memberships.distinct("user_id",{"status":"active","created_at":flt["created_at"],"$or":[{"legacy_role_slug":"receptionist"},{"role_ids":{"$in":role_ids}}]})
        return len(set(legacy)|set(memberships))
    if metric=="ai_usage":
        total=0
        async for row in db.ai_usage_logs.aggregate([{"$match":flt},{"$group":{"_id":None,"value":{"$sum":"$tokens"}}}]): total=row.get("value",0) or 0
        return total
    raise HTTPException(422,"Unsupported dashboard metric")

@router.get("/dashboard-v2")
async def dashboard_v2(user=Depends(require_role("super_admin"))):
    now=_now(); month=_month_start(now)
    receptionist_ids=set(await db.users.distinct("user_id",{"role":"receptionist","status":{"$ne":"deleted"}}))
    role_ids=await db.roles.distinct("role_id",{"slug":"receptionist"})
    receptionist_ids.update(await db.user_clinic_memberships.distinct("user_id",{"status":"active","$or":[{"legacy_role_slug":"receptionist"},{"role_ids":{"$in":role_ids}}]}))
    platform_revenue_minor=await _metric_value("platform_revenue",month,now)
    tokens=await _metric_value("ai_usage",month,now)
    metrics={
      "platform_revenue":{"value_minor":platform_revenue_minor,"currency":"INR","definition":"Net platform receipts this UTC calendar month: allocated and approved initial payments less recorded refunds; excludes patient invoices."},
      "clinics":{"value":await db.clinics.count_documents({"status":{"$ne":"deleted"}}),"definition":"Clinic records not marked deleted."},
      "patients":{"value":await db.patients.count_documents({"status":{"$ne":"deleted"}}),"definition":"Tenant-scoped patient records not marked deleted; no PHI is returned."},
      "users":{"value":await db.users.count_documents({"status":{"$ne":"deleted"}}),"definition":"Unique user accounts not marked deleted."},
      "receptionists":{"value":len(receptionist_ids),"definition":"Unique active users with a receptionist legacy role or active clinic membership."},
      "ai_usage":{"value":tokens,"unit":"tokens","definition":"AI tokens logged during the UTC calendar month."},
      "appointments":{"value":await db.appointments.count_documents({}),"definition":"All appointment records across non-PHI platform scope."},
    }
    now_iso=now.isoformat(); in_30=(now+timedelta(days=30)).isoformat(); in_7=(now+timedelta(days=7)).isoformat()
    risk={"renewals_30d":await db.clinic_subscriptions.count_documents({"status":{"$in":["active","trial"]},"current_period_end":{"$gte":now_iso,"$lte":in_30}}),
          "overdue":await db.clinic_subscriptions.count_documents({"status":"active","current_period_end":{"$lt":now_iso}}),
          "trials_ending_7d":await db.clinic_subscriptions.count_documents({"status":"trial","trial_ends_at":{"$gte":now_iso,"$lte":in_7}}),
          "suspended_clinics":await db.clinics.count_documents({"status":"suspended"})}
    return {"metrics":metrics,"risk":risk,"as_of":now_iso,"timezone":"UTC","definitions_version":"phase7-v1"}

@router.get("/dashboard-trend")
async def dashboard_trend(metric:str=Query("platform_revenue"),period:str=Query("30d"),user=Depends(require_role("super_admin"))):
    allowed={"platform_revenue","clinics","patients","users","receptionists","ai_usage","appointments"}
    if metric not in allowed: raise HTTPException(422,"Unsupported dashboard metric")
    start,end,grain=_dashboard_period(period); duration=end-start; previous_start=start-duration
    current_buckets=_buckets(start,end,grain); previous_buckets=_buckets(previous_start,start,grain)
    rows=[]
    for index,(bucket_start,bucket_end,label) in enumerate(current_buckets):
        previous=previous_buckets[index] if index<len(previous_buckets) else None
        rows.append({"label":label,"start":bucket_start.isoformat(),"value":await _metric_value(metric,bucket_start,bucket_end),
                     "previous_value":await _metric_value(metric,previous[0],previous[1]) if previous else 0})
    current_total=sum(row["value"] for row in rows); previous_total=sum(row["previous_value"] for row in rows)
    change=None if previous_total==0 else round((current_total-previous_total)*100/previous_total,1)
    return {"metric":metric,"period":period,"grain":grain,"timezone":"UTC","unit":"minor_currency" if metric=="platform_revenue" else "tokens" if metric=="ai_usage" else "count",
            "current":{"start":start.isoformat(),"end":end.isoformat(),"total":current_total},"previous":{"start":previous_start.isoformat(),"end":start.isoformat(),"total":previous_total},"change_percent":change,"points":rows}


# -------------------- DASHBOARD STATS --------------------
@router.get("/dashboard-stats")
async def dashboard_stats(user=Depends(require_role("super_admin")),
                          period: Optional[str] = None,
                          start: Optional[str] = None,
                          end: Optional[str] = None):
    rstart, rend = _range_from(period, start, end)
    rstart_iso = rstart.isoformat()
    # ---- Clinics ----
    clinic_total = await db.clinics.count_documents({"status": {"$ne": "deleted"}})
    clinic_active = await db.clinics.count_documents({"status": "active"})
    clinic_suspended = await db.clinics.count_documents({"status": "suspended"})
    clinic_disabled = await db.clinics.count_documents({"status": "disabled"})
    clinic_deleted = await db.clinics.count_documents({"status": "deleted"})
    sub_trial = await db.clinic_subscriptions.count_documents({"status": "trial"})
    sub_active = await db.clinic_subscriptions.count_documents({"status": "active"})
    sub_cancelled = await db.clinic_subscriptions.count_documents({"status": "cancelled"})
    # ---- Users ----
    user_total = await db.users.count_documents({"status": {"$ne": "deleted"}})
    user_active = await db.users.count_documents({"status": "active"})
    user_inactive = await db.users.count_documents({"status": {"$in": ["inactive", "suspended", "disabled"]}})
    platform_user_total = await db.users.count_documents(
        {"clinic_id": None, "status": {"$ne": "deleted"}}
    )
    clinic_user_total = user_total - platform_user_total
    doctor_total = await db.users.count_documents({"role": "doctor", "status": {"$ne": "deleted"}})
    # Logged-in-recently as "active" — 30 days
    cutoff = (_now() - timedelta(days=30)).isoformat()
    active_logged_in = await db.users.count_documents(
        {"last_login_at": {"$gte": cutoff}, "status": {"$ne": "deleted"}}
    )
    # ---- Patients & appointments ----
    patient_total = await db.patients.count_documents({"status": {"$ne": "deleted"}})
    appt_total = await db.appointments.count_documents({})
    appt_range = await db.appointments.count_documents({"created_at": {"$gte": rstart_iso}})
    # ---- Revenue ----
    month_start = _month_start(_now()).isoformat()
    revenue_month = 0.0
    async for r in db.invoices.aggregate([
        {"$match": {"created_at": {"$gte": month_start}}},
        {"$group": {"_id": None, "total": {"$sum": "$paid_amount"}}},
    ]):
        revenue_month = r.get("total", 0) or 0
    revenue_total = 0.0
    async for r in db.invoices.aggregate([
        {"$group": {"_id": None, "total": {"$sum": "$paid_amount"}}},
    ]):
        revenue_total = r.get("total", 0) or 0
    # ---- MRR: sum of monthly subscription amount for non-trial active subs ----
    mrr = 0.0
    async for s in db.clinic_subscriptions.find(
        {"status": "active", "is_trial": False}, {"_id": 0, "amount": 1, "billing_cycle": 1},
    ):
        amt = s.get("amount") or 0
        # Normalize yearly to monthly
        if (s.get("billing_cycle") or "monthly").lower() in ("yearly", "annual", "year"):
            amt = amt / 12.0
        mrr += amt
    # ---- Renewals ----
    now_iso = _now().isoformat()
    in_7 = (_now() + timedelta(days=7)).isoformat()
    in_30 = (_now() + timedelta(days=30)).isoformat()
    renewals_upcoming = await db.clinic_subscriptions.count_documents(
        {"status": {"$in": ["active", "trial"]},
         "current_period_end": {"$gte": now_iso, "$lte": in_30}})
    renewals_overdue = await db.clinic_subscriptions.count_documents(
        {"status": {"$in": ["active"]},
         "current_period_end": {"$lt": now_iso}})
    trials_ending_soon = await db.clinic_subscriptions.count_documents(
        {"status": "trial", "trial_ends_at": {"$gte": now_iso, "$lte": in_7}})
    trials_expired = await db.clinic_subscriptions.count_documents(
        {"status": "trial", "trial_ends_at": {"$lt": now_iso}})
    # ---- AI usage ----
    ai_enabled_clinics = await db.clinic_subscriptions.distinct("clinic_id",
        {"status": {"$in": ["active", "trial"]}})
    # Sum tokens this month from ai_usage_logs (if collection exists)
    tokens_month = 0
    try:
        async for r in db.ai_usage_logs.aggregate([
            {"$match": {"created_at": {"$gte": month_start}}},
            {"$group": {"_id": None, "tokens": {"$sum": "$tokens"}}},
        ]):
            tokens_month = r.get("tokens", 0) or 0
    except Exception:
        pass

    return {
        "clinics": {
            "total": clinic_total, "active": clinic_active,
            "trial": sub_trial, "suspended": clinic_suspended,
            "disabled": clinic_disabled, "deleted": clinic_deleted,
            "sub_active": sub_active, "sub_cancelled": sub_cancelled,
        },
        "users": {
            "total": user_total, "active": user_active, "inactive": user_inactive,
            "platform": platform_user_total, "clinic_users": clinic_user_total,
            "doctors": doctor_total, "active_30d": active_logged_in,
        },
        "patients": {"total": patient_total},
        "appointments": {"total": appt_total, "in_range": appt_range},
        "revenue": {
            "month": round(revenue_month, 2), "total": round(revenue_total, 2),
            "mrr": round(mrr, 2),
        },
        "renewals": {
            "upcoming_30d": renewals_upcoming, "overdue": renewals_overdue,
            "trials_ending_7d": trials_ending_soon, "trials_expired": trials_expired,
        },
        "ai": {
            "enabled_clinics": len(ai_enabled_clinics),
            "tokens_month": tokens_month,
        },
        "range": {"start": rstart.isoformat(), "end": rend.isoformat(), "period": period or "30d"},
    }


# -------------------- RENEWALS --------------------
@router.get("/renewals")
async def list_renewals(user=Depends(require_role("super_admin")),
                        window: str = Query("30", description="7|15|30|overdue|trial_ending|all")):
    """Upcoming and overdue renewals + trial endings, joined with clinic + plan."""
    now = _now()
    now_iso = now.isoformat()
    rows: list = []

    if window == "trial_ending":
        in_7 = (now + timedelta(days=7)).isoformat()
        subs = await db.clinic_subscriptions.find(
            {"status": "trial", "trial_ends_at": {"$gte": now_iso, "$lte": in_7}}, {"_id": 0},
        ).to_list(500)
    elif window == "overdue":
        subs = await db.clinic_subscriptions.find(
            {"status": {"$in": ["active", "trial"]},
             "current_period_end": {"$lt": now_iso}}, {"_id": 0},
        ).to_list(500)
    elif window == "all":
        subs = await db.clinic_subscriptions.find(
            {"status": {"$in": ["active", "trial"]}}, {"_id": 0},
        ).sort("current_period_end", 1).to_list(500)
    else:
        try:
            days = int(window)
        except ValueError:
            days = 30
        in_window = (now + timedelta(days=days)).isoformat()
        subs = await db.clinic_subscriptions.find(
            {"status": {"$in": ["active", "trial"]},
             "current_period_end": {"$gte": now_iso, "$lte": in_window}}, {"_id": 0},
        ).sort("current_period_end", 1).to_list(500)

    for s in subs:
        c = await db.clinics.find_one({"clinic_id": s["clinic_id"]}, {"_id": 0})
        if not c or c.get("status") == "deleted":
            continue
        p = await db.plans.find_one({"plan_id": s["plan_id"]}, {"_id": 0})
        renewal_at = _parse_iso(s.get("current_period_end"))
        trial_at = _parse_iso(s.get("trial_ends_at"))
        days_to_renewal = (renewal_at - now).days if renewal_at else None
        days_to_trial_end = (trial_at - now).days if trial_at else None
        rows.append({
            "clinic_id": s["clinic_id"],
            "clinic_name": c.get("name"),
            "clinic_slug": c.get("slug"),
            "plan_id": s["plan_id"],
            "plan_name": (p or {}).get("name"),
            "subscription_status": s.get("status"),
            "is_trial": s.get("is_trial"),
            "trial_ends_at": s.get("trial_ends_at"),
            "trial_remaining_days": trial_remaining_days(s),
            "renewal_at": s.get("current_period_end"),
            "days_to_renewal": days_to_renewal,
            "days_to_trial_end": days_to_trial_end,
            "amount": s.get("amount"),
            "currency": s.get("currency", "INR"),
            "billing_cycle": s.get("billing_cycle", "monthly"),
            "payment_status": s.get("payment_status"),
            "last_payment_at": s.get("last_payment_at"),
        })
    rows.sort(key=lambda r: (r.get("days_to_renewal") if r.get("days_to_renewal") is not None else 99999))
    return {"rows": rows, "window": window, "count": len(rows), "as_of": now_iso}


# -------------------- CHARTS --------------------
def _last_n_months(n: int):
    """Return list of (year, month, label_iso, label) descending then reversed to chronological."""
    now = _now()
    out = []
    y, m = now.year, now.month
    for _ in range(n):
        out.append((y, m))
        m -= 1
        if m == 0:
            m = 12
            y -= 1
    return list(reversed(out))


@router.get("/charts/clinics-growth")
async def chart_clinics_growth(user=Depends(require_role("super_admin")),
                                months: int = Query(12, ge=1, le=24)):
    buckets = _last_n_months(months)
    out = []
    for y, m in buckets:
        start = datetime(y, m, 1, tzinfo=timezone.utc)
        nm_y, nm_m = (y, m + 1) if m < 12 else (y + 1, 1)
        end = datetime(nm_y, nm_m, 1, tzinfo=timezone.utc)
        new_clinics = await db.clinics.count_documents({
            "created_at": {"$gte": start.isoformat(), "$lt": end.isoformat()},
        })
        out.append({"month": f"{y}-{m:02d}", "label": start.strftime("%b %y"), "new_clinics": new_clinics})
    return out


@router.get("/charts/revenue-trend")
async def chart_revenue_trend(user=Depends(require_role("super_admin")),
                               months: int = Query(12, ge=1, le=24)):
    buckets = _last_n_months(months)
    out = []
    for y, m in buckets:
        start = datetime(y, m, 1, tzinfo=timezone.utc)
        nm_y, nm_m = (y, m + 1) if m < 12 else (y + 1, 1)
        end = datetime(nm_y, nm_m, 1, tzinfo=timezone.utc)
        revenue = 0.0
        async for r in db.invoices.aggregate([
            {"$match": {"created_at": {"$gte": start.isoformat(), "$lt": end.isoformat()}}},
            {"$group": {"_id": None, "total": {"$sum": "$paid_amount"}}},
        ]):
            revenue = r.get("total", 0) or 0
        out.append({"month": f"{y}-{m:02d}", "label": start.strftime("%b %y"),
                     "revenue": round(revenue, 2)})
    return out


@router.get("/charts/plan-distribution")
async def chart_plan_distribution(user=Depends(require_role("super_admin"))):
    out = []
    plans = await db.plans.find({"status": "active"}, {"_id": 0}).to_list(100)
    for p in plans:
        count = await db.clinic_subscriptions.count_documents(
            {"plan_id": p["plan_id"], "status": {"$in": ["active", "trial"]}})
        out.append({"plan_id": p["plan_id"], "name": p["name"], "count": count,
                     "visibility": p.get("visibility")})
    # Sort descending by count
    out.sort(key=lambda x: x["count"], reverse=True)
    return out


@router.get("/charts/status-distribution")
async def chart_status_distribution(user=Depends(require_role("super_admin"))):
    out = []
    for s in ["trial", "active", "suspended", "disabled", "cancelled", "expired"]:
        count = await db.clinic_subscriptions.count_documents({"status": s})
        out.append({"status": s, "count": count})
    return out


@router.get("/charts/appointment-volume")
async def chart_appointment_volume(user=Depends(require_role("super_admin")),
                                    months: int = Query(12, ge=1, le=24)):
    buckets = _last_n_months(months)
    out = []
    for y, m in buckets:
        start = datetime(y, m, 1, tzinfo=timezone.utc)
        nm_y, nm_m = (y, m + 1) if m < 12 else (y + 1, 1)
        end = datetime(nm_y, nm_m, 1, tzinfo=timezone.utc)
        count = await db.appointments.count_documents({
            "created_at": {"$gte": start.isoformat(), "$lt": end.isoformat()},
        })
        out.append({"month": f"{y}-{m:02d}", "label": start.strftime("%b %y"), "appointments": count})
    return out


@router.get("/charts/ai-usage")
async def chart_ai_usage(user=Depends(require_role("super_admin")),
                          months: int = Query(6, ge=1, le=24)):
    buckets = _last_n_months(months)
    out = []
    for y, m in buckets:
        start = datetime(y, m, 1, tzinfo=timezone.utc)
        nm_y, nm_m = (y, m + 1) if m < 12 else (y + 1, 1)
        end = datetime(nm_y, nm_m, 1, tzinfo=timezone.utc)
        tokens = 0
        try:
            async for r in db.ai_usage_logs.aggregate([
                {"$match": {"created_at": {"$gte": start.isoformat(), "$lt": end.isoformat()}}},
                {"$group": {"_id": None, "tokens": {"$sum": "$tokens"}}},
            ]):
                tokens = r.get("tokens", 0) or 0
        except Exception:
            tokens = 0
        out.append({"month": f"{y}-{m:02d}", "label": start.strftime("%b %y"), "tokens": tokens})
    return out


# -------------------- REPORTS (filtered tables) --------------------
@router.get("/reports/saas-revenue")
async def report_saas_revenue(user=Depends(require_role("super_admin")),
                                period: Optional[str] = None,
                                start: Optional[str] = None,
                                end: Optional[str] = None):
    rstart, rend = _range_from(period, start, end)
    # MRR + plan-wise revenue
    plans = await db.plans.find({}, {"_id": 0}).to_list(100)
    rows = []
    for p in plans:
        subs_count = await db.clinic_subscriptions.count_documents(
            {"plan_id": p["plan_id"], "status": {"$in": ["active", "trial"]}})
        mrr = 0.0
        async for s in db.clinic_subscriptions.find(
            {"plan_id": p["plan_id"], "status": "active", "is_trial": False},
            {"_id": 0, "amount": 1, "billing_cycle": 1},
        ):
            amt = s.get("amount") or 0
            if (s.get("billing_cycle") or "monthly").lower() in ("yearly", "annual", "year"):
                amt = amt / 12.0
            mrr += amt
        rows.append({
            "plan_id": p["plan_id"], "plan_name": p["name"],
            "monthly_price": p.get("monthly_price"),
            "visibility": p.get("visibility"),
            "subscriptions": subs_count, "mrr": round(mrr, 2),
        })
    rows.sort(key=lambda r: r["mrr"], reverse=True)
    total_mrr = sum(r["mrr"] for r in rows)
    return {"rows": rows, "total_mrr": round(total_mrr, 2),
             "range": {"start": rstart.isoformat(), "end": rend.isoformat()}}


@router.get("/reports/clinic-summary")
async def report_clinic_summary(user=Depends(require_role("super_admin"))):
    by_status = {}
    for s in ["trial", "active", "suspended", "disabled", "cancelled", "expired"]:
        by_status[s] = await db.clinic_subscriptions.count_documents({"status": s})
    by_plan = []
    plans = await db.plans.find({}, {"_id": 0}).to_list(100)
    for p in plans:
        c = await db.clinic_subscriptions.count_documents({"plan_id": p["plan_id"]})
        by_plan.append({"plan_id": p["plan_id"], "name": p["name"], "count": c})
    return {
        "total": await db.clinics.count_documents({"status": {"$ne": "deleted"}}),
        "deleted": await db.clinics.count_documents({"status": "deleted"}),
        "by_subscription_status": by_status,
        "by_plan": by_plan,
    }


@router.get("/reports/user-summary")
async def report_user_summary(user=Depends(require_role("super_admin"))):
    cutoff = (_now() - timedelta(days=30)).isoformat()
    by_role: dict = {}
    async for r in db.users.aggregate([
        {"$match": {"status": {"$ne": "deleted"}}},
        {"$group": {"_id": "$role", "count": {"$sum": 1}}},
    ]):
        by_role[r["_id"] or "unknown"] = r["count"]
    active_30d = await db.users.count_documents(
        {"last_login_at": {"$gte": cutoff}, "status": {"$ne": "deleted"}})
    return {
        "total": await db.users.count_documents({"status": {"$ne": "deleted"}}),
        "active": await db.users.count_documents({"status": "active"}),
        "inactive": await db.users.count_documents({"status": {"$in": ["inactive", "suspended"]}}),
        "active_30d": active_30d,
        "by_role": by_role,
    }


@router.get("/reports/usage")
async def report_usage(user=Depends(require_role("super_admin")),
                        period: Optional[str] = None,
                        start: Optional[str] = None, end: Optional[str] = None):
    rstart, rend = _range_from(period, start, end)
    range_iso = rstart.isoformat()
    appts = await db.appointments.count_documents({"created_at": {"$gte": range_iso}})
    patients = await db.patients.count_documents({"created_at": {"$gte": range_iso}})
    doctors_added = await db.users.count_documents(
        {"role": "doctor", "created_at": {"$gte": range_iso}})
    invoices = await db.invoices.count_documents({"created_at": {"$gte": range_iso}})
    return {
        "appointments": appts, "patients_added": patients,
        "doctors_added": doctors_added, "invoices": invoices,
        "range": {"start": rstart.isoformat(), "end": rend.isoformat()},
    }


@router.get("/reports/ai-usage")
async def report_ai_usage(user=Depends(require_role("super_admin"))):
    enabled = await db.clinic_subscriptions.distinct(
        "clinic_id", {"status": {"$in": ["active", "trial"]}})
    tokens_total = 0
    try:
        async for r in db.ai_usage_logs.aggregate([
            {"$group": {"_id": None, "tokens": {"$sum": "$tokens"}}},
        ]):
            tokens_total = r.get("tokens", 0) or 0
    except Exception:
        pass
    return {"enabled_clinics": len(enabled), "tokens_total": tokens_total}


@router.get("/reports/renewals")
async def report_renewals(user=Depends(require_role("super_admin"))):
    return {
        "upcoming_7d": (await list_renewals(user, window="7"))["count"],
        "upcoming_15d": (await list_renewals(user, window="15"))["count"],
        "upcoming_30d": (await list_renewals(user, window="30"))["count"],
        "overdue": (await list_renewals(user, window="overdue"))["count"],
        "trials_ending": (await list_renewals(user, window="trial_ending"))["count"],
    }
