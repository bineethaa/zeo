"""Stabilization Phase 6: canonical service categories and branch-safe validation."""
import os
import uuid

import requests
from pymongo import MongoClient

API = os.environ.get("REACT_APP_BACKEND_URL", "http://localhost:8001").rstrip("/") + "/api"
PASSWORD = os.environ.get("TEST_USER_PASSWORD", "MediGenie@Test2026!")


def test_category_archive_moves_services_to_uncategorized_and_restores_category():
    login = requests.post(f"{API}/auth/login", json={"email": "clinicadmin1@medigenie.in", "password": PASSWORD}, timeout=15)
    assert login.status_code == 200, login.text
    headers = {"Authorization": f"Bearer {login.json()['token']}"}
    client = MongoClient(os.environ.get("MONGO_URL", "mongodb://localhost:27017"))
    db = client[os.environ.get("DB_NAME", "medigenie")]
    suffix = uuid.uuid4().hex[:10]
    category_id = service_id = None
    try:
        category = requests.post(f"{API}/clinic/service-categories", headers=headers,
            json={"name": f"QA Phase6 {suffix}"}, timeout=15)
        assert category.status_code == 200, category.text
        category_id = category.json()["category_id"]
        duplicate = requests.post(f"{API}/clinic/service-categories", headers=headers,
            json={"name": f"  qa phase6 {suffix}  "}, timeout=15)
        assert duplicate.status_code == 409
        service = requests.post(f"{API}/clinic/services-x", headers=headers,
            json={"name": f"QA Phase6 Service {suffix}", "category_id": category_id,
                  "duration_minutes": 75, "price": 900, "service_mode": "hybrid"}, timeout=15)
        assert service.status_code == 200, service.text
        service_id = service.json()["service_id"]
        assert service.json()["category_id"] == category_id
        invalid = requests.patch(f"{API}/clinic/services-x/{service_id}", headers=headers,
                                 json={"duration_minutes": 0}, timeout=15)
        assert invalid.status_code == 422
        archived = requests.delete(f"{API}/clinic/service-categories/{category_id}", headers=headers, timeout=15)
        assert archived.status_code == 200 and archived.json()["services_moved"] == 1
        moved = requests.get(f"{API}/clinic/services-x/{service_id}/detail", headers=headers, timeout=15).json()
        assert moved["category"] == "Uncategorized" and moved["category_id"] != category_id
        restored = requests.post(f"{API}/clinic/service-categories/{category_id}/restore", headers=headers, timeout=15)
        assert restored.status_code == 200
    finally:
        if service_id: db.services.delete_many({"service_id": service_id})
        if category_id: db.service_categories.delete_many({"category_id": category_id})
        db.audit_logs.delete_many({"entity_id": {"$in": [x for x in (service_id, category_id) if x]}})
        client.close()


def test_appointment_list_tolerates_legacy_row_without_service_reference():
    login = requests.post(f"{API}/auth/login", json={"email": "clinicadmin1@medigenie.in", "password": PASSWORD}, timeout=15)
    assert login.status_code == 200, login.text
    headers = {"Authorization": f"Bearer {login.json()['token']}"}
    client = MongoClient(os.environ.get("MONGO_URL", "mongodb://localhost:27017"))
    db = client[os.environ.get("DB_NAME", "medigenie")]
    user = db.users.find_one({"email": "clinicadmin1@medigenie.in"})
    appointment_id = f"appt_p6_legacy_{uuid.uuid4().hex[:10]}"
    try:
        db.appointments.insert_one({"appointment_id": appointment_id, "clinic_id": user["clinic_id"],
                                    "status": "Scheduled", "appointment_datetime": "2099-01-01T09:00:00+00:00"})
        response = requests.get(f"{API}/appointments", headers=headers, timeout=15)
        assert response.status_code == 200, response.text
        row = next(item for item in response.json() if item["appointment_id"] == appointment_id)
        assert row["patient"] is None and row["doctor"] is None and row["service"] is None
    finally:
        db.appointments.delete_many({"appointment_id": appointment_id})
        client.close()
