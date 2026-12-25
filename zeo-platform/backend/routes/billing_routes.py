"""Clinic billing: immutable invoices, collections, receipts, refunds and gateway orders."""
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from typing import Optional, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError

from auth import get_current_user, log_audit
from db import db
from integration_engine import PaymentGatewayManager
from models import InvoiceInput, PaymentInput, gen_id, utcnow
from permissions import require_permission

router = APIRouter(prefix="/api/billing", tags=["billing"])
OPEN = {"Draft", "Issued", "Pending", "Partial", "Overdue"}
OFFLINE_METHODS = {"cash", "card", "upi", "bank_transfer", "cheque", "insurance", "other"}


def _minor(value, currency="INR") -> int:
    digits = 0 if currency.upper() in PaymentGatewayManager.ZERO_DECIMAL_CURRENCIES else 2
    factor = Decimal(10) ** digits
    return int((Decimal(str(value or 0)) * factor).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _major(value: int, currency="INR") -> float:
    digits = 0 if currency.upper() in PaymentGatewayManager.ZERO_DECIMAL_CURRENCIES else 2
    return float(Decimal(int(value or 0)) / (Decimal(10) ** digits))


def _resolved_tax_rate(tax_mode: str, item_rate, default_rate) -> Decimal:
    if tax_mode == "none":
        return Decimal("0")
    return Decimal(str(default_rate or 0) if item_rate is None else str(item_rate or 0))


def _calculate_invoice(items, discount_value, template: dict, currency: str) -> dict:
    subtotal = tax = 0
    prepared = []
    if not items:
        raise HTTPException(422, "At least one invoice item is required")
    for item in items:
        description = item.description.strip()
        if not description:
            raise HTTPException(422, "Every invoice item needs a description")
        tax_mode = item.tax_type or template["default_tax_mode"]
        rate = _resolved_tax_rate(tax_mode, item.tax_rate, template.get("default_tax_rate", 0))
        qty = Decimal(str(item.quantity))
        unit_minor = _minor(item.unit_price, currency)
        if qty <= 0 or unit_minor < 0 or rate < 0 or rate > 100:
            raise HTTPException(422, "Invalid invoice item amount or tax")
        base = int((qty * unit_minor).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
        prepared.append((item, description, tax_mode, rate, qty, unit_minor, base))
        subtotal += base
    discount = _minor(discount_value, currency)
    if discount < 0 or discount > subtotal:
        raise HTTPException(422, "Discount cannot exceed the invoice subtotal")
    lines = []
    allocated_discount = 0
    remaining_base = subtotal
    for index, (item, description, tax_mode, rate, qty, unit_minor, base) in enumerate(prepared):
        remaining_discount = discount - allocated_discount
        line_discount = remaining_discount if index == len(prepared) - 1 else min(base, int(
            (Decimal(remaining_discount) * Decimal(base) / Decimal(remaining_base or 1)).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
        ))
        allocated_discount += line_discount
        remaining_base -= base
        taxable = base - line_discount
        line_tax = int((Decimal(taxable) * rate / 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
        split = ({"cgst_minor": line_tax // 2, "sgst_minor": line_tax - line_tax // 2, "igst_minor": 0}
                 if tax_mode == "cgst_sgst" else
                 {"cgst_minor": 0, "sgst_minor": 0, "igst_minor": line_tax if tax_mode == "igst" else 0})
        lines.append({"description": description, "service_id": item.service_id,
                      "quantity": float(qty), "unit_price_minor": unit_minor,
                      "tax_rate": float(rate), "tax_type": tax_mode, "hsn_sac": item.hsn_sac,
                      "subtotal_minor": base, "discount_minor": line_discount, "taxable_minor": taxable,
                      "tax_minor": line_tax, **split, "total_minor": taxable + line_tax,
                      "unit_price": _major(unit_minor, currency), "total": _major(taxable + line_tax, currency)})
        tax += line_tax
    total = subtotal + tax - discount
    return {"items": lines, "subtotal_minor": subtotal, "discount_minor": discount,
            "tax_minor": tax, "total_minor": total, "balance_minor": total}


def _money_fields(inv: dict) -> dict:
    currency = inv.get("currency", "INR")
    mapping = {"subtotal_minor": "subtotal", "discount_minor": "discount", "tax_minor": "tax_amount",
               "total_minor": "total", "paid_minor": "paid_amount", "balance_minor": "balance_amount",
               "refunded_minor": "refunded_amount"}
    for source, target in mapping.items():
        if source in inv: inv[target] = _major(inv[source], currency)
    return inv


def _merge_invoice_display_data(rows: list[dict], patient_map: dict, clinic_map: dict) -> list[dict]:
    """Add current display names to legacy invoices without changing their audit snapshots."""
    enriched = []
    for source in rows:
        row = dict(source)
        patient = patient_map.get(row.get("patient_id"), {})
        branch_id = row.get("branch_id") or row.get("clinic_id")
        clinic = clinic_map.get(branch_id, {})

        row["patient"] = {key: patient.get(key) for key in ("patient_id", "name", "phone", "email") if patient.get(key)}
        row["branch"] = {"clinic_id": branch_id, "name": clinic.get("name")} if branch_id else {}
        enriched.append(row)
    return enriched


async def _enrich_invoice_display(rows: list[dict]) -> list[dict]:
    if not rows:
        return []
    patient_ids = {row.get("patient_id") for row in rows if row.get("patient_id")}
    branch_ids = {row.get("branch_id") or row.get("clinic_id") for row in rows
                  if row.get("branch_id") or row.get("clinic_id")}
    patients = await db.patients.find(
        {"patient_id": {"$in": list(patient_ids)}},
        {"_id": 0, "patient_id": 1, "name": 1, "phone": 1, "email": 1},
    ).to_list(None) if patient_ids else []
    clinics = await db.clinics.find(
        {"clinic_id": {"$in": list(branch_ids)}},
        {"_id": 0, "clinic_id": 1, "name": 1},
    ).to_list(None) if branch_ids else []
    return _merge_invoice_display_data(
        rows,
        {patient["patient_id"]: patient for patient in patients},
        {clinic["clinic_id"]: clinic for clinic in clinics},
    )


async def ensure_billing_indexes():
    async for inv in db.invoices.find({"total_minor": {"$exists": False}}, {"_id": 0}):
        currency = inv.get("currency", "INR")
        await db.invoices.update_one({"invoice_id": inv["invoice_id"]}, {"$set": {
            "branch_id": inv.get("branch_id") or inv.get("clinic_id"), "currency": currency,
            "subtotal_minor": _minor(inv.get("subtotal"), currency), "discount_minor": _minor(inv.get("discount"), currency),
            "tax_minor": _minor(inv.get("tax_amount"), currency), "total_minor": _minor(inv.get("total"), currency),
            "paid_minor": _minor(inv.get("paid_amount"), currency), "balance_minor": _minor(inv.get("balance_amount"), currency),
            "refunded_minor": _minor(inv.get("refunded_amount"), currency)}})
    async for pay in db.payments.find({"amount_minor": {"$exists": False}}, {"_id": 0}):
        await db.payments.update_one({"payment_id": pay["payment_id"]}, {"$set": {"amount_minor": _minor(pay.get("amount"), pay.get("currency", "INR")), "currency": pay.get("currency", "INR"), "branch_id": pay.get("clinic_id")}})
    await db.invoices.create_index([("clinic_id", 1), ("invoice_number", 1)], unique=True)
    await db.invoices.create_index([("clinic_id", 1), ("idempotency_key", 1)], unique=True, partialFilterExpression={"idempotency_key":{"$type":"string"}})
    await db.invoices.create_index([("clinic_id", 1), ("encounter_id", 1)], unique=True, partialFilterExpression={"encounter_id":{"$type":"string"}})
    await db.payments.create_index([("clinic_id", 1), ("idempotency_key", 1)], unique=True, partialFilterExpression={"idempotency_key":{"$type":"string"}})
    await db.payments.create_index([("clinic_id", 1), ("transaction_reference", 1)], unique=True, partialFilterExpression={"transaction_reference":{"$type":"string"}})
    await db.payment_refunds.create_index([("clinic_id", 1), ("idempotency_key", 1)], unique=True, partialFilterExpression={"idempotency_key":{"$type":"string"}})
    await db.invoice_receipts.create_index([("clinic_id", 1), ("receipt_number", 1)], unique=True)


class InvoiceGatewayOrderInput(BaseModel):
    invoice_id: str
    amount: Optional[float] = None
    currency: Optional[str] = None
    idempotency_key: str = Field(min_length=8, max_length=120)


class GatewayVerifyInput(BaseModel):
    transaction_id: str
    provider_payment_id: str
    provider_signature: str


class RefundInput(BaseModel):
    amount: float = Field(gt=0)
    reason: str = Field(min_length=3, max_length=500)
    idempotency_key: Optional[str] = Field(default=None, min_length=8, max_length=120)
    reference: Optional[str] = Field(default=None, max_length=160)

class CancelInput(BaseModel):
    reason: str = Field(min_length=3, max_length=500)


class TemplateInput(BaseModel):
    legal_name: Optional[str] = Field(default=None, max_length=200)
    registration_number: Optional[str] = Field(default=None, max_length=100)
    gstin: Optional[str] = Field(default=None, max_length=20)
    tax_registration_number: Optional[str] = Field(default=None, max_length=100)
    drug_license_number: Optional[str] = Field(default=None, max_length=200)
    phone: Optional[str] = Field(default=None, max_length=40)
    email: Optional[str] = Field(default=None, max_length=254)
    address: Optional[str] = Field(default=None, max_length=1000)
    state_code: Optional[str] = Field(default=None, max_length=10)
    country_code: str = Field(default="IN", min_length=2, max_length=2)
    currency: str = Field(default="INR", min_length=3, max_length=3)
    invoice_prefix: str = Field(default="INV", min_length=1, max_length=12)
    logo_url: Optional[str] = Field(default=None, max_length=1000)
    footer: Optional[str] = Field(default=None, max_length=1000)
    default_tax_mode: Literal["none", "cgst_sgst", "igst", "generic"] = "none"
    default_tax_rate: float = Field(default=0, ge=0, le=100)


async def _clinic_snapshot(cid: str) -> dict:
    clinic = await db.clinics.find_one({"clinic_id": cid}, {"_id": 0})
    if not clinic: raise HTTPException(404, "Branch not found")
    configured = await db.invoice_templates.find_one({"clinic_id": cid}, {"_id": 0}) or {}
    return {
        "clinic_id": cid, "branch_id": cid, "organization_id": clinic.get("organization_id"),
        "legal_name": configured.get("legal_name") or clinic.get("name"),
        "registration_number": configured.get("registration_number") or clinic.get("registration_number"),
        "gstin": configured.get("gstin") or clinic.get("gstin"),
        "tax_registration_number": configured.get("tax_registration_number"),
        "drug_license_number": configured.get("drug_license_number") or clinic.get("drug_license_number"),
        "phone": configured.get("phone") or clinic.get("phone"),
        "email": configured.get("email") or clinic.get("email"),
        "address": configured.get("address") or clinic.get("address"),
        "state_code": configured.get("state_code") or clinic.get("state_code"),
        "country_code": (configured.get("country_code") or clinic.get("country") or "IN").upper(),
        "currency": (configured.get("currency") or clinic.get("currency") or "INR").upper(),
        "invoice_prefix": configured.get("invoice_prefix") or "INV", "logo_url": configured.get("logo_url") or clinic.get("logo_url"),
        "footer": configured.get("footer"), "default_tax_mode": configured.get("default_tax_mode") or "none",
        "default_tax_rate": float(configured.get("default_tax_rate") or 0),
    }


async def _next_number(cid: str, prefix: str) -> str:
    counter = await db.counters.find_one_and_update({"_id": f"invoice:{cid}"}, {"$inc": {"sequence": 1}},
        upsert=True, return_document=ReturnDocument.AFTER)
    return f"{prefix}-{int(counter['sequence']):05d}"


async def _patient_for_branch(patient_id: str, cid: str):
    clinic = await db.clinics.find_one({"clinic_id": cid}, {"_id": 0, "organization_id": 1})
    patient = await db.patients.find_one({"patient_id": patient_id, "deleted_at": None}, {"_id": 0})
    if not patient or (patient.get("clinic_id") != cid and patient.get("organization_id") != (clinic or {}).get("organization_id")):
        raise HTTPException(404, "Patient not found in this organization")
    return patient


@router.get("/template")
async def get_template(user=Depends(require_permission("billing.view"))):
    return await _clinic_snapshot(user["clinic_id"])


@router.put("/template")
async def update_template(payload: TemplateInput, user=Depends(require_permission("settings.edit", "billing.edit_invoice"))):
    cid = user["clinic_id"]; data = payload.model_dump(); data.update({"clinic_id": cid, "updated_at": utcnow(), "updated_by": user["user_id"]})
    await db.invoice_templates.update_one({"clinic_id": cid}, {"$set": data, "$setOnInsert": {"created_at": utcnow()}}, upsert=True)
    await log_audit(actor_user_id=user["user_id"], action="invoice_template_update", clinic_id=cid, entity_type="invoice_template", entity_id=cid)
    return await _clinic_snapshot(cid)


@router.get("/encounters/{encounter_id}/invoice-draft")
async def encounter_invoice_draft(encounter_id: str, user=Depends(require_permission("billing.create_invoice"))):
    cid = user["clinic_id"]
    enc = await db.encounters.find_one({"encounter_id": encounter_id, "clinic_id": cid}, {"_id": 0})
    if not enc: raise HTTPException(404, "Encounter not found in this branch")
    appointment = await db.appointments.find_one({"appointment_id": enc.get("appointment_id"), "clinic_id": cid}, {"_id": 0})
    visit = await db.visits.find_one({"encounter_id": encounter_id, "clinic_id": cid}, {"_id": 0})
    service_id = (appointment or {}).get("service_id") or enc.get("service_id") or (visit or {}).get("service_id")
    service = await db.services.find_one({"service_id": service_id, "clinic_id": cid}, {"_id": 0})
    item = None
    if service:
        assignment = await db.doctor_services.find_one(
            {"clinic_id": cid, "doctor_id": enc.get("doctor_id"), "service_id": service_id,
             "status": {"$nin": ["deleted", "inactive"]}},
            {"_id": 0, "custom_fee": 1},
        )
        custom_fee = (assignment or {}).get("custom_fee")
        effective_price = ((appointment or {}).get("price") if appointment else None)
        if effective_price is None:
            effective_price = custom_fee if custom_fee is not None else service.get("price", 0)
        price_source = ((appointment or {}).get("price_source") if appointment else None) or (
            "doctor_service_custom_fee" if custom_fee is not None else "service_price"
        )
        item = {"description": service.get("name"), "service_id": service.get("service_id"), "quantity": 1,
                "unit_price": effective_price, "price_source": price_source,
                "tax_rate": service.get("tax_rate", 0), "hsn_sac": service.get("hsn_sac")}
    return {"patient_id": enc["patient_id"], "appointment_id": enc.get("appointment_id"), "encounter_id": encounter_id,
            "branch_id": cid, "items": [item] if item else [], "existing_invoice_id": enc.get("invoice_id") or (appointment or {}).get("invoice_id")}


@router.post("/invoices")
async def create_invoice(payload: InvoiceInput, user=Depends(require_permission("billing.create_invoice", "reception.create_invoice", "invoices.create_from_encounter"))):
    cid = user.get("clinic_id"); patient = await _patient_for_branch(payload.patient_id, cid)
    if not payload.items: raise HTTPException(422, "At least one invoice item is required")
    template = await _clinic_snapshot(cid); currency = template["currency"]
    appointment = encounter = None
    if payload.appointment_id:
        appointment = await db.appointments.find_one({"appointment_id": payload.appointment_id, "clinic_id": cid, "patient_id": payload.patient_id}, {"_id": 0})
        if not appointment: raise HTTPException(404, "Appointment not found for this patient and branch")
    if payload.encounter_id:
        encounter = await db.encounters.find_one({"encounter_id": payload.encounter_id, "clinic_id": cid, "patient_id": payload.patient_id}, {"_id": 0})
        if not encounter: raise HTTPException(404, "Encounter not found for this patient and branch")
    financials = _calculate_invoice(payload.items, payload.discount, template, currency)
    total = financials["total_minor"]
    inv_id = gen_id("inv"); now = utcnow()
    issued = payload.status == "Issued"
    inv = {"invoice_id": inv_id, "clinic_id": cid, "branch_id": cid, "organization_id": template.get("organization_id"), "patient_id": payload.patient_id,
        "appointment_id": payload.appointment_id, "encounter_id": payload.encounter_id, "doctor_id": (encounter or {}).get("doctor_id") or (appointment or {}).get("doctor_id"),
        "invoice_number": await _next_number(cid, template["invoice_prefix"]), "idempotency_key": payload.idempotency_key,
        "template_snapshot": template, "patient_snapshot": {k: patient.get(k) for k in ("patient_id","name","phone","email","address","state_code","gstin")},
        **financials, "currency": currency, "paid_minor": 0, "refunded_minor": 0,
        "status": payload.status, "invoice_date": now, "created_at": now, "created_by": user["user_id"],
        "issued_at": now if issued else None, "issued_by": user["user_id"] if issued else None,
        "due_date": payload.due_date, "place_of_supply": payload.place_of_supply, "notes": payload.notes,
        "activity": [{"action": "issued" if issued else "draft_created", "at": now, "by": user["user_id"]}]}
    try: await db.invoices.insert_one(inv.copy())
    except DuplicateKeyError:
        flt = {"clinic_id": cid, "idempotency_key": payload.idempotency_key} if payload.idempotency_key else {"clinic_id": cid, "encounter_id": payload.encounter_id}
        existing = await db.invoices.find_one(flt, {"_id": 0})
        if existing: return _money_fields(existing)
        raise HTTPException(409, "Duplicate invoice")
    link = {"invoice_id": inv_id, "payment_status": "Pending" if issued else "Draft"}
    if appointment: await db.appointments.update_one({"appointment_id": payload.appointment_id, "clinic_id": cid}, {"$set": link})
    if encounter: await db.encounters.update_one({"encounter_id": payload.encounter_id, "clinic_id": cid}, {"$set": {"invoice_id": inv_id}})
    await log_audit(actor_user_id=user["user_id"], action="invoice_issue" if issued else "invoice_draft_create", clinic_id=cid, entity_type="invoice", entity_id=inv_id, metadata={"branch_id": cid, "total_minor": total, "currency": currency})
    return _money_fields(inv)


@router.put("/invoices/{invoice_id}")
async def update_draft_invoice(invoice_id: str, payload: InvoiceInput,
                               user=Depends(require_permission("billing.edit_invoice", "billing.create_invoice"))):
    cid = user["clinic_id"]
    existing = await db.invoices.find_one(
        {"invoice_id": invoice_id, "clinic_id": cid}, {"_id": 0}
    )
    if not existing:
        raise HTTPException(404, "Invoice not found")
    if existing.get("status") != "Draft" or int(existing.get("paid_minor") or 0):
        raise HTTPException(409, "Only an unpaid draft invoice can be edited")
    if payload.patient_id != existing.get("patient_id"):
        raise HTTPException(409, "The patient cannot be changed after a draft is created")
    template = existing.get("template_snapshot") or await _clinic_snapshot(cid)
    currency = existing.get("currency") or template["currency"]
    financials = _calculate_invoice(payload.items, payload.discount, template, currency)
    now = utcnow()
    update = {**financials, "due_date": payload.due_date,
              "place_of_supply": payload.place_of_supply, "notes": payload.notes,
              "updated_at": now, "updated_by": user["user_id"]}
    edited = await db.invoices.find_one_and_update(
        {"invoice_id": invoice_id, "clinic_id": cid, "status": "Draft", "paid_minor": 0},
        {"$set": update, "$push": {"activity": {"action": "draft_edited", "at": now,
                                                   "by": user["user_id"]}}},
        projection={"_id": 0}, return_document=ReturnDocument.AFTER,
    )
    if not edited:
        raise HTTPException(409, "Invoice state changed; refresh and try again")
    await log_audit(actor_user_id=user["user_id"], action="invoice_draft_edit", clinic_id=cid,
                    entity_type="invoice", entity_id=invoice_id,
                    metadata={"total_minor": financials["total_minor"], "currency": currency})
    return _money_fields(edited)


@router.post("/invoices/{invoice_id}/issue")
async def issue_draft_invoice(invoice_id: str,
                              user=Depends(require_permission("billing.edit_invoice", "billing.create_invoice"))):
    cid = user["clinic_id"]
    now = utcnow()
    issued = await db.invoices.find_one_and_update(
        {"invoice_id": invoice_id, "clinic_id": cid, "status": "Draft", "paid_minor": 0},
        {"$set": {"status": "Issued", "issued_at": now, "issued_by": user["user_id"],
                  "updated_at": now},
         "$push": {"activity": {"action": "issued", "at": now, "by": user["user_id"]}}},
        projection={"_id": 0}, return_document=ReturnDocument.AFTER,
    )
    if not issued:
        current = await db.invoices.find_one(
            {"invoice_id": invoice_id, "clinic_id": cid}, {"_id": 0}
        )
        if current and current.get("status") == "Issued":
            return _money_fields(current)
        raise HTTPException(409, "Only an unpaid draft invoice can be finalized")
    if issued.get("appointment_id"):
        await db.appointments.update_one(
            {"appointment_id": issued["appointment_id"], "clinic_id": cid},
            {"$set": {"payment_status": "Pending"}},
        )
    await log_audit(actor_user_id=user["user_id"], action="invoice_issue", clinic_id=cid,
                    entity_type="invoice", entity_id=invoice_id,
                    metadata={"total_minor": issued.get("total_minor"), "currency": issued.get("currency")})
    return _money_fields(issued)


@router.get("/invoices")
async def list_invoices(patient_id: Optional[str]=None, status: Optional[str]=None,
                        date_from: Optional[str]=None, date_to: Optional[str]=None,
                        user=Depends(get_current_user)):
    if user["role"] == "patient":
        p = await db.patients.find_one({"user_id": user["user_id"]}, {"_id":0})
        if not p: return []
        flt = {"patient_id": p["patient_id"], "organization_id": p.get("organization_id"),
               "status": {"$nin": ["Draft", "Cancelled"]}}
    else:
        from permissions import has_permission
        if not await has_permission(user, "billing.view"): raise HTTPException(403, "Permission denied: billing.view")
        flt = {"clinic_id": user.get("clinic_id")}
        if patient_id: flt["patient_id"] = patient_id
    if status and user["role"] != "patient": flt["status"] = status
    if user["role"] != "patient" and (date_from or date_to):
        date_range = {}
        try:
            if date_from:
                date.fromisoformat(date_from)
                date_range["$gte"] = f"{date_from}T00:00:00"
            if date_to:
                date.fromisoformat(date_to)
                date_range["$lte"] = f"{date_to}T23:59:59.999999"
        except ValueError:
            raise HTTPException(422, "Dates must use YYYY-MM-DD format")
        if date_from and date_to and date_from > date_to:
            raise HTTPException(422, "Start date cannot be after end date")
        flt["invoice_date"] = date_range
    rows = await db.invoices.find(flt, {"_id":0}).sort("invoice_date",-1).to_list(500)
    rows = await _enrich_invoice_display(rows)
    return [_money_fields(row) for row in rows]


@router.get("/invoices/{invoice_id}")
async def get_invoice(invoice_id: str, user=Depends(get_current_user)):
    inv = await db.invoices.find_one({"invoice_id":invoice_id}, {"_id":0})
    if not inv: raise HTTPException(404,"Invoice not found")
    if user["role"] == "patient":
        p=await db.patients.find_one({"user_id":user["user_id"]},{"_id":0})
        if not p or p["patient_id"] != inv["patient_id"]: raise HTTPException(403,"Forbidden")
        if inv.get("status") in {"Draft", "Cancelled"}: raise HTTPException(404,"Invoice not found")
    else:
        from permissions import has_permission
        if inv["clinic_id"] != user.get("clinic_id") or not await has_permission(user,"billing.view"): raise HTTPException(403,"Forbidden")
    inv = (await _enrich_invoice_display([inv]))[0]
    payments=await db.payments.find({"invoice_id":invoice_id,"clinic_id":inv["clinic_id"]},{"_id":0}).to_list(100)
    refunds=await db.payment_refunds.find({"invoice_id":invoice_id,"clinic_id":inv["clinic_id"]},{"_id":0}).to_list(100)
    receipts=await db.invoice_receipts.find({"invoice_id":invoice_id,"clinic_id":inv["clinic_id"]},{"_id":0}).to_list(100)
    return {"invoice":_money_fields(inv),"payments":payments,"refunds":refunds,"receipts":receipts}


@router.post("/invoices/{invoice_id}/cancel")
async def cancel_invoice(invoice_id: str, payload: CancelInput,
                         user=Depends(require_permission("billing.edit_invoice", "billing.create_invoice"))):
    reason=payload.reason.strip()
    cid=user["clinic_id"]
    inv=await db.invoices.find_one_and_update({"invoice_id":invoice_id,"clinic_id":cid,"status":{"$in":["Draft","Issued","Pending"]},"paid_minor":0},
        {"$set":{"status":"Cancelled","cancelled_at":utcnow(),"cancelled_by":user["user_id"],"cancellation_reason":reason},"$push":{"activity":{"action":"cancelled","reason":reason,"at":utcnow(),"by":user["user_id"]}}},return_document=ReturnDocument.AFTER)
    if not inv: raise HTTPException(409,"Only an unpaid open invoice can be cancelled")
    if inv.get("appointment_id"): await db.appointments.update_one({"appointment_id":inv["appointment_id"],"clinic_id":cid},{"$set":{"payment_status":"Cancelled"}})
    await log_audit(actor_user_id=user["user_id"],action="invoice_cancel",clinic_id=cid,entity_type="invoice",entity_id=invoice_id,metadata={"reason":reason})
    inv.pop("_id",None)
    return _money_fields(inv)


@router.get("/receipts/{receipt_id}")
async def get_receipt(receipt_id: str, user=Depends(get_current_user)):
    receipt=await db.invoice_receipts.find_one({"receipt_id":receipt_id},{"_id":0})
    if not receipt: raise HTTPException(404,"Receipt not found")
    inv=await db.invoices.find_one({"invoice_id":receipt["invoice_id"],"clinic_id":receipt["clinic_id"]},{"_id":0,"patient_id":1})
    if user["role"]=="patient":
        patient=await db.patients.find_one({"user_id":user["user_id"]},{"_id":0,"patient_id":1})
        if not patient or patient["patient_id"] != (inv or {}).get("patient_id"): raise HTTPException(403,"Forbidden")
    else:
        from permissions import has_permission
        if user.get("clinic_id") != receipt["clinic_id"] or not await has_permission(user,"billing.view"):
            raise HTTPException(403,"Forbidden")
    return receipt


async def _next_receipt(cid: str) -> str:
    c=await db.counters.find_one_and_update({"_id":f"receipt:{cid}"},{"$inc":{"sequence":1}},upsert=True,return_document=ReturnDocument.AFTER)
    return f"RCT-{int(c['sequence']):05d}"


@router.post("/invoices/{invoice_id}/payments")
async def record_payment(invoice_id:str,payload:PaymentInput,user=Depends(require_permission("billing.collect_payment","reception.collect_payment","payments.collect"))):
    cid=user["clinic_id"]; inv=await db.invoices.find_one({"invoice_id":invoice_id,"clinic_id":cid},{"_id":0})
    if not inv: raise HTTPException(404,"Invoice not found")
    if inv.get("status") == "Draft": raise HTTPException(409,"Finalize the invoice before collecting payment")
    method=payload.method.strip().lower()
    if method not in OFFLINE_METHODS: raise HTTPException(422,"Use the online order flow for gateway payments")
    currency=inv.get("currency","INR"); amount=_minor(payload.amount,currency)
    if amount <= 0: raise HTTPException(422,"Payment must be greater than zero")
    key=payload.idempotency_key or (f"ref:{payload.transaction_reference}" if payload.transaction_reference else None)
    if key:
        old=await db.payments.find_one({"clinic_id":cid,"idempotency_key":key},{"_id":0})
        if old: return old
    if inv.get("status") not in OPEN:
        raise HTTPException(409,"Invoice is closed for collection")
    if amount > int(inv.get("balance_minor", _minor(inv.get("balance_amount"), currency))):
        # A concurrent identical request can observe the reserved balance before
        # its payment row is visible. It is a conflict/replay, not bad input.
        if key:
            old=await db.payments.find_one({"clinic_id":cid,"idempotency_key":key},{"_id":0})
            if old: return old
            raise HTTPException(409,"Payment is already being processed or exceeds the current balance")
        raise HTTPException(422,"Payment amount cannot exceed the outstanding balance")
    reservation=await db.invoices.find_one_and_update({"invoice_id":invoice_id,"clinic_id":cid,"status":{"$in":list(OPEN)},"balance_minor":{"$gte":amount}},
        {"$inc":{"paid_minor":amount,"balance_minor":-amount},"$set":{"updated_at":utcnow()},"$push":{"activity":{"action":"payment_recorded","amount_minor":amount,"at":utcnow(),"by":user["user_id"]}}},return_document=ReturnDocument.AFTER)
    if not reservation: raise HTTPException(409,"Payment exceeds current balance or invoice is closed")
    status="Paid" if reservation["balance_minor"] == 0 else "Partial"
    await db.invoices.update_one({"invoice_id":invoice_id,"clinic_id":cid},{"$set":{"status":status}})
    pay={"payment_id":gen_id("pay"),"clinic_id":cid,"branch_id":cid,"invoice_id":invoice_id,"patient_id":inv["patient_id"],"amount_minor":amount,"amount":_major(amount,currency),
         "currency":currency,"method":method,"transaction_reference":payload.transaction_reference,"idempotency_key":key,"status":"Success","collected_by":user["user_id"],"payment_date":utcnow(),"notes":payload.notes}
    if payload.proof_url:
        proof=payload.proof_url.strip()
        if len(proof)>1000 or not (proof.startswith("https://") or proof.startswith("receipt://")):
            await db.invoices.update_one({"invoice_id":invoice_id,"clinic_id":cid},{"$inc":{"paid_minor":-amount,"balance_minor":amount}})
            raise HTTPException(422,"Payment proof must use a secure HTTPS or protected receipt URL")
        pay["proof_url"]=proof
    try: await db.payments.insert_one(pay.copy())
    except DuplicateKeyError:
        await db.invoices.update_one({"invoice_id":invoice_id,"clinic_id":cid},{"$inc":{"paid_minor":-amount,"balance_minor":amount}})
        return await db.payments.find_one({"clinic_id":cid,"$or":[{"idempotency_key":key},{"transaction_reference":payload.transaction_reference}]},{"_id":0})
    receipt={"receipt_id":gen_id("rct"),"receipt_number":await _next_receipt(cid),"clinic_id":cid,"branch_id":cid,"invoice_id":invoice_id,"payment_id":pay["payment_id"],
             "amount_minor":amount,"amount":pay["amount"],"currency":currency,"method":method,"transaction_reference":payload.transaction_reference,
             "issued_at":utcnow(),"issued_by":user["user_id"],"template_snapshot":inv.get("template_snapshot"),"patient_snapshot":inv.get("patient_snapshot")}
    await db.invoice_receipts.insert_one(receipt.copy())
    if inv.get("appointment_id"): await db.appointments.update_one({"appointment_id":inv["appointment_id"],"clinic_id":cid},{"$set":{"payment_status":status,"invoice_id":invoice_id}})
    await log_audit(actor_user_id=user["user_id"],action="payment_record",clinic_id=cid,entity_type="payment",entity_id=pay["payment_id"],metadata={"invoice_id":invoice_id,"amount_minor":amount,"currency":currency,"receipt_id":receipt["receipt_id"]})
    return {**pay,"receipt":receipt}


@router.post("/payments/{payment_id}/refund")
async def refund_payment(payment_id:str,payload:RefundInput,user=Depends(require_permission("billing.refund"))):
    cid=user["clinic_id"]
    refund_key=payload.idempotency_key or f"legacy:{payment_id}:{_minor(payload.amount)}:{payload.reason.strip()}"
    old=await db.payment_refunds.find_one({"clinic_id":cid,"idempotency_key":refund_key},{"_id":0})
    if old:return old
    pay=await db.payments.find_one({"payment_id":payment_id,"clinic_id":cid,"status":"Success"},{"_id":0})
    if not pay: raise HTTPException(404,"Payment not found")
    currency=pay.get("currency","INR"); amount=_minor(payload.amount,currency)
    refund_id=gen_id("ref")
    claim={"refund_id":refund_id,"clinic_id":cid,"branch_id":cid,"invoice_id":pay["invoice_id"],"payment_id":payment_id,
           "amount_minor":amount,"amount":_major(amount,currency),"currency":currency,"reason":payload.reason.strip(),
           "reference":payload.reference,"idempotency_key":refund_key,"status":"Processing","refunded_by":user["user_id"],"created_at":utcnow()}
    claimed=await db.payment_refunds.update_one({"clinic_id":cid,"idempotency_key":refund_key},{"$setOnInsert":claim},upsert=True)
    if claimed.upserted_id is None:
        return await db.payment_refunds.find_one({"clinic_id":cid,"idempotency_key":refund_key},{"_id":0})
    payment_reserved=await db.payments.find_one_and_update(
        {"payment_id":payment_id,"clinic_id":cid,"$expr":{"$gte":[{"$subtract":["$amount_minor",{"$add":[{"$ifNull":["$refunded_minor",0]},{"$ifNull":["$pending_refund_minor",0]}]}]},amount]}},
        {"$inc":{"pending_refund_minor":amount},"$set":{"updated_at":utcnow()}},return_document=ReturnDocument.AFTER)
    if not payment_reserved:
        await db.payment_refunds.update_one({"refund_id":refund_id},{"$set":{"status":"Rejected","error":"Refund exceeds refundable balance","updated_at":utcnow()}})
        raise HTTPException(422,"Refund exceeds refundable balance")
    invoice_reserved=await db.invoices.find_one_and_update(
        {"invoice_id":pay["invoice_id"],"clinic_id":cid,"$expr":{"$gte":[{"$subtract":["$paid_minor",{"$ifNull":["$pending_refund_minor",0]}]},amount]}},
        {"$inc":{"pending_refund_minor":amount},"$set":{"updated_at":utcnow()}},return_document=ReturnDocument.AFTER)
    if not invoice_reserved:
        await db.payments.update_one({"payment_id":payment_id,"clinic_id":cid},{"$inc":{"pending_refund_minor":-amount}})
        await db.payment_refunds.update_one({"refund_id":refund_id},{"$set":{"status":"Failed","error":"Invoice allocation changed before provider call","updated_at":utcnow()}})
        raise HTTPException(409,"Invoice allocation changed; retry with a new idempotency key")
    provider_refund=None
    if pay.get("method")=="online":
        provider_refund=await PaymentGatewayManager.refund_razorpay_payment(clinic_id=cid,provider_payment_id=pay.get("transaction_reference"),
            amount_minor=amount,currency=currency,idempotency_key=refund_key,reason=payload.reason.strip())
        if provider_refund.get("status")!="processed":
            await db.payments.update_one({"payment_id":payment_id,"clinic_id":cid},{"$inc":{"pending_refund_minor":-amount}})
            await db.invoices.update_one({"invoice_id":pay["invoice_id"],"clinic_id":cid},{"$inc":{"pending_refund_minor":-amount}})
            await db.payment_refunds.update_one({"refund_id":refund_id},{"$set":{"status":"Failed","error":provider_refund.get("reason"),"updated_at":utcnow()}})
            raise HTTPException(502,provider_refund.get("reason") or "Online refund failed")
        await db.payment_refunds.update_one({"refund_id":refund_id},{"$set":{"status":"ProviderConfirmed","provider_refund_id":provider_refund.get("provider_refund_id"),"provider_confirmed_at":utcnow()}})
    reserved=await db.payments.find_one_and_update({"payment_id":payment_id,"clinic_id":cid,"pending_refund_minor":{"$gte":amount}},
        {"$inc":{"pending_refund_minor":-amount,"refunded_minor":amount},"$set":{"updated_at":utcnow()}},return_document=ReturnDocument.AFTER)
    inv=await db.invoices.find_one_and_update({"invoice_id":pay["invoice_id"],"clinic_id":cid,"pending_refund_minor":{"$gte":amount},"paid_minor":{"$gte":amount}},
        {"$inc":{"pending_refund_minor":-amount,"paid_minor":-amount,"balance_minor":amount,"refunded_minor":amount},"$set":{"updated_at":utcnow()}},return_document=ReturnDocument.AFTER)
    if not inv:
        await db.payment_refunds.update_one({"refund_id":refund_id},{"$set":{"status":"ReconciliationRequired","error":"Provider/local finalization divergence","updated_at":utcnow()}})
        raise HTTPException(500,"Refund was confirmed but requires ledger reconciliation")
    status="Refunded" if inv["paid_minor"] == 0 else "Partial"; await db.invoices.update_one({"invoice_id":inv["invoice_id"],"clinic_id":cid},{"$set":{"status":status}})
    refund={**claim,"status":"Completed","refunded_at":utcnow()}
    if provider_refund:
        refund["provider_refund_id"]=provider_refund.get("provider_refund_id")
    await db.payment_refunds.update_one({"refund_id":refund_id,"clinic_id":cid},{"$set":refund})
    await log_audit(actor_user_id=user["user_id"],action="payment_refund",clinic_id=cid,entity_type="refund",entity_id=refund["refund_id"],metadata={"payment_id":payment_id,"amount_minor":amount,"currency":currency})
    return refund


@router.get("/refunds/reconciliation")
async def refund_reconciliation(user=Depends(require_permission("billing.refund"))):
    """Expose non-terminal attempts for deliberate operator reconciliation; never silently retries a provider refund."""
    return await db.payment_refunds.find({"clinic_id":user["clinic_id"],"status":{"$in":["Processing","ProviderConfirmed","ReconciliationRequired","Failed"]}},
                                         {"_id":0}).sort("created_at",-1).to_list(500)


@router.post("/payments/create-order")
async def create_order(payload:InvoiceGatewayOrderInput,user=Depends(require_permission("billing.collect_payment"))):
    cid=user["clinic_id"]; inv=await db.invoices.find_one({"invoice_id":payload.invoice_id,"clinic_id":cid},{"_id":0})
    if not inv or inv.get("status") not in OPEN: raise HTTPException(409,"Invoice is unavailable for payment")
    currency=inv.get("currency","INR")
    if payload.currency and payload.currency.upper()!=currency: raise HTTPException(422,"Currency must match the invoice")
    amount_minor=_minor(payload.amount,currency) if payload.amount is not None else inv.get("balance_minor",_minor(inv.get("balance_amount"),currency))
    balance=inv.get("balance_minor",_minor(inv.get("balance_amount"),currency))
    if amount_minor<=0 or amount_minor>balance: raise HTTPException(422,"Invalid payment amount")
    result=await PaymentGatewayManager.create_order(context="clinic_invoice",clinic_id=cid,amount=_major(amount_minor,currency),currency=currency,
        metadata={"invoice_id":payload.invoice_id,"patient_id":inv.get("patient_id"),"clinic_id":cid,"branch_id":cid,"amount_minor":amount_minor,"currency":currency,
                  "created_by":user["user_id"],"idempotency_key":payload.idempotency_key})
    await log_audit(actor_user_id=user["user_id"],action="billing_gateway_create_order",clinic_id=cid,entity_type="invoice",entity_id=payload.invoice_id,metadata={"status":result.get("status"),"amount_minor":amount_minor,"currency":currency})
    return result


@router.post("/payments/verify")
async def verify_payment(payload:GatewayVerifyInput,user=Depends(require_permission("billing.collect_payment"))):
    cid=user["clinic_id"]; txn=await db.payment_transactions.find_one({"transaction_id":payload.transaction_id,"owner_type":"clinic","clinic_id":cid},{"_id":0})
    if not txn: raise HTTPException(404,"Transaction not found")
    result=await PaymentGatewayManager.verify_client_payment(transaction_id=payload.transaction_id,provider_payment_id=payload.provider_payment_id,provider_signature=payload.provider_signature)
    await log_audit(actor_user_id=user["user_id"],action="billing_gateway_verify_payment",clinic_id=cid,entity_type="payment_transaction",entity_id=payload.transaction_id,metadata={"status":result.get("status")})
    return result


@router.get("/reports/summary")
async def report_summary(user=Depends(require_permission("reports.view","billing.view"))):
    cid=user["clinic_id"]; invoices=await db.invoices.find({"clinic_id":cid},{"_id":0,"total_minor":1,"paid_minor":1,"balance_minor":1,"currency":1}).to_list(10000)
    currency=(invoices[0].get("currency") if invoices else (await _clinic_snapshot(cid))["currency"])
    return {"currency":currency,"invoiced":_major(sum(i.get("total_minor",_minor(i.get("total"),currency)) for i in invoices),currency),
            "collected":_major(sum(i.get("paid_minor",_minor(i.get("paid_amount"),currency)) for i in invoices),currency),
            "pending_amount":_major(sum(i.get("balance_minor",_minor(i.get("balance_amount"),currency)) for i in invoices),currency)}


@router.get("/summary")
async def billing_summary_alias(user=Depends(require_permission("reports.view","billing.view"))): return await report_summary(user=user)
