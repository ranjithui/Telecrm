"""Phase 3 web routes: Overview and Team dashboards, alerts, and the rules and targets settings."""

import uuid
from collections import defaultdict
from datetime import date, datetime, time, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import and_, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import current_user, has_role, require_roles, team_member_ids
from ..models import (
    ADMIN,
    MANAGER,
    SALES,
    TEAM_LEADER,
    TELECALLER,
    Alert,
    Booking,
    Call,
    Company,
    FollowUp,
    Lead,
    LeadEvent,
    SiteVisit,
    Stage,
    User,
)
from ..services.leads import audit
from ..services.rules import (
    DEFAULT_POINTS,
    DEFAULT_RULES,
    HOT,
    POINT_NAMES,
    in_working_hours,
    points_for,
    rules_for,
    working_minutes,
)
from ..timeutil import IST, iso_utc, to_utc_naive, utcnow

router = APIRouter(tags=["dashboards"])

DEFAULT_TARGETS = {"dials": 120, "connected": 40, "visits": 3}
# Stages counted as "reached" for each funnel step.
CONNECTED_UP = {"connected", "qualified", "visit_scheduled", "visit_done", "negotiation", "booked"}
QUALIFIED_UP = {"qualified", "visit_scheduled", "visit_done", "negotiation", "booked"}
VISIT_UP = {"visit_scheduled", "visit_done", "negotiation", "booked"}


# ---- Shared helpers ----

def ist_range(day_from: date | None, day_to: date | None, default_days: int) -> tuple[datetime, datetime, int]:
    today = (utcnow() + timedelta(hours=5, minutes=30)).date()
    day_to = day_to or today
    day_from = day_from or (day_to - timedelta(days=default_days - 1))
    if day_from > day_to:
        day_from, day_to = day_to, day_from
    if (day_to - day_from).days > 366:
        raise HTTPException(400, "Choose at most one year.")
    start = to_utc_naive(datetime.combine(day_from, time.min, tzinfo=IST))
    end = to_utc_naive(datetime.combine(day_to + timedelta(days=1), time.min, tzinfo=IST))
    return start, end, (day_to - day_from).days + 1


def people_in_scope(db: Session, user: User, team_leader_id: uuid.UUID | None,
                    user_id: uuid.UUID | None) -> list[User]:
    """The telecallers and sales executives this viewer may see numbers for."""
    everyone = [u for u in db.scalars(select(User).where(User.company_id == user.company_id, User.active.is_(True)))
                if has_role(u, "telecaller", "sales")]
    if has_role(user, MANAGER):
        allowed = everyone
    elif has_role(user, TEAM_LEADER):
        allowed = [u for u in everyone if u.id == user.id or u.team_leader_id == user.id]
    else:
        allowed = [u for u in everyone if u.id == user.id]
    if team_leader_id:
        allowed = [u for u in allowed if u.team_leader_id == team_leader_id or u.id == team_leader_id]
    if user_id:
        allowed = [u for u in allowed if u.id == user_id]
    return allowed


def targets_for(company: Company, user_id: uuid.UUID) -> dict:
    s = company.settings or {}
    return {**DEFAULT_TARGETS, **(s.get("daily_targets") or {}), **((s.get("user_targets") or {}).get(str(user_id)) or {})}


def reached_stages(db: Session, lead_ids: list[uuid.UUID]) -> dict[uuid.UUID, set[str]]:
    out: dict[uuid.UUID, set[str]] = defaultdict(set)
    for i in range(0, len(lead_ids), 500):
        chunk = lead_ids[i:i + 500]
        for lid, data in db.execute(select(LeadEvent.lead_id, LeadEvent.data).where(
                LeadEvent.lead_id.in_(chunk), LeadEvent.kind == "stage_changed")):
            if data and data.get("to"):
                out[lid].add(data["to"])
    return out


def lead_link(lead: Lead, owners: dict, extra: dict | None = None) -> dict:
    d = {"lead_id": str(lead.id), "name": lead.name, "stage": lead.stage, "owner": owners.get(lead.owner_id),
         "score": lead.score or 0}
    if extra:
        d.update(extra)
    return d


def visible_people_names(db: Session, company_id: uuid.UUID) -> dict:
    return {u.id: u.name for u in db.scalars(select(User).where(User.company_id == company_id))}


# ---- Team performance, used by both dashboards ----

def team_rows(db: Session, company: Company, people: list[User], start: datetime, end: datetime,
              days: int) -> list[dict]:
    rules = rules_for(company)
    ids = [u.id for u in people]
    if not ids:
        return []
    now = utcnow()
    calls = list(db.scalars(select(Call).where(Call.company_id == company.id, Call.user_id.in_(ids),
                                               Call.started_at >= start, Call.started_at < end)
                            .order_by(Call.started_at)))
    by_user: dict[uuid.UUID, list[Call]] = defaultdict(list)
    for c in calls:
        by_user[c.user_id].append(c)
    lead_names = {lid: n for lid, n in db.execute(select(Lead.id, Lead.name).where(
        Lead.id.in_({c.lead_id for c in calls})))} if calls else {}

    outcome_events = list(db.scalars(select(LeadEvent).where(
        LeadEvent.company_id == company.id, LeadEvent.kind == "outcome", LeadEvent.actor_id.in_(ids),
        LeadEvent.at >= start, LeadEvent.at < end)))
    stage_events = list(db.execute(select(LeadEvent, Lead.owner_id).join(Lead, Lead.id == LeadEvent.lead_id).where(
        LeadEvent.company_id == company.id, LeadEvent.kind == "stage_changed", Lead.owner_id.in_(ids),
        LeadEvent.at >= start, LeadEvent.at < end)).all())
    assigned = list(db.scalars(select(Lead).where(
        Lead.company_id == company.id, Lead.deleted.is_(False), Lead.owner_id.in_(ids),
        Lead.assigned_at >= start, Lead.assigned_at < end)))
    # Visits done and bookings credit both the telecaller who booked the visit and the sales executive.
    visits_done_rows = list(db.scalars(select(SiteVisit).where(
        SiteVisit.company_id == company.id, SiteVisit.status == "done", SiteVisit.done_at >= start,
        SiteVisit.done_at < end)))
    d_from = (start + timedelta(hours=5, minutes=30)).date()
    d_to = (end + timedelta(hours=5, minutes=30)).date()
    booking_rows = list(db.scalars(select(Booking).where(
        Booking.company_id == company.id, Booking.status == "active", Booking.booking_date >= d_from,
        Booking.booking_date < d_to)))
    fus_due = list(db.scalars(select(FollowUp).where(
        FollowUp.company_id == company.id, FollowUp.assignee_id.in_(ids), FollowUp.due_at >= start,
        FollowUp.due_at < min(end, now), FollowUp.status != "cancelled")))
    overdue = list(db.scalars(select(FollowUp).where(
        FollowUp.company_id == company.id, FollowUp.assignee_id.in_(ids), FollowUp.status == "open",
        FollowUp.due_at < now)))
    open_keys = [s.key for s in db.scalars(select(Stage).where(Stage.company_id == company.id,
                                                               Stage.kind == "open"))]
    has_open_fu = select(FollowUp.id).where(FollowUp.lead_id == Lead.id, FollowUp.status == "open").exists()
    no_next = defaultdict(list)
    open_count: dict[uuid.UUID, int] = defaultdict(int)
    for lead in db.scalars(select(Lead).where(Lead.company_id == company.id, Lead.deleted.is_(False),
                                              Lead.owner_id.in_(ids), Lead.stage.in_(open_keys))):
        open_count[lead.owner_id] += 1
    for lead in db.scalars(select(Lead).where(Lead.company_id == company.id, Lead.deleted.is_(False),
                                              Lead.owner_id.in_(ids), Lead.stage.in_(open_keys), ~has_open_fu,
                                              Lead.stage != "new")):
        no_next[lead.owner_id].append(lead)
    untouched = defaultdict(list)
    for lead in db.scalars(select(Lead).where(Lead.company_id == company.id, Lead.deleted.is_(False),
                                              Lead.owner_id.in_(ids), Lead.stage == "new",
                                              Lead.first_called_at.is_(None))):
        if lead.assigned_at and working_minutes(rules, lead.assigned_at, now) > 60:
            untouched[lead.owner_id].append(lead)

    rows = []
    for u in people:
        mine = by_user.get(u.id, [])
        out = [c for c in mine if c.direction == "out"]
        answered = [c for c in mine if c.answered]
        talk = sum(c.duration_s for c in answered)
        # Idle gaps: more than 30 working minutes between two calls on the same day.
        gaps = []
        for a, b in zip(mine, mine[1:]):
            if (a.started_at + timedelta(hours=5, minutes=30)).date() == (b.started_at + timedelta(hours=5, minutes=30)).date():
                g = working_minutes(rules, a.started_at + timedelta(seconds=a.duration_s), b.started_at)
                if g > 30:
                    gaps.append({"from": iso_utc(a.started_at), "to": iso_utc(b.started_at), "minutes": int(g)})
        first_call = mine[0].started_at if mine else None
        last_call = mine[-1].started_at if mine else None

        my_assigned = [l for l in assigned if l.owner_id == u.id]
        responses = [working_minutes(rules, l.assigned_at, l.first_called_at) for l in my_assigned
                     if l.first_called_at and l.first_called_at >= l.assigned_at]
        judged = [l for l in my_assigned if l.first_called_at or working_minutes(rules, l.assigned_at, now) > rules["speed_remind_min"]]
        fast = sum(1 for l in judged if l.first_called_at and
                   working_minutes(rules, l.assigned_at, l.first_called_at) <= rules["speed_remind_min"])
        my_due = [f for f in fus_due if f.assignee_id == u.id]
        on_time = sum(1 for f in my_due if f.status == "done" and f.done_at and f.done_at <= f.due_at + timedelta(hours=1))
        done = sum(1 for f in my_due if f.status == "done")
        my_overdue = [f for f in overdue if f.assignee_id == u.id]

        mine_outcomes = [e for e in outcome_events if e.actor_id == u.id]
        visits_booked = sum(1 for e in mine_outcomes if e.data.get("outcome") == "site_visit_booked")
        my_stage = [e for e, owner in stage_events if owner == u.id]
        qualified = len({e.lead_id for e in my_stage if e.data.get("to") == "qualified"})
        visits_done = len({v.lead_id for v in visits_done_rows if u.id in (v.booked_by_id, v.sales_owner_id)})
        my_bookings = [b for b in booking_rows if u.id in (b.telecaller_id, b.sales_owner_id)]
        bookings = len(my_bookings)
        revenue = sum(b.deal_value for b in my_bookings)

        t = targets_for(company, u.id)
        work_days = max(1, sum(1 for i in range(days) if
                               ((start + timedelta(days=i, hours=5, minutes=30)).weekday() in rules["work_days"])))
        activity = 100 * (min(1, len(out) / max(1, t["dials"] * work_days)) +
                          min(1, len(answered) / max(1, t["connected"] * work_days))) / 2
        parts = [100 * fast / len(judged) if judged else 100,
                 100 * on_time / len(my_due) if my_due else 100,
                 100 * (1 - len(no_next[u.id]) / open_count[u.id]) if open_count[u.id] else 100]
        discipline = sum(parts) / 3
        results = 100 * min(1, (visits_booked + 2 * bookings) / max(1, t["visits"] * work_days))
        score = round(0.3 * activity + 0.3 * discipline + 0.4 * results)

        # Activity flags, each with the calls or leads behind it.
        flags = []
        short = [c for c in out if c.answered and c.duration_s < 5]
        if len(short) >= 5:
            flags.append({"kind": "short_calls", "text": f"{len(short)} calls under 5 seconds",
                          "items": [{"lead_id": str(c.lead_id), "name": lead_names.get(c.lead_id), "at": iso_utc(c.started_at),
                                     "duration_s": c.duration_s} for c in short[:20]]})
        quick_yes = [c for c in mine if c.outcome in ("interested", "site_visit_booked") and c.duration_s < 30]
        if quick_yes:
            flags.append({"kind": "quick_interested", "text": f"{len(quick_yes)} “Interested” or visit saved after a call under 30 s",
                          "items": [{"lead_id": str(c.lead_id), "name": lead_names.get(c.lead_id), "at": iso_utc(c.started_at),
                                     "duration_s": c.duration_s} for c in quick_yes[:20]]})
        per_day = defaultdict(list)
        for c in out:
            per_day[(c.lead_id, (c.started_at + timedelta(hours=5, minutes=30)).date())].append(c)
        repeats = [(k, v) for k, v in per_day.items() if len(v) > 5]
        if repeats:
            flags.append({"kind": "same_number", "text": f"{len(repeats)} lead(s) dialled more than 5 times in a day",
                          "items": [{"lead_id": str(k[0]), "name": lead_names.get(k[0]), "day": k[1].isoformat(),
                                     "count": len(v)} for k, v in repeats[:20]]})
        if gaps:
            flags.append({"kind": "idle_gaps", "text": f"{len(gaps)} idle gap(s) over 30 min during shift", "items": gaps[:20]})
        if len(untouched[u.id]) >= 5:
            flags.append({"kind": "untouched", "text": f"{len(untouched[u.id])} new leads not called for over an hour",
                          "items": [{"lead_id": str(l.id), "name": l.name} for l in untouched[u.id][:20]]})

        rows.append({
            "user_id": str(u.id), "name": u.name, "roles": u.roles or [], "targets": t,
            "activity": {"dials": len(out), "connected": len(answered),
                         "connect_pct": round(100 * len([c for c in out if c.answered]) / len(out)) if out else 0,
                         "talk_s": talk, "avg_call_s": round(talk / len(answered)) if answered else 0,
                         "first_call": iso_utc(first_call) if first_call else None,
                         "last_call": iso_utc(last_call) if last_call else None, "idle_gaps": len(gaps)},
            "discipline": {"avg_first_response_min": round(sum(responses) / len(responses), 1) if responses else None,
                           "within_5_pct": round(100 * fast / len(judged)) if judged else None,
                           "followups_due": len(my_due), "followups_done": done, "followups_on_time": on_time,
                           "overdue": len(my_overdue), "no_next_step": len(no_next[u.id])},
            "results": {"qualified": qualified, "visits_booked": visits_booked, "visits_done": visits_done,
                        "bookings": bookings, "revenue": revenue},
            "score": {"total": score, "activity": round(activity), "discipline": round(discipline),
                      "results": round(results)},
            "flags": flags,
        })
    return rows


# ---- Overview ----

@router.get("/dashboard/overview")
def overview(day_from: date | None = None, day_to: date | None = None, project_id: uuid.UUID | None = None,
             source: str | None = None, team_leader_id: uuid.UUID | None = None, user_id: uuid.UUID | None = None,
             user: User = Depends(require_roles(MANAGER, TEAM_LEADER)), db: Session = Depends(get_db)):
    company = db.get(Company, user.company_id)
    rules = rules_for(company)
    now = utcnow()
    start, end, days = ist_range(day_from, day_to, 30)
    t_start, t_end, _ = ist_range(None, None, 1)
    people = people_in_scope(db, user, team_leader_id, user_id)
    pid = [u.id for u in people]
    names = visible_people_names(db, company.id)
    narrowed = bool(team_leader_id or user_id) or not has_role(user, MANAGER)

    lead_cond = and_(Lead.company_id == company.id, Lead.deleted.is_(False))
    if project_id:
        lead_cond &= Lead.project_id == project_id
    if source:
        lead_cond &= Lead.source == source
    if narrowed:
        lead_cond &= Lead.owner_id.in_(pid)

    def calls_between(a, b):
        q = select(Call).join(Lead, Lead.id == Call.lead_id).where(lead_cond, Call.started_at >= a, Call.started_at < b)
        if narrowed:
            q = q.where(Call.user_id.in_(pid))
        return list(db.scalars(q))

    def new_leads_between(a, b):
        return list(db.scalars(select(Lead).where(lead_cond, Lead.created_at >= a, Lead.created_at < b)))

    def speed(leads):
        judged = [l for l in leads if l.assigned_at and (l.first_called_at or
                  working_minutes(rules, l.assigned_at, now) > rules["speed_remind_min"])]
        fast = [l for l in judged if l.first_called_at and
                working_minutes(rules, l.assigned_at, l.first_called_at) <= rules["speed_remind_min"]]
        return round(100 * len(fast) / len(judged)) if judged else None

    def visits_between(a, b):
        q = select(SiteVisit.id).join(Lead, Lead.id == SiteVisit.lead_id).where(
            lead_cond, SiteVisit.status != "cancelled", SiteVisit.scheduled_at >= a, SiteVisit.scheduled_at < b)
        return len(list(db.scalars(q)))

    def bookings_between(a, b):
        """Active bookings dated in the period: (count, total value in rupees)."""
        da, db_ = (a + timedelta(hours=5, minutes=30)).date(), (b + timedelta(hours=5, minutes=30)).date()
        rows = list(db.scalars(select(Booking).join(Lead, Lead.id == Booking.lead_id).where(
            lead_cond, Booking.status == "active", Booking.booking_date >= da, Booking.booking_date < db_)))
        return len(rows), sum(r.deal_value for r in rows)

    today_new = new_leads_between(t_start, t_end)
    today_calls = calls_between(t_start, t_end)
    today_out = [c for c in today_calls if c.direction == "out"]
    month_start_day = (now + timedelta(hours=5, minutes=30)).date().replace(day=1)
    m_start, m_end, _ = ist_range(month_start_day, None, 1)

    range_new = new_leads_between(start, end)
    reached = reached_stages(db, [l.id for l in range_new])
    answered_leads = {c.lead_id for c in calls_between(start, end) if c.answered}

    def has(l, ups):
        return bool((reached.get(l.id, set()) | {l.stage}) & ups)

    funnel_counts = [
        ("Leads", len(range_new)),
        ("Connected", sum(1 for l in range_new if has(l, CONNECTED_UP) or l.id in answered_leads)),
        ("Qualified", sum(1 for l in range_new if has(l, QUALIFIED_UP))),
        ("Site visits", sum(1 for l in range_new if has(l, VISIT_UP))),
        ("Booked", sum(1 for l in range_new if has(l, {"booked"}))),
    ]
    funnel = []
    for i, (label, n) in enumerate(funnel_counts):
        prev = funnel_counts[i - 1][1] if i else None
        funnel.append({"step": label, "count": n, "pct_of_previous": round(100 * n / prev) if prev else None})

    sources = defaultdict(lambda: {"leads": 0, "qualified": 0, "visits": 0, "bookings": 0})
    for l in range_new:
        s = sources[l.source or "Unknown"]
        s["leads"] += 1
        s["qualified"] += has(l, QUALIFIED_UP)
        s["visits"] += has(l, VISIT_UP)
        s["bookings"] += has(l, {"booked"})
    source_rows = sorted(({"source": k, **v} for k, v in sources.items()), key=lambda r: -r["leads"])

    # Needs attention: what is wrong right now.
    owners = names
    waiting = [l for l in db.scalars(select(Lead).where(lead_cond, Lead.stage == "new", Lead.first_called_at.is_(None),
                                                       Lead.owner_id.is_not(None)))
               if l.assigned_at and working_minutes(rules, l.assigned_at, now) > rules["speed_remind_min"]]
    waiting.sort(key=lambda l: l.assigned_at)
    overdue_q = select(FollowUp, Lead).join(Lead, Lead.id == FollowUp.lead_id).where(
        lead_cond, FollowUp.status == "open", FollowUp.due_at < now).order_by(FollowUp.due_at)
    overdue = db.execute(overdue_q).all()
    open_keys = [s.key for s in db.scalars(select(Stage).where(Stage.company_id == company.id, Stage.kind == "open"))]
    hot_idle = list(db.scalars(select(Lead).where(lead_cond, Lead.score >= HOT, Lead.stage.in_(open_keys),
                                                  Lead.last_activity_at < now - timedelta(days=2))
                               .order_by(Lead.score.desc())))
    stale = list(db.scalars(select(Lead).where(lead_cond, (
        (Lead.stage == "qualified") & (Lead.last_activity_at <= now - timedelta(days=rules["stale_qualified_days"]))) | (
        (Lead.stage == "negotiation") & (Lead.last_activity_at <= now - timedelta(days=rules["stale_negotiation_days"]))))
        .order_by(Lead.last_activity_at)))
    idle = []
    if in_working_hours(rules, now):
        callers = [u for u in people if u.active and TELECALLER in (u.roles or [])]
        last = {}
        for c in today_calls:
            if c.direction == "out":
                last[c.user_id] = max(last.get(c.user_id, c.started_at), c.started_at)
        for u in callers:
            lc = last.get(u.id)
            if not lc or now - lc > timedelta(minutes=60):
                idle.append({"user_id": str(u.id), "name": u.name, "last_call": iso_utc(lc) if lc else None})

    board = team_rows(db, company, [u for u in people if u.active and TELECALLER in (u.roles or [])],
                      *ist_range(None, None, 7)[:2], 7)
    range_rows = {r["user_id"]: r for r in team_rows(
        db, company, [u for u in people if u.active and TELECALLER in (u.roles or [])], start, end, days)}
    leaderboard = sorted(({
        "user_id": r["user_id"], "name": r["name"],
        "dials": range_rows[r["user_id"]]["activity"]["dials"],
        "connected": range_rows[r["user_id"]]["activity"]["connected"],
        "visits_booked": range_rows[r["user_id"]]["results"]["visits_booked"],
        "weekly_score": r["score"]["total"]} for r in board), key=lambda r: -r["weekly_score"])

    return {
        "range": {"from": iso_utc(start), "to": iso_utc(end), "days": days},
        "today": {
            "new_leads": len(today_new),
            "called_within_5_pct": speed(today_new),
            "dialed": len(today_out), "connected": sum(1 for c in today_out if c.answered),
            "site_visits": visits_between(t_start, t_end),
        },
        "month": dict(zip(("bookings", "revenue"), bookings_between(m_start, m_end))),
        "funnel": funnel,
        "attention": {
            "uncalled": [lead_link(l, owners, {"waiting_min": int(working_minutes(rules, l.assigned_at, now))})
                         for l in waiting[:30]],
            "uncalled_count": len(waiting),
            "overdue": [lead_link(l, owners, {"followup": f.action, "due_at": iso_utc(f.due_at),
                                              "assignee": owners.get(f.assignee_id)}) for f, l in overdue[:30]],
            "overdue_count": len(overdue),
            "hot_idle": [lead_link(l, owners, {"last_activity_at": iso_utc(l.last_activity_at)}) for l in hot_idle[:30]],
            "hot_idle_count": len(hot_idle),
            "stale": [lead_link(l, owners, {"last_activity_at": iso_utc(l.last_activity_at)}) for l in stale[:30]],
            "stale_count": len(stale),
            "idle_telecallers": idle,
        },
        "leaderboard": leaderboard,
        "sources": source_rows,
    }


@router.get("/dashboard/team")
def team(day_from: date | None = None, day_to: date | None = None, team_leader_id: uuid.UUID | None = None,
         user_id: uuid.UUID | None = None, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Team performance. Managers see everyone, team leaders their team, others only themselves."""
    company = db.get(Company, user.company_id)
    start, end, days = ist_range(day_from, day_to, 7)
    people = [u for u in people_in_scope(db, user, team_leader_id, user_id)
              if u.active and set(u.roles or []) & {TELECALLER, SALES, TEAM_LEADER}]
    rows = team_rows(db, company, people, start, end, days)
    rows.sort(key=lambda r: -r["score"]["total"])

    # Connect rate per work SIM: a sudden drop can mean callers see the number as spam.
    ids = [u.id for u in people]
    prev_start = start - (end - start)
    names = visible_people_names(db, company.id)
    sims: dict[tuple, dict] = {}
    if ids:
        for c in db.scalars(select(Call).where(Call.company_id == company.id, Call.user_id.in_(ids),
                                               Call.direction == "out", Call.started_at >= prev_start,
                                               Call.started_at < end)):
            key = (c.device_id, c.sim_label or "Unknown SIM")
            s = sims.setdefault(key, {"sim": key[1], "user": names.get(c.user_id), "dials": 0, "connected": 0,
                                      "prev_dials": 0, "prev_connected": 0})
            if c.started_at >= start:
                s["dials"] += 1
                s["connected"] += c.answered
            else:
                s["prev_dials"] += 1
                s["prev_connected"] += c.answered
    sim_rows = []
    for s in sims.values():
        rate = round(100 * s["connected"] / s["dials"]) if s["dials"] else None
        prev = round(100 * s["prev_connected"] / s["prev_dials"]) if s["prev_dials"] else None
        sim_rows.append({**s, "connect_pct": rate, "prev_connect_pct": prev,
                         "dropped": rate is not None and prev is not None and s["dials"] >= 20 and rate <= prev - 15})
    sim_rows.sort(key=lambda r: -(r["dials"]))
    return {"range": {"from": iso_utc(start), "to": iso_utc(end), "days": days}, "people": rows, "sims": sim_rows}


# ---- Alerts ----

@router.get("/alerts")
def list_alerts(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = list(db.scalars(select(Alert).where(Alert.user_id == user.id).order_by(Alert.created_at.desc()).limit(50)))
    unread = len(list(db.scalars(select(Alert.id).where(Alert.user_id == user.id, Alert.read_at.is_(None)))))
    return {"unread": unread, "items": [{"id": str(a.id), "kind": a.kind, "message": a.message,
                                         "lead_id": str(a.lead_id) if a.lead_id else None,
                                         "created_at": iso_utc(a.created_at), "read": a.read_at is not None}
                                        for a in rows]}


class ReadIn(BaseModel):
    ids: list[uuid.UUID] = Field(default_factory=list, max_length=200)
    all: bool = False


@router.post("/alerts/read")
def read_alerts(body: ReadIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    q = select(Alert).where(Alert.user_id == user.id, Alert.read_at.is_(None))
    if not body.all:
        q = q.where(Alert.id.in_(body.ids))
    now = utcnow()
    for a in db.scalars(q):
        a.read_at = now
    db.commit()
    return {"ok": True}


# ---- Rules, score points and targets ----

class Targets(BaseModel):
    dials: int = Field(ge=0, le=1000)
    connected: int = Field(ge=0, le=1000)
    visits: int = Field(ge=0, le=100)


class RulesIn(BaseModel):
    speed_remind_min: int = Field(ge=1, le=240)
    speed_escalate_min: int = Field(ge=1, le=480)
    speed_reassign_min: int = Field(ge=1, le=1440)
    retry_hours: list[int] = Field(min_length=1, max_length=10)
    max_tries: int = Field(ge=1, le=20)
    stale_qualified_days: int = Field(ge=1, le=60)
    stale_negotiation_days: int = Field(ge=1, le=60)
    work_start: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    work_end: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    work_days: list[int] = Field(max_length=7)


class SettingsIn(BaseModel):
    rules: RulesIn | None = None
    points: dict[str, int] | None = None
    targets: Targets | None = None
    user_targets: dict[str, Targets | None] | None = None


@router.get("/settings/rules")
def get_rules(user: User = Depends(require_roles(ADMIN, MANAGER)), db: Session = Depends(get_db)):
    company = db.get(Company, user.company_id)
    s = company.settings or {}
    return {"rules": rules_for(company), "default_rules": DEFAULT_RULES,
            "points": points_for(company), "default_points": DEFAULT_POINTS, "point_names": POINT_NAMES,
            "targets": {**DEFAULT_TARGETS, **(s.get("daily_targets") or {})}, "default_targets": DEFAULT_TARGETS,
            "user_targets": s.get("user_targets") or {}}


@router.patch("/settings/rules")
def patch_rules(body: SettingsIn, admin: User = Depends(require_roles(ADMIN)), db: Session = Depends(get_db)):
    company = db.get(Company, admin.company_id)
    s = dict(company.settings or {})
    if body.rules:
        r = body.rules
        if not (r.speed_remind_min <= r.speed_escalate_min <= r.speed_reassign_min):
            raise HTTPException(400, "Times must go up: reminder, then team leader alert, then reassignment.")
        if r.work_start >= r.work_end:
            raise HTTPException(400, "Working hours must end after they start.")
        if any(d not in range(7) for d in r.work_days) or any(h < 1 or h > 24 * 30 for h in r.retry_hours):
            raise HTTPException(400, "Check the working days and retry times.")
        s["rules"] = {**r.model_dump(), "work_days": sorted(set(r.work_days))}
    if body.points is not None:
        unknown = set(body.points) - set(DEFAULT_POINTS)
        if unknown or any(abs(v) > 100 for v in body.points.values()):
            raise HTTPException(400, "Unknown signal or points outside −100 to 100.")
        s["score_points"] = {**DEFAULT_POINTS, **body.points}
    if body.targets:
        s["daily_targets"] = body.targets.model_dump()
    if body.user_targets is not None:
        ut = dict(s.get("user_targets") or {})
        valid = {str(u) for u, in db.execute(select(User.id).where(User.company_id == admin.company_id))}
        for uid, t in body.user_targets.items():
            if uid not in valid:
                raise HTTPException(400, "Unknown user in targets.")
            if t is None:
                ut.pop(uid, None)
            else:
                ut[uid] = t.model_dump()
        s["user_targets"] = ut
    company.settings = s
    audit(db, admin, "rules_changed", "company", company.id, parts=[k for k, v in body.model_dump().items() if v is not None])
    db.commit()
    return get_rules(admin, db)
