"""Phase 6 platform billing. Never reads or writes patient invoice collections."""
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from pymongo.errors import DuplicateKeyError
from pymongo import ReturnDocument

from auth import log_audit, require_role
from db import db
from models import gen_id, utcnow

router = APIRouter(prefix="/api/admin/platform-billing", tags=["platform-billing"])
INVOICE_TYPES = {"subscription", "setup", "maintenance", "consultation", "add_on", "credit", "adjustment"}

def money(value) -> Decimal:
    return Decimal(str(value or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

def minor(value) -> int:
    return int((money(value) * 100).to_integral_value(rounding=ROUND_HALF_UP))

async def next_invoice_number(on: date) -> str:
    row = await db.platform_billing_counters.find_one_and_update(
        {"counter_id":f"invoice:{on.year}"}, {"$inc":{"sequence":1},"$setOnInsert":{"created_at":utcnow()}},
        upsert=True, return_document=ReturnDocument.AFTER)
    return f"PB-{on.year}-{int(row['sequence']):06d}"

def iso_day(value: Optional[str], default: date) -> date:
    try:
        return date.fromisoformat(value) if value else default
    except ValueError:
        raise HTTPException(422, "Date must be YYYY-MM-DD")

def add_months(day: date, months: int) -> date:
    month = day.month - 1 + months
    year, month = day.year + month // 12, month % 12 + 1
    import calendar
    return day.replace(year=year, month=month, day=min(day.day, calendar.monthrange(year, month)[1]))

class PackageIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    monthly_amount: float = Field(ge=0)
    yearly_amount: float = Field(ge=0)
    setup_amount: float = Field(default=0, ge=0)
    tax_percent: float = Field(default=0, ge=0, le=100)
    due_days: int = Field(default=15, ge=0, le=180)
    active: bool = True

class SubscriptionIn(BaseModel):
    clinic_id: str
    package_id: str
    billing_cycle: Literal["monthly", "yearly"] = "monthly"
    starts_on: Optional[str] = None
    discount_percent: float = Field(default=0, ge=0, le=100)
    initial_payment_amount: float = Field(default=0, ge=0)
    initial_payment_reference: Optional[str] = Field(default=None, max_length=200)
    initial_payment_proof: Optional[str] = Field(default=None, max_length=1000)

class InvoiceIn(BaseModel):
    clinic_id: str
    invoice_type: str
    description: str = Field(min_length=2, max_length=300)
    amount: float
    tax_percent: float = Field(default=0, ge=0, le=100)
    discount_amount: float = Field(default=0, ge=0)
    credit_amount: float = Field(default=0, ge=0)
    due_on: Optional[str] = None

class PaymentIn(BaseModel):
    amount: float = Field(gt=0)
    method: str = Field(min_length=2, max_length=50)
    reference: str = Field(min_length=2, max_length=200)
    proof: Optional[str] = Field(default=None, max_length=1000)
    received_on: Optional[str] = None

class RefundIn(BaseModel):
    amount: float = Field(gt=0)
    reason: str = Field(min_length=3, max_length=500)
    reference: str = Field(min_length=2, max_length=200)

class PlanChangeIn(BaseModel):
    package_id: str
    effective_on: Optional[str] = None

async def audit(user, action, entity_type, entity_id, metadata=None, clinic_id=None):
    await log_audit(actor_user_id=user["user_id"], action=action, clinic_id=clinic_id,
                    entity_type=entity_type, entity_id=entity_id, metadata=metadata or {})

async def compute_invoice(base, tax_percent=0, discount=0, credit=0):
    subtotal = money(base); discount = min(money(discount), subtotal)
    taxable = subtotal - discount; tax = money(taxable * money(tax_percent) / 100)
    credit = min(money(credit), taxable + tax)
    total = taxable + tax - credit
    return {"currency":"INR", "subtotal_minor":minor(subtotal), "discount_minor":minor(discount),
            "tax_minor":minor(tax), "credit_minor":minor(credit), "total_minor":minor(total),
            "balance_due_minor":minor(total)}

@router.get("/packages")
async def packages(user=Depends(require_role("super_admin"))):
    return await db.platform_billing_packages.find({}, {"_id":0}).sort("name", 1).to_list(500)

@router.post("/packages")
async def create_package(payload: PackageIn, user=Depends(require_role("super_admin"))):
    doc = {"package_id":gen_id("pkg"), "name":payload.name, "monthly_minor":minor(payload.monthly_amount),
           "yearly_minor":minor(payload.yearly_amount), "setup_minor":minor(payload.setup_amount),
           "currency":"INR", "tax_percent":payload.tax_percent, "due_days":payload.due_days,
           "active":payload.active, "created_at":utcnow(), "created_by":user["user_id"]}
    await db.platform_billing_packages.insert_one(doc.copy()); await audit(user,"platform_package_create","platform_package",doc["package_id"])
    return {k:v for k,v in doc.items() if k != "_id"}

@router.post("/subscriptions")
async def create_subscription(payload: SubscriptionIn, user=Depends(require_role("super_admin"))):
    if not await db.clinics.find_one({"clinic_id":payload.clinic_id}): raise HTTPException(404,"Clinic not found")
    package = await db.platform_billing_packages.find_one({"package_id":payload.package_id,"active":True},{"_id":0})
    if not package: raise HTTPException(404,"Billing package not found")
    start = iso_day(payload.starts_on, datetime.now(timezone.utc).date())
    sub_id = gen_id("pbsub")
    doc={"subscription_id":sub_id,"clinic_id":payload.clinic_id,"package_id":payload.package_id,
         "billing_cycle":payload.billing_cycle,"discount_percent":payload.discount_percent,"status":"pending_payment" if payload.initial_payment_amount else "active",
         "starts_on":start.isoformat(),"next_invoice_on":start.isoformat(),"created_at":utcnow(),"created_by":user["user_id"]}
    await db.platform_billing_subscriptions.insert_one(doc.copy())
    if payload.initial_payment_amount:
        doc["initial_payment"]={"amount_minor":minor(payload.initial_payment_amount),"currency":"INR","reference":payload.initial_payment_reference,
                                "proof":payload.initial_payment_proof,"status":"pending_approval","recorded_at":utcnow()}
        await db.platform_billing_subscriptions.update_one({"subscription_id":sub_id},{"$set":{"initial_payment":doc["initial_payment"]}})
    await audit(user,"platform_subscription_create","platform_subscription",sub_id,{"package_id":payload.package_id},payload.clinic_id)
    return doc

@router.post("/subscriptions/{subscription_id}/initial-payment/approve")
async def approve_initial(subscription_id:str, user=Depends(require_role("super_admin"))):
    result=await db.platform_billing_subscriptions.update_one({"subscription_id":subscription_id,"initial_payment.status":"pending_approval"},
        {"$set":{"initial_payment.status":"approved","initial_payment.approved_at":utcnow(),"initial_payment.approved_by":user["user_id"],"status":"active"}})
    if not result.modified_count: raise HTTPException(409,"Payment is missing or already decided")
    sub=await db.platform_billing_subscriptions.find_one({"subscription_id":subscription_id},{"_id":0}); await audit(user,"platform_initial_payment_approve","platform_subscription",subscription_id,clinic_id=sub["clinic_id"])
    return {"ok":True}

async def generate_one(sub, period: date, user):
    package=await db.platform_billing_packages.find_one({"package_id":sub["package_id"]},{"_id":0})
    if not package: return None, False
    cycle=sub["billing_cycle"]; end=add_months(period,12 if cycle=="yearly" else 1)
    key=f'{sub["subscription_id"]}:subscription:{period.isoformat()}'
    base=money(package[f"{cycle}_minor"])/100; discount=money(base * money(sub.get("discount_percent")) / 100)
    totals=await compute_invoice(base,package.get("tax_percent"),discount,0)
    doc={"platform_invoice_id":gen_id("pbinv"),"invoice_number":await next_invoice_number(period),"idempotency_key":key,
         "subscription_id":sub["subscription_id"],"clinic_id":sub["clinic_id"],"invoice_type":"subscription","description":f'{package["name"]} ({cycle})',
         "period_start":period.isoformat(),"period_end":end.isoformat(),"issued_on":period.isoformat(),"due_on":(period+timedelta(days=package.get("due_days",15))).isoformat(),
         **totals,"paid_minor":0,"status":"open","created_at":utcnow()}
    try:
        result=await db.platform_billing_invoices.update_one({"idempotency_key":key},{"$setOnInsert":doc},upsert=True)
    except DuplicateKeyError:
        return await db.platform_billing_invoices.find_one({"idempotency_key":key},{"_id":0}), False
    if result.upserted_id:
        await audit(user,"platform_invoice_generate","platform_invoice",doc["platform_invoice_id"],{"idempotency_key":key},sub["clinic_id"])
        return doc, True
    return await db.platform_billing_invoices.find_one({"idempotency_key":key},{"_id":0}), False

@router.post("/generate")
async def generate(run_on:Optional[str]=None, user=Depends(require_role("super_admin"))):
    today=iso_day(run_on,datetime.now(timezone.utc).date()); created=0; rows=[]
    async for sub in db.platform_billing_subscriptions.find({"status":"active","next_invoice_on":{"$lte":today.isoformat()}},{"_id":0}):
        period=iso_day(sub.get("next_invoice_on"),today); invoice,was_created=await generate_one(sub,period,user); rows.append(invoice); created += int(was_created)
        nxt=add_months(period,12 if sub["billing_cycle"]=="yearly" else 1)
        await db.platform_billing_subscriptions.update_one({"subscription_id":sub["subscription_id"],"next_invoice_on":period.isoformat()},{"$set":{"next_invoice_on":nxt.isoformat()}})
    return {"created":created,"invoices":rows}

@router.post("/invoices")
async def manual_invoice(payload:InvoiceIn,user=Depends(require_role("super_admin"))):
    if payload.invoice_type not in INVOICE_TYPES: raise HTTPException(422,"Unsupported invoice type")
    if not await db.clinics.find_one({"clinic_id":payload.clinic_id,"status":{"$in":["active",None]}}):
        raise HTTPException(404,"Active clinic not found")
    totals=({"currency":"INR","subtotal_minor":0,"discount_minor":0,"tax_minor":0,
             "credit_minor":minor(abs(payload.amount)),"total_minor":-minor(abs(payload.amount)),"balance_due_minor":0}
            if payload.invoice_type=="credit" else
            await compute_invoice(payload.amount,payload.tax_percent,payload.discount_amount,payload.credit_amount))
    now=datetime.now(timezone.utc).date(); iid=gen_id("pbinv")
    doc={"platform_invoice_id":iid,"invoice_number":await next_invoice_number(now),**payload.model_dump(exclude={"amount","tax_percent","discount_amount","credit_amount"}),
         **totals,"paid_minor":0,"status":"credit" if payload.invoice_type=="credit" else "open","issued_on":now.isoformat(),"due_on":iso_day(payload.due_on,now+timedelta(days=15)).isoformat(),"created_at":utcnow()}
    await db.platform_billing_invoices.insert_one(doc.copy()); await audit(user,"platform_invoice_create","platform_invoice",iid,clinic_id=payload.clinic_id); return doc

@router.get("/invoices")
async def list_invoices(clinic_id:Optional[str]=None,status:Optional[str]=None,user=Depends(require_role("super_admin"))):
    flt={};
    if clinic_id: flt["clinic_id"]=clinic_id
    if status: flt["status"]=status
    return await db.platform_billing_invoices.find(flt,{"_id":0}).sort("created_at",-1).to_list(1000)

@router.post("/invoices/{invoice_id}/payments")
async def record_payment(invoice_id:str,payload:PaymentIn,user=Depends(require_role("super_admin"))):
    inv=await db.platform_billing_invoices.find_one({"platform_invoice_id":invoice_id},{"_id":0})
    if not inv: raise HTTPException(404,"Platform invoice not found")
    reference_key=f'{inv["clinic_id"]}:{payload.reference}'
    payment={"platform_payment_id":gen_id("pbpay"),"invoice_id":invoice_id,"clinic_id":inv["clinic_id"],"reference_key":reference_key,
             **payload.model_dump(exclude={"amount"}),"amount_minor":minor(payload.amount),"currency":inv.get("currency","INR"),"recorded_at":utcnow(),"recorded_by":user["user_id"]}
    try:
        result=await db.platform_billing_payments.update_one({"reference_key":reference_key},{"$setOnInsert":payment},upsert=True)
    except DuplicateKeyError:
        raise HTTPException(409,"Payment reference already recorded")
    if not result.upserted_id: raise HTTPException(409,"Payment reference already recorded")
    amount_minor=minor(payload.amount)
    allocation=await db.platform_billing_invoices.update_one(
        {"platform_invoice_id":invoice_id,"balance_due_minor":{"$gte":amount_minor},"status":{"$in":["open","partially_paid","overdue"]}},
        {"$inc":{"paid_minor":amount_minor,"balance_due_minor":-amount_minor},"$set":{"status":"partially_paid"}})
    if not allocation.modified_count:
        await db.platform_billing_payments.delete_one({"platform_payment_id":payment["platform_payment_id"]})
        raise HTTPException(409,"Payment exceeds the available invoice balance")
    updated=await db.platform_billing_invoices.find_one({"platform_invoice_id":invoice_id},{"_id":0,"balance_due_minor":1})
    if updated.get("balance_due_minor")==0:
        await db.platform_billing_invoices.update_one({"platform_invoice_id":invoice_id,"balance_due_minor":0},{"$set":{"status":"paid"}})
    await audit(user,"platform_payment_record","platform_payment",payment["platform_payment_id"],{"invoice_id":invoice_id,"reference":payload.reference},inv["clinic_id"]); return payment

@router.post("/payments/{payment_id}/refunds")
async def refund(payment_id:str,payload:RefundIn,user=Depends(require_role("super_admin"))):
    pay=await db.platform_billing_payments.find_one({"platform_payment_id":payment_id},{"_id":0})
    if not pay: raise HTTPException(404,"Payment not found")
    amount_minor=minor(payload.amount); reference_key=f'{pay["clinic_id"]}:{payload.reference}'
    doc={"refund_id":gen_id("pbref"),"payment_id":payment_id,"invoice_id":pay["invoice_id"],"clinic_id":pay["clinic_id"],
         **payload.model_dump(exclude={"amount"}),"reference_key":reference_key,"amount_minor":amount_minor,"currency":pay.get("currency","INR"),
         "mode":"offline_record_only","provider_status":"not_applicable","status":"allocating","created_at":utcnow(),"created_by":user["user_id"]}
    try:
        claimed=await db.platform_billing_refunds.update_one({"reference_key":reference_key},{"$setOnInsert":doc},upsert=True)
    except DuplicateKeyError:
        raise HTTPException(409,"Refund reference already recorded")
    if not claimed.upserted_id: raise HTTPException(409,"Refund reference already recorded")
    reservation=await db.platform_billing_payments.update_one(
        {"platform_payment_id":payment_id,"$expr":{"$lte":[{"$add":[{"$ifNull":["$refunded_minor",0]},amount_minor]},"$amount_minor"]}},
        {"$inc":{"refunded_minor":amount_minor}})
    if not reservation.modified_count:
        await db.platform_billing_refunds.delete_one({"refund_id":doc["refund_id"],"status":"allocating"})
        raise HTTPException(409,"Refund exceeds offline payment")
    reversal=await db.platform_billing_invoices.update_one(
        {"platform_invoice_id":pay["invoice_id"],"paid_minor":{"$gte":amount_minor}},
        {"$inc":{"paid_minor":-amount_minor,"balance_due_minor":amount_minor},"$set":{"status":"partially_paid"}})
    if not reversal.modified_count:
        await db.platform_billing_payments.update_one({"platform_payment_id":payment_id,"refunded_minor":{"$gte":amount_minor}},{"$inc":{"refunded_minor":-amount_minor}})
        await db.platform_billing_refunds.delete_one({"refund_id":doc["refund_id"],"status":"allocating"})
        raise HTTPException(409,"Invoice allocation cannot be reversed")
    current=await db.platform_billing_invoices.find_one({"platform_invoice_id":pay["invoice_id"]},{"_id":0,"paid_minor":1})
    if current.get("paid_minor")==0:
        await db.platform_billing_invoices.update_one({"platform_invoice_id":pay["invoice_id"],"paid_minor":0},{"$set":{"status":"open"}})
    await db.platform_billing_refunds.update_one({"refund_id":doc["refund_id"],"status":"allocating"},{"$set":{"status":"recorded","recorded_at":utcnow()}})
    doc["status"]="recorded"; doc["recorded_at"]=utcnow()
    await audit(user,"platform_offline_refund_record","platform_refund",doc["refund_id"],{"provider_limitation":"No automatic provider refund is attempted"},pay["clinic_id"]); return doc

@router.post("/subscriptions/{subscription_id}/change-plan")
async def change_plan(subscription_id:str,payload:PlanChangeIn,user=Depends(require_role("super_admin"))):
    sub=await db.platform_billing_subscriptions.find_one({"subscription_id":subscription_id},{"_id":0}); package=await db.platform_billing_packages.find_one({"package_id":payload.package_id,"active":True},{"_id":0})
    if not sub or not package: raise HTTPException(404,"Subscription or package not found")
    effective=iso_day(payload.effective_on,datetime.now(timezone.utc).date())
    latest=await db.platform_billing_invoices.find_one({"subscription_id":subscription_id,"invoice_type":"subscription"},{"_id":0},sort=[("period_end",-1)])
    period_start=iso_day((latest or {}).get("period_start"),iso_day(sub.get("starts_on"),effective))
    period_end=iso_day((latest or {}).get("period_end"),iso_day(sub.get("next_invoice_on"),effective))
    if period_end <= period_start: period_end=add_months(period_start,12 if sub["billing_cycle"]=="yearly" else 1)
    cycle_days=max((period_end-period_start).days,1); remaining=max((period_end-max(effective,period_start)).days,0)
    old=await db.platform_billing_packages.find_one({"package_id":sub["package_id"]},{"_id":0}); field=f'{sub["billing_cycle"]}_minor'
    proration=money((Decimal(package[field]-old.get(field,0))/100) * Decimal(remaining) / Decimal(cycle_days))
    await db.platform_billing_subscriptions.update_one({"subscription_id":subscription_id,"package_id":sub["package_id"]},{"$set":{"package_id":payload.package_id},"$push":{"plan_history":{"from":sub["package_id"],"to":payload.package_id,"effective_on":effective.isoformat(),"proration_minor":minor(proration),"currency":"INR","at":utcnow()}}})
    if proration:
        await manual_invoice(InvoiceIn(clinic_id=sub["clinic_id"],invoice_type="adjustment" if proration>0 else "credit",description="Plan change proration",amount=float(abs(proration)),credit_amount=float(abs(proration)) if proration < 0 else 0),user)
    await audit(user,"platform_plan_change","platform_subscription",subscription_id,{"proration_minor":minor(proration)},sub["clinic_id"]); return {"ok":True,"proration_minor":minor(proration),"currency":"INR"}

@router.post("/reminders/run")
async def reminders(user=Depends(require_role("super_admin"))):
    today=datetime.now(timezone.utc).date().isoformat(); changed=0
    async for inv in db.platform_billing_invoices.find({"status":{"$in":["open","partially_paid"]},"due_on":{"$lt":today}},{"_id":0}):
        result=await db.platform_billing_invoices.update_one({"platform_invoice_id":inv["platform_invoice_id"],"status":inv["status"]},{"$set":{"status":"overdue"},"$push":{"reminders":{"type":"overdue","at":utcnow(),"by":user["user_id"]}}})
        changed += result.modified_count
    await audit(user,"platform_overdue_reminders_run","platform_billing_job",today,{"changed":changed}); return {"overdue":changed}

async def ensure_platform_billing_indexes():
    await db.platform_billing_invoices.create_index("idempotency_key",unique=True,sparse=True)
    await db.platform_billing_invoices.create_index("invoice_number",unique=True)
    await db.platform_billing_payments.create_index("reference_key",unique=True)
    await db.platform_billing_refunds.create_index("reference_key",unique=True)
    await db.platform_billing_subscriptions.create_index([("clinic_id",1),("status",1)])
