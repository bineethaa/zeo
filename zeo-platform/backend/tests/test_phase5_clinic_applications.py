import os,uuid,requests
from concurrent.futures import ThreadPoolExecutor
API=os.environ.get("REACT_APP_BACKEND_URL","http://localhost:8001").rstrip("/")+"/api"; PW=os.environ.get("TEST_USER_PASSWORD","MediGenie@Test2026!")
def login(email,pw=PW):
 r=requests.post(f"{API}/auth/login",json={"email":email,"password":pw},timeout=15);return r
def test_application_requires_review_and_activation_is_single_use():
 suffix=uuid.uuid4().hex[:8]; email=f"phase5-{suffix}@example.com"; slug=f"phase5-{suffix}"
 payload={"clinic_name":"Phase 5 Clinic","clinic_slug":slug,"admin_name":"Applicant","admin_email":email,"admin_password":"DiscardedPassword123!","admin_phone":"9999999999"}
 submitted=requests.post(f"{API}/auth/register-clinic",json=payload,timeout=15);assert submitted.status_code==200,submitted.text
 assert "token" not in submitted.json() and submitted.json()["status"]=="submitted"
 assert login(email,"DiscardedPassword123!").status_code==401
 sa=login("superadmin1@medigenie.in");assert sa.status_code==200; h={"Authorization":f"Bearer {sa.json()['token']}"}; aid=submitted.json()["application_id"]
 token=None
 for target in ("under_review","approved","active"):
  r=requests.post(f"{API}/admin/clinic-applications/{aid}/transition",headers=h,json={"status":target,"reason":"QA approval"},timeout=15);assert r.status_code==200,r.text
 token=r.json()["activation_token"]; assert token and "activation_token" not in requests.get(f"{API}/admin/clinic-applications/{aid}",headers=h,timeout=15).text
 detail=requests.get(f"{API}/admin/clinic-applications/{aid}",headers=h,timeout=15).json()
 assert detail["history"][-1]["to"]=="active"
 assert login(email,"DiscardedPassword123!").status_code==401
 activate=requests.post(f"{API}/auth/activate-clinic-admin",json={"token":token,"password":"NewSecurePassword123!"},timeout=15);assert activate.status_code==200,activate.text
 assert requests.post(f"{API}/auth/activate-clinic-admin",json={"token":token,"password":"AnotherSecurePassword123!"},timeout=15).status_code==400
 assert login(email,"NewSecurePassword123!").status_code==200

def test_activation_concurrency_has_one_winner():
 suffix=uuid.uuid4().hex[:8]; email=f"phase5-race-{suffix}@example.com"; slug=f"phase5-race-{suffix}"
 payload={"clinic_name":"Race Clinic","clinic_slug":slug,"admin_name":"Applicant","admin_email":email,"admin_password":"NeverStoredPassword123!"}
 sub=requests.post(f"{API}/auth/register-clinic",json=payload,timeout=15).json(); sa=login("superadmin1@medigenie.in");h={"Authorization":f"Bearer {sa.json()['token']}"}
 token=None
 for target in ("under_review","approved","active"):
  result=requests.post(f"{API}/admin/clinic-applications/{sub['application_id']}/transition",headers=h,json={"status":target,"reason":"Race QA"},timeout=15)
 token=result.json().get("activation_token") or token
 def activate(): return requests.post(f"{API}/auth/activate-clinic-admin",json={"token":token,"password":"ConcurrentPassword123!"},timeout=20).status_code
 with ThreadPoolExecutor(max_workers=2) as pool: statuses=list(pool.map(lambda _:activate(),range(2)))
 assert statuses.count(200)==1
def test_illegal_transition_and_non_admin_access_denied():
 suffix=uuid.uuid4().hex[:8]; submitted=requests.post(f"{API}/auth/register-clinic",json={"clinic_name":"Illegal Transition Clinic","clinic_slug":f"phase5-illegal-{suffix}","admin_name":"Applicant","admin_email":f"phase5-illegal-{suffix}@example.com","admin_password":"NeverStoredPassword123!"},timeout=15);assert submitted.status_code==200,submitted.text
 sa=login("superadmin1@medigenie.in");h={"Authorization":f"Bearer {sa.json()['token']}"}; aid=submitted.json()["application_id"]
 bad=requests.post(f"{API}/admin/clinic-applications/{aid}/transition",headers=h,json={"status":"active","reason":"illegal shortcut"},timeout=15)
 assert bad.status_code in (409,)
 clinic=login("clinicadmin1@medigenie.in"); ch={"Authorization":f"Bearer {clinic.json()['token']}"}
 assert requests.get(f"{API}/admin/clinic-applications",headers=ch,timeout=15).status_code==403
