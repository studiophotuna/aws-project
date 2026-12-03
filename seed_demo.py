"""Fill a database with dummy data so the app can be tried out (downloads included).

Used by run_demo_windows.bat / run_demo_mac_linux.sh, which keep the demo in its own
database (instance/demo.db), separate from the real one (instance/aws_project.db).

    python seed_demo.py            # adds demo data only if the database has no tasks yet
    python seed_demo.py --reset    # wipes the demo database and starts again

All names, numbers and amounts below are made up.
"""
import os
import random
import sys
from datetime import date, datetime, timedelta

os.environ.setdefault("DATABASE_URL", "sqlite:///demo.db")
if "aws_project.db" in os.environ["DATABASE_URL"]:
    sys.exit("Refusing to put demo data into the real database (aws_project.db).")
os.environ["AWS_PROJECT_NO_AUTOAPP"] = "1"

from app import create_app, recalc  # noqa: E402
from models import Announcement, AuditLog, DestinationLookup, Task, User, db  # noqa: E402

DEMO_PASSWORD = "demo1234"
USERS = [  # username, full name, role
    ("sara", "Sara Lim", "team_lead"),
    ("jane", "Jane Tan", "specialist"),
    ("raj", "Raj Kumar", "associate"),
    ("mei", "Mei Lin", "associate"),
    ("carlo", "Carlo Santos", "associate"),
]
LOOKUP = [  # destination as it comes from Tango -> region, abbreviation, country
    ("AU", "APAC", "AU", "Australia"), ("SG", "APAC", "SG", "Singapore"), ("JP", "APAC", "JP", "Japan"),
    ("IN", "APAC", "IN", "India"), ("KR", "APAC", "KR", "South Korea"), ("DE", "EMEA", "DE", "Germany"),
    ("IE", "EMEA", "IE", "Ireland"), ("GB", "EMEA", "GB", "United Kingdom"), ("US", "NAMER", "US", "United States"),
]
COMMENTS_GBS = ["Done", "Done in Tango, pending instructions in Coupa", "Inv is out of 90 days billing window",
                "Waiting for POD from destination", "Rebilled with corrected amount", ""]
COMMENTS_COUNTRY = ["", "", "Cancelled and rebilled - new invoice raised", "Invoiced within the BWC period, please check",
                    "Country confirmed receipt of invoice", "Awaiting debtor code from SG CT team"]


def iso(d):
    return d.isoformat() if d else ""


def build(reset=False):
    app = create_app()
    rnd = random.Random(42)
    today = date.today()
    with app.app_context():
        if reset:
            AuditLog.query.delete()
            Task.query.delete()
            Announcement.query.delete()
            DestinationLookup.query.delete()
            User.query.filter(User.username != "admin").delete()
            db.session.commit()
        if Task.query.count():
            print("Demo data already present - nothing added (use --reset to start again).")
            return
        admin = User.query.filter_by(username="admin").first()
        admin.set_password(DEMO_PASSWORD)
        users = {}
        for username, name, role in USERS:
            u = User.query.filter_by(username=username).first() or User(username=username)
            u.full_name, u.role, u.active = name, role, True
            u.set_password(DEMO_PASSWORD)
            db.session.add(u)
            users[username] = u
        for dest, region, abbr, country in LOOKUP:
            db.session.add(DestinationLookup(destination=dest, region=region, country_abbreviation=abbr, country=country))
        db.session.commit()

        pics = [users["jane"], users["raj"], users["mei"], users["carlo"], users["raj"], users["mei"]]
        coupa = ["Billed - Approved", "Billed - Pending Approval", "Billed - Disputed", "Billed - Draft", "", ""]
        for i in range(30):
            origin = rnd.choice(["SG", "SG", "AU", "CN", "MY", "TW"])
            dest = rnd.choice(["AU", "AU", "SG", "JP", "IN", "KR", "DE", "IE", "GB", "US"])
            prefix = {"SG": "SIN", "AU": "SYD", "CN": "SHA", "MY": "KUL", "TW": "TPE"}[origin]
            hawb = f"{prefix}{rnd.randint(10000, 99999):05d}"
            pup = today - timedelta(days=rnd.randint(60, 150))
            pod = pup + timedelta(days=rnd.randint(2, 9))
            # Billing window: a mix of closed, closing within 7 days and open
            bwc = today + timedelta(days=[-12, -3, 2, 5, 6, 15, 30, 45, 60, 80][i % 10] + rnd.randint(0, 2))
            assigned = i % 7 != 6          # a few unassigned tasks to allocate
            pic = pics[i % len(pics)] if assigned else None
            wl = today - timedelta(days=rnd.randint(1, 40)) if pic else None
            cs = coupa[i % len(coupa)] if pic else ""
            billed = cs.startswith("Billed")
            gbs_date = wl + timedelta(days=rnd.randint(5, 30)) if billed and wl else None
            voucher = str(1500700000 + rnd.randint(1000, 99999))
            amount = round(rnd.uniform(350, 4800), 2)
            inv_date = gbs_date - timedelta(days=1) if gbs_date else None
            data = {
                "priority": "Priority Upload" if i % 5 == 1 else rnd.choice(["", "", "High", "Medium", "Low"]),
                "manual_coupa_submission_date": iso(gbs_date + timedelta(days=2)) if gbs_date and i % 3 == 0 else "",
                "pic_manual_creation_upload": "Yes" if i % 4 == 0 else "",
                "gbs_inv_date": iso(gbs_date),
                "updated_as_of": iso(gbs_date or wl),
                "supplier_voucher": voucher if billed else "",
                "country_ref": f"{dest}-{rnd.randint(1000, 9999)}" if billed else "",
                "invoice_currency": "USD" if dest not in ("AU", "SG") else rnd.choice(["USD", "AUD" if dest == "AU" else "SGD"]),
                "risk": "High" if bwc < today + timedelta(days=7) and not billed else rnd.choice(["", "Low", "Medium"]),
                "billing_status_group": "Billed" if billed else ("Not billed" if pic else ""),
                "billing_status": {"Billed - Approved": "Billed and Approved", "Billed - Disputed": "Billed - Disputed",
                                   "Billed - Pending Approval": "Pending approval", "Billed - Draft": "Draft"}.get(cs, ""),
                "billing_rejection_reason": "Out of billing window" if cs == "Billed - Disputed" else "",
                "gbs_invoice_number": f"SG10{rnd.randint(200000, 299999)}" if billed else "",
                "gbs_comment": rnd.choice(COMMENTS_GBS) if pic else "",
                "country_comments": rnd.choice(COMMENTS_COUNTRY) if billed else "",
                "date_contact_countries": iso(gbs_date - timedelta(days=2)) if gbs_date and i % 2 else "",
                "coupa_status": cs,
                "aws_payment_month": f"{(gbs_date or today).year}{(gbs_date or today).month:02d}" if cs == "Billed - Approved" else "",
                "fup": hawb,
                "stt": str((70297011540000 if origin == "SG" else 3690016360000) + 1000 + i * 37),  # unique: STT is the identifier
                "hawb": hawb,
                "asset_id_cnu": rnd.choice(["WHIP", str(1704330000 + rnd.randint(100, 999))]),
                "xre": "NA",
                "project_id": rnd.choice(["WWAWS1", "WWAWS7", "WWAWS3"]),
                "pup": iso(pup),
                "origin_country": origin,
                "destination_country": dest,
                "lane_id": f"{'A' if i % 3 else 'R'}-100{rnd.randint(2600000000000, 2800999999999)}",
                "mode": "Air",
                "tango_module": rnd.choice(["Air", "Air Export", "Air Import"]),
                "file_type": rnd.choice(["Standard", "Standard", "Handover", "Over"]),
                "last_pod_atd": iso(pod),
                "last_ath": iso(pod - timedelta(days=3)) if i % 3 == 1 else "NA",
                "last_spc": "NA",
                "last_riw": iso(pod - timedelta(days=2)) if i % 4 == 2 else "NA",
                "bwc_date": iso(bwc),
                "cid": "SGSINDPA0002",
                "country_invoicing_date": iso(inv_date),
                "invoicing_partner_name": f"{dest} Billing Partner" if billed else "",
                "invoicing_partner_id": f"IP{rnd.randint(10000, 99999)}" if billed else "",
                "sg_ct_debtor_code": f"D{rnd.randint(100000, 999999)}" if billed else "",
                "sg_ct_debtor_name": "Demo Debtor Pte Ltd" if billed else "",
                "document_number": voucher if billed else "",
                "reference_document_number": voucher if billed else "",
                "document_date": iso(inv_date),
                "posting_month": str(inv_date.month) if inv_date else "",
                "posting_year": str(inv_date.year) if inv_date else "",
                "amount_billed_by_country": f"{amount:.2f}" if billed else "",
                "amount_billed_to_aws": f"{amount + (62 if i % 6 == 2 else 0):.2f}" if billed else "",
                "wl_date": iso(wl),
            }
            status = "Unassigned" if not pic else ("Completed" if cs == "Billed - Approved"
                                                  else "In Progress" if billed else "Open")
            created = datetime.combine(today - timedelta(days=60 - i), datetime.min.time()) + timedelta(hours=9)
            t = Task(pic=pic, status=status, data=data, created_at=created,
                     updated_at=created + timedelta(days=rnd.randint(1, 20), hours=rnd.randint(0, 8)))
            db.session.add(t)
            db.session.flush()
            recalc(t)
            if pic:  # a little change history
                db.session.add(AuditLog(task_id=t.id, user_id=users["sara"].id, field="pic", old_value="",
                                        new_value=pic.display_name, at=created + timedelta(hours=1)))
                if cs:
                    db.session.add(AuditLog(task_id=t.id, user_id=pic.id, field="coupa_status", old_value="",
                                            new_value=cs, at=t.updated_at))
        # one repeated GBS invoice number, to show the red duplicate highlight in the Excel download
        billed_tasks = [t for t in Task.query.order_by(Task.id).all() if t.data.get("gbs_invoice_number")]
        if len(billed_tasks) > 2:
            billed_tasks[-1].data = {**billed_tasks[-1].data, "gbs_invoice_number": billed_tasks[0].data["gbs_invoice_number"]}

        for title, body, tone, days in [
            ("Month-end cut-off on the 28th", "Submit all GBS invoices before 17:00.", "important", 25),
            ("New Coupa approval flow", "Approvals now need a PO reference.", "navy", None),
            ("Training: Tango exports", "Thursday 10:00, meeting room 3.", "blue", 6),
        ]:
            db.session.add(Announcement(title=title, body=body, tone=tone, created_by_id=users["sara"].id,
                                        until=today + timedelta(days=days) if days else None))
        db.session.commit()
        print(f"Demo data added: {Task.query.count()} tasks, {User.query.count()} users. Password for every account: {DEMO_PASSWORD}")


if __name__ == "__main__":
    build(reset="--reset" in sys.argv)
