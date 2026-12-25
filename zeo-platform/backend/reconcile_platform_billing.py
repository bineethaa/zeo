"""Detect Phase 6 ledger drift. Dry-run by default; --apply repairs invoice aggregates."""
import argparse, asyncio
from db import db

async def reconcile(apply=False):
    drift=[]
    async for inv in db.platform_billing_invoices.find({}, {"_id":0}):
        paid=0; refunded=0
        async for p in db.platform_billing_payments.find({"invoice_id":inv["platform_invoice_id"]},{"_id":0}):
            paid+=p.get("amount_minor",0); refunded+=p.get("refunded_minor",0)
        net=max(paid-refunded,0); balance=max(inv.get("total_minor",0)-net,0)
        status="paid" if balance==0 else "open" if net==0 else "partially_paid"
        expected={"paid_minor":net,"balance_due_minor":balance,"status":status}
        if any(inv.get(k)!=v for k,v in expected.items()):
            drift.append({"invoice_id":inv["platform_invoice_id"],"expected":expected})
            if apply: await db.platform_billing_invoices.update_one({"platform_invoice_id":inv["platform_invoice_id"]},{"$set":expected})
    return {"drift_count":len(drift),"applied":apply,"rows":drift}
if __name__=="__main__":
    args=argparse.ArgumentParser();args.add_argument("--apply",action="store_true");opt=args.parse_args();print(asyncio.run(reconcile(opt.apply)))
