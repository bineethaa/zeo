"""Patient archive/restore must always preserve the patient identity."""
import asyncio

import auth
from routes import patients_module_routes as patients


class Result:
    def __init__(self, matched_count):
        self.matched_count = matched_count


class Collection:
    def __init__(self, row):
        self.row = row

    async def find_one(self, query, projection=None):
        if all(self.row.get(key) == value for key, value in query.items()):
            return dict(self.row)
        return None

    async def update_one(self, query, update):
        if not all(self.row.get(key) == value for key, value in query.items()):
            return Result(0)
        self.row.update(update["$set"])
        return Result(1)


class FakeDb:
    def __init__(self):
        self.patients = Collection({
            "patient_id": "patient_a", "clinic_id": "clinic_a",
            "name": "Synthetic Patient", "status": "Active", "deleted_at": None,
        })


async def resolved_scope(patient_id, user):
    return patient_id, user["clinic_id"]


async def no_audit(**kwargs):
    return None


def test_unlinked_patient_can_be_archived_and_restored(monkeypatch):
    async def scenario():
        fake = FakeDb()
        user = {"user_id": "admin_a", "role": "clinic_admin", "clinic_id": "clinic_a"}
        monkeypatch.setattr(patients, "db", fake)
        monkeypatch.setattr(patients, "resolve_patient_scope", resolved_scope)
        monkeypatch.setattr(auth, "log_audit", no_audit)

        archived = await patients.soft_delete_patient_x("patient_a", user)
        assert archived["success"] is True
        assert fake.patients.row["status"] == "Deleted"
        assert fake.patients.row["deleted_at"] is not None

        restored = await patients.restore_patient_x("patient_a", user)
        assert restored["success"] is True
        assert fake.patients.row["status"] == "Active"
        assert fake.patients.row["deleted_at"] is None

    asyncio.run(scenario())
