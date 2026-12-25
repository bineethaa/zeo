"""Privacy-safe, branch-timezone-aware operational and financial reporting."""
import csv
import io
from collections import defaultdict
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse

from db import db
from permissions import has_permission, require_permission

router = APIRouter(prefix="/api/clinic/reports", tags=["clinic reports"])
MAX_DAYS = 366
MAX_ROWS = 25000


def _minor(doc, key, legacy, currency):
    if key in doc:
        return int(doc.get(key) or 0)
    digits = 0 if currency in {"BIF", "CLP", "DJF", "GNF", "ISK", "JPY", "KMF", "KRW", "PYG", "RWF", "UGX", "VND", "VUV", "XAF", "XOF", "XPF"} else 2
    return int(round(float(doc.get(legacy) or 0) * (10 ** digits)))


def _money(minor, currency):
    digits = 0 if currency in {"BIF", "CLP", "DJF", "GNF", "ISK", "JPY", "KMF", "KRW", "PYG", "RWF", "UGX", "VND", "VUV", "XAF", "XOF", "XPF"} else 2
    return round(minor / (10 ** digits), digits)


async def _context(user, branch_id, start, end):
    home = await db.clinics.find_one({"clinic_id": user["clinic_id"]}, {"_id": 0})
    if not home:
        raise HTTPException(404, "Clinic context not found")
    org_id = home.get("organization_id")
    branch_filter = {"organization_id": org_id, "status": "active"} if org_id else {"clinic_id": home["clinic_id"]}
    branches = await db.clinics.find(branch_filter, {"_id": 0, "clinic_id": 1, "name": 1, "timezone": 1, "currency": 1}).to_list(200)
    allowed = {b["clinic_id"]: b for b in branches}
    selected = branch_id or user["clinic_id"]
    if selected != "all" and selected not in allowed:
        raise HTTPException(403, "Branch is outside your organization")
    can_manage_org = await has_permission(user, "settings.view")
    if selected == "all" and not can_manage_org:
        raise HTTPException(403, "Organization-wide reports require settings.view")
    if selected not in {"all", user["clinic_id"]} and not can_manage_org:
        membership = await db.user_clinic_memberships.find_one({"user_id": user["user_id"], "clinic_id": selected, "status": "active"}, {"_id": 1})
        if not membership: raise HTTPException(403, "You are not assigned to this branch")
    chosen = list(allowed) if selected == "all" else [selected]
    anchor = allowed.get(selected) if selected != "all" else (allowed.get(user["clinic_id"]) or branches[0])
    if selected == "all" and len({b.get("timezone") or "Asia/Kolkata" for b in branches}) > 1:
        raise HTTPException(422, "All-branch reports require branches to share one reporting timezone")
    tz_name = anchor.get("timezone") or "Asia/Kolkata"
    try:
        tz = ZoneInfo(tz_name)
    except ZoneInfoNotFoundError:
        tz = ZoneInfo("UTC"); tz_name = "UTC"
    try:
        end_day = date.fromisoformat(end) if end else datetime.now(tz).date()
        start_day = date.fromisoformat(start) if start else end_day - timedelta(days=29)
    except ValueError:
        raise HTTPException(422, "Dates must use YYYY-MM-DD")
    if end_day < start_day or (end_day - start_day).days >= MAX_DAYS:
        raise HTTPException(422, f"Report range must be between 1 and {MAX_DAYS} days")
    start_utc = datetime.combine(start_day, time.min, tz).astimezone(timezone.utc).isoformat()
    end_utc = datetime.combine(end_day + timedelta(days=1), time.min, tz).astimezone(timezone.utc).isoformat()
    currencies = {str(allowed[x].get("currency") or "INR").upper() for x in chosen}
    if len(currencies) > 1:
        raise HTTPException(422, "Select branches with one currency; currencies are never combined")
    return {"organization_id": org_id, "branch_ids": chosen, "branches": allowed, "timezone": tz_name,
            "tz": tz, "start_day": start_day, "end_day": end_day, "start_utc": start_utc, "end_utc": end_utc,
            "currency": currencies.pop()}


def _day(value, tz):
    if not value: return None
    try: return datetime.fromisoformat(str(value).replace("Z", "+00:00")).astimezone(tz).date().isoformat()
    except (ValueError, TypeError): return str(value)[:10]


def _allocate(total, weighted_rows):
    """Allocate exact minor units; the final row receives the rounding remainder."""
    weights = [max(0, int(x or 0)) for x in weighted_rows]
    denominator = sum(weights)
    if not weights or denominator <= 0: return [0] * len(weights)
    allocated=[]; used=0
    for index, weight in enumerate(weights):
        value = total-used if index == len(weights)-1 else int(total*weight/denominator)
        allocated.append(value); used += value
    return allocated


def _report_lines(invoice, currency, fallback_total):
    """Return immutable invoice lines and usable minor-unit weights for legacy schemas."""
    lines=list(invoice.get("items") or [])
    weights=[]
    for line in lines:
        if line.get("total_minor") is not None:
            weight=int(line.get("total_minor") or 0)
        elif line.get("total") is not None:
            weight=_minor(line,"unused_minor","total",currency)
        elif line.get("subtotal_minor") is not None or line.get("tax_minor") is not None:
            weight=int(line.get("subtotal_minor") or 0)+int(line.get("tax_minor") or 0)
        elif line.get("subtotal") is not None or line.get("tax_amount") is not None:
            weight=_minor(line,"unused_minor","subtotal",currency)+_minor(line,"unused_tax_minor","tax_amount",currency)
        else:
            quantity=float(line.get("quantity") or 0); unit=line.get("unit_price")
            weight=_minor({"value":quantity*float(unit or 0)},"unused_minor","value",currency) if quantity and unit is not None else 0
        weights.append(max(0,weight))
    if not lines or sum(weights)<=0:
        return [{"service_id":"unallocated","category":"Uncategorized"}],[max(0,int(fallback_total or 0))]
    return lines,weights


async def _build(user, branch_id, start, end):
    ctx = await _context(user, branch_id, start, end)
    if not await has_permission(user, "reports.revenue"):
        raise HTTPException(403, "Permission denied: reports.revenue")
    ids = ctx["branch_ids"]; window = {"$gte": ctx["start_utc"], "$lt": ctx["end_utc"]}
    invoice_filter = {"clinic_id": {"$in": ids}, "invoice_date": window, "status": {"$nin": ["Cancelled", "cancelled"]}}
    payment_filter = {"clinic_id": {"$in": ids}, "payment_date": window, "status": {"$in": ["Success", "success", "Completed", "completed"]}}
    invoices = await db.invoices.find(invoice_filter, {"_id": 0}).to_list(MAX_ROWS + 1)
    payments = await db.payments.find(payment_filter, {"_id": 0}).to_list(MAX_ROWS + 1)
    appointments = await db.appointments.find({"clinic_id": {"$in": ids}, "appointment_datetime": window}, {"_id": 0}).to_list(MAX_ROWS + 1)
    patients = await db.patients.find({"clinic_id": {"$in": ids}, "created_at": window, "deleted_at": None}, {"_id": 0, "clinic_id": 1}).to_list(MAX_ROWS + 1)
    followups = await db.followups.find({"clinic_id": {"$in": ids}, "$or": [{"due_date": {"$gte": ctx["start_day"].isoformat(), "$lte": ctx["end_day"].isoformat()}}, {"recommended_date": {"$gte": ctx["start_day"].isoformat(), "$lte": ctx["end_day"].isoformat()}}]}, {"_id": 0}).to_list(MAX_ROWS + 1)
    chains = await db.treatment_chains.find({"clinic_id": {"$in": ids}, "start_date": window}, {"_id": 0}).to_list(MAX_ROWS + 1)
    if any(len(rows) > MAX_ROWS for rows in (invoices, payments, appointments, patients, followups, chains)):
        raise HTTPException(413, "Report contains too many source records; choose a shorter period")
    refunds = await db.payment_refunds.find({"clinic_id": {"$in": ids}, "refunded_at": window, "status": {"$in": ["Completed", "completed"]}}, {"_id": 0}).to_list(MAX_ROWS + 1)
    if len(refunds) > MAX_ROWS: raise HTTPException(413, "Report contains too many refunds; choose a shorter period")
    refund_payment_ids=list({r.get("payment_id") for r in refunds if r.get("payment_id")})
    referenced_payments=await db.payments.find({"clinic_id":{"$in":ids},"payment_id":{"$in":refund_payment_ids}},{"_id":0}).to_list(MAX_ROWS)
    payment_invoice_ids = list({p.get("invoice_id") for p in payments+referenced_payments if p.get("invoice_id")} | {r.get("invoice_id") for r in refunds if r.get("invoice_id")})
    older_invoices = await db.invoices.find({"clinic_id": {"$in": ids}, "invoice_id": {"$in": payment_invoice_ids}}, {"_id": 0}).to_list(MAX_ROWS)
    doctors = {d["doctor_id"]: d.get("name", "Unknown doctor") for d in await db.doctors.find({"clinic_id": {"$in": ids}}, {"_id": 0, "doctor_id": 1, "name": 1}).to_list(5000)}
    services = {s["service_id"]: s for s in await db.services.find({"clinic_id": {"$in": ids}}, {"_id": 0, "service_id": 1, "name": 1, "category": 1}).to_list(5000)}
    by_day = defaultdict(lambda: {"invoiced_minor": 0, "gross_collected_minor": 0, "refunded_minor": 0, "net_collected_minor": 0, "appointments": 0})
    dims = {x: defaultdict(lambda: {"invoiced_minor": 0, "gross_collected_minor": 0, "refunded_minor": 0, "net_collected_minor": 0}) for x in ("doctor", "service", "category", "branch", "payment_method")}
    invoiced = gross_collected = refunded = outstanding = 0
    invoice_map = {i.get("invoice_id"): i for i in older_invoices}
    for inv in invoices:
        cur = str(inv.get("currency") or "INR").upper(); amount = _minor(inv, "total_minor", "total", cur); paid = _minor(inv, "paid_minor", "paid_amount", cur); bal = _minor(inv, "balance_minor", "balance_amount", cur)
        if ctx["currency"] != "MIXED" and cur != ctx["currency"]: continue
        invoiced += amount; outstanding += bal; invoice_map[inv.get("invoice_id")] = inv
        by_day[_day(inv.get("invoice_date"), ctx["tz"])]["invoiced_minor"] += amount
        branch = inv.get("branch_id") or inv.get("clinic_id"); doctor = inv.get("doctor_id") or "unassigned"
        for typ, key in (("branch", branch), ("doctor", doctor)):
            dims[typ][key]["invoiced_minor"] += amount
        lines,weights=_report_lines(inv,cur,amount); allocations=_allocate(amount,weights)
        for line,line_amount in zip(lines,allocations):
            sid = line.get("service_id") or "other"; cat = line.get("category") or line.get("category_name") or (services.get(sid) or {}).get("category") or "Uncategorized"
            dims["service"][sid]["invoiced_minor"] += line_amount; dims["category"][cat]["invoiced_minor"] += line_amount
    refunded = sum(int(r.get("amount_minor") or 0) for r in refunds)
    for pay in payments:
        cur = str(pay.get("currency") or "INR").upper()
        if ctx["currency"] != "MIXED" and cur != ctx["currency"]: continue
        amount = _minor(pay, "amount_minor", "amount", cur); gross_collected += amount
        dayrow=by_day[_day(pay.get("payment_date"), ctx["tz"])]; dayrow["gross_collected_minor"] += amount; dayrow["net_collected_minor"] += amount
        inv = invoice_map.get(pay.get("invoice_id"), {}); branch = pay.get("branch_id") or pay.get("clinic_id"); doctor = inv.get("doctor_id") or "unassigned"; method = pay.get("method") or "unknown"
        for typ, key in (("branch", branch), ("doctor", doctor), ("payment_method", method)):
            dims[typ][key]["gross_collected_minor"] += amount; dims[typ][key]["net_collected_minor"] += amount
        lines,weights=_report_lines(inv,cur,amount)
        for line,allocated in zip(lines,_allocate(amount,weights)):
            sid = line.get("service_id") or "other"; cat = line.get("category") or line.get("category_name") or (services.get(sid) or {}).get("category") or "Uncategorized"
            for typ,key in (("service",sid),("category",cat)):
                dims[typ][key]["gross_collected_minor"] += allocated; dims[typ][key]["net_collected_minor"] += allocated
    payment_map={p.get("payment_id"):p for p in payments+referenced_payments}
    for refund in refunds:
        amount=int(refund.get("amount_minor") or 0); pay=payment_map.get(refund.get("payment_id"),{}); inv=invoice_map.get(refund.get("invoice_id") or pay.get("invoice_id"),{})
        by_day[_day(refund.get("refunded_at"),ctx["tz"])]["refunded_minor"] += amount; by_day[_day(refund.get("refunded_at"),ctx["tz"])]["net_collected_minor"] -= amount
        branch=refund.get("branch_id") or refund.get("clinic_id"); doctor=inv.get("doctor_id") or "unassigned"; method=pay.get("method") or "unknown"
        for typ,key in (("branch",branch),("doctor",doctor),("payment_method",method)):
            dims[typ][key]["refunded_minor"] += amount; dims[typ][key]["net_collected_minor"] -= amount
        lines,weights=_report_lines(inv,str(inv.get("currency") or pay.get("currency") or ctx["currency"]).upper(),amount)
        for line,allocated in zip(lines,_allocate(amount,weights)):
            sid=line.get("service_id") or "other"; cat=line.get("category") or line.get("category_name") or (services.get(sid) or {}).get("category") or "Uncategorized"
            for typ,key in (("service",sid),("category",cat)):
                dims[typ][key]["refunded_minor"] += allocated; dims[typ][key]["net_collected_minor"] -= allocated
    status_counts = defaultdict(int)
    doctor_minutes = defaultdict(int)
    for appt in appointments:
        status_counts[appt.get("status") or "Unknown"] += 1; doctor_minutes[appt.get("doctor_id") or "unassigned"] += int(appt.get("duration_minutes") or 0)
        by_day[_day(appt.get("appointment_datetime"), ctx["tz"])]["appointments"] += 1
    # Cancelled/no-show reservations are not utilized clinical time.
    doctor_minutes.clear()
    for appt in appointments:
        normalized=str(appt.get("status") or "").lower().replace("_"," ")
        if normalized not in {"cancelled","canceled","no show","rescheduled"}:
            doctor_minutes[appt.get("doctor_id") or "unassigned"] += int(appt.get("duration_minutes") or 0)
    normalized_status = defaultdict(int)
    for key,value in status_counts.items(): normalized_status[str(key).lower().replace("_", " ")] += value
    completed = normalized_status.get("completed", 0) + normalized_status.get("closed", 0); no_show = normalized_status.get("no show", 0); cancelled = normalized_status.get("cancelled", 0) + normalized_status.get("canceled", 0)
    period_days = (ctx["end_day"] - ctx["start_day"]).days + 1
    previous_end = ctx["start_day"] - timedelta(days=1); previous_start = previous_end - timedelta(days=period_days - 1)
    prev_start_utc = datetime.combine(previous_start, time.min, ctx["tz"]).astimezone(timezone.utc).isoformat()
    prev_end_utc = datetime.combine(ctx["start_day"], time.min, ctx["tz"]).astimezone(timezone.utc).isoformat()
    prev_window = {"$gte": prev_start_utc, "$lt": prev_end_utc}
    prev_invoices = await db.invoices.find({"clinic_id":{"$in":ids},"invoice_date":prev_window,"status":{"$nin":["Cancelled","cancelled"]}}, {"_id":0,"total_minor":1,"currency":1,"total":1}).to_list(MAX_ROWS + 1)
    prev_payments = await db.payments.find({"clinic_id":{"$in":ids},"payment_date":prev_window,"status":{"$in":["Success","success","Completed","completed"]}}, {"_id":0,"amount_minor":1,"currency":1,"amount":1}).to_list(MAX_ROWS + 1)
    prev_refunds = await db.payment_refunds.find({"clinic_id":{"$in":ids},"refunded_at":prev_window,"status":{"$in":["Completed","completed"]}}, {"_id":0,"amount_minor":1}).to_list(MAX_ROWS + 1)
    prev_appointments = await db.appointments.count_documents({"clinic_id":{"$in":ids},"appointment_datetime":prev_window})
    if len(prev_invoices)>MAX_ROWS or len(prev_payments)>MAX_ROWS: raise HTTPException(413,"Comparison period contains too many records")
    prev_invoiced=sum(_minor(x,"total_minor","total",str(x.get("currency") or ctx["currency"]).upper()) for x in prev_invoices)
    prev_collected=sum(_minor(x,"amount_minor","amount",str(x.get("currency") or ctx["currency"]).upper()) for x in prev_payments)-sum(int(x.get("amount_minor") or 0) for x in prev_refunds)
    current_patient_ids={a.get("patient_id") for a in appointments if a.get("patient_id")}
    prior_patient_ids=set(await db.appointments.distinct("patient_id", {"clinic_id":{"$in":ids},"patient_id":{"$in":list(current_patient_ids)},"appointment_datetime":{"$lt":ctx["start_utc"]}})) if current_patient_ids else set()
    returning_patients=len(current_patient_ids & prior_patient_ids)
    availability = await db.doctor_schedules.find({"clinic_id":{"$in":ids},"is_working_day":True},{"_id":0}).to_list(10000)
    if not availability:
        availability = await db.doctor_availability.find({"clinic_id":{"$in":ids},"is_available":True},{"_id":0}).to_list(10000)
    leaves=await db.doctor_leaves.find({"clinic_id":{"$in":ids},"leave_date":{"$gte":ctx["start_day"].isoformat(),"$lte":ctx["end_day"].isoformat()},"status":{"$ne":"cancelled"}},{"_id":0}).to_list(MAX_ROWS)
    blocked=await db.doctor_blocked_slots.find({"clinic_id":{"$in":ids},"start_datetime":{"$lt":ctx["end_utc"]},"end_datetime":{"$gt":ctx["start_utc"]}},{"_id":0}).to_list(MAX_ROWS)
    leave_map=defaultdict(list)
    for item in leaves: leave_map[(item.get("doctor_id"),item.get("clinic_id"),item.get("leave_date"))].append(item)
    block_map=defaultdict(list)
    for item in blocked:
        try:
            start_dt=datetime.fromisoformat(item["start_datetime"].replace("Z","+00:00")).astimezone(ctx["tz"]); end_dt=datetime.fromisoformat(item["end_datetime"].replace("Z","+00:00")).astimezone(ctx["tz"])
            cursor_day=start_dt.date()
            while cursor_day<=end_dt.date():
                lo=start_dt.hour*60+start_dt.minute if cursor_day==start_dt.date() else 0; hi=end_dt.hour*60+end_dt.minute if cursor_day==end_dt.date() else 1440
                block_map[(item.get("doctor_id"),item.get("clinic_id"),cursor_day.isoformat())].append((lo,hi)); cursor_day+=timedelta(days=1)
        except (ValueError,KeyError,TypeError): pass
    def minute(value):
        hour,mins=map(int,value.split(":")); return hour*60+mins
    def merged(intervals):
        result=[]
        for lo,hi in sorted((max(0,a),min(1440,b)) for a,b in intervals if b>a):
            if result and lo<=result[-1][1]: result[-1]=(result[-1][0],max(result[-1][1],hi))
            else: result.append((lo,hi))
        return result
    weekly_minutes=0
    for slot in availability:
        try:
            base=merged([(minute(p["start_time"]),minute(p["end_time"])) for p in (slot.get("periods") or [{"start_time":slot.get("start_time"),"end_time":slot.get("end_time")}])])
            break_start=slot.get("break_start_time") or slot.get("break_start"); break_end=slot.get("break_end_time") or slot.get("break_end")
            for n in range(period_days):
                day=ctx["start_day"]+timedelta(days=n)
                if day.weekday()!=int(slot.get("day_of_week",-1)): continue
                key=(slot.get("doctor_id"),slot.get("clinic_id"),day.isoformat()); unavailable=[]
                if break_start and break_end: unavailable.append((minute(break_start),minute(break_end)))
                for leave in leave_map[key]:
                    unavailable.append((0,1440) if leave.get("is_full_day") else (minute(leave["start_time"]),minute(leave["end_time"])))
                unavailable.extend(block_map[key]); unavailable=merged(unavailable)
                for lo,hi in base:
                    unavailable_inside=sum(max(0,min(hi,b)-max(lo,a)) for a,b in unavailable)
                    weekly_minutes+=max(0,(hi-lo)-unavailable_inside)
        except (ValueError,KeyError,TypeError): pass
    utilization=round(sum(doctor_minutes.values())*100/weekly_minutes,1) if weekly_minutes else None
    labels = {"doctor": lambda k: doctors.get(k, "Unassigned"), "service": lambda k: (services.get(k) or {}).get("name", "Other"), "category": lambda k: k,
              "branch": lambda k: ctx["branches"].get(k, {}).get("name", "Unknown branch"), "payment_method": lambda k: str(k).replace("_", " ").title()}
    breakdowns = {}
    for typ, values in dims.items():
        breakdowns[typ] = [{"id": k, "label": labels[typ](k), "invoiced_minor": v["invoiced_minor"], "gross_collected_minor":v["gross_collected_minor"],"refunded_minor":v["refunded_minor"],"net_collected_minor":v["net_collected_minor"], "collected_minor": v["net_collected_minor"],
                            "invoiced": _money(v["invoiced_minor"], ctx["currency"]) if ctx["currency"] != "MIXED" else None,
                            "gross_collected":_money(v["gross_collected_minor"],ctx["currency"]),"refunded":_money(v["refunded_minor"],ctx["currency"]),"net_collected":_money(v["net_collected_minor"],ctx["currency"]),"collected": _money(v["net_collected_minor"], ctx["currency"])} for k, v in sorted(values.items(), key=lambda x: x[1]["invoiced_minor"] + x[1]["net_collected_minor"], reverse=True)]
    days = []
    cursor = ctx["start_day"]
    while cursor <= ctx["end_day"]:
        v = by_day[cursor.isoformat()]; days.append({"date": cursor.isoformat(), **v,"collected_minor":v["net_collected_minor"],
            "invoiced": _money(v["invoiced_minor"], ctx["currency"]) if ctx["currency"] != "MIXED" else None,
            "gross_collected":_money(v["gross_collected_minor"],ctx["currency"]),"refunded":_money(v["refunded_minor"],ctx["currency"]),"net_collected":_money(v["net_collected_minor"],ctx["currency"]),"collected": _money(v["net_collected_minor"], ctx["currency"])}); cursor += timedelta(days=1)
    follow_status = defaultdict(int)
    for f in followups: follow_status[str(f.get("status") or "unknown").lower().replace("_"," ")] += 1
    chain_status = defaultdict(int)
    for c in chains: chain_status[c.get("status") or "Unknown"] += 1
    templates = await db.invoice_templates.find({"clinic_id": {"$in": ids}}, {"_id": 0}).to_list(200)
    configured_gstin = {t.get("clinic_id"): t.get("gstin") for t in templates if str(t.get("gstin") or "").strip()}
    gst_rows = []
    gst_totals = defaultdict(int)
    for inv in invoices:
        snapshot = inv.get("template_snapshot") or {}
        branch = inv.get("branch_id") or inv.get("clinic_id")
        gstin = snapshot.get("gstin") or configured_gstin.get(branch)
        if not gstin:
            continue
        cur = str(inv.get("currency") or ctx["currency"]).upper()
        subtotal_minor = _minor(inv, "subtotal_minor", "subtotal", cur)
        total_minor = _minor(inv, "total_minor", "total", cur)
        tax_minor = _minor(inv, "tax_minor", "tax_amount", cur)
        cgst_minor = sgst_minor = igst_minor = 0
        for line in inv.get("items") or []:
            line_tax = _minor(line, "tax_minor", "tax_amount", cur)
            mode = line.get("tax_type") or snapshot.get("default_tax_mode") or "none"
            if line.get("cgst_minor") is not None or line.get("sgst_minor") is not None or line.get("igst_minor") is not None:
                cgst_minor += int(line.get("cgst_minor") or 0)
                sgst_minor += int(line.get("sgst_minor") or 0)
                igst_minor += int(line.get("igst_minor") or 0)
            elif mode == "cgst_sgst":
                cgst_minor += line_tax // 2; sgst_minor += line_tax - line_tax // 2
            elif mode == "igst":
                igst_minor += line_tax
        generic_tax_minor = max(0, tax_minor - cgst_minor - sgst_minor - igst_minor)
        row = {"invoice_id": inv.get("invoice_id"), "invoice_number": inv.get("invoice_number"),
               "invoice_date": _day(inv.get("invoice_date"), ctx["tz"]), "branch_id": branch,
               "branch_name": ctx["branches"].get(branch, {}).get("name", "Unknown branch"),
               "gstin": gstin, "taxable_minor": subtotal_minor, "cgst_minor": cgst_minor,
               "sgst_minor": sgst_minor, "igst_minor": igst_minor,
               "other_tax_minor": generic_tax_minor, "gst_minor": tax_minor, "total_minor": total_minor}
        gst_rows.append(row)
        for key in ("taxable_minor", "cgst_minor", "sgst_minor", "igst_minor", "other_tax_minor", "gst_minor", "total_minor"):
            gst_totals[key] += row[key]
    reversed_tax_minor = 0
    for refund in refunds:
        pay = payment_map.get(refund.get("payment_id"), {})
        inv = invoice_map.get(refund.get("invoice_id") or pay.get("invoice_id"), {})
        branch = inv.get("branch_id") or inv.get("clinic_id")
        snapshot = inv.get("template_snapshot") or {}
        if not (snapshot.get("gstin") or configured_gstin.get(branch)):
            continue
        cur = str(inv.get("currency") or ctx["currency"]).upper()
        invoice_total = _minor(inv, "total_minor", "total", cur)
        invoice_tax = _minor(inv, "tax_minor", "tax_amount", cur)
        refund_amount = int(refund.get("amount_minor") or 0)
        if invoice_total > 0 and invoice_tax > 0:
            reversed_tax_minor += min(invoice_tax, int(round(invoice_tax * refund_amount / invoice_total)))
    gst_rows.sort(key=lambda row: (row.get("invoice_date") or "", row.get("invoice_number") or ""), reverse=True)
    gst_report = {"applicable": bool(configured_gstin or gst_rows), "registrations": sorted(set(configured_gstin.values())),
                  "summary": {**gst_totals, "tax_reversed_minor": reversed_tax_minor,
                              "net_gst_minor": gst_totals["gst_minor"] - reversed_tax_minor,
                              "invoice_count": len(gst_rows)}, "invoices": gst_rows}
    return {"meta": {"start": ctx["start_day"].isoformat(), "end": ctx["end_day"].isoformat(), "timezone": ctx["timezone"], "currency": ctx["currency"], "branch_ids": ids, "generated_at": datetime.now(timezone.utc).isoformat(), "definitions": {"invoiced": "Non-cancelled invoices issued in the period", "collected": "Successful payments received in the period, net of completed refunds", "outstanding": "Balance remaining on invoices issued in the period"}},
            "financial": {"invoiced_minor": invoiced, "gross_collected_minor": gross_collected, "refunded_minor": refunded, "net_collected_minor": gross_collected-refunded, "collected_minor": gross_collected-refunded, "outstanding_minor": outstanding,
                          "invoiced": _money(invoiced, ctx["currency"]), "gross_collected": _money(gross_collected, ctx["currency"]), "refunded": _money(refunded, ctx["currency"]), "net_collected": _money(gross_collected-refunded, ctx["currency"]), "collected": _money(gross_collected-refunded, ctx["currency"]), "outstanding": _money(outstanding, ctx["currency"])},
            "kpis": {"appointments": len(appointments), "completed": completed, "cancelled": cancelled, "no_show": no_show,
                     "completion_rate": round(completed * 100 / len(appointments), 1) if appointments else 0, "new_patients": len(patients), "returning_patients": returning_patients,
                     "followups": len(followups), "followups_converted": follow_status.get("converted",0)+follow_status.get("booked",0), "followups_completed": follow_status.get("completed",0), "followups_missed": follow_status.get("missed",0)+follow_status.get("overdue",0), "followup_status": dict(follow_status), "treatment_chains_started": len(chains), "treatment_chains_completed": chain_status.get("Closed",0)+chain_status.get("Resolved",0)+chain_status.get("closed",0)+chain_status.get("resolved",0), "treatment_chain_status": dict(chain_status),
                     "booked_minutes": sum(doctor_minutes.values()), "capacity_minutes": weekly_minutes, "utilization_rate": utilization, "active_doctors": len([x for x in doctor_minutes.values() if x])},
            "comparison": {"start":previous_start.isoformat(),"end":previous_end.isoformat(),"invoiced_minor":prev_invoiced,"net_collected_minor":prev_collected,"collected_minor":prev_collected,"appointments":prev_appointments,
                           "invoiced_change_percent": round((invoiced-prev_invoiced)*100/prev_invoiced,1) if prev_invoiced else (0 if invoiced==0 else None), "collected_change_percent":round((gross_collected-prev_collected)*100/prev_collected,1) if prev_collected else (0 if gross_collected==0 else None), "appointments_change_percent":round((len(appointments)-prev_appointments)*100/prev_appointments,1) if prev_appointments else (0 if not appointments else None)},
            "trend": days, "breakdowns": breakdowns, "gst": gst_report}


@router.get("")
async def clinic_report(branch_id: str | None = None, start: str | None = None, end: str | None = None,
                        user=Depends(require_permission("reports.view"))):
    return await _build(user, branch_id, start, end)


@router.get("/export.csv")
async def export_report(branch_id: str | None = None, start: str | None = None, end: str | None = None,
                        user=Depends(require_permission("reports.export"))):
    if not await has_permission(user, "reports.view"): raise HTTPException(403, "Permission denied: reports.view")
    report = await _build(user, branch_id, start, end)
    def safe(value):
        text=str(value if value is not None else "")
        return "'"+text if text[:1] in ("=","+","-","@") else text
    output = io.StringIO(); writer = csv.writer(output); writer.writerow(["summary", "value_minor_or_count"])
    for key in ("invoiced_minor","gross_collected_minor","refunded_minor","net_collected_minor","outstanding_minor"): writer.writerow([key,report["financial"][key]])
    writer.writerow([]); writer.writerow(["date", "invoiced_minor", "gross_collected_minor", "refunded_minor", "net_collected_minor", "appointments"])
    for row in report["trend"]: writer.writerow([row["date"], row["invoiced_minor"], row["gross_collected_minor"],row["refunded_minor"],row["net_collected_minor"], row["appointments"]])
    for kind, rows in report["breakdowns"].items():
        writer.writerow([]); writer.writerow([f"breakdown:{kind}","id","invoiced_minor","gross_collected_minor","refunded_minor","net_collected_minor"])
        for row in rows: writer.writerow([safe(row["label"]),safe(row["id"]),row["invoiced_minor"],row["gross_collected_minor"],row["refunded_minor"],row["net_collected_minor"]])
    if report["gst"]["applicable"]:
        writer.writerow([]); writer.writerow(["gst_summary", "value_minor_or_count"])
        for key, value in report["gst"]["summary"].items(): writer.writerow([key, value])
        writer.writerow([]); writer.writerow(["gst_invoice", "date", "branch", "gstin", "taxable_minor", "cgst_minor", "sgst_minor", "igst_minor", "other_tax_minor", "gst_minor", "total_minor"])
        for row in report["gst"]["invoices"]: writer.writerow([safe(row["invoice_number"]), row["invoice_date"], safe(row["branch_name"]), safe(row["gstin"]), row["taxable_minor"], row["cgst_minor"], row["sgst_minor"], row["igst_minor"], row["other_tax_minor"], row["gst_minor"], row["total_minor"]])
    writer.writerow([]); writer.writerow(["kpi","value"])
    for key,value in report["kpis"].items():
        if not isinstance(value,dict): writer.writerow([safe(key),safe(value)])
    headers = {"Content-Disposition": f'attachment; filename="clinic-report-{report["meta"]["start"]}-{report["meta"]["end"]}.csv"'}
    return StreamingResponse(iter([output.getvalue()]), media_type="text/csv; charset=utf-8", headers=headers)
