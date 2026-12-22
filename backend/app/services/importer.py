"""Lead import from Excel or CSV: read the file, match columns, check duplicates, create and assign leads."""

import csv
import io
import re
import uuid
from datetime import date, datetime

from fastapi import HTTPException
from openpyxl import load_workbook
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import Company, ImportBatch, Lead, Project, Stage, User
from ..phones import normalize_phone
from ..timeutil import utcnow
from .leads import RoundRobin, active_user, add_event, assign_owner, audit, change_stage

MAX_ROWS = 20000
MAX_BYTES = 10 * 1024 * 1024

# CRM field -> label and the column names it is usually given.
FIELDS: dict[str, tuple[str, list[str]]] = {
    "name": ("Name", ["name", "full name", "customer name", "lead name", "client name", "first name"]),
    "phone": ("Phone", ["phone", "mobile", "mobile number", "mobile no", "phone number", "phone no", "contact",
                        "contact number", "contact no", "number", "whatsapp", "whatsapp number", "cell"]),
    "alt_phone": ("Alternate phone", ["alternate", "alternate number", "alt phone", "alternate phone",
                                      "phone 2", "mobile 2", "secondary phone"]),
    "email": ("Email", ["email", "email id", "e mail", "mail", "email address"]),
    "city": ("City / location", ["city", "location", "area", "locality"]),
    "budget": ("Budget", ["budget", "budget range", "price range"]),
    "project": ("Project", ["project", "project name", "property", "property name"]),
    "source": ("Source", ["source", "lead source", "platform"]),
    "campaign": ("Campaign", ["campaign", "campaign name", "ad name", "form name", "adset", "ad set name"]),
    "remarks": ("Notes", ["remarks", "notes", "comments", "comment", "message", "requirement", "description"]),
}


def _clean_header(h: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(h or "").lower()).strip()


def _cell_text(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    if isinstance(v, (datetime, date)):
        return v.isoformat()
    return str(v).strip()


def parse_file(filename: str, data: bytes) -> tuple[list[str], list[list[str]]]:
    if len(data) > MAX_BYTES:
        raise HTTPException(400, "The file is larger than 10 MB. Split it into smaller files.")
    name = filename.lower()
    if name.endswith((".xlsx", ".xlsm")):
        try:
            wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        except Exception:
            raise HTTPException(400, "Could not read this Excel file. Save it again as .xlsx or CSV.")
        ws = wb.worksheets[0]
        raw = [[_cell_text(v) for v in row] for row in ws.iter_rows(values_only=True)]
        wb.close()
    elif name.endswith((".csv", ".txt")):
        for enc in ("utf-8-sig", "cp1252"):
            try:
                text = data.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        else:
            raise HTTPException(400, "Could not read the text in this CSV file.")
        raw = [[c.strip() for c in row] for row in csv.reader(io.StringIO(text))]
    else:
        raise HTTPException(400, "Upload an Excel (.xlsx) or CSV file. Old .xls files must be saved as .xlsx first.")

    raw = [r for r in raw if any(c for c in r)]
    if not raw:
        raise HTTPException(400, "The file is empty.")
    headers = [h or f"Column {i + 1}" for i, h in enumerate(raw[0])]
    width = len(headers)
    rows = [(r + [""] * width)[:width] for r in raw[1:]]
    if not rows:
        raise HTTPException(400, "The file has a header row but no leads.")
    if len(rows) > MAX_ROWS:
        raise HTTPException(400, f"The file has {len(rows)} rows. The limit is {MAX_ROWS} per import.")
    return headers, rows


def guess_mapping(headers: list[str]) -> dict[str, int | None]:
    cleaned = [_clean_header(h) for h in headers]
    mapping: dict[str, int | None] = {}
    used: set[int] = set()
    for field, (_, names) in FIELDS.items():
        found = None
        for i, h in enumerate(cleaned):
            if i not in used and h in names:
                found = i
                break
        if found is None:
            for i, h in enumerate(cleaned):
                if i not in used and any(n in h for n in names if len(n) > 4):
                    found = i
                    break
        mapping[field] = found
        if found is not None:
            used.add(found)
    return mapping


def field_list() -> list[dict]:
    return [{"key": k, "label": label, "required": k in ("name", "phone")} for k, (label, _) in FIELDS.items()]


def create_batch(db: Session, user: User, filename: str, data: bytes) -> ImportBatch:
    headers, rows = parse_file(filename, data)
    batch = ImportBatch(company_id=user.company_id, filename=filename[:300], created_by=user.id,
                        headers=headers, rows=rows, mapping=guess_mapping(headers))
    db.add(batch)
    db.flush()
    return batch


class Plan:
    """What an import will do, worked out before anything is written."""

    def __init__(self):
        self.new: list[dict] = []
        self.updated: list[tuple[Lead, dict]] = []
        self.returning: list[tuple[Lead, dict]] = []
        self.duplicates_in_file = 0
        self.invalid_rows: list[dict] = []
        self.unknown_projects: set[str] = set()


def build_plan(db: Session, batch: ImportBatch, mapping: dict[str, int | None],
               default_project_id: uuid.UUID | None, default_source: str | None) -> Plan:
    if mapping.get("phone") is None:
        raise HTTPException(400, "Choose which column has the phone number.")
    width = len(batch.headers)
    for k, v in mapping.items():
        if k not in FIELDS:
            raise HTTPException(400, f"Unknown field: {k}")
        if v is not None and not 0 <= v < width:
            raise HTTPException(400, f"Column for {k} is out of range.")

    projects = {p.name.lower(): p.id for p in db.scalars(select(Project).where(Project.company_id == batch.company_id))}
    if default_project_id and default_project_id not in projects.values():
        raise HTTPException(400, "Unknown project.")
    kinds = {s.key: s.kind for s in db.scalars(select(Stage).where(Stage.company_id == batch.company_id))}

    def val(row, field):
        i = mapping.get(field)
        return row[i].strip() if i is not None and i < len(row) else ""

    parsed = []
    plan = Plan()
    seen: set[str] = set()
    for n, row in enumerate(batch.rows, start=2):
        raw_phone = val(row, "phone")
        phone = normalize_phone(raw_phone)
        if not phone:
            if len(plan.invalid_rows) < 50:
                plan.invalid_rows.append({"row": n, "phone": raw_phone, "name": val(row, "name")})
            else:
                plan.invalid_rows.append({"row": n})
            continue
        if phone in seen:
            plan.duplicates_in_file += 1
            continue
        seen.add(phone)
        project_name = val(row, "project")
        project_id = projects.get(project_name.lower()) if project_name else None
        if project_name and not project_id:
            plan.unknown_projects.add(project_name)
        rec = {
            "row": n,
            "phone": phone,
            "name": val(row, "name") or "Unknown",
            "alt_phone": normalize_phone(val(row, "alt_phone")) if val(row, "alt_phone") else None,
            "email": val(row, "email") or None,
            "city": val(row, "city") or None,
            "budget": val(row, "budget") or None,
            "project_id": project_id or default_project_id,
            "source": val(row, "source") or default_source or "Import",
            "campaign": val(row, "campaign") or None,
            "remarks": val(row, "remarks") or None,
        }
        parsed.append(rec)

    existing: dict[str, Lead] = {}
    phones = [r["phone"] for r in parsed]
    for i in range(0, len(phones), 500):
        chunk = phones[i:i + 500]
        for lead in db.scalars(select(Lead).where(Lead.company_id == batch.company_id, Lead.phone.in_(chunk))):
            existing[lead.phone] = lead

    for rec in parsed:
        lead = existing.get(rec["phone"])
        if lead is None:
            plan.new.append(rec)
        elif kinds.get(lead.stage, "open") in ("lost", "nurture", "invalid"):
            plan.returning.append((lead, rec))
        else:
            plan.updated.append((lead, rec))
    return plan


def summary(batch: ImportBatch, plan: Plan) -> dict:
    return {
        "total_rows": len(batch.rows),
        "ready": len(plan.new),
        "existing_updated": len(plan.updated),
        "returning": len(plan.returning),
        "duplicates_in_file": plan.duplicates_in_file,
        "invalid": len(plan.invalid_rows),
        "invalid_rows": [r for r in plan.invalid_rows if "phone" in r][:50],
        "unknown_projects": sorted(plan.unknown_projects)[:50],
    }


def commit_import(db: Session, user: User, batch: ImportBatch, mapping: dict, project_id: uuid.UUID | None,
                  source: str | None, assign_mode: str, user_ids: list[uuid.UUID]) -> dict:
    if batch.status != "preview":
        raise HTTPException(409, "This file has already been imported.")
    if assign_mode not in ("round_robin", "one_person", "unassigned"):
        raise HTTPException(400, "Unknown assignment mode.")
    plan = build_plan(db, batch, mapping, project_id, source)
    company = db.get(Company, user.company_id)

    picker = None
    single = None
    if assign_mode == "round_robin" and (plan.new or plan.returning):
        picker = RoundRobin(db, company, user_ids or None)
    elif assign_mode == "one_person":
        if len(user_ids) != 1:
            raise HTTPException(400, "Choose one telecaller.")
        single = active_user(db, user.company_id, user_ids[0], "telecaller")
    counts: dict[str, int] = {}

    def next_owner() -> User | None:
        if picker:
            return picker.next()
        if single:
            counts[single.name] = counts.get(single.name, 0) + 1
            return single
        return None

    now = utcnow()
    for rec in plan.new:
        lead = Lead(company_id=user.company_id, name=rec["name"][:200], phone=rec["phone"],
                    alt_phone=rec["alt_phone"], email=(rec["email"] or "")[:200] or None,
                    city=(rec["city"] or "")[:120] or None, budget=(rec["budget"] or "")[:100] or None,
                    project_id=rec["project_id"], source=rec["source"][:100],
                    campaign=(rec["campaign"] or "")[:200] or None, remarks=rec["remarks"], stage="new",
                    import_batch_id=batch.id, created_at=now, last_activity_at=now, stage_changed_at=now)
        db.add(lead)
        db.flush()
        add_event(db, lead, "created", user, via="import", source=lead.source, file=batch.filename)
        owner = next_owner()
        if owner:
            assign_owner(db, lead, owner, user, reason="import")

    for lead, rec in plan.updated:
        for f in ("email", "city", "budget", "alt_phone", "project_id"):
            if not getattr(lead, f) and rec.get(f):
                setattr(lead, f, rec[f])
        lead.last_activity_at = now
        add_event(db, lead, "reenquiry", user, source=rec["source"], campaign=rec["campaign"], file=batch.filename)

    for lead, rec in plan.returning:
        add_event(db, lead, "reenquiry", user, source=rec["source"], campaign=rec["campaign"], file=batch.filename,
                  returning=True)
        change_stage(db, lead, "new", user, check_permission=False)
        lead.attempt_count = 0
        # A returning lead must be called quickly again.
        lead.first_called_at = None
        lead.assigned_at = now
        earlier = db.get(User, lead.owner_id) if lead.owner_id else None
        if earlier and earlier.active and "telecaller" in (earlier.roles or []):
            counts[earlier.name] = counts.get(earlier.name, 0) + 1
        else:
            owner = next_owner()
            if owner:
                assign_owner(db, lead, owner, user, reason="returning lead")

    result = summary(batch, plan)
    if picker:
        for k, v in picker.counts.items():
            counts[k] = counts.get(k, 0) + v
    result.update({"created": len(plan.new), "assigned": counts})
    batch.status = "done"
    batch.mapping = {k: v for k, v in mapping.items()}
    batch.summary = {k: v for k, v in result.items() if k not in ("invalid_rows",)}
    batch.rows = []  # the leads now hold the data; do not keep a second copy
    audit(db, user, "leads_imported", "import", batch.id, file=batch.filename, created=len(plan.new),
          updated=len(plan.updated), returning=len(plan.returning), invalid=len(plan.invalid_rows))
    return result
