"""Disposable production acceptance for privileged Super Admin mutation journeys."""
import json
import os
import uuid

import requests

BASE = os.getenv("MEDIGENIE_LIVE_BASE", "https://api.medigenie.in").rstrip("/")
SUPER_EMAIL = os.getenv("MEDIGENIE_SUPERADMIN_EMAIL", "superadmin1@medigenie.in")
SUPER_PASSWORD = os.environ["MEDIGENIE_SUPERADMIN_PASSWORD"]
DEST_EMAIL = os.getenv("MEDIGENIE_QA_DEST_EMAIL", "mnjgroup31@gmail.com")
DEST_PHONE = os.getenv("MEDIGENIE_QA_DEST_PHONE", "9995663874")


def call(method, path, token=None, expected=(200,), **kwargs):
    headers = kwargs.pop("headers", {})
    if token:
        headers["Authorization"] = f"Bearer {token}"
    response = requests.request(method, BASE + path, headers=headers, timeout=30, **kwargs)
    if response.status_code not in expected:
        raise RuntimeError(f"{method} {path}: {response.status_code} {response.text[:800]}")
    return response


def main():
    suffix = uuid.uuid4().hex[:10]
    admin_email = f"mnjgroup31+medigenie-qa-{suffix}@gmail.com" if DEST_EMAIL == "mnjgroup31@gmail.com" else DEST_EMAIL
    admin_password = f"QA-Activate-{suffix}!Aa9"
    super_login = call("POST", "/api/auth/login", json={"email": SUPER_EMAIL, "password": SUPER_PASSWORD}).json()
    token = super_login["token"]
    plans = call("GET", "/api/admin/plans", token).json()
    active_plans = [plan for plan in plans if plan.get("status") == "active"]
    if not active_plans:
        raise RuntimeError("No active plan exists for clinic approval")
    first_plan = active_plans[0]

    application = call("POST", "/api/auth/register-clinic", json={
        "clinic_name": f"DEMO QA Super Admin Clinic {suffix}",
        "clinic_slug": f"demo-qa-superadmin-{suffix}",
        "admin_name": "DEMO QA Disposable Admin",
        "admin_email": admin_email,
        "admin_phone": DEST_PHONE,
        "admin_password": "NotPersisted-Registration-Password!1",
    }).json()
    application_id = application["application_id"]
    call("POST", f"/api/admin/clinic-applications/{application_id}/transition", token,
         json={"status": "under_review", "reason": "Authorized production QA review"})
    call("POST", f"/api/admin/clinic-applications/{application_id}/review", token, json={
        "plan_id": first_plan["plan_id"], "billing_cycle": "monthly", "payment_status": "trial",
        "amount": 0, "notes": "Authorized disposable production QA clinic",
    })
    call("POST", f"/api/admin/clinic-applications/{application_id}/transition", token,
         json={"status": "approved", "reason": "Authorized QA approval"})
    activated = call("POST", f"/api/admin/clinic-applications/{application_id}/transition", token,
                     json={"status": "active", "reason": "Authorized QA activation"}).json()
    call("POST", "/api/auth/activate-clinic-admin", json={"token": activated["activation_token"], "password": admin_password})
    application_detail = call("GET", f"/api/admin/clinic-applications/{application_id}", token).json()
    clinic_id = application_detail["clinic_id"]
    admin_user_id = application_detail["admin_user_id"]

    changed_plan_id = first_plan["plan_id"]
    if len(active_plans) > 1:
        changed_plan_id = active_plans[1]["plan_id"]
        call("POST", f"/api/subscriptions/clinic/{clinic_id}/change-plan", token,
             json={"plan_id": changed_plan_id, "start_trial": False, "reason": "Authorized QA plan change", "notes": "Authorized QA plan change"})
        call("POST", f"/api/subscriptions/clinic/{clinic_id}/change-plan", token,
             json={"plan_id": first_plan["plan_id"], "start_trial": False, "reason": "Authorized QA plan restoration", "notes": "Authorized QA plan restoration"})

    impersonation = call("POST", "/api/admin/impersonate/start", token, json={
        "impersonated_user_id": admin_user_id, "reason": "Authorized production QA impersonation acceptance",
    }).json()
    me = call("GET", "/api/auth/me", token).json()
    if me.get("impersonated_by") != super_login["user"]["user_id"]:
        raise RuntimeError("Impersonation context was not applied")
    call("POST", "/api/admin/impersonate/stop", token)

    for action in ("deactivate", "activate", "reset_password"):
        outcome = call("POST", "/api/rbac/users/bulk", token, json={
            "user_ids": [admin_user_id], "action": action, "reason": "Authorized production QA account lifecycle",
        }).json()
        if admin_user_id not in outcome.get("ok", []):
            raise RuntimeError(f"User action {action} failed: {outcome}")

    invoice = call("POST", "/api/admin/platform-billing/invoices", token, json={
        "clinic_id": clinic_id, "invoice_type": "setup", "description": "DEMO QA platform acceptance",
        "amount": 100, "tax_percent": 18,
    }).json()
    payment = call("POST", f"/api/admin/platform-billing/invoices/{invoice['platform_invoice_id']}/payments", token, json={
        "amount": 118, "method": "bank_transfer", "reference": f"DEMO-QA-{suffix}",
    }).json()

    result = {
        "application_id": application_id, "clinic_id": clinic_id, "clinic_admin_user_id": admin_user_id,
        "clinic_admin_email": admin_email, "initial_plan_id": first_plan["plan_id"],
        "changed_plan_id": changed_plan_id, "impersonation_id": impersonation["impersonation_id"],
        "platform_invoice_id": invoice["platform_invoice_id"], "platform_payment_id": payment["platform_payment_id"],
        "user_lifecycle": ["deactivated", "activated", "password_reset"],
    }
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
