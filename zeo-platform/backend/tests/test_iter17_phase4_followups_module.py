"""Phase 4 — Follow-ups Module (iter17) backend tests."""
import os
import time
import requests
import pytest

BASE = os.environ.get("REACT_APP_BACKEND_URL", "https://healthcare-cms-4.preview.emergentagent.com").rstrip("/")
API = f"{BASE}/api"


def login(email, pw="password123"):
    r = requests.post(f"{API}/auth/login", json={"email": email, "password": pw}, timeout=30)
    assert r.status_code == 200, f"login failed: {email} {r.status_code} {r.text}"
    j = r.json()
    return j.get("access_token") or j.get("token")


def H(tok): return {"Authorization": f"Bearer {tok}", "Content-Type": "application/json"}


@pytest.fixture(scope="module")
def ctx():
    admin = login("admin@sunrise.in")
    doc = login("anjali@sunrise.in")
    recept = login("reception@sunrise.in")
    cross = login("admin@citydental.in")
    # Pick one patient + doctor + service
    pat = requests.get(f"{API}/clinic/patients", headers=H(admin), timeout=30).json()
    docs = requests.get(f"{API}/clinic/doctors-x", headers=H(admin), timeout=30).json()
    svcs = requests.get(f"{API}/clinic/services-x", headers=H(admin), timeout=30).json()
    # find anjali doctor row
    anjali_doc_id = None
    for d in docs:
        if isinstance(d, dict) and "anjali" in (d.get("name") or "").lower():
            anjali_doc_id = d["doctor_id"]
            break
    if not anjali_doc_id and docs:
        anjali_doc_id = docs[0]["doctor_id"] if isinstance(docs[0], dict) else None
    return {
        "admin": admin, "doc": doc, "recept": recept, "cross": cross,
        "patient_id": pat[0]["patient_id"],
        "doctor_id": docs[0]["doctor_id"] if isinstance(docs[0], dict) else docs[0],
        "anjali_doctor_id": anjali_doc_id,
        "service_id": svcs[0]["service_id"] if svcs else None,
    }


def test_list_followups(ctx):
    r = requests.get(f"{API}/clinic/followups-x", headers=H(ctx["admin"]), timeout=30)
    assert r.status_code == 200
    assert isinstance(r.json(), list)


def test_create_and_detail(ctx):
    payload = {"patient_id": ctx["patient_id"], "doctor_id": ctx["doctor_id"],
               "due_date": "2026-01-25", "reason": "TEST_iter17 followup", "priority": "high"}
    r = requests.post(f"{API}/clinic/followups-x", headers=H(ctx["admin"]), json=payload, timeout=30)
    assert r.status_code == 200, r.text
    fid = r.json()["followup_id"]
    ctx["fid"] = fid
    # Detail
    d = requests.get(f"{API}/clinic/followups-x/{fid}/detail", headers=H(ctx["admin"]), timeout=30)
    assert d.status_code == 200
    body = d.json()
    assert body["followup_id"] == fid
    assert "patient" in body and "doctor" in body and "contacts" in body and "activity" in body
    assert body["status"] == "pending"


def test_invalid_priority(ctx):
    r = requests.post(f"{API}/clinic/followups-x", headers=H(ctx["admin"]),
                      json={"patient_id": ctx["patient_id"], "doctor_id": ctx["doctor_id"],
                            "due_date": "2026-01-25", "reason": "x", "priority": "BOGUS"}, timeout=30)
    assert r.status_code == 400


def test_filters(ctx):
    for w in ["overdue", "today", "week", "month"]:
        r = requests.get(f"{API}/clinic/followups-x?due_window={w}", headers=H(ctx["admin"]), timeout=30)
        assert r.status_code == 200
    r = requests.get(f"{API}/clinic/followups-x?status_filter=pending&priority=high&q=iter17",
                     headers=H(ctx["admin"]), timeout=30)
    assert r.status_code == 200


def test_log_contact_and_status_transition(ctx):
    fid = ctx["fid"]
    # invalid outcome
    bad = requests.post(f"{API}/clinic/followups-x/{fid}/contact", headers=H(ctx["admin"]),
                        json={"channel": "phone", "outcome": "BOGUS"}, timeout=30)
    assert bad.status_code == 400
    # bad channel
    bad2 = requests.post(f"{API}/clinic/followups-x/{fid}/contact", headers=H(ctx["admin"]),
                         json={"channel": "telepathy", "outcome": "reached"}, timeout=30)
    assert bad2.status_code == 400
    # valid
    ok = requests.post(f"{API}/clinic/followups-x/{fid}/contact", headers=H(ctx["admin"]),
                       json={"channel": "phone", "outcome": "reached", "notes": "TEST"}, timeout=30)
    assert ok.status_code == 200, ok.text
    ctx["cid"] = ok.json()["contact_id"]
    # check status flipped to contacted + count == 1
    d = requests.get(f"{API}/clinic/followups-x/{fid}/detail", headers=H(ctx["admin"]), timeout=30).json()
    assert d["status"] == "contacted"
    assert d.get("contact_attempts_count") == 1
    assert len(d["contacts"]) == 1
    # list contacts endpoint
    lc = requests.get(f"{API}/clinic/followups-x/{fid}/contacts", headers=H(ctx["admin"]), timeout=30)
    assert lc.status_code == 200 and len(lc.json()) == 1


def test_edit_and_delete_contact(ctx):
    fid, cid = ctx["fid"], ctx["cid"]
    r = requests.patch(f"{API}/clinic/followups-x/{fid}/contacts/{cid}", headers=H(ctx["admin"]),
                       json={"notes": "edited"}, timeout=30)
    assert r.status_code == 200
    # invalid channel patch
    bad = requests.patch(f"{API}/clinic/followups-x/{fid}/contacts/{cid}", headers=H(ctx["admin"]),
                         json={"channel": "BOGUS"}, timeout=30)
    assert bad.status_code == 400
    d = requests.delete(f"{API}/clinic/followups-x/{fid}/contacts/{cid}", headers=H(ctx["admin"]), timeout=30)
    assert d.status_code == 200


def test_patch_followup(ctx):
    fid = ctx["fid"]
    r = requests.patch(f"{API}/clinic/followups-x/{fid}", headers=H(ctx["admin"]),
                       json={"priority": "urgent", "reason": "TEST_iter17 updated"}, timeout=30)
    assert r.status_code == 200
    d = requests.get(f"{API}/clinic/followups-x/{fid}/detail", headers=H(ctx["admin"]), timeout=30).json()
    assert d["priority"] == "urgent"
    assert d["reason"] == "TEST_iter17 updated"


def test_assign(ctx):
    fid = ctx["fid"]
    # Get a user_id (clinic_admin self)
    me = requests.get(f"{API}/auth/me", headers=H(ctx["admin"]), timeout=30).json()
    r = requests.post(f"{API}/clinic/followups-x/{fid}/assign", headers=H(ctx["admin"]),
                      json={"assigned_to": me["user_id"]}, timeout=30)
    assert r.status_code == 200


def test_status_actions_separate_endpoints(ctx):
    # Create 3 followups and apply complete/miss/cancel separately
    ids = []
    for tag in ["complete", "miss", "cancel"]:
        r = requests.post(f"{API}/clinic/followups-x", headers=H(ctx["admin"]),
                          json={"patient_id": ctx["patient_id"], "doctor_id": ctx["doctor_id"],
                                "due_date": "2026-01-30", "reason": f"TEST_iter17 {tag}", "priority": "normal"}, timeout=30)
        ids.append(r.json()["followup_id"])
    rc = requests.post(f"{API}/clinic/followups-x/{ids[0]}/complete", headers=H(ctx["admin"]), json={"reason": "done"}, timeout=30)
    assert rc.status_code == 200
    rm = requests.post(f"{API}/clinic/followups-x/{ids[1]}/miss", headers=H(ctx["admin"]), json={}, timeout=30)
    assert rm.status_code == 200
    rx = requests.post(f"{API}/clinic/followups-x/{ids[2]}/cancel", headers=H(ctx["admin"]), json={"reason": "patient withdrew"}, timeout=30)
    assert rx.status_code == 200
    # verify timestamps
    for fid, fld in zip(ids, ["completed_at", "missed_at", "cancelled_at"]):
        d = requests.get(f"{API}/clinic/followups-x/{fid}/detail", headers=H(ctx["admin"]), timeout=30).json()
        assert d.get(fld) is not None, f"missing {fld} on {fid}"
    ctx["completed_fid"] = ids[0]


def test_convert_to_appointment(ctx):
    if not ctx["service_id"]:
        pytest.skip("No service")
    # Fresh followup
    r = requests.post(f"{API}/clinic/followups-x", headers=H(ctx["admin"]),
                      json={"patient_id": ctx["patient_id"], "doctor_id": ctx["doctor_id"],
                            "due_date": "2026-01-30", "reason": "TEST_iter17 convert", "priority": "normal"}, timeout=30)
    fid = r.json()["followup_id"]
    appt_dt = "2026-02-15T10:00:00+00:00"
    cv = requests.post(f"{API}/clinic/followups-x/{fid}/convert", headers=H(ctx["admin"]),
                       json={"appointment_datetime": appt_dt, "service_id": ctx["service_id"]}, timeout=30)
    assert cv.status_code == 200, cv.text
    body = cv.json()
    assert body["ok"] and body.get("appointment_id") and body.get("duration_minutes")
    # detail confirms status + linkage
    d = requests.get(f"{API}/clinic/followups-x/{fid}/detail", headers=H(ctx["admin"]), timeout=30).json()
    assert d["status"] == "converted_to_appointment"
    assert d.get("converted_to_appointment_id") == body["appointment_id"]
    assert d.get("appointment") is not None
    # double-convert 400
    again = requests.post(f"{API}/clinic/followups-x/{fid}/convert", headers=H(ctx["admin"]),
                          json={"appointment_datetime": appt_dt, "service_id": ctx["service_id"]}, timeout=30)
    assert again.status_code == 400
    # convert on completed 400
    bad = requests.post(f"{API}/clinic/followups-x/{ctx['completed_fid']}/convert", headers=H(ctx["admin"]),
                        json={"appointment_datetime": appt_dt, "service_id": ctx["service_id"]}, timeout=30)
    assert bad.status_code == 400


def test_soft_delete_restore(ctx):
    r = requests.post(f"{API}/clinic/followups-x", headers=H(ctx["admin"]),
                      json={"patient_id": ctx["patient_id"], "doctor_id": ctx["doctor_id"],
                            "due_date": "2026-01-30", "reason": "TEST_iter17 del", "priority": "normal"}, timeout=30)
    fid = r.json()["followup_id"]
    d = requests.delete(f"{API}/clinic/followups-x/{fid}", headers=H(ctx["admin"]), timeout=30)
    assert d.status_code == 200
    # not in default list
    lst = requests.get(f"{API}/clinic/followups-x", headers=H(ctx["admin"]), timeout=30).json()
    assert all(x["followup_id"] != fid for x in lst)
    # restore
    rs = requests.post(f"{API}/clinic/followups-x/{fid}/restore", headers=H(ctx["admin"]), timeout=30)
    assert rs.status_code == 200


def test_bulk(ctx):
    ids = []
    for _ in range(3):
        r = requests.post(f"{API}/clinic/followups-x", headers=H(ctx["admin"]),
                          json={"patient_id": ctx["patient_id"], "doctor_id": ctx["doctor_id"],
                                "due_date": "2026-01-30", "reason": "TEST_iter17 bulk", "priority": "normal"}, timeout=30)
        ids.append(r.json()["followup_id"])
    r = requests.post(f"{API}/clinic/followups-x/bulk", headers=H(ctx["admin"]),
                      json={"followup_ids": ids, "action": "mark_completed", "reason": "bulk test"}, timeout=30)
    assert r.status_code == 200 and len(r.json()["ok"]) == 3
    # invalid action
    bad = requests.post(f"{API}/clinic/followups-x/bulk", headers=H(ctx["admin"]),
                        json={"followup_ids": ids, "action": "INVALID"}, timeout=30)
    assert bad.status_code == 400


def test_encounter_close_auto_creates_followup(ctx):
    # Create encounter as doctor
    pl = {"patient_id": ctx["patient_id"], "doctor_id": ctx["anjali_doctor_id"],
          "chief_complaint": "TEST_iter17 cc"}
    r = requests.post(f"{API}/encounters", headers=H(ctx["doc"]), json=pl, timeout=30)
    if r.status_code != 200:
        pytest.skip(f"could not create encounter: {r.status_code} {r.text}")
    enc_id = r.json()["encounter_id"]
    # Close with auto-followup flags
    upd = requests.patch(f"{API}/encounters/{enc_id}", headers=H(ctx["doc"]),
                         json={"status": "Completed", "requires_followup": True,
                               "followup_due_in_days": 14, "followup_reason": "TEST_iter17 auto",
                               "followup_priority": "high"}, timeout=30)
    assert upd.status_code == 200, upd.text
    fid = upd.json().get("auto_followup_id")
    assert fid, f"no auto_followup_id returned: {upd.json()}"
    # verify
    d = requests.get(f"{API}/clinic/followups-x/{fid}/detail", headers=H(ctx["admin"]), timeout=30).json()
    assert d.get("auto_created") is True
    assert d.get("source_encounter_id") == enc_id
    assert d.get("priority") == "high"


def test_dashboard_backward_compat(ctx):
    r = requests.get(f"{API}/dashboard/clinic", headers=H(ctx["admin"]), timeout=30)
    assert r.status_code == 200
    body = r.json()
    for k in ["followups_due_today", "followups_due_week", "followups_overdue"]:
        assert k in body


def test_perm_receptionist(ctx):
    # can list + create + contact + convert + complete
    r = requests.get(f"{API}/clinic/followups-x", headers=H(ctx["recept"]), timeout=30)
    assert r.status_code == 200
    cr = requests.post(f"{API}/clinic/followups-x", headers=H(ctx["recept"]),
                       json={"patient_id": ctx["patient_id"], "doctor_id": ctx["doctor_id"],
                             "due_date": "2026-01-30", "reason": "TEST_iter17 recept", "priority": "normal"}, timeout=30)
    assert cr.status_code == 200
    fid = cr.json()["followup_id"]
    co = requests.post(f"{API}/clinic/followups-x/{fid}/contact", headers=H(ctx["recept"]),
                       json={"channel": "phone", "outcome": "reached"}, timeout=30)
    assert co.status_code == 200
    cp = requests.post(f"{API}/clinic/followups-x/{fid}/complete", headers=H(ctx["recept"]), json={}, timeout=30)
    assert cp.status_code == 200
    # cannot delete (will be 403 since it's already completed and we don't even reach delete; use a fresh one)
    cr2 = requests.post(f"{API}/clinic/followups-x", headers=H(ctx["recept"]),
                        json={"patient_id": ctx["patient_id"], "doctor_id": ctx["doctor_id"],
                              "due_date": "2026-01-30", "reason": "TEST_iter17 recept2", "priority": "normal"}, timeout=30)
    fid2 = cr2.json()["followup_id"]
    dd = requests.delete(f"{API}/clinic/followups-x/{fid2}", headers=H(ctx["recept"]), timeout=30)
    assert dd.status_code == 403
    # cannot bulk
    bk = requests.post(f"{API}/clinic/followups-x/bulk", headers=H(ctx["recept"]),
                       json={"followup_ids": [fid2], "action": "mark_completed"}, timeout=30)
    assert bk.status_code == 403


def test_perm_doctor_no_bulk(ctx):
    bk = requests.post(f"{API}/clinic/followups-x/bulk", headers=H(ctx["doc"]),
                       json={"followup_ids": ["fu_x"], "action": "mark_completed"}, timeout=30)
    assert bk.status_code == 403


def test_perm_patient_blocked(ctx):
    try:
        pt = login("arjun@example.com")
    except Exception:
        pytest.skip("patient creds unavailable")
    r = requests.get(f"{API}/clinic/followups-x", headers=H(pt), timeout=30)
    assert r.status_code == 403


def test_tenant_isolation(ctx):
    # cross-tenant cannot see sunrise list contents
    rs = requests.get(f"{API}/clinic/followups-x", headers=H(ctx["cross"]), timeout=30)
    assert rs.status_code == 200
    sunrise_ids = {x["followup_id"] for x in requests.get(f"{API}/clinic/followups-x", headers=H(ctx["admin"]), timeout=30).json()}
    cross_ids = {x["followup_id"] for x in rs.json()}
    assert sunrise_ids.isdisjoint(cross_ids), "tenant leak"
    # detail/patch on a sunrise follow-up = 404
    if ctx.get("fid"):
        d = requests.get(f"{API}/clinic/followups-x/{ctx['fid']}/detail", headers=H(ctx["cross"]), timeout=30)
        assert d.status_code == 404
        p = requests.patch(f"{API}/clinic/followups-x/{ctx['fid']}", headers=H(ctx["cross"]),
                           json={"reason": "hack"}, timeout=30)
        assert p.status_code == 404
