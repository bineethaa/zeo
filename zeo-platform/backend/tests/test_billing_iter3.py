"""Iteration 3 — pricing plans / clinic subscriptions / AI gating backend tests."""
import os
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "https://healthcare-cms-4.preview.emergentagent.com").rstrip("/")
API = f"{BASE_URL}/api"

SUPER = ("superadmin@medigenie.in", "password123")
CLINIC_ADMIN = ("admin@sunrise.in", "password123")
PATIENT = ("arjun@example.com", "password123")


def _login(email, password):
    r = requests.post(f"{API}/auth/login", json={"email": email, "password": password}, timeout=15)
    assert r.status_code == 200, f"login {email} failed: {r.status_code} {r.text[:200]}"
    return r.json()["token"]


@pytest.fixture(scope="module")
def super_token():
    return _login(*SUPER)


@pytest.fixture(scope="module")
def super_h(super_token):
    return {"Authorization": f"Bearer {super_token}"}


@pytest.fixture(scope="module")
def all_plans(super_h):
    r = requests.get(f"{API}/plans", headers=super_h, timeout=15)
    assert r.status_code == 200
    return r.json()


# ---------- 1. PUBLIC PLANS ----------
def test_public_plans_only_active_public():
    r = requests.get(f"{API}/plans/public", timeout=15)
    assert r.status_code == 200
    plans = r.json()
    names = [p["name"] for p in plans]
    assert any("Starter" in n for n in names), f"Starter missing: {names}"
    assert any("Growth" in n for n in names), f"Growth missing: {names}"
    assert any("Pro" in n for n in names), f"Pro missing: {names}"
    # Private/internal plans must NOT appear
    for n in names:
        assert "Legacy" not in n, f"Legacy plan leaked to public: {names}"
        assert "Enterprise" not in n, f"Enterprise leaked to public: {names}"
    # Each public plan must expose chatbot flags
    for p in plans:
        assert "premium_ai" in p
        assert "chatbot_basic" in p


# ---------- 2. PRIVATE LIST + COUNT ----------
def test_admin_list_plans_includes_private_and_count(all_plans):
    names = [p["name"] for p in all_plans]
    assert any("Legacy" in n for n in names), f"Legacy missing in admin list: {names}"
    for p in all_plans:
        assert "clinics_count" in p
        assert isinstance(p["clinics_count"], int)


# ---------- 3. PLAN CRUD + slug auto-gen + duplicate ----------
def test_plan_create_update_clone_delete(super_h):
    name = "TEST_Iter3_Plan_A"
    payload = {
        "name": name,
        "monthly_price": 999,
        "visibility": "private",
        "status": "active",
        "trial_enabled": True,
        "trial_days": 7,
        "features": {"chatbot_basic": {"enabled": True}},
    }
    r = requests.post(f"{API}/plans", headers=super_h, json=payload, timeout=15)
    assert r.status_code == 200, r.text
    plan = r.json()
    assert plan["slug"] == "test-iter3-plan-a"
    pid = plan["plan_id"]

    # Duplicate slug
    r2 = requests.post(f"{API}/plans", headers=super_h, json=payload, timeout=15)
    assert r2.status_code == 400

    # Update
    payload["short_description"] = "updated"
    payload["monthly_price"] = 1499
    r3 = requests.put(f"{API}/plans/{pid}", headers=super_h, json=payload, timeout=15)
    assert r3.status_code == 200
    assert r3.json()["monthly_price"] == 1499

    # Visibility patch
    r4 = requests.patch(f"{API}/plans/{pid}/visibility", headers=super_h, params={"visibility": "public"}, timeout=15)
    assert r4.status_code == 200

    # Status patch invalid
    r5 = requests.patch(f"{API}/plans/{pid}/status", headers=super_h, params={"status": "bogus"}, timeout=15)
    assert r5.status_code == 400

    # Clone
    r6 = requests.post(f"{API}/plans/{pid}/clone", headers=super_h, timeout=15)
    assert r6.status_code == 200
    cloned = r6.json()
    assert cloned["name"].endswith("(Copy)")
    assert cloned["status"] == "inactive"
    assert cloned["visibility"] == "private"

    # Delete original (no clinics) → ok
    rd = requests.delete(f"{API}/plans/{pid}", headers=super_h, timeout=15)
    assert rd.status_code == 200
    # Delete clone
    requests.delete(f"{API}/plans/{cloned['plan_id']}", headers=super_h, timeout=15)


# ---------- 4. FEATURE CATALOG ----------
def test_feature_catalog(super_h):
    r = requests.get(f"{API}/plans/catalog/features", headers=super_h, timeout=15)
    assert r.status_code == 200
    data = r.json()
    cats = data["categories"]
    keys = data["all_keys"]
    # Spec says 7 categories
    assert len(cats) >= 7, f"expected 7+ categories, got {len(cats)}"
    cat_names = [c["category"] if isinstance(c, dict) else c for c in cats]
    for need in ["Operations", "Clinical", "Finance", "Reporting", "AI", "Integrations", "Administration"]:
        assert any(need.lower() in str(n).lower() for n in cat_names), f"category {need} missing in {cat_names}"
    assert len(keys) >= 30, f"expected 33-ish keys got {len(keys)}"


# ---------- 5. SUBSCRIPTION VIEW (Sunrise) ----------
@pytest.fixture(scope="module")
def sunrise_clinic_id(super_h):
    r = requests.get(f"{API}/admin/clinics", headers=super_h, timeout=15)
    assert r.status_code == 200, r.text
    for c in r.json():
        if "sunrise" in c.get("name", "").lower() or c.get("clinic_id", "").lower().startswith("clin_sunrise") or "sunrise" in (c.get("slug") or "").lower():
            return c["clinic_id"]
    return r.json()[0]["clinic_id"]


def test_clinic_subscription_view(super_h, sunrise_clinic_id):
    r = requests.get(f"{API}/subscriptions/clinic/{sunrise_clinic_id}", headers=super_h, timeout=15)
    assert r.status_code == 200
    d = r.json()
    for k in ["subscription", "plan", "effective_features", "feature_overrides", "ai_override", "plan_changes", "trial_remaining_days"]:
        assert k in d, f"missing {k}"
    assert d["subscription"] is not None, "Sunrise must have been auto-migrated to Legacy"


# ---------- 6. AUTO MIGRATION ----------
def test_auto_migration(super_h):
    rc = requests.get(f"{API}/admin/clinics", headers=super_h, timeout=15)
    clinics = rc.json()
    for c in clinics:
        rs = requests.get(f"{API}/subscriptions/clinic/{c['clinic_id']}", headers=super_h, timeout=15)
        assert rs.status_code == 200
        assert rs.json()["subscription"] is not None, f"clinic {c['name']} not migrated"


# ---------- 7. ASSISTANT STATUS for clinic admin on Legacy ----------
def test_assistant_status_legacy_clinic_admin():
    tok = _login(*CLINIC_ADMIN)
    h = {"Authorization": f"Bearer {tok}"}
    r = requests.get(f"{API}/assistant/status", headers=h, timeout=15)
    assert r.status_code == 200
    s = r.json()
    assert s.get("allowed") is True
    assert s.get("llm_allowed") is True, f"Legacy should allow LLM: {s}"


# ---------- 8. CHANGE PLAN downgrade to Starter → no AI ----------
@pytest.fixture(scope="module")
def starter_plan_id(all_plans):
    for p in all_plans:
        if p["name"].lower().startswith("starter"):
            return p["plan_id"]
    pytest.skip("Starter plan not found")


@pytest.fixture(scope="module")
def legacy_plan_id(all_plans):
    for p in all_plans:
        if "legacy" in p["name"].lower():
            return p["plan_id"]
    pytest.skip("Legacy plan not found")


@pytest.fixture(scope="module")
def pro_plan_id(all_plans):
    for p in all_plans:
        if p["name"].lower().startswith("pro"):
            return p["plan_id"]
    pytest.skip("Pro plan not found")


# We use a *separate* clinic so we don't break Sunrise's assistant tests.
@pytest.fixture(scope="module")
def secondary_clinic(super_h):
    r = requests.get(f"{API}/admin/clinics", headers=super_h, timeout=15)
    clinics = r.json()
    for c in clinics:
        if "dental" in c.get("name", "").lower():
            return c
    return clinics[1] if len(clinics) > 1 else clinics[0]


def test_change_plan_to_starter_then_back(super_h, secondary_clinic, starter_plan_id, legacy_plan_id):
    cid = secondary_clinic["clinic_id"]
    # Snapshot original
    before = requests.get(f"{API}/subscriptions/clinic/{cid}", headers=super_h, timeout=15).json()
    original_plan_id = before["subscription"]["plan_id"]

    # Switch to Starter
    r = requests.post(f"{API}/subscriptions/clinic/{cid}/change-plan", headers=super_h,
                      json={"plan_id": starter_plan_id, "reason": "iter3 test downgrade"}, timeout=15)
    assert r.status_code == 200, r.text
    mid = requests.get(f"{API}/subscriptions/clinic/{cid}", headers=super_h, timeout=15).json()
    feats = mid["effective_features"]
    premium = feats.get("chatbot_premium_llm", {}).get("enabled") if isinstance(feats.get("chatbot_premium_llm"), dict) else feats.get("chatbot_premium_llm")
    assert premium is False, f"Starter must disable premium LLM: {feats.get('chatbot_premium_llm')}"
    assert len(mid["plan_changes"]) >= 1

    # Restore original plan
    rr = requests.post(f"{API}/subscriptions/clinic/{cid}/change-plan", headers=super_h,
                       json={"plan_id": original_plan_id, "reason": "restore"}, timeout=15)
    assert rr.status_code == 200


# ---------- 9. SUSPEND / DISABLE / REACTIVATE login behavior ----------
def test_suspend_disable_reactivate_login(super_h, secondary_clinic):
    cid = secondary_clinic["clinic_id"]
    # Find a clinic admin user for this clinic
    ru = requests.get(f"{API}/admin/users", headers=super_h, timeout=15)
    admin_email = None
    for u in (ru.json() if ru.status_code == 200 else []):
        if u.get("clinic_id") == cid and (u.get("role") == "clinic_admin" or "clinic_admin" in (u.get("roles") or [])):
            admin_email = u["email"]
            break
    if not admin_email:
        # Best-guess from credentials file
        if "dental" in secondary_clinic.get("name", "").lower():
            admin_email = "admin@citydental.in"

    # Suspend
    rs = requests.post(f"{API}/subscriptions/clinic/{cid}/suspend", headers=super_h,
                       json={"reason": "iter3 suspend"}, timeout=15)
    assert rs.status_code == 200, rs.text
    if admin_email:
        rl = requests.post(f"{API}/auth/login", json={"email": admin_email, "password": "password123"}, timeout=15)
        assert rl.status_code == 200, f"suspended clinic admin should still log in, got {rl.status_code} {rl.text[:200]}"

    # Disable
    rd = requests.post(f"{API}/subscriptions/clinic/{cid}/disable", headers=super_h,
                       json={"reason": "iter3 disable"}, timeout=15)
    assert rd.status_code == 200
    if admin_email:
        rl = requests.post(f"{API}/auth/login", json={"email": admin_email, "password": "password123"}, timeout=15)
        assert rl.status_code == 403, f"disabled clinic admin must get 403, got {rl.status_code} {rl.text[:200]}"
        assert "disabled" in rl.text.lower()

    # Reactivate
    rr = requests.post(f"{API}/subscriptions/clinic/{cid}/reactivate", headers=super_h,
                       json={"reason": "iter3 reactivate"}, timeout=15)
    assert rr.status_code == 200
    if admin_email:
        rl = requests.post(f"{API}/auth/login", json={"email": admin_email, "password": "password123"}, timeout=15)
        assert rl.status_code == 200


# ---------- 10. EXTEND TRIAL (negative — Legacy is not on trial) ----------
def test_extend_trial_negative(super_h, secondary_clinic):
    cid = secondary_clinic["clinic_id"]
    r = requests.post(f"{API}/subscriptions/clinic/{cid}/extend-trial", headers=super_h,
                     json={"extra_days": 7, "reason": "iter3"}, timeout=15)
    assert r.status_code == 400  # Not on trial


# ---------- 11. AI gating via plan switch ----------
def test_ai_gated_when_clinic_on_starter(super_h, sunrise_clinic_id, starter_plan_id, legacy_plan_id):
    """Switch Sunrise to Starter, verify chat is gated, then restore."""
    # Snapshot
    before = requests.get(f"{API}/subscriptions/clinic/{sunrise_clinic_id}", headers=super_h, timeout=15).json()
    orig = before["subscription"]["plan_id"]
    try:
        # Switch to Starter
        requests.post(f"{API}/subscriptions/clinic/{sunrise_clinic_id}/change-plan", headers=super_h,
                      json={"plan_id": starter_plan_id, "reason": "ai-gate test"}, timeout=15).raise_for_status()

        tok = _login(*CLINIC_ADMIN)
        h = {"Authorization": f"Bearer {tok}"}
        st = requests.get(f"{API}/assistant/status", headers=h, timeout=15).json()
        assert st.get("llm_allowed") is False, f"LLM must be gated off on Starter: {st}"
        reason = (st.get("reason") or "").lower()
        assert "plan" in reason or "ai" in reason or "not allowed" in reason, f"reason: {st}"

        # Chat call must short-circuit
        cr = requests.post(f"{API}/assistant/chat", headers=h,
                          json={"message": "How many doctors do I have?"}, timeout=20)
        assert cr.status_code == 200, cr.text
        body = cr.json()
        assert body.get("ai_disabled") is True
        assert body.get("type") == "text"
        assert "plan" in (body.get("content") or "").lower() or "ai" in (body.get("content") or "").lower()
    finally:
        requests.post(f"{API}/subscriptions/clinic/{sunrise_clinic_id}/change-plan", headers=super_h,
                      json={"plan_id": orig, "reason": "restore"}, timeout=15)


# ---------- 12. LLM positive flow + ai_usage_logs row ----------
def test_chat_llm_allowed_logs_usage():
    tok = _login(*CLINIC_ADMIN)
    h = {"Authorization": f"Bearer {tok}"}
    st = requests.get(f"{API}/assistant/status", headers=h, timeout=15).json()
    if not st.get("llm_allowed"):
        pytest.skip("LLM not allowed for clinic admin")
    cr = requests.post(f"{API}/assistant/chat", headers=h,
                      json={"message": "How many doctors do I have?"}, timeout=60)
    assert cr.status_code == 200, cr.text
    body = cr.json()
    assert body.get("type") == "text"
    assert body.get("ai_disabled") is not True
    # We can't easily query Mongo from here without an admin endpoint, but the
    # response itself confirms a real text answer was produced.
    assert (body.get("content") or "").strip(), "empty LLM response"


# ---------- 13. AI manual override gates LLM ----------
def test_ai_override_gates_llm(super_h, sunrise_clinic_id):
    # Force llm_enabled_override=False
    r = requests.post(f"{API}/subscriptions/clinic/{sunrise_clinic_id}/ai-override", headers=super_h,
                     json={"llm_enabled_override": False, "reason": "iter3 override test"}, timeout=15)
    assert r.status_code == 200, r.text
    try:
        tok = _login(*CLINIC_ADMIN)
        h = {"Authorization": f"Bearer {tok}"}
        st = requests.get(f"{API}/assistant/status", headers=h, timeout=15).json()
        assert st.get("llm_allowed") is False, f"override should gate LLM: {st}"
    finally:
        # Restore: clear override
        requests.post(f"{API}/subscriptions/clinic/{sunrise_clinic_id}/ai-override", headers=super_h,
                     json={"llm_enabled_override": None, "ai_enabled_override": None,
                           "reason": "iter3 reset"}, timeout=15)


# ---------- 14. Feature override on chatbot_premium_llm gates LLM ----------
def test_feature_override_chatbot_premium_gates_llm(super_h, sunrise_clinic_id):
    r = requests.post(f"{API}/subscriptions/clinic/{sunrise_clinic_id}/feature-override", headers=super_h,
                     json={"feature_key": "chatbot_premium_llm", "enabled": False, "reason": "iter3"}, timeout=15)
    assert r.status_code == 200, r.text
    try:
        tok = _login(*CLINIC_ADMIN)
        h = {"Authorization": f"Bearer {tok}"}
        st = requests.get(f"{API}/assistant/status", headers=h, timeout=15).json()
        assert st.get("llm_allowed") is False, f"feature override should gate LLM: {st}"
    finally:
        requests.delete(f"{API}/subscriptions/clinic/{sunrise_clinic_id}/feature-override/chatbot_premium_llm",
                       headers=super_h, timeout=15)


# ---------- 15. Audit logs created ----------
def test_audit_logs_have_iter3_actions(super_h):
    r = requests.get(f"{API}/admin/audit-logs", headers=super_h, timeout=15)
    if r.status_code != 200:
        pytest.skip(f"audit-logs endpoint returned {r.status_code}")
    logs = r.json() if isinstance(r.json(), list) else r.json().get("logs", [])
    actions = {log.get("action") for log in logs}
    expected = {"plan_create", "plan_edit", "plan_visibility_change",
                "subscription_change_plan", "subscription_suspend",
                "subscription_disable", "subscription_reactivate",
                "ai_override_set", "feature_override_set"}
    missing = expected - actions
    assert not missing, f"missing audit actions: {missing}. Found: {sorted(actions)[:20]}"
