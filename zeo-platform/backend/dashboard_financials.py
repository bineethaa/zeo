"""Payment-date-based dashboard totals in canonical minor units."""
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from routes.clinic_reports_routes import _money


def clinic_days(clinic, now=None):
    try: tz = ZoneInfo(clinic.get("timezone") or "Asia/Kolkata")
    except ZoneInfoNotFoundError: tz = ZoneInfo("UTC")
    local = (now or datetime.now(timezone.utc)).astimezone(tz)
    start = datetime.combine(local.date(), time.min, tz)
    return local, start.astimezone(timezone.utc), (start + timedelta(days=1)).astimezone(timezone.utc)


async def dashboard_money(database, cid, clinic):
    local, start, end = clinic_days(clinic)
    month = start.astimezone(local.tzinfo).replace(day=1).astimezone(timezone.utc)
    currency = str(clinic.get("currency") or "INR").upper()
    scale = 1 if currency in {"BIF", "CLP", "DJF", "GNF", "ISK", "JPY", "KMF", "KRW", "PYG", "RWF", "UGX", "VND", "VUV", "XAF", "XOF", "XPF"} else 100
    def amount(key, legacy):
        return {"$ifNull": ["$"+key, {"$round": [{"$multiply": [{"$ifNull": ["$"+legacy, 0]}, scale]}, 0]}]}
    async def collected(collection, field):
        value = amount("amount_minor", "amount")
        dt = {"$convert": {"input": "$"+field, "to": "date", "onError": None, "onNull": None}}
        rows = await collection.aggregate([
            {"$match": {"clinic_id": cid, "status": {"$in": ["Success", "success", "Completed", "completed"]}}},
            {"$match": {"$expr": {"$and": [{"$gte": [dt, month]}, {"$lt": [dt, end]}]}}},
            {"$group": {"_id": None, "month": {"$sum": value}, "today": {"$sum": {"$cond": [{"$gte": [dt, start]}, value, 0]}}}},
        ]).to_list(1)
        return rows[0] if rows else {"today": 0, "month": 0}
    payments = await collected(database.payments, "payment_date")
    refunds = await collected(database.payment_refunds, "refunded_at")
    balances = await database.invoices.aggregate([
        {"$match": {"clinic_id": cid, "status": {"$nin": ["Draft", "draft", "Cancelled", "cancelled"]}}},
        {"$project": {"balance": amount("balance_minor", "balance_amount")}},
        {"$match": {"balance": {"$gt": 0}}},
        {"$group": {"_id": None, "amount": {"$sum": "$balance"}, "count": {"$sum": 1}}},
    ]).to_list(1)
    pending = balances[0] if balances else {"amount": 0, "count": 0}
    return {"today": _money(payments["today"]-refunds["today"], currency),
            "month": _money(payments["month"]-refunds["month"], currency),
            "pending": _money(pending["amount"], currency), "count": pending["count"]}
