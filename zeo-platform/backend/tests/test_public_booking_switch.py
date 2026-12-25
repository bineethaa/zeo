from types import SimpleNamespace
import pytest
from fastapi import HTTPException
from models import PublicBookingInput
from routes import appointment_routes as routes


class Collection:
    def __init__(self, rows=()):
        self.rows = list(rows)

    def find(self, query, projection=None):
        rows = [r.copy() for r in self.rows if all(r.get(k) == v for k,v in query.items())]
        async def to_list(limit): return rows
        return SimpleNamespace(to_list=to_list)

    async def find_one(self, query, projection=None):
        rows = await self.find(query).to_list(100)
        return rows[0] if rows else None


@pytest.fixture
def fixture(monkeypatch):
    clinic = {"clinic_id": "qa", "slug": "qa", "status": "active"}
    doctor = {"clinic_id": "qa", "doctor_id": "doctor", "status": "active", "services": ["service"]}
    service = {"clinic_id": "qa", "service_id": "service", "status": "active", "online_booking_enabled": True, "price": 650}
    # No patient collection: rejected requests must not even access patients.
    db = SimpleNamespace(clinics=Collection([clinic]), doctors=Collection([doctor]), services=Collection([service]), doctor_services=Collection())
    monkeypatch.setattr(routes, "db", db)
    return doctor, service


@pytest.mark.asyncio
async def test_disabled_doctor_hidden_but_clinic_visible(fixture):
    fixture[0]["online_booking_enabled"] = False
    result = await routes.public_clinic("qa")
    assert result["clinic"]["slug"] == "qa"
    assert result["doctors"] == []
    assert result["online_booking_available"] is False


@pytest.mark.asyncio
@pytest.mark.parametrize("resource", [0, 1])
async def test_disabled_public_resources_reject_slots_and_booking_without_patient_writes(fixture, resource):
    fixture[resource]["online_booking_enabled"] = False
    with pytest.raises(HTTPException) as exc:
        await routes.public_slots("qa", "doctor", "service", "2099-01-01")
    assert exc.value.status_code == 409
    payload = PublicBookingInput(doctor_id="doctor", service_id="service", appointment_datetime="2099-01-01T10:00:00+05:30", patient_name="Synthetic QA", patient_phone="9000000099", consent=True)
    with pytest.raises(HTTPException) as exc:
        await routes.public_book("qa", payload)
    assert exc.value.status_code == 409


@pytest.mark.asyncio
async def test_legacy_enabled_doctor_and_restoration(fixture):
    doctor, _ = fixture
    assert len((await routes.public_clinic("qa"))["doctors"]) == 1
    await routes._public_booking_resources("qa", "doctor", "service")
    doctor["online_booking_enabled"] = False
    with pytest.raises(HTTPException):
        await routes._public_booking_resources("qa", "doctor", "service")
    doctor["online_booking_enabled"] = True
    await routes._public_booking_resources("qa", "doctor", "service")


@pytest.mark.asyncio
async def test_foreign_or_inactive_doctor_cannot_book(fixture):
    with pytest.raises(HTTPException):
        await routes._public_booking_resources("other-clinic", "doctor", "service")
    fixture[0]["status"] = "inactive"
    with pytest.raises(HTTPException):
        await routes._public_booking_resources("qa", "doctor", "service")
