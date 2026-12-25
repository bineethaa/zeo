from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
import staff_sessions as sessions


class Store:
    def __init__(self):
        self.rows = {}

    async def insert_one(self, row):
        assert row["_id"] not in self.rows
        self.rows[row["_id"]] = row.copy()

    def match(self, query):
        row = self.rows.get(query["_id"])
        return row if row and row["user_id"] == query["user_id"] and row["deadline"] > query["deadline"]["$gt"] else None

    async def find_one(self, query, projection):
        return self.match(query)

    async def update_one(self, query, update):
        row = self.match(query)
        if row:
            row["deadline"] = max(row["deadline"], update["$max"]["deadline"])
        return SimpleNamespace(matched_count=int(row is not None))

    async def delete_one(self, query):
        self.rows.pop(query["_id"], None)


@pytest.fixture
def setup(monkeypatch):
    store = Store()
    monkeypatch.setattr(sessions, "db", SimpleNamespace(staff_idle_sessions=store))
    return store, {"user_id": "staff1", "role": "doctor"}, datetime(2026, 9, 3, tzinfo=timezone.utc)


@pytest.mark.asyncio
async def test_exact_idle_boundary_and_polling_does_not_extend(setup):
    store, user, now = setup
    await sessions.start_staff_session("test-token", user, now)
    await sessions.enforce_staff_session("test-token", user, now=now + timedelta(minutes=59, seconds=59))
    with pytest.raises(HTTPException) as exc:
        await sessions.enforce_staff_session("test-token", user, now=now + timedelta(minutes=60))
    assert exc.value.status_code == 401
    assert "test-token" not in str(store.rows)


@pytest.mark.asyncio
async def test_activity_extends_only_live_session(setup):
    _, user, now = setup
    await sessions.start_staff_session("token", user, now)
    await sessions.enforce_staff_session("token", user, activity=True, now=now + timedelta(minutes=30))
    await sessions.enforce_staff_session("token", user, now=now + timedelta(minutes=89))
    with pytest.raises(HTTPException):
        await sessions.enforce_staff_session("token", user, activity=True, now=now + timedelta(minutes=90))


@pytest.mark.asyncio
async def test_missing_legacy_session_cannot_be_revived(setup):
    _, user, now = setup
    with pytest.raises(HTTPException):
        await sessions.enforce_staff_session("old", user, activity=True, now=now)


@pytest.mark.asyncio
async def test_other_user_and_logout_denied(setup):
    _, user, now = setup
    await sessions.start_staff_session("token", user, now)
    with pytest.raises(HTTPException):
        await sessions.enforce_staff_session("token", {**user, "user_id": "other"}, now=now)
    await sessions.end_staff_session("token")
    with pytest.raises(HTTPException):
        await sessions.enforce_staff_session("token", user, now=now)


@pytest.mark.asyncio
@pytest.mark.parametrize("role", ["patient", "guest"])
async def test_portal_sessions_unchanged(setup, role):
    store, user, now = setup
    user["role"] = role
    await sessions.start_staff_session("token", user, now)
    await sessions.enforce_staff_session("token", user, now=now + timedelta(days=2))
    assert not store.rows


@pytest.mark.asyncio
@pytest.mark.parametrize("role", ["clinic_admin", "receptionist", "custom_staff", "super_admin"])
async def test_all_staff_roles_enforced(setup, role):
    _, user, now = setup
    user["role"] = role
    with pytest.raises(HTTPException):
        await sessions.enforce_staff_session("missing", user, now=now)


@pytest.mark.asyncio
async def test_real_authenticator_enforces_deadline_and_only_activity_post_renews(setup, monkeypatch):
    import auth
    from starlette.requests import Request

    store, user, _ = setup
    user = {**user, "status": "active"}
    now = datetime.now(timezone.utc)

    class Collection:
        async def find_one(self, *args):
            return user.copy()

    class Empty:
        async def find_one(self, *args):
            return None

        def find(self, *args):
            return self

        async def to_list(self, *args):
            return []

    monkeypatch.setattr(auth, "db", SimpleNamespace(users=Collection(), user_clinic_memberships=Empty(), impersonation_sessions=Empty()))
    token = auth.make_jwt(user["user_id"])
    assert auth.make_jwt(user["user_id"]) != token

    def request(path="/api/auth/me", method="GET"):
        return Request({"type": "http", "method": method, "path": path, "headers": [(b"authorization", f"Bearer {token}".encode())]})

    with pytest.raises(HTTPException):
        await auth.get_current_user(request())
    await sessions.start_staff_session(token, user, now - timedelta(minutes=30))
    deadline = store.rows[sessions.session_key(token)]["deadline"]
    assert (await auth.get_current_user(request()))["user_id"] == user["user_id"]
    assert store.rows[sessions.session_key(token)]["deadline"] == deadline
    await auth.get_current_user(request("/api/auth/activity", "POST"))
    assert store.rows[sessions.session_key(token)]["deadline"] > deadline
    store.rows[sessions.session_key(token)]["deadline"] = now - timedelta(seconds=1)
    with pytest.raises(HTTPException):
        await auth.get_current_user(request("/api/auth/activity", "POST"))
