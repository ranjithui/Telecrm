"""Phase 2: the telecaller app's phone approval, call upload, outcomes and queue."""

from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from app.main import app
from tests.conftest import PW


def ago(minutes=0):
    return (datetime.now(timezone.utc) - timedelta(minutes=minutes)).isoformat()


def phone_login(login: str, install_id: str = "install-priya-1") -> TestClient:
    c = TestClient(app)
    r = c.post("/api/app/login", json={"login": login, "password": PW, "install_id": install_id,
                                       "model": "Test Phone", "android": "14", "app_version": "0.2.0"})
    assert r.status_code == 200, r.text
    c.headers["Authorization"] = "Bearer " + r.json()["token"]
    c.device_status = r.json()["device_status"]
    return c


def approve_all(admin: TestClient):
    for d in admin.get("/api/devices").json():
        if d["status"] == "pending":
            assert admin.patch(f"/api/devices/{d['id']}", json={"status": "approved"}).status_code == 200


def make_lead(manager: TestClient, world, phone="9876500001", name="Ravi", owner="priya") -> str:
    r = manager.post("/api/leads", json={"name": name, "phone": phone, "owner_id": str(world[owner])})
    assert r.status_code in (200, 201), r.text
    return r.json()["id"]


def test_phone_needs_approval_and_removal_blocks_it(world, as_user):
    phone = phone_login("priya@test.in")
    assert phone.device_status == "pending"
    me = phone.get("/api/app/me").json()
    assert me["device"]["status"] == "pending" and "outcomes" not in me
    assert phone.get("/api/app/queue").status_code == 403
    # A pending phone cannot reach the normal CRM routes either.
    assert phone.get("/api/leads").status_code == 403

    admin = as_user("admin@test.in")
    approve_all(admin)
    assert phone.get("/api/app/queue").status_code == 200
    assert phone.get("/api/leads").status_code == 200

    device_id = admin.get("/api/devices").json()[0]["id"]
    admin.patch(f"/api/devices/{device_id}", json={"status": "revoked"})
    assert phone.get("/api/app/queue").status_code == 401
    assert phone.get("/api/leads").status_code == 401
    # Signing in again on the removed phone is refused.
    r = TestClient(app).post("/api/app/login", json={"login": "priya@test.in", "password": PW,
                                                     "install_id": "install-priya-1"})
    assert r.status_code == 403


def test_only_admins_approve_and_managers_can_view(world, as_user):
    phone_login("priya@test.in")
    manager = as_user("manager@test.in")
    devices = manager.get("/api/devices").json()
    assert len(devices) == 1 and devices[0]["user"] == "Priya"
    assert manager.patch(f"/api/devices/{devices[0]['id']}", json={"status": "approved"}).status_code == 403
    assert as_user("priya@test.in").get("/api/devices").status_code == 403


def test_sales_admin_cannot_use_app(world):
    r = TestClient(app).post("/api/app/login", json={"login": "admin@test.in", "password": PW,
                                                     "install_id": "install-admin-1"})
    assert r.status_code == 403


def test_calls_only_for_lead_numbers_and_never_twice(world, as_user):
    manager = as_user("manager@test.in")
    lead_id = make_lead(manager, world)
    phone = phone_login("priya@test.in")
    approve_all(as_user("admin@test.in"))

    nums = phone.get("/api/app/numbers").json()["numbers"]
    mine = next(n for n in nums if n["phone"] == "+919876500001")
    # The phone gets the name and when the lead became this person's, to skip earlier calls.
    assert mine["lead_id"] == lead_id and mine["name"] and mine["since"].endswith("Z")

    calls = [
        {"client_call_id": "11", "phone": "09876500001", "direction": "out", "started_at": ago(30),
         "duration_s": 95, "placed_from_app": True, "on_work_sim": True, "sim_label": "SIM 1 · Jio"},
        {"client_call_id": "12", "phone": "+91 99999 00000", "direction": "out", "started_at": ago(20),
         "duration_s": 40},  # a personal call: must not be stored
        {"client_call_id": "13", "phone": "9876500001", "direction": "out", "started_at": ago(10), "duration_s": 0},
    ]
    r = phone.post("/api/app/calls", json={"calls": calls}).json()
    assert [x["client_call_id"] for x in r["saved"]] == ["11", "13"]
    assert [x["client_call_id"] for x in r["not_lead"]] == ["12"]
    # Sending the same calls again after a dropped network saves nothing new.
    r2 = phone.post("/api/app/calls", json={"calls": calls}).json()
    assert len(r2["saved"]) == 0 and len(r2["duplicate"]) == 2

    listing = manager.get("/api/calls").json()
    assert listing["total"] == 2 and listing["dials"] == 2 and listing["connected"] == 1
    assert listing["talk_s"] == 95
    assert all(c["phone"] != "+919999900000" for c in listing["items"])

    events = manager.get(f"/api/leads/{lead_id}").json()["events"]
    assert sum(1 for e in events if e["kind"] == "call") == 2

    today = phone.get("/api/app/today").json()
    assert today["dials"] == 2 and today["connected"] == 1


def test_calls_to_someone_elses_lead_are_not_stored(world, as_user):
    manager = as_user("manager@test.in")
    make_lead(manager, world, phone="9876500002", owner="divya")
    phone = phone_login("priya@test.in")
    approve_all(as_user("admin@test.in"))
    r = phone.post("/api/app/calls", json={"calls": [
        {"client_call_id": "21", "phone": "9876500002", "direction": "out", "started_at": ago(5), "duration_s": 10}]})
    assert len(r.json()["not_lead"]) == 1


def test_missed_call_raises_callback_at_top_of_queue_and_call_back_closes_it(world, as_user):
    manager = as_user("manager@test.in")
    make_lead(manager, world, phone="9876500003", name="New Lead")
    missed_lead = make_lead(manager, world, phone="9876500004", name="Missed Caller")
    phone = phone_login("priya@test.in")
    approve_all(as_user("admin@test.in"))

    phone.post("/api/app/calls", json={"calls": [
        {"client_call_id": "31", "phone": "9876500004", "direction": "missed", "started_at": ago(3),
         "duration_s": 0}]})
    q = phone.get("/api/app/queue").json()["items"]
    assert q[0]["name"] == "Missed Caller" and q[0]["reason"] == "callback"
    assert q[0]["dial"] == "+919876500004"
    assert q[1]["reason"] == "new"

    # A second missed call does not stack up another task.
    phone.post("/api/app/calls", json={"calls": [
        {"client_call_id": "32", "phone": "9876500004", "direction": "missed", "started_at": ago(2),
         "duration_s": 0}]})
    fus = manager.get(f"/api/leads/{missed_lead}").json()["followups"]
    assert len([f for f in fus if f["action"] == "Call back now"]) == 1

    phone.post("/api/app/calls", json={"calls": [
        {"client_call_id": "33", "phone": "9876500004", "direction": "out", "started_at": ago(1),
         "duration_s": 30}]})
    q = phone.get("/api/app/queue").json()["items"]
    assert all(i["reason"] != "callback" for i in q)


def test_outcome_from_phone_is_saved_once_and_linked_to_call(world, as_user):
    manager = as_user("manager@test.in")
    lead_id = make_lead(manager, world)
    phone = phone_login("priya@test.in")
    approve_all(as_user("admin@test.in"))
    phone.post("/api/app/calls", json={"calls": [
        {"client_call_id": "41", "phone": "9876500001", "direction": "out", "started_at": ago(5),
         "duration_s": 0}]})
    body = {"client_id": "outcome-0001", "lead_id": lead_id, "call_client_id": "41", "outcome": "not_answered",
            "budget": "40-50 lakh"}
    assert phone.post("/api/app/outcomes", json=body).json() == {"ok": True, "duplicate": False}
    assert phone.post("/api/app/outcomes", json=body).json()["duplicate"] is True

    lead = manager.get(f"/api/leads/{lead_id}").json()
    assert lead["attempt_count"] == 1 and lead["stage"] == "attempting" and lead["budget"] == "40-50 lakh"
    assert manager.get("/api/calls").json()["items"][0]["outcome"] == "not_answered"


def test_health_check_shows_problems_to_admin(world, as_user):
    phone = phone_login("priya@test.in")
    admin = as_user("admin@test.in")
    approve_all(admin)
    d = admin.get("/api/devices").json()[0]
    assert d["health_problem"] == "No health check received yet"
    phone.post("/api/app/health", json={"ok": False, "checks": {"call_log": False, "battery": True},
                                        "app_version": "0.2.1"})
    d = admin.get("/api/devices").json()[0]
    assert d["health_problem"] == "Call history permission is off" and d["app_version"] == "0.2.1"
    phone.post("/api/app/health", json={"ok": True, "checks": {"call_log": True}})
    assert admin.get("/api/devices").json()[0]["health_problem"] is None


def test_phone_given_to_another_person_needs_approval_again(world, as_user):
    phone_login("priya@test.in", install_id="shared-phone-1")
    admin = as_user("admin@test.in")
    approve_all(admin)
    other = phone_login("karthik@test.in", install_id="shared-phone-1")
    assert other.device_status == "pending"
    assert other.get("/api/app/queue").status_code == 403


def test_team_leader_sees_team_calls_only(world, as_user):
    manager = as_user("manager@test.in")
    make_lead(manager, world, phone="9876500005", owner="priya")
    make_lead(manager, world, phone="9876500006", owner="divya")
    p = phone_login("priya@test.in", "install-p-0001")
    d = phone_login("divya@test.in", "install-d-0001")
    approve_all(as_user("admin@test.in"))
    p.post("/api/app/calls", json={"calls": [{"client_call_id": "1", "phone": "9876500005", "direction": "out",
                                              "started_at": ago(5), "duration_s": 5}]})
    d.post("/api/app/calls", json={"calls": [{"client_call_id": "1", "phone": "9876500006", "direction": "out",
                                              "started_at": ago(5), "duration_s": 5}]})
    tl = as_user("tl@test.in").get("/api/calls").json()
    assert [i["user"] for i in tl["items"]] == ["Priya"]
    assert manager.get("/api/calls").json()["total"] == 2
    assert as_user("divya@test.in").get("/api/calls").json()["total"] == 1
