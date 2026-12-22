from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from app.main import app
from app.phones import mask_phone, normalize_phone


def future(hours=24):
    return (datetime.now(timezone.utc) + timedelta(hours=hours)).isoformat()


# ---- Phone numbers ----

def test_normalize_phone_formats():
    for raw in ["9876543210", "+91 98765 43210", "09876543210", "919876543210", "+91-98765-43210",
                9876543210, 9876543210.0, "0091 9876543210"]:
        assert normalize_phone(raw) == "+919876543210", raw
    for bad in ["12345", "5876543210", "", None, "abc", "98765432101234567", 98765.5]:
        assert normalize_phone(bad) is None, bad
    assert normalize_phone("+44 7700 900123") == "+447700900123"
    assert mask_phone("+919876543210") == "98xxx xx210"


# ---- Login ----

def test_login_wrong_password_and_me(world):
    c = TestClient(app)
    assert c.post("/api/auth/login", json={"login": "manager@test.in", "password": "nope"}).status_code == 401
    assert c.get("/api/auth/me").status_code == 401
    r = c.post("/api/auth/login", json={"login": "MANAGER@test.in ", "password": "test-password-1"})
    assert r.status_code == 200
    assert r.json()["company_name"] == "Test Realty"
    assert c.get("/api/auth/me").json()["roles"] == ["manager"]


def test_force_logout_and_deactivate(world, as_user):
    priya = as_user("priya@test.in")
    admin = as_user("admin@test.in")
    assert priya.get("/api/auth/me").status_code == 200
    assert admin.post(f"/api/users/{world['priya']}/logout").status_code == 200
    assert priya.get("/api/auth/me").status_code == 401
    # Non-admins cannot manage users.
    assert as_user("manager@test.in").post(f"/api/users/{world['priya']}/logout").status_code == 403


# ---- Leads and access ----

def make_lead(c, name="Ravi Kumar", phone="9876543210", **kw):
    r = c.post("/api/leads", json={"name": name, "phone": phone, **kw})
    assert r.status_code == 201, r.text
    return r.json()


def test_lead_visibility_by_role(world, as_user):
    mgr = as_user("manager@test.in")
    a = make_lead(mgr, "A", "9000000001", owner_id=str(world["priya"]))
    b = make_lead(mgr, "B", "9000000002", owner_id=str(world["divya"]))
    priya, divya, tl = as_user("priya@test.in"), as_user("divya@test.in"), as_user("tl@test.in")

    assert [l["name"] for l in priya.get("/api/leads").json()["items"]] == ["A"]
    assert [l["name"] for l in divya.get("/api/leads").json()["items"]] == ["B"]
    assert priya.get(f"/api/leads/{b['id']}").status_code == 404
    # Team leader sees team members' leads only (Priya is in the team, Divya is not).
    assert [l["name"] for l in tl.get("/api/leads").json()["items"]] == ["A"]
    # Admin alone sees no leads; another company's manager sees none.
    assert as_user("admin@test.in").get("/api/leads").json()["total"] == 0
    assert as_user("other@test.in").get(f"/api/leads/{a['id']}").status_code == 404
    assert mgr.get("/api/leads").json()["total"] == 2


def test_duplicate_phone_rejected(world, as_user):
    mgr = as_user("manager@test.in")
    make_lead(mgr, "Ravi", "+91 98765 43210")
    r = mgr.post("/api/leads", json={"name": "Ravi again", "phone": "09876543210"})
    assert r.status_code == 409
    assert "Ravi" in r.json()["detail"]
    assert mgr.post("/api/leads", json={"name": "X", "phone": "123"}).status_code == 400


def test_telecaller_creates_own_lead_and_search(world, as_user):
    priya = as_user("priya@test.in")
    lead = make_lead(priya, "Meena S", "9123456780")
    assert lead["owner"] == "Priya"
    assert priya.get("/api/leads", params={"q": "meena"}).json()["total"] == 1
    assert priya.get("/api/leads", params={"q": "56780"}).json()["total"] == 1
    assert priya.get("/api/leads", params={"q": "nobody"}).json()["total"] == 0


def test_stage_rules(world, as_user):
    mgr = as_user("manager@test.in")
    lead = make_lead(mgr, owner_id=str(world["priya"]))
    priya = as_user("priya@test.in")
    url = f"/api/leads/{lead['id']}/stage"
    assert priya.post(url, json={"stage": "qualified"}).status_code == 200
    # Telecallers cannot close a sale.
    assert priya.post(url, json={"stage": "booked"}).status_code == 403
    # Lost needs a reason.
    assert priya.post(url, json={"stage": "lost"}).status_code == 400
    r = priya.post(url, json={"stage": "lost", "lost_reason": "Budget too high"})
    assert r.json()["lost_reason"] == "Budget too high"
    kinds = [e["kind"] for e in r.json()["events"]]
    assert kinds.count("stage_changed") == 2
    # Booked needs the unit, deal value and booking date.
    assert mgr.post(url, json={"stage": "booked"}).status_code == 400
    assert mgr.post(url, json={"stage": "booked", "unit": "A-101", "deal_value": 4500000,
                               "booking_date": "2026-01-05"}).status_code == 200


def test_outcomes_drive_stage_and_followups(world, as_user):
    mgr = as_user("manager@test.in")
    lead = make_lead(mgr, owner_id=str(world["priya"]))
    priya = as_user("priya@test.in")
    url = f"/api/leads/{lead['id']}/outcome"

    r = priya.post(url, json={"outcome": "not_answered"}).json()
    assert r["stage"] == "attempting" and r["attempt_count"] == 1

    # Interested needs a follow-up time.
    assert priya.post(url, json={"outcome": "interested"}).status_code == 400
    r = priya.post(url, json={"outcome": "interested", "note": "Wants brochure", "followup_at": future(2)}).json()
    assert r["stage"] == "connected"
    assert len(r["followups"]) == 1 and r["next_followup_at"]

    # Site visit needs a date and a sales executive with the sales role.
    assert priya.post(url, json={"outcome": "site_visit_booked"}).status_code == 400
    assert priya.post(url, json={"outcome": "site_visit_booked", "visit_at": future(48),
                                 "sales_owner_id": str(world["karthik"])}).status_code == 400
    r = priya.post(url, json={"outcome": "site_visit_booked", "visit_at": future(48),
                              "sales_owner_id": str(world["arun"])}).json()
    assert r["stage"] == "visit_scheduled" and r["sales_owner"] == "Arun"
    # The sales executive now sees the lead and its site visit follow-up.
    arun = as_user("arun@test.in")
    assert arun.get(f"/api/leads/{lead['id']}").status_code == 200
    fus = arun.get("/api/followups", params={"bucket": "week"}).json()
    assert any(f["action"] == "Site visit" for f in fus["items"])

    r = priya.post(url, json={"outcome": "not_interested", "lost_reason": "Location"}).json()
    assert r["stage"] == "lost" and r["lost_reason"] == "Location"
    assert r["followups"] == [] and r["next_followup_at"] is None


def test_followup_done_and_buckets(world, as_user):
    mgr = as_user("manager@test.in")
    lead = make_lead(mgr, owner_id=str(world["priya"]))
    priya = as_user("priya@test.in")
    r = priya.post(f"/api/leads/{lead['id']}/followups", json={"due_at": future(0.5), "action": "Share price"})
    fid = r.json()["followups"][0]["id"]
    assert priya.post(f"/api/leads/{lead['id']}/followups",
                      json={"due_at": future(-1), "action": "x"}).status_code == 400
    lst = priya.get("/api/followups", params={"bucket": "week"}).json()
    assert lst["counts"]["week"] == 1
    assert priya.post(f"/api/followups/{fid}/done").status_code == 200
    assert priya.post(f"/api/followups/{fid}/done").status_code == 409
    d = priya.get(f"/api/leads/{lead['id']}").json()
    assert d["followups"] == [] and d["next_followup_at"] is None
    # Divya cannot touch Priya's follow-ups.
    assert as_user("divya@test.in").post(f"/api/followups/{fid}/done").status_code == 404


def test_reassign_rules(world, as_user):
    mgr = as_user("manager@test.in")
    lead = make_lead(mgr, owner_id=str(world["priya"]))
    tl = as_user("tl@test.in")
    # Team leader can move within the team, not outside it.
    assert tl.post("/api/leads/reassign", json={"lead_ids": [lead["id"]],
                                                "owner_id": str(world["divya"])}).status_code == 403
    assert tl.post("/api/leads/reassign", json={"lead_ids": [lead["id"]],
                                                "owner_id": str(world["karthik"])}).status_code == 200
    assert as_user("priya@test.in").get(f"/api/leads/{lead['id']}").status_code == 404
    assert as_user("karthik@test.in").get(f"/api/leads/{lead['id']}").status_code == 200
    # Telecallers cannot reassign.
    assert as_user("karthik@test.in").post("/api/leads/reassign", json={
        "lead_ids": [lead["id"]], "owner_id": str(world["priya"])}).status_code == 403


def test_masked_phones_for_telecallers(world, as_user):
    mgr = as_user("manager@test.in")
    lead = make_lead(mgr, owner_id=str(world["priya"]))
    as_user("admin@test.in").patch("/api/settings/company", json={"mask_phones_for_telecallers": True})
    priya = as_user("priya@test.in")
    assert priya.get(f"/api/leads/{lead['id']}").json()["phone"] == "98xxx xx210"
    assert mgr.get(f"/api/leads/{lead['id']}").json()["phone"] == "+919876543210"


def test_export_is_manager_only_and_audited(world, as_user):
    mgr = as_user("manager@test.in")
    make_lead(mgr)
    r = mgr.get("/api/leads/export")
    assert r.status_code == 200 and "Ravi Kumar" in r.text
    assert as_user("priya@test.in").get("/api/leads/export").status_code == 403


def test_delete_anonymises(world, as_user):
    mgr = as_user("manager@test.in")
    lead = make_lead(mgr)
    mgr.post(f"/api/leads/{lead['id']}/notes", json={"text": "Lives near the lake"})
    assert mgr.delete(f"/api/leads/{lead['id']}").status_code == 200
    assert mgr.get(f"/api/leads/{lead['id']}").status_code == 404
    # The number can be added again as a new lead.
    make_lead(mgr, "New Ravi", "9876543210")
