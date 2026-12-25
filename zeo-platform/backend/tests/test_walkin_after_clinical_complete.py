"""Regression: a clinically-complete visit must not swallow a new walk-in."""
import asyncio
import pytest
from zoneinfo import ZoneInfo

from routes import visit_routes


class FakeCollection:
    def __init__(self, rows):
        self.rows = rows

    async def find_one(self, query, projection=None):
        def matches(row, key, expected):
            if isinstance(expected, dict) and "$in" in expected:
                return row.get(key) in expected["$in"]
            if isinstance(expected, dict) and "$nin" in expected:
                return row.get(key) not in expected["$nin"]
            if isinstance(expected, dict) and "$ne" in expected:
                return row.get(key) != expected["$ne"]
            return row.get(key) == expected
        for row in self.rows:
            if all(matches(row, key, value) for key, value in query.items()):
                return {key: value for key, value in row.items() if key != "_id"}
        return None

    async def insert_one(self, row):
        self.rows.append(dict(row))


class FakeDb:
    def __init__(self):
        self.visits = FakeCollection([{
            "visit_id": "visit_completed", "clinic_id": "clinic_a", "patient_id": "patient_a",
            "doctor_id": "doctor_a", "source": "walk_in", "state": "clinical_complete",
        }])
        self.patients = FakeCollection([{"patient_id": "patient_a", "clinic_id": "clinic_a", "status": "Active"}])
        self.doctors = FakeCollection([{"doctor_id": "doctor_a", "clinic_id": "clinic_a", "status": "active"}])
        self.services = FakeCollection([])


def test_new_walkin_is_created_after_same_day_clinical_completion(monkeypatch):
    async def run_scenario():
        fake_db = FakeDb()
        monkeypatch.setattr(visit_routes, "db", fake_db)
        monkeypatch.setattr(visit_routes, "_validate_scope", lambda user, doctor_id=None: _async_value(None))
        monkeypatch.setattr(visit_routes, "_clinic_timezone", lambda clinic_id: _async_value(ZoneInfo("Asia/Kolkata")))
        monkeypatch.setattr(visit_routes, "_next_queue_number", lambda clinic_id, visit_date, doctor_id: _async_value(12))
        monkeypatch.setattr(visit_routes, "log_audit", lambda **kwargs: _async_value(None))

        created = await visit_routes.register_walk_in(
            visit_routes.WalkInInput(patient_id="patient_a", doctor_id="doctor_a", visit_reason="New complaint"),
            user={"user_id": "user_a", "role": "receptionist", "clinic_id": "clinic_a"},
        )

        assert created["visit_id"] != "visit_completed"
        assert created["state"] == "waiting"
        assert len(fake_db.visits.rows) == 2

    asyncio.run(run_scenario())


async def _async_value(value):
    return value


@pytest.mark.parametrize("state", ["waiting", "checked_in", "in_consultation"])
def test_repeat_active_walkin_returns_same_id_without_inserting(monkeypatch, state):
    async def run_scenario():
        fake_db = FakeDb()
        fake_db.visits.rows[0]["state"] = state
        monkeypatch.setattr(visit_routes, "db", fake_db)
        monkeypatch.setattr(visit_routes, "_validate_scope", lambda *args: _async_value(None))
        payload = visit_routes.WalkInInput(patient_id="patient_a", doctor_id="doctor_a")
        user = {"user_id": "user_a", "role": "receptionist", "clinic_id": "clinic_a"}
        first = await visit_routes.register_walk_in(payload, user)
        second = await visit_routes.register_walk_in(payload, user)
        assert first["visit_id"] == second["visit_id"] == "visit_completed"
        assert len(fake_db.visits.rows) == 1
    asyncio.run(run_scenario())
