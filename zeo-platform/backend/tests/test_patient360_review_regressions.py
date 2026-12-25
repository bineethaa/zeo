"""Patient portal linked-clinic reads and terminal appointment regressions."""
import asyncio
import re
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import FastAPI

import auth
import permissions
from routes import patients_module_routes as routes


def matches(row, query):
    for key, expected in query.items():
        if key == "$or":
            if not any(matches(row, clause) for clause in expected):
                return False
        elif isinstance(expected, dict):
            value = row.get(key)
            for op, operand in expected.items():
                if op == "$in" and value not in operand: return False
                if op == "$nin" and value in operand: return False
                if op == "$gte" and (value is None or value < operand): return False
                if op == "$regex" and not re.search(operand, str(value or ""), re.I if "i" in expected.get("$options", "") else 0): return False
                if op == "$exists" and (key in row) != operand: return False
        elif row.get(key) != expected:
            return False
    return True


class Cursor:
    def __init__(self, rows): self.rows = deepcopy(rows)
    def sort(self, field, direction):
        self.rows.sort(key=lambda row: str(row.get(field) or ""), reverse=direction < 0)
        return self
    def limit(self, count):
        self.rows = self.rows[:count]
        return self
    async def to_list(self, count): return self.rows if count is None else self.rows[:count]


class Collection:
    def __init__(self, rows=()): self.rows = list(rows)
    def find(self, query, projection=None):
        rows = [deepcopy(row) for row in self.rows if matches(row, query)]
        if projection:
            included = {key for key, value in projection.items() if value}
            rows = [{key: value for key, value in row.items() if (key in included if included else projection.get(key) != 0)} for row in rows]
        return Cursor(rows)
    async def find_one(self, query, *args, sort=None):
        cursor = self.find(query)
        for field, direction in reversed(sort or []): cursor.sort(field, direction)
        rows = await cursor.to_list(1)
        return rows[0] if rows else None
    async def count_documents(self, query): return len(await self.find(query).to_list(None))


PATIENTS = [
    {"patient_id": "pa", "clinic_id": "a", "user_id": "patient", "name": "Synthetic Patient"},
    {"patient_id": "pb", "clinic_id": "b", "user_id": "patient"},
    {"patient_id": "foreign", "clinic_id": "b", "user_id": "someone_else"},
    {"patient_id": "archived", "clinic_id": "c", "user_id": "patient", "deleted_at": "2026-01-01"},
]
PATIENT_USER = {"role": "patient", "user_id": "patient", "clinic_id": "a"}


@pytest.fixture
def document_env(monkeypatch, tmp_path):
    docs = []
    for name, pid, cid, visibility, deleted in [
        ("own_a", "pa", "a", "patient_visible", None),
        ("own_b", "pb", "b", "patient_visible", None),
        ("internal", "pb", "b", "internal", None),
        ("clinical", "pb", "b", "clinical", None),
        ("foreign", "foreign", "b", "patient_visible", None),
        ("deleted", "pb", "b", "patient_visible", "2026-01-01"),
        ("archived", "archived", "c", "patient_visible", None),
    ]:
        path = tmp_path / f"{name}.txt"
        path.write_text(f"Synthetic {name}")
        docs.append(dict(id=name, patient_id=pid, clinic_id=cid, visibility=visibility,
                         deleted_at=deleted, file_path=str(path), mime_type="text/plain"))
    fake = SimpleNamespace(patients=Collection(PATIENTS), patient_documents=Collection(docs), users=Collection())
    monkeypatch.setattr(routes, "db", fake)
    monkeypatch.setattr(routes, "DOCUMENT_ROOT", tmp_path)
    monkeypatch.setattr(permissions, "get_effective_permissions", AsyncMock(return_value=set(permissions.all_permission_slugs())))
    app = FastAPI()
    app.include_router(routes.router)
    app.dependency_overrides[auth.get_current_user] = lambda: PATIENT_USER
    return app, fake


def test_all_listed_patient_documents_download_via_http(document_env):
    app, _ = document_env
    async def run():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            listed = await client.get("/api/clinic/patients-x/me/documents")
            assert listed.status_code == 200
            assert {doc["id"] for doc in listed.json()} == {"own_a", "own_b"}
            for doc in listed.json():
                assert "file_path" not in doc
                response = await client.get(f"/api/clinic/patients-x/me/documents/{doc['id']}/download")
                assert response.status_code == 200
                assert response.text == f"Synthetic {doc['id']}"
    asyncio.run(run())


@pytest.mark.parametrize("document_id", ["internal", "clinical", "foreign", "deleted", "archived", "missing"])
def test_portal_document_download_denies_inaccessible_records(document_env, document_id):
    app, _ = document_env
    async def run():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            response = await client.get(f"/api/clinic/patients-x/me/documents/{document_id}/download")
            assert response.status_code == 404
    asyncio.run(run())


def test_staff_document_download_remains_branch_scoped(document_env):
    app, _ = document_env
    app.dependency_overrides[auth.get_current_user] = lambda: {"role": "clinic_admin", "user_id": "staff", "clinic_id": "a"}
    async def run():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            assert (await client.get("/api/clinic/patients-x/pa/documents/own_a/download")).status_code == 200
            assert (await client.get("/api/clinic/patients-x/pb/documents/own_b/download")).status_code == 404
    asyncio.run(run())


@pytest.mark.parametrize("status", ["Rescheduled", "Expired", "Completed", "Cancelled", "Canceled", "No Show", "Deleted", "no_show", "rescheduled", "Unknown"])
@pytest.mark.parametrize("replacement_day", ["01", "03"])
def test_next_appointment_ignores_terminal_and_unknown_statuses(monkeypatch, status, replacement_day):
    original = dict(appointment_id="old", patient_id="pa", clinic_id="a", status=status,
                    appointment_datetime="2099-01-02T10:00:00+00:00")
    replacement = {**original, "appointment_id": "new", "status": "Scheduled",
                   "appointment_datetime": f"2099-01-{replacement_day}T10:00:00+00:00"}
    fake = SimpleNamespace(patients=Collection(PATIENTS), appointments=Collection([original, replacement]),
                           followups=Collection(), visits=Collection())
    monkeypatch.setattr(routes, "db", fake)
    monkeypatch.setattr(routes, "has_permission", AsyncMock(return_value=False))
    user = {"role": "receptionist", "user_id": "staff", "clinic_id": "a"}
    result = asyncio.run(routes.get_patient_clinical_summary("pa", user))
    assert result["next_appointment"]["appointment_id"] == "new"


@pytest.mark.parametrize("role", ["patient", "clinic_admin"])
def test_read_scope_does_not_cross_patient_clinic_pairs(monkeypatch, role):
    monkeypatch.setattr(routes, "db", SimpleNamespace(patients=Collection(PATIENTS)))
    user = {**PATIENT_USER, "role": role}
    _, _, scope = asyncio.run(routes.resolve_patient_read_scope("pa", user))
    assert matches({"patient_id": "pa", "clinic_id": "a"}, scope)
    assert matches({"patient_id": "pb", "clinic_id": "b"}, scope) == (role == "patient")
    for row in [{"patient_id": "pa", "clinic_id": "b"}, {"patient_id": "foreign", "clinic_id": "b"}, {"patient_id": "archived", "clinic_id": "c"}]:
        assert not matches(row, scope)
