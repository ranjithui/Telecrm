from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..db import get_db
from ..deps import COOKIE, current_user
from ..models import Company, User
from ..schemas import LoginIn, MeOut
from ..security import make_token, verify_password
from ..timeutil import utcnow

router = APIRouter(prefix="/auth", tags=["auth"])


def me_out(db: Session, u: User) -> MeOut:
    company = db.get(Company, u.company_id)
    return MeOut(id=u.id, name=u.name, login=u.login, phone=u.phone, roles=u.roles or [],
                 team_leader_id=u.team_leader_id, active=u.active, last_login_at=u.last_login_at,
                 company_name=company.name)


@router.post("/login", response_model=MeOut)
def login(body: LoginIn, response: Response, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.login == body.login.strip().lower()))
    if not user or not user.active or not verify_password(user.password_hash, body.password):
        raise HTTPException(401, "Wrong login or password.")
    user.last_login_at = utcnow()
    db.commit()
    response.set_cookie(COOKIE, make_token(user), httponly=True, samesite="lax",
                        secure=settings.cookie_secure, max_age=settings.session_hours * 3600, path="/")
    return me_out(db, user)


@router.post("/logout")
def logout(response: Response):
    response.delete_cookie(COOKIE, path="/")
    return {"ok": True}


@router.get("/me", response_model=MeOut)
def me(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return me_out(db, user)
