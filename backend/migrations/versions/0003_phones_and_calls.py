"""Phase 2: telecaller phones, calls from the phone's call history, and outcome retries.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-22
"""

from alembic import op

from app import models
from app.db import Base

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

TABLES = ["devices", "calls", "app_submissions"]


def upgrade() -> None:
    bind = op.get_bind()
    Base.metadata.create_all(bind, tables=[Base.metadata.tables[t] for t in TABLES])
    if bind.dialect.name == "postgresql":
        # Same lock-down as 0002: only the backend may read these tables.
        for t in TABLES:
            op.execute(f'alter table public."{t}" enable row level security')


def downgrade() -> None:
    for t in reversed(TABLES):
        op.drop_table(t)
