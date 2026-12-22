"""Phase 3: speed-to-call clock, buying intent score, outcome signals and alerts.

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-22
"""

import sqlalchemy as sa
from alembic import op

from app import models  # noqa: F401
from app.db import Base

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

COLUMNS = [
    sa.Column("assigned_at", sa.DateTime(), nullable=True),
    sa.Column("first_called_at", sa.DateTime(), nullable=True),
    sa.Column("score", sa.Integer(), nullable=False, server_default="0"),
    sa.Column("score_reasons", sa.JSON(), nullable=True),
    sa.Column("buying_timeline", sa.String(20), nullable=True),
    sa.Column("decision_maker", sa.Boolean(), nullable=True),
]


def upgrade() -> None:
    bind = op.get_bind()
    # A fresh database already has these columns (0001 builds tables from the current models).
    have = {c["name"] for c in sa.inspect(bind).get_columns("leads")}
    missing = [c for c in COLUMNS if c.name not in have]
    if missing:
        with op.batch_alter_table("leads") as b:
            for c in missing:
                b.add_column(c.copy())
    # Existing leads: the speed-to-call clock starts at creation, and the first call is the first
    # call or outcome already recorded.
    op.execute("update leads set assigned_at = created_at")
    op.execute("""
        update leads set first_called_at = (
            select min(e.at) from lead_events e
            where e.lead_id = leads.id and (e.kind = 'outcome' or (e.kind = 'call' and e.data like '%"direction": "out"%'))
        )
    """) if bind.dialect.name == "sqlite" else op.execute("""
        update leads set first_called_at = (
            select min(e.at) from lead_events e
            where e.lead_id = leads.id and (e.kind = 'outcome' or (e.kind = 'call' and e.data->>'direction' = 'out'))
        )
    """)
    Base.metadata.create_all(bind, tables=[Base.metadata.tables["alerts"]])
    if bind.dialect.name == "postgresql":
        op.execute('alter table public."alerts" enable row level security')


def downgrade() -> None:
    op.drop_table("alerts")
    with op.batch_alter_table("leads") as b:
        for c in reversed(COLUMNS):
            b.drop_column(c.name)
