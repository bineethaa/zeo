import asyncio
from datetime import datetime, timezone

import appointment_lifecycle
import calendar_sync_worker
from routes import services_module_routes


class Result:
    def __init__(self, modified_count=0):
        self.modified_count = modified_count


def matches(row, query):
    for key, expected in query.items():
        actual = row.get(key)
        if isinstance(expected, dict) and "$in" in expected:
            if actual not in expected["$in"]:
                return False
        elif actual != expected:
            return False
    return True


class Cursor:
    def __init__(self, rows):
        self.rows = [dict(row) for row in rows]

    async def to_list(self, _limit):
        return self.rows


class Collection:
    def __init__(self, rows=None):
        self.rows = [dict(row) for row in (rows or [])]

    async def find_one(self, query, projection=None):
        return next((dict(row) for row in self.rows if matches(row, query)), None)

    def find(self, query, projection=None):
        return Cursor(row for row in self.rows if matches(row, query))

    async def update_one(self, query, update):
        for row in self.rows:
            if matches(row, query):
                row.update(update.get("$set", {}))
                return Result(1)
        return Result(0)

    async def insert_one(self, row):
        self.rows.append(dict(row))


class FakeDb:
    def __init__(self):
        self.doctor_services = Collection()
        self.services = Collection()
        self.clinics = Collection()
        self.appointments = Collection()
        self.audit_logs = Collection()


def test_doctor_service_custom_fee_falls_back_to_service_price(monkeypatch):
    fake = FakeDb()
    fake.services.rows.append({"clinic_id": "clinic", "service_id": "service", "price": 700})
    monkeypatch.setattr(services_module_routes, "db", fake)

    fallback = asyncio.run(services_module_routes.resolve_price("clinic", "doctor", "service"))
    assert fallback == {"amount": 700.0, "source": "service_price"}

    fake.doctor_services.rows.append({
        "clinic_id": "clinic", "doctor_id": "doctor", "service_id": "service",
        "status": "active", "custom_fee": 900,
    })
    custom = asyncio.run(services_module_routes.resolve_price("clinic", "doctor", "service"))
    assert custom == {"amount": 900.0, "source": "doctor_service_custom_fee"}


def test_only_unattended_appointments_before_the_local_day_are_expired(monkeypatch):
    fake = FakeDb()
    fake.clinics.rows.append({"clinic_id": "clinic", "status": "active", "timezone": "Asia/Kolkata"})
    fake.appointments.rows.extend([
        {"appointment_id": "past", "clinic_id": "clinic", "status": "Confirmed",
         "appointment_datetime": "2026-08-30T10:00:00+05:30"},
        {"appointment_id": "today", "clinic_id": "clinic", "status": "Scheduled",
         "appointment_datetime": "2026-08-31T09:00:00+05:30"},
        {"appointment_id": "checked-in", "clinic_id": "clinic", "status": "Checked In",
         "appointment_datetime": "2026-08-30T09:00:00+05:30"},
    ])
    monkeypatch.setattr(appointment_lifecycle, "db", fake)
    async def skip_calendar_sync(*_args, **_kwargs):
        return "job"
    monkeypatch.setattr(calendar_sync_worker, "enqueue_calendar_sync", skip_calendar_sync)

    count = asyncio.run(appointment_lifecycle.expire_past_appointments(
        datetime(2026, 8, 31, 3, 0, tzinfo=timezone.utc)
    ))

    assert count == 1
    states = {row["appointment_id"]: row["status"] for row in fake.appointments.rows}
    assert states == {"past": "Expired", "today": "Scheduled", "checked-in": "Checked In"}
    assert fake.audit_logs.rows[0]["action"] == "appointment_auto_expired"
