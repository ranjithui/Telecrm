"""Site visits: week calendar, today's visits and their outcomes."""

import uuid
from datetime import date, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import current_user, get_visible_lead, has_role, lead_scope
from ..models import MANAGER, SALES, TEAM_LEADER, Booking, Lead, SiteVisit, User
from ..schemas import LeadDetail, VisitAction, VisitIn
from ..services.visits import (
    cancel_visit,
    complete_visit,
    confirm_visit,
    no_show_visit,
    reschedule_visit,
    schedule_visit,
)
from ..timeutil import utcnow
from .leads import lead_detail, name_maps, should_mask, visit_out

router = APIRouter(tags=["visits"])


def ist_days(day_from: date, day_to: date) -> tuple[datetime, datetime]:
    start = datetime.combine(day_from, datetime.min.time()) - timedelta(hours=5, minutes=30)
    end = datetime.combine(day_to, datetime.min.time()) + timedelta(days=1) - timedelta(hours=5, minutes=30)
    return start, end


@router.get("/visits")
def list_visits(day_from: date | None = None, day_to: date | None = None, sales_owner_id: uuid.UUID | None = None,
                user: User = Depends(current_user), db: Session = Depends(get_db)):
    today = (utcnow() + timedelta(hours=5, minutes=30)).date()
    day_from = day_from or today - timedelta(days=today.weekday())
    day_to = day_to or day_from + timedelta(days=6)
    if day_to < day_from or (day_to - day_from).days > 62:
        raise HTTPException(400, "Choose up to two months.")
    start, end = ist_days(day_from, day_to)
    q = (select(SiteVisit, Lead).join(Lead, Lead.id == SiteVisit.lead_id)
         .where(lead_scope(user), SiteVisit.scheduled_at >= start, SiteVisit.scheduled_at < end)
         .order_by(SiteVisit.scheduled_at))
    if sales_owner_id:
        q = q.where(SiteVisit.sales_owner_id == sales_owner_id)
    users, projects = name_maps(db, user.company_id)
    mask = should_mask(db, user)
    rows = db.execute(q).all()
    items = [visit_out(v, lead, users, projects, mask) for v, lead in rows]
    counted = [v for v, _ in rows if v.status != "cancelled"]

    # Visit-to-booking rate over the last 90 days: leads with a visit done that went on to book.
    since = utcnow() - timedelta(days=90)
    done_leads = set(db.scalars(select(SiteVisit.lead_id).join(Lead, Lead.id == SiteVisit.lead_id)
                                .where(lead_scope(user), SiteVisit.status == "done", SiteVisit.done_at >= since)))
    booked = set(db.scalars(select(Booking.lead_id).where(Booking.lead_id.in_(done_leads), Booking.status == "active"))) \
        if done_leads else set()
    return {
        "day_from": day_from.isoformat(), "day_to": day_to.isoformat(), "items": items,
        "stats": {
            "total": len(counted),
            "confirmed": sum(1 for v in counted if v.status == "confirmed"),
            "done": sum(1 for v in counted if v.status == "done"),
            "no_show": sum(1 for v in counted if v.status == "no_show"),
            "upcoming": sum(1 for v in counted if v.status in ("scheduled", "confirmed")),
            "visit_to_booking_pct": round(100 * len(booked) / len(done_leads)) if done_leads else None,
            "visits_done_90d": len(done_leads),
            "booked_90d": len(booked),
        },
    }


@router.post("/leads/{lead_id}/visits", response_model=LeadDetail)
def add_visit(lead_id: uuid.UUID, body: VisitIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    lead = get_visible_lead(db, user, lead_id)
    schedule_visit(db, lead, user, body.at, body.sales_owner_id)
    db.commit()
    return lead_detail(db, user, lead)


def _load(db: Session, user: User, visit_id: uuid.UUID) -> tuple[SiteVisit, Lead]:
    v = db.get(SiteVisit, visit_id)
    if not v or v.company_id != user.company_id:
        raise HTTPException(404, "Site visit not found.")
    return v, get_visible_lead(db, user, v.lead_id)


def _sales_side(user: User) -> None:
    if not has_role(user, SALES, TEAM_LEADER, MANAGER):
        raise HTTPException(403, "Only the sales executive, team leaders or managers record the visit result.")


@router.post("/visits/{visit_id}/{action}", response_model=LeadDetail)
def visit_action(visit_id: uuid.UUID, action: str, body: VisitAction | None = None,
                 user: User = Depends(current_user), db: Session = Depends(get_db)):
    body = body or VisitAction()
    v, lead = _load(db, user, visit_id)
    if action == "confirm":
        confirm_visit(db, lead, v, user)
    elif action == "done":
        _sales_side(user)
        complete_visit(db, lead, v, user, body.feedback)
    elif action == "no-show":
        _sales_side(user)
        no_show_visit(db, lead, v, user)
    elif action == "cancel":
        cancel_visit(db, lead, v, user, body.reason)
    elif action == "reschedule":
        if not body.at:
            raise HTTPException(400, "Choose the new date and time.")
        reschedule_visit(db, lead, v, user, body.at)
    else:
        raise HTTPException(404, "Unknown action.")
    db.commit()
    return lead_detail(db, user, lead)


