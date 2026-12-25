"""Staff APIs must reject portal accounts even with broad granted permissions.

Uses a fake database and ASGI transport only; never contacts a live database.
"""
import asyncio
import json
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
import auth
import permissions
from routes import appointments_module_routes as appointments
from routes import dashboard_routes as dashboards
from routes import appointment_routes as portal_appointments


class EmptyCursor:
    def sort(self, *args): return self
    def limit(self, *args): return self
    async def to_list(self, *args): return []
    def __aiter__(self): return self
    async def __anext__(self): raise StopAsyncIteration


class FakeCollection:
    def __init__(self, reads, name): self.reads, self.name = reads, name
    def find(self, query, *args):
        self.reads.append(query)
        if self.name == "patients" and query == {"user_id": "qa_user"}:
            cursor = EmptyCursor()
            async def own(*args): return [{"patient_id": "own_patient", "clinic_id": "qa_clinic"}]
            cursor.to_list = own
            return cursor
        return EmptyCursor()
    async def find_one(self, query, *args):
        self.reads.append(query)
        if self.name == "patients" and query == {"user_id": "qa_user"}:
            return {"patient_id": "own_patient", "clinic_id": "qa_clinic"}
        return None
    async def count_documents(self, query):
        self.reads.append(query)
        return 0
    def aggregate(self, query):
        self.reads.append(query)
        return EmptyCursor()


class FakeDb:
    def __init__(self): self.reads = []
    def __getattr__(self, name): return FakeCollection(self.reads, name)


def request(monkeypatch, role, path, granted=True, clinic_id="qa_clinic", method="GET", payload=None):
    fake = FakeDb()
    monkeypatch.setattr(appointments, "db", fake)
    monkeypatch.setattr(dashboards, "db", fake)
    monkeypatch.setattr(portal_appointments, "db", fake)
    async def effective(user):
        return set(permissions.all_permission_slugs()) if granted else set()
    monkeypatch.setattr(permissions, "get_effective_permissions", effective)
    app = FastAPI()
    app.include_router(appointments.router)
    app.include_router(dashboards.router)
    app.include_router(portal_appointments.router)
    app.dependency_overrides[auth.get_current_user] = lambda: {
        "user_id": "qa_user", "role": role, "clinic_id": clinic_id,
    }
    async def run():
        messages = []
        route_path, _, query = path.partition("?")
        async def receive(): return {"type": "http.request", "body": json.dumps(payload).encode() if payload is not None else b"", "more_body": False}
        async def send(message): messages.append(message)
        await app({"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
                   "method": method, "scheme": "http", "path": route_path, "raw_path": route_path.encode(),
                   "query_string": query.encode(), "headers": [(b"content-type", b"application/json")], "root_path": "",
                   "server": ("qa.test", 80), "client": ("127.0.0.1", 1)}, receive, send)
        return SimpleNamespace(status_code=next(x["status"] for x in messages if x["type"] == "http.response.start"))
    return asyncio.run(run()), fake


@pytest.mark.parametrize("role", ["patient", "guest"])
@pytest.mark.parametrize("path", [
    "/api/dashboard/clinic", "/api/clinic/appointments-x",
    "/api/clinic/appointments-x/calendar", "/api/clinic/appointments-x/foreign/detail",
])
def test_portal_roles_denied_before_reading_staff_data(monkeypatch, role, path):
    response, fake = request(monkeypatch, role, path)
    assert response.status_code == 403
    assert fake.reads == []


@pytest.mark.parametrize("role", ["clinic_admin", "receptionist", "nurse", "billing_staff", "custom_staff"])
@pytest.mark.parametrize("path", ["/api/dashboard/clinic", "/api/clinic/appointments-x"])
def test_authorized_delegated_staff_still_allowed(monkeypatch, role, path):
    response, fake = request(monkeypatch, role, path)
    assert response.status_code == 200
    assert fake.reads


def test_dashboard_requires_permission_not_only_authentication(monkeypatch):
    response, fake = request(monkeypatch, "nurse", "/api/dashboard/clinic", granted=False)
    assert response.status_code == 403
    assert fake.reads == []


@pytest.mark.parametrize("path", ["/api/dashboard/clinic", "/api/clinic/appointments-x"])
def test_staff_without_clinic_has_no_workspace(monkeypatch, path):
    response, fake = request(monkeypatch, "clinic_admin", path, clinic_id=None)
    assert response.status_code == 403
    assert fake.reads == []


@pytest.mark.parametrize("role", ["patient", "guest"])
@pytest.mark.parametrize("method,path,payload", [
    ("PATCH", "/foreign", {"notes": "synthetic"}),
    ("POST", "/foreign/cancel", {"reason": "synthetic"}),
    ("POST", "/foreign/no-show", {}),
    ("POST", "/foreign/check-in", None),
    ("POST", "/foreign/complete", {}),
    ("POST", "/foreign/reschedule", {"new_datetime": "2099-01-01T09:00:00+00:00"}),
    ("POST", "/bulk", {"appointment_ids": ["foreign"], "action": "cancel"}),
])
def test_portal_cannot_mutate_staff_appointments_even_with_permission(monkeypatch, role, method, path, payload):
    response, fake = request(monkeypatch, role, "/api/clinic/appointments-x" + path, method=method, payload=payload)
    assert response.status_code == 403
    assert fake.reads == []


def test_patient_keeps_own_appointment_api(monkeypatch):
    response, fake = request(monkeypatch, "patient", "/api/appointments")
    assert response.status_code == 200
    assert {"$or": [{"clinic_id": "qa_clinic", "patient_id": "own_patient"}]} in fake.reads


def test_patient_cannot_override_own_profile_filter(monkeypatch):
    response, fake = request(monkeypatch, "patient", "/api/appointments?patient_id=foreign_patient")
    assert response.status_code == 403
    assert fake.reads == [{"user_id": "qa_user"}]
