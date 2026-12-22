"""New leads sent by a connected Google Sheet: each row is checked, de-duplicated, created and assigned."""

import hashlib
import secrets
from datetime import timedelta

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import TELECALLER, Company, LeadSource, Lead, Project, Stage, User
from ..phones import normalize_phone
from ..timeutil import utcnow
from .importer import guess_mapping
from .leads import RoundRobin, add_event, assign_owner, change_stage

MAX_ROWS = 200
KEY_PREFIX = "cugk_"
# A row sent again this soon after it made a lead (say the sheet missed our answer) is not a new enquiry.
RESEND_WINDOW = timedelta(hours=2)
PLATFORMS = {"fb": "Facebook", "facebook": "Facebook", "ig": "Instagram", "instagram": "Instagram"}


def hash_key(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def new_key() -> tuple[str, str, str]:
    """A fresh key, its hash and a short hint to tell keys apart."""
    key = KEY_PREFIX + secrets.token_urlsafe(30)
    return key, hash_key(key), key[:9] + "…" + key[-4:]


def source_for_key(db: Session, key: str | None) -> LeadSource:
    if not key or not key.startswith(KEY_PREFIX):
        raise HTTPException(401, "Missing or wrong CRM key. Copy the script again from CRM › Settings › Google Sheets.")
    src = db.scalar(select(LeadSource).where(LeadSource.key_hash == hash_key(key.strip())))
    if not src:
        raise HTTPException(401, "This CRM key is not valid any more. Copy the script again from CRM › Settings › Google Sheets.")
    if not src.active:
        raise HTTPException(403, "This sheet connection is paused in the CRM.")
    return src


def _text(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v).strip()


def _phone(raw: str) -> str | None:
    s = raw.strip()
    # Facebook lead-ad sheets write numbers as "p:+919876543210".
    if s.lower().startswith("p:"):
        s = s[2:]
    return normalize_phone(s)


def receive_rows(db: Session, src: LeadSource, rows: list[dict], sheet_name: str | None) -> list[dict]:
    if len(rows) > MAX_ROWS:
        raise HTTPException(400, f"Send at most {MAX_ROWS} rows at a time.")
    company = db.get(Company, src.company_id)
    projects = {p.name.lower(): p.id for p in db.scalars(select(Project).where(Project.company_id == src.company_id))}
    kinds = {s.key: s.kind for s in db.scalars(select(Stage).where(Stage.company_id == src.company_id))}
    users = {u.id: u for u in db.scalars(select(User).where(User.company_id == src.company_id))}
    now = utcnow()
    picker: list[RoundRobin | None] = []

    def next_owner() -> User | None:
        if src.assign_mode != "round_robin":
            return None
        if not picker:
            try:
                ids = [u for u in users if str(u) in set(src.user_ids or [])] or None
                picker.append(RoundRobin(db, company, ids))
            except HTTPException:
                picker.append(None)  # no active telecallers: leave the lead unassigned
        return picker[0].next() if picker[0] else None

    results: list[dict] = []
    seen: dict[str, int] = {}
    for item in rows:
        row_no = item.get("row")
        data = item.get("data") or {}
        if not isinstance(data, dict):
            results.append({"row": row_no, "status": "invalid", "message": "Row data is not readable."})
            continue
        headers = [str(h) for h in data.keys()]
        values = [_text(v) for v in data.values()]
        if not any(values):
            results.append({"row": row_no, "status": "skipped", "message": "Empty row."})
            continue
        mapping = guess_mapping(headers)

        def val(field: str) -> str:
            i = mapping.get(field)
            return values[i] if i is not None else ""

        if mapping.get("phone") is None:
            results.append({"row": row_no, "status": "invalid",
                            "message": "No phone column found. Name a column Phone or Mobile."})
            src.invalid_count += 1
            continue
        if not val("phone"):
            # Someone may still be typing the row in: try again on the next send.
            results.append({"row": row_no, "status": "waiting", "message": "No phone number yet."})
            continue
        phone = _phone(val("phone"))
        if not phone:
            results.append({"row": row_no, "status": "invalid", "message": f"Not a valid phone number: {val('phone')[:30]}"})
            src.invalid_count += 1
            continue
        if phone in seen:
            results.append({"row": row_no, "status": "repeat", "message": f"Same number as row {seen[phone]}."})
            continue
        seen[phone] = row_no

        project_name = val("project")
        project_id = projects.get(project_name.lower()) if project_name else None
        source = val("source")
        source = PLATFORMS.get(source.lower(), source) if source else src.source_label
        campaign = val("campaign") or None
        lead = db.scalar(select(Lead).where(Lead.company_id == src.company_id, Lead.phone == phone))

        if lead is None:
            alt = _phone(val("alt_phone")) if val("alt_phone") else None
            lead = Lead(company_id=src.company_id, name=(val("name") or "Unknown")[:200], phone=phone, alt_phone=alt,
                        email=val("email")[:200] or None, city=val("city")[:120] or None,
                        budget=val("budget")[:100] or None, project_id=project_id or src.project_id,
                        source=source[:100], campaign=(campaign or "")[:200] or None, remarks=val("remarks") or None,
                        stage="new", created_at=now, last_activity_at=now, stage_changed_at=now)
            db.add(lead)
            db.flush()
            add_event(db, lead, "created", None, via="sheet", source=lead.source, sheet=sheet_name or src.name,
                      row=row_no)
            owner = next_owner()
            if owner:
                assign_owner(db, lead, owner, None, reason=f"new lead from {src.name}")
            src.created_count += 1
            results.append({"row": row_no, "status": "created", "lead_id": str(lead.id),
                            "message": f"Added · {owner.name}" if owner else "Added · not assigned"})
            continue

        owner = users.get(lead.owner_id) if lead.owner_id else None
        if lead.created_at and lead.created_at >= now - RESEND_WINDOW and lead.source == source:
            results.append({"row": row_no, "status": "existing", "lead_id": str(lead.id),
                            "message": "Already added" + (f" · {owner.name}" if owner else "")})
            continue
        src.repeat_count += 1
        if kinds.get(lead.stage, "open") in ("lost", "nurture", "invalid"):
            add_event(db, lead, "reenquiry", None, source=source, campaign=campaign, sheet=sheet_name or src.name,
                      returning=True)
            change_stage(db, lead, "new", None, check_permission=False)
            lead.attempt_count = 0
            lead.first_called_at = None
            lead.assigned_at = now
            lead.last_activity_at = now
            if not (owner and owner.active and TELECALLER in (owner.roles or [])):
                owner = next_owner()
                if owner:
                    assign_owner(db, lead, owner, None, reason="returning lead")
            results.append({"row": row_no, "status": "returning", "lead_id": str(lead.id),
                            "message": "Old lead enquired again · reopened" + (f" · {owner.name}" if owner else "")})
        else:
            for f, v in (("email", val("email")[:200]), ("city", val("city")[:120]), ("budget", val("budget")[:100])):
                if v and not getattr(lead, f):
                    setattr(lead, f, v)
            if project_id and not lead.project_id:
                lead.project_id = project_id
            lead.last_activity_at = now
            add_event(db, lead, "reenquiry", None, source=source, campaign=campaign, sheet=sheet_name or src.name)
            results.append({"row": row_no, "status": "existing", "lead_id": str(lead.id),
                            "message": "Already a lead · enquired again" + (f" · {owner.name}" if owner else "")})
    src.last_used_at = now
    return results
