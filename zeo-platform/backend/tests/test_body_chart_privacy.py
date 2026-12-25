import asyncio
from unittest.mock import MagicMock
import pytest
from fastapi import HTTPException
from routes import encounter_routes as routes


@pytest.mark.parametrize("role", ["patient", "guest", None])
@pytest.mark.parametrize("handler", [routes.get_body_charts, routes.get_patient_body_charts])
def test_portal_accounts_cannot_read_any_chart(monkeypatch, role, handler):
    database = MagicMock()
    monkeypatch.setattr(routes, "db", database)
    with pytest.raises(HTTPException) as error:
        asyncio.run(handler("own_or_foreign_record", {"role": role, "user_id": "qa", "clinic_id": "qa"}))
    assert error.value.status_code == 403
    assert database.mock_calls == []
