"""SLA priority, automatic GBS billing columns and mandatory fields (synthetic data only)."""
import os
import re
from datetime import date, timedelta

os.environ["AWS_PROJECT_NO_AUTOAPP"] = "1"

import pytest  # noqa: E402

from app import create_app  # noqa: E402
from fields import FIELD_BY_KEY, editable_by, missing_required  # noqa: E402
from formulas import apply_formulas, set_sla_rule, SLA_RULE  # noqa: E402
from models import Task, User, db  # noqa: E402

TODAY = date(2026, 12, 18)


def pod(days):
    return (TODAY - timedelta(days=days)).isoformat()


@pytest.mark.parametrize("days,label,risk", [
    (5, "On time", "NO"), (10, "On time", "NO"), (11, "Priority", "NO"), (14, "Priority", "NO"),
    (15, "High Priority", "NO"), (70, "High Priority", "NO"), (71, "1st Escalation", "YES"),
    (81, "2nd Escalation", "YES"), (91, "3rd Escalation", "YES")])
def test_sla_levels(days, label, risk):
    d = {"last_pod_atd": pod(days), "hawb": "H9"}
    apply_formulas(d, {}, TODAY)
    assert d["priority"] == label and d["risk"] == risk
    assert d["billing_status"] == "Unbilled" and d["fup"] == "H9"


def test_sla_stops_when_billed_and_rule_is_adjustable():
    d = {"last_pod_atd": pod(100), "gbs_invoice_number": "SG1", "gbs_inv_date": pod(95)}
    apply_formulas(d, {}, TODAY)
    assert d["priority"] == "On time" and d["billing_status"] == "Billed" and d["risk"] == "NO"
    assert "billed" in d["sla_basis"]
    old = dict(SLA_RULE)
    try:
        set_sla_rule({**old, "priority": 3})
        d = {"last_pod_atd": pod(4)}
        apply_formulas(d, {}, TODAY)
        assert d["priority"] == "Priority"
    finally:
        set_sla_rule(old)
    d = {}
    apply_formulas(d, {}, TODAY)
    assert d["priority"] == "" and d["risk"] == ""


def test_required_rules():
    keys = lambda d: {f["key"] for f in missing_required(d)}  # noqa: E731
    unbilled = keys({})
    assert {"supplier_voucher", "country_ref", "asset_id_cnu", "pup", "lane_id",
            "billing_rejection_reason", "gbs_comment"} <= unbilled
    assert "document_number" not in unbilled
    billed = keys({"gbs_invoice_number": "SG1"})
    assert {"document_number", "amount_billed_by_country", "amount_billed_to_aws"} <= billed
    assert "billing_rejection_reason" not in billed and "gbs_comment" not in billed
    for k in ("stt", "priority", "gbs_inv_date", "billing_status", "risk", "fup", "coupa_status",
              "aws_payment_month", "invoicing_partner_name"):
        assert not editable_by(FIELD_BY_KEY[k], "associate"), k


@pytest.fixture
def client(tmp_path):
    app = create_app({"SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path}/r.db", "SECRET_KEY": "x"})
    with app.app_context():
        u = User(username="ann", full_name="Ann", role="associate")
        u.set_password("password1")
        db.session.add(u)
        db.session.flush()
        t = Task(data={"stt": "S1", "hawb": "H1", "pic": "Ann"}, pic_id=u.id, status="Open")
        db.session.add(t)
        db.session.commit()
        tid = t.id
    c = app.test_client()
    tok = re.search(r'name="csrf" value="([^"]+)"', c.get("/login").get_data(as_text=True)).group(1)
    c.post("/login", data={"username": "ann", "password": "password1", "csrf": tok})
    c.app, c.tid = app, tid
    yield c


def test_mandatory_on_finish_not_on_save_progress(client):
    url = f"/tasks/{client.tid}"
    tok = re.search(r'name="csrf" value="([^"]+)"', client.get(url).get_data(as_text=True)).group(1)
    r = client.post(url, data={"csrf": tok, "supplier_voucher": "V1"}, follow_redirects=True)
    page = r.get_data(as_text=True)
    assert "Still required" in page or "still required" in page
    with client.app.app_context():
        assert db.session.get(Task, client.tid).data["supplier_voucher"] == "V1"   # progress saved
    r = client.post(url, data={"csrf": tok, "finish": "1", "country_ref": "C1"}, follow_redirects=True)
    page = r.get_data(as_text=True)
    assert "Billing Rejection Reason" in page and "GBS Comment" in page
    with client.app.app_context():
        assert not db.session.get(Task, client.tid).data.get("country_ref")       # not saved: required missing
    # entering the invoice number sets GBS Inv Date today and Billing Status = Billed
    client.post(url, data={"csrf": tok, "gbs_invoice_number": "SG7"})
    with client.app.app_context():
        d = db.session.get(Task, client.tid).data
        assert d["gbs_inv_date"] == date.today().isoformat() and d["billing_status"] == "Billed"
        assert d.get("updated_as_of")
    client.post(url, data={"csrf": tok, "gbs_invoice_number": ""})
    with client.app.app_context():
        d = db.session.get(Task, client.tid).data
        assert not d.get("gbs_inv_date") and d["billing_status"] == "Unbilled"
