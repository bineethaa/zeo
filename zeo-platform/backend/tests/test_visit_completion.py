"""Regression coverage for front-desk visit completion."""
import asyncio

import pytest
from fastapi import HTTPException

from routes import visit_routes


class Result:
    def __init__(self, row):
        self.row = row


class Collection:
    def __init__(self, rows):
        self.rows = rows

    async def find_one(self, query, projection=None):
        row = next((row for row in self.rows if all(row.get(k) == v for k, v in query.items())), None)
        return dict(row) if row else None

    async def find_one_and_update(self, query, update, projection=None, return_document=None):
        row = next((row for row in self.rows if all(row.get(k) == v for k, v in query.items())), None)
        if not row:
            return None
        row.update(update["$set"])
        return dict(row)

    async def update_one(self, query, update):
        row = next((row for row in self.rows if all(row.get(k) == v for k, v in query.items())), None)
        if row:
            row.update(update["$set"])
        return Result(row)


class FakeDb:
    def __init__(self, state="clinical_complete"):
        self.visits = Collection([{
            "visit_id": "visit_a", "clinic_id": "clinic_a", "state": state,
            "appointment_id": "appt_a", "encounter_id": "enc_a",
        }])
        self.appointments = Collection([{
            "appointment_id": "appt_a", "clinic_id": "clinic_a", "status": "Completed",
        }])


def user(role="receptionist"):
    return {"user_id": "user_a", "role": role, "clinic_id": "clinic_a"}


async def allowed_scope(*args, **kwargs):
    return None


async def no_audit(**kwargs):
    return None


def test_reception_can_complete_clinically_completed_visit(monkeypatch):
    async def scenario():
        fake = FakeDb()
        monkeypatch.setattr(visit_routes, "db", fake)
        monkeypatch.setattr(visit_routes, "_validate_scope", allowed_scope)
        monkeypatch.setattr(visit_routes, "log_audit", no_audit)
        completed = await visit_routes.complete_visit("visit_a", user())
        assert completed["state"] == "visit_complete"
        assert completed["visit_completed_by"] == "user_a"
        assert fake.appointments.rows[0]["status"] == "Completed"

    asyncio.run(scenario())


def test_completion_is_idempotent(monkeypatch):
    async def scenario():
        fake = FakeDb("visit_complete")
        monkeypatch.setattr(visit_routes, "db", fake)
        monkeypatch.setattr(visit_routes, "_validate_scope", allowed_scope)
        completed = await visit_routes.complete_visit("visit_a", user("clinic_admin"))
        assert completed["state"] == "visit_complete"

    asyncio.run(scenario())


def test_doctor_cannot_operationally_complete_visit(monkeypatch):
    async def scenario():
        monkeypatch.setattr(visit_routes, "_validate_scope", allowed_scope)
        with pytest.raises(HTTPException) as exc:
            await visit_routes.complete_visit("visit_a", user("doctor"))
        assert exc.value.status_code == 403

    asyncio.run(scenario())


def test_visit_requires_clinical_completion(monkeypatch):
    async def scenario():
        fake = FakeDb("waiting")
        monkeypatch.setattr(visit_routes, "db", fake)
        monkeypatch.setattr(visit_routes, "_validate_scope", allowed_scope)
        with pytest.raises(HTTPException) as exc:
            await visit_routes.complete_visit("visit_a", user())
        assert exc.value.status_code == 409

    asyncio.run(scenario())
