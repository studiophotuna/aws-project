from datetime import datetime

from flask_login import UserMixin
from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import check_password_hash, generate_password_hash

db = SQLAlchemy()

# Roles and what each may do. Change permissions here only.
#   manage: users, location lookup, delete tasks
#   lead:     sees every task, allocates to anyone, creates/imports tasks, edits Tango columns
#   allocate: may use the Allocate page. Without "lead" this is limited to
#             unassigned tasks and tasks held by Associates, assigned to Associates.
ROLES = {
    "admin":      {"label": "Admin",      "manage": True,  "lead": True,  "allocate": True},
    "team_lead":  {"label": "Team Lead",  "manage": False, "lead": True,  "allocate": True},
    "specialist": {"label": "Specialist", "manage": False, "lead": False, "allocate": True},
    "associate":  {"label": "Associate",  "manage": False, "lead": False, "allocate": False},
}
LEAD_ROLES = {k for k, v in ROLES.items() if v["lead"]}


class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    full_name = db.Column(db.String(120), nullable=False, default="")
    role = db.Column(db.String(20), nullable=False, default="associate")  # key of ROLES
    active = db.Column(db.Boolean, nullable=False, default=True)
    password_hash = db.Column(db.String(255), nullable=False)

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

    @property
    def is_admin(self):
        """Full admin: users, lookups, deleting tasks."""
        return ROLES.get(self.role, {}).get("manage", False)

    @property
    def is_lead(self):
        """Admin or Team Lead: all tasks, allocation, import."""
        return self.role in LEAD_ROLES

    @property
    def can_allocate(self):
        return ROLES.get(self.role, {}).get("allocate", False)

    def allocate_targets(self):
        """Users this person may assign tasks to."""
        q = User.query.filter_by(active=True)
        if not self.is_lead:
            q = q.filter_by(role="associate")
        return q.order_by(User.full_name).all()

    @property
    def role_label(self):
        return ROLES.get(self.role, {}).get("label", self.role)

    @property
    def display_name(self):
        return self.full_name or self.username


class Presence(db.Model):
    """When each user was last active. A separate table so existing databases need no change."""
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), primary_key=True)
    last_seen = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)


ONLINE_MINUTES = 15  # active within this many minutes = online for random allocation


def online_ids():
    """IDs of users seen in the last ONLINE_MINUTES (open pages ping every few minutes)."""
    from datetime import timedelta
    since = datetime.utcnow() - timedelta(minutes=ONLINE_MINUTES)
    return {p.user_id for p in Presence.query.filter(Presence.last_seen >= since).all()}


def last_seen_by_user():
    return {p.user_id: p.last_seen for p in Presence.query.all()}


class Task(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    pic_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True)
    status = db.Column(db.String(20), nullable=False, default="Unassigned")
    # All tracker columns are stored as one JSON document, keyed by fields.FIELDS keys.
    data = db.Column(db.JSON, nullable=False, default=dict)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_by_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True)

    pic = db.relationship("User", foreign_keys=[pic_id])
    updated_by = db.relationship("User", foreign_keys=[updated_by_id])


class AuditLog(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    task_id = db.Column(db.Integer, db.ForeignKey("task.id"), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True)
    at = db.Column(db.DateTime, default=datetime.utcnow)
    field = db.Column(db.String(80))
    old_value = db.Column(db.Text)
    new_value = db.Column(db.Text)

    user = db.relationship("User")
    task = db.relationship("Task")


class Announcement(db.Model):
    """Internal announcement shown in the banner strip on the Home page."""
    TONES = {"navy": "Navy", "blue": "Blue", "important": "Important (orange)"}
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(120), nullable=False)
    body = db.Column(db.String(300), default="")
    link = db.Column(db.String(500), default="")
    tone = db.Column(db.String(20), default="navy")
    until = db.Column(db.Date, nullable=True)  # hidden after this day
    active = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    created_by_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True)

    created_by = db.relationship("User")

    @property
    def live(self):
        from datetime import date
        return self.active and (self.until is None or self.until >= date.today())


class DestinationLookup(db.Model):
    """Location lookup: an origin or destination value as in Tango -> Region /
    Country Abbreviation / Country. (Table name kept from when it was destination only.)"""
    id = db.Column(db.Integer, primary_key=True)
    destination = db.Column(db.String(80), unique=True, nullable=False)
    region = db.Column(db.String(80), default="")
    country_abbreviation = db.Column(db.String(20), default="")
    country = db.Column(db.String(120), default="")
    port = db.Column(db.String(120), default="")  # port / airport name, e.g. "Sydney" for SYD

    @classmethod
    def as_dict(cls):
        return {r.destination.strip().upper(): {
            "region": r.region, "country_abbreviation": r.country_abbreviation,
            "country": r.country, "port": r.port or ""} for r in cls.query.all()}


class ColumnAlias(db.Model):
    """Another name a source report uses for one of the columns the import reads
    (the report template changed, e.g. Coupa renamed 'Bill of Lading' to 'BOL')."""
    id = db.Column(db.Integer, primary_key=True)
    source = db.Column(db.String(20), nullable=False)     # tango / coupa / billing_ct
    canonical = db.Column(db.String(80), nullable=False)  # the built-in column name, as in sources.py
    alias = db.Column(db.String(120), nullable=False)     # the name in the file now
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    created_by_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True)

    created_by = db.relationship("User")


class SourceHeaders(db.Model):
    """Header row of the last applied file of each source report, to spot template changes."""
    source = db.Column(db.String(20), primary_key=True)
    keys = db.Column(db.JSON, default=list)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class AppSetting(db.Model):
    """Small settings changed in the app (e.g. the BWC rule)."""
    key = db.Column(db.String(40), primary_key=True)
    value = db.Column(db.JSON)
