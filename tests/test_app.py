from datetime import date
import html
import io
import pickle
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

def src_post(c, url, **kw):
    """Post source reports; when the Match columns step asks about missing columns, accept its
    pre-filled picks (what a user clicking "Save column names and preview" does)."""
    r = c.post(url, **kw)
    page = r.get_data(as_text=True)
    c.match_page = page if "<h1>Match columns</h1>" in page else ""
    if not c.match_page:
        return r
    form = {"csrf": re.search(r'name="csrf" value="([^"]+)"', page).group(1),
            "token": re.search(r'name="token" value="([0-9a-f]+)"', page).group(1), "action": "apply"}
    for name, body in re.findall(r'<select name="((?:row|col)_[a-z_]+)"[^>]*>(.*?)</select>', page, re.S):
        sel = re.search(r'<option value="([^"]*)" selected', body) or re.search(r'<option value="([^"]*)"', body)
        form[name] = sel.group(1) if sel else ""
    return c.post("/import/sources/match", data=form, follow_redirects=kw.get("follow_redirects", False))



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
    assert b"H1" in client.get("/tasks").data
    t = csrf(client, f"/tasks/{tid}")
    r = client.post(f"/tasks/{tid}", data={"csrf": t, "document_date": "31/02/2026"}, follow_redirects=True)
    assert b"not a valid date" in r.data
    client.post(f"/tasks/{tid}", data={"csrf": t, "status": "In Progress", "gbs_invoice_number": "SG9",
                                       "gbs_inv_date": "01/01/2020", "amount_billed_to_aws": "1,250.50", "hawb": "HACK",
                                       "coupa_status": "Billed - Approved", "stt": "OTHER"})
    with client.app.app_context():
        task = db.session.get(Task, tid)
        assert task.status == "In Progress"
        assert task.data["gbs_inv_date"] == date.today().isoformat()   # automatic once the invoice number is entered
        assert task.data["billing_status"] == "Billed"
        assert task.data["fup"] == "H1"                                 # FUP = HAWB
        assert task.data["amount_billed_to_aws"] == "1250.50"
        assert task.data.get("coupa_status", "") == ""                 # from the Coupa report, not the PIC
        assert task.data["hawb"] == "H1" and task.data.get("stt", "") != "OTHER"   # PIC cannot edit Tango columns / STT
    client.get("/logout")
    login(client, "admin", "ChangeMe123!")
    t = csrf(client, f"/tasks/{tid}")
    client.post(f"/tasks/{tid}", data={"csrf": t, "coupa_status": "Billed - Approved"})
    client.get("/logout")
    login(client, "jane", "password1")
    t = csrf(client, f"/tasks/{tid}")
    # Billed - Approved: the PIC can no longer change anything
    r = client.post(f"/tasks/{tid}", data={"csrf": t, "document_date": "11/12/2026", "status": "Completed"}, follow_redirects=True)
    assert b"locked because Coupa Status is Billed - Approved" in r.data
    assert b'name="document_date"' not in r.data
    with client.app.app_context():
        task = db.session.get(Task, tid)
        assert not task.data.get("document_date") and task.status == "In Progress"
    assert client.get("/allocate").status_code == 403
    x = client.get("/export")
    assert x.status_code == 200 and x.data[:2] == b"PK"
    client.get("/logout")
    login(client, "admin", "ChangeMe123!")
    t = csrf(client, f"/tasks/{tid}")
    client.post(f"/tasks/{tid}", data={"csrf": t, "document_date": "11/12/2026", "coupa_status": "Billed - Disputed"})
    with client.app.app_context():
        assert db.session.get(Task, tid).data["document_date"] == "2026-12-11"  # admin can still edit
    t = csrf(client, "/announcements")
    client.post("/announcements", data={"csrf": t, "action": "create", "title": "Cut-off Friday", "tone": "important", "until": "31/12/2099"})
    client.post("/announcements", data={"csrf": t, "action": "create", "title": "Old news", "until": "01/01/2020"})
    home = client.get("/").data
    assert b"Cut-off Friday" in home and b"Old news" not in home
    client.get("/logout")
    login(client, "jane", "password1")
    assert client.get("/announcements").status_code == 403
    assert b"Cut-off Friday" in client.get("/").data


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
    assert sp.get("/allocate").status_code == 200  # specialists allocate to associates
    assert sp.get("/import").status_code == 403
    for c in (tl, sp):
        r = c.get("/reports?run=1&bwc=Open&wl_from=01/01/2020")
        assert r.status_code == 200 and b"Download CSV" in r.data
    r = sp.get("/export?format=csv")
    assert r.status_code == 200 and r.mimetype == "text/csv"
    assert tl.get("/export").mimetype.endswith("spreadsheetml.sheet")


def test_specialist_allocates_to_associates(tmp_path, monkeypatch):
    monkeypatch.setenv("AWS_PROJECT_NO_AUTOAPP", "1")
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path/'s.db'}")
    from app import create_app
    from models import Task, User, db
    app = create_app()
    app.config.update(TESTING=True)
    with app.app_context():
        ids = {}
        for name, role in (("sp", "specialist"), ("as1", "associate"), ("sp2", "specialist")):
            u = User(username=name, full_name=name.upper(), role=role); u.set_password("password1"); db.session.add(u)
            db.session.flush(); ids[name] = u.id
        t_free = Task(data={"stt": "S1"}, status="Unassigned")
        t_sp2 = Task(data={"stt": "S2"}, status="Open", pic_id=ids["sp2"])
        db.session.add_all([t_free, t_sp2]); db.session.commit()
        free_id, sp2_id = t_free.id, t_sp2.id

    c = app.test_client()
    c.post("/login", data={"username": "sp", "password": "password1"})
    page = c.get("/allocate").data
    assert b"S1" in page and b"S2" not in page and b"AS1" in page and b"SP2</option>" not in page
    csrf = c.get("/allocate").data.split(b'name="csrf" value="')[1].split(b'"')[0].decode()
    assert c.post("/allocate", data={"csrf": csrf, "task_ids": [free_id], "pic_id": ids["sp2"]}).status_code == 403
    assert c.post("/allocate", data={"csrf": csrf, "task_ids": [sp2_id], "pic_id": ids["as1"]}).status_code == 403
    assert c.post("/allocate", data={"csrf": csrf, "task_ids": [free_id], "pic_id": ids["as1"]}).status_code == 302
    with app.app_context():
        assert db.session.get(Task, free_id).pic_id == ids["as1"]
    home = c.get("/")
    assert home.status_code == 200 and b"Find tasks" in home.data
    assert b"S1" not in c.get("/tasks?f_stt=S1").data.split(b"<tbody")[1]  # not their own task


def test_export_tracker_layout(tmp_path, monkeypatch):
    monkeypatch.setenv("AWS_PROJECT_NO_AUTOAPP", "1")
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path/'x.db'}")
    import io
    from openpyxl import load_workbook
    from app import create_app
    from fields import FIELDS, SHEET_FIELDS, sheet_header
    from app import remove_duplicate_stts as app_remove_dups
    from models import Task, db
    app = create_app()
    app.config.update(TESTING=True)
    with app.app_context():
        db.session.add_all([
            Task(data={"stt": "70297011544473", "gbs_invoice_number": "SG1", "priority": "High Priority",
                       "last_ath": "NA", "wl_date": "2026-07-30", "aws_payment_month": "202611"}),
            Task(data={"stt": " 70297011544473 ", "gbs_invoice_number": "SG2"}),  # same STT, entered later
            Task(data={"stt": "123", "gbs_invoice_number": "SG3"}),
        ])
        db.session.commit()
        assert app_remove_dups() == 1                                    # later duplicate removed, first kept
        db.session.commit()
        assert [t.data["gbs_invoice_number"] for t in Task.query.order_by(Task.id)] == ["SG1", "SG3"]
    c = app.test_client()
    c.post("/login", data={"username": "admin", "password": "ChangeMe123!"})
    ws = load_workbook(io.BytesIO(c.get("/export").data)).active
    assert ws["A1"].value is None                                   # blank first row, headers in row 2
    assert [x.value for x in ws[2]] == [sheet_header(f) for f in SHEET_FIELDS]   # no Duplicate check / date Inserted
    assert ws["A2"].fill.fgColor.rgb.endswith("CAEDFB") and ws["F2"].fill.fgColor.rgb.endswith("0070C0")
    assert ws["Y3"].value == 70297011544473 and ws["Y3"].number_format == "0"
    assert ws["AL3"].value == "NA" and ws["B3"].fill.fgColor.rgb.endswith("C62828")   # SLA colour
    assert ws.max_column == len(SHEET_FIELDS) and ws.max_row == 4
    assert {str(k.sqref) for k in ws.conditional_formatting._cf_rules} == {"R2:R4", "Y2:Z4"}
    # the exported file imports back cleanly (headers are recognised)
    t = c.get("/import").data.split(b'name="csrf" value="')[1].split(b'"')[0].decode()
    out = io.BytesIO(c.get("/export").data)
    r = c.post("/import", data={"csrf": t, "match_on": "gbs_invoice_number", "file": (out, "back.xlsx")}, follow_redirects=True)
    assert b"0 created, 2 updated" in r.data
    # importing rows whose STT already exists (or repeats in the file) leaves them out
    import csv as _csv
    buf = io.StringIO()
    wr = _csv.writer(buf)
    wr.writerow(["STT", "HAWB"])
    wr.writerows([["70297011544473", "DUP1"], ["555", "NEW1"], ["555", "DUP2"]])
    r = c.post("/import", data={"csrf": t, "match_on": "", "file": (io.BytesIO(buf.getvalue().encode()), "dups.csv")},
               follow_redirects=True)
    assert b"1 created, 0 updated, 2 duplicate STT row(s) left out" in r.data
    # a new task cannot reuse an STT either
    r = c.post("/tasks/new", data={"csrf": t, "stt": "555"}, follow_redirects=True)
    assert b"is already used by task" in r.data
    with app.app_context():
        assert Task.query.count() == 3


def test_simultaneous_edits_merge_and_conflict(client, tmp_path):
    app = client.app
    client = app.test_client()  # two separate browser sessions (no shared request context)
    client.app = app
    login(client, "admin", "ChangeMe123!")
    t = csrf(client, "/users")
    client.post("/users", data={"csrf": t, "action": "create", "username": "sara", "full_name": "Sara",
                                "password": "password1", "role": "team_lead"})
    client.post("/tasks/new", data={"csrf": t, "hawb": "H9", "stt": "123456"})
    with client.app.app_context():
        tid = Task.query.one().id
        mode = db.session.execute(db.text("PRAGMA journal_mode")).scalar()
    assert mode == "wal"  # readers are not blocked while someone saves

    sara = app.test_client()
    login(sara, "sara", "password1")
    page_admin = client.get(f"/tasks/{tid}").get_data(as_text=True)
    seen_admin = re.search(r'name="seen" value="(\d+)"', page_admin).group(1)
    page_sara = sara.get(f"/tasks/{tid}").get_data(as_text=True)
    seen_sara = re.search(r'name="seen" value="(\d+)"', page_sara).group(1)
    ts = re.search(r'name="csrf" value="([^"]+)"', page_sara).group(1)

    # Sara saves first
    sara.post(f"/tasks/{tid}", data={"csrf": ts, "seen": seen_sara, "hawb": "H9", "gbs_comment": "Sara note",
                                     "country_comments": ""})
    # Admin, with the page opened earlier, changes another field: Sara's change is kept
    r = client.post(f"/tasks/{tid}", data={"csrf": t, "seen": seen_admin, "hawb": "H9", "gbs_comment": "",
                                           "country_comments": "Admin note"}, follow_redirects=True)
    assert b"Sara also updated this task" in r.data
    with client.app.app_context():
        d = db.session.get(Task, tid).data
        assert d["gbs_comment"] == "Sara note" and d["country_comments"] == "Admin note"

    # Both changed the same field: admin is warned and nothing is overwritten
    r = client.post(f"/tasks/{tid}", data={"csrf": t, "seen": seen_admin, "hawb": "H9",
                                           "gbs_comment": "Admin version", "country_comments": "Admin note"})
    assert b"Sara changed this to" in r.data
    with client.app.app_context():
        assert db.session.get(Task, tid).data["gbs_comment"] == "Sara note"
    # The re-shown form carries the new marker, so saving again on purpose replaces it
    seen_new = re.search(r'name="seen" value="(\d+)"', r.get_data(as_text=True)).group(1)
    client.post(f"/tasks/{tid}", data={"csrf": t, "seen": seen_new, "hawb": "H9",
                                       "gbs_comment": "Admin version", "country_comments": "Admin note"})
    with client.app.app_context():
        assert db.session.get(Task, tid).data["gbs_comment"] == "Admin version"


def test_daily_backup(client):
    from app import backup_database
    with client.app.app_context():
        path = backup_database(client.app)
    assert path and os.path.exists(path) and os.sep + "backups" + os.sep in path


def _xlsx(rows, blank_first_row=False):
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    if blank_first_row:
        ws.append([None])
    for r in rows:
        ws.append(r)
    out = io.BytesIO()
    wb.save(out)
    out.seek(0)
    return out


def test_source_reports_import(client):
    """Tango creates tasks, Coupa updates them (matched by HAWB / invoice), Billing CT only fills blanks."""
    from datetime import datetime
    login(client, "admin", "ChangeMe123!")
    t = csrf(client, "/import")
    tango = _xlsx([
        ["STT", "HAWB", "Asset ID - CNU", "Project ID", "Origin country", "Destination country", "Lane ID (CTN)",
         "Mode", "Tango Module", "File Type\n(over / Standard)", "CID"],
        ["7001", "SIN001", "2316", "WWAWS1", "SIN", "CGK", "R-1", "Air", "Export", "Consol House", "SGSIN"],
        ["7002", "SYD002", "1704", "WWAWS1", "SYD", "SYD", "R-2", "Air", "Export", "Standard", "SGSIN"],
        ["7002", "SYD999", "", "", "", "", "", "", "", "", ""],          # repeated STT: left out
        ["", "NOSTT", "", "", "", "", "", "", "", "", ""],                # no STT: left out
    ])
    coupa = _xlsx([
        ["Invoice #", "Inv Month", "Status", "Dispute Reason", "Invoice Date", "Total", "Comments", "Pick Up Date",
         "Bill of Lading"],
        ["SG101", datetime(2026, 10, 15), "Disputed", "Over 90 days billing window", datetime(2026, 11, 6), 3689.37,
         "Inv is out of 90 days billing window", datetime(2026, 7, 29), "SIN001-A-10026602801011011-5"],
        ["SG101-1", "Nov", "Approved", None, datetime(2026, 11, 11), 50, None, None, "SIN001"],  # rebill: listed, not applied
        ["SG202", "Oct", "Approved", None, datetime(2026, 10, 15), 1488.15, None, datetime(2026, 7, 21), "SYD002"],
        ["SG999", "Oct", "Approved", None, datetime(2026, 10, 15), 1, None, None, "UNKNOWN"],     # no task
    ])
    billing_ct = _xlsx([
        ["Country-Doc#", "Country-Ref#", "GBS Comments", "STT", "HAWB/HBL", "PUP", "ATH",
         "Billing Windonw Close Date Forumla", "Document Number", "Posting Month Drop down", "Amount Billed to AWS"],
        [1500700123, "AU-1", "from CT", "7001", "SIN001", "SG", "SBI DATE", datetime(2026, 11, 23, 20, 37), 1500169370.0, 9, 999],
        ["", "", "", "8888", "OTHER", "", "", None, None, None, None],                          # not in the tool
    ], blank_first_row=True)
    r = src_post(client, "/import/sources", data={"csrf": t, "tango": (tango, "tango.xlsx"), "coupa": (coupa, "coupa.xlsx"),
                                             "billing_ct": (billing_ct, "ct.xlsx")}, content_type="multipart/form-data")
    page = r.get_data(as_text=True)
    assert "Import preview" in page and "Consol House" in page
    assert "already has invoice SG101" in page and "UNKNOWN" in page and "SBI DATE" in page
    with client.app.app_context():
        assert Task.query.count() == 0  # preview saves nothing
    token = re.search(r'name="token" value="([0-9a-f]+)"', page).group(1)
    r = client.post("/import/sources/apply", data={"csrf": t, "token": token}, follow_redirects=True)
    assert b"Tango landing page: 2 new task(s)" in r.data
    with client.app.app_context():
        a = Task.query.filter(Task.data["stt"].as_string() == "7001").one().data
        b = Task.query.filter(Task.data["stt"].as_string() == "7002").one().data
        assert Task.query.count() == 2
        assert a["file_type"] == "Consol House" and a["hawb"] == "SIN001"
        # Coupa
        assert a["gbs_invoice_number"] == "SG101" and a["coupa_status"] == "Billed - Disputed"
        assert a["billing_rejection_reason"] == "Over 90 days billing window" and a["gbs_inv_date"] == "2026-11-06"
        assert a["amount_billed_to_aws"] == "3689.37" and a["pup"] == "2026-07-29"
        assert a["coupa_comments"] == "Inv is out of 90 days billing window"  # Coupa Comments column
        assert a["gbs_comment"] == "from CT"                                  # GBS Comment is not Coupa's: CT filled it
        assert not a.get("aws_payment_month")          # AWS Payment Month comes from Payee Central, not Coupa
        assert a["supplier_voucher"] == "1500700123"                          # Billing CT (SBI) Country-Doc#
        assert b["gbs_invoice_number"] == "SG202" and b["coupa_status"] == "Billed - Approved"
        # Billing CT fills blanks only; placeholders and the shifted PUP column are ignored
        assert a["country_ref"] == "AU-1" and a["bwc_date"] == "2026-11-23" and a["document_number"] == "1500169370"
        assert a["posting_month"] == "9" and a["amount_billed_to_aws"] == "3689.37" and not a.get("last_ath")

    # Later: a new Coupa report on its own updates the status (matched by invoice number now)
    coupa2 = _xlsx([["Invoice #", "Status", "Bill of Lading"], ["SG101", "Approved", "whatever"]])
    page = src_post(client, "/import/sources", data={"csrf": t, "coupa": (coupa2, "c2.xlsx")},
                       content_type="multipart/form-data").get_data(as_text=True)
    assert "Billed - Disputed" in page and "Billed - Approved" in page   # shown as Now / After import
    token = re.search(r'name="token" value="([0-9a-f]+)"', page).group(1)
    client.post("/import/sources/apply", data={"csrf": t, "token": token})
    with client.app.app_context():
        assert Task.query.filter(Task.data["stt"].as_string() == "7001").one().data["coupa_status"] == "Billed - Approved"

    # A Coupa report put in the Tango box is recognised and read as the Coupa report
    coupa3 = _xlsx([["Invoice #", "Status", "Bill of Lading"], ["SG202", "Disputed", "SYD002"]])
    page = src_post(client, "/import/sources", data={"csrf": t, "tango": (coupa3, "coupa.xlsx")},
                       content_type="multipart/form-data").get_data(as_text=True)
    assert "looks like the Coupa report" in client.match_page + page and "Billed - Disputed" in page
    token = re.search(r'name="token" value="([0-9a-f]+)"', page).group(1)
    client.post("/import/sources/apply", data={"csrf": t, "token": token})
    with client.app.app_context():
        assert Task.query.filter(Task.data["stt"].as_string() == "7002").one().data["coupa_status"] == "Billed - Disputed"

    # A file that is none of the reports: clear message, nothing saved
    r = src_post(client, "/import/sources", data={"csrf": t, "coupa": (_xlsx([["Name", "Total"], ["1", "2"]]), "x.xlsx")},
                    content_type="multipart/form-data", follow_redirects=True)
    assert b"right file for this box" in r.data and b"Match columns" in r.data      # asked, not imported


def test_source_headers_ignore_spaces_case_and_extra_sheets(client):
    """PROD Coupa export: 'Invoice#' without a space, a summary sheet first and title rows above the header."""
    from openpyxl import Workbook
    login(client, "admin", "ChangeMe123!")
    t = csrf(client, "/import")
    client.post("/tasks/new", data={"csrf": t, "hawb": "SIN777", "stt": "9001"})
    wb = Workbook()
    wb.active.title = "Summary"
    wb.active.append(["Total invoices", 2])
    ws = wb.create_sheet("Invoice Data")
    ws.append(["Coupa - Invoice Data PROD"])
    ws.append([])
    ws.append(["INVOICE#", "Inv  Month", "STATUS", "Bill of  Lading", "Comments"])
    ws.append(["SG555", "Oct", "approved", "SIN777-A-1", "ok"])
    ws.append(["SG556", "Oct", "Approved", "OTHER1", ""])
    out = io.BytesIO()
    wb.save(out)
    out.seek(0)
    page = src_post(client, "/import/sources", data={"csrf": t, "coupa": (out, "Coupa - Invoice Data PROD 12-14-26.xlsx")},
                       content_type="multipart/form-data").get_data(as_text=True)
    assert "Import preview" in page and "SG555" in page and "Billed - Approved" in page
    assert "1 row(s) are for invoices / HAWBs that are not in the tool" in page
    token = re.search(r'name="token" value="([0-9a-f]+)"', page).group(1)
    client.post("/import/sources/apply", data={"csrf": t, "token": token})
    with client.app.app_context():
        d = Task.query.one().data
        assert d["gbs_invoice_number"] == "SG555" and not d.get("aws_payment_month") and d["coupa_comments"] == "ok"
    # Coupa - Payee Central: AWS Payment Month from Cash Month (202611 -> 11), matched on Invoice #
    wb = Workbook()
    ws = wb.active
    ws.append(["Invoice #", "Purchase Order #", "Entry Date", "Invoice Status", "Cash Month", "Company"])
    ws.append(["sg555", "PO1", "Nov 3, 2026", "Paid", 202611, "X"])
    ws.append(["NOPE1", "PO2", "Nov 3, 2026", "Scheduled for payment", 202612, "X"])
    out = io.BytesIO()
    wb.save(out)
    out.seek(0)
    page = src_post(client, "/import/sources", data={"csrf": t, "payee_central": (out, "payee.xlsx")},
                       content_type="multipart/form-data").get_data(as_text=True)
    assert "Payee Central" in page and "1 row(s) are for invoices that are not in the tool" in page
    token = re.search(r'name="token" value="([0-9a-f]+)"', page).group(1)
    client.post("/import/sources/apply", data={"csrf": t, "token": token})
    with client.app.app_context():
        assert Task.query.one().data["aws_payment_month"] == "11"


FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures")  # small made-up files in old Excel formats


def test_old_excel_formats_protected_and_wrong_files(client):
    import zipfile
    from openpyxl import Workbook
    login(client, "admin", "ChangeMe123!")
    t = csrf(client, "/import")
    assert b".xls,.xlsb" in client.get("/import").data                      # the file pickers show old formats
    client.post("/tasks/new", data={"csrf": t, "hawb": "HAWB781385", "stt": "205"})
    for name in ("coupa_old.xls",):                                           # Excel 97-2003 workbook
        with open(os.path.join(FIXTURES, name), "rb") as fh:
            page = src_post(client, "/import/sources", data={"csrf": t, "coupa": (io.BytesIO(fh.read()), name)},
                               content_type="multipart/form-data").get_data(as_text=True)
        assert "SG10299001" in page and "Billed - Approved" in page and "777.5" in page, name
    # protected (encrypted) workbook: plain explanation
    r = src_post(client, "/import/sources", data={"csrf": t, "coupa": (io.BytesIO(b"\xd0\xcf\x11\xe0" + b"\0" * 600), "p.xlsx")},
                    content_type="multipart/form-data", follow_redirects=True)
    assert b"the file is protected" in r.data
    # not a Coupa report: says what it saw
    wb = Workbook()
    wb.active.title = "Report"
    wb.active.append(["Customer", "Amount"])
    out = io.BytesIO()
    wb.save(out)
    out.seek(0)
    r = src_post(client, "/import/sources", data={"csrf": t, "coupa": (out, "x.xlsx")}, content_type="multipart/form-data",
                    follow_redirects=True)
    assert b"What the import saw: &#34;Report&#34;: 1 row(s), row 1 starts: Customer | Amount" in r.data
    assert b"right file for this box" in r.data
    # a workbook whose stored size is wrong ("A1") is still read in full, also without python-calamine
    wb = Workbook()
    wb.active.append(["Invoice #", "Status", "Bill of Lading"])
    wb.active.append(["SG7", "Approved", "HAWB781385"])
    raw = io.BytesIO()
    wb.save(raw)
    zin, fixed = zipfile.ZipFile(raw), io.BytesIO()
    with zipfile.ZipFile(fixed, "w") as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == "xl/worksheets/sheet1.xml":
                data = re.sub(rb'<dimension ref="[^"]+"\s*/>', b'<dimension ref="A1"/>', data)
            zout.writestr(item, data)
    import sources
    from unittest import mock
    with mock.patch.dict("sys.modules", {"python_calamine": None}):
        fixed.seek(0)
        sheets = sources.read_sheets(fixed, "dim.xlsx")
    assert sheets[0][1][0][1][:3] == ("Invoice #", "Status", "Bill of Lading")
    # tracker box accepts old .xls too
    with open(os.path.join(FIXTURES, "coupa_old.xls"), "rb") as fh:
        r = client.post("/import", data={"csrf": t, "file": (io.BytesIO(fh.read()), "old.xls")},
                        content_type="multipart/form-data", follow_redirects=True)
    assert r.status_code == 200 and b"Could not read file" not in r.data


def test_coupa_rows_saved_only_in_pivot_table(client):
    """'invoice_header_list' saved empty (rows refresh from a connection): rows come from the Summary pivot's saved data."""
    import sources
    from unittest import mock
    login(client, "admin", "ChangeMe123!")
    t = csrf(client, "/import")
    client.post("/tasks/new", data={"csrf": t, "hawb": "HAWB205", "stt": "205"})
    path = os.path.join(FIXTURES, "coupa_pivot.xlsx")
    with open(path, "rb") as fh:
        page = src_post(client, "/import/sources", data={"csrf": t, "coupa": (io.BytesIO(fh.read()), "Coupa Test.xlsx")},
                           content_type="multipart/form-data").get_data(as_text=True)
    assert "SG10299001" in page and "Billed - Approved" in page and "777.5" in page and "from pivot" in page
    with mock.patch.dict("sys.modules", {"python_calamine": None}), open(path, "rb") as fh:  # openpyxl path too
        sheets = sources.read_sheets(fh, "c.xlsx")
    assert sheets.notes == {"invoice_header_list": sources.CONNECTED}
    assert sheets[-1][1][1][1][:2] == ["SG10299001", "Approved"]
    only_empty = sources.Sheets(sheets[:2])
    only_empty.notes = sheets.notes
    assert "Paste Values into a new workbook" in sources.seen(only_empty)


def test_report_template_changes(client):
    """Coupa renames 'Bill of Lading' and drops 'Dispute Reason': the file is recognised once the new name is
    added on Column names, and the preview says which column is gone. Columns the import doesn't use are dropped."""
    from openpyxl import Workbook
    import sources

    def coupa(headers, row):
        wb = Workbook()
        wb.active.append(headers)
        wb.active.append(row)
        out = io.BytesIO()
        wb.save(out)
        out.seek(0)
        return out

    login(client, "admin", "ChangeMe123!")
    t = csrf(client, "/import")
    client.post("/tasks/new", data={"csrf": t, "hawb": "HAWB300", "stt": "300"})
    first = coupa(["Invoice #", "Status", "Bill of Lading", "Dispute Reason", "Extra column"],
                  ["SG300", "Disputed", "HAWB300-1", "Rate", "x"])
    page = src_post(client, "/import/sources", data={"csrf": t, "coupa": (first, "c1.xlsx")},
                       content_type="multipart/form-data").get_data(as_text=True)
    token = re.search(r'name="token" value="([0-9a-f]+)"', page).group(1)
    pickled = pickle.load(open(os.path.join(client.application.instance_path, "uploads", token, "parsed.pickle"), "rb"))
    assert not any(sources.hkey("Extra column") in r for r in pickled["coupa"])  # unused columns not kept
    client.post("/import/sources/apply", data={"csrf": t, "token": token})
    renamed = lambda: coupa(["Invoice #", "Status", "BOL"], ["SG300", "Approved", "HAWB300-1"])
    r = src_post(client, "/import/sources", data={"csrf": t, "coupa": (renamed(), "c2.xlsx")},
                    content_type="multipart/form-data", follow_redirects=True)
    assert b"Match columns" in r.data and b"BOL" in r.data  # not recognised yet: asks which column is which
    page = client.get("/import/columns").get_data(as_text=True)
    assert 'name="alias_billoflading"' in page and "Billing Rejection Reason" in page
    assert "<b>Asset ID - CNU</b>" in page and "<b>Bill of Lading</b>" in page
    client.post("/import/columns", data={"csrf": t, "source": "coupa", "alias_billoflading": "BOL, B/L"})
    assert 'value="BOL, B/L"' in client.get("/import/columns").get_data(as_text=True)
    page = src_post(client, "/import/sources", data={"csrf": t, "coupa": (renamed(), "c2.xlsx")},
                       content_type="multipart/form-data").get_data(as_text=True)
    assert "Billed - Approved" in page
    assert "Column &#39;Dispute Reason&#39; is not in this file" in page
    assert "Inv month" not in page  # never in Coupa files here, so no warning


def test_upload_over_limit_explains(tmp_path):
    app = create_app({"SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path}/t.db", "SECRET_KEY": "x",
                      "MAX_CONTENT_LENGTH": 1024})
    c = app.test_client()
    login(c, "admin", "ChangeMe123!")
    t = csrf(c, "/import")
    r = src_post(c, "/import/sources", data={"csrf": t, "coupa": (io.BytesIO(b"x" * 5000), "big.xlsx")},
               content_type="multipart/form-data", follow_redirects=True)
    assert b"larger than the upload limit" in r.data and b"MAX_UPLOAD_MB" in r.data


def test_tracker_import_warns_about_missing_and_unknown_columns(client):
    login(client, "admin", "ChangeMe123!")
    t = csrf(client, "/import")
    first = "HAWB,STT,Project ID,GBS Comment\nHAWB701,STT-701,PRJ-1,ok\n"
    r = client.post("/import", data={"csrf": t, "file": (io.BytesIO(first.encode()), "t1.csv")},
                    content_type="multipart/form-data", follow_redirects=True)
    assert b"1 created" in r.data and b"flash warn" not in r.data          # first file: nothing to compare with
    second = "HAWB,STT,Projekt Nr\nHAWB702,STT-702,PRJ-2\n"
    r = client.post("/import", data={"csrf": t, "file": (io.BytesIO(second.encode()), "t2.csv")},
                    content_type="multipart/form-data", follow_redirects=True)
    page = r.get_data(as_text=True)
    assert "1 created" in page
    assert "Not in this file (the previous tracker file had them, so they were not imported): GBS Comment, Project ID." in page
    assert "Columns not recognised and ignored: Projekt Nr." in page


def test_destination_codes_fill_region_and_country(client):
    """Tango gives airport codes (SIN, NRT...): Region, Country Abbreviation, Country and Country Code fill
    without a lookup row; a Destination lookup row still wins."""
    login(client, "admin", "ChangeMe123!")
    t = csrf(client, "/import")
    client.post("/tasks/new", data={"csrf": t, "hawb": "HAWB801", "stt": "801", "destination_country": "NRT"})
    client.post("/tasks/new", data={"csrf": t, "hawb": "HAWB802", "stt": "802", "destination_country": "XQZ"})
    with client.application.app_context():
        d = Task.query.filter(Task.data["stt"].as_string() == "801").first().data
        assert (d["region"], d["country_abbreviation"], d["country"], d["country_code"]) == ("APAC", "JP", "Japan", "JP")
    assert "XQZ" in client.get("/lookups").get_data(as_text=True)           # listed as not recognised
    client.post("/lookups", data={"csrf": t, "destination": "NRT", "region": "North Asia", "country_abbreviation": "JP",
                                  "country": "Japan"})
    with client.application.app_context():
        assert Task.query.filter(Task.data["stt"].as_string() == "801").first().data["region"] == "North Asia"


def test_location_lookup_applies_to_origin(client):
    """The same Location lookup fills Origin Region / Abbreviation / Country Name from Origin country,
    lists unknown origins, and the export has the three origin columns after Coupa Comments."""
    login(client, "admin", "ChangeMe123!")
    t = csrf(client, "/import")
    client.post("/tasks/new", data={"csrf": t, "hawb": "HAWB811", "stt": "811", "origin_country": "PVG",
                                    "destination_country": "SIN"})
    client.post("/tasks/new", data={"csrf": t, "hawb": "HAWB812", "stt": "812", "origin_country": "QQO"})
    with client.application.app_context():
        d = Task.query.filter(Task.data["stt"].as_string() == "811").first().data
        assert (d["origin_region"], d["origin_country_abbreviation"], d["origin_country_name"]) == ("APAC", "CN", "China")
        assert d["country"] == "Singapore"
    page = client.get("/lookups").get_data(as_text=True)
    assert "Location lookup" in page and "QQO" in page
    client.post("/lookups", data={"csrf": t, "destination": "QQO", "region": "EMEA", "country_abbreviation": "DE",
                                  "country": "Germany"})
    with client.application.app_context():
        assert Task.query.filter(Task.data["stt"].as_string() == "812").first().data["origin_country_name"] == "Germany"
    assert client.get("/lookups/find?q=nrt").get_json()["country"] == "Japan"
    from openpyxl import load_workbook
    wb = load_workbook(io.BytesIO(client.get("/export").data))
    heads = [c.value for c in wb.active[2]]
    assert heads[-4:] == ["Coupa Comments", "Origin Region", "Origin Country Abbreviation", "Origin Country Name"]


def _xlsx_rows(rows):
    from openpyxl import Workbook
    wb = Workbook()
    for r in rows:
        wb.active.append(r)
    out = io.BytesIO()
    wb.save(out)
    out.seek(0)
    return out


def test_import_preview_converts_origin_and_destination(client):
    """The preview shows what Origin / Destination codes convert to; the import first asks about the columns it
    did not find by name ("Origin" is offered for Origin Country), and columns left out are listed."""
    login(client, "admin", "ChangeMe123!")
    t = csrf(client, "/import")
    f = _xlsx_rows([["STT", "HAWB", "Origin", "Destination country"],
                    ["9001", "TYO100", "NRT", "SIN"], ["9002", "TYO101", "QQX", ""]])
    page = src_post(client, "/import/sources", data={"csrf": t, "tango": (f, "t.xlsx")},
                       content_type="multipart/form-data").get_data(as_text=True)
    page = html.unescape(page)
    ask = client.match_page
    assert re.search(r'name="col_tango_origincountry"[^>]*>.*?<option value="2" selected>Origin', ask, re.S)
    assert 'name="col_tango_stt"' not in ask and 'name="col_tango_hawb"' not in ask   # found by name: not asked
    assert "Japan · APAC" in page and "Singapore · APAC" in page
    assert "Not recognised: add it on Location lookup" in page
    assert "Not in this file, so left empty:" in page and "Lane ID (CTN)" in page


def test_new_tango_template_match_columns(client):
    """A Tango file with other header names (and a title row) is not refused: the user confirms which column is
    which, the names are saved, and the next file in that template is read straight away."""
    login(client, "admin", "ChangeMe123!")
    t = csrf(client, "/import")
    new_template = lambda stt: _xlsx_rows([["Tango shipments export"], [],
                                           ["Shipment STT", "House AWB", "Destination", "Transport Mode"],
                                           [stt, "SIN" + stt[-5:], "NRT", "Air"]])
    page = client.post("/import/sources", data={"csrf": t, "tango": (new_template("70297011599001"), "tango_v2.xlsx")},
                       content_type="multipart/form-data").get_data(as_text=True)
    assert "Match columns" in page and "right file" not in page
    token = re.search(r'name="token" value="([0-9a-f]+)"', page).group(1)
    row = re.search(r'name="row_tango">\s*<option value="([\d:]+)"', page).group(1)
    assert re.search(r'name="col_tango_stt"[^>]*>.*?<option value="0" selected>Shipment STT', page, re.S)  # guessed
    assert re.search(r'name="col_tango_mode"[^>]*>.*?<option value="3" selected>Transport Mode', page, re.S)
    # HAWB was not guessed: leaving it empty asks again
    r = client.post("/import/sources/match", data={"csrf": t, "token": token, "row_tango": row, "action": "apply",
                                                   "col_tango_stt": "0", "col_tango_mode": "3"})
    assert b"choose the column for HAWB" in r.data
    page = client.post("/import/sources/match", data={
        "csrf": t, "token": token, "row_tango": row, "action": "apply", "col_tango_stt": "0", "col_tango_hawb": "1",
        "col_tango_destinationcountry": "2", "col_tango_mode": "3"}).get_data(as_text=True)
    assert "70297011599001" in page and "Apply" in page                          # the normal preview
    token = re.search(r'name="token" value="([0-9a-f]+)"', page).group(1)
    client.post("/import/sources/apply", data={"csrf": t, "token": token})
    with client.application.app_context():
        d = Task.query.filter(Task.data["stt"].as_string() == "70297011599001").one().data
        assert (d["hawb"], d["destination_country"], d["mode"], d["country"]) == ("SIN99001", "NRT", "Air", "Japan")
    # next file in the same template: the saved names are known, so only the columns still missing are asked
    page = client.post("/import/sources", data={"csrf": t, "tango": (new_template("70297011599002"), "tango_v2b.xlsx")},
                       content_type="multipart/form-data").get_data(as_text=True)
    assert "<h1>Match columns</h1>" in page and 'name="col_tango_stt"' not in page and 'name="col_tango_hawb"' not in page
    assert 'name="col_tango_assetidcnu"' in page
    # a file that has every column goes straight to the preview
    full = [h for h, *_ in __import__("sources").column_list("tango")]
    page = client.post("/import/sources", data={"csrf": t, "tango": (_xlsx_rows([full, ["70297011599003", "SIN1"] + [""] * (len(full) - 2)]), "full.xlsx")},
                       content_type="multipart/form-data").get_data(as_text=True)
    assert "<h1>Match columns</h1>" not in page and "70297011599003" in page
    assert 'value="Shipment STT"' in client.get("/import/columns").get_data(as_text=True)


def test_bwc_calculated_without_billing_ct(client):
    login(client, "admin", "ChangeMe123!")
    t = csrf(client, "/import")
    client.post("/tasks/new", data={"csrf": t, "hawb": "HAWB901", "stt": "901", "last_pod_atd": "01/10/2026",
                                    "pup": "20/09/2026"})
    get = lambda: Task.query.filter(Task.data["stt"].as_string() == "901").one().data
    with client.application.app_context():
        assert get()["bwc"] == "2026-12-30" and get()["bwc_basis"].startswith("Calculated: Last POD")  # +90 days
    page = client.get("/settings/bwc").get_data(as_text=True)
    assert "1 calculated" in page
    client.post("/settings/bwc", data={"csrf": t, "base": "pup", "days": "30"})
    with client.application.app_context():
        assert get()["bwc"] == "2026-10-20"
    with client.application.app_context():
        task_id = Task.query.filter(Task.data["stt"].as_string() == "901").one().id
    assert "Calculated: PUP 20/09/2026 + 30 days" in client.get(f"/tasks/{task_id}").get_data(as_text=True)
    client.post(f"/tasks/{task_id}", data={"csrf": t, "bwc_date": "05/12/2026", "seen": "999999"})
    with client.application.app_context():
        assert get()["bwc"] == "2026-12-05" and "Billing CT" in get()["bwc_basis"]      # the real date wins
    client.post("/settings/bwc", data={"csrf": t, "base": "last_pod_atd", "days": "90"})  # back to default


def test_random_allocation_online_people(tmp_path, monkeypatch):
    """Random allocation is the main way: unassigned tasks are shared evenly at random between the
    people picked; only online people (recent activity) are offered and picked by default."""
    monkeypatch.setenv("AWS_PROJECT_NO_AUTOAPP", "1")
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path/'r.db'}")
    from datetime import datetime, timedelta
    from app import create_app
    from models import AuditLog, Presence, Task, User, db
    app = create_app()
    app.config.update(TESTING=True)
    with app.app_context():
        ids = {}
        for name, role in (("lead", "team_lead"), ("a1", "associate"), ("a2", "associate"), ("a3", "associate")):
            u = User(username=name, full_name=name.upper(), role=role); u.set_password("password1"); db.session.add(u)
            db.session.flush(); ids[name] = u.id
        db.session.add_all([Presence(user_id=ids["a1"], last_seen=datetime.utcnow()),
                            Presence(user_id=ids["a2"], last_seen=datetime.utcnow()),
                            Presence(user_id=ids["a3"], last_seen=datetime.utcnow() - timedelta(hours=3))])
        db.session.add_all([Task(data={"stt": f"R{i}"}, status="Unassigned") for i in range(7)])
        held = Task(data={"stt": "H1"}, status="Open", pic_id=ids["a3"]); db.session.add(held)
        db.session.commit(); held_id = held.id

    c = app.test_client()
    c.post("/login", data={"username": "lead", "password": "password1"})
    page = c.get("/allocate").data.decode()
    assert "Random allocation" in page and "Manual assignment" in page
    assert 'name="people" value="%d" checked' % ids["a1"] in page
    assert 'name="people" value="%d" disabled' % ids["a3"] in page  # offline
    assert "Allocate 7 unassigned task(s) at random" in page
    tok = page.split('name="csrf" value="')[1].split('"')[0]
    # nobody picked -> nothing happens
    r = c.post("/allocate", data={"csrf": tok, "mode": "random"}, follow_redirects=True)
    assert b"Pick at least one person" in r.data
    r = c.post("/allocate", data={"csrf": tok, "mode": "random", "people": [ids["a1"], ids["a2"]]}, follow_redirects=True)
    assert b"7 task(s) allocated at random" in r.data
    with app.app_context():
        got = [t.pic_id for t in Task.query.filter(Task.id != held_id).all()]
        assert sorted([got.count(ids["a1"]), got.count(ids["a2"])]) == [3, 4]  # even split
        assert all(t.status == "Open" and t.data.get("wl_date") for t in Task.query.filter(Task.id != held_id))
        assert db.session.get(Task, held_id).pic_id == ids["a3"]  # held task untouched
        assert AuditLog.query.filter_by(field="pic").count() == 7
    # ticked tasks only (re-allocation), manual still available
    r = c.post("/allocate", data={"csrf": tok, "mode": "random", "people": [ids["a2"]], "task_ids": [held_id]}, follow_redirects=True)
    assert b"1 task(s) allocated at random: A2 1" in r.data
    r = c.post("/allocate", data={"csrf": tok, "mode": "manual", "pic_id": ids["a1"], "task_ids": [held_id]}, follow_redirects=True)
    assert b"1 task(s) allocated to A1" in r.data
    # signing out takes you offline
    c.get("/logout")
    with app.app_context():
        assert db.session.get(Presence, ids["lead"]) is None


def test_tracker_import_choose_sheet(client):
    """The tracker file's sheet is chosen before importing: /import/sheets lists them, the chosen one is read."""
    from openpyxl import Workbook
    login(client, "admin", "ChangeMe123!")
    wb = Workbook()
    wb.active.title = "Notes"
    wb.active.append(["Read me first"])
    ws = wb.create_sheet("Nov tracker")
    ws.append(["STT", "HAWB", "Destination"])
    ws.append(["SH-1", "HSHEET1", "Japan"])
    ws.append(["SH-2", "HSHEET2", "Germany"])
    old = wb.create_sheet("Oct tracker")
    old.append(["STT", "HAWB"])
    old.append(["OLD-1", "HOLD1"])
    buf = io.BytesIO(); wb.save(buf)
    data = buf.getvalue()
    tok = csrf(client, "/import")
    r = client.post("/import/sheets", data={"csrf": tok, "file": (io.BytesIO(data), "tracker.xlsx")},
                    content_type="multipart/form-data").get_json()
    assert [s["name"] for s in r["sheets"]] == ["Notes", "Nov tracker", "Oct tracker"]
    assert r["sheets"][1]["rows"] == 3 and r["sheets"][1]["hits"] >= 2 and r["sheets"][0]["hits"] == 0
    assert "csrf" in client.get("/import").get_data(as_text=True) and b'id="sheetpick"' in client.get("/import").data
    # a sheet that is not in the file
    r = client.post("/import", data={"csrf": tok, "sheet": "Dec", "file": (io.BytesIO(data), "tracker.xlsx")},
                    content_type="multipart/form-data", follow_redirects=True)
    assert b'no sheet named' in r.data
    r = client.post("/import", data={"csrf": tok, "sheet": "Nov tracker", "file": (io.BytesIO(data), "tracker.xlsx")},
                    content_type="multipart/form-data", follow_redirects=True)
    assert b"Import done: 2 created" in r.data
    page = client.get("/tasks").get_data(as_text=True)
    assert "SH-1" in page and "SH-2" in page and "OLD-1" not in page


def test_mode_and_tango_module_values(client):
    """Mode is Air / Land / Sea and Tango Module one of five; other spellings from files are converted."""
    from fields import FIELD_BY_KEY, MODES, TANGO_MODULES
    assert MODES == ["Air", "Land", "Sea"]
    assert TANGO_MODULES == ["Air Import", "Air Export", "Land Import/Export", "Sea Import", "Sea Export"]
    assert FIELD_BY_KEY["tango_module"]["type"] == "select"
    login(client, "admin", "ChangeMe123!")
    tok = csrf(client, "/import")
    body = "STT,HAWB,Mode,Tango Module\nM-1,HM1,Ocean,Export\nM-2,HM2,Road,Import\nM-3,HM3,AIR,AIR IMPORT\nM-4,HM4,Sea,SE\n"
    r = client.post("/import", data={"csrf": tok, "file": (io.BytesIO(body.encode()), "t.csv")},
                    content_type="multipart/form-data", follow_redirects=True)
    assert b"Import done: 4 created" in r.data
    from models import Task
    with client.app.app_context():
        got = {t.data["stt"]: (t.data["mode"], t.data["tango_module"]) for t in Task.query.all()}
    assert got == {"M-1": ("Sea", "Sea Export"), "M-2": ("Land", "Land Import/Export"),
                   "M-3": ("Air", "Air Import"), "M-4": ("Sea", "Sea Export")}
    page = client.get("/tasks/new").get_data(as_text=True)
    assert '<option value="Land Import/Export"' in page and '<option value="Sea"' in page and "Ocean" not in page


def test_tango_module_matches_mode(client):
    """Tango Module only takes the modules of the task's Mode."""
    from fields import modules_for
    assert modules_for("Air") == ["Air Import", "Air Export"]
    assert modules_for("Land") == ["Land Import/Export"]
    assert modules_for("Sea") == ["Sea Import", "Sea Export"]
    assert len(modules_for("")) == 5
    login(client, "admin", "ChangeMe123!")
    tok = csrf(client, "/import")
    bad = "STT,HAWB,Mode,Tango Module\nX-1,HX1,Air,Sea Export\n"
    r = client.post("/import", data={"csrf": tok, "file": (io.BytesIO(bad.encode()), "t.csv")},
                    content_type="multipart/form-data", follow_redirects=True)
    assert b"does not match Mode Air" in r.data and b"Nothing was imported" in r.data
    page = client.get("/tasks/new").get_data(as_text=True)
    assert re.search(r'value="Sea Export"\s+data-mode="Sea"', page)


def test_new_options_and_na_errors_are_blank(client):
    """File Type has CTP / B2B House, Coupa Status has Billed - Not in Coupa, and Excel '#N/A' cells are
    ignored by imports (treated as empty, so an existing value is kept) and never stored."""
    from fields import COUPA_STATUSES, FILE_TYPES, is_blank_marker
    assert FILE_TYPES[-2:] == ["CTP", "B2B House"] and COUPA_STATUSES[-1] == "Billed - Not in Coupa"
    assert is_blank_marker("#N/A") and is_blank_marker(" #n/a ") and not is_blank_marker("N/A")
    login(client, "admin", "ChangeMe123!")
    tok = csrf(client, "/import")
    first = "STT,HAWB,Project ID,File Type (over / Standard),Coupa Status Drop Down\nNA-1,#N/A,PRJ-1,CTP,Billed - Not in Coupa\n"
    r = client.post("/import", data={"csrf": tok, "file": (io.BytesIO(first.encode()), "t.csv")},
                    content_type="multipart/form-data", follow_redirects=True)
    assert b"Import done: 1 created" in r.data
    again = "STT,Project ID,File Type (over / Standard)\nNA-1,#N/A,B2B House\n"
    r = client.post("/import", data={"csrf": tok, "match_on": "stt", "file": (io.BytesIO(again.encode()), "t.csv")},
                    content_type="multipart/form-data", follow_redirects=True)
    assert b"Import done: 0 created, 1 updated" in r.data
    from models import Task
    with client.app.app_context():
        d = Task.query.one().data
    assert d.get("hawb", "") == "" and d["project_id"] == "PRJ-1" and d["file_type"] == "B2B House"
    assert d["coupa_status"] == "Billed - Not in Coupa"
    assert "#N/A" not in str(d)


def test_team_port_list_in_location_lookup(client):
    """The team's 45 ports are added once to the Location lookup (with Port name); a deleted row stays deleted."""
    from models import DestinationLookup, db
    from places import TEAM_PORTS
    assert len(TEAM_PORTS) == 45
    with client.app.app_context():
        rows = {r.destination: r for r in DestinationLookup.query.all()}
        assert len(rows) == 45
        assert (rows["SYD"].port, rows["SYD"].country_abbreviation, rows["SYD"].country, rows["SYD"].region) == \
               ("Sydney", "AU", "Australia", "APAC")
        assert rows["KTI"].country == "Cambodia" and rows["DPS"].port == "Denpasar (Bali)"
    login(client, "admin", "ChangeMe123!")
    page = client.get("/lookups").get_data(as_text=True)
    assert "3-Letter Code" in page and "Bangkok Suvarnabhumi" in page
    assert client.get("/lookups/find?q=hkt").get_json()["port"] == "Phuket"
    with client.app.app_context():
        kid = DestinationLookup.query.filter_by(destination="KTM").one().id
    client.post("/lookups", data={"csrf": csrf(client, "/lookups"), "action": "delete", "id": kid})
    from app import create_app
    create_app({"SQLALCHEMY_DATABASE_URI": client.app.config["SQLALCHEMY_DATABASE_URI"], "SECRET_KEY": "x"})
    with client.app.app_context():
        assert DestinationLookup.query.filter_by(destination="KTM").first() is None  # not added again


def test_port_column_added_to_old_database(tmp_path):
    """A database made before the Port column gets it at start-up."""
    import sqlite3
    path = tmp_path / "old.db"
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE destination_lookup (id INTEGER PRIMARY KEY, destination VARCHAR(80) UNIQUE NOT NULL, "
                "region VARCHAR(80), country_abbreviation VARCHAR(20), country VARCHAR(120))")
    con.execute("INSERT INTO destination_lookup (destination, region, country_abbreviation, country) "
                "VALUES ('SYD', 'APAC', 'AU', 'Australia (team)')")
    con.commit(); con.close()
    from app import create_app
    from models import DestinationLookup
    app = create_app({"SQLALCHEMY_DATABASE_URI": f"sqlite:///{path}", "SECRET_KEY": "x"})
    with app.app_context():
        syd = DestinationLookup.query.filter_by(destination="SYD").one()
        assert syd.country == "Australia (team)" and syd.port == "Sydney"  # kept, port name added
        assert DestinationLookup.query.count() == 45


def test_lookup_finds_port_names(client):
    """The Location lookup also reads port names from its Port column: 'Sydney', 'Tokyo Narita', 'Bali'.
    A name that fits two airports ('Tokyo') is not guessed."""
    from formulas import find_location
    from models import DestinationLookup
    login(client, "admin", "ChangeMe123!")
    for q, cc in (("sydney", "AU"), ("Tokyo Narita", "JP"), ("bali", "ID"), ("Denpasar", "ID"), ("Phnom Penh", "KH")):
        assert client.get("/lookups/find?q=" + q).get_json()["country_abbreviation"] == cc, q
    with client.app.app_context():
        assert find_location("Tokyo", DestinationLookup.as_dict()) == {}
    assert "Bangkok Suvarnabhumi" in client.get("/").get_data(as_text=True)  # Home tool suggestions
    tok = csrf(client, "/import")
    csv_text = "STT,Destination country,Origin country\nPORT-1,Kuala Lumpur,Tokyo Haneda\n"
    client.post("/import", data={"csrf": tok, "file": (io.BytesIO(csv_text.encode()), "t.csv")},
                content_type="multipart/form-data", follow_redirects=True)
    from models import Task
    with client.app.app_context():
        d = Task.query.one().data
    assert (d["country_abbreviation"], d["country"], d["origin_country_name"]) == ("MY", "Malaysia", "Japan")


def test_two_invoice_dates(client):
    """A cell with two dates ('10/16/2026 - 10/14/2026', month-first) fills the date and its optional
    Date 2; the Excel / CSV output writes them back in one column as 'Date 1 - Date 2'."""
    from formulas import split_date_range
    from datetime import date
    assert split_date_range("10/12/2026 - 10/20/2026") == [date(2026, 10, 12), date(2026, 10, 20)]  # both month-first
    assert split_date_range("16/10/2026 - 14/10/2026") == [date(2026, 10, 16), date(2026, 10, 14)]
    assert split_date_range("16/10/2026") is None
    login(client, "admin", "ChangeMe123!")
    tok = csrf(client, "/import")
    csv_text = ("STT,Country Invoicing Date,Document Date\n"
                "D-1,10/16/2026 - 10/14/2026,10/12/2026 - 10/20/2026\nD-2,05/11/2026,10/16/2026\n")
    r = client.post("/import", data={"csrf": tok, "file": (io.BytesIO(csv_text.encode()), "t.csv")},
                    content_type="multipart/form-data", follow_redirects=True)
    assert b"Import done: 2 created" in r.data, r.data
    from models import Task
    with client.app.app_context():
        one, two = sorted(Task.query.all(), key=lambda t: t.id)
        a, b = one.data, two.data
    assert (a["country_invoicing_date"], a["country_invoicing_date_2"]) == ("2026-10-16", "2026-10-14")
    assert (a["document_date"], a["document_date_2"]) == ("2026-10-12", "2026-10-20")
    assert b["country_invoicing_date"] == "2026-11-05" and not b.get("country_invoicing_date_2")
    assert b["document_date"] == "2026-10-16"
    out = client.get("/export?format=csv").get_data(as_text=True)
    head = out.splitlines()[0]
    assert "Country Invoicing Date 2" not in head and "Document Date 2" not in head
    assert "16/10/2026 - 14/10/2026" in out and "12/10/2026 - 20/10/2026" in out
    from openpyxl import load_workbook
    ws = load_workbook(io.BytesIO(client.get("/export").data)).active
    cells = [c.value for c in ws[3]]
    assert "16/10/2026 - 14/10/2026" in cells
    # our own export imports back to the same two dates
    from models import db
    xl = client.get("/export").data
    with client.app.app_context():
        t = db.session.get(Task, one.id)
        t.data = {k: v for k, v in t.data.items() if not k.startswith(("country_invoicing", "document_date"))}
        db.session.commit()
    r = client.post("/import", data={"csrf": tok, "match_on": "stt", "file": (io.BytesIO(xl), "back.xlsx")},
                    content_type="multipart/form-data", follow_redirects=True)
    assert b"Import done" in r.data
    with client.app.app_context():
        a = db.session.get(Task, one.id).data
    assert (a["country_invoicing_date"], a["country_invoicing_date_2"]) == ("2026-10-16", "2026-10-14")
    assert (a["document_date"], a["document_date_2"]) == ("2026-10-12", "2026-10-20")
    page = client.get(f"/tasks/{one.id}").get_data(as_text=True)
    assert 'name="country_invoicing_date_2"' in page and "Optional: only when the country used two invoice dates" in page
