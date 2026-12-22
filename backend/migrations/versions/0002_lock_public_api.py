"""Keep CRM tables away from Supabase's public Data API.

Supabase can expose tables in the public schema through its REST API, to anyone holding the
project's publishable (anon) key. The CRM never uses that API: only our backend reads the
database, connecting as the table owner, which row-level security does not restrict.
So: turn row-level security on (with no policies, the API roles see nothing) and remove the
API roles' grants. Does nothing on SQLite or on a Postgres without Supabase's roles.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-22
"""

from alembic import op
from sqlalchemy import text

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

API_ROLES = ("anon", "authenticated")


def _tables(conn) -> list[str]:
    rows = conn.execute(text(
        "select tablename from pg_tables where schemaname = 'public'"))
    return [r[0] for r in rows]


def _api_roles(conn) -> list[str]:
    rows = conn.execute(text("select rolname from pg_roles where rolname = any(:r)"), {"r": list(API_ROLES)})
    return [r[0] for r in rows]


def upgrade() -> None:
    conn = op.get_bind()
    if conn.dialect.name != "postgresql":
        return
    roles = _api_roles(conn)
    for t in _tables(conn):
        op.execute(f'alter table public."{t}" enable row level security')
        for r in roles:
            op.execute(f'revoke all on table public."{t}" from {r}')
    for r in roles:
        # Tables added by later migrations should not be handed to the API roles either.
        op.execute(f"alter default privileges in schema public revoke all on tables from {r}")
        op.execute(f"alter default privileges in schema public revoke all on sequences from {r}")


def downgrade() -> None:
    conn = op.get_bind()
    if conn.dialect.name != "postgresql":
        return
    for t in _tables(conn):
        op.execute(f'alter table public."{t}" disable row level security')
