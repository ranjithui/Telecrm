"""Excel reports: daily telecaller, weekly team, monthly sales, lead source and lost leads."""

import io
import uuid
from collections import Counter, defaultdict
from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import lead_scope, require_roles
from ..models import MANAGER, TEAM_LEADER, Booking, Company, Lead, LeadEvent, SiteVisit, User
from ..services.leads import audit
from ..services.rules import rules_for, working_minutes
from ..timeutil import utcnow
from .dashboard import CONNECTED_UP, QUALIFIED_UP, VISIT_UP, ist_range, people_in_scope, reached_stages, team_rows
from .leads import name_maps

router = APIRouter(prefix="/reports", tags=["reports"])

REPORTS = {
    "daily": "Daily telecaller report",
    "weekly": "Weekly team report",
    "monthly": "Monthly sales report",
    "source": "Lead source report",
    "lost": "Lost-lead report",
}
MONEY = '"₹"#,##,##0'


def ist(t) -> str:
    return (t + timedelta(hours=5, minutes=30)).strftime("%d-%m-%Y %H:%M") if t else ""


def pct(a: int, b: int):
    return round(100 * a / b) if b else None


def workbook(sheets: list[tuple[str, list[str], list[list]]], money_cols: dict[str, set[int]] | None = None) -> bytes:
    wb = Workbook()
    wb.remove(wb.active)
    head_fill = PatternFill("solid", fgColor="E2E8F0")
    for title, headers, rows in sheets:
        ws = wb.create_sheet(title[:31])
        ws.append(headers)
        for c in ws[1]:
            c.font, c.fill = Font(bold=True), head_fill
        for r in rows:
            ws.append(r)
        ws.freeze_panes = "A2"
        for i, h in enumerate(headers, start=1):
            width = max([len(str(h))] + [len(str(r[i - 1])) for r in rows[:500] if r[i - 1] is not None])
            ws.column_dimensions[get_column_letter(i)].width = min(48, max(10, width + 2))
            if money_cols and (i - 1) in money_cols.get(title, set()):
                for row in ws.iter_rows(min_row=2, min_col=i, max_col=i):
                    row[0].number_format = MONEY
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ---- Report contents ----

TEAM_HEADERS = ["Name", "Score", "Dials", "Connected", "Connect %", "Talk time (min)", "Average call (s)",
                "First call", "Last call", "Idle gaps over 30 min", "First response (min)", "Called within 5 min %",
                "Follow-ups due", "Done on time", "Overdue now", "Leads with no next step", "Qualified",
                "Visits booked", "Visits done", "Bookings", "Revenue", "Flags"]


def team_sheet(rows: list[dict]) -> list[list]:
    out = []
    for p in rows:
        a, d, r = p["activity"], p["discipline"], p["results"]
        out.append([p["name"], p["score"]["total"], a["dials"], a["connected"], a["connect_pct"],
                    round(a["talk_s"] / 60), a["avg_call_s"], a["first_call"] or "", a["last_call"] or "",
                    a["idle_gaps"], d["avg_first_response_min"], d["within_5_pct"], d["followups_due"],
                    d["followups_on_time"], d["overdue"], d["no_next_step"], r["qualified"], r["visits_booked"],
                    r["visits_done"], r["bookings"], r.get("revenue", 0),
                    "; ".join(f["text"] for f in p["flags"])])
    return out


def source_rows(db: Session, user: User, start, end) -> list[dict]:
    leads = list(db.scalars(select(Lead).where(lead_scope(user), Lead.created_at >= start, Lead.created_at < end)))
    reached = reached_stages(db, [l.id for l in leads])
    booked = defaultdict(int)
    for b in db.scalars(select(Booking).where(Booking.lead_id.in_([l.id for l in leads]), Booking.status == "active")):
        booked[b.lead_id] += b.deal_value
    rules = rules_for(db.get(Company, user.company_id))
    by = defaultdict(lambda: {"leads": 0, "connected": 0, "qualified": 0, "visits": 0, "bookings": 0,
                              "revenue": 0, "response": []})
    for l in leads:
        s = by[l.source or "Unknown"]
        has = reached.get(l.id, set()) | {l.stage}
        s["leads"] += 1
        s["connected"] += bool(has & CONNECTED_UP)
        s["qualified"] += bool(has & QUALIFIED_UP)
        s["visits"] += bool(has & VISIT_UP)
        s["bookings"] += l.id in booked
        s["revenue"] += booked.get(l.id, 0)
        if l.assigned_at and l.first_called_at and l.first_called_at >= l.assigned_at:
            s["response"].append(working_minutes(rules, l.assigned_at, l.first_called_at))
    out = []
    for name, s in sorted(by.items(), key=lambda kv: -kv[1]["leads"]):
        resp = s.pop("response")
        out.append({"source": name, **s, "lead_to_visit_pct": pct(s["visits"], s["leads"]),
                    "lead_to_booking_pct": pct(s["bookings"], s["leads"]),
                    "avg_first_response_min": round(sum(resp) / len(resp)) if resp else None})
    return out


SPEED_BUCKETS = [("Within 5 min", 5), ("5 to 30 min", 30), ("30 min to 2 hours", 120), ("2 to 24 hours", 1440),
                 ("Later than a day", None)]


def speed_vs_booking(db: Session, user: User, start, end) -> list[dict]:
    leads = list(db.scalars(select(Lead).where(lead_scope(user), Lead.created_at >= start, Lead.created_at < end,
                                               Lead.assigned_at.is_not(None))))
    booked = set(db.scalars(select(Booking.lead_id).where(Booking.lead_id.in_([l.id for l in leads]),
                                                          Booking.status == "active")))
    visited = set(db.scalars(select(SiteVisit.lead_id).where(SiteVisit.lead_id.in_([l.id for l in leads]),
                                                             SiteVisit.status == "done")))
    rules = rules_for(db.get(Company, user.company_id))
    groups = defaultdict(list)
    for l in leads:
        if not l.first_called_at:
            groups["Not called yet"].append(l)
            continue
        m = working_minutes(rules, l.assigned_at, max(l.first_called_at, l.assigned_at))
        name = next(n for n, limit in SPEED_BUCKETS if limit is None or m <= limit)
        groups[name].append(l)
    return [{"bucket": n, "leads": len(groups[n]), "visits": sum(1 for l in groups[n] if l.id in visited),
             "bookings": sum(1 for l in groups[n] if l.id in booked),
             "booking_pct": pct(sum(1 for l in groups[n] if l.id in booked), len(groups[n]))}
            for n in [b for b, _ in SPEED_BUCKETS] + ["Not called yet"]]


@router.get("/preview")
def preview(day_from: date | None = None, day_to: date | None = None,
            user: User = Depends(require_roles(MANAGER, TEAM_LEADER)), db: Session = Depends(get_db)):
    start, end, _ = ist_range(day_from, day_to, 30)
    return {"sources": source_rows(db, user, start, end), "speed": speed_vs_booking(db, user, start, end)}


@router.get("/{kind}.xlsx")
def download(kind: str, day_from: date | None = None, day_to: date | None = None,
             team_leader_id: uuid.UUID | None = None,
             user: User = Depends(require_roles(MANAGER, TEAM_LEADER)), db: Session = Depends(get_db)):
    if kind not in REPORTS:
        raise HTTPException(404, "Unknown report.")
    company = db.get(Company, user.company_id)
    today = (utcnow() + timedelta(hours=5, minutes=30)).date()
    money: dict[str, set[int]] = {}
    if kind == "daily":
        day = day_to or day_from or today
        start, end, days = ist_range(day, day, 1)
        people = people_in_scope(db, user, team_leader_id, None)
        sheets = [("Telecallers", TEAM_HEADERS, team_sheet(team_rows(db, company, people, start, end, days)))]
        money["Telecallers"] = {20}
        label = day.isoformat()
    elif kind == "weekly":
        day_to = day_to or today
        day_from = day_from or day_to - timedelta(days=6)
        start, end, days = ist_range(day_from, day_to, 7)
        people = people_in_scope(db, user, team_leader_id, None)
        sheets = [("Week", TEAM_HEADERS, team_sheet(team_rows(db, company, people, start, end, days)))]
        daily = []
        for i in range(days):
            d = day_from + timedelta(days=i)
            s, e, _ = ist_range(d, d, 1)
            for p in team_rows(db, company, people, s, e, 1):
                daily.append([d.strftime("%d-%m-%Y %a"), p["name"], p["activity"]["dials"], p["activity"]["connected"],
                              p["results"]["visits_booked"], p["results"]["bookings"], p["score"]["total"]])
        sheets.append(("By day", ["Day", "Name", "Dials", "Connected", "Visits booked", "Bookings", "Score"], daily))
        money["Week"] = {20}
        label = f"{day_from.isoformat()}_to_{day_to.isoformat()}"
    else:
        if kind == "monthly" and not day_from:
            day_from = today.replace(day=1)
            day_to = day_to or today
        start, end, _ = ist_range(day_from, day_to, 30)
        d_from = (start + timedelta(hours=5, minutes=30)).date()
        d_to = (end + timedelta(hours=5, minutes=30)).date() - timedelta(days=1)
        label = f"{d_from.isoformat()}_to_{d_to.isoformat()}"
        users, projects = name_maps(db, user.company_id)
        if kind == "monthly":
            bookings = db.execute(select(Booking, Lead).join(Lead, Lead.id == Booking.lead_id).where(
                lead_scope(user), Booking.booking_date >= d_from, Booking.booking_date <= d_to)
                .order_by(Booking.booking_date)).all()
            visits = db.execute(select(SiteVisit, Lead).join(Lead, Lead.id == SiteVisit.lead_id).where(
                lead_scope(user), SiteVisit.scheduled_at >= start, SiteVisit.scheduled_at < end)
                .order_by(SiteVisit.scheduled_at)).all()
            b_rows = [[b.booking_date.strftime("%d-%m-%Y"), l.name, l.phone, projects.get(b.project_id) or "",
                       b.unit, b.deal_value, users.get(b.sales_owner_id) or "", users.get(b.telecaller_id) or "",
                       l.source or "", "Active" if b.status == "active" else f"Cancelled: {b.cancel_reason or ''}"]
                      for b, l in bookings]
            v_rows = [[ist(v.scheduled_at), l.name, l.phone, projects.get(v.project_id) or "",
                       users.get(v.sales_owner_id) or "", users.get(v.booked_by_id) or "", v.status.replace("_", " "),
                       v.feedback or v.cancel_reason or ""] for v, l in visits]
            per = defaultdict(lambda: [0, 0, 0, 0, 0])
            for v, _ in visits:
                if v.status != "cancelled":
                    p = per[users.get(v.sales_owner_id) or "No sales executive"]
                    p[0] += 1
                    p[1] += v.status == "done"
                    p[2] += v.status == "no_show"
            for b, _ in bookings:
                if b.status == "active":
                    p = per[users.get(b.sales_owner_id) or "No sales executive"]
                    p[3] += 1
                    p[4] += b.deal_value
            summary = [[n, *p, pct(p[3], p[1])] for n, p in sorted(per.items())]
            sheets = [
                ("Summary", ["Sales executive", "Visits", "Visits done", "No-shows", "Bookings", "Revenue",
                             "Visit to booking %"], summary),
                ("Bookings", ["Booking date", "Lead", "Phone", "Project", "Unit", "Deal value", "Sales executive",
                              "Telecaller", "Source", "Status"], b_rows),
                ("Site visits", ["When", "Lead", "Phone", "Project", "Sales executive", "Booked by", "Status",
                                 "Feedback or reason"], v_rows),
            ]
            money = {"Summary": {5}, "Bookings": {5}}
        elif kind == "source":
            rows = source_rows(db, user, start, end)
            sheets = [("Sources", ["Source", "Leads", "Connected", "Qualified", "Site visits", "Bookings", "Revenue",
                                   "Lead to visit %", "Lead to booking %", "Average first response (min)"],
                       [[r["source"], r["leads"], r["connected"], r["qualified"], r["visits"], r["bookings"],
                         r["revenue"], r["lead_to_visit_pct"], r["lead_to_booking_pct"], r["avg_first_response_min"]]
                        for r in rows]),
                      ("Speed to call", ["First call", "Leads", "Visits done", "Bookings", "Booking %"],
                       [[r["bucket"], r["leads"], r["visits"], r["bookings"], r["booking_pct"]]
                        for r in speed_vs_booking(db, user, start, end)])]
            money = {"Sources": {6}}
        else:  # lost
            events = db.execute(select(LeadEvent, Lead).join(Lead, Lead.id == LeadEvent.lead_id).where(
                lead_scope(user), LeadEvent.kind == "stage_changed", LeadEvent.at >= start, LeadEvent.at < end)
                .order_by(LeadEvent.at)).all()
            lost = [(e, l) for e, l in events if (e.data or {}).get("to") == "lost"]
            rows = [[ist(e.at), l.name, l.phone, projects.get(l.project_id) or "", l.source or "",
                     (e.data or {}).get("reason") or l.lost_reason or "", (e.data or {}).get("from", "").replace("_", " "),
                     users.get(l.owner_id) or "", users.get(l.sales_owner_id) or "", l.attempt_count,
                     "Yes" if l.stage == "lost" else f"Now {l.stage.replace('_', ' ')}"] for e, l in lost]
            reasons = Counter(r[5] or "No reason" for r in rows)
            sheets = [("Lost leads", ["Lost on", "Lead", "Phone", "Project", "Source", "Reason", "Stage before",
                                      "Telecaller", "Sales executive", "Call tries", "Still lost"], rows),
                      ("Reasons", ["Reason", "Leads", "Share %"],
                       [[r, n, pct(n, len(rows))] for r, n in reasons.most_common()])]
    data = workbook(sheets, money)
    audit(db, user, "report_downloaded", "report", None, report=kind, period=label)
    db.commit()
    name = f"{REPORTS[kind].replace(' ', '-').replace('-report', '')}_{label}.xlsx"
    return StreamingResponse(io.BytesIO(data), headers={"Content-Disposition": f'attachment; filename="{name}"'},
                             media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
