"""Users, projects and settings (stages, outcomes, lost reasons)."""

import re
import uuid

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import current_user, require_roles
from ..models import ADMIN, MANAGER, TEAM_LEADER, Company, Outcome, Project, Stage, User
from ..schemas import (
    MetaOut,
    OutcomeOut,
    PasswordIn,
    ProjectIn,
    ProjectOut,
    StageOut,
    UserBrief,
    UserCreate,
    UserOut,
    UserUpdate,
)
from ..security import hash_password
from ..services.leads import allowed_stages, audit

router = APIRouter(tags=["admin"])


@router.get("/meta", response_model=MetaOut)
def meta(user: User = Depends(current_user), db: Session = Depends(get_db)):
    cid = user.company_id
    company = db.get(Company, cid)
    return MetaOut(
        stages=list(db.scalars(select(Stage).where(Stage.company_id == cid).order_by(Stage.position))),
        outcomes=list(db.scalars(select(Outcome).where(Outcome.company_id == cid, Outcome.active.is_(True))
                                 .order_by(Outcome.position))),
        projects=list(db.scalars(select(Project).where(Project.company_id == cid, Project.active.is_(True))
                                 .order_by(Project.name))),
        users=list(db.scalars(select(User).where(User.company_id == cid).order_by(User.name))),
        lost_reasons=(company.settings or {}).get("lost_reasons", []),
        allowed_stages=allowed_stages(db, user),
        mask_phones_for_telecallers=bool((company.settings or {}).get("mask_phones_for_telecallers")),
    )


# ---- Users (admin) ----

def _user_in_company(db: Session, admin: User, user_id: uuid.UUID) -> User:
    u = db.get(User, user_id)
    if not u or u.company_id != admin.company_id:
        raise HTTPException(404, "User not found.")
    return u


def _check_leader(db: Session, admin: User, leader_id: uuid.UUID | None) -> None:
    if leader_id is None:
        return
    leader = _user_in_company(db, admin, leader_id)
    if TEAM_LEADER not in (leader.roles or []):
        raise HTTPException(400, f"{leader.name} is not a team leader.")


@router.get("/users", response_model=list[UserOut])
def list_users(admin: User = Depends(require_roles(ADMIN, MANAGER)), db: Session = Depends(get_db)):
    return list(db.scalars(select(User).where(User.company_id == admin.company_id).order_by(User.name)))


@router.post("/users", response_model=UserOut, status_code=201)
def create_user(body: UserCreate, admin: User = Depends(require_roles(ADMIN)), db: Session = Depends(get_db)):
    login = body.login.strip().lower()
    if db.scalar(select(User).where(User.login == login)):
        raise HTTPException(409, "Someone already uses this login.")
    _check_leader(db, admin, body.team_leader_id)
    u = User(company_id=admin.company_id, name=body.name.strip(), login=login, phone=body.phone,
             password_hash=hash_password(body.password), roles=body.roles, team_leader_id=body.team_leader_id)
    db.add(u)
    db.flush()
    audit(db, admin, "user_created", "user", u.id, name=u.name, roles=u.roles)
    db.commit()
    return u


@router.patch("/users/{user_id}", response_model=UserOut)
def update_user(user_id: uuid.UUID, body: UserUpdate, admin: User = Depends(require_roles(ADMIN)),
                db: Session = Depends(get_db)):
    u = _user_in_company(db, admin, user_id)
    changes = body.model_dump(exclude_unset=True, exclude={"clear_team_leader"})
    if u.id == admin.id and (body.active is False or (body.roles is not None and ADMIN not in body.roles)):
        raise HTTPException(400, "You cannot remove your own admin access.")
    if body.team_leader_id is not None:
        if body.team_leader_id == u.id:
            raise HTTPException(400, "A user cannot lead themselves.")
        _check_leader(db, admin, body.team_leader_id)
    for k, v in changes.items():
        setattr(u, k, v)
    if body.clear_team_leader:
        u.team_leader_id = None
    if body.active is False:
        u.token_version += 1
    audit(db, admin, "user_updated", "user", u.id, **{k: str(v) for k, v in changes.items()})
    db.commit()
    return u


@router.post("/users/{user_id}/password")
def reset_password(user_id: uuid.UUID, body: PasswordIn, admin: User = Depends(require_roles(ADMIN)),
                   db: Session = Depends(get_db)):
    u = _user_in_company(db, admin, user_id)
    u.password_hash = hash_password(body.password)
    u.token_version += 1
    audit(db, admin, "password_reset", "user", u.id)
    db.commit()
    return {"ok": True}


@router.post("/users/{user_id}/logout")
def force_logout(user_id: uuid.UUID, admin: User = Depends(require_roles(ADMIN)), db: Session = Depends(get_db)):
    u = _user_in_company(db, admin, user_id)
    u.token_version += 1
    audit(db, admin, "forced_logout", "user", u.id)
    db.commit()
    return {"ok": True}


# ---- Projects (admin, manager) ----

@router.get("/projects", response_model=list[ProjectOut])
def list_projects(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return list(db.scalars(select(Project).where(Project.company_id == user.company_id).order_by(Project.name)))


def _unique_project_name(db: Session, cid: uuid.UUID, name: str, exclude: uuid.UUID | None = None) -> None:
    q = select(Project).where(Project.company_id == cid, func.lower(Project.name) == name.lower())
    other = db.scalar(q)
    if other and other.id != exclude:
        raise HTTPException(409, "A project with this name already exists.")


@router.post("/projects", response_model=ProjectOut, status_code=201)
def create_project(body: ProjectIn, user: User = Depends(require_roles(ADMIN, MANAGER)), db: Session = Depends(get_db)):
    name = body.name.strip()
    _unique_project_name(db, user.company_id, name)
    p = Project(company_id=user.company_id, name=name, location=body.location, active=body.active)
    db.add(p)
    db.commit()
    return p


@router.patch("/projects/{project_id}", response_model=ProjectOut)
def update_project(project_id: uuid.UUID, body: ProjectIn, user: User = Depends(require_roles(ADMIN, MANAGER)),
                   db: Session = Depends(get_db)):
    p = db.get(Project, project_id)
    if not p or p.company_id != user.company_id:
        raise HTTPException(404, "Project not found.")
    name = body.name.strip()
    _unique_project_name(db, user.company_id, name, exclude=p.id)
    p.name, p.location, p.active = name, body.location, body.active
    db.commit()
    return p


# ---- Stages, outcomes and lost reasons (admin) ----

class StagePatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    probability: int | None = Field(default=None, ge=0, le=100)


class OutcomePatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    needs_followup: bool | None = None
    active: bool | None = None


class OutcomeNew(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    needs_followup: bool = False


class CompanyPatch(BaseModel):
    name: str | None = None
    lost_reasons: list[str] | None = None
    mask_phones_for_telecallers: bool | None = None


@router.patch("/settings/stages/{key}", response_model=StageOut)
def patch_stage(key: str, body: StagePatch, admin: User = Depends(require_roles(ADMIN)), db: Session = Depends(get_db)):
    s = db.scalar(select(Stage).where(Stage.company_id == admin.company_id, Stage.key == key))
    if not s:
        raise HTTPException(404, "Stage not found.")
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(s, k, v)
    audit(db, admin, "stage_settings", "stage", key, **body.model_dump(exclude_unset=True))
    db.commit()
    return s


@router.get("/settings/outcomes", response_model=list[OutcomeOut])
def all_outcomes(admin: User = Depends(require_roles(ADMIN)), db: Session = Depends(get_db)):
    return list(db.scalars(select(Outcome).where(Outcome.company_id == admin.company_id).order_by(Outcome.position)))


@router.post("/settings/outcomes", response_model=OutcomeOut, status_code=201)
def add_outcome(body: OutcomeNew, admin: User = Depends(require_roles(ADMIN)), db: Session = Depends(get_db)):
    key = re.sub(r"[^a-z0-9]+", "_", body.name.lower()).strip("_")[:40] or "outcome"
    if db.scalar(select(Outcome).where(Outcome.company_id == admin.company_id, Outcome.key == key)):
        raise HTTPException(409, "An outcome with this name already exists.")
    pos = db.scalar(select(func.max(Outcome.position)).where(Outcome.company_id == admin.company_id)) or 0
    o = Outcome(company_id=admin.company_id, key=key, name=body.name.strip(), position=pos + 1,
                needs_followup=body.needs_followup)
    db.add(o)
    audit(db, admin, "outcome_added", "outcome", key, name=o.name)
    db.commit()
    return o


@router.patch("/settings/outcomes/{key}", response_model=OutcomeOut)
def patch_outcome(key: str, body: OutcomePatch, admin: User = Depends(require_roles(ADMIN)),
                  db: Session = Depends(get_db)):
    o = db.scalar(select(Outcome).where(Outcome.company_id == admin.company_id, Outcome.key == key))
    if not o:
        raise HTTPException(404, "Outcome not found.")
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(o, k, v)
    audit(db, admin, "outcome_settings", "outcome", key, **body.model_dump(exclude_unset=True))
    db.commit()
    return o


@router.patch("/settings/company")
def patch_company(body: CompanyPatch, admin: User = Depends(require_roles(ADMIN)), db: Session = Depends(get_db)):
    company = db.get(Company, admin.company_id)
    s = dict(company.settings or {})
    if body.name is not None:
        name = body.name.strip()
        if not name or len(name) > 200:
            raise HTTPException(400, "Company name must be 1 to 200 characters.")
        company.name = name
    if body.lost_reasons is not None:
        reasons = [r.strip() for r in body.lost_reasons if r.strip()]
        if not reasons:
            raise HTTPException(400, "Keep at least one lost reason.")
        s["lost_reasons"] = reasons
    if body.mask_phones_for_telecallers is not None:
        s["mask_phones_for_telecallers"] = body.mask_phones_for_telecallers
    company.settings = s
    audit(db, admin, "company_settings", "company", company.id, **body.model_dump(exclude_unset=True))
    db.commit()
    return {"name": company.name, "lost_reasons": s.get("lost_reasons", []),
            "mask_phones_for_telecallers": s.get("mask_phones_for_telecallers", False)}
