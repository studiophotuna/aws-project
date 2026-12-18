"""AWS Project - billing task allocation and tracking web app."""
import csv
import re
import io
import json
import os
import pickle
import random
import secrets
import shutil
import socket
import sqlite3
from datetime import date, datetime

from sqlalchemy import event

from flask import (Flask, abort, flash, jsonify, redirect, render_template, request,
                   send_file, session, url_for)
from flask_login import (LoginManager, current_user, login_required,
                         login_user, logout_user)
from openpyxl import Workbook, load_workbook
from openpyxl.formatting.rule import Rule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.styles.differential import DifferentialStyle
from openpyxl.utils import get_column_letter

from fields import (MONTHS, NA_VALUES, SHEET_STYLE, SHEET_WIDTHS, SHEET_YELLOW, sheet_band, sheet_header,
                    COUPA_STATUSES, DATE_KEYS, FIELD_BY_KEY, FIELDS, GROUPS, LIST_COLUMNS, STEP_OF, STEPS, SHEET_FIELDS, SECOND_DATE,
                    editable_by, readonly_note)
from fields import ERROR_CODES, REQUIRED_NOTE, SLA_ALERT, SLA_COLOUR, SLA_LEVELS, missing_required, norm_mode, norm_tango_module, MODULE_MODE, is_blank_marker
from formulas import BWC_BASES, BWC_RULE, apply_formulas, bwc_status, find_location, fmt_date, parse_date, set_bwc_rule
from formulas import date_pair_text, split_date_range
from formulas import SLA_RULE, set_sla_rule
from sources import BILLING_CT_SKIPPED, COUPA_FILL, COUPA_UPDATE, SOURCES, run_import
from sources import detect as detect_source
from sources import EXCEL_TYPES, find_header, read_sheets
from sources import to_rows as rows_from_sheets
from sources import hkey as hkey_
from sources import nice_name
from sources import cell_text, guess_columns, header_candidates, seen
from places import TEAM_PORTS, place
from sources import column_list, header_keys, missing_columns, set_aliases, used_columns
from sources import HEADER_ALIASES, absent_columns, ask_columns, exact_columns, header_rows
from models import (ONLINE_MINUTES, ROLES, Announcement, AppSetting, AuditLog, ColumnAlias, DestinationLookup, Presence,
                    SourceHeaders, Task, User, db, last_seen_by_user, online_ids)

STATUSES = ["Unassigned", "Open", "In Progress", "Completed"]


def create_app(test_config=None):
    app = Flask(__name__)
    app.config.update(
        SECRET_KEY=os.environ.get("SECRET_KEY", secrets.token_hex(32)),
        SQLALCHEMY_DATABASE_URI=os.environ.get("DATABASE_URL", "sqlite:///aws_project.db"),
        # Several people at once: wait up to 30 s for another save to finish instead of failing.
        SQLALCHEMY_ENGINE_OPTIONS={"connect_args": {"timeout": 30}},
        # Coupa exports can be large (an 84 MB file holds ~360,000 invoices); raise with MAX_UPLOAD_MB if needed
        MAX_CONTENT_LENGTH=int(os.environ.get("MAX_UPLOAD_MB", 400)) * 1024 * 1024,
    )
    if test_config:
        app.config.update(test_config)

    db.init_app(app)
    with app.app_context():
        if db.engine.dialect.name == "sqlite":
            event.listen(db.engine, "connect", _sqlite_pragmas)
    login_manager = LoginManager(app)
    login_manager.login_view = "login"

    @login_manager.user_loader
    def load_user(user_id):
        user = db.session.get(User, int(user_id))
        return user if user and user.active else None

    with app.app_context():
        db.create_all()
        cols = [c[1] for c in db.session.execute(db.text("PRAGMA table_info(destination_lookup)")).fetchall()]
        if cols and "port" not in cols:  # databases made before the Port column
            db.session.execute(db.text("ALTER TABLE destination_lookup ADD COLUMN port VARCHAR(120) DEFAULT ''"))
            db.session.commit()
        if not db.session.get(AppSetting, "team_ports_added"):  # the team's port list, added once
            have = {r.destination.strip().upper(): r for r in DestinationLookup.query.all()}
            for cc, country, port, code in TEAM_PORTS:
                if code in have and not have[code].port:  # the team's own row is kept; only the port name is added
                    have[code].port = port
                elif code not in have:
                    db.session.add(DestinationLookup(destination=code, port=port, country_abbreviation=cc, country=country,
                                                     region=place(cc).get("region", "")))
            db.session.add(AppSetting(key="team_ports_added", value=True))
            db.session.commit()
        if not User.query.first():
            admin = User(username=os.environ.get("ADMIN_USERNAME", "admin"),
                         full_name="Administrator", role="admin")
            admin.set_password(os.environ.get("ADMIN_PASSWORD", "ChangeMe123!"))
            db.session.add(admin)
            db.session.commit()
        # The old single "pic" role becomes Associate.
        User.query.filter_by(role="pic").update({"role": "associate"})
        for t in Task.query.all():
            d = t.data or {}
            # Posting Month is now the month number, as in the tracker.
            if d.get("posting_month") in MONTHS:
                t.data = {**d, "posting_month": str(MONTHS.index(d["posting_month"]) + 1)}
                d = t.data or {}
            # Mode is Air / Land / Sea and Tango Module uses the five module names (Ocean -> Sea, Road -> Land).
            fix = {}
            if d.get("mode") and norm_mode(d["mode"]) != d["mode"]:
                fix["mode"] = norm_mode(d["mode"])
            if d.get("tango_module"):
                tm = norm_tango_module(d["tango_module"], fix.get("mode") or d.get("mode", ""))
                if tm != d["tango_module"]:
                    fix["tango_module"] = tm
            fix.update({k: "" for k, v in d.items() if is_blank_marker(v)})  # "#N/A" saved earlier -> blank
            if fix:
                t.data = {**d, **fix}
        # Refresh calculated columns (BWC rule, built-in airport/country table)
        rule = db.session.get(AppSetting, "bwc_rule")
        set_bwc_rule(rule.value if rule else None)
        rule = db.session.get(AppSetting, "sla_rule")
        set_sla_rule(rule.value if rule else None)
        lookup = DestinationLookup.as_dict()
        for t in Task.query.all():
            d = dict(t.data or {})
            before = dict(d)
            apply_formulas(d, lookup)
            if d != before:
                t.data = d
        removed = remove_duplicate_stts()
        if removed:
            print(f"Removed {removed} duplicate task(s) with an STT already used by an earlier task.")
        db.session.commit()
        backup_database(app)

    @app.before_request
    def _daily_backup():  # cheap check; makes at most one copy per day while the server runs
        if app.config.get("_last_backup") != date.today():
            backup_database(app)

    register_routes(app)
    return app


def _sqlite_pragmas(dbapi_conn, _record):
    """WAL lets colleagues keep reading while someone saves; busy_timeout queues writers."""
    cur = dbapi_conn.cursor()
    cur.execute("PRAGMA journal_mode=WAL")
    cur.execute("PRAGMA busy_timeout=30000")
    cur.execute("PRAGMA synchronous=NORMAL")
    cur.close()


BACKUPS_KEPT = 30


def backup_database(app):
    """Copy the SQLite database to a backups/ folder beside it (instance/backups/) once a day (keeps the last 30 days)."""
    app.config["_last_backup"] = date.today()
    if db.engine.dialect.name != "sqlite" or app.config.get("TESTING") or not db.engine.url.database \
            or db.engine.url.database == ":memory:":
        return None
    src_path = db.engine.url.database
    if not os.path.isabs(src_path):
        src_path = os.path.join(app.instance_path, src_path)
    if not os.path.exists(src_path):
        return None
    folder = os.path.join(os.path.dirname(src_path), "backups")
    os.makedirs(folder, exist_ok=True)
    stem = os.path.splitext(os.path.basename(src_path))[0]
    target = os.path.join(folder, f"{stem}_{date.today():%Y%m%d}.db")
    if os.path.exists(target):
        return target
    try:
        src, dst = sqlite3.connect(src_path, timeout=30), sqlite3.connect(target)
        with dst:
            src.backup(dst)  # consistent copy even while people are saving
        src.close()
        dst.close()
    except sqlite3.Error as e:
        print(f"Backup failed: {e}")
        return None
    old = sorted(f for f in os.listdir(folder) if f.startswith(stem + "_") and f.endswith(".db"))
    for f in old[:-BACKUPS_KEPT]:
        os.remove(os.path.join(folder, f))
    return target


# ----------------------------------------------------------------- helpers

def admin_required():
    if not current_user.is_admin:
        abort(403)


def lead_required():
    if not current_user.is_lead:
        abort(403)


def display_value(key, value):
    if key in DATE_KEYS and str(value or "").strip().upper() in NA_VALUES:
        return "NA"
    if key in DATE_KEYS:
        try:
            return fmt_date(parse_date(value))
        except ValueError:
            return value or ""
    return "" if value is None else value


def recalc(task):
    data = dict(task.data or {})
    data["pic"] = task.pic.display_name if task.pic else ""
    apply_formulas(data, DestinationLookup.as_dict())
    task.data = data


def stt_key(value):
    """STT is the task identifier: compare without spaces or letter case."""
    return str(value or "").strip().upper()


def stt_owner(stt, exclude_id=None):
    """The task that already uses this STT (the first entered one), if any."""
    key = stt_key(stt)
    if not key:
        return None
    for t in Task.query.order_by(Task.id).all():
        if t.id != exclude_id and stt_key((t.data or {}).get("stt")) == key:
            return t
    return None


def remove_duplicate_stts():
    """Delete later tasks that repeat an STT, keeping the first entered. Returns how many were removed."""
    seen, removed = set(), 0
    for t in Task.query.order_by(Task.id).all():
        key = stt_key((t.data or {}).get("stt"))
        if not key:
            continue
        if key in seen:
            AuditLog.query.filter_by(task_id=t.id).delete()
            db.session.delete(t)
            removed += 1
        else:
            seen.add(key)
    return removed


LOCK_STATUS = "Billed - Approved"
LOCK_MESSAGE = "This task is locked because Coupa Status is Billed - Approved. Only an Admin or Team Lead can update it."


def task_locked(task, user=None):
    """Approved in Coupa: only Admin / Team Lead may change the task any more."""
    user = user or current_user
    return bool(task) and (task.data or {}).get("coupa_status") == LOCK_STATUS and not user.is_lead


def changes_since(task, seen, user):
    """Fields someone else saved on this task after `user` opened it (audit id > seen).
    Returns {field: (value the user saw, name of who changed it)}."""
    try:
        seen = int(seen)
    except (TypeError, ValueError):
        return {}
    out = {}
    for log in AuditLog.query.filter(AuditLog.task_id == task.id, AuditLog.id > seen,
                                     AuditLog.user_id != user.id).order_by(AuditLog.id):
        if log.field not in out:  # first change after opening holds the value the user saw
            out[log.field] = (log.old_value or "", log.user.display_name if log.user else "someone")
    return out


def last_audit_id(task):
    if not task or not task.id:
        return 0
    return db.session.query(db.func.max(AuditLog.id)).filter(AuditLog.task_id == task.id).scalar() or 0


def set_fields(task, values, user, stamp=True, others=None, conflicts=None, warnings=None):
    """Validate & store submitted values. Returns list of error messages.
    `others` (from changes_since) merges edits made by colleagues while this form was open:
    fields the user left as they were keep the colleague's value; fields both changed are a conflict."""
    others = others or {}
    # warnings: a list for source-file imports - a bad value there is skipped (and noted) instead of
    # stopping the whole import, so one "SBI DATE" placeholder does not block a 1,400-row report.
    if task_locked(task, user):
        return [LOCK_MESSAGE]
    data = dict(task.data or {})
    errors = []
    if "stt" in values and editable_by(FIELD_BY_KEY["stt"], user.role):
        first = stt_owner(values.get("stt"), exclude_id=task.id)
        if first:
            return [f"STT: '{values['stt'].strip()}' is already used by task #{first.id}. "
                    "STT is the identifier, so only the first entered task is kept."]
    from_import = warnings is not None
    changed = False
    # Two dates in one cell ("10/16/2026 - 10/14/2026": the country used two invoice dates) go to the
    # field and its optional second date (Country Invoicing Date 2), as our Excel output writes them.
    for key, key2 in SECOND_DATE.items():
        pair = split_date_range(values.get(key)) if key in values else None
        if pair:
            values = {k: values.get(k) for k in values.keys()}
            values[key] = pair[0].isoformat()
            if not str(values.get(key2) or "").strip():
                values[key2] = pair[1].isoformat()
    for f in FIELDS:
        key = f["key"]
        # auto fields (GBS Inv Date) are read only on the form but an import may fill them
        if key not in values or not (editable_by(f, user.role) or (f.get("auto") and from_import and user.is_lead)):
            continue
        raw = (values.get(key) or "").strip()
        if is_blank_marker(raw):  # "#N/A" from Excel: ignored by imports, blank when typed on the form
            if from_import:
                continue
            raw = ""
        if key == "stt" and str(data.get("stt") or "").strip():
            continue  # STT is the identifier: it cannot be changed once the task has one
        if f["type"] == "date" and raw.upper() in NA_VALUES:
            raw = "NA"
        elif key == "posting_month" and raw:
            names = {m.lower(): str(i + 1) for i, m in enumerate(MONTHS)} | {m[:3].lower(): str(i + 1) for i, m in enumerate(MONTHS)}
            raw = names.get(raw.lower(), raw.lstrip("0") or raw)
            if raw.endswith(".0"):
                raw = raw[:-2]
        if key == "mode" and raw:
            raw = norm_mode(raw)
        elif key == "tango_module" and raw:
            mode_now = norm_mode(values["mode"]) if "mode" in values else data.get("mode", "")
            raw = norm_tango_module(raw, mode_now)
            if mode_now and raw in MODULE_MODE and MODULE_MODE[raw] != mode_now:  # only modules of the task's Mode
                (errors if warnings is None else warnings).append(
                    f"Tango Module: '{raw}' does not match Mode {mode_now} (use {' or '.join(m for m, md in MODULE_MODE.items() if md == mode_now)})")
                continue
        if f.get("pattern") and raw and not re.fullmatch(f["pattern"], raw.removesuffix(".0")):
            (errors if warnings is None else warnings).append(f"{f['label']}: '{raw}' is not valid ({f['hint']})")
            continue
        elif f.get("pattern") and raw:
            raw = raw.removesuffix(".0")
        if f["type"] == "date" and raw and raw != "NA":
            try:
                raw = parse_date(raw).isoformat()
            except ValueError as e:
                (errors if warnings is None else warnings).append(f"{f['label']}: {e}")
                continue
        elif f["type"] == "number" and raw:
            try:
                float(raw.replace(",", ""))
                raw = raw.replace(",", "")
            except ValueError:
                (errors if warnings is None else warnings).append(f"{f['label']}: '{raw}' is not a number")
                continue
        elif f["type"] == "select" and raw and f["options"] and raw not in f["options"] and f.get("strict", True):
            (errors if warnings is None else warnings).append(f"{f['label']}: '{raw}' is not one of the allowed values")
            continue
        old = data.get(key, "") or ""
        if key in others and raw != old:
            saw, who = others[key]
            if raw == saw:
                continue  # untouched here, changed by a colleague: keep their value
            if conflicts is not None:
                conflicts.add(key)
            errors.append(f"{f['label']}: {who} changed this to '{display_value(key, old) or '(blank)'}' "
                          f"while you were editing. Your value is still in the form; save again to replace theirs.")
            continue
        if old != raw:
            db.session.add(AuditLog(task_id=task.id, user_id=user.id, field=key,
                                    old_value=old, new_value=raw))
            data[key] = raw
            changed = True
    if errors:
        return errors
    # GBS Inv Date: today when a GBS Invoice Number is entered (unless the import brought the date), cleared with it
    old_inv = str((task.data or {}).get("gbs_invoice_number") or "").strip()
    new_inv = str(data.get("gbs_invoice_number") or "").strip()
    old_date = (task.data or {}).get("gbs_inv_date") or ""
    if new_inv != old_inv and data.get("gbs_inv_date", "") == old_date:
        auto = date.today().isoformat() if new_inv else ""
        if auto != old_date:
            db.session.add(AuditLog(task_id=task.id, user_id=user.id, field="gbs_inv_date",
                                    old_value=old_date, new_value=auto))
            data["gbs_inv_date"] = auto
    if stamp and changed:  # "Updated as of" moves only when something changed; imports keep the file's date
        data["updated_as_of"] = date.today().isoformat()
    elif _safe_date(values.get("updated_as_of")):
        data["updated_as_of"] = _safe_date(values["updated_as_of"]).isoformat()
    task.data = data
    task.updated_at = datetime.utcnow()
    task.updated_by_id = user.id
    recalc(task)
    return []


def step_for_errors(errors):
    """Step holding the first field that failed validation."""
    for e in errors:
        for f in FIELDS:
            if e.startswith(f["label"] + ":"):
                return STEP_OF.get(f["key"], 0)
    return 0


def requested_step():
    try:
        return max(0, min(len(STEPS), int(request.values.get("step", 0))))
    except ValueError:
        return 0


def allocation_scope(q):
    """Limit a Task query to what the current user may allocate."""
    if current_user.is_lead:
        return q
    associates = [u.id for u in User.query.filter_by(role="associate").all()]
    return q.filter(db.or_(Task.pic_id.is_(None), Task.pic_id.in_(associates)))


def visible_tasks(scope="view"):
    q = Task.query
    if scope == "allocate":
        q = allocation_scope(q)
    elif not current_user.is_lead:
        q = q.filter(Task.pic_id == current_user.id)
    pic = request.args.get("pic", "")
    status = request.args.get("status", "")
    search = request.args.get("q", "").strip().lower()
    if (current_user.is_lead or scope == "allocate") and pic:
        q = q.filter(Task.pic_id == (None if pic == "none" else int(pic)))
    if status:
        q = q.filter(Task.status == status)
    bwc = request.args.get("bwc", "")
    wl_from, wl_to = request.args.get("wl_from", "").strip(), request.args.get("wl_to", "").strip()
    ids = request.args.get("ids", "").strip()
    if ids:  # rows currently shown by the on-screen column filters
        q = q.filter(Task.id.in_([int(i) for i in ids.split(",") if i.isdigit()]))
    tasks = q.order_by(Task.id.desc()).all()
    if search:
        tasks = [t for t in tasks if any(search in str(v).lower() for v in (t.data or {}).values())]
    for f in FIELDS:  # per-column search from the Home page, e.g. f_hawb=HAWB123
        v = request.args.get("f_" + f["key"], "").strip().lower()
        if v:
            tasks = [t for t in tasks if v in str((t.data or {}).get(f["key"], "")).lower()]
    if bwc:
        tasks = [t for t in tasks if bwc_status((t.data or {}).get("bwc")) == bwc]
    for bound, keep in ((wl_from, lambda d, b: d >= b), (wl_to, lambda d, b: d <= b)):
        if bound:
            try:
                b = parse_date(bound)
            except ValueError:
                continue
            tasks = [t for t in tasks if (d := _safe_date((t.data or {}).get("wl_date"))) and keep(d, b)]
    return tasks


def _safe_date(value):
    try:
        return parse_date(value)
    except ValueError:
        return None


def tracker_sheets(file_storage):
    """Sheets of an uploaded Excel file for the sheet picker: name, rows with data, best header-row match."""
    sheets = read_sheets(file_storage.stream, file_storage.filename)
    return [{"name": sn, "rows": len(rows), "hits": max((_header_hits(c) for _, c in rows[:30]), default=0)}
            for sn, rows in sheets]


def read_upload(file_storage, sheet=None):
    """Return list of dict rows from an uploaded tracker file (CSV, .xlsx, .xls or .xlsb).
    `sheet`: the sheet chosen on the Import page; without one, the first sheet with data."""
    name = (file_storage.filename or "").lower()
    if name.endswith(EXCEL_TYPES):
        sheets = read_sheets(file_storage.stream, file_storage.filename)
        if sheet:
            rows = next((r for sn, r in sheets if sn == sheet), None)
            if rows is None:
                raise ValueError(f'there is no sheet named "{sheet}" in this file')
        else:
            rows = next((r for _, r in sheets if r), [])
        rows = [cells for _, cells in rows]
        # The header row is the one with the most tracker column names (our export has a blank first row).
        best = max(range(min(30, len(rows))), key=lambda i: _header_hits(rows[i]), default=0)
        rows = rows[best:]
        if not rows:
            return []
        headers = [str(h or "").strip() for h in rows[0]]
        whole = lambda v: int(v) if isinstance(v, float) and v.is_integer() else v  # 70297011544473.0 -> 70297011544473
        return [dict(zip(headers, map(whole, r))) for r in rows[1:] if any(c not in (None, "") for c in r)]
    text = file_storage.read().decode("utf-8-sig")
    return list(csv.DictReader(io.StringIO(text)))


def _clean_uploads(folder, max_age_hours=24):
    """Remove preview uploads nobody applied."""
    if not os.path.isdir(folder):
        return
    cutoff = datetime.now().timestamp() - max_age_hours * 3600
    for name in os.listdir(folder):
        path = os.path.join(folder, name)
        if os.path.isdir(path) and os.path.getmtime(path) < cutoff:
            shutil.rmtree(path, ignore_errors=True)


def _norm(s):
    return " ".join(str(s or "").replace("\n", " ").split()).lower()


HEADER_MAP = {}
for _f in FIELDS:
    HEADER_MAP[_norm(_f["label"])] = _f["key"]
    HEADER_MAP[_norm(_f["key"])] = _f["key"]
HEADER_MAP["file type"] = "file_type"
for _f in FIELDS:  # headers exactly as written in the tracker / our Excel output
    HEADER_MAP[_norm(sheet_header(_f))] = _f["key"]
HEADER_MAP["billing window close date"] = "bwc_date"


def _header_hits(row):
    return sum(1 for c in row if _norm(c) in HEADER_MAP)


# ------------------------------------------------------------------ routes

def register_routes(app):

    @app.context_processor
    def inject():
        if "csrf" not in session:
            session["csrf"] = secrets.token_hex(16)
        return {"csrf_token": session["csrf"], "GROUPS": GROUPS, "FIELDS": FIELDS,
                "FIELD_BY_KEY": FIELD_BY_KEY, "LIST_COLUMNS": LIST_COLUMNS,
                "STATUSES": STATUSES, "display_value": display_value,
                "editable_by": editable_by, "bwc_status": bwc_status,
                "SLA_ALERT": SLA_ALERT, "SLA_LEVELS": SLA_LEVELS, "REQUIRED_NOTE": REQUIRED_NOTE,
                "ERROR_CODES": ERROR_CODES, "MODULE_MODE": MODULE_MODE,
                "STEPS": STEPS, "readonly_note": readonly_note, "task_locked": task_locked, "LOCK_STATUS": LOCK_STATUS, "ROLES": ROLES, "year": date.today().year, "today_str": fmt_date(date.today()),
                "logo_url": _logo_url(app)}

    @app.before_request
    def _touch_presence():
        """Mark the signed-in user as online (written at most once a minute)."""
        if request.endpoint == "static" or not current_user.is_authenticated:
            return
        now = datetime.utcnow()
        p = db.session.get(Presence, current_user.id)
        if p is None:
            db.session.add(Presence(user_id=current_user.id, last_seen=now))
        elif (now - p.last_seen).total_seconds() < 60:
            return
        else:
            p.last_seen = now
        db.session.commit()

    @app.route("/ping")
    @login_required
    def ping():  # open pages call this every few minutes so the person stays "online"
        return ("", 204)

    @app.before_request
    def csrf_protect():
        if request.method == "POST" and not app.config.get("TESTING_NO_CSRF"):
            if request.form.get("csrf") != session.get("csrf"):
                abort(400, "Invalid form token - please reload the page and try again.")

    # ---- auth
    @app.route("/login", methods=["GET", "POST"])
    def login():
        if current_user.is_authenticated:
            return redirect(url_for("home"))
        if request.method == "POST":
            user = User.query.filter_by(username=request.form.get("username", "").strip()).first()
            if user and user.active and user.check_password(request.form.get("password", "")):
                login_user(user, remember=bool(request.form.get("remember")))
                return redirect(request.args.get("next") if (request.args.get("next") or "").startswith("/") else url_for("home"))
            flash("Invalid username or password.", "error")
        return render_template("login.html")

    @app.route("/forgot-password")
    def forgot_password():
        return render_template("forgot.html")

    @app.route("/logout")
    @login_required
    def logout():
        Presence.query.filter_by(user_id=current_user.id).delete()
        db.session.commit()
        logout_user()
        return redirect(url_for("login"))

    @app.route("/password", methods=["GET", "POST"])
    @login_required
    def change_password():
        if request.method == "POST":
            if not current_user.check_password(request.form.get("current", "")):
                flash("Current password is incorrect.", "error")
            elif len(request.form.get("new", "")) < 8:
                flash("New password must be at least 8 characters.", "error")
            elif request.form.get("new") != request.form.get("confirm"):
                flash("New passwords do not match.", "error")
            else:
                current_user.set_password(request.form["new"])
                db.session.commit()
                flash("Password changed.", "success")
                return redirect(url_for("home"))
        return render_template("password.html")

    # ---- dashboard / tasks
    @app.route("/")
    @login_required
    def home():
        mine = Task.query if current_user.is_lead else Task.query.filter(Task.pic_id == current_user.id)
        scope = mine.all()
        soon = sorted((t for t in scope if bwc_status((t.data or {}).get("bwc")) == "Closing within 7 days"),
                      key=lambda t: t.data.get("bwc"))
        overdue = [t for t in scope if t.status != "Completed" and bwc_status((t.data or {}).get("bwc")) == "Closed"]
        activity = (AuditLog.query.join(Task, AuditLog.task_id == Task.id)
                    .filter(True if current_user.is_lead else Task.pic_id == current_user.id)
                    .order_by(AuditLog.at.desc()).limit(8).all())
        latest = mine.order_by(Task.updated_at.desc()).limit(6).all()
        pics = User.query.filter_by(active=True).order_by(User.full_name).all()
        lookup = {k: v for k, v in DestinationLookup.as_dict().items()}
        banners = [a for a in Announcement.query.order_by(Announcement.created_at.desc()).all() if a.live][:3]
        return render_template("home.html", soon=soon, overdue=overdue, activity=activity, latest=latest,
                               pics=pics, lookup=lookup, coupa=COUPA_STATUSES, banners=banners)

    @app.route("/announcements", methods=["GET", "POST"])
    @login_required
    def announcements():
        lead_required()
        if request.method == "POST":
            action = request.form.get("action")
            if action == "create":
                title = request.form.get("title", "").strip()
                until_raw = request.form.get("until", "").strip()
                try:
                    until = parse_date(until_raw) if until_raw else None
                except ValueError as e:
                    flash(f"Show until: {e}", "error")
                    return redirect(url_for("announcements"))
                link = request.form.get("link", "").strip()
                if link and not link.startswith(("http://", "https://", "/")):
                    link = "https://" + link
                if not title:
                    flash("A title is required.", "error")
                else:
                    tone = request.form.get("tone")
                    db.session.add(Announcement(title=title[:120], body=request.form.get("body", "").strip()[:300],
                                                link=link[:500], tone=tone if tone in Announcement.TONES else "navy",
                                                until=until, created_by_id=current_user.id))
                    db.session.commit()
                    flash("Announcement published on the Home page.", "success")
            else:
                a = db.get_or_404(Announcement, int(request.form.get("id", 0)))
                if action == "toggle":
                    a.active = not a.active
                    flash(f"Announcement {'shown' if a.active else 'hidden'}.", "success")
                elif action == "delete":
                    db.session.delete(a)
                    flash("Announcement deleted.", "success")
                db.session.commit()
            return redirect(url_for("announcements"))
        items = Announcement.query.order_by(Announcement.created_at.desc()).all()
        return render_template("announcements.html", items=items, tones=Announcement.TONES)

    @app.route("/tasks")
    @login_required
    def dashboard():
        tasks = visible_tasks()
        pics = User.query.filter_by(active=True).order_by(User.full_name).all()
        summary = []
        if current_user.is_lead:
            for u in pics:
                mine = Task.query.filter_by(pic_id=u.id)
                if u.is_lead and not mine.count():
                    continue  # leads only appear when they hold tasks themselves
                summary.append({"user": u, **{s: mine.filter_by(status=s).count() for s in STATUSES[1:]}})
        unassigned = Task.query.filter_by(pic_id=None).count()
        filtered = any(v for k, v in request.args.items())
        scope = Task.query.all() if current_user.is_lead else Task.query.filter_by(pic_id=current_user.id).all()
        counts = {st: sum(1 for t in scope if t.status == st) for st in STATUSES}
        counts["urgent"] = sum(1 for t in scope if bwc_status((t.data or {}).get("bwc")) in ("Closed", "Closing within 7 days"))
        max_load = max([sum(r[s] for s in STATUSES[1:]) for r in summary] + [1])
        return render_template("dashboard.html", tasks=tasks, pics=pics, summary=summary,
                               unassigned=unassigned, counts=counts, max_load=max_load,
                               filtered=filtered)

    @app.route("/tasks/new", methods=["GET", "POST"])
    @login_required
    def new_task():
        lead_required()
        task = Task(data={}, status="Unassigned")
        if request.method == "POST":
            db.session.add(task)
            db.session.flush()
            errors = set_fields(task, request.form, current_user)
            if errors:
                db.session.rollback()
                for e in errors:
                    flash(e, "error")
                return render_template("task.html", task=None, form=request.form,
                                       cur_step=step_for_errors(errors))
            db.session.commit()
            flash(f"Task #{task.id} created.", "success")
            return redirect(url_for("edit_task", task_id=task.id, step=requested_step()))
        return render_template("task.html", task=None, form={}, cur_step=0)

    @app.route("/tasks/<int:task_id>", methods=["GET", "POST"])
    @login_required
    def edit_task(task_id):
        task = db.get_or_404(Task, task_id)
        if not current_user.is_lead and task.pic_id != current_user.id:
            abort(403)
        if request.method == "POST":
            if task_locked(task):
                flash(LOCK_MESSAGE, "error")
                return redirect(url_for("edit_task", task_id=task.id))
            others = changes_since(task, request.form.get("seen"), current_user)
            conflicts = set()
            errors = set_fields(task, request.form, current_user, others=others, conflicts=conflicts)
            new_status = request.form.get("status")
            if "status" in others and new_status == others["status"][0]:
                new_status = task.status  # a colleague changed the status; this form did not
            if new_status in STATUSES[1:] and task.pic_id and new_status != task.status:
                db.session.add(AuditLog(task_id=task.id, user_id=current_user.id, field="status",
                                        old_value=task.status, new_value=new_status))
                task.status = new_status
            # Mandatory fields: checked on the final Save (and when the task is marked Completed).
            # "Save progress" keeps a half-done task and lists what is still needed.
            missing = [] if errors else missing_required(task.data or {})
            mine = [f for f in missing if editable_by(f, current_user.role)]
            others_missing = [f for f in missing if f not in mine]
            finishing = request.form.get("finish") == "1" or task.status == "Completed"
            if finishing and mine:
                errors = [f"{f['label']}: {REQUIRED_NOTE[f['required']]}." for f in mine]
            if errors:
                db.session.rollback()
                for e in errors:
                    flash(e, "error")
                history = AuditLog.query.filter_by(task_id=task.id).order_by(AuditLog.at.desc()).limit(50).all()
                # show colleagues' saved values for fields this person did not change
                form = {k: v for k, v in request.form.items() if k not in others or k in conflicts}
                return render_template("task.html", task=task, form=form, history=history,
                                       cur_step=step_for_errors(errors), seen=last_audit_id(task))
            db.session.commit()
            merged = sorted({FIELD_BY_KEY[k]["label"] if k in FIELD_BY_KEY else k.title() for k in others})
            if merged:
                who = ", ".join(sorted({w for _, w in others.values()}))
                flash(f"Saved. {who} also updated this task while you had it open; their changes to "
                      f"{', '.join(merged)} were kept.", "success")
            else:
                flash("Saved.", "success")
            if mine:
                flash("Saved as work in progress. Still required before the final Save: "
                      + ", ".join(f["label"] for f in mine) + ".", "warn")
            if others_missing:
                flash("Still missing (filled from the reports, or by an Admin / Team Lead): "
                      + ", ".join(f["label"] for f in others_missing) + ".", "warn")
            return redirect(url_for("edit_task", task_id=task.id, step=requested_step()))
        history = AuditLog.query.filter_by(task_id=task.id).order_by(AuditLog.at.desc()).limit(50).all()
        return render_template("task.html", task=task, form=None, history=history,
                               cur_step=requested_step(), seen=last_audit_id(task))

    @app.route("/tasks/<int:task_id>/delete", methods=["POST"])
    @login_required
    def delete_task(task_id):
        admin_required()
        task = db.get_or_404(Task, task_id)
        AuditLog.query.filter_by(task_id=task.id).delete()
        db.session.delete(task)
        db.session.commit()
        flash(f"Task #{task_id} deleted.", "success")
        return redirect(url_for("dashboard"))

    # ---- allocation
    @app.route("/allocate", methods=["GET", "POST"])
    @login_required
    def allocate():
        if not current_user.can_allocate:
            abort(403)
        pics = current_user.allocate_targets()
        if request.method == "POST":
            ids = [int(i) for i in request.form.getlist("task_ids")]
            mode = request.form.get("mode") or ("manual" if "pic_id" in request.form else "random")
            wl_raw = request.form.get("wl_date", "").strip()
            try:
                wl = parse_date(wl_raw) if wl_raw else date.today()
            except ValueError as e:
                flash(str(e), "error")
                return redirect(url_for("allocate", **request.args))

            def assign(t, pic):
                old_pic = t.pic.display_name if t.pic else ""
                t.pic_id = pic.id if pic else None
                t.status = ("Open" if t.status in ("Unassigned", "Completed") or not t.status else t.status) if pic else "Unassigned"
                data = dict(t.data or {})
                data["wl_date"] = wl.isoformat() if pic else ""
                t.data = data
                db.session.flush()
                db.session.refresh(t)
                recalc(t)
                db.session.add(AuditLog(task_id=t.id, user_id=current_user.id, field="pic",
                                        old_value=old_pic, new_value=pic.display_name if pic else ""))

            if mode == "random":
                # Main way: share tasks at random, evenly, between the people picked (online by default).
                people = [u for u in pics if str(u.id) in request.form.getlist("people")]
                if not people:
                    flash("Pick at least one person for the random allocation.", "error")
                    return redirect(url_for("allocate", **request.args))
                if ids:  # ticked tasks
                    pool = allocation_scope(Task.query.filter(Task.id.in_(ids))).all()
                    if len(pool) != len(set(ids)):
                        abort(403)
                else:    # nothing ticked: every unassigned task in the list (current filters)
                    pool = [t for t in visible_tasks("allocate") if t.pic_id is None]
                if not pool:
                    flash("There are no unassigned tasks to allocate. Tick tasks to re-allocate them.", "error")
                    return redirect(url_for("allocate", **request.args))
                random.shuffle(pool)
                load = {u.id: 0 for u in people}
                share = {u.id: 0 for u in people}
                for t in pool:  # next task goes to whoever has the fewest in this round (ties at random)
                    low = min(load.values())
                    pic = random.choice([u for u in people if load[u.id] == low])
                    load[pic.id] += 1
                    share[pic.id] += 1
                    assign(t, pic)
                db.session.commit()
                split = ", ".join(f"{u.display_name} {share[u.id]}" for u in people if share[u.id])
                flash(f"{len(pool)} task(s) allocated at random: {split}.", "success")
                return redirect(url_for("allocate", **request.args))

            # Manual assignment (secondary): ticked tasks to one chosen PIC, or unassign them.
            if not ids:
                flash("Tick at least one task to assign it manually.", "error")
                return redirect(url_for("allocate", **request.args))
            pic_id = request.form.get("pic_id")
            pic = db.session.get(User, int(pic_id)) if pic_id else None
            if pic and pic not in pics:
                abort(403)
            allowed = allocation_scope(Task.query.filter(Task.id.in_(ids))).all()
            if len(allowed) != len(set(ids)):
                abort(403)
            for t in allowed:
                assign(t, pic)
            db.session.commit()
            flash(f"{len(ids)} task(s) {'allocated to ' + pic.display_name if pic else 'unassigned'}.", "success")
            return redirect(url_for("allocate", **request.args))
        tasks = visible_tasks("allocate")
        online = online_ids()
        seen = last_seen_by_user()
        people = sorted(pics, key=lambda u: (u.id not in online, u.display_name.lower()))
        return render_template("allocate.html", tasks=tasks, pics=pics, people=people, online=online, seen=seen,
                               unassigned=sum(1 for t in tasks if t.pic_id is None), ONLINE_MINUTES=ONLINE_MINUTES)

    # ---- import / export
    @app.route("/import", methods=["GET", "POST"])
    @login_required
    def import_tasks():
        lead_required()
        if request.method == "POST":
            f = request.files.get("file")
            if not f or not f.filename:
                flash("Choose a CSV or Excel file.", "error")
                return redirect(url_for("import_tasks"))
            try:
                rows = read_upload(f, request.form.get("sheet", "").strip() or None)
            except Exception as e:  # noqa: BLE001 - show any parse error to the user
                flash(f"Could not read file: {e}", "error")
                return redirect(url_for("import_tasks"))
            # Template changes: columns the previous tracker file had that this one doesn't, and headers not recognised
            heads = [str(h).strip() for h in (rows[0].keys() if rows else []) if str(h or "").strip()]
            found = {HEADER_MAP[_norm(h)] for h in heads if HEADER_MAP.get(_norm(h))}
            unknown_heads = [h for h in heads if not HEADER_MAP.get(_norm(h))]
            prev = db.session.get(SourceHeaders, "tracker")
            had = set(prev.keys if prev else [])
            gone = [f["label"] for f in FIELDS if f["key"] in had and f["key"] not in found]  # in tracker order
            template_notes = []
            if gone:
                template_notes.append("Not in this file (the previous tracker file had them, so they were not imported): "
                                      + ", ".join(gone) + ".")
            if unknown_heads:
                template_notes.append("Columns not recognised and ignored: " + ", ".join(unknown_heads[:30])
                                      + (" …" if len(unknown_heads) > 30 else "")
                                      + ". If one was renamed, give it the tracker column name and upload again.")
            match_on = request.form.get("match_on", "")  # update existing tasks by this key
            created = updated = skipped = 0
            errors = []
            for n, row in enumerate(rows, start=2):
                values = {}
                for header, val in row.items():
                    key = HEADER_MAP.get(_norm(header))
                    if key and val not in (None, "") and not is_blank_marker(val):  # "#N/A" = empty cell
                        values[key] = fmt_date(val) if isinstance(val, (date, datetime)) else str(val).strip()
                if not values:
                    continue
                task = None
                if match_on and values.get(match_on):
                    task = next((t for t in Task.query.all() if (t.data or {}).get(match_on) == values[match_on]), None)
                # STT is the identifier: a row whose STT is already used by another task is a duplicate.
                # The first entered task is kept and the duplicate row is left out.
                if values.get("stt") and stt_owner(values["stt"], exclude_id=task.id if task else None):
                    skipped += 1
                    continue
                if task is None:
                    task = Task(data={}, status="Unassigned")
                    db.session.add(task)
                    db.session.flush()
                    created += 1
                else:
                    updated += 1
                row_errors = set_fields(task, values, current_user, stamp="updated_as_of" not in values)
                errors += [f"Row {n}: {e}" for e in row_errors]
                pic_name = values.get("pic", "").strip().lower()
                if pic_name and not row_errors:  # PIC column: assign if it names a user
                    who = next((u for u in User.query.filter_by(active=True).all()
                                if pic_name in (u.username.lower(), u.display_name.lower(), u.display_name.split(" ")[0].lower())), None)
                    if who and task.pic_id != who.id:
                        task.pic_id = who.id
                        if task.status == "Unassigned":
                            task.status = "Open"
                        wl = _safe_date(values.get("wl_date")) or date.today()
                        task.data = {**(task.data or {}), "wl_date": wl.isoformat()}
                        db.session.flush()
                        db.session.refresh(task)
                        recalc(task)
            for note in template_notes:
                flash(note, "warn")
            if errors:
                db.session.rollback()
                for e in errors[:20]:
                    flash(e, "error")
                flash("Nothing was imported - fix the rows above and upload again.", "error")
            else:
                row = prev or SourceHeaders(source="tracker")
                row.keys = sorted(found)
                db.session.add(row)
                db.session.commit()
                flash(f"Import done: {created} created, {updated} updated"
                      + (f", {skipped} duplicate STT row(s) left out (the first entered is kept)." if skipped else "."),
                      "success")
                return redirect(url_for("allocate"))
        return render_template("import.html", sources=SOURCES, ct_skipped=BILLING_CT_SKIPPED,
                               coupa_update=COUPA_UPDATE, coupa_fill=COUPA_FILL)

    @app.route("/import/sheets", methods=["POST"])
    @login_required
    def import_sheets():
        """Sheet names of the tracker file picked on the Import page, so the user chooses one before importing."""
        lead_required()
        f = request.files.get("file")
        if not f or not f.filename.lower().endswith(EXCEL_TYPES):
            return jsonify({"sheets": []})
        try:
            return jsonify({"sheets": tracker_sheets(f)})
        except Exception as e:  # noqa: BLE001 - shown next to the file box
            return jsonify({"error": f"Could not read file: {e}"})

    # ---- source files: Tango landing page, Coupa report, Billing CT report
    def _uploads_dir(token=""):
        return os.path.join(app.instance_path, "uploads", token)

    def _load_sources(token):
        """The rows read at preview time (saved beside the upload), so Apply does not read the files again."""
        with open(os.path.join(_uploads_dir(token), "parsed.pickle"), "rb") as fh:
            return pickle.load(fh)  # written by import_sources below, in this app's own folder

    def _run_sources(files):
        return run_import(files, current_user, {"Task": Task, "db": db, "set_fields": set_fields,
                                                "coupa_options": COUPA_STATUSES})

    def _add_source(files, names, kind, sheets, filename):
        """Rows of one report (only the columns the import uses) plus its header keys for template-change notes."""
        files[kind] = rows_from_sheets(sheets, SOURCES[kind]["needs"], used_columns(kind))
        heads = header_keys(sheets, kind)
        files.setdefault("_auto", {})[kind] = []
        files.setdefault("_heads", {})[kind] = heads
        files.setdefault("_missing", {})[kind] = missing = missing_columns(heads, kind, _last_headers().get(kind))
        files.setdefault("_absent", {})[kind] = [c for c in absent_columns(heads, kind) if c not in missing]
        names[kind] = filename

    def _preview(files, names, token):
        folder = _uploads_dir(token)
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "parsed.pickle"), "wb") as fh:
            pickle.dump(files, fh)
        reports, changes, new_ids = _run_sources(files)
        new_tasks = [db.session.get(Task, i) for i in new_ids[:200]]
        page = render_template("import_preview.html", reports=reports, changes=changes[:300],
                               change_count=len(changes), new_tasks=new_tasks, new_count=len(new_ids),
                               token=token, names=names)
        db.session.rollback()  # preview only - nothing is saved until Apply
        return page

    def _match_page(token, pending, picks=None):
        """Ask which file column holds each column the import could not find by name (every import)."""
        boxes = []
        for kind, (filename, sheets) in pending.items():
            cands = header_rows(sheets, kind)
            pick = (picks or {}).get(kind)
            cand = next((c for c in cands if pick and (c[0], c[1]) == pick), cands[0] if cands else None)
            headers = cand[4] if cand else []
            guess = guess_columns(kind, headers)
            below = [cells for _, cells in sheets[cand[0]][1][cand[1] + 1:cand[1] + 6]] if cand else []
            examples = [next((cell_text(r[i]) for r in below if i < len(r) and cell_text(r[i])), "")[:24]
                        for i in range(len(headers))]
            needs_found = sum(1 for n in SOURCES[kind]["needs"] if guess.get(n) is not None)
            ask = set(ask_columns(kind, headers))
            boxes.append({"kind": kind, "label": SOURCES[kind]["label"], "filename": filename, "cands": cands,
                          "cand": cand, "headers": headers, "examples": examples, "seen": seen(sheets),
                          "empty": [(n, (getattr(sheets, "notes", None) or {}).get(n)) for n, rows in sheets
                                    if not rows and (getattr(sheets, "notes", None) or {}).get(n)],
                          "wrong": needs_found == 0,
                          "cols": [(name, hkey_(name), FIELD_BY_KEY[field]["label"] if field in FIELD_BY_KEY else None,
                                    need, guess.get(name)) for name, field, need, _ in column_list(kind) if name in ask],
                          "found": len(column_list(kind)) - len(ask)})
        return render_template("import_match.html", token=token, boxes=boxes)

    @app.route("/import/sources", methods=["POST"])
    @login_required
    def import_sources():
        lead_required()
        _load_aliases()
        _clean_uploads(_uploads_dir())
        token = secrets.token_hex(8)
        files, problems, names, pending = {}, [], {}, {}
        filled = {k for k in SOURCES if request.files.get(k) and request.files[k].filename}
        for kind, src in SOURCES.items():
            f = request.files.get(kind)
            if not f or not f.filename:
                continue
            ext = os.path.splitext(f.filename.lower())[1]
            if ext not in (".xlsx", ".xlsm", ".xls", ".xlsb", ".csv"):
                problems.append(f"{src['label']}: use an Excel (.xlsx, .xls, .xlsb) or CSV file.")
                continue
            try:
                sheets = read_sheets(f.stream, f.filename)  # each file is read once
            except Exception as e:  # noqa: BLE001 - show any read problem to the user
                problems.append(f"{src['label']} ({f.filename}): " + (str(e) if isinstance(e, ValueError)
                                                                      else f"could not read the file ({e})") + ".")
                continue
            target = kind
            if not find_header(sheets, src["needs"]):
                other = detect_source(sheets)
                if other and other != kind and other not in files and other not in filled:
                    target = other  # a file put in the wrong box: read it as the report it is
                    flash(f"{f.filename} looks like the {SOURCES[other]['label']}, so it was read as that.", "success")
            found = find_header(sheets, SOURCES[target]["needs"])
            if found:
                si, i, _ = found
                if ask_columns(target, [cell_text(c) for c in sheets[si][1][i][1]]):
                    pending[target] = (f.filename, sheets)  # some columns not found by name: ask first
                    continue
            else:
                if any(rows for _, rows in sheets):
                    pending[target] = (f.filename, sheets)  # a new template: ask which column is which
                else:
                    problems.append(f"{src['label']} ({f.filename}): no data was found in the file. "
                                    f"What the import saw: {seen(sheets)}.")
                continue
            _add_source(files, names, target, sheets, f.filename)
        if problems or not (files or pending):
            for p in problems or ["Choose at least one file: Tango landing page, Coupa report or Billing CT report."]:
                flash(p, "error")
            return redirect(url_for("import_tasks"))
        if pending:
            folder = _uploads_dir(token)
            os.makedirs(folder, exist_ok=True)
            with open(os.path.join(folder, "pending.pickle"), "wb") as fh:
                pickle.dump({"files": files, "names": names, "pending": pending}, fh)
            return _match_page(token, pending)
        return _preview(files, names, token)

    @app.route("/import/sources/match", methods=["POST"])
    @login_required
    def import_sources_match():
        """Save the columns picked for a new template as other names (Column names page), then preview."""
        lead_required()
        _load_aliases()
        token = request.form.get("token", "")
        path = os.path.join(_uploads_dir(token), "pending.pickle")
        if not re.fullmatch(r"[0-9a-f]{16}", token) or not os.path.exists(path):
            flash("This upload has expired - choose the files again.", "error")
            return redirect(url_for("import_tasks"))
        with open(path, "rb") as fh:
            saved = pickle.load(fh)  # written by import_sources above, in this app's own folder
        pending, picks = saved["pending"], {}
        for kind in pending:
            try:
                picks[kind] = tuple(int(x) for x in request.form.get(f"row_{kind}", "").split(":"))
            except ValueError:
                pass
        if request.form.get("action") == "show":  # another header row was chosen: show its columns
            return _match_page(token, pending, picks)
        errors, added = [], 0
        for kind, (filename, sheets) in pending.items():
            cands = header_rows(sheets, kind)
            cand = next((c for c in cands if (c[0], c[1]) == picks.get(kind)), cands[0] if cands else None)
            headers = cand[4] if cand else []
            ask, chosen = set(ask_columns(kind, headers)), {}
            for name, field, need, _ in column_list(kind):
                if name not in ask:
                    continue  # found in the file by its name
                raw = request.form.get(f"col_{kind}_{hkey_(name)}", "")
                if raw.isdigit() and int(raw) < len(headers) and headers[int(raw)]:
                    chosen[name] = headers[int(raw)]
                elif need:
                    errors.append(f"{SOURCES[kind]['label']}: choose the column for {nice_name(name)}.")
            aliases = HEADER_ALIASES.get(kind, {})
            in_use = {aliases.get(hkey_(h), hkey_(h)) for h in headers if hkey_(h)} & {
                hkey_(n) for name, _, _, others in column_list(kind) if name not in ask for n in [name, *others]}
            picked = [hkey_(h) for h in chosen.values()]
            if len(set(picked)) < len(picked) or any(aliases.get(k, k) in in_use for k in picked):
                errors.append(f"{SOURCES[kind]['label']}: each file column can be used for one tool column only.")
            if errors:
                continue
            for name, header in chosen.items():
                if hkey_(header) == hkey_(name):
                    continue
                ColumnAlias.query.filter_by(source=kind, canonical=name).filter(
                    db.func.lower(ColumnAlias.alias) == header.lower()).delete(synchronize_session=False)
                db.session.add(ColumnAlias(source=kind, canonical=name, alias=header, created_by_id=current_user.id))
                added += 1
        if errors:
            for e in errors:
                flash(e, "error")
            return _match_page(token, pending, picks)
        db.session.commit()
        _load_aliases()
        files, names = saved["files"], saved["names"]
        for kind, (filename, sheets) in pending.items():
            try:
                _add_source(files, names, kind, sheets, filename)
            except ValueError as e:
                flash(f"{SOURCES[kind]['label']} ({filename}): {e}", "error")
                return redirect(url_for("import_tasks"))
        os.remove(path)
        if added:
            flash(f"{added} column name(s) saved for the new template (see Import > Column names). "
                  "Files in this template are recognised from now on.", "success")
        return _preview(files, names, token)

    def _last_headers():
        """Header keys of the last applied file of each report, to spot template changes."""
        return {h.source: h.keys or [] for h in SourceHeaders.query.all()}

    def _load_aliases():
        set_aliases([(a.source, a.canonical, a.alias) for a in ColumnAlias.query.all()])

    app.jinja_env.filters["nice"] = nice_name

    @app.route("/import/columns", methods=["GET", "POST"])
    @login_required
    def import_columns():
        """Admin / Team Lead: other names for report columns, for when a report template changes."""
        lead_required()
        if request.method == "POST":
            kind = request.form.get("source", "")
            if kind not in SOURCES:
                abort(400)
            built_in = {hkey_(h): h for h, _, _, _ in column_list(kind)}
            ColumnAlias.query.filter_by(source=kind).delete()
            added = 0
            for key, canonical in built_in.items():
                for alias in re.split(r"[,\n;]", request.form.get("alias_" + key, "")):
                    alias = " ".join(alias.split())
                    if alias and hkey_(alias) != key:
                        db.session.add(ColumnAlias(source=kind, canonical=canonical, alias=alias,
                                                   created_by_id=current_user.id))
                        added += 1
            db.session.commit()
            flash(f"{SOURCES[kind]['label']}: {added} other column name(s) saved. They are used from the next import.",
                  "success")
            return redirect(url_for("import_columns") + "#" + kind)
        saved = {}
        for a in ColumnAlias.query.order_by(ColumnAlias.id).all():
            saved.setdefault((a.source, hkey_(a.canonical)), []).append(a.alias)
        field_labels = {f["key"]: f["label"] for f in FIELDS}
        groups = [(kind, src, [(h, hkey_(h), field_labels.get(field, field) if field else None, match,
                                ", ".join(saved.get((kind, hkey_(h)), [])), others)
                               for h, field, match, others in column_list(kind)])
                  for kind, src in SOURCES.items()]
        return render_template("import_columns.html", groups=groups)

    @app.route("/import/sources/apply", methods=["POST"])
    @login_required
    def import_sources_apply():
        lead_required()
        token = request.form.get("token", "")
        if not re.fullmatch(r"[0-9a-f]{16}", token) or not os.path.exists(os.path.join(_uploads_dir(token), "parsed.pickle")):
            flash("This preview has expired - upload the files again.", "error")
            return redirect(url_for("import_tasks"))
        _load_aliases()
        files = _load_sources(token)
        reports, changes, new_ids = _run_sources(files)
        db.session.commit()
        for kind, keys in (files.get("_heads") or {}).items():
            row = db.session.get(SourceHeaders, kind) or SourceHeaders(source=kind)
            row.keys = keys
            db.session.add(row)
        db.session.commit()
        shutil.rmtree(_uploads_dir(token), ignore_errors=True)
        for r in reports:
            left = sum(1 for n, _ in r.notes if n is not None)
            flash(f"{r.label}: {r.created} new task(s), {r.updated} updated, {r.unchanged} already up to date"
                  + (f", {left} row(s) left out" if left else "") + ".", "success")
        return redirect(url_for("allocate") if new_ids else url_for("dashboard"))

    @app.route("/import/template")
    @login_required
    def import_template():
        lead_required()
        wb = Workbook()
        wb.active.title = "Sheet1"
        write_tracker_sheet(wb.active, [])
        out = io.BytesIO()
        wb.save(out)
        out.seek(0)
        return send_file(out, as_attachment=True, download_name="aws_project_import_template.xlsx",
                         mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

    @app.route("/reports")
    @login_required
    def reports():
        pics = User.query.filter_by(active=True).order_by(User.full_name).all()
        tasks = visible_tasks() if request.args.get("run") else None
        return render_template("reports.html", pics=pics, tasks=tasks)

    @app.route("/export")
    @login_required
    def export():
        tasks = sorted(visible_tasks(), key=lambda t: t.id)  # oldest first, like the tracker
        if request.args.get("format") == "csv":
            buf = io.StringIO()
            w = csv.writer(buf)
            w.writerow([sheet_header(f) for f in SHEET_FIELDS])
            for t in tasks:
                d = t.data or {}
                w.writerow([date_pair_text(d.get(f["key"]), d.get(SECOND_DATE[f["key"]])) if f["key"] in SECOND_DATE
                            else display_value(f["key"], d.get(f["key"])) for f in SHEET_FIELDS])
            return send_file(io.BytesIO(buf.getvalue().encode("utf-8-sig")), mimetype="text/csv", as_attachment=True,
                             download_name=f"aws_project_{date.today():%Y%m%d}.csv")
        wb = Workbook()
        ws = wb.active
        ws.title = "Sheet1"
        write_tracker_sheet(ws, tasks)
        out = io.BytesIO()
        wb.save(out)
        out.seek(0)
        return send_file(out, as_attachment=True,
                         download_name=f"aws_project_{date.today():%Y%m%d}.xlsx",
                         mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

    # ---- users
    @app.route("/users", methods=["GET", "POST"])
    @login_required
    def users():
        admin_required()
        if request.method == "POST":
            action = request.form.get("action")
            if action == "create":
                username = request.form.get("username", "").strip()
                pw = request.form.get("password", "")
                if not username or len(pw) < 8:
                    flash("Username is required and password must be at least 8 characters.", "error")
                elif User.query.filter_by(username=username).first():
                    flash("That username already exists.", "error")
                else:
                    role = request.form.get("role")
                    u = User(username=username, full_name=request.form.get("full_name", "").strip(),
                             role=role if role in ROLES else "associate")
                    u.set_password(pw)
                    db.session.add(u)
                    db.session.commit()
                    flash(f"User {username} created.", "success")
            else:
                u = db.get_or_404(User, int(request.form.get("user_id", 0)))
                if action == "toggle" and u.id != current_user.id:
                    u.active = not u.active
                elif action == "role" and u.id != current_user.id and request.form.get("role") in ROLES:
                    u.role = request.form["role"]
                    flash(f"{u.display_name} is now {u.role_label}.", "success")
                elif action == "reset":
                    pw = request.form.get("password", "")
                    if len(pw) < 8:
                        flash("Password must be at least 8 characters.", "error")
                        return redirect(url_for("users"))
                    u.set_password(pw)
                    flash(f"Password reset for {u.username}.", "success")
                db.session.commit()
            return redirect(url_for("users"))
        return render_template("users.html", users=User.query.order_by(User.username).all())

    # ---- location lookup (origin and destination)
    @app.route("/lookups/find")
    @login_required
    def lookup_find():
        q = request.args.get("q", "")
        return jsonify(find_location(q, DestinationLookup.as_dict()) or {})

    @app.route("/lookups", methods=["GET", "POST"])
    @login_required
    def lookups():
        admin_required()
        if request.method == "POST":
            if request.form.get("action") == "delete":
                row = db.get_or_404(DestinationLookup, int(request.form["id"]))
                db.session.delete(row)
            else:
                dest = request.form.get("destination", "").strip()
                if not dest:
                    flash("Location is required.", "error")
                    return redirect(url_for("lookups"))
                row = DestinationLookup.query.filter(db.func.upper(DestinationLookup.destination) == dest.upper()).first() \
                    or DestinationLookup(destination=dest)
                row.region = request.form.get("region", "").strip()
                row.country_abbreviation = request.form.get("country_abbreviation", "").strip()
                row.country = request.form.get("country", "").strip()
                row.port = request.form.get("port", "").strip()
                db.session.add(row)
            db.session.commit()
            for t in Task.query.all():  # refresh derived columns
                recalc(t)
            db.session.commit()
            flash("Lookup table updated.", "success")
            return redirect(url_for("lookups"))
        lookup = DestinationLookup.as_dict()
        unknown = sorted({(t.data or {}).get(k, "").strip() for t in Task.query.all()
                          for k in ("origin_country", "destination_country")} - {""}, key=str.upper)
        unknown = [d for d in unknown if d.upper() not in lookup and not place(d)]
        return render_template("lookups.html", rows=DestinationLookup.query.order_by(DestinationLookup.country, DestinationLookup.destination).all(),
                               unknown=unknown)

    @app.route("/settings/bwc", methods=["GET", "POST"])
    @login_required
    def bwc_rule():
        """Admin: how BWC is calculated when a task has no Billing Window Close Date."""
        admin_required()
        if request.method == "POST":
            if request.form.get("what") == "sla":
                set_sla_rule({k: request.form.get(k) for k in SLA_RULE})
                row = db.session.get(AppSetting, "sla_rule") or AppSetting(key="sla_rule")
                row.value = dict(SLA_RULE)
                done = "SLA days saved. Priority and RISK were recalculated for every task."
            else:
                set_bwc_rule({"base": request.form.get("base"), "days": request.form.get("days")})
                row = db.session.get(AppSetting, "bwc_rule") or AppSetting(key="bwc_rule")
                row.value = dict(BWC_RULE)
                done = (f"BWC rule saved: {dict(BWC_BASES)[BWC_RULE['base']]} + {BWC_RULE['days']} days. "
                        "Every task without a Billing Window Close Date was recalculated.")
            db.session.add(row)
            for t in Task.query.all():
                recalc(t)
            db.session.commit()
            flash(done, "success")
            return redirect(url_for("bwc_rule"))
        tasks = Task.query.all()
        counts = {"billing_ct": sum(1 for t in tasks if (t.data or {}).get("bwc_basis", "").startswith("From")),
                  "calculated": sum(1 for t in tasks if (t.data or {}).get("bwc_basis", "").startswith("Calculated")),
                  "waiting": sum(1 for t in tasks if not (t.data or {}).get("bwc"))}
        sla = {name: sum(1 for t in tasks if (t.data or {}).get("priority") == name) for name, _, _ in SLA_LEVELS}
        sla["none"] = sum(1 for t in tasks if not (t.data or {}).get("priority"))
        return render_template("bwc_rule.html", bases=BWC_BASES, rule=BWC_RULE, counts=counts, sla_rule=SLA_RULE,
                               sla_counts=sla)

    @app.errorhandler(413)
    def too_large(_e):
        flash(f"The file is larger than the upload limit ({app.config['MAX_CONTENT_LENGTH'] // 1048576} MB). "
              "Set MAX_UPLOAD_MB to a higher number before starting the tool, or save a smaller copy of the file.", "error")
        return redirect(url_for("import_tasks"))

    @app.errorhandler(403)
    def forbidden(_e):
        return render_template("error.html", message="You do not have access to this page."), 403


def _logo_url(app):
    """Use static/logo.png (or .svg/.jpg) if you drop your company logo there."""
    for name in ("logo.svg", "logo.png", "logo.jpg"):
        if os.path.exists(os.path.join(app.static_folder, name)):
            return url_for("static", filename=name)
    return None


def write_tracker_sheet(ws, tasks):
    """Write tasks in the team's tracker layout: blank row 1, coloured headers in row 2,
    one row per task from row 3, duplicate highlighting on GBS Invoice Number and STT/HAWB."""
    thin = Side(style="thin", color="000000")
    box = Border(left=thin, right=thin, top=thin, bottom=thin)
    headers = [(sheet_header(f), sheet_band(f), f) for f in SHEET_FIELDS]
    for col, (text, band, f) in enumerate(headers, start=1):
        fill, colour = SHEET_STYLE[band]
        if f and f["key"] in SHEET_YELLOW:
            colour = "FFFF00"
        c = ws.cell(row=2, column=col, value=text)
        c.font = Font(name="Arial", size=11, bold=True, color=colour)
        c.fill = PatternFill("solid", fgColor=fill)
        c.alignment = Alignment(horizontal="left", vertical="top", wrap_text=True)
        c.border = box
    ws.row_dimensions[2].height = 105
    for r, t in enumerate(tasks, start=3):
        d = t.data or {}
        values = [date_pair_text(d.get(f["key"]), d.get(SECOND_DATE[f["key"]])) if d.get(SECOND_DATE.get(f["key"], ""))
                  else _cell(f, d.get(f["key"])) for f in SHEET_FIELDS]  # "Date 1 - Date 2" when there are two
        for col, v in enumerate(values, start=1):
            c = ws.cell(row=r, column=col, value=v)
            key = SHEET_FIELDS[col - 1]["key"] if col <= len(SHEET_FIELDS) else None
            if key == "priority" and v in SLA_COLOUR:  # SLA alert colour
                c.fill = PatternFill("solid", fgColor=SLA_COLOUR[v])
                c.font = Font(name="Arial", size=10, bold=True, color="000000" if v == "Priority" else "FFFFFF")
            else:
                c.font = Font(name="Arial", size=10, color="000000")
            c.alignment = Alignment(horizontal="left", vertical="center", wrap_text=(col == 1))
            c.border = box
            if isinstance(v, (date, datetime)):
                c.number_format = "DD/MM/YYYY"
            elif isinstance(v, int):
                c.number_format = "0"
    for letter, width in SHEET_WIDTHS.items():
        ws.column_dimensions[letter].width = width
    for i, f in enumerate(SHEET_FIELDS, start=1):  # DD/MM/YYYY needs a little more room than the sample's short dates
        if f["type"] == "date":
            dim = ws.column_dimensions[get_column_letter(i)]
            dim.width = max(dim.width or 0, 10.7)
    last = max(3, len(tasks) + 2)
    col = {f["key"]: get_column_letter(i) for i, f in enumerate(SHEET_FIELDS, start=1)}
    red = DifferentialStyle(font=Font(color="9C0006"), fill=PatternFill(bgColor="FFC7CE"))
    for rng in (f"{col['gbs_invoice_number']}2:{col['gbs_invoice_number']}{last}", f"{col['stt']}2:{col['hawb']}{last}"):
        rule = Rule(type="duplicateValues", dxf=red)
        ws.conditional_formatting.add(rng, rule)


def _cell(field, value):
    if value in (None, ""):
        return None
    if field["type"] == "date" and str(value).upper() in NA_VALUES:
        return "NA"
    if field["key"] in ("stt", "week", "supplier_voucher", "asset_id_cnu", "aws_payment_month", "posting_month", "posting_year",
                        "document_number", "reference_document_number") \
            and re.fullmatch(r"[1-9]\d{0,14}", str(value)):
        return int(value)  # numbers in the tracker; keeps long STTs from showing as 7.03E+13
    if field["type"] == "date":
        try:
            return parse_date(value)
        except ValueError:
            return value
    if field["type"] == "number":
        try:
            return float(value)
        except ValueError:
            return value
    return value


app = create_app() if os.environ.get("AWS_PROJECT_NO_AUTOAPP") != "1" else None

def network_addresses(port):
    """Addresses colleagues on the same network can open."""
    urls = []
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))  # picks the office-network interface; nothing is sent
        urls.append(f"http://{s.getsockname()[0]}:{port}")
        s.close()
    except OSError:
        pass
    urls.append(f"http://{socket.gethostname()}:{port}")
    return urls


def serve():
    port = int(os.environ.get("PORT", 5000))
    host = os.environ.get("HOST", "0.0.0.0")
    if os.environ.get("FLASK_DEBUG") == "1":
        return app.run(debug=True, host=host, port=port)
    print()
    print(f"  AWS Project is running. On this computer: http://localhost:{port}")
    if host == "0.0.0.0":
        print("  Colleagues on the office network open one of:")
        for url in network_addresses(port):
            print(f"      {url}")
    print("  Keep this window open (and this computer awake) while people use it.")
    print()
    try:
        from waitress import serve as waitress_serve
    except ImportError:
        print("  (waitress not installed - using the basic server; run: pip install -r requirements.txt)")
        return app.run(host=host, port=port, threaded=True)
    waitress_serve(app, host=host, port=port, threads=int(os.environ.get("THREADS", 16)))


if __name__ == "__main__":
    serve()
