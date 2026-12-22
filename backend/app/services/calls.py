"""Calls uploaded from the telecaller app's reading of the phone's call history.

Only calls with lead numbers reach the server; the app filters on the phone and the server checks again,
so a personal call is never stored. Nothing here handles audio: there is no recording.
"""

from datetime import datetime

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from ..deps import lead_scope
from ..models import Call, Device, FollowUp, Lead, User
from ..phones import normalize_phone
from .leads import add_event, refresh_next_followup

CALLBACK_ACTION = "Call back now"
DIRECTIONS = ("out", "in", "missed", "rejected")


def find_lead(db: Session, user: User, phone: str) -> Lead | None:
    """The lead with this number among the leads this user may see."""
    return db.scalar(select(Lead).where(lead_scope(user), or_(Lead.phone == phone, Lead.alt_phone == phone))
                     .order_by(Lead.created_at))


def _open_callbacks(db: Session, lead: Lead) -> list[FollowUp]:
    return list(db.scalars(select(FollowUp).where(FollowUp.lead_id == lead.id, FollowUp.status == "open",
                                                  FollowUp.action == CALLBACK_ACTION)))


def save_call(db: Session, user: User, device: Device, *, client_call_id: str, phone_raw: str, direction: str,
              started_at: datetime, duration_s: int, on_work_sim: bool | None, placed_from_app: bool,
              sim_label: str | None) -> tuple[str, Call | None]:
    """Store one call. Returns (status, call): saved, duplicate or not_lead."""
    existing = db.scalar(select(Call).where(Call.device_id == device.id, Call.client_call_id == client_call_id))
    if existing:
        return "duplicate", existing
    phone = normalize_phone(phone_raw)
    lead = find_lead(db, user, phone) if phone else None
    if not lead:
        return "not_lead", None

    direction = direction if direction in DIRECTIONS else "out"
    answered = direction in ("out", "in") and duration_s > 0
    call = Call(company_id=user.company_id, lead_id=lead.id, user_id=user.id, device_id=device.id,
                client_call_id=client_call_id, phone=phone, direction=direction, started_at=started_at,
                duration_s=max(0, duration_s), answered=answered, on_work_sim=on_work_sim,
                placed_from_app=placed_from_app, sim_label=sim_label)
    db.add(call)
    db.flush()
    ev = add_event(db, lead, "call", user, call_id=str(call.id), direction=direction, duration_s=call.duration_s,
                   answered=answered, sim=sim_label, from_app=placed_from_app)
    ev.at = started_at
    if started_at > (lead.last_activity_at or started_at):
        lead.last_activity_at = started_at

    if direction in ("missed", "rejected"):
        # A lead tried to reach us: put a "Call back now" task at the top of the owner's queue.
        if not _open_callbacks(db, lead):
            db.add(FollowUp(company_id=lead.company_id, lead_id=lead.id, assignee_id=lead.owner_id or user.id,
                            due_at=started_at, action=CALLBACK_ACTION, created_by=user.id))
            db.flush()
            refresh_next_followup(db, lead)
    elif direction == "out":
        # Calling the lead back closes any "Call back now" task raised before this call.
        for f in _open_callbacks(db, lead):
            if f.due_at <= started_at:
                f.status, f.done_at = "done", started_at
        db.flush()
        refresh_next_followup(db, lead)
    if direction == "out" or answered:
        # Speed-to-call is met by the first call made to (or answered from) the lead.
        if lead.first_called_at is None or started_at < lead.first_called_at:
            lead.first_called_at = started_at
    from .rules import refresh_score
    refresh_score(db, lead)
    return "saved", call


def device_summary(device: Device) -> dict:
    return {"id": str(device.id), "status": device.status, "sim_type": device.sim_type,
            "ownership": device.ownership, "work_sim_label": device.work_sim_label}
