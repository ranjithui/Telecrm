"""Rules for changing leads: stages, outcomes, follow-ups, assignment and the timeline."""

import uuid
from datetime import datetime

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..deps import has_role
from ..models import (
    MANAGER,
    SALES,
    TEAM_LEADER,
    TELECALLER,
    AuditLog,
    Company,
    FollowUp,
    Lead,
    LeadEvent,
    Outcome,
    SiteVisit,
    Stage,
    User,
)
from ..timeutil import iso_utc, utcnow

CLOSED_KINDS = {"won", "lost", "invalid"}
# Follow-ups the rules create after an unanswered call.
RETRY_PREFIX = "Retry call"


def add_event(db: Session, lead: Lead, kind: str, actor: User | None, **data) -> LeadEvent:
    ev = LeadEvent(company_id=lead.company_id, lead_id=lead.id, actor_id=actor.id if actor else None,
                   kind=kind, data=data, at=utcnow())
    db.add(ev)
    return ev


def audit(db: Session, actor: User, action: str, entity: str, entity_id, **data) -> None:
    db.add(AuditLog(company_id=actor.company_id, actor_id=actor.id, action=action, entity=entity,
                    entity_id=str(entity_id) if entity_id else None, data=data, at=utcnow()))


def stages_by_key(db: Session, company_id: uuid.UUID) -> dict[str, Stage]:
    rows = db.scalars(select(Stage).where(Stage.company_id == company_id).order_by(Stage.position))
    return {s.key: s for s in rows}


def stage_kind(db: Session, company_id: uuid.UUID, key: str) -> str:
    s = stages_by_key(db, company_id).get(key)
    return s.kind if s else "open"


def allowed_stages(db: Session, user: User) -> list[str]:
    """Stages this user may move a lead to. Telecallers cannot close sales."""
    stages = stages_by_key(db, user.company_id)
    if has_role(user, SALES, TEAM_LEADER, MANAGER):
        return list(stages)
    return [k for k, s in stages.items() if not s.sales_only]


def get_company(db: Session, company_id: uuid.UUID) -> Company:
    return db.get(Company, company_id)


def change_stage(db: Session, lead: Lead, new_key: str, actor: User | None,
                 lost_reason: str | None = None, check_permission: bool = True) -> None:
    stages = stages_by_key(db, lead.company_id)
    if new_key not in stages:
        raise HTTPException(400, "Unknown stage.")
    if new_key == lead.stage:
        return
    if check_permission and actor is not None and new_key not in allowed_stages(db, actor):
        raise HTTPException(403, f"Only sales executives, team leaders or managers can move a lead to {stages[new_key].name}.")
    new = stages[new_key]
    if new.kind == "lost":
        if not lost_reason:
            raise HTTPException(400, "Choose a lost reason.")
    old = lead.stage
    now = utcnow()
    lead.stage = new_key
    lead.stage_changed_at = now
    lead.last_activity_at = now
    lead.lost_reason = lost_reason if new.kind == "lost" else None
    from .visits import cancel_booking, cancel_open_visits
    if new.kind in CLOSED_KINDS or new.kind == "nurture":
        cancel_open_followups(db, lead)
        cancel_open_visits(db, lead, f"Lead moved to {new.name}")
    if old in stages and stages[old].kind == "won":
        # Leaving Booked means the deal fell through: it no longer counts as revenue.
        cancel_booking(db, lead, actor, f"Moved to {new.name}" + (f": {lost_reason}" if lost_reason else ""))
    data = {"from": old, "to": new_key}
    if lost_reason and new.kind == "lost":
        data["reason"] = lost_reason
    add_event(db, lead, "stage_changed", actor, **data)
    if actor is not None:
        audit(db, actor, "stage_changed", "lead", lead.id, **data)
    from .rules import refresh_score
    refresh_score(db, lead)


def refresh_next_followup(db: Session, lead: Lead) -> None:
    db.flush()
    lead.next_followup_at = db.scalar(
        select(func.min(FollowUp.due_at)).where(FollowUp.lead_id == lead.id, FollowUp.status == "open")
    )


def cancel_open_followups(db: Session, lead: Lead) -> None:
    for f in db.scalars(select(FollowUp).where(FollowUp.lead_id == lead.id, FollowUp.status == "open")):
        f.status = "cancelled"
    lead.next_followup_at = None


def create_followup(db: Session, lead: Lead, due_at: datetime, action: str, actor: User | None,
                    assignee_id: uuid.UUID | None = None) -> FollowUp:
    assignee = assignee_id or lead.owner_id or (actor.id if actor else None)
    f = FollowUp(company_id=lead.company_id, lead_id=lead.id, assignee_id=assignee, due_at=due_at,
                 action=action.strip() or "Follow up", created_by=actor.id if actor else None)
    db.add(f)
    add_event(db, lead, "followup_set", actor, due_at=iso_utc(due_at), action=f.action,
              assignee_id=str(assignee) if assignee else None)
    refresh_next_followup(db, lead)
    return f


def complete_followup(db: Session, f: FollowUp, lead: Lead, actor: User) -> None:
    if f.status != "open":
        raise HTTPException(409, "This follow-up is already closed.")
    if db.scalar(select(SiteVisit.id).where(SiteVisit.followup_id == f.id)):
        raise HTTPException(409, "Record this site visit as done or no-show on the lead page or the Site visits page.")
    f.status = "done"
    f.done_at = utcnow()
    lead.last_activity_at = f.done_at
    add_event(db, lead, "followup_done", actor, action=f.action)
    refresh_next_followup(db, lead)


def active_user(db: Session, company_id: uuid.UUID, user_id: uuid.UUID, role: str | None = None) -> User:
    u = db.get(User, user_id)
    if not u or u.company_id != company_id or not u.active:
        raise HTTPException(400, "That user is not active.")
    if role and role not in (u.roles or []):
        raise HTTPException(400, f"{u.name} does not have the {role.replace('_', ' ')} role.")
    return u


def record_outcome(db: Session, lead: Lead, actor: User, outcome_key: str, note: str = "",
                   followup_at: datetime | None = None, followup_action: str | None = None,
                   visit_at: datetime | None = None, sales_owner_id: uuid.UUID | None = None,
                   lost_reason: str | None = None, budget: str | None = None,
                   buying_timeline: str | None = None, decision_maker: bool | None = None) -> None:
    """Save the result of a conversation and apply its effect on the stage."""
    from .rules import refresh_score, schedule_retry

    outcome = db.scalar(select(Outcome).where(Outcome.company_id == lead.company_id,
                                              Outcome.key == outcome_key, Outcome.active.is_(True)))
    if not outcome:
        raise HTTPException(400, "Unknown outcome.")
    if outcome.needs_followup and not followup_at:
        raise HTTPException(400, f"“{outcome.name}” needs a next follow-up date and time.")
    if outcome_key == "site_visit_booked" and (not visit_at or not sales_owner_id):
        raise HTTPException(400, "Choose the site visit date and the sales executive.")

    now = utcnow()
    data = {"outcome": outcome_key, "name": outcome.name}
    if note:
        data["note"] = note
    add_event(db, lead, "outcome", actor, **data)
    lead.last_activity_at = now
    if lead.first_called_at is None:
        lead.first_called_at = now

    # What the customer told us on the call.
    edited = []
    if budget and budget.strip() and budget.strip() != (lead.budget or ""):
        lead.budget = budget.strip()[:100]
        edited.append("budget")
    if buying_timeline and buying_timeline != lead.buying_timeline:
        lead.buying_timeline = buying_timeline
        edited.append("buying_timeline")
    if decision_maker is not None and decision_maker != lead.decision_maker:
        lead.decision_maker = decision_maker
        edited.append("decision_maker")
    if edited:
        add_event(db, lead, "edited", actor, fields=edited)

    # This call was the follow-up that was due: close it (site visits stay with the sales executive).
    # Automatic retries are replaced by whatever this call decides.
    for f in db.scalars(select(FollowUp).where(FollowUp.lead_id == lead.id, FollowUp.status == "open",
                                               FollowUp.action != "Site visit")):
        if f.action.startswith(RETRY_PREFIX):
            f.status = "cancelled"
        elif f.assignee_id == actor.id and f.due_at <= now:
            f.status, f.done_at = "done", now
            add_event(db, lead, "followup_done", actor, action=f.action)
    refresh_next_followup(db, lead)

    if outcome_key == "not_answered":
        lead.attempt_count += 1
        if lead.stage == "new":
            change_stage(db, lead, "attempting", actor)
    elif outcome_key in ("interested", "call_back_later"):
        if lead.stage in ("new", "attempting"):
            change_stage(db, lead, "connected", actor)
    elif outcome_key == "site_visit_booked":
        from .visits import schedule_visit
        schedule_visit(db, lead, actor, visit_at, sales_owner_id)
    elif outcome_key == "not_interested":
        change_stage(db, lead, "lost", actor, lost_reason=lost_reason or "Not interested")
    elif outcome_key == "wrong_number":
        change_stage(db, lead, "invalid", actor)

    if followup_at:
        create_followup(db, lead, followup_at, followup_action or outcome.name, actor)
    elif outcome_key == "not_answered":
        schedule_retry(db, lead, actor, get_company(db, lead.company_id))
    refresh_score(db, lead)


def assign_owner(db: Session, lead: Lead, owner: User | None, actor: User | None, reason: str = "") -> None:
    old = lead.owner_id
    new = owner.id if owner else None
    if old == new:
        return
    lead.owner_id = new
    # The speed-to-call clock starts again for the new owner.
    lead.assigned_at = utcnow()
    # Open follow-ups move with the lead.
    for f in db.scalars(select(FollowUp).where(FollowUp.lead_id == lead.id, FollowUp.status == "open",
                                               FollowUp.assignee_id == old)):
        f.assignee_id = new
    add_event(db, lead, "assigned", actor, role="telecaller", to=str(new) if new else None,
              to_name=owner.name if owner else None, reason=reason or None)


class RoundRobin:
    """Hands out telecallers in turn, carrying on from where the last import stopped."""

    def __init__(self, db: Session, company: Company, user_ids: list[uuid.UUID] | None):
        q = select(User).where(User.company_id == company.id, User.active.is_(True))
        users = [u for u in db.scalars(q) if TELECALLER in (u.roles or [])]
        if user_ids:
            wanted = set(user_ids)
            users = [u for u in users if u.id in wanted]
        if not users:
            raise HTTPException(400, "No active telecallers to assign leads to.")
        self.users = sorted(users, key=lambda u: (u.name.lower(), str(u.id)))
        self.company = company
        last = (company.settings or {}).get("rr_last_user")
        ids = [str(u.id) for u in self.users]
        self.i = (ids.index(last) + 1) % len(ids) if last in ids else 0
        self.counts: dict[str, int] = {}

    def next(self) -> User:
        u = self.users[self.i]
        self.i = (self.i + 1) % len(self.users)
        self.counts[u.name] = self.counts.get(u.name, 0) + 1
        settings = dict(self.company.settings or {})
        settings["rr_last_user"] = str(u.id)
        self.company.settings = settings
        return u
