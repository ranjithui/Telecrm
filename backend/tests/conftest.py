import os
import tempfile

_tmp = tempfile.mkdtemp()
os.environ["DATABASE_URL"] = f"sqlite:///{_tmp}/test.db".replace("\\", "/")
os.environ["RULES_DISABLED"] = "1"
os.environ["JWT_SECRET"] = "test-secret-that-is-long-enough-1234567890"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import models  # noqa: E402,F401
from app.db import Base, SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models import ADMIN, MANAGER, SALES, TEAM_LEADER, TELECALLER, Project  # noqa: E402
from app.seed import create_company, create_user  # noqa: E402

PW = "test-password-1"


@pytest.fixture()
def world():
    """A fresh database with one company and a small team."""
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with SessionLocal() as db:
        c = create_company(db, "Test Realty")
        other = create_company(db, "Other Co")
        admin = create_user(db, c, "Asha Admin", "admin@test.in", PW, [ADMIN])
        manager = create_user(db, c, "Ramesh Manager", "manager@test.in", PW, [MANAGER])
        lead_tl = create_user(db, c, "Tara Leader", "tl@test.in", PW, [TEAM_LEADER])
        priya = create_user(db, c, "Priya", "priya@test.in", PW, [TELECALLER], team_leader_id=lead_tl.id)
        karthik = create_user(db, c, "Karthik", "karthik@test.in", PW, [TELECALLER], team_leader_id=lead_tl.id)
        divya = create_user(db, c, "Divya", "divya@test.in", PW, [TELECALLER])
        arun = create_user(db, c, "Arun", "arun@test.in", PW, [SALES])
        outsider = create_user(db, other, "Other Manager", "other@test.in", PW, [MANAGER])
        gv = Project(company_id=c.id, name="Green Valley Plots")
        lv = Project(company_id=c.id, name="Lake View Villas")
        db.add_all([gv, lv])
        db.commit()
        ids = {k: v.id for k, v in dict(admin=admin, manager=manager, tl=lead_tl, priya=priya, karthik=karthik,
                                        divya=divya, arun=arun, outsider=outsider, gv=gv, lv=lv).items()}
    return ids


def client_for(login: str) -> TestClient:
    c = TestClient(app)
    r = c.post("/api/auth/login", json={"login": login, "password": PW})
    assert r.status_code == 200, r.text
    return c


@pytest.fixture()
def as_user(world):
    return client_for
