import uuid

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import require_roles
from ..models import MANAGER, ImportBatch, User
from ..schemas import ImportCheck, ImportOptions, ImportPreview, ImportResult
from ..services import importer

router = APIRouter(prefix="/imports", tags=["imports"])


def _batch(db: Session, user: User, batch_id: uuid.UUID) -> ImportBatch:
    b = db.get(ImportBatch, batch_id)
    if not b or b.company_id != user.company_id:
        raise HTTPException(404, "Import not found.")
    return b


@router.post("", response_model=ImportPreview, status_code=201)
async def upload(file: UploadFile = File(...), user: User = Depends(require_roles(MANAGER)),
                 db: Session = Depends(get_db)):
    data = await file.read(importer.MAX_BYTES + 1)
    batch = importer.create_batch(db, user, file.filename or "leads.csv", data)
    db.commit()
    return ImportPreview(id=batch.id, filename=batch.filename, row_count=len(batch.rows), headers=batch.headers,
                         sample=batch.rows[:5], mapping=batch.mapping, fields=importer.field_list())


@router.post("/{batch_id}/check", response_model=ImportCheck)
def check(batch_id: uuid.UUID, body: ImportOptions, user: User = Depends(require_roles(MANAGER)),
          db: Session = Depends(get_db)):
    batch = _batch(db, user, batch_id)
    if batch.status != "preview":
        raise HTTPException(409, "This file has already been imported.")
    plan = importer.build_plan(db, batch, body.mapping, body.project_id, body.source)
    return importer.summary(batch, plan)


@router.post("/{batch_id}/commit", response_model=ImportResult)
def commit(batch_id: uuid.UUID, body: ImportOptions, user: User = Depends(require_roles(MANAGER)),
           db: Session = Depends(get_db)):
    batch = _batch(db, user, batch_id)
    result = importer.commit_import(db, user, batch, body.mapping, body.project_id, body.source,
                                    body.assign_mode, body.user_ids)
    db.commit()
    return result
