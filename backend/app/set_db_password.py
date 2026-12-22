"""Connect the backend to Supabase by typing the database password once, hidden.

    uv run python -m app.set_db_password

.env keeps the Supabase address on a line "# SUPABASE_URL=postgresql://user:PUT-PASSWORD-HERE@host/db".
This script asks for the password (nothing shows while you type or paste), tests it against
Supabase, and only if Supabase accepts it switches DATABASE_URL over to Supabase.
If the password is wrong, .env is left unchanged and the CRM keeps using the local database.
The password is never printed.
"""

import io
import re
import sys
from getpass import getpass
from pathlib import Path
from urllib.parse import quote

ENV = Path(__file__).resolve().parent.parent / ".env"
SUPA = re.compile(r"^# SUPABASE_URL=(postgres(?:ql)?://)([^:/@\s]+):(.*)@([^@\s]+)$", re.M)
ACTIVE = re.compile(r"^DATABASE_URL=.*$", re.M)


def main() -> None:
    if not ENV.exists():
        sys.exit(f"{ENV} not found.")
    text = io.open(ENV, encoding="utf-8").read()
    m = SUPA.search(text)
    if not m:
        sys.exit("No '# SUPABASE_URL=' line found in .env. Nothing changed.")

    pw = getpass("Supabase database password (hidden, paste then Enter): ").strip()
    if not pw:
        sys.exit("No password typed. Nothing changed.")
    url = f"{m.group(1)}{m.group(2)}:{quote(pw, safe='')}@{m.group(4)}"

    print("Testing the password with Supabase...")
    from sqlalchemy import create_engine, text as sql

    from app.db import normalize_url

    try:
        eng = create_engine(normalize_url(url), connect_args={"connect_timeout": 15})
        with eng.connect() as c:
            c.execute(sql("select 1"))
    except Exception as e:  # noqa: BLE001
        if "password authentication failed" in str(e):
            print("WRONG PASSWORD. Supabase did not accept it. Nothing changed; the CRM still uses the local database.")
            print("Reset it under Project settings -> Database -> Reset password, then run this again.")
        else:
            print("Could not reach Supabase:", type(e).__name__, "- nothing changed.")
        sys.exit(1)

    text = ACTIVE.sub(lambda _: "DATABASE_URL=" + url, text, count=1)
    io.open(ENV, "w", encoding="utf-8", newline="\n").write(text)
    print("CONNECTED. Saved to .env; the CRM now uses Supabase. Tell Claude: Connected to Supabase.")


if __name__ == "__main__":
    main()
