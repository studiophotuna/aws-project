from datetime import datetime

from flask_login import UserMixin
from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import check_password_hash, generate_password_hash

db = SQLAlchemy()


class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    full_name = db.Column(db.String(120), nullable=False, default="")
    role = db.Column(db.String(20), nullable=False, default="pic")  # "admin" or "pic"
    active = db.Column(db.Boolean, nullable=False, default=True)
    password_hash = db.Column(db.String(255), nullable=False)

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

    @property
    def is_admin(self):
        return self.role == "admin"

    @property
    def display_name(self):
        return self.full_name or self.username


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


class DestinationLookup(db.Model):
    """Destination country -> Region / Country Abbreviation / Country."""
    id = db.Column(db.Integer, primary_key=True)
    destination = db.Column(db.String(80), unique=True, nullable=False)
    region = db.Column(db.String(80), default="")
    country_abbreviation = db.Column(db.String(20), default="")
    country = db.Column(db.String(120), default="")

    @classmethod
    def as_dict(cls):
        return {r.destination.strip().upper(): {
            "region": r.region, "country_abbreviation": r.country_abbreviation,
            "country": r.country} for r in cls.query.all()}
