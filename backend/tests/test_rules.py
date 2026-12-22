"""Phase 3: speed-to-call, retries, stale alerts, working hours and the intent score."""

from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.db import SessionLocal
from app.models import Alert, Company, Lead
from app.services.rules import (
    DEFAULT_RULES,
    compute_score,
    next_working_time,
    points_for,
    run_company,
    working_minutes,
)
from app.timeutil import utcnow

ALWAYS_OPEN = {"work_start": "00:00", "work_end": "23:59", "work_days": [0, 1, 2, 3, 4, 5, 6]}


def future(hours=24):
    return (datetime.now(timezone.utc) + timedelta(hours=hours)).isoformat()


def open_all_day():
    with SessionLocal() as db:
        for c in db.scalars(select(Company)):
            c.settings = {**(c.settings or {}), "rules": ALWAYS_OPEN}
        db.commit()


def make_lead(mgr, owner, phone="9876511111", name="Ravi"):
    r = mgr.post("/api/leads", json={"name": name, "phone": phone, "owner_id": str(owner)})
    assert r.status_code in (200, 201), r.text
    return r.json()


def run_at(minutes_after_now: float):
    with SessionLocal() as db:
        company = db.scalar(select(Company).where(Company.name == "Test Realty"))
        done = run_company(db, company, utcnow() + timedelta(minutes=minutes_after_now))
        db.commit()
        return done


def alerts_for(login_name: str):
    with SessionLocal() as db:
        from app.models import User
        u = db.scalar(select(User).where(User.name == login_name))
        return [a.kind for a in db.scalars(select(Alert).where(Alert.user_id == u.id))]


# ---- Working hours ----

def test_working_minutes_skip_nights_and_sundays():
    rules = dict(DEFAULT_RULES)  # 09:30-19:00 IST, Monday to Saturday
    # Saturday 2026-12-26 18:50 IST to Monday 2026-12-28 09:40 IST = 10 + 10 working minutes.
    start = datetime(2026, 12, 26, 13, 20)  # UTC
    end = datetime(2026, 12, 28, 4, 10)
    assert round(working_minutes(rules, start, end)) == 20
    # A retry due on Sunday moves to Monday 09:30 IST (04:00 UTC).
    assert next_working_time(rules, datetime(2026, 12, 27, 6, 0)) == datetime(2026, 12, 28, 4, 0)


# ---- Speed to call ----

def test_speed_to_call_reminds_escalates_then_reassigns(world, as_user):
    open_all_day()
    mgr = as_user("manager@test.in")
    lead = make_lead(mgr, world["priya"])

    assert run_at(3)["reminded"] == 0
    assert run_at(6)["reminded"] == 1
    assert run_at(7)["reminded"] == 0  # once only
    assert alerts_for("Priya") == ["speed_reminder"]

    assert run_at(11)["escalated"] == 1  # Priya's team leader
    assert "speed_escalation" in alerts_for("Tara Leader")

    assert run_at(31)["reassigned"] == 1
    r = mgr.get(f"/api/leads/{lead['id']}").json()
    assert r["owner"] in ("Karthik", "Divya")
    assert "reassigned_away" in alerts_for("Priya")
    assert any(e["kind"] == "assigned" and "30 min" in (e["data"].get("reason") or "") for e in r["events"])


def test_calling_stops_the_speed_clock(world, as_user):
    open_all_day()
    mgr = as_user("manager@test.in")
    lead = make_lead(mgr, world["priya"])
    as_user("priya@test.in").post(f"/api/leads/{lead['id']}/outcome", json={"outcome": "not_answered"})
    done = run_at(40)
    assert done == {"reminded": 0, "escalated": 0, "reassigned": 0, "stale": 0, "visit_reminders": 0}


def test_no_speed_alerts_outside_working_hours(world, as_user):
    with SessionLocal() as db:
        for c in db.scalars(select(Company)):
            c.settings = {**(c.settings or {}), "rules": {"work_days": []}}  # never open
        db.commit()
    make_lead(as_user("manager@test.in"), world["priya"])
    assert run_at(60)["reminded"] == 0


# ---- Retries ----

def test_unanswered_calls_retry_then_move_to_nurture(world, as_user):
    mgr = as_user("manager@test.in")
    lead = make_lead(mgr, world["priya"])
    priya = as_user("priya@test.in")
    url = f"/api/leads/{lead['id']}/outcome"
    r = priya.post(url, json={"outcome": "not_answered"}).json()
    retries = [f for f in r["followups"] if f["action"].startswith("Retry call")]
    assert len(retries) == 1 and "try 2 of 6" in retries[0]["action"]
    for _ in range(4):
        r = priya.post(url, json={"outcome": "not_answered"}).json()
    # Still one retry at a time.
    assert len([f for f in r["followups"] if f["action"].startswith("Retry call")]) == 1
    r = priya.post(url, json={"outcome": "not_answered"}).json()  # 6th try
    assert r["stage"] == "nurture" and r["followups"] == []


def test_a_chosen_followup_replaces_the_retry(world, as_user):
    mgr = as_user("manager@test.in")
    lead = make_lead(mgr, world["priya"])
    priya = as_user("priya@test.in")
    url = f"/api/leads/{lead['id']}/outcome"
    priya.post(url, json={"outcome": "not_answered"})
    r = priya.post(url, json={"outcome": "call_back_later", "followup_at": future(5)}).json()
    assert [f["action"] for f in r["followups"]] == ["Call back later"]


# ---- Stale leads ----

def test_stale_qualified_lead_alerts_manager_once(world, as_user):
    mgr = as_user("manager@test.in")
    lead = make_lead(mgr, world["priya"])
    mgr.post(f"/api/leads/{lead['id']}/stage", json={"stage": "qualified"})
    assert run_at(60 * 24 * 2)["stale"] == 0
    assert run_at(60 * 24 * 3 + 5)["stale"] == 1
    assert run_at(60 * 24 * 3 + 10)["stale"] == 0
    assert "stale_lead" in alerts_for("Ramesh Manager")


# ---- Intent score ----

def test_score_adds_signals_with_reasons(world, as_user):
    mgr = as_user("manager@test.in")
    lead = make_lead(mgr, world["priya"])
    priya = as_user("priya@test.in")
    r = priya.post(f"/api/leads/{lead['id']}/outcome", json={
        "outcome": "interested", "followup_at": future(3), "budget": "60 lakh",
        "buying_timeline": "0-3m", "decision_maker": True}).json()
    # Interested 10 + budget 15 + 0-3 months 10 + decision maker 10
    assert r["score"] == 45
    assert any(x.startswith("Budget confirmed +15") for x in r["score_reasons"])
    r = priya.post(f"/api/leads/{lead['id']}/outcome", json={
        "outcome": "site_visit_booked", "visit_at": future(48), "sales_owner_id": str(world["arun"])}).json()
    assert r["score"] == 65
    r = mgr.post(f"/api/leads/{lead['id']}/stage", json={"stage": "visit_done", "visit_feedback": "Liked it"}).json()
    assert r["score"] == 95
    listing = mgr.get("/api/leads").json()["items"]
    assert listing[0]["score"] == 95
    r = priya.post(f"/api/leads/{lead['id']}/outcome", json={"outcome": "not_interested",
                                                             "lost_reason": "Location"}).json()
    assert r["score"] == 0


def test_score_drops_after_three_unanswered_and_no_contact(world, as_user):
    mgr = as_user("manager@test.in")
    lead = make_lead(mgr, world["priya"])
    mgr.patch(f"/api/leads/{lead['id']}", json={"budget": "40 lakh"})
    priya = as_user("priya@test.in")
    for _ in range(3):
        r = priya.post(f"/api/leads/{lead['id']}/outcome", json={"outcome": "not_answered"}).json()
    assert r["score"] == 5  # budget 15 - 10
    with SessionLocal() as db:
        lead_row = db.get(Lead, __import__("uuid").UUID(lead["id"]))
        company = db.get(Company, lead_row.company_id)
        score, reasons = compute_score(db, lead_row, points_for(company), utcnow() + timedelta(days=8))
    assert score == 0 and any("No contact for 7 days" in x for x in reasons)


# ---- Dashboards, alerts and settings ----

def test_overview_and_team_dashboards(world, as_user):
    open_all_day()
    mgr = as_user("manager@test.in")
    lead = make_lead(mgr, world["priya"])
    make_lead(mgr, world["divya"], phone="9876522222", name="Uncalled")
    as_user("priya@test.in").post(f"/api/leads/{lead['id']}/outcome", json={
        "outcome": "site_visit_booked", "visit_at": future(2), "sales_owner_id": str(world["arun"])})
    r = mgr.get("/api/dashboard/overview").json()
    assert r["today"]["new_leads"] == 2
    assert [f["step"] for f in r["funnel"]] == ["Leads", "Connected", "Qualified", "Site visits", "Booked"]
    assert r["funnel"][0]["count"] == 2 and r["funnel"][3]["count"] == 1
    assert r["today"]["site_visits"] == 1
    assert {x["name"] for x in r["leaderboard"]} == {"Priya", "Karthik", "Divya"}
    priya_row = next(x for x in r["leaderboard"] if x["name"] == "Priya")
    assert priya_row["visits_booked"] == 1

    # A team leader sees only their team on the Team page; a telecaller sees only themselves.
    tl = as_user("tl@test.in").get("/api/dashboard/team").json()
    assert {p["name"] for p in tl["people"]} == {"Priya", "Karthik"}
    me = as_user("divya@test.in").get("/api/dashboard/team").json()
    assert [p["name"] for p in me["people"]] == ["Divya"]
    assert as_user("divya@test.in").get("/api/dashboard/overview").status_code == 403


def test_alerts_list_and_read(world, as_user):
    open_all_day()
    make_lead(as_user("manager@test.in"), world["priya"])
    run_at(6)
    priya = as_user("priya@test.in")
    r = priya.get("/api/alerts").json()
    assert r["unread"] == 1 and "Call Ravi now" in r["items"][0]["message"]
    priya.post("/api/alerts/read", json={"all": True})
    assert priya.get("/api/alerts").json()["unread"] == 0


def test_rules_settings_admin_only_and_validated(world, as_user):
    admin = as_user("admin@test.in")
    r = admin.get("/api/settings/rules").json()
    assert r["rules"]["speed_remind_min"] == 5
    body = {"rules": {**r["rules"], "speed_remind_min": 15, "speed_escalate_min": 10}}
    assert admin.patch("/api/settings/rules", json=body).status_code == 400
    body["rules"]["speed_escalate_min"] = 20
    body["rules"]["speed_reassign_min"] = 45
    assert admin.patch("/api/settings/rules", json=body).json()["rules"]["speed_remind_min"] == 15
    assert as_user("manager@test.in").patch("/api/settings/rules", json=body).status_code == 403
    r = admin.patch("/api/settings/rules", json={"user_targets": {str(world["priya"]): {
        "dials": 80, "connected": 30, "visits": 2}}}).json()
    assert r["user_targets"][str(world["priya"])]["dials"] == 80
