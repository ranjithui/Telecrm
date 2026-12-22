"""Site visits and bookings: the hand-over from telecaller to sales executive, and the closed deal."""

import uuid
from datetime import date, datetime, timedelta

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import SALES, Booking, FollowUp, Lead, SiteVisit, User
from ..timeutil import IST, iso_utc, utcnow
from .leads import (
    active_user,
    add_event,
    audit,
    change_stage,
    create_followup,
    get_company,
    refresh_next_followup,
    stage_kind,
)

VISIT_ACTION = "Site visit"
OPEN_VISIT = ("scheduled", "confirmed")
# Stages a lead can be in and still go (back) to "Site visit scheduled".
BEFORE_VISIT = ("new", "attempting", "connected", "qualified", "visit_scheduled")


def fmt_ist(t: datetime) -> str:
    """A stored UTC time as Indian time for messages, e.g. 'Sun 28 Dec, 11:00 AM'."""
    local = (t + timedelta(hours=5, minutes=30))
    return local.strftime("%a %d %b, %I:%M %p").replace(" 0", " ")


def open_visits(db: Session, lead: Lead) -> list[SiteVisit]:
    return list(db.scalars(select(SiteVisit).where(SiteVisit.lead_id == lead.id, SiteVisit.status.in_(OPEN_VISIT))
                           .order_by(SiteVisit.scheduled_at)))


def _close_followup(db: Session, v: SiteVisit, status: str) -> None:
    if v.followup_id:
        f = db.get(FollowUp, v.followup_id)
        if f and f.status == "open":
            f.status = status
            f.done_at = utcnow() if status == "done" else None


def schedule_visit(db: Session, lead: Lead, actor: User, at: datetime, sales_owner_id: uuid.UUID) -> SiteVisit:
    """Book a visit with a sales executive. The person booking it keeps the credit."""
    if at < utcnow() - timedelta(minutes=5):
        raise HTTPException(400, "The site visit time is in the past.")
    sales = active_user(db, lead.company_id, sales_owner_id, SALES)
    if lead.sales_owner_id != sales.id:
        lead.sales_owner_id = sales.id
        add_event(db, lead, "assigned", actor, role="sales", to=str(sales.id), to_name=sales.name)
    # Only one open visit per lead: booking a new one replaces the old.
    for old in open_visits(db, lead):
        old.status, old.cancel_reason = "cancelled", "Replaced by a new visit"
        _close_followup(db, old, "cancelled")
    f = create_followup(db, lead, at, VISIT_ACTION, actor, assignee_id=sales.id)
    db.flush()
    booker = lead.owner_id if actor.id == sales.id and lead.owner_id else actor.id
    v = SiteVisit(company_id=lead.company_id, lead_id=lead.id, project_id=lead.project_id, scheduled_at=at,
                  sales_owner_id=sales.id, booked_by_id=booker, followup_id=f.id)
    db.add(v)
    db.flush()
    add_event(db, lead, "visit_scheduled", actor, at=iso_utc(at), sales=sales.name, visit_id=str(v.id))
    if stage_kind(db, lead.company_id, lead.stage) == "open" and lead.stage in BEFORE_VISIT:
        change_stage(db, lead, "visit_scheduled", actor, check_permission=False)
    lead.last_activity_at = utcnow()
    return v


def _visit(db: Session, lead: Lead, visit_id: uuid.UUID) -> SiteVisit:
    v = db.get(SiteVisit, visit_id)
    if not v or v.lead_id != lead.id:
        raise HTTPException(404, "Site visit not found.")
    return v


def _must_be_open(v: SiteVisit) -> None:
    if v.status not in OPEN_VISIT:
        raise HTTPException(409, "This visit is already closed.")


def confirm_visit(db: Session, lead: Lead, v: SiteVisit, actor: User) -> None:
    _must_be_open(v)
    v.status = "confirmed"
    add_event(db, lead, "visit_confirmed", actor, at=iso_utc(v.scheduled_at))
    lead.last_activity_at = utcnow()


def complete_visit(db: Session, lead: Lead, v: SiteVisit, actor: User, feedback: str) -> None:
    _must_be_open(v)
    if not feedback.strip():
        raise HTTPException(400, "Write how the visit went.")
    now = utcnow()
    v.status, v.feedback, v.done_at = "done", feedback.strip(), now
    _close_followup(db, v, "done")
    add_event(db, lead, "visit_done", actor, feedback=v.feedback)
    if stage_kind(db, lead.company_id, lead.stage) == "open" and lead.stage in BEFORE_VISIT:
        change_stage(db, lead, "visit_done", actor, check_permission=False)
    lead.last_activity_at = now
    refresh_next_followup(db, lead)


def no_show_visit(db: Session, lead: Lead, v: SiteVisit, actor: User) -> None:
    """The customer did not come: the lead goes back to its telecaller to book again."""
    from .rules import add_alert, next_working_time, rules_for

    _must_be_open(v)
    now = utcnow()
    v.status = "no_show"
    _close_followup(db, v, "cancelled")
    add_event(db, lead, "visit_no_show", actor, at=iso_utc(v.scheduled_at))
    if lead.stage == "visit_scheduled":
        change_stage(db, lead, "qualified", actor, check_permission=False)
    company = get_company(db, lead.company_id)
    owner = lead.owner_id or v.booked_by_id
    create_followup(db, lead, next_working_time(rules_for(company), now + timedelta(minutes=30)),
                    "Reschedule site visit", actor, assignee_id=owner)
    if owner:
        add_alert(db, lead.company_id, owner, "visit_no_show",
                  f"{lead.name} did not come for the site visit. Call to book a new time.",
                  f"noshow:{v.id}", lead.id)
    lead.last_activity_at = now


def cancel_visit(db: Session, lead: Lead, v: SiteVisit, actor: User, reason: str) -> None:
    _must_be_open(v)
    v.status, v.cancel_reason = "cancelled", (reason.strip() or "Cancelled")[:200]
    _close_followup(db, v, "cancelled")
    add_event(db, lead, "visit_cancelled", actor, reason=v.cancel_reason)
    if lead.stage == "visit_scheduled" and not open_visits(db, lead):
        change_stage(db, lead, "qualified", actor, check_permission=False)
    lead.last_activity_at = utcnow()
    refresh_next_followup(db, lead)


def reschedule_visit(db: Session, lead: Lead, v: SiteVisit, actor: User, at: datetime) -> None:
    _must_be_open(v)
    if at < utcnow():
        raise HTTPException(400, "The new time is in the past.")
    old = v.scheduled_at
    v.scheduled_at, v.status = at, "scheduled"
    if v.followup_id and (f := db.get(FollowUp, v.followup_id)) and f.status == "open":
        f.due_at = at
    add_event(db, lead, "visit_rescheduled", actor, at=iso_utc(at), was=iso_utc(old))
    lead.last_activity_at = utcnow()
    refresh_next_followup(db, lead)


def cancel_open_visits(db: Session, lead: Lead, reason: str) -> None:
    for v in open_visits(db, lead):
        v.status, v.cancel_reason = "cancelled", reason[:200]


# ---- Bookings ----

def active_booking(db: Session, lead: Lead) -> Booking | None:
    return db.scalar(select(Booking).where(Booking.lead_id == lead.id, Booking.status == "active")
                     .order_by(Booking.created_at.desc()))


def credit_telecaller(db: Session, lead: Lead) -> uuid.UUID | None:
    """The telecaller who booked the last visit keeps credit for the booking."""
    v = db.scalar(select(SiteVisit).where(SiteVisit.lead_id == lead.id, SiteVisit.status != "cancelled")
                  .order_by(SiteVisit.scheduled_at.desc()))
    return (v.booked_by_id if v and v.booked_by_id else None) or lead.owner_id


def create_booking(db: Session, lead: Lead, actor: User, unit: str, deal_value: int, booking_date: date) -> Booking:
    if not unit or not unit.strip():
        raise HTTPException(400, "Enter the unit or plot booked.")
    if not deal_value or deal_value <= 0:
        raise HTTPException(400, "Enter the deal value in rupees.")
    today = (utcnow() + timedelta(hours=5, minutes=30)).date()
    if booking_date > today:
        raise HTTPException(400, "The booking date cannot be in the future.")
    b = Booking(company_id=lead.company_id, lead_id=lead.id, project_id=lead.project_id, unit=unit.strip()[:100],
                deal_value=int(deal_value), booking_date=booking_date,
                sales_owner_id=lead.sales_owner_id or (actor.id if SALES in (actor.roles or []) else None),
                telecaller_id=credit_telecaller(db, lead), created_by=actor.id)
    db.add(b)
    lead.unit, lead.deal_value = b.unit, b.deal_value
    add_event(db, lead, "booked", actor, unit=b.unit, deal_value=b.deal_value, booking_date=booking_date.isoformat())
    audit(db, actor, "booking_created", "lead", lead.id, unit=b.unit, deal_value=b.deal_value)
    return b


def cancel_booking(db: Session, lead: Lead, actor: User | None, reason: str) -> None:
    b = active_booking(db, lead)
    if not b:
        return
    b.status, b.cancel_reason = "cancelled", (reason or "Cancelled")[:200]
    add_event(db, lead, "booking_cancelled", actor, reason=b.cancel_reason, deal_value=b.deal_value)
    if actor is not None:
        audit(db, actor, "booking_cancelled", "lead", lead.id, reason=b.cancel_reason)


# ---- Stage moves that need details (lead page and pipeline board) ----

def move_stage(db: Session, lead: Lead, actor: User, key: str, *, lost_reason: str | None = None,
               visit_at: datetime | None = None, sales_owner_id: uuid.UUID | None = None,
               visit_feedback: str | None = None, unit: str | None = None, deal_value: int | None = None,
               booking_date: date | None = None) -> None:
    """Change the stage, asking for what that stage needs (see the spec's stage table)."""
    from .leads import allowed_stages

    if key == lead.stage:
        return
    if key not in allowed_stages(db, actor):
        change_stage(db, lead, key, actor)  # raises the permission message
    if key == "visit_scheduled":
        if open_visits(db, lead):
            change_stage(db, lead, key, actor)
        else:
            if not visit_at or not sales_owner_id:
                raise HTTPException(400, "Choose the site visit date and the sales executive.")
            schedule_visit(db, lead, actor, visit_at, sales_owner_id)
            if lead.stage != key:
                change_stage(db, lead, key, actor)
        return
    if key == "visit_done":
        if not visit_feedback or not visit_feedback.strip():
            raise HTTPException(400, "Write how the site visit went.")
        visits = open_visits(db, lead)
        if visits:
            complete_visit(db, lead, visits[0], actor, visit_feedback)
        else:
            now = utcnow()
            v = SiteVisit(company_id=lead.company_id, lead_id=lead.id, project_id=lead.project_id, scheduled_at=now,
                          sales_owner_id=lead.sales_owner_id or actor.id, booked_by_id=lead.owner_id,
                          status="done", feedback=visit_feedback.strip(), done_at=now)
            db.add(v)
            add_event(db, lead, "visit_done", actor, feedback=v.feedback)
        if lead.stage != key:
            change_stage(db, lead, key, actor)
        return
    if key == "negotiation":
        if not unit or not unit.strip() or not deal_value or deal_value <= 0:
            raise HTTPException(400, "Enter the unit or plot and the quoted price.")
        lead.unit, lead.deal_value = unit.strip()[:100], int(deal_value)
        add_event(db, lead, "quoted", actor, unit=lead.unit, deal_value=lead.deal_value)
        change_stage(db, lead, key, actor)
        return
    if key == "booked":
        if not booking_date:
            raise HTTPException(400, "Enter the unit, the deal value and the booking date.")
        create_booking(db, lead, actor, unit or "", deal_value or 0, booking_date)
        cancel_open_visits(db, lead, "Booked")
        change_stage(db, lead, key, actor)
        return
    change_stage(db, lead, key, actor, lost_reason=lost_reason)
