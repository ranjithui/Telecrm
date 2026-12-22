import io

from openpyxl import Workbook

CSV = """Full Name,Mobile,Email ID,City,Budget Range,Campaign,Remarks,Project
Ravi Kumar,9876543210,ravi@x.in,Coimbatore,25-30L,GV_Dec,Wants corner plot,Green Valley Plots
Meena S,+91 97000 00001,,Chennai,40L,GV_Dec,,
Dup Ravi,09876543210,,,,,,
Bad Number,12345,,,,,,
Uma P,9000000003,,,,,,Unknown Towers
Hari S,9000000004,,,,,,
Old Lead,9111111111,,,,,,
Open Lead,9222222222,,,,,,
"""


def upload(c, content: bytes, name="leads.csv"):
    r = c.post("/api/imports", files={"file": (name, content, "text/csv")})
    assert r.status_code == 201, r.text
    return r.json()


def test_import_flow(world, as_user):
    mgr = as_user("manager@test.in")
    # One closed lead (returns to its earlier telecaller) and one open lead (just updated).
    old = mgr.post("/api/leads", json={"name": "Old", "phone": "9111111111", "owner_id": str(world["divya"])}).json()
    mgr.post(f"/api/leads/{old['id']}/stage", json={"stage": "lost", "lost_reason": "Location"})
    mgr.post("/api/leads", json={"name": "Open", "phone": "9222222222", "owner_id": str(world["karthik"])})

    p = upload(mgr, CSV.encode())
    m = p["mapping"]
    assert p["row_count"] == 8
    assert p["headers"][m["name"]] == "Full Name"
    assert p["headers"][m["phone"]] == "Mobile"
    assert p["headers"][m["email"]] == "Email ID"
    assert p["headers"][m["budget"]] == "Budget Range"
    assert p["headers"][m["project"]] == "Project"

    opts = {"mapping": m, "project_id": str(world["lv"]), "source": "Facebook ads", "assign_mode": "round_robin",
            "user_ids": [str(world["priya"]), str(world["karthik"])]}
    chk = mgr.post(f"/api/imports/{p['id']}/check", json=opts).json()
    assert chk["ready"] == 4            # Ravi, Meena, Uma, Hari
    assert chk["duplicates_in_file"] == 1
    assert chk["invalid"] == 1 and chk["invalid_rows"][0]["row"] == 5
    assert chk["existing_updated"] == 1
    assert chk["returning"] == 1
    assert chk["unknown_projects"] == ["Unknown Towers"]

    res = mgr.post(f"/api/imports/{p['id']}/commit", json=opts).json()
    assert res["created"] == 4
    assert res["assigned"] == {"Karthik": 2, "Priya": 2, "Divya": 1}
    # Second commit of the same file is refused.
    assert mgr.post(f"/api/imports/{p['id']}/commit", json=opts).status_code == 409

    leads = {l["name"]: l for l in mgr.get("/api/leads", params={"page_size": 200}).json()["items"]}
    assert leads["Ravi Kumar"]["project"] == "Green Valley Plots"   # from the file
    assert leads["Meena S"]["project"] == "Lake View Villas"        # default
    assert leads["Meena S"]["source"] == "Facebook ads"
    assert leads["Old"]["stage"] == "new" and leads["Old"]["owner"] == "Divya"
    detail = mgr.get(f"/api/leads/{leads['Open']['id']}").json()
    assert any(e["kind"] == "reenquiry" for e in detail["events"])


def test_round_robin_continues_between_imports(world, as_user):
    mgr = as_user("manager@test.in")
    opts = lambda p: {"mapping": p["mapping"], "assign_mode": "round_robin", "user_ids": []}  # noqa: E731
    p1 = upload(mgr, b"Name,Phone\nA,9000000101\n")
    r1 = mgr.post(f"/api/imports/{p1['id']}/commit", json=opts(p1)).json()
    p2 = upload(mgr, b"Name,Phone\nB,9000000102\n")
    r2 = mgr.post(f"/api/imports/{p2['id']}/commit", json=opts(p2)).json()
    assert list(r1["assigned"]) != list(r2["assigned"])


def test_import_xlsx_and_permissions(world, as_user):
    wb = Workbook()
    ws = wb.active
    ws.append(["Customer Name", "Phone Number"])
    ws.append(["Excel Lead", 9876500001])
    buf = io.BytesIO()
    wb.save(buf)
    mgr = as_user("manager@test.in")
    p = upload(mgr, buf.getvalue(), "leads.xlsx")
    res = mgr.post(f"/api/imports/{p['id']}/commit", json={
        "mapping": p["mapping"], "assign_mode": "one_person", "user_ids": [str(world["priya"])]}).json()
    assert res["created"] == 1 and res["assigned"] == {"Priya": 1}
    # Only managers can import.
    r = as_user("priya@test.in").post("/api/imports", files={"file": ("a.csv", b"Name,Phone\n", "text/csv")})
    assert r.status_code == 403


def test_bad_files(world, as_user):
    mgr = as_user("manager@test.in")
    assert mgr.post("/api/imports", files={"file": ("a.pdf", b"x", "application/pdf")}).status_code == 400
    assert mgr.post("/api/imports", files={"file": ("a.csv", b"", "text/csv")}).status_code == 400
    assert mgr.post("/api/imports", files={"file": ("a.csv", b"Name,Phone\n", "text/csv")}).status_code == 400
