"""Fill a LOCAL SQLite database with a demo company, users and leads, for trying the screens.

    uv run python -m app.demo_seed

It refuses to run against any database that is not SQLite, so it can never touch Supabase.
Every demo user signs in with DEMO_PASSWORD below. These are throwaway test accounts.
"""

import random
from datetime import timedelta

from sqlalchemy import select

from app.config import settings
from app.db import SessionLocal
from app.models import Company, Lead, Project, User
from app.seed import create_company, create_user
from app.services.importer import commit_import, create_batch
from app.services.leads import record_outcome
from app.timeutil import utcnow

DEMO_PASSWORD = "demo-pass-2026"

USERS = [
    ("Ramesh Admin", "admin@demo.local", ["admin", "manager"]),
    ("Meena Leader", "meena@demo.local", ["team_leader"]),
    ("Priya S", "priya@demo.local", ["telecaller"]),
    ("Karthik R", "karthik@demo.local", ["telecaller"]),
    ("Divya M", "divya@demo.local", ["telecaller"]),
    ("Arun Kumar", "arun@demo.local", ["sales"]),
]

FIRST = ["Suresh", "Lakshmi", "Vignesh", "Anitha", "Rajesh", "Kavya", "Mohan", "Deepa", "Senthil", "Revathi",
         "Ganesh", "Pooja", "Bala", "Nithya", "Hari", "Swathi", "Prakash", "Janani", "Dinesh", "Keerthana"]
LAST = ["Kumar", "Raman", "Iyer", "Natarajan", "Pillai", "Reddy", "Shankar", "Babu", "Menon", "Subramani"]
SOURCES = ["Facebook ads", "99acres", "MagicBricks", "Walk-in", "Referral"]


def main() -> None:
    if not settings.database_url.startswith("sqlite"):
        raise SystemExit("demo_seed only runs on a local SQLite database.")
    rnd = random.Random(7)
    with SessionLocal() as db:
        if db.scalar(select(Company).where(Company.name == "Demo Realty")):
            raise SystemExit("Demo Realty already exists. Delete dev.db and run migrations again to start over.")
        company = create_company(db, "Demo Realty")
        users = {}
        for name, login, roles in USERS:
            users[login] = create_user(db, company, name, login, DEMO_PASSWORD, roles)
        leader = users["meena@demo.local"]
        for login in ("priya@demo.local", "karthik@demo.local"):
            users[login].team_leader_id = leader.id
        for pname, loc in [("Green Valley Plots", "Oragadam"), ("Lake View Villas", "Thalambur")]:
            db.add(Project(company_id=company.id, name=pname, location=loc))
        db.flush()

        lines = ["Name,Mobile,Project,Source,City,Budget"]
        seen = set()
        while len(lines) < 41:
            phone = f"9{rnd.randint(100000000, 999999999)}"
            if phone in seen:
                continue
            seen.add(phone)
            lines.append(",".join([
                f"{rnd.choice(FIRST)} {rnd.choice(LAST)}", phone,
                rnd.choice(["Green Valley Plots", "Lake View Villas"]), rnd.choice(SOURCES),
                rnd.choice(["Chennai", "Tambaram", "Guduvanchery", "Velachery"]),
                rnd.choice(["₹25–30 lakh", "₹40–50 lakh", "₹60 lakh+", ""]),
            ]))
        lines.append("Bad Number,12345,Lake View Villas,Expo,,")
        admin = users["admin@demo.local"]
        batch = create_batch(db, admin, "demo-leads.csv", "\n".join(lines).encode("utf-8"))
        telecallers = [users[k].id for k in ("priya@demo.local", "karthik@demo.local", "divya@demo.local")]
        commit_import(db, admin, batch, batch.mapping, None, None, "round_robin", telecallers)

        leads = list(db.scalars(select(Lead).where(Lead.company_id == company.id)))
        now = utcnow()
        sales = users["arun@demo.local"]
        for i, lead in enumerate(leads[:24]):
            actor = db.get(User, lead.owner_id)
            kind = i % 6
            if kind == 0:
                record_outcome(db, lead, actor, "not_answered")
            elif kind == 1:
                record_outcome(db, lead, actor, "interested", note="Wants price sheet and layout plan.",
                               followup_at=now - timedelta(hours=rnd.randint(2, 60)), followup_action="Share price sheet")
            elif kind == 2:
                record_outcome(db, lead, actor, "call_back_later", note="Busy, call in the evening.",
                               followup_at=now + timedelta(hours=rnd.randint(1, 30)), followup_action="Call back")
            elif kind == 3:
                record_outcome(db, lead, actor, "site_visit_booked", note="Coming with family on Sunday.",
                               visit_at=now + timedelta(days=rnd.randint(1, 5)), sales_owner_id=sales.id)
            elif kind == 4:
                record_outcome(db, lead, actor, "not_interested", lost_reason="Budget mismatch")
            else:
                record_outcome(db, lead, actor, "not_answered")
                record_outcome(db, lead, actor, "interested",
                               followup_at=now + timedelta(days=rnd.randint(2, 6)), followup_action="Send brochure")
        db.commit()
        print(f"Demo Realty created with {len(leads)} leads and {len(USERS)} users.")


if __name__ == "__main__":
    main()
