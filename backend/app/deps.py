"""Who is calling, and which leads they may see. Every permission is checked here on the server."""

import uuid

import jwt
from fastapi import Depends, HTTPException, Request
from sqlalchemy import and_, false, or_, select
from sqlalchemy.orm import Session

from .db import get_db
from .models import ADMIN, MANAGER, SALES, TEAM_LEADER, TELECALLER, Device, Lead, User
from .security import read_token

COOKIE = "cugcrm_session"


def _session(request: Request, db: Session) -> tuple[User, Device | None]:
    """The signed-in user, and their phone when the request comes from the telecaller app."""
    token = request.cookies.get(COOKIE)
    auth = request.headers.get("authorization", "")
    if not token and auth.lower().startswith("bearer "):
        token = auth[7:]
    if not token:
        raise HTTPException(401, "Please sign in.")
    try:
        data = read_token(token)
        user = db.get(User, uuid.UUID(data["sub"]))
        device = db.get(Device, uuid.UUID(data["did"])) if data.get("did") else None
    except (jwt.PyJWTError, KeyError, ValueError):
        raise HTTPException(401, "Your session has ended. Please sign in again.")
    if not user or not user.active or user.token_version != data.get("tv"):
        raise HTTPException(401, "Your session has ended. Please sign in again.")
    if data.get("did") and (not device or device.user_id != user.id or device.status == "revoked"):
        raise HTTPException(401, "This phone has been removed. Ask your admin.")
    return user, device


def current_user(request: Request, db: Session = Depends(get_db)) -> User:
    user, device = _session(request, db)
    # A phone may use the CRM only after an admin approves it.
    if device is not None and device.status != "approved":
        raise HTTPException(403, "This phone is waiting for admin approval.")
    request.state.device = device
    return user


def app_session(request: Request, db: Session = Depends(get_db)) -> tuple[User, Device]:
    """For the telecaller app's own routes. Works while the phone waits for approval."""
    user, device = _session(request, db)
    if device is None:
        raise HTTPException(400, "This route is for the telecaller app.")
    return user, device


def approved_device(request: Request, db: Session = Depends(get_db)) -> tuple[User, Device]:
    user, device = app_session(request, db)
    if device.status != "approved":
        raise HTTPException(403, "This phone is waiting for admin approval.")
    return user, device


def has_role(user: User, *roles: str) -> bool:
    return bool(set(user.roles or []) & set(roles))


def require_roles(*roles: str):
    def dep(user: User = Depends(current_user)) -> User:
        if not has_role(user, *roles):
            raise HTTPException(403, "You do not have permission to do this.")
        return user

    return dep


def team_member_ids(user: User):
    """Sub-query of users who report to this team leader."""
    return select(User.id).where(User.team_leader_id == user.id)


def lead_scope(user: User):
    """SQL condition for the leads this user may see.

    Manager: all leads. Team leader: own and team members' leads.
    Sales executive: leads handed to them. Telecaller: own leads.
    Admin alone manages settings and sees no leads.
    """
    company = and_(Lead.company_id == user.company_id, Lead.deleted.is_(False))
    if has_role(user, MANAGER):
        return company
    conds = []
    if has_role(user, TELECALLER, TEAM_LEADER):
        conds.append(Lead.owner_id == user.id)
    if has_role(user, SALES, TEAM_LEADER):
        conds.append(Lead.sales_owner_id == user.id)
    if has_role(user, TEAM_LEADER):
        members = team_member_ids(user)
        conds.append(Lead.owner_id.in_(members))
        conds.append(Lead.sales_owner_id.in_(members))
    return and_(company, or_(*conds) if conds else false())


def get_visible_lead(db: Session, user: User, lead_id: uuid.UUID) -> Lead:
    lead = db.scalar(select(Lead).where(Lead.id == lead_id, lead_scope(user)))
    if not lead:
        raise HTTPException(404, "Lead not found.")
    return lead


def can_reassign(user: User) -> bool:
    return has_role(user, MANAGER, TEAM_LEADER)


def is_admin(user: User) -> bool:
    return has_role(user, ADMIN)
