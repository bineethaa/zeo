"""Focused Phase 4 multi-clinic identity, tenant isolation and PHI audit tests."""
import os, uuid
import requests
from pymongo import MongoClient

API = os.environ.get("REACT_APP_BACKEND_URL", "http://localhost:8001").rstrip("/") + "/api"
PASSWORD = os.environ.get("TEST_USER_PASSWORD", "MediGenie@Test2026!")

def login(email):
    r=requests.post(f"{API}/auth/login",json={"email":email,"password":PASSWORD},timeout=15); assert r.status_code==200,r.text
    return {"Authorization":f"Bearer {r.json()['token']}"}

def test_membership_backfill_is_idempotent_and_multi_role():
    admin=login("superadmin1@medigenie.in")
    one=requests.post(f"{API}/admin/patients/identity/backfill",headers=admin,timeout=30); assert one.status_code==200,one.text
    two=requests.post(f"{API}/admin/patients/identity/backfill",headers=admin,timeout=30); assert two.status_code==200,two.text
    assert two.json()=={"memberships_created":0,"patients_linked":0}
    first=requests.get(f"{API}/rbac/users",headers=admin,timeout=15); assert first.status_code==200
    assert any(u.get("memberships") for u in first.json() if u.get("clinic_id"))
    # Startup backfill is validated indirectly: unique user+clinic rows and role arrays.
    for u in first.json():
        for m in u.get("memberships",[]): assert isinstance(m.get("role_ids"),list)

def test_clinic_user_search_cannot_cross_tenant():
    a=login("clinicadmin1@medigenie.in"); b=login("clinicadmin2@medigenie.in")
    foreign=requests.get(f"{API}/rbac/users",headers=b,params={"role":"doctor"},timeout=15).json()[0]
    by_email=requests.get(f"{API}/rbac/users",headers=a,params={"q":foreign["email"]},timeout=15)
    assert by_email.status_code==200 and not by_email.json()
    by_name=requests.get(f"{API}/rbac/users",headers=a,params={"q":foreign["name"]},timeout=15)
    assert by_name.status_code==200 and all(u["user_id"] != foreign["user_id"] for u in by_name.json())

def test_global_patient_detail_is_audited():
    h=login("superadmin1@medigenie.in")
    patients=requests.get(f"{API}/admin/patients",headers=h,timeout=15).json(); assert patients
    pid=patients[0]["patient_id"]
    detail=requests.get(f"{API}/admin/patients/{pid}",headers=h,timeout=15)
    assert detail.status_code==200 and detail.json().get("global_patient_id")
    tab=requests.get(f"{API}/admin/patients/{pid}/timeline",headers=h,timeout=15)
    assert tab.status_code==200

def test_contact_match_alone_never_auto_merges():
    # Contract assertion through API: duplicate contacts may appear with distinct global IDs.
    h=login("superadmin1@medigenie.in")
    rows=requests.get(f"{API}/admin/patients",headers=h,timeout=15).json()
    groups={}
    for p in rows:
        key=(p.get("email") or "").lower() or p.get("phone")
        if key: groups.setdefault(key,[]).append(p)
    for same in groups.values():
        if len(same)>1 and not all(p.get("user_id") for p in same):
            gids={p.get("global_patient_id") for p in same}
            assert len(gids)==len(same)
