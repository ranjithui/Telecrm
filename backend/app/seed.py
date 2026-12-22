"""Create a company with default stages and outcomes, plus its first admin.

    uv run python -m app.seed --company "My Realty" --name "Owner Name" --login owner@example.com

The password is asked for on screen and never stored in plain text.
"""

import argparse
import getpass
import sys

from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import SessionLocal
from .models import ADMIN, MANAGER, Company, Outcome, Stage, User
from .security import hash_password

DEFAULT_STAGES = [
    # key, name, kind, probability, sales_only
    ("new", "New", "open", 0, False),
    ("attempting", "Attempting", "open", 0, False),
    ("connected", "Connected", "open", 5, False),
    ("qualified", "Qualified", "open", 20, False),
    ("visit_scheduled", "Site visit scheduled", "open", 35, False),
    ("visit_done", "Site visit done", "open", 50, True),
    ("negotiation", "Negotiation", "open", 70, True),
    ("booked", "Booked", "won", 100, True),
    ("lost", "Lost", "lost", 0, False),
    ("nurture", "Nurture", "nurture", 0, False),
    ("invalid", "Invalid", "invalid", 0, False),
]

DEFAULT_OUTCOMES = [
    # key, name, needs_followup
    ("interested", "Interested", True),
    ("call_back_later", "Call back later", True),
    ("site_visit_booked", "Site visit booked", False),
    ("not_answered", "Not answered", False),
    ("not_interested", "Not interested", False),
    ("wrong_number", "Wrong number", False),
]

DEFAULT_SETTINGS = {
    "lost_reasons": [
        "Budget too high",
        "Location",
        "Bought elsewhere",
        "Delayed decision",
        "Loan not approved",
        "Not interested",
        "Other",
    ],
    "mask_phones_for_telecallers": False,
}


def create_company(db: Session, name: str) -> Company:
    company = Company(name=name, settings=dict(DEFAULT_SETTINGS))
    db.add(company)
    db.flush()
    for i, (key, sname, kind, prob, sales_only) in enumerate(DEFAULT_STAGES):
        db.add(Stage(company_id=company.id, key=key, name=sname, position=i, kind=kind,
                     probability=prob, sales_only=sales_only))
    for i, (key, oname, needs) in enumerate(DEFAULT_OUTCOMES):
        db.add(Outcome(company_id=company.id, key=key, name=oname, position=i, needs_followup=needs))
    db.flush()
    return company


def create_user(db: Session, company: Company, name: str, login: str, password: str,
                roles: list[str], **kw) -> User:
    user = User(company_id=company.id, name=name, login=login.strip().lower(),
                password_hash=hash_password(password), roles=roles, **kw)
    db.add(user)
    db.flush()
    return user


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--company", required=True)
    p.add_argument("--name", required=True, help="Admin's full name")
    p.add_argument("--login", required=True, help="Admin's email or mobile number")
    a = p.parse_args()

    with SessionLocal() as db:
        if db.scalar(select(User).where(User.login == a.login.strip().lower())):
            sys.exit("A user with that login already exists.")
        pw = getpass.getpass("New password for the admin (8+ characters): ")
        if len(pw) < 8 or pw != getpass.getpass("Type it again: "):
            sys.exit("Passwords must match and be at least 8 characters.")
        company = create_company(db, a.company)
        create_user(db, company, a.name, a.login, pw, [ADMIN, MANAGER])
        db.commit()
        print(f"Created company '{company.name}' and admin '{a.login}'. Sign in to the web CRM to add your team.")


if __name__ == "__main__":
    main()
