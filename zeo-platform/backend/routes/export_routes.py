"""CSV exports — permission-gated."""
import csv
import io
from datetime import datetime, timezone
from fastapi import APIRouter, Depends
from fastapi.responses import Response
from db import db
from permissions import require_permission

router = APIRouter(prefix="/api/export", tags=["export"])

# FIX (SEC-005): CSV formula-injection guard. Any string cell that starts with
# a spreadsheet-formula trigger (= + - @ tab CR) gets a leading apostrophe so
# Excel/LibreOffice treat it as literal text.
_FORMULA_TRIGGERS = ("=", "+", "-", "@", "\t", "\r")


def _safe_cell(value):
    if value is None:
        return ""
    if isinstance(value, str):
        stripped = value.lstrip()
        if stripped and stripped[0] in _FORMULA_TRIGGERS:
            return "'" + value
    return value


def _csv_response(filename_prefix: str, headers: list, rows: list) -> Response:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(headers)
    for r in rows:
        w.writerow([_safe_cell(c) for c in r])
    ts = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    return Response(
        content=buf.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename={filename_prefix}-{ts}.csv"},
    )


def _scope_filter(user: dict) -> dict:
    if user.get("role") == "super_admin" and not user.get("_impersonated_by"):
        return {}
    return {"clinic_id": user.get("clinic_id")}


@router.get("/patients.csv")
async def export_patients(user=Depends(require_permission("patients.export"))):
    flt = _scope_filter(user)
    flt["deleted_at"] = {"$exists": False}
    rows = []
    async for p in db.patients.find(flt, {"_id": 0}):
        rows.append([
            p.get("patient_id"), p.get("name"), p.get("phone"), p.get("email"),
            p.get("gender"), p.get("date_of_birth"), p.get("blood_group"),
            p.get("address"), p.get("created_at"),
        ])
    return _csv_response("patients", [
        "Patient ID", "Name", "Phone", "Email", "Gender", "DOB",
        "Blood group", "Address", "Created at",
    ], rows)


@router.get("/appointments.csv")
async def export_appointments(user=Depends(require_permission("appointments.export"))):
    flt = _scope_filter(user)
    # FIX (code review #5): collect ids first, then bulk-fetch — avoids 3 lookups per row.
    appts = await db.appointments.find(flt, {"_id": 0}).to_list(10000)
    pat_ids = list({a.get("patient_id") for a in appts if a.get("patient_id")})
    doc_ids = list({a.get("doctor_id") for a in appts if a.get("doctor_id")})
    svc_ids = list({a.get("service_id") for a in appts if a.get("service_id")})
    pats = {p["patient_id"]: p async for p in db.patients.find({"patient_id": {"$in": pat_ids}}, {"_id": 0})}
    docs = {d["doctor_id"]: d async for d in db.doctors.find({"doctor_id": {"$in": doc_ids}}, {"_id": 0})}
    svcs = {s["service_id"]: s async for s in db.services.find({"service_id": {"$in": svc_ids}}, {"_id": 0})}
    rows = []
    for a in appts:
        pat = pats.get(a.get("patient_id"))
        doc = docs.get(a.get("doctor_id"))
        svc = svcs.get(a.get("service_id"))
        rows.append([
            a.get("appointment_id"), a.get("appointment_datetime"), a.get("duration_minutes"),
            a.get("status"), a.get("source"),
            pat.get("name") if pat else "", pat.get("phone") if pat else "",
            doc.get("name") if doc else "", svc.get("name") if svc else "",
            svc.get("price") if svc else "",
        ])
    return _csv_response("appointments", [
        "Appointment ID", "When", "Duration (min)", "Status", "Source",
        "Patient name", "Patient phone", "Doctor", "Service", "Service price",
    ], rows)


@router.get("/invoices.csv")
async def export_invoices(user=Depends(require_permission("billing.export"))):
    flt = _scope_filter(user)
    flt["deleted_at"] = {"$exists": False}
    invs = await db.invoices.find(flt, {"_id": 0}).to_list(10000)
    pat_ids = list({i.get("patient_id") for i in invs if i.get("patient_id")})
    pats = {p["patient_id"]: p async for p in db.patients.find({"patient_id": {"$in": pat_ids}}, {"_id": 0})}
    rows = []
    for inv in invs:
        pat = pats.get(inv.get("patient_id"))
        rows.append([
            inv.get("invoice_id"), inv.get("invoice_number"),
            pat.get("name") if pat else "", inv.get("invoice_date"),
            inv.get("subtotal"), inv.get("discount"), inv.get("tax_amount"),
            inv.get("total"), inv.get("paid_amount"), inv.get("balance_amount"),
            inv.get("status"),
        ])
    return _csv_response("invoices", [
        "Invoice ID", "Number", "Patient", "Date", "Subtotal", "Discount",
        "Tax", "Total", "Paid", "Balance", "Status",
    ], rows)


@router.get("/audit-logs.csv")
async def export_audit_logs(user=Depends(require_permission("audit_logs.view"))):
    flt = _scope_filter(user)
    rows = []
    async for log in db.audit_logs.find(flt, {"_id": 0}).sort("created_at", -1).limit(10000):
        rows.append([
            log.get("created_at"), log.get("actor_user_id"), log.get("action"),
            log.get("entity_type"), log.get("entity_id"), log.get("description"),
        ])
    return _csv_response("audit-logs", [
        "When", "Actor user ID", "Action", "Entity type", "Entity ID", "Description",
    ], rows)


@router.get("/doctors.csv")
async def export_doctors(user=Depends(require_permission("doctors.export"))):
    flt = _scope_filter(user)
    rows = []
    async for d in db.doctors.find(flt, {"_id": 0}):
        rows.append([
            d.get("doctor_id"), d.get("name"), d.get("email"), d.get("phone"),
            d.get("specialization"), d.get("qualification"),
            d.get("consultation_fee"), d.get("status"),
        ])
    return _csv_response("doctors", [
        "Doctor ID", "Name", "Email", "Phone", "Specialization",
        "Qualification", "Fee", "Status",
    ], rows)
