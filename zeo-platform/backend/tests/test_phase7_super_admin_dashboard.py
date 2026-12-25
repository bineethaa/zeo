"""Focused Phase 7 aggregate/security contract tests."""
import os
import requests

API=os.environ.get("REACT_APP_BACKEND_URL","http://localhost:8001").rstrip("/")+"/api"
PW=os.environ.get("TEST_USER_PASSWORD","MediGenie@Test2026!")

def login(email):
    response=requests.post(f"{API}/auth/login",json={"email":email,"password":PW},timeout=15)
    assert response.status_code==200,response.text
    return {"Authorization":f"Bearer {response.json()['token']}"}

def test_dashboard_v2_has_defined_non_phi_authoritative_metrics():
    response=requests.get(f"{API}/admin/dashboard-v2",headers=login("superadmin1@medigenie.in"),timeout=20)
    assert response.status_code==200,response.text; body=response.json()
    assert body["timezone"]=="UTC" and body["definitions_version"]=="phase7-v1" and body.get("as_of")
    assert set(body["metrics"])=={"platform_revenue","clinics","patients","users","receptionists","ai_usage","appointments"}
    assert set(body["risk"])=={"renewals_30d","overdue","trials_ending_7d","suspended_clinics"}
    assert body["metrics"]["platform_revenue"]["currency"]=="INR"
    assert all(metric.get("definition") for metric in body["metrics"].values())
    serialized=str(body).lower()
    assert "patient_name" not in serialized and "email" not in serialized and "phone" not in serialized

def test_selectable_trend_has_equal_period_comparison_and_units():
    headers=login("superadmin1@medigenie.in")
    for metric,unit in (("platform_revenue","minor_currency"),("clinics","count"),("patients","count"),("users","count"),("receptionists","count"),("ai_usage","tokens"),("appointments","count")):
        response=requests.get(f"{API}/admin/dashboard-trend?metric={metric}&period=7d",headers=headers,timeout=30)
        assert response.status_code==200,response.text; body=response.json()
        assert body["metric"]==metric and body["unit"]==unit and body["timezone"]=="UTC"
        assert body["current"]["end"]==body["previous"]["end"] or body["current"]["start"]==body["previous"]["end"]
        assert isinstance(body["points"],list) and body["points"]
        assert all(set(point)>={"label","start","value","previous_value"} for point in body["points"])
    for period in ("7d","30d","90d","12m"):
        response=requests.get(f"{API}/admin/dashboard-trend?metric=appointments&period={period}",headers=headers,timeout=45)
        assert response.status_code==200,response.text
        assert response.json()["period"]==period

def test_dashboard_is_super_admin_only_and_rejects_invalid_controls():
    clinic_headers=login("clinicadmin1@medigenie.in")
    assert requests.get(f"{API}/admin/dashboard-v2",headers=clinic_headers,timeout=15).status_code==403
    assert requests.get(f"{API}/admin/dashboard-trend",headers=clinic_headers,timeout=15).status_code==403
    admin=login("superadmin1@medigenie.in")
    assert requests.get(f"{API}/admin/dashboard-trend?metric=patient_names&period=30d",headers=admin,timeout=15).status_code==422
    assert requests.get(f"{API}/admin/dashboard-trend?metric=users&period=forever",headers=admin,timeout=15).status_code==422
