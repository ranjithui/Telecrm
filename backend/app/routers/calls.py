"""Web CRM routes for Phase 2: approving telecallers' phones and listing calls."""

import uuid
from datetime import date, datetime, time, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import current_user, has_role, require_roles, team_member_ids
from ..models import ADMIN, MANAGER, TEAM_LEADER, Call, Device, Lead, User
from ..phones import mask_phone
from ..schemas import UTCDateTime
from ..services.leads import audit
from ..timeutil import IST, ist_day_bounds, to_utc_naive, utcnow
from .leads import should_mask

router = APIRouter(tags=["calls and phones"])

# A phone that has not reported its daily health check for this long is shown as a problem.
HEALTH_STALE_HOURS = 26


# ---- Phones ----

class DeviceOut(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    user: str
    model: str | None
    android: str | None
    app_version: str | None
    status: str
    sim_type: str
    ownership: str
    work_sim_label: str | None
    health: dict
    health_at: UTCDateTime | None
    health_problem: str | None
    last_seen_at: UTCDateTime | None
    created_at: UTCDateTime
    calls_today: int


def health_problem(d: Device) -> str | None:
    """Plain-language reason call logging may have stopped on this phone, or None."""
    if d.status != "approved":
        return None
    if not d.health_at:
        return "No health check received yet"
    if utcnow() - d.health_at > timedelta(hours=HEALTH_STALE_HOURS):
        return "No health check for over a day: the app may be closed or blocked"
    h = d.health or {}
    names = {"call_log": "Call history permission is off", "phone": "Phone permission is off",
             "calls": "Calling permission is off", "battery": "Battery saver may stop the app",
             "work_sim": "No work SIM chosen", "notifications": "Notifications are off"}
    bad = [names.get(k, k) for k, v in h.items() if k in names and v is False]
    if bad:
        return "; ".join(bad)
    return None if h.get("ok", True) else "The app reported a problem"


@router.get("/devices", response_model=list[DeviceOut])
def list_devices(user: User = Depends(require_roles(ADMIN, MANAGER)), db: Session = Depends(get_db)):
    names = {u.id: u.name for u in db.scalars(select(User).where(User.company_id == user.company_id))}
    start, end = ist_day_bounds()
    counts: dict[uuid.UUID, int] = {}
    for (device_id,) in db.execute(select(Call.device_id).where(Call.company_id == user.company_id,
                                                                Call.started_at >= start, Call.started_at < end)):
        counts[device_id] = counts.get(device_id, 0) + 1
    devices = db.scalars(select(Device).where(Device.company_id == user.company_id)
                         .order_by(Device.status != "pending", Device.created_at.desc()))
    return [DeviceOut(id=d.id, user_id=d.user_id, user=names.get(d.user_id, "?"), model=d.model, android=d.android,
                      app_version=d.app_version, status=d.status, sim_type=d.sim_type, ownership=d.ownership,
                      work_sim_label=d.work_sim_label, health=d.health or {}, health_at=d.health_at,
                      health_problem=health_problem(d), last_seen_at=d.last_seen_at, created_at=d.created_at,
                      calls_today=counts.get(d.id, 0)) for d in devices]


class DevicePatch(BaseModel):
    status: str | None = None  # approved or revoked
    sim_type: str | None = None  # cug or normal
    ownership: str | None = None  # company or personal


@router.patch("/devices/{device_id}")
def patch_device(device_id: uuid.UUID, body: DevicePatch, admin: User = Depends(require_roles(ADMIN)),
                 db: Session = Depends(get_db)):
    d = db.scalar(select(Device).where(Device.id == device_id, Device.company_id == admin.company_id))
    if not d:
        raise HTTPException(404, "Phone not found.")
    if body.status is not None:
        if body.status not in ("approved", "revoked"):
            raise HTTPException(400, "Status must be approved or revoked.")
        d.status = body.status
        if body.status == "approved":
            d.approved_by, d.approved_at = admin.id, utcnow()
    if body.sim_type is not None:
        if body.sim_type not in ("cug", "normal"):
            raise HTTPException(400, "SIM type must be cug or normal.")
        d.sim_type = body.sim_type
    if body.ownership is not None:
        if body.ownership not in ("company", "personal"):
            raise HTTPException(400, "Ownership must be company or personal.")
        d.ownership = body.ownership
    audit(db, admin, "device_" + (body.status or "edited"), "device", d.id, **body.model_dump(exclude_none=True))
    db.commit()
    return {"ok": True}


# ---- Calls ----

class CallRow(BaseModel):
    id: uuid.UUID
    lead_id: uuid.UUID
    lead_name: str
    phone: str
    user: str
    direction: str
    started_at: UTCDateTime
    duration_s: int
    answered: bool
    on_work_sim: bool | None
    placed_from_app: bool
    sim_label: str | None
    outcome: str | None


class PersonTotals(BaseModel):
    user_id: uuid.UUID
    user: str
    dials: int
    connected: int
    missed_in: int
    talk_s: int


class CallList(BaseModel):
    items: list[CallRow]
    total: int
    dials: int
    connected: int
    missed_in: int
    talk_s: int
    people: list[PersonTotals]


def _ist_range(day_from: date | None, day_to: date | None) -> tuple[datetime, datetime]:
    if not day_from:
        return ist_day_bounds()
    start = to_utc_naive(datetime.combine(day_from, time.min, tzinfo=IST))
    end = to_utc_naive(datetime.combine(day_to or day_from, time.min, tzinfo=IST) + timedelta(days=1))
    return start, end


def call_scope(user: User):
    """Managers see every call; team leaders their own and their team's; everyone else their own."""
    if has_role(user, MANAGER):
        return Call.company_id == user.company_id
    conds = [Call.user_id == user.id]
    if has_role(user, TEAM_LEADER):
        conds.append(Call.user_id.in_(team_member_ids(user)))
    return (Call.company_id == user.company_id) & or_(*conds)


@router.get("/calls", response_model=CallList)
def list_calls(day_from: date | None = None, day_to: date | None = None, user_id: uuid.UUID | None = None,
               direction: str | None = None, lead_id: uuid.UUID | None = None,
               page: int = Query(1, ge=1), page_size: int = Query(100, ge=1, le=500),
               user: User = Depends(current_user), db: Session = Depends(get_db)):
    start, end = _ist_range(day_from, day_to)
    if (end - start).days > 92:
        raise HTTPException(400, "Choose at most 3 months.")
    cond = call_scope(user) & (Call.started_at >= start) & (Call.started_at < end)
    if user_id:
        cond &= Call.user_id == user_id
    if lead_id:
        cond &= Call.lead_id == lead_id
    rows = db.execute(select(Call, Lead.name).join(Lead, Lead.id == Call.lead_id).where(cond)
                      .order_by(Call.started_at.desc())).all()
    names = {u.id: u.name for u in db.scalars(select(User).where(User.company_id == user.company_id))}
    mask = should_mask(db, user)

    people: dict[uuid.UUID, PersonTotals] = {}
    for c, _ in rows:
        p = people.setdefault(c.user_id, PersonTotals(user_id=c.user_id, user=names.get(c.user_id, "?"), dials=0,
                                                      connected=0, missed_in=0, talk_s=0))
        p.dials += c.direction == "out"
        p.connected += c.answered
        p.missed_in += c.direction in ("missed", "rejected")
        p.talk_s += c.duration_s if c.answered else 0

    shown = [(c, n) for c, n in rows if not direction or c.direction == direction or
             (direction == "missed" and c.direction == "rejected")]
    page_rows = shown[(page - 1) * page_size: page * page_size]
    items = [CallRow(id=c.id, lead_id=c.lead_id, lead_name=n, phone=mask_phone(c.phone) if mask else c.phone,
                     user=names.get(c.user_id, "?"), direction=c.direction, started_at=c.started_at,
                     duration_s=c.duration_s, answered=c.answered, on_work_sim=c.on_work_sim,
                     placed_from_app=c.placed_from_app, sim_label=c.sim_label, outcome=c.outcome)
             for c, n in page_rows]
    tot = list(people.values())
    return CallList(items=items, total=len(shown), dials=sum(p.dials for p in tot),
                    connected=sum(p.connected for p in tot), missed_in=sum(p.missed_in for p in tot),
                    talk_s=sum(p.talk_s for p in tot), people=sorted(tot, key=lambda p: -p.dials))
