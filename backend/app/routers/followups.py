import uuid
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import current_user, lead_scope
from ..models import FollowUp, Lead, User
from ..schemas import FollowUpOut
from ..services.leads import complete_followup
from ..timeutil import ist_day_bounds, utcnow

router = APIRouter(prefix="/followups", tags=["followups"])

BUCKETS = ["overdue", "today", "tomorrow", "week"]


class FollowUpList(BaseModel):
    items: list[FollowUpOut]
    counts: dict[str, int]


def bucket_condition(bucket: str):
    now = utcnow()
    start, end = ist_day_bounds(now)
    if bucket == "overdue":
        return FollowUp.due_at < now
    if bucket == "today":
        return and_(FollowUp.due_at >= now, FollowUp.due_at < end)
    if bucket == "tomorrow":
        return and_(FollowUp.due_at >= end, FollowUp.due_at < end + timedelta(days=1))
    if bucket == "week":
        return and_(FollowUp.due_at >= now, FollowUp.due_at < start + timedelta(days=7))
    raise HTTPException(400, "Unknown bucket.")


@router.get("", response_model=FollowUpList)
def list_followups(bucket: str = "overdue", assignee_id: uuid.UUID | None = None,
                   user: User = Depends(current_user), db: Session = Depends(get_db)):
    base = [FollowUp.status == "open", FollowUp.company_id == user.company_id, lead_scope(user)]
    if assignee_id:
        base.append(FollowUp.assignee_id == assignee_id)
    joined = select(FollowUp, Lead).join(Lead, Lead.id == FollowUp.lead_id)
    counts = {b: db.scalar(select(func.count(FollowUp.id)).join(Lead, Lead.id == FollowUp.lead_id)
                           .where(*base, bucket_condition(b))) for b in BUCKETS}
    rows = db.execute(joined.where(*base, bucket_condition(bucket)).order_by(FollowUp.due_at).limit(500))
    names = {u.id: u.name for u in db.scalars(select(User).where(User.company_id == user.company_id))}
    items = [FollowUpOut(id=f.id, lead_id=l.id, lead_name=l.name, lead_stage=l.stage,
                         assignee=names.get(f.assignee_id), due_at=f.due_at, action=f.action, status=f.status)
             for f, l in rows]
    return FollowUpList(items=items, counts=counts)


@router.post("/{followup_id}/done")
def mark_done(followup_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    row = db.execute(select(FollowUp, Lead).join(Lead, Lead.id == FollowUp.lead_id)
                     .where(FollowUp.id == followup_id, lead_scope(user))).first()
    if not row:
        raise HTTPException(404, "Follow-up not found.")
    f, lead = row
    complete_followup(db, f, lead, user)
    db.commit()
    return {"ok": True}
