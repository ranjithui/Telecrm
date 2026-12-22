from fastapi.testclient import TestClient

from app.main import app


def make_source(as_user, **extra):
    m = as_user("manager@test.in")
    body = {"name": "Facebook leads sheet", "source_label": "Facebook", **extra}
    r = m.post("/api/lead-sources", json=body)
    assert r.status_code == 201, r.text
    return m, r.json()


def send(key, rows, sheet="Form responses"):
    return TestClient(app).post("/api/intake/sheet", json={"sheet": sheet, "rows": rows},
                                headers={"X-CRM-Key": key} if key else {})


def test_only_managers_manage_sources(as_user):
    r = as_user("priya@test.in").post("/api/lead-sources", json={"name": "x", "source_label": "y"})
    assert r.status_code == 403
    assert as_user("priya@test.in").get("/api/lead-sources").status_code == 403


def test_key_shown_once_and_required(as_user):
    m, s = make_source(as_user)
    assert s["key"].startswith("cugk_")
    listed = m.get("/api/lead-sources").json()
    assert listed[0]["key"] is None and listed[0]["key_hint"] == s["key_hint"]
    assert send(None, []).status_code == 401
    assert send("cugk_wrong", []).status_code == 401
    assert send(s["key"], []).status_code == 200


def test_rows_become_assigned_leads(as_user, world):
    m, s = make_source(as_user, project_id=str(world["gv"]))
    rows = [
        {"row": 2, "data": {"full_name": "Ravi Kumar", "phone_number": "p:+919876500001", "email": "ravi@x.in",
                            "campaign_name": "Diwali", "platform": "ig"}},
        {"row": 3, "data": {"full_name": "Meena", "phone_number": "98765 00002", "city": "Chennai"}},
        {"row": 4, "data": {"full_name": "Bad", "phone_number": "12345"}},
        {"row": 5, "data": {"full_name": "", "phone_number": ""}},
        {"row": 6, "data": {"full_name": "Ravi again", "phone_number": "9876500001"}},
        {"row": 7, "data": {"full_name": "Still typing", "phone_number": ""}},
    ]
    res = {x["row"]: x for x in send(s["key"], rows).json()["results"]}
    assert res[2]["status"] == "created" and res[3]["status"] == "created"
    assert res[4]["status"] == "invalid"
    assert res[5]["status"] == "skipped"
    assert res[6]["status"] == "repeat"
    assert res[7]["status"] == "waiting"
    owners = {res[2]["message"], res[3]["message"]}
    assert all(o.startswith("Added · ") for o in owners)
    assert len(owners) == 2  # split across telecallers

    lead = m.get(f"/api/leads/{res[2]['lead_id']}").json()
    assert lead["name"] == "Ravi Kumar" and lead["phone"] == "+919876500001"
    assert lead["source"] == "Instagram" and lead["campaign"] == "Diwali"
    assert lead["project_id"] == str(world["gv"]) and lead["owner_id"]
    assert lead["events"][-1]["kind"] == "created" or any(e["kind"] == "created" for e in lead["events"])

    stats = m.get("/api/lead-sources").json()[0]
    assert stats["created_count"] == 2 and stats["invalid_count"] == 1 and stats["last_used_at"]


def test_resend_and_existing_leads(as_user):
    m, s = make_source(as_user)
    row = {"row": 2, "data": {"Name": "Asha", "Mobile": "9876500003"}}
    first = send(s["key"], [row]).json()["results"][0]
    again = send(s["key"], [row]).json()["results"][0]
    assert first["status"] == "created"
    assert again["status"] == "existing" and again["message"].startswith("Already added")

    # A lead already in the CRM from elsewhere gets an "enquired again" note, not a second lead.
    p = as_user("priya@test.in")
    r = p.post("/api/leads", json={"name": "Old", "phone": "9876500004"})
    assert r.status_code == 201
    res = send(s["key"], [{"row": 9, "data": {"Name": "Old", "Phone": "9876500004"}}]).json()["results"][0]
    assert res["status"] == "existing" and "enquired again" in res["message"]
    lead = m.get(f"/api/leads/{res['lead_id']}").json()
    assert any(e["kind"] == "reenquiry" for e in lead["events"])


def test_paused_unassigned_and_new_key(as_user, world):
    m, s = make_source(as_user, assign_mode="unassigned")
    res = send(s["key"], [{"row": 2, "data": {"Phone": "9876500005"}}]).json()["results"][0]
    assert res["message"] == "Added · not assigned"

    assert m.patch(f"/api/lead-sources/{s['id']}", json={"active": False}).status_code == 200
    assert send(s["key"], []).status_code == 403
    m.patch(f"/api/lead-sources/{s['id']}", json={"active": True})

    fresh = m.post(f"/api/lead-sources/{s['id']}/new-key").json()["key"]
    assert send(s["key"], []).status_code == 401
    assert send(fresh, []).status_code == 200


def test_chosen_telecallers_only(as_user, world):
    m, s = make_source(as_user, user_ids=[str(world["divya"])])
    rows = [{"row": i, "data": {"Phone": f"98765001{i:02d}"}} for i in range(2, 5)]
    res = send(s["key"], rows).json()["results"]
    assert {r["message"] for r in res} == {"Added · Divya"}
    # Other companies' telecallers cannot be chosen.
    r = m.post("/api/lead-sources", json={"name": "x", "source_label": "y", "user_ids": [str(world["outsider"])]})
    assert r.status_code == 400
