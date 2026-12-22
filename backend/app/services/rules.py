"""Phase 3 rules: working hours, speed-to-call, auto-retries, stale leads, alerts and the intent score.

Every time and count has a default here that admins can change in Settings › Rules and targets.
All checks look at the data as it is now, so a check that was missed (the server was asleep)
simply happens at the next run.
"""

import logging
import threading
import time as _time
import uuid
from datetime import date, datetime, time, timedelta

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..models import MANAGER, TELECALLER, Alert, Call, Company, FollowUp, Lead, LeadEvent, SiteVisit, Stage, User
from ..timeutil import IST, to_utc_naive, utcnow

log = logging.getLogger("rules")

DEFAULT_RULES = {
    "speed_remind_min": 5,
    "speed_escalate_min": 10,
    "speed_reassign_min": 30,
    "retry_hours": [2, 24, 72, 120, 168],
    "max_tries": 6,
    "stale_qualified_days": 3,
    "stale_negotiation_days": 5,
    "work_start": "09:30",
    "work_end": "19:00",
    "work_days": [0, 1, 2, 3, 4, 5],  # Monday = 0
}

DEFAULT_POINTS = {
    "visit_done": 30,
    "visit_booked": 20,
    "budget": 15,
    "called_back": 15,
    "timeline_0_3": 10,
    "decision_maker": 10,
    "long_call": 5,
    "long_call_max": 15,
    "interested": 10,
    "three_unanswered": -10,
    "no_contact_7d": -10,
}

POINT_NAMES = {
    "visit_done": "Site visit done",
    "visit_booked": "Site visit booked",
    "budget": "Budget confirmed",
    "called_back": "Called back on their own",
    "timeline_0_3": "Buying in 0–3 months",
    "decision_maker": "Decision maker on the call",
    "long_call": "Each connected call over 3 minutes",
    "long_call_max": "Most points from long calls",
    "interested": "Outcome Interested",
    "three_unanswered": "3 unanswered calls in a row",
    "no_contact_7d": "No contact for 7 days",
}

HOT, WARM = 70, 40


def rules_for(company: Company) -> dict:
    return {**DEFAULT_RULES, **((company.settings or {}).get("rules") or {})}


def points_for(company: Company) -> dict:
    return {**DEFAULT_POINTS, **((company.settings or {}).get("score_points") or {})}


def score_label(score: int) -> str:
    return "hot" if score >= HOT else "warm" if score >= WARM else "cold"


# ---- Working hours (India time) ----

def _hm(text: str) -> time:
    h, m = text.split(":")
    return time(int(h), int(m))


def _windows(rules: dict, start_utc: datetime, end_utc: datetime):
    """Working periods (naive UTC) that overlap start..end."""
    ws, we = _hm(rules["work_start"]), _hm(rules["work_end"])
    days = set(rules["work_days"])
    d = (start_utc.replace(tzinfo=None) + timedelta(hours=5, minutes=30)).date() - timedelta(days=1)
    last = (end_utc + timedelta(hours=5, minutes=30)).date()
    while d <= last:
        if d.weekday() in days:
            a = to_utc_naive(datetime.combine(d, ws, tzinfo=IST))
            b = to_utc_naive(datetime.combine(d, we, tzinfo=IST))
            yield a, b
        d += timedelta(days=1)


def working_minutes(rules: dict, start: datetime, end: datetime) -> float:
    if end <= start:
        return 0.0
    total = 0.0
    for a, b in _windows(rules, start, end):
        lo, hi = max(a, start), min(b, end)
        if hi > lo:
            total += (hi - lo).total_seconds() / 60
    return total


def in_working_hours(rules: dict, t: datetime) -> bool:
    return any(a <= t < b for a, b in _windows(rules, t, t))


def next_working_time(rules: dict, t: datetime) -> datetime:
    """t itself if it falls in working hours, otherwise the start of the next working period."""
    for a, b in _windows(rules, t, t + timedelta(days=8)):
        if t < b:
            return max(a, t)
    return t


# ---- Alerts ----

def managers(db: Session, company_id: uuid.UUID) -> list[User]:
    return [u for u in db.scalars(select(User).where(User.company_id == company_id, User.active.is_(True)))
            if MANAGER in (u.roles or [])]


def add_alert(db: Session, company_id: uuid.UUID, user_id: uuid.UUID, kind: str, message: str, key: str,
              lead_id: uuid.UUID | None = None) -> bool:
    """Adds the alert once; the same key never fires twice."""
    if db.scalar(select(Alert.id).where(Alert.company_id == company_id, Alert.key == key)):
        return False
    try:
        with db.begin_nested():
            db.add(Alert(company_id=company_id, user_id=user_id, lead_id=lead_id, kind=kind, message=message[:300],
                         key=key[:200]))
    except IntegrityError:
        return False
    return True


# ---- Buying intent score ----

def compute_score(db: Session, lead: Lead, points: dict, now: datetime | None = None) -> tuple[int, list[str]]:
    now = now or utcnow()
    db.flush()
    events = list(db.scalars(select(LeadEvent).where(LeadEvent.lead_id == lead.id).order_by(LeadEvent.at)))
    kinds = {s.key: s.kind for s in db.scalars(select(Stage).where(Stage.company_id == lead.company_id))}
    outcomes = [e.data.get("outcome") for e in events if e.kind == "outcome"]
    if kinds.get(lead.stage) in ("lost", "invalid") or (outcomes and outcomes[-1] == "not_interested"):
        return 0, ["Not interested" if kinds.get(lead.stage) != "invalid" else "Invalid lead"]

    reached = {e.data.get("to") for e in events if e.kind == "stage_changed"} | {lead.stage}
    calls = list(db.scalars(select(Call).where(Call.lead_id == lead.id)))
    found: list[tuple[str, int]] = []
    if reached & {"visit_done", "negotiation", "booked"}:
        found.append(("visit_done", points["visit_done"]))
    if "visit_scheduled" in reached or "site_visit_booked" in outcomes or reached & {"visit_done", "negotiation", "booked"}:
        found.append(("visit_booked", points["visit_booked"]))
    if (lead.budget or "").strip():
        found.append(("budget", points["budget"]))
    if any(c.direction == "in" and c.answered for c in calls):
        found.append(("called_back", points["called_back"]))
    if lead.buying_timeline == "0-3m":
        found.append(("timeline_0_3", points["timeline_0_3"]))
    if lead.decision_maker:
        found.append(("decision_maker", points["decision_maker"]))
    long_calls = sum(1 for c in calls if c.answered and c.duration_s > 180)
    if long_calls:
        found.append(("long_call", min(long_calls * points["long_call"], points["long_call_max"])))
    if "interested" in outcomes:
        found.append(("interested", points["interested"]))
    if len(outcomes) >= 3 and all(o == "not_answered" for o in outcomes[-3:]):
        found.append(("three_unanswered", points["three_unanswered"]))
    if lead.last_activity_at and now - lead.last_activity_at > timedelta(days=7):
        found.append(("no_contact_7d", points["no_contact_7d"]))

    score = max(0, min(100, sum(p for _, p in found)))
    reasons = []
    for key, p in found:
        name = POINT_NAMES[key]
        if key == "long_call":
            name = f"{long_calls} long call{'s' if long_calls > 1 else ''}"
        reasons.append(f"{name} {'+' if p >= 0 else '−'}{abs(p)}")
    return score, reasons


def refresh_score(db: Session, lead: Lead, company: Company | None = None) -> None:
    company = company or db.get(Company, lead.company_id)
    lead.score, lead.score_reasons = compute_score(db, lead, points_for(company))


# ---- Auto-retry after an unanswered call ----

def schedule_retry(db: Session, lead: Lead, actor: User | None, company: Company) -> None:
    """Called after a "Not answered" outcome with no follow-up chosen."""
    from .leads import change_stage, create_followup

    rules = rules_for(company)
    now = utcnow()
    upcoming = db.scalar(select(FollowUp.id).where(FollowUp.lead_id == lead.id, FollowUp.status == "open",
                                                   FollowUp.due_at > now))
    if upcoming:
        return
    tries = lead.attempt_count
    if tries >= rules["max_tries"]:
        stages = {s.key for s in db.scalars(select(Stage).where(Stage.company_id == lead.company_id))}
        if "nurture" in stages:
            change_stage(db, lead, "nurture", actor, check_permission=False)
        return
    hours = rules["retry_hours"]
    wait = hours[min(tries - 1, len(hours) - 1)] if hours else 24
    due = next_working_time(rules, now + timedelta(hours=wait))
    from .leads import RETRY_PREFIX
    create_followup(db, lead, due, f"{RETRY_PREFIX} (try {tries + 1} of {rules['max_tries']})", actor)


# ---- The periodic run ----

def _pick_telecaller(db: Session, company_id: uuid.UUID, exclude: uuid.UUID | None) -> User | None:
    """The active telecaller with the fewest uncalled new leads."""
    people = [u for u in db.scalars(select(User).where(User.company_id == company_id, User.active.is_(True)))
              if TELECALLER in (u.roles or []) and u.id != exclude]
    if not people:
        return None
    load = dict(db.execute(select(Lead.owner_id, func.count()).where(
        Lead.company_id == company_id, Lead.deleted.is_(False), Lead.stage == "new",
        Lead.first_called_at.is_(None)).group_by(Lead.owner_id)).all())
    return min(people, key=lambda u: (load.get(u.id, 0), u.name.lower()))


def run_company(db: Session, company: Company, now: datetime | None = None) -> dict:
    from .leads import assign_owner

    now = now or utcnow()
    rules = rules_for(company)
    done = {"reminded": 0, "escalated": 0, "reassigned": 0, "stale": 0}
    users = {u.id: u for u in db.scalars(select(User).where(User.company_id == company.id))}
    mgrs = managers(db, company.id)

    if in_working_hours(rules, now):
        waiting = db.scalars(select(Lead).where(
            Lead.company_id == company.id, Lead.deleted.is_(False), Lead.stage == "new",
            Lead.first_called_at.is_(None), Lead.owner_id.is_not(None),
            # Speed-to-call is about fresh leads; older uncalled ones show under Needs attention instead.
            Lead.assigned_at >= now - timedelta(days=3)))
        for lead in waiting:
            mins = working_minutes(rules, lead.assigned_at, now)
            stamp = lead.assigned_at.isoformat(timespec="seconds")
            owner = users.get(lead.owner_id)
            if mins >= rules["speed_remind_min"] and owner:
                if add_alert(db, company.id, owner.id, "speed_reminder",
                             f"Call {lead.name} now: new lead waiting {int(mins)} min", f"speed1:{lead.id}:{stamp}", lead.id):
                    done["reminded"] += 1
            if mins >= rules["speed_escalate_min"] and owner:
                leader = users.get(owner.team_leader_id) if owner.team_leader_id else None
                for boss in ([leader] if leader and leader.active else mgrs):
                    if add_alert(db, company.id, boss.id, "speed_escalation",
                                 f"{owner.name} has not called new lead {lead.name} for {int(mins)} min",
                                 f"speed2:{lead.id}:{stamp}:{boss.id}", lead.id):
                        done["escalated"] += 1
            if mins >= rules["speed_reassign_min"]:
                new = _pick_telecaller(db, company.id, lead.owner_id)
                if new:
                    old = owner
                    assign_owner(db, lead, new, None, reason=f"Not called within {rules['speed_reassign_min']} min")
                    add_alert(db, company.id, new.id, "reassigned_to_you",
                              f"New lead {lead.name} moved to you: call now", f"speed3:{lead.id}:{stamp}:to", lead.id)
                    if old:
                        add_alert(db, company.id, old.id, "reassigned_away",
                                  f"{lead.name} was moved to {new.name}: not called within "
                                  f"{rules['speed_reassign_min']} min", f"speed3:{lead.id}:{stamp}:from", lead.id)
                    done["reassigned"] += 1

    for stage, days_key in (("qualified", "stale_qualified_days"), ("negotiation", "stale_negotiation_days")):
        days = rules[days_key]
        for lead in db.scalars(select(Lead).where(
                Lead.company_id == company.id, Lead.deleted.is_(False), Lead.stage == stage,
                Lead.last_activity_at <= now - timedelta(days=days))):
            for m in mgrs:
                if add_alert(db, company.id, m.id, "stale_lead",
                             f"{lead.name} has had no activity for {days}+ days in {stage.title()}",
                             f"stale:{lead.id}:{lead.last_activity_at.isoformat(timespec='seconds')}:{m.id}", lead.id):
                    done["stale"] += 1

    # Site visit reminders to the sales executive: the day before and 2 hours before.
    from .visits import fmt_ist
    done["visit_reminders"] = 0
    for v, lead in db.execute(select(SiteVisit, Lead).join(Lead, Lead.id == SiteVisit.lead_id).where(
            SiteVisit.company_id == company.id, SiteVisit.status.in_(("scheduled", "confirmed")),
            SiteVisit.scheduled_at > now, SiteVisit.scheduled_at <= now + timedelta(hours=24))).all():
        if not v.sales_owner_id:
            continue
        left = v.scheduled_at - now
        stamp = v.scheduled_at.isoformat(timespec="minutes")
        if left <= timedelta(hours=2):
            sent = add_alert(db, company.id, v.sales_owner_id, "visit_soon",
                             f"Site visit with {lead.name} at {fmt_ist(v.scheduled_at)} (in under 2 hours)",
                             f"visit2:{v.id}:{stamp}", lead.id)
        elif v.created_at <= v.scheduled_at - timedelta(hours=24) or left > timedelta(hours=3):
            sent = add_alert(db, company.id, v.sales_owner_id, "visit_tomorrow",
                             f"Site visit with {lead.name} on {fmt_ist(v.scheduled_at)}"
                             + (" (confirmed)" if v.status == "confirmed" else ": call to confirm"),
                             f"visit1:{v.id}:{stamp}", lead.id)
        else:
            sent = False
        done["visit_reminders"] += int(sent)
    return done


_last_score_day: dict[uuid.UUID, date] = {}


def daily_scores(db: Session, company: Company, now: datetime) -> int:
    """Once a day, rescore open leads so "no contact for 7 days" takes effect without new activity."""
    today = (now + timedelta(hours=5, minutes=30)).date()
    if _last_score_day.get(company.id) == today:
        return 0
    open_keys = [s.key for s in db.scalars(select(Stage).where(Stage.company_id == company.id,
                                                               Stage.kind.in_(("open", "nurture"))))]
    points = points_for(company)
    n = 0
    for lead in db.scalars(select(Lead).where(Lead.company_id == company.id, Lead.deleted.is_(False),
                                              Lead.stage.in_(open_keys))):
        score, reasons = compute_score(db, lead, points, now)
        if score != lead.score or reasons != (lead.score_reasons or []):
            lead.score, lead.score_reasons = score, reasons
            n += 1
    _last_score_day[company.id] = today
    return n


def run_all(session_factory, now: datetime | None = None) -> None:
    now = now or utcnow()
    with session_factory() as db:
        for company in db.scalars(select(Company)).all():
            try:
                run_company(db, company, now)
                daily_scores(db, company, now)
                db.commit()
            except Exception:  # one company's problem must not stop the others
                db.rollback()
                log.exception("Rules failed for company %s", company.id)


def start_background(session_factory, every_s: int = 60) -> None:
    """Runs the rules every minute while the server is awake."""

    def loop():
        _time.sleep(10)
        while True:
            try:
                run_all(session_factory)
            except Exception:
                log.exception("Rules run failed")
            _time.sleep(every_s)

    threading.Thread(target=loop, name="rules", daemon=True).start()
