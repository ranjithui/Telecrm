"""Lead sources: Google Sheets that send new rows to the CRM.

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-22
"""

from alembic import op

from app import models  # noqa: F401
from app.db import Base

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    Base.metadata.create_all(bind, tables=[Base.metadata.tables["lead_sources"]])
    if bind.dialect.name == "postgresql":
        op.execute('alter table public."lead_sources" enable row level security')


def downgrade() -> None:
    op.drop_table("lead_sources")
