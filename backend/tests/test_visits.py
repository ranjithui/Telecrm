"""Phase 4: site visits, stage requirements, bookings, pipeline board and Excel reports."""

import io
from datetime import date, timedelta

from openpyxl import load_workbook
from sqlalchemy import select

from app.db import SessionLocal
from app.models import Alert, Booking, Company, SiteVisit
from app.services.rules import run_company

from test_rules import future, make_lead, open_all_day


def book_visit(world, as_user, hours=48):
    mgr = as_user("manager@test.in")
    lead = make_lead(mgr, world["priya"])
    r = as_user("priya@test.in").post(f"/api/leads/{lead['id']}/outcome", json={
        "outcome": "site_visit_booked", "visit_at": future(hours), "sales_owner_id": str(world["arun"])})
    assert r.status_code == 200, r.text
    return r.json()


def test_outcome_creates_visit_with_telecaller_credit(world, as_user):
    lead = book_visit(world, as_user)
    assert lead["stage"] == "visit_scheduled"
    [v] = lead["visits"]
    assert v["status"] == "scheduled" and v["sales_owner"] == "Arun" and v["booked_by"] == "Priya"
    # The sales executive sees it on the Site visits page.
    week = as_user("arun@test.in").get("/api/visits", params={"day_from": date.today().isoformat(),
                                                             "day_to": (date.today() + timedelta(days=6)).isoformat()})
    assert [x["lead_name"] for x in week.json()["items"]] == ["Ravi"]


def test_visit_done_noshow_and_permissions(world, as_user):
    lead = book_visit(world, as_user)
    vid = lead["visits"][0]["id"]
    priya, arun = as_user("priya@test.in"), as_user("arun@test.in")
    assert priya.post(f"/api/visits/{vid}/confirm").json()["visits"][0]["status"] == "confirmed"
    # Only the sales side records the result, and feedback is required.
    assert priya.post(f"/api/visits/{vid}/done", json={"feedback": "Liked it"}).status_code == 403
    assert arun.post(f"/api/visits/{vid}/done", json={"feedback": " "}).status_code == 400
    r = arun.post(f"/api/visits/{vid}/done", json={"feedback": "Liked plot 14, wants a better price"}).json()
    assert r["stage"] == "visit_done" and r["visits"][0]["status"] == "done"
    assert not any(f["action"] == "Site visit" for f in r["followups"])
    assert arun.post(f"/api/visits/{vid}/done", json={"feedback": "again"}).status_code == 409


def test_no_show_returns_lead_to_telecaller(world, as_user):
    open_all_day()
    lead = book_visit(world, as_user)
    vid = lead["visits"][0]["id"]
    r = as_user("arun@test.in").post(f"/api/visits/{vid}/no-show").json()
    assert r["stage"] == "qualified"
    assert any(f["action"] == "Reschedule site visit" and f["assignee"] == "Priya" for f in r["followups"])
    with SessionLocal() as db:
        assert db.scalar(select(Alert).where(Alert.kind == "visit_no_show", Alert.user_id == world["priya"]))
    # Rebooking from the lead page works and replaces nothing that is still open.
    r = as_user("priya@test.in").post(f"/api/leads/{lead['id']}/visits",
                                      json={"at": future(30), "sales_owner_id": str(world["arun"])}).json()
    assert r["stage"] == "visit_scheduled" and [v["status"] for v in r["visits"]] == ["scheduled", "no_show"]


def test_reschedule_and_cancel(world, as_user):
    lead = book_visit(world, as_user)
    vid = lead["visits"][0]["id"]
    priya = as_user("priya@test.in")
    r = priya.post(f"/api/visits/{vid}/reschedule", json={"at": future(72)}).json()
    assert r["visits"][0]["status"] == "scheduled"
    r = priya.post(f"/api/visits/{vid}/cancel", json={"reason": "Customer travelling"}).json()
    assert r["stage"] == "qualified" and r["visits"][0]["cancel_reason"] == "Customer travelling"


def test_visit_reminders_day_before_and_two_hours(world, as_user):
    book_visit(world, as_user, hours=48)
    with SessionLocal() as db:
        company = db.scalar(select(Company))
        v = db.scalar(select(SiteVisit))
        run_company(db, company, v.scheduled_at - timedelta(hours=20))
        run_company(db, company, v.scheduled_at - timedelta(hours=19))
        run_company(db, company, v.scheduled_at - timedelta(minutes=90))
        db.commit()
        kinds = [a.kind for a in db.scalars(select(Alert).where(Alert.user_id == world["arun"]))]
    assert sorted(kinds) == ["visit_soon", "visit_tomorrow"]


def test_stage_requirements_and_booking(world, as_user):
    lead = book_visit(world, as_user)
    arun, mgr = as_user("arun@test.in"), as_user("manager@test.in")
    url = f"/api/leads/{lead['id']}/stage"
    assert arun.post(url, json={"stage": "visit_done"}).status_code == 400
    assert arun.post(url, json={"stage": "visit_done", "visit_feedback": "Good visit"}).json()["stage"] == "visit_done"
    assert arun.post(url, json={"stage": "negotiation", "unit": "Plot 14"}).status_code == 400
    r = arun.post(url, json={"stage": "negotiation", "unit": "Plot 14", "deal_value": 2800000}).json()
    assert r["stage"] == "negotiation" and r["deal_value"] == 2800000
    assert arun.post(url, json={"stage": "booked", "unit": "Plot 14", "deal_value": 2750000}).status_code == 400
    # A telecaller cannot close a sale.
    assert as_user("priya@test.in").post(url, json={"stage": "booked", "unit": "Plot 14", "deal_value": 1,
                                                    "booking_date": date.today().isoformat()}).status_code == 403
    r = arun.post(url, json={"stage": "booked", "unit": "Plot 14", "deal_value": 2750000,
                             "booking_date": date.today().isoformat()}).json()
    assert r["stage"] == "booked" and r["booking"]["deal_value"] == 2750000
    # The telecaller who booked the visit keeps credit, and the manager sees the revenue.
    assert r["booking"]["telecaller"] == "Priya" and r["booking"]["sales_owner"] == "Arun"
    month = mgr.get("/api/dashboard/overview").json()["month"]
    assert month == {"bookings": 1, "revenue": 2750000}
    priya_row = next(p for p in mgr.get("/api/dashboard/team").json()["people"] if p["name"] == "Priya")
    assert priya_row["results"]["bookings"] == 1
    # A deal that falls through stops counting.
    r = mgr.post(url, json={"stage": "lost", "lost_reason": "Loan rejected"}).json()
    assert r["booking"] is None
    with SessionLocal() as db:
        assert db.scalar(select(Booking)).status == "cancelled"
    assert mgr.get("/api/dashboard/overview").json()["month"] == {"bookings": 0, "revenue": 0}


def test_site_visit_followup_cannot_be_ticked_off(world, as_user):
    lead = book_visit(world, as_user)
    fid = next(f["id"] for f in lead["followups"] if f["action"] == "Site visit")
    assert as_user("arun@test.in").post(f"/api/followups/{fid}/done").status_code == 409


def test_pipeline_board(world, as_user):
    lead = book_visit(world, as_user)
    arun, mgr = as_user("arun@test.in"), as_user("manager@test.in")
    url = f"/api/leads/{lead['id']}/stage"
    arun.post(url, json={"stage": "visit_done", "visit_feedback": "ok"})
    arun.post(url, json={"stage": "negotiation", "unit": "Villa 3", "deal_value": 9000000})
    other = make_lead(mgr, world["karthik"], phone="9876533333", name="Meera")
    mgr.post(f"/api/leads/{other['id']}/stage", json={"stage": "qualified"})
    p = mgr.get("/api/pipeline").json()
    cols = {c["key"]: c for c in p["columns"]}
    assert list(cols) == ["qualified", "visit_scheduled", "visit_done", "negotiation", "booked"]
    assert cols["negotiation"]["count"] == 1 and cols["negotiation"]["value"] == 9000000
    assert cols["qualified"]["cards"][0]["name"] == "Meera"
    assert p["summary"]["expected_value"] == 6300000  # 70% of 90 lakh
    assert p["summary"]["deals_without_value"] == 1
    # Telecallers see only their own deals.
    karthik = as_user("karthik@test.in").get("/api/pipeline").json()
    assert sum(c["count"] for c in karthik["columns"]) == 1


def test_excel_reports(world, as_user):
    lead = book_visit(world, as_user)
    arun, mgr = as_user("arun@test.in"), as_user("manager@test.in")
    url = f"/api/leads/{lead['id']}/stage"
    arun.post(url, json={"stage": "visit_done", "visit_feedback": "ok"})
    arun.post(url, json={"stage": "booked", "unit": "Plot 9", "deal_value": 3000000,
                         "booking_date": date.today().isoformat()})
    lost = make_lead(mgr, world["divya"], phone="9876544444", name="Kiran")
    mgr.post(f"/api/leads/{lost['id']}/stage", json={"stage": "lost", "lost_reason": "Budget too low"})
    for kind in ("daily", "weekly", "monthly", "source", "lost"):
        r = mgr.get(f"/api/reports/{kind}.xlsx")
        assert r.status_code == 200, (kind, r.text)
        wb = load_workbook(io.BytesIO(r.content))
        assert wb.sheetnames, kind
        if kind == "monthly":
            rows = list(wb["Bookings"].iter_rows(values_only=True))
            assert rows[1][1] == "Ravi" and rows[1][5] == 3000000 and rows[1][7] == "Priya"
        if kind == "lost":
            rows = list(wb["Lost leads"].iter_rows(values_only=True))
            assert rows[1][1] == "Kiran" and rows[1][5] == "Budget too low"
    assert as_user("priya@test.in").get("/api/reports/daily.xlsx").status_code == 403
    prev = mgr.get("/api/reports/preview").json()
    assert sum(s["leads"] for s in prev["sources"]) == 2
    assert sum(b["bookings"] for b in prev["speed"]) == 1
