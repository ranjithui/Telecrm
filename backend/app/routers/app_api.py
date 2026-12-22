"""Routes for the telecaller Android app.

The app signs in once with the user's login. Each phone is registered as a device that an admin must
approve before it can see leads or send calls. Every write from the phone is safe to retry: calls are
keyed by the phone's call history id and outcomes by an id the phone creates, so nothing is saved twice.
"""

import uuid
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import and_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import app_session, approved_device, get_visible_lead, has_role, lead_scope
from ..models import (
    SALES,
    TEAM_LEADER,
    TELECALLER,
    Alert,
    AppSubmission,
    Call,
    Company,
    Device,
    FollowUp,
    Lead,
    LeadEvent,
    Outcome,
    Project,
    Stage,
    User,
)
from ..phones import mask_phone
from ..schemas import LeadDetail, OutcomeIn, UTCDateTime
from ..security import make_token, verify_password
from ..services.calls import CALLBACK_ACTION, device_summary, save_call
from ..services.rules import HOT
from ..services.leads import add_event, allowed_stages, complete_followup, record_outcome
from ..timeutil import ist_day_bounds, iso_utc, to_utc_naive, utcnow
from .leads import lead_detail, should_mask

router = APIRouter(prefix="/app", tags=["telecaller app"])

APP_ROLES = (TELECALLER, SALES, TEAM_LEADER)
DEFAULT_TARGETS = {"dials": 120, "connected": 40, "visits": 3}


# ---- Sign-in and phone registration ----

class AppLoginIn(BaseModel):
    login: str
    password: str
    install_id: str = Field(min_length=8, max_length=64)
    model: str | None = Field(default=None, max_length=120)
    android: str | None = Field(default=None, max_length=20)
    app_version: str | None = Field(default=None, max_length=20)


class AppLoginOut(BaseModel):
    token: str
    device_status: str


@router.post("/login", response_model=AppLoginOut)
def app_login(body: AppLoginIn, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.login == body.login.strip().lower()))
    if not user or not user.active or not verify_password(user.password_hash, body.password):
        raise HTTPException(401, "Wrong login or password.")
    if not has_role(user, *APP_ROLES):
        raise HTTPException(403, "The app is for telecallers, sales executives and team leaders.")
    device = db.scalar(select(Device).where(Device.company_id == user.company_id,
                                            Device.install_id == body.install_id))
    if device is None:
        device = Device(company_id=user.company_id, user_id=user.id, install_id=body.install_id)
        db.add(device)
    elif device.user_id != user.id:
        # Phone handed to someone else: it needs approval again for the new person.
        device.user_id, device.status, device.approved_by, device.approved_at = user.id, "pending", None, None
    elif device.status == "revoked":
        raise HTTPException(403, "This phone has been removed. Ask your admin to approve it again.")
    device.model, device.android, device.app_version = body.model, body.android, body.app_version
    device.last_seen_at = user.last_login_at = utcnow()
    db.commit()
    return AppLoginOut(token=make_token(user, device.id), device_status=device.status)


class DeviceIn(BaseModel):
    work_sim_label: str | None = Field(default=None, max_length=120)
    app_version: str | None = Field(default=None, max_length=20)


@router.post("/device")
def update_device(body: DeviceIn, s: tuple[User, Device] = Depends(app_session), db: Session = Depends(get_db)):
    _, device = s
    if body.work_sim_label is not None:
        device.work_sim_label = body.work_sim_label or None
    if body.app_version:
        device.app_version = body.app_version
    device.last_seen_at = utcnow()
    db.commit()
    return device_summary(device)


# ---- Everything the app needs to start ----

@router.get("/me")
def app_me(s: tuple[User, Device] = Depends(app_session), db: Session = Depends(get_db)):
    user, device = s
    device.last_seen_at = utcnow()
    db.commit()
    company = db.get(Company, user.company_id)
    settings = company.settings or {}
    out = {
        "user": {"id": str(user.id), "name": user.name, "roles": user.roles or []},
        "company": company.name,
        "device": device_summary(device),
        "latest_app": {"version": settings.get("app_latest_version"), "url": settings.get("app_download_url")},
    }
    if device.status != "approved":
        return out
    stages = db.scalars(select(Stage).where(Stage.company_id == user.company_id).order_by(Stage.position))
    sales = db.scalars(select(User).where(User.company_id == user.company_id, User.active.is_(True))
                       .order_by(User.name))
    out.update({
        "mask_phones": should_mask(db, user),
        "targets": {**DEFAULT_TARGETS, **(settings.get("daily_targets") or {}),
                    **((settings.get("user_targets") or {}).get(str(user.id)) or {})},
        "outcomes": [{"key": o.key, "name": o.name, "needs_followup": o.needs_followup}
                     for o in db.scalars(select(Outcome).where(Outcome.company_id == user.company_id,
                                                               Outcome.active.is_(True)).order_by(Outcome.position))],
        "lost_reasons": settings.get("lost_reasons", []),
        "stages": [{"key": st.key, "name": st.name, "kind": st.kind} for st in stages],
        "allowed_stages": allowed_stages(db, user),
        "projects": [{"id": str(p.id), "name": p.name} for p in db.scalars(
            select(Project).where(Project.company_id == user.company_id, Project.active.is_(True)))],
        "sales_users": [{"id": str(u.id), "name": u.name} for u in sales if SALES in (u.roles or [])],
    })
    return out


# ---- Queue ----

class QueueItem(BaseModel):
    lead_id: uuid.UUID
    name: str
    phone: str  # as shown: masked when the company hides numbers from telecallers
    dial: str  # the real number, used only to place the call
    project: str | None
    stage: str
    reason: str  # callback, new, followup, retry
    due_at: UTCDateTime | None = None
    action: str | None = None
    followup_id: uuid.UUID | None = None
    attempt_count: int
    score: int = 0


class Today(BaseModel):
    dials: int
    connected: int
    visits: int
    talk_s: int


class AppAlert(BaseModel):
    id: uuid.UUID
    kind: str
    message: str
    lead_id: uuid.UUID | None
    created_at: UTCDateTime


class QueueOut(BaseModel):
    today: Today
    targets: dict
    items: list[QueueItem]
    alerts: list[AppAlert] = []


def today_stats(db: Session, user: User) -> Today:
    start, end = ist_day_bounds()
    calls = list(db.scalars(select(Call).where(Call.company_id == user.company_id, Call.user_id == user.id,
                                                Call.started_at >= start, Call.started_at < end)))
    outcome_events = db.scalars(select(LeadEvent).where(LeadEvent.company_id == user.company_id,
                                                        LeadEvent.actor_id == user.id, LeadEvent.kind == "outcome",
                                                        LeadEvent.at >= start, LeadEvent.at < end))
    return Today(dials=sum(1 for c in calls if c.direction == "out"),
                 connected=sum(1 for c in calls if c.answered),
                 visits=sum(1 for e in outcome_events if (e.data or {}).get("outcome") == "site_visit_booked"),
                 talk_s=sum(c.duration_s for c in calls if c.answered))


@router.get("/queue", response_model=QueueOut)
def queue(s: tuple[User, Device] = Depends(approved_device), db: Session = Depends(get_db)):
    """Who to call next: callbacks first, then new leads, follow-ups due today, then retries."""
    user, _ = s
    mask = should_mask(db, user)
    projects = {p.id: p.name for p in db.scalars(select(Project).where(Project.company_id == user.company_id))}
    _, end = ist_day_bounds()
    now = utcnow()
    items: list[QueueItem] = []
    seen: set[uuid.UUID] = set()

    def add(lead: Lead, reason: str, f: FollowUp | None = None):
        if lead.id in seen or len(items) >= 300:
            return
        seen.add(lead.id)
        items.append(QueueItem(lead_id=lead.id, name=lead.name, phone=mask_phone(lead.phone) if mask else lead.phone,
                               dial=lead.phone, project=projects.get(lead.project_id), stage=lead.stage, reason=reason,
                               due_at=f.due_at if f else None, action=f.action if f else None,
                               followup_id=f.id if f else None, attempt_count=lead.attempt_count,
                               score=lead.score or 0))

    mine = and_(lead_scope(user), Lead.deleted.is_(False))
    due = db.execute(select(FollowUp, Lead).join(Lead, Lead.id == FollowUp.lead_id)
                     .where(mine, FollowUp.status == "open", FollowUp.assignee_id == user.id, FollowUp.due_at < end)
                     .order_by(FollowUp.due_at)).all()
    for f, lead in due:
        if f.action == CALLBACK_ACTION:
            add(lead, "callback", f)
    for lead in db.scalars(select(Lead).where(mine, Lead.owner_id == user.id, Lead.stage == "new")
                           .order_by(Lead.created_at)):
        add(lead, "new")
    for f, lead in due:
        add(lead, "followup", f)
    open_keys = select(Stage.key).where(Stage.company_id == user.company_id, Stage.kind == "open")
    for lead in db.scalars(select(Lead).where(mine, Lead.owner_id == user.id, Lead.score >= HOT,
                                              Lead.stage.in_(open_keys)).order_by(Lead.score.desc())):
        add(lead, "hot")
    # Not answered before and nothing planned: try again once 2 hours have passed.
    has_open = select(FollowUp.id).where(FollowUp.lead_id == Lead.id, FollowUp.status == "open").exists()
    for lead in db.scalars(select(Lead).where(mine, Lead.owner_id == user.id, Lead.stage == "attempting", ~has_open,
                                              Lead.last_activity_at <= now - timedelta(hours=2))
                           .order_by(Lead.last_activity_at)):
        add(lead, "retry")

    company = db.get(Company, user.company_id)
    cs = company.settings or {}
    targets = {**DEFAULT_TARGETS, **(cs.get("daily_targets") or {}),
               **((cs.get("user_targets") or {}).get(str(user.id)) or {})}
    alerts = db.scalars(select(Alert).where(Alert.user_id == user.id, Alert.read_at.is_(None),
                                            Alert.created_at >= now - timedelta(hours=24))
                        .order_by(Alert.created_at.desc()).limit(20))
    return QueueOut(today=today_stats(db, user), targets=targets, items=items,
                    alerts=[AppAlert(id=a.id, kind=a.kind, message=a.message, lead_id=a.lead_id,
                                     created_at=a.created_at) for a in alerts])


class AlertsReadIn(BaseModel):
    ids: list[uuid.UUID] = Field(max_length=200)


@router.post("/alerts/read")
def app_alerts_read(body: AlertsReadIn, s: tuple[User, Device] = Depends(approved_device),
                    db: Session = Depends(get_db)):
    user, _ = s
    now = utcnow()
    for a in db.scalars(select(Alert).where(Alert.user_id == user.id, Alert.id.in_(body.ids),
                                            Alert.read_at.is_(None))):
        a.read_at = now
    db.commit()
    return {"ok": True}


# ---- Numbers to watch for in the call history ----

@router.get("/numbers")
def numbers(s: tuple[User, Device] = Depends(approved_device), db: Session = Depends(get_db)):
    """Lead numbers this user may call. The phone uploads only calls with these numbers."""
    user, _ = s
    rows = db.execute(select(Lead.id, Lead.phone, Lead.alt_phone, Lead.name, Lead.assigned_at, Lead.created_at)
                      .where(lead_scope(user))).all()
    out = []
    for lead_id, phone, alt, name, assigned_at, created_at in rows:
        # Calls made before the lead was given to this person are not about this lead: the phone skips them.
        since = iso_utc(assigned_at or created_at)
        out.append({"lead_id": str(lead_id), "phone": phone, "name": name, "since": since})
        if alt:
            out.append({"lead_id": str(lead_id), "phone": alt, "name": name, "since": since})
    return {"numbers": out}


@router.get("/leads/{lead_id}", response_model=LeadDetail)
def app_lead(lead_id: uuid.UUID, s: tuple[User, Device] = Depends(approved_device), db: Session = Depends(get_db)):
    user, _ = s
    return lead_detail(db, user, get_visible_lead(db, user, lead_id))


# ---- Uploads from the phone ----

class CallIn(BaseModel):
    client_call_id: str = Field(min_length=1, max_length=64)
    phone: str = Field(max_length=40)
    direction: str
    started_at: datetime
    duration_s: int = Field(ge=0, le=86400)
    on_work_sim: bool | None = None
    placed_from_app: bool = False
    sim_label: str | None = Field(default=None, max_length=120)

    _t = field_validator("started_at")(lambda v: to_utc_naive(v) if isinstance(v, datetime) else v)


class CallsIn(BaseModel):
    calls: list[CallIn] = Field(max_length=500)


@router.post("/calls")
def upload_calls(body: CallsIn, s: tuple[User, Device] = Depends(approved_device), db: Session = Depends(get_db)):
    user, device = s
    result = {"saved": [], "duplicate": [], "not_lead": []}
    for c in body.calls:
        status, call = save_call(db, user, device, client_call_id=c.client_call_id, phone_raw=c.phone,
                                 direction=c.direction, started_at=c.started_at, duration_s=c.duration_s,
                                 on_work_sim=c.on_work_sim, placed_from_app=c.placed_from_app, sim_label=c.sim_label)
        entry = {"client_call_id": c.client_call_id}
        if call:
            entry["lead_id"] = str(call.lead_id)
        result[status].append(entry)
    device.last_seen_at = utcnow()
    db.commit()
    return result


class AppOutcomeIn(OutcomeIn):
    client_id: str = Field(min_length=8, max_length=64)
    lead_id: uuid.UUID
    call_client_id: str | None = Field(default=None, max_length=64)


@router.post("/outcomes")
def upload_outcome(body: AppOutcomeIn, s: tuple[User, Device] = Depends(approved_device),
                   db: Session = Depends(get_db)):
    user, device = s
    if db.scalar(select(AppSubmission).where(AppSubmission.device_id == device.id,
                                             AppSubmission.client_id == body.client_id)):
        return {"ok": True, "duplicate": True}
    lead = get_visible_lead(db, user, body.lead_id)
    record_outcome(db, lead, user, body.outcome, note=body.note, followup_at=body.followup_at,
                   followup_action=body.followup_action, visit_at=body.visit_at,
                   sales_owner_id=body.sales_owner_id, lost_reason=body.lost_reason, budget=body.budget,
                   buying_timeline=body.buying_timeline, decision_maker=body.decision_maker)
    if body.call_client_id:
        call = db.scalar(select(Call).where(Call.device_id == device.id, Call.client_call_id == body.call_client_id))
        if call and call.lead_id == lead.id:
            call.outcome = body.outcome
    db.add(AppSubmission(company_id=user.company_id, device_id=device.id, client_id=body.client_id, kind="outcome"))
    try:
        db.commit()
    except IntegrityError:
        # The same outcome arrived twice at the same moment; the first one was kept.
        db.rollback()
        return {"ok": True, "duplicate": True}
    return {"ok": True, "duplicate": False}


class FollowUpDoneIn(BaseModel):
    client_id: str = Field(min_length=8, max_length=64)


@router.post("/followups/{followup_id}/done")
def followup_done(followup_id: uuid.UUID, body: FollowUpDoneIn, s: tuple[User, Device] = Depends(approved_device),
                  db: Session = Depends(get_db)):
    user, _ = s
    f = db.scalar(select(FollowUp).where(FollowUp.id == followup_id, FollowUp.company_id == user.company_id))
    if not f:
        raise HTTPException(404, "Follow-up not found.")
    lead = get_visible_lead(db, user, f.lead_id)
    if f.status == "open":
        complete_followup(db, f, lead, user)
    db.commit()
    return {"ok": True}


class HealthIn(BaseModel):
    ok: bool
    checks: dict[str, bool | str | int | None] = Field(default_factory=dict)
    app_version: str | None = Field(default=None, max_length=20)


@router.post("/health")
def health(body: HealthIn, s: tuple[User, Device] = Depends(app_session), db: Session = Depends(get_db)):
    """The app reports once a day whether call logging can work: permissions, battery limits, last read."""
    _, device = s
    device.health = {"ok": body.ok, **{k: v for k, v in list(body.checks.items())[:30]}}
    device.health_at = device.last_seen_at = utcnow()
    if body.app_version:
        device.app_version = body.app_version
    db.commit()
    return {"ok": True}


@router.get("/today", response_model=Today)
def today(s: tuple[User, Device] = Depends(approved_device), db: Session = Depends(get_db)):
    return today_stats(db, s[0])
