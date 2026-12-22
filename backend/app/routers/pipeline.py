"""Sales pipeline board: deals from Qualified to Booked, with values, days in stage and stuck deals."""

import uuid
from collections import Counter, defaultdict
from datetime import timedelta

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import current_user, lead_scope
from ..models import Booking, Company, Lead, LeadEvent, SiteVisit, Stage, User
from ..services.rules import rules_for
from ..timeutil import iso_utc, utcnow
from .leads import name_maps

router = APIRouter(tags=["pipeline"])

FIRST_STAGE = "qualified"


@router.get("/pipeline")
def pipeline(project_id: uuid.UUID | None = None, sales_owner_id: uuid.UUID | None = None,
             owner_id: uuid.UUID | None = None, user: User = Depends(current_user), db: Session = Depends(get_db)):
    company = db.get(Company, user.company_id)
    rules = rules_for(company)
    now = utcnow()
    stages = list(db.scalars(select(Stage).where(Stage.company_id == user.company_id).order_by(Stage.position)))
    first = next((s.position for s in stages if s.key == FIRST_STAGE), 0)
    columns = [s for s in stages if (s.kind == "open" and s.position >= first) or s.kind == "won"]
    open_keys = [s.key for s in columns if s.kind == "open"]
    won_keys = [s.key for s in columns if s.kind == "won"]

    conds = [lead_scope(user)]
    if project_id:
        conds.append(Lead.project_id == project_id)
    if sales_owner_id:
        conds.append(Lead.sales_owner_id == sales_owner_id)
    if owner_id:
        conds.append(Lead.owner_id == owner_id)
    leads = list(db.scalars(select(Lead).where(*conds, Lead.stage.in_(open_keys))))

    # Booked column: bookings dated this month (India time).
    today = (now + timedelta(hours=5, minutes=30)).date()
    month_start = today.replace(day=1)
    booked = db.execute(select(Booking, Lead).join(Lead, Lead.id == Booking.lead_id).where(
        *conds, Booking.status == "active", Booking.booking_date >= month_start)).all()

    next_visit = {}
    if leads:
        for v in db.scalars(select(SiteVisit).where(SiteVisit.lead_id.in_([l.id for l in leads]),
                                                    SiteVisit.status.in_(("scheduled", "confirmed")))
                            .order_by(SiteVisit.scheduled_at)):
            next_visit.setdefault(v.lead_id, v)

    users, projects = name_maps(db, user.company_id)
    stale_days = {"qualified": rules["stale_qualified_days"], "visit_done": rules["stale_negotiation_days"],
                  "negotiation": rules["stale_negotiation_days"]}

    def card(lead: Lead, value: int | None, extra: dict) -> dict:
        days = max(0, (now - lead.stage_changed_at).days)
        idle = (now - lead.last_activity_at).days
        v = next_visit.get(lead.id)
        stuck = None
        if lead.stage in stale_days and idle >= stale_days[lead.stage]:
            stuck = f"No activity for {idle} days"
        elif lead.stage == "visit_scheduled" and v and v.scheduled_at < now - timedelta(hours=12):
            stuck = "Visit result not recorded"
        elif lead.stage == "visit_scheduled" and not v:
            stuck = "No visit booked"
        return {"id": str(lead.id), "name": lead.name, "stage": lead.stage, "project": projects.get(lead.project_id),
                "owner": users.get(lead.owner_id), "sales_owner": users.get(lead.sales_owner_id),
                "value": value, "unit": lead.unit, "days_in_stage": days, "stuck": stuck, "score": lead.score or 0,
                "next_visit_at": iso_utc(v.scheduled_at) if v else None, **extra}

    by_stage: dict[str, list] = defaultdict(list)
    for lead in leads:
        by_stage[lead.stage].append(card(lead, lead.deal_value, {}))
    for b, lead in booked:
        by_stage[won_keys[0] if won_keys else "booked"].append(
            card(lead, b.deal_value, {"booking_date": b.booking_date.isoformat(), "stage": lead.stage}))

    out_cols, expected, open_value, no_value = [], 0, 0, 0
    for s in columns:
        cards = sorted(by_stage.get(s.key, []), key=lambda c: (-(c["stuck"] is not None), -c["days_in_stage"]))
        value = sum(c["value"] or 0 for c in cards)
        out_cols.append({"key": s.key, "name": s.name, "kind": s.kind, "probability": s.probability,
                         "count": len(cards), "value": value, "cards": cards})
        if s.kind == "open":
            open_value += value
            expected += value * s.probability / 100
            no_value += sum(1 for c in cards if not c["value"])

    # Lost reasons and average days in each stage, over the last 180 days.
    since = now - timedelta(days=180)
    scoped = select(Lead.id).where(*conds)
    events = list(db.scalars(select(LeadEvent).where(
        LeadEvent.lead_id.in_(scoped), LeadEvent.kind == "stage_changed", LeadEvent.at >= since)
        .order_by(LeadEvent.lead_id, LeadEvent.at)))
    lost = Counter((e.data or {}).get("reason") or "No reason" for e in events if (e.data or {}).get("to") == "lost")
    spans: dict[str, list[float]] = defaultdict(list)
    entered: dict = {}
    for e in events:
        d = e.data or {}
        key = (e.lead_id, d.get("from"))
        if key in entered:
            spans[d.get("from")].append((e.at - entered.pop(key)).total_seconds() / 86400)
        entered[(e.lead_id, d.get("to"))] = e.at
    avg_days = {s.key: round(sum(spans[s.key]) / len(spans[s.key]), 1) if spans.get(s.key) else None
                for s in columns if s.kind == "open"}

    return {
        "columns": out_cols,
        "summary": {
            "open_deals": sum(c["count"] for c in out_cols if c["kind"] == "open"),
            "open_value": open_value,
            "expected_value": round(expected),
            "deals_without_value": no_value,
            "booked_this_month": len(booked),
            "booked_value_this_month": sum(b.deal_value for b, _ in booked),
            "stuck": sum(1 for c in out_cols for x in c["cards"] if x["stuck"] and c["kind"] == "open"),
        },
        "lost_reasons": [{"reason": r, "count": n} for r, n in lost.most_common()],
        "avg_days_in_stage": avg_days,
    }
