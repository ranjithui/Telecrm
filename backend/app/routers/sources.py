"""Google Sheet connections: managers set them up; the sheet's script sends new rows with its key."""

import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import require_roles
from ..models import ADMIN, MANAGER, LeadSource, Project, User
from ..services.intake import new_key, receive_rows, source_for_key
from ..services.leads import audit

router = APIRouter(tags=["lead sources"])


class SourceIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    source_label: str = Field(min_length=1, max_length=100)
    project_id: uuid.UUID | None = None
    assign_mode: str = "round_robin"
    user_ids: list[uuid.UUID] = []


class SourcePatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    source_label: str | None = Field(default=None, min_length=1, max_length=100)
    project_id: uuid.UUID | None = None
    clear_project: bool = False
    assign_mode: str | None = None
    user_ids: list[uuid.UUID] | None = None
    active: bool | None = None


class SourceOut(BaseModel):
    id: uuid.UUID
    name: str
    kind: str
    key_hint: str
    source_label: str
    project_id: uuid.UUID | None
    assign_mode: str
    user_ids: list[str]
    active: bool
    created_at: datetime
    last_used_at: datetime | None
    created_count: int
    repeat_count: int
    invalid_count: int
    # Only in the answer that makes a key.
    key: str | None = None


class IntakeRow(BaseModel):
    row: int
    data: dict


class IntakeIn(BaseModel):
    sheet: str | None = Field(default=None, max_length=200)
    rows: list[IntakeRow]


def _out(s: LeadSource, key: str | None = None) -> SourceOut:
    return SourceOut(id=s.id, name=s.name, kind=s.kind, key_hint=s.key_hint, source_label=s.source_label,
                     project_id=s.project_id, assign_mode=s.assign_mode, user_ids=[str(u) for u in s.user_ids or []],
                     active=s.active, created_at=s.created_at, last_used_at=s.last_used_at,
                     created_count=s.created_count, repeat_count=s.repeat_count, invalid_count=s.invalid_count, key=key)


def _get(db: Session, user: User, source_id: uuid.UUID) -> LeadSource:
    s = db.get(LeadSource, source_id)
    if not s or s.company_id != user.company_id:
        raise HTTPException(404, "Sheet connection not found.")
    return s


def _check(db: Session, user: User, project_id: uuid.UUID | None, mode: str | None, user_ids: list[uuid.UUID] | None):
    if project_id:
        p = db.get(Project, project_id)
        if not p or p.company_id != user.company_id:
            raise HTTPException(400, "Unknown project.")
    if mode is not None and mode not in ("round_robin", "unassigned"):
        raise HTTPException(400, "Unknown assignment mode.")
    for uid in user_ids or []:
        u = db.get(User, uid)
        if not u or u.company_id != user.company_id or "telecaller" not in (u.roles or []):
            raise HTTPException(400, "Choose telecallers from your team.")


@router.get("/lead-sources", response_model=list[SourceOut])
def list_sources(user: User = Depends(require_roles(ADMIN, MANAGER)), db: Session = Depends(get_db)):
    rows = db.scalars(select(LeadSource).where(LeadSource.company_id == user.company_id)
                      .order_by(LeadSource.created_at))
    return [_out(s) for s in rows]


@router.post("/lead-sources", response_model=SourceOut, status_code=201)
def create_source(body: SourceIn, user: User = Depends(require_roles(ADMIN, MANAGER)), db: Session = Depends(get_db)):
    _check(db, user, body.project_id, body.assign_mode, body.user_ids)
    key, key_hash, hint = new_key()
    s = LeadSource(company_id=user.company_id, name=body.name.strip(), key_hash=key_hash, key_hint=hint,
                   source_label=body.source_label.strip(), project_id=body.project_id, assign_mode=body.assign_mode,
                   user_ids=[str(u) for u in body.user_ids], created_by=user.id)
    db.add(s)
    db.flush()
    audit(db, user, "lead_source_created", "lead_source", s.id, name=s.name)
    db.commit()
    return _out(s, key)


@router.patch("/lead-sources/{source_id}", response_model=SourceOut)
def update_source(source_id: uuid.UUID, body: SourcePatch, user: User = Depends(require_roles(ADMIN, MANAGER)),
                  db: Session = Depends(get_db)):
    s = _get(db, user, source_id)
    _check(db, user, body.project_id, body.assign_mode, body.user_ids)
    if body.name is not None:
        s.name = body.name.strip()
    if body.source_label is not None:
        s.source_label = body.source_label.strip()
    if body.project_id is not None:
        s.project_id = body.project_id
    elif body.clear_project:
        s.project_id = None
    if body.assign_mode is not None:
        s.assign_mode = body.assign_mode
    if body.user_ids is not None:
        s.user_ids = [str(u) for u in body.user_ids]
    if body.active is not None and body.active != s.active:
        s.active = body.active
        audit(db, user, "lead_source_" + ("resumed" if s.active else "paused"), "lead_source", s.id, name=s.name)
    db.commit()
    return _out(s)


@router.post("/lead-sources/{source_id}/new-key", response_model=SourceOut)
def replace_key(source_id: uuid.UUID, user: User = Depends(require_roles(ADMIN, MANAGER)), db: Session = Depends(get_db)):
    s = _get(db, user, source_id)
    key, s.key_hash, s.key_hint = new_key()
    audit(db, user, "lead_source_key_replaced", "lead_source", s.id, name=s.name)
    db.commit()
    return _out(s, key)


@router.delete("/lead-sources/{source_id}", status_code=204)
def delete_source(source_id: uuid.UUID, user: User = Depends(require_roles(ADMIN, MANAGER)), db: Session = Depends(get_db)):
    s = _get(db, user, source_id)
    audit(db, user, "lead_source_deleted", "lead_source", s.id, name=s.name)
    db.delete(s)
    db.commit()


@router.post("/intake/sheet")
def intake(body: IntakeIn, x_crm_key: str | None = Header(default=None), db: Session = Depends(get_db)):
    """Called by the script inside a connected Google Sheet. The key is the only sign-in."""
    src = source_for_key(db, x_crm_key)
    results = receive_rows(db, src, [r.model_dump() for r in body.rows], body.sheet)
    db.commit()
    return {"results": results}
