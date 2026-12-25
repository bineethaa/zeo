"""Verify production provider behavior without storing or inventing credentials."""
import json
import os

import requests

BASE = os.getenv("MEDIGENIE_LIVE_BASE", "https://api.medigenie.in").rstrip("/")
SUPER_EMAIL = os.getenv("MEDIGENIE_SUPERADMIN_EMAIL", "superadmin1@medigenie.in")
SUPER_PASSWORD = os.environ["MEDIGENIE_SUPERADMIN_PASSWORD"]
CLINIC_ID = os.environ["MEDIGENIE_DISPOSABLE_QA_CLINIC_ID"]
ADMIN_USER_ID = os.environ["MEDIGENIE_DISPOSABLE_QA_ADMIN_USER_ID"]
DEST_EMAIL = os.getenv("MEDIGENIE_QA_DEST_EMAIL", "mnjgroup31@gmail.com")
DEST_PHONE = os.getenv("MEDIGENIE_QA_DEST_PHONE", "9995663874")


def request(method, path, token=None, **kwargs):
    headers = kwargs.pop("headers", {})
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return requests.request(method, BASE + path, headers=headers, timeout=30, **kwargs)


def main():
    login = request("POST", "/api/auth/login", json={"email": SUPER_EMAIL, "password": SUPER_PASSWORD})
    login.raise_for_status()
    token = login.json()["token"]
    reset = request("POST", "/api/rbac/users/bulk", token, json={
        "user_ids": [ADMIN_USER_ID], "action": "reset_password",
        "reason": "Authorized direct clinic provider acceptance",
    })
    reset.raise_for_status()
    temporary_password = reset.json()["temp_passwords"][ADMIN_USER_ID]
    users = request("GET", f"/api/rbac/users/{ADMIN_USER_ID}", token)
    users.raise_for_status()
    admin_email = users.json()["user"]["email"]
    clinic_login = request("POST", "/api/auth/login", json={"email": admin_email, "password": temporary_password})
    clinic_login.raise_for_status()
    clinic_token = clinic_login.json()["token"]
    permanent_password = os.environ["MEDIGENIE_DISPOSABLE_QA_NEW_PASSWORD"]
    changed = request("POST", "/api/profile/change-password", clinic_token, json={
        "current_password": temporary_password, "new_password": permanent_password,
    })
    changed.raise_for_status()
    clinic_login = request("POST", "/api/auth/login", json={"email": admin_email, "password": permanent_password})
    clinic_login.raise_for_status()
    clinic_token = clinic_login.json()["token"]
    results = {}
    for channel, recipient in (("email", DEST_EMAIL), ("sms", DEST_PHONE), ("whatsapp", DEST_PHONE)):
        response = request("POST", "/api/integrations/notifications/test-send", clinic_token, json={
            "channel": channel, "recipient": recipient,
            "subject": "MediGenie authorized QA test", "message": "DEMO QA provider delivery acceptance",
        })
        results[channel] = {"http_status": response.status_code, "body": response.json()}

    google = request("POST", "/api/integrations/google/calendar/connect", clinic_token, json={
        "doctor_id": "qa_provider_configuration_probe", "authorization_code": "authorized-qa-probe",
    })
    results["google_oauth"] = {"http_status": google.status_code, "body": google.json()}

    razorpay = request("POST", f"/api/subscriptions/clinic/{CLINIC_ID}/payment/create-order", token, json={
        "amount": 1, "currency": "INR", "idempotency_key": f"qa-provider-probe-{CLINIC_ID}",
    })
    results["razorpay_order"] = {"http_status": razorpay.status_code, "body": razorpay.json()}
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
