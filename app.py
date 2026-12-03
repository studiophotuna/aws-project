"""AWS Project - billing task allocation and tracking web app."""
import csv
import io
import os
import secrets
from datetime import date, datetime

from flask import (Flask, abort, flash, redirect, render_template, request,
                   send_file, session, url_for)
from flask_login import (LoginManager, current_user, login_required,
                         login_user, logout_user)
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill

from fields import (COUPA_STATUSES, DATE_KEYS, FIELD_BY_KEY, FIELDS, GROUPS, LIST_COLUMNS, STEP_OF, STEPS,
                    editable_by, readonly_note)
from formulas import apply_formulas, bwc_status, fmt_date, parse_date
from models import ROLES, Announcement, AuditLog, DestinationLookup, Task, User, db

STATUSES = ["Unassigned", "Open", "In Progress", "Completed"]


def create_app(test_config=None):
    app = Flask(__name__)
    app.config.update(
        SECRET_KEY=os.environ.get("SECRET_KEY", secrets.token_hex(32)),
        SQLALCHEMY_DATABASE_URI=os.environ.get("DATABASE_URL", "sqlite:///aws_project.db"),
        MAX_CONTENT_LENGTH=20 * 1024 * 1024,
    )
    if test_config:
        app.config.update(test_config)

    db.init_app(app)
    login_manager = LoginManager(app)
    login_manager.login_view = "login"

    @login_manager.user_loader
    def load_user(user_id):
        user = db.session.get(User, int(user_id))
        return user if user and user.active else None

    with app.app_context():
        db.create_all()
        if not User.query.first():
            admin = User(username=os.environ.get("ADMIN_USERNAME", "admin"),
                         full_name="Administrator", role="admin")
            admin.set_password(os.environ.get("ADMIN_PASSWORD", "ChangeMe123!"))
            db.session.add(admin)
            db.session.commit()
        # The old single "pic" role becomes Associate.
        User.query.filter_by(role="pic").update({"role": "associate"})
        # BWC used to hold a status word; it now mirrors the Billing Window Close Date.
        for t in Task.query.all():
            d = t.data or {}
            if d.get("bwc", "") != (d.get("bwc_date") or ""):
                t.data = {**d, "bwc": d.get("bwc_date") or ""}
        db.session.commit()

    register_routes(app)
    return app


# ----------------------------------------------------------------- helpers

def admin_required():
    if not current_user.is_admin:
        abort(403)


def lead_required():
    if not current_user.is_lead:
        abort(403)


def display_value(key, value):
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


LOCK_STATUS = "Billed - Approved"
LOCK_MESSAGE = "This task is locked because Coupa Status is Billed - Approved. Only an Admin or Team Lead can update it."


def task_locked(task, user=None):
    """Approved in Coupa: only Admin / Team Lead may change the task any more."""
    user = user or current_user
    return bool(task) and (task.data or {}).get("coupa_status") == LOCK_STATUS and not user.is_lead


def set_fields(task, values, user):
    """Validate & store submitted values. Returns list of error messages."""
    if task_locked(task, user):
        return [LOCK_MESSAGE]
    data = dict(task.data or {})
    errors = []
    for f in FIELDS:
        key = f["key"]
        if key not in values or not editable_by(f, user.role):
            continue
        raw = (values.get(key) or "").strip()
        if f["type"] == "date" and raw:
            try:
                raw = parse_date(raw).isoformat()
            except ValueError as e:
                errors.append(f"{f['label']}: {e}")
                continue
        elif f["type"] == "number" and raw:
            try:
                float(raw.replace(",", ""))
                raw = raw.replace(",", "")
            except ValueError:
                errors.append(f"{f['label']}: '{raw}' is not a number")
                continue
        elif f["type"] == "select" and raw and f["options"] and raw not in f["options"]:
            errors.append(f"{f['label']}: '{raw}' is not one of the allowed values")
            continue
        old = data.get(key, "") or ""
        if old != raw:
            db.session.add(AuditLog(task_id=task.id, user_id=user.id, field=key,
                                    old_value=old, new_value=raw))
            data[key] = raw
    if errors:
        return errors
    data["updated_as_of"] = date.today().isoformat()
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


def read_upload(file_storage):
    """Return list of dict rows from an uploaded CSV or XLSX file."""
    name = (file_storage.filename or "").lower()
    if name.endswith((".xlsx", ".xlsm")):
        wb = load_workbook(file_storage, read_only=True, data_only=True)
        rows = list(wb.active.iter_rows(values_only=True))
        # Skip a group-header row (like the one our export writes) if present.
        if rows and len(rows) > 1 and _header_hits(rows[1]) > _header_hits(rows[0]):
            rows = rows[1:]
        if not rows:
            return []
        headers = [str(h or "").strip() for h in rows[0]]
        return [dict(zip(headers, r)) for r in rows[1:] if any(c not in (None, "") for c in r)]
    text = file_storage.read().decode("utf-8-sig")
    return list(csv.DictReader(io.StringIO(text)))


def _norm(s):
    return " ".join(str(s or "").replace("\n", " ").split()).lower()


HEADER_MAP = {}
for _f in FIELDS:
    HEADER_MAP[_norm(_f["label"])] = _f["key"]
    HEADER_MAP[_norm(_f["key"])] = _f["key"]
HEADER_MAP["file type"] = "file_type"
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
                "STEPS": STEPS, "readonly_note": readonly_note, "task_locked": task_locked, "LOCK_STATUS": LOCK_STATUS, "ROLES": ROLES, "year": date.today().year, "today_str": fmt_date(date.today()),
                "logo_url": _logo_url(app)}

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
            errors = set_fields(task, request.form, current_user)
            new_status = request.form.get("status")
            if new_status in STATUSES[1:] and task.pic_id and new_status != task.status:
                db.session.add(AuditLog(task_id=task.id, user_id=current_user.id, field="status",
                                        old_value=task.status, new_value=new_status))
                task.status = new_status
            if errors:
                db.session.rollback()
                for e in errors:
                    flash(e, "error")
                history = AuditLog.query.filter_by(task_id=task.id).order_by(AuditLog.at.desc()).limit(50).all()
                return render_template("task.html", task=task, form=request.form, history=history,
                                       cur_step=step_for_errors(errors))
            db.session.commit()
            flash("Saved.", "success")
            return redirect(url_for("edit_task", task_id=task.id, step=requested_step()))
        history = AuditLog.query.filter_by(task_id=task.id).order_by(AuditLog.at.desc()).limit(50).all()
        return render_template("task.html", task=task, form=None, history=history,
                               cur_step=requested_step())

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
            pic_id = request.form.get("pic_id")
            wl_raw = request.form.get("wl_date", "").strip()
            if not ids:
                flash("Select at least one task.", "error")
                return redirect(url_for("allocate", **request.args))
            try:
                wl = parse_date(wl_raw) if wl_raw else date.today()
            except ValueError as e:
                flash(str(e), "error")
                return redirect(url_for("allocate", **request.args))
            pic = db.session.get(User, int(pic_id)) if pic_id else None
            if pic and pic not in pics:
                abort(403)
            allowed = allocation_scope(Task.query.filter(Task.id.in_(ids))).all()
            if len(allowed) != len(set(ids)):
                abort(403)
            for t in allowed:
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
            db.session.commit()
            flash(f"{len(ids)} task(s) {'allocated to ' + pic.display_name if pic else 'unassigned'}.", "success")
            return redirect(url_for("allocate", **request.args))
        tasks = visible_tasks("allocate")
        return render_template("allocate.html", tasks=tasks, pics=pics)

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
                rows = read_upload(f)
            except Exception as e:  # noqa: BLE001 - show any parse error to the user
                flash(f"Could not read file: {e}", "error")
                return redirect(url_for("import_tasks"))
            match_on = request.form.get("match_on", "")  # update existing tasks by this key
            created = updated = 0
            errors = []
            for n, row in enumerate(rows, start=2):
                values = {}
                for header, val in row.items():
                    key = HEADER_MAP.get(_norm(header))
                    if key and val not in (None, ""):
                        values[key] = fmt_date(val) if isinstance(val, (date, datetime)) else str(val).strip()
                if not values:
                    continue
                task = None
                if match_on and values.get(match_on):
                    task = next((t for t in Task.query.all() if (t.data or {}).get(match_on) == values[match_on]), None)
                if task is None:
                    task = Task(data={}, status="Unassigned")
                    db.session.add(task)
                    db.session.flush()
                    created += 1
                else:
                    updated += 1
                row_errors = set_fields(task, values, current_user)
                errors += [f"Row {n}: {e}" for e in row_errors]
            if errors:
                db.session.rollback()
                for e in errors[:20]:
                    flash(e, "error")
                flash("Nothing was imported - fix the rows above and upload again.", "error")
            else:
                db.session.commit()
                flash(f"Import done: {created} created, {updated} updated.", "success")
                return redirect(url_for("allocate"))
        return render_template("import.html")

    @app.route("/import/template")
    @login_required
    def import_template():
        lead_required()
        buf = io.StringIO()
        csv.writer(buf).writerow([f["label"] for f in FIELDS if not f["formula"]])
        return send_file(io.BytesIO(buf.getvalue().encode("utf-8-sig")), mimetype="text/csv",
                         as_attachment=True, download_name="aws_project_import_template.csv")

    @app.route("/reports")
    @login_required
    def reports():
        pics = User.query.filter_by(active=True).order_by(User.full_name).all()
        tasks = visible_tasks() if request.args.get("run") else None
        return render_template("reports.html", pics=pics, tasks=tasks)

    @app.route("/export")
    @login_required
    def export():
        tasks = visible_tasks()
        if request.args.get("format") == "csv":
            buf = io.StringIO()
            w = csv.writer(buf)
            w.writerow(["Task ID", "Status"] + [f["label"] for f in FIELDS])
            for t in tasks:
                w.writerow([t.id, t.status] + [display_value(f["key"], (t.data or {}).get(f["key"])) for f in FIELDS])
            return send_file(io.BytesIO(buf.getvalue().encode("utf-8-sig")), mimetype="text/csv", as_attachment=True,
                             download_name=f"aws_project_{date.today():%Y%m%d}.csv")
        wb = Workbook()
        ws = wb.active
        ws.title = "Tasks"
        extra = ["Task ID", "Status"]
        ws.append(extra + [GROUPS[f["group"]]["label"] for f in FIELDS])
        ws.append(extra + [f["label"] for f in FIELDS])
        for t in tasks:
            ws.append([t.id, t.status] + [_cell(f, (t.data or {}).get(f["key"])) for f in FIELDS])
        fill = PatternFill("solid", fgColor="232F3E")
        for row in (1, 2):
            for c in ws[row]:
                c.font = Font(bold=True, color="FFFFFF" if row == 1 else "000000")
                c.alignment = Alignment(wrap_text=True, vertical="center")
                if row == 1:
                    c.fill = fill
        for row in ws.iter_rows(min_row=3):
            for c in row:
                if isinstance(c.value, (date, datetime)):
                    c.number_format = "DD/MM/YYYY"
        for col in ws.columns:
            ws.column_dimensions[col[0].column_letter].width = 18
        ws.freeze_panes = "C3"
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

    # ---- destination lookup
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
                    flash("Destination is required.", "error")
                    return redirect(url_for("lookups"))
                row = DestinationLookup.query.filter(db.func.upper(DestinationLookup.destination) == dest.upper()).first() \
                    or DestinationLookup(destination=dest)
                row.region = request.form.get("region", "").strip()
                row.country_abbreviation = request.form.get("country_abbreviation", "").strip()
                row.country = request.form.get("country", "").strip()
                db.session.add(row)
            db.session.commit()
            for t in Task.query.all():  # refresh derived columns
                recalc(t)
            db.session.commit()
            flash("Lookup table updated.", "success")
            return redirect(url_for("lookups"))
        return render_template("lookups.html", rows=DestinationLookup.query.order_by(DestinationLookup.destination).all())

    @app.errorhandler(403)
    def forbidden(_e):
        return render_template("error.html", message="You do not have access to this page."), 403


def _logo_url(app):
    """Use static/logo.png (or .svg/.jpg) if you drop your company logo there."""
    for name in ("logo.svg", "logo.png", "logo.jpg"):
        if os.path.exists(os.path.join(app.static_folder, name)):
            return url_for("static", filename=name)
    return None


def _cell(field, value):
    if value in (None, ""):
        return None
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

if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1", host="0.0.0.0",
            port=int(os.environ.get("PORT", 5000)))
