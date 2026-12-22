import csv
import io
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import can_reassign, current_user, get_visible_lead, has_role, lead_scope, require_roles, team_member_ids
from ..models import (MANAGER, SALES, TEAM_LEADER, TELECALLER, Booking, Company, FollowUp, Lead, LeadEvent, Project,
                      SiteVisit, Stage, User)
from ..phones import mask_phone, normalize_phone
from ..schemas import (
    EventOut,
    FollowUpIn,
    FollowUpOut,
    LeadCreate,
    LeadDetail,
    LeadList,
    LeadRow,
    LeadUpdate,
    NoteIn,
    OutcomeIn,
    ReassignIn,
    StageIn,
    BookingOut,
    VisitOut,
)
from ..services.rules import refresh_score
from ..services.visits import active_booking, move_stage
from ..services.leads import (
    active_user,
    add_event,
    allowed_stages,
    assign_owner,
    audit,
    change_stage,
    create_followup,
    record_outcome,
)
from ..timeutil import ist_day_bounds, utcnow

router = APIRouter(prefix="/leads", tags=["leads"])

TABS = ["all", "new", "followup_due", "no_next_step", "unassigned"]


def should_mask(db: Session, user: User) -> bool:
    if has_role(user, SALES, TEAM_LEADER, MANAGER):
        return False
    company = db.get(Company, user.company_id)
    return bool((company.settings or {}).get("mask_phones_for_telecallers"))


def name_maps(db: Session, cid: uuid.UUID) -> tuple[dict, dict]:
    users = {u.id: u.name for u in db.scalars(select(User).where(User.company_id == cid))}
    projects = {p.id: p.name for p in db.scalars(select(Project).where(Project.company_id == cid))}
    return users, projects


def open_stage_keys(db: Session, cid: uuid.UUID) -> list[str]:
    return list(db.scalars(select(Stage.key).where(Stage.company_id == cid, Stage.kind == "open")))


def tab_condition(db: Session, user: User, tab: str):
    if tab == "new":
        return Lead.stage == "new"
    if tab == "followup_due":
        _, end = ist_day_bounds()
        return and_(Lead.next_followup_at.is_not(None), Lead.next_followup_at < end)
    if tab == "no_next_step":
        return and_(Lead.stage.in_(open_stage_keys(db, user.company_id)), Lead.stage != "new",
                    Lead.next_followup_at.is_(None))
    if tab == "unassigned":
        return Lead.owner_id.is_(None)
    return None


def filters(user: User, q: str | None, stage: str | None, project_id: uuid.UUID | None,
            owner_id: str | None, source: str | None) -> list:
    conds = [lead_scope(user)]
    if q and q.strip():
        q = q.strip()
        digits = "".join(c for c in q if c.isdigit())
        text = Lead.name.ilike(f"%{q}%")
        conds.append(or_(text, Lead.phone.contains(digits)) if len(digits) >= 3 else text)
    if stage:
        conds.append(Lead.stage == stage)
    if project_id:
        conds.append(Lead.project_id == project_id)
    if owner_id == "none":
        conds.append(Lead.owner_id.is_(None))
    elif owner_id:
        try:
            conds.append(or_(Lead.owner_id == uuid.UUID(owner_id), Lead.sales_owner_id == uuid.UUID(owner_id)))
        except ValueError:
            raise HTTPException(400, "Bad owner filter.")
    if source:
        conds.append(Lead.source == source)
    return conds


@router.get("", response_model=LeadList)
def list_leads(q: str | None = None, stage: str | None = None, project_id: uuid.UUID | None = None,
               owner_id: str | None = None, source: str | None = None, tab: str = "all",
               page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=200),
               user: User = Depends(current_user), db: Session = Depends(get_db)):
    if tab not in TABS:
        raise HTTPException(400, "Unknown tab.")
    base = filters(user, q, stage, project_id, owner_id, source)
    counts = {}
    for t in TABS:
        c = tab_condition(db, user, t)
        counts[t] = db.scalar(select(func.count(Lead.id)).where(*base, *([c] if c is not None else [])))
    cond = tab_condition(db, user, tab)
    where = base + ([cond] if cond is not None else [])
    order = [Lead.next_followup_at.asc()] if tab == "followup_due" else [Lead.created_at.desc()]
    rows = db.scalars(select(Lead).where(*where).order_by(*order, Lead.id)
                      .offset((page - 1) * page_size).limit(page_size))
    users, projects = name_maps(db, user.company_id)
    mask = should_mask(db, user)
    items = [LeadRow(id=l.id, name=l.name, phone=mask_phone(l.phone) if mask else l.phone,
                     project=projects.get(l.project_id), source=l.source, stage=l.stage,
                     owner=users.get(l.owner_id), sales_owner=users.get(l.sales_owner_id),
                     attempt_count=l.attempt_count, next_followup_at=l.next_followup_at,
                     last_activity_at=l.last_activity_at, created_at=l.created_at, score=l.score or 0)
             for l in rows]
    return LeadList(items=items, total=counts[tab], page=page, page_size=page_size, counts=counts)


@router.get("/export")
def export_leads(q: str | None = None, stage: str | None = None, project_id: uuid.UUID | None = None,
                 owner_id: str | None = None, source: str | None = None,
                 user: User = Depends(require_roles(MANAGER)), db: Session = Depends(get_db)):
    where = filters(user, q, stage, project_id, owner_id, source)
    users, projects = name_maps(db, user.company_id)
    leads = list(db.scalars(select(Lead).where(*where).order_by(Lead.created_at.desc())))
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Name", "Phone", "Alternate phone", "Email", "City", "Budget", "Project", "Source", "Campaign",
                "Stage", "Lost reason", "Telecaller", "Sales executive", "Attempts", "Next follow-up (UTC)",
                "Created (UTC)"])
    for l in leads:
        w.writerow([l.name, l.phone, l.alt_phone, l.email, l.city, l.budget, projects.get(l.project_id), l.source,
                    l.campaign, l.stage, l.lost_reason, users.get(l.owner_id), users.get(l.sales_owner_id),
                    l.attempt_count, l.next_followup_at, l.created_at])
    audit(db, user, "leads_exported", "lead", None, count=len(leads),
          filters={"q": q, "stage": stage, "project_id": str(project_id) if project_id else None,
                   "owner_id": owner_id, "source": source})
    db.commit()
    return StreamingResponse(iter(["\ufeff" + buf.getvalue()]), media_type="text/csv",
                             headers={"Content-Disposition": 'attachment; filename="leads.csv"'})


def _check_owner_target(db: Session, user: User, owner_id: uuid.UUID) -> User:
    owner = active_user(db, user.company_id, owner_id, TELECALLER)
    if not has_role(user, MANAGER) and owner.id != user.id:
        members = set(db.scalars(team_member_ids(user)))
        if owner.id not in members:
            raise HTTPException(403, "You can only assign leads to yourself or your team.")
    return owner


@router.post("", response_model=LeadDetail, status_code=201)
def create_lead(body: LeadCreate, user: User = Depends(require_roles(MANAGER, TEAM_LEADER, TELECALLER)),
                db: Session = Depends(get_db)):
    phone = normalize_phone(body.phone)
    if not phone:
        raise HTTPException(400, "Enter a valid mobile number.")
    existing = db.scalar(select(Lead).where(Lead.company_id == user.company_id, Lead.phone == phone))
    if existing:
        owner = db.get(User, existing.owner_id) if existing.owner_id else None
        raise HTTPException(409, f"This number is already a lead: {existing.name}"
                                 + (f" (owner: {owner.name})." if owner else "."))
    alt = normalize_phone(body.alt_phone) if body.alt_phone else None
    if body.project_id:
        _project(db, user, body.project_id)
    if body.owner_id and (has_role(user, MANAGER, TEAM_LEADER)):
        owner = _check_owner_target(db, user, body.owner_id)
    elif has_role(user, TELECALLER):
        owner = user
    else:
        owner = None
    lead = Lead(company_id=user.company_id, name=body.name.strip(), phone=phone, alt_phone=alt,
                email=body.email, city=body.city, budget=body.budget, project_id=body.project_id,
                source=body.source or "Manual", campaign=body.campaign, remarks=body.remarks, stage="new")
    db.add(lead)
    db.flush()
    add_event(db, lead, "created", user, via="manual", source=lead.source)
    if owner:
        assign_owner(db, lead, owner, user)
    db.commit()
    return lead_detail(db, user, lead)


def _project(db: Session, user: User, project_id: uuid.UUID) -> Project:
    p = db.get(Project, project_id)
    if not p or p.company_id != user.company_id:
        raise HTTPException(400, "Unknown project.")
    return p


def visit_out(v: SiteVisit, lead: Lead, users: dict, projects: dict, mask: bool) -> VisitOut:
    return VisitOut(id=v.id, lead_id=lead.id, lead_name=lead.name,
                    lead_phone=mask_phone(lead.phone) if mask else lead.phone, lead_stage=lead.stage,
                    project=projects.get(v.project_id or lead.project_id), scheduled_at=v.scheduled_at,
                    status=v.status, sales_owner_id=v.sales_owner_id, sales_owner=users.get(v.sales_owner_id),
                    booked_by=users.get(v.booked_by_id), feedback=v.feedback, cancel_reason=v.cancel_reason)


def booking_out(b: Booking, users: dict) -> BookingOut:
    return BookingOut(id=b.id, unit=b.unit, deal_value=b.deal_value, booking_date=b.booking_date,
                      sales_owner=users.get(b.sales_owner_id), telecaller=users.get(b.telecaller_id),
                      status=b.status, cancel_reason=b.cancel_reason)


def lead_detail(db: Session, user: User, lead: Lead) -> LeadDetail:
    users, projects = name_maps(db, user.company_id)
    # Open visits first (soonest first), then past ones (latest first).
    visits = sorted(db.scalars(select(SiteVisit).where(SiteVisit.lead_id == lead.id)),
                    key=lambda v: (v.status not in ("scheduled", "confirmed"),
                                   v.scheduled_at.timestamp() * (1 if v.status in ("scheduled", "confirmed") else -1)))
    booking = active_booking(db, lead)
    events = db.scalars(select(LeadEvent).where(LeadEvent.lead_id == lead.id)
                        .order_by(LeadEvent.at.desc(), LeadEvent.id))
    fus = db.scalars(select(FollowUp).where(FollowUp.lead_id == lead.id, FollowUp.status == "open")
                     .order_by(FollowUp.due_at))
    mask = should_mask(db, user)
    return LeadDetail(
        id=lead.id, name=lead.name, phone=mask_phone(lead.phone) if mask else lead.phone, phone_masked=mask,
        alt_phone=(mask_phone(lead.alt_phone) if mask and lead.alt_phone else lead.alt_phone),
        email=lead.email, city=lead.city, budget=lead.budget, project_id=lead.project_id,
        project=projects.get(lead.project_id), source=lead.source, campaign=lead.campaign, remarks=lead.remarks,
        stage=lead.stage, lost_reason=lead.lost_reason, owner_id=lead.owner_id, owner=users.get(lead.owner_id),
        sales_owner_id=lead.sales_owner_id, sales_owner=users.get(lead.sales_owner_id),
        attempt_count=lead.attempt_count, next_followup_at=lead.next_followup_at,
        last_activity_at=lead.last_activity_at, stage_changed_at=lead.stage_changed_at, created_at=lead.created_at,
        score=lead.score or 0, score_reasons=lead.score_reasons or [], buying_timeline=lead.buying_timeline,
        decision_maker=lead.decision_maker, assigned_at=lead.assigned_at, first_called_at=lead.first_called_at,
        unit=lead.unit, deal_value=lead.deal_value,
        visits=[visit_out(v, lead, users, projects, mask) for v in visits],
        booking=booking_out(booking, users) if booking else None,
        events=[EventOut(id=e.id, at=e.at, kind=e.kind, actor=users.get(e.actor_id), data=e.data or {})
                for e in events],
        followups=[FollowUpOut(id=f.id, lead_id=lead.id, lead_name=lead.name, lead_stage=lead.stage,
                               assignee=users.get(f.assignee_id), due_at=f.due_at, action=f.action,
                               status=f.status) for f in fus],
        can_reassign=can_reassign(user),
        allowed_stages=allowed_stages(db, user),
    )


@router.get("/{lead_id}", response_model=LeadDetail)
def get_lead(lead_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return lead_detail(db, user, get_visible_lead(db, user, lead_id))


@router.patch("/{lead_id}", response_model=LeadDetail)
def update_lead(lead_id: uuid.UUID, body: LeadUpdate, user: User = Depends(current_user),
                db: Session = Depends(get_db)):
    lead = get_visible_lead(db, user, lead_id)
    changes = body.model_dump(exclude_unset=True)
    if "phone" in changes:
        if should_mask(db, user):
            raise HTTPException(403, "You cannot change the phone number.")
        phone = normalize_phone(changes["phone"])
        if not phone:
            raise HTTPException(400, "Enter a valid mobile number.")
        other = db.scalar(select(Lead).where(Lead.company_id == user.company_id, Lead.phone == phone,
                                             Lead.id != lead.id))
        if other:
            raise HTTPException(409, f"This number already belongs to another lead: {other.name}.")
        changes["phone"] = phone
    if "alt_phone" in changes and changes["alt_phone"]:
        changes["alt_phone"] = normalize_phone(changes["alt_phone"])
        if not changes["alt_phone"]:
            raise HTTPException(400, "Enter a valid alternate number.")
    if changes.get("project_id"):
        _project(db, user, changes["project_id"])
    changed = {}
    for k, v in changes.items():
        if getattr(lead, k) != v:
            changed[k] = str(v) if v is not None else None
            setattr(lead, k, v)
    if changed:
        add_event(db, lead, "edited", user, fields=sorted(changed))
        refresh_score(db, lead)
        db.commit()
    return lead_detail(db, user, lead)


@router.post("/{lead_id}/stage", response_model=LeadDetail)
def set_stage(lead_id: uuid.UUID, body: StageIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    lead = get_visible_lead(db, user, lead_id)
    move_stage(db, lead, user, body.stage, lost_reason=body.lost_reason, visit_at=body.visit_at,
               sales_owner_id=body.sales_owner_id, visit_feedback=body.visit_feedback, unit=body.unit,
               deal_value=body.deal_value, booking_date=body.booking_date)
    db.commit()
    return lead_detail(db, user, lead)


@router.post("/{lead_id}/outcome", response_model=LeadDetail)
def save_outcome(lead_id: uuid.UUID, body: OutcomeIn, user: User = Depends(current_user),
                 db: Session = Depends(get_db)):
    lead = get_visible_lead(db, user, lead_id)
    if body.followup_at and body.followup_at < utcnow():
        raise HTTPException(400, "The follow-up time is in the past.")
    record_outcome(db, lead, user, body.outcome, note=body.note.strip(), followup_at=body.followup_at,
                   followup_action=body.followup_action, visit_at=body.visit_at,
                   sales_owner_id=body.sales_owner_id, lost_reason=body.lost_reason, budget=body.budget,
                   buying_timeline=body.buying_timeline, decision_maker=body.decision_maker)
    db.commit()
    return lead_detail(db, user, lead)


@router.post("/{lead_id}/notes", response_model=LeadDetail)
def add_note(lead_id: uuid.UUID, body: NoteIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    lead = get_visible_lead(db, user, lead_id)
    add_event(db, lead, "note", user, text=body.text.strip())
    lead.last_activity_at = utcnow()
    db.commit()
    return lead_detail(db, user, lead)


@router.post("/{lead_id}/followups", response_model=LeadDetail)
def add_followup(lead_id: uuid.UUID, body: FollowUpIn, user: User = Depends(current_user),
                 db: Session = Depends(get_db)):
    lead = get_visible_lead(db, user, lead_id)
    if body.due_at < utcnow():
        raise HTTPException(400, "The follow-up time is in the past.")
    create_followup(db, lead, body.due_at, body.action, user)
    db.commit()
    return lead_detail(db, user, lead)


@router.post("/reassign")
def reassign(body: ReassignIn, user: User = Depends(require_roles(MANAGER, TEAM_LEADER)),
             db: Session = Depends(get_db)):
    if not (body.owner_id or body.sales_owner_id or body.unassign):
        raise HTTPException(400, "Choose who gets the leads.")
    owner = _check_owner_target(db, user, body.owner_id) if body.owner_id else None
    sales = active_user(db, user.company_id, body.sales_owner_id, SALES) if body.sales_owner_id else None
    leads = list(db.scalars(select(Lead).where(Lead.id.in_(body.lead_ids), lead_scope(user))))
    if len(leads) != len(set(body.lead_ids)):
        raise HTTPException(404, "Some leads were not found or are not yours to reassign.")
    for lead in leads:
        if owner or body.unassign:
            assign_owner(db, lead, owner, user, reason="reassigned")
        if sales and lead.sales_owner_id != sales.id:
            lead.sales_owner_id = sales.id
            add_event(db, lead, "assigned", user, role="sales", to=str(sales.id), to_name=sales.name)
    audit(db, user, "leads_reassigned", "lead", None, count=len(leads),
          owner=str(owner.id) if owner else None, sales_owner=str(sales.id) if sales else None,
          unassign=body.unassign)
    db.commit()
    return {"updated": len(leads)}


@router.delete("/{lead_id}")
def delete_lead(lead_id: uuid.UUID, user: User = Depends(require_roles(MANAGER)), db: Session = Depends(get_db)):
    """Removes personal data on request (Digital Personal Data Protection Act). Counts in reports stay."""
    lead = get_visible_lead(db, user, lead_id)
    lead.name = "Deleted lead"
    lead.phone = f"deleted-{lead.id.hex[:16]}"
    lead.alt_phone = lead.email = lead.city = lead.budget = lead.remarks = lead.campaign = None
    lead.deleted = True
    for e in db.scalars(select(LeadEvent).where(LeadEvent.lead_id == lead.id, LeadEvent.kind.in_(["note", "outcome"]))):
        e.data = {k: v for k, v in (e.data or {}).items() if k not in ("text", "note")}
    for f in db.scalars(select(FollowUp).where(FollowUp.lead_id == lead.id, FollowUp.status == "open")):
        f.status = "cancelled"
    lead.next_followup_at = None
    audit(db, user, "lead_deleted", "lead", lead.id)
    db.commit()
    return {"ok": True}
