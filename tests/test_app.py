import io
import os
import re

os.environ["AWS_PROJECT_NO_AUTOAPP"] = "1"

import pytest  # noqa: E402

from app import create_app  # noqa: E402
from models import Task, User, db  # noqa: E402


@pytest.fixture
def client(tmp_path):
    app = create_app({"SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path}/t.db", "SECRET_KEY": "x"})
    with app.test_client() as c:
        c.app = app
        yield c


def csrf(c, url="/login"):
    return re.search(r'name="csrf" value="([^"]+)"', c.get(url).get_data(as_text=True)).group(1)


def login(c, user, pw):
    return c.post("/login", data={"username": user, "password": pw, "csrf": csrf(c)}, follow_redirects=True)


def test_full_flow(client):
    assert b"Invalid" in login(client, "admin", "wrong").data
    assert b"All tasks" in login(client, "admin", "ChangeMe123!").data
    t = csrf(client, "/users")
    client.post("/users", data={"csrf": t, "action": "create", "username": "jane", "full_name": "Jane",
                                "password": "password1", "role": "pic"})
    client.post("/lookups", data={"csrf": t, "destination": "SINGAPORE", "region": "APAC",
                                  "country_abbreviation": "SG", "country": "Singapore"})
    csv_data = "HAWB,Project ID,Destination country,Last ATH,Last RIW\nH1,P1,Singapore,01/11/2026,05/11/2026\n"
    r = client.post("/import", data={"csrf": t, "file": (io.BytesIO(csv_data.encode()), "t.csv")},
                    content_type="multipart/form-data", follow_redirects=True)
    assert b"1 created" in r.data
    with client.app.app_context():
        task = Task.query.one()
        jane = User.query.filter_by(username="jane").one()
        assert task.data["country_code"] == "SG" and task.data["region"] == "APAC"
        assert not task.data.get("bwc_date") and task.data["bwc"] == ""
        tid, jid = task.id, jane.id
    client.post("/allocate", data={"csrf": t, "task_ids": [tid], "pic_id": jid, "wl_date": "03/12/2026"})
    with client.app.app_context():
        task = db.session.get(Task, tid)
        assert task.status == "Open" and task.data["week"] == "49" and task.data["pic"] == "Jane"
    # Billing Window Close Date comes from a separate file, matched on HAWB
    bwc_csv = "HAWB,Billing Window Close Date\nH1,31/12/2099\n"
    r = client.post("/import", data={"csrf": t, "match_on": "hawb",
                                     "file": (io.BytesIO(bwc_csv.encode()), "bwc.csv")},
                    content_type="multipart/form-data", follow_redirects=True)
    assert b"1 updated" in r.data
    with client.app.app_context():
        task = db.session.get(Task, tid)
        assert task.data["bwc_date"] == "2099-12-31" and task.data["bwc"] == "2099-12-31"
        assert task.data["hawb"] == "H1" and task.data["project_id"] == "P1"
    client.get("/logout")

    login(client, "jane", "password1")
    assert b"H1" in client.get("/").data
    t = csrf(client, f"/tasks/{tid}")
    client.post(f"/tasks/{tid}", data={"csrf": t, "status": "In Progress", "gbs_inv_date": "10/12/2026",
                                       "amount_billed_to_aws": "1,250.50", "hawb": "HACK",
                                       "coupa_status": "Billed - Approved"})
    with client.app.app_context():
        task = db.session.get(Task, tid)
        assert task.status == "In Progress"
        assert task.data["gbs_inv_date"] == "2026-12-10"
        assert task.data["amount_billed_to_aws"] == "1250.50"
        assert task.data["coupa_status"] == "Billed - Approved"
        assert task.data["hawb"] == "H1"   # PIC cannot edit Tango columns
    r = client.post(f"/tasks/{tid}", data={"csrf": t, "gbs_inv_date": "31/02/2026"}, follow_redirects=True)
    assert b"not a valid date" in r.data
    assert client.get("/allocate").status_code == 403
    x = client.get("/export")
    assert x.status_code == 200 and x.data[:2] == b"PK"


def test_reports_and_roles(tmp_path, monkeypatch):
    monkeypatch.setenv("AWS_PROJECT_NO_AUTOAPP", "1")
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path/'r.db'}")
    from app import create_app
    from models import User, db
    app = create_app()
    app.config.update(TESTING=True)
    with app.app_context():
        for name, role in (("tl", "team_lead"), ("sp", "specialist")):
            u = User(username=name, full_name=name.upper(), role=role); u.set_password("password1"); db.session.add(u)
        db.session.commit()

    def login(name):
        c = app.test_client()
        c.post("/login", data={"username": name, "password": "password1"})
        return c

    tl, sp = login("tl"), login("sp")
    assert tl.get("/allocate").status_code == 200
    assert tl.get("/users").status_code == 403
    assert sp.get("/allocate").status_code == 403
    for c in (tl, sp):
        r = c.get("/reports?run=1&bwc=Open&wl_from=01/01/2020")
        assert r.status_code == 200 and b"Download CSV" in r.data
    r = sp.get("/export?format=csv")
    assert r.status_code == 200 and r.mimetype == "text/csv"
    assert tl.get("/export").mimetype.endswith("spreadsheetml.sheet")
