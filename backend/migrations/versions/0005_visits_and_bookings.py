"""Phase 4: site visits, bookings, unit and deal value on leads.

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-22
"""

import sqlalchemy as sa
from alembic import op

from app import models  # noqa: F401
from app.db import Base
from app.models import new_id

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

COLUMNS = [
    sa.Column("unit", sa.String(100), nullable=True),
    sa.Column("deal_value", sa.BigInteger(), nullable=True),
]


def upgrade() -> None:
    bind = op.get_bind()
    have = {c["name"] for c in sa.inspect(bind).get_columns("leads")}
    missing = [c for c in COLUMNS if c.name not in have]
    if missing:
        with op.batch_alter_table("leads") as b:
            for c in missing:
                b.add_column(c.copy())
    tables = [Base.metadata.tables["site_visits"], Base.metadata.tables["bookings"]]
    Base.metadata.create_all(bind, tables=tables)
    if bind.dialect.name == "postgresql":
        for t in ("site_visits", "bookings"):
            op.execute(f'alter table public."{t}" enable row level security')

    # Visits booked before Phase 4 were follow-ups named "Site visit": give each a visit record.
    f = Base.metadata.tables["followups"]
    leads = Base.metadata.tables["leads"]
    visits = Base.metadata.tables["site_visits"]
    done_already = {r[0] for r in bind.execute(sa.select(visits.c.followup_id))}
    rows = bind.execute(sa.select(f.c.id, f.c.company_id, f.c.lead_id, f.c.due_at, f.c.assignee_id, f.c.created_by,
                                  f.c.status, f.c.done_at, f.c.created_at, leads.c.project_id)
                        .join(leads, leads.c.id == f.c.lead_id).where(f.c.action == "Site visit")).all()
    status = {"open": "scheduled", "done": "done", "cancelled": "cancelled"}
    new = [dict(id=new_id(), company_id=r.company_id, lead_id=r.lead_id, project_id=r.project_id,
                scheduled_at=r.due_at, sales_owner_id=r.assignee_id, booked_by_id=r.created_by,
                status=status.get(r.status, "scheduled"), followup_id=r.id, done_at=r.done_at,
                created_at=r.created_at, updated_at=r.created_at)
           for r in rows if r.id not in done_already]
    if new:
        bind.execute(visits.insert(), new)


def downgrade() -> None:
    op.drop_table("bookings")
    op.drop_table("site_visits")
    with op.batch_alter_table("leads") as b:
        for c in reversed(COLUMNS):
            b.drop_column(c.name)
