from datetime import datetime, date
from flask_login import UserMixin
from .extensions import db


class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(255), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    meetings = db.relationship("Meeting", backref="owner", cascade="all, delete-orphan")


class Meeting(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)
    title = db.Column(db.String(255), nullable=False)
    meeting_date = db.Column(db.DateTime, default=datetime.utcnow)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    language = db.Column(db.String(16), default="auto")      # requested
    detected_language = db.Column(db.String(16))
    audio_path = db.Column(db.String(500))
    duration = db.Column(db.Float, default=0)
    status = db.Column(db.String(24), default="queued")      # queued|transcribing|analyzing|ready|failed
    error = db.Column(db.Text)
    summary = db.Column(db.Text, default="")
    sentiment_label = db.Column(db.String(16))
    sentiment_score = db.Column(db.Float)
    sentiment_note = db.Column(db.Text)
    engine = db.Column(db.String(64))                         # which NLP engine produced the analysis
    verified = db.Column(db.Boolean, default=False)
    segments = db.relationship("Segment", backref="meeting", cascade="all, delete-orphan",
                               order_by="Segment.idx")
    insights = db.relationship("Insight", backref="meeting", cascade="all, delete-orphan",
                               order_by="Insight.id")
    actions = db.relationship("ActionItem", backref="meeting", cascade="all, delete-orphan",
                              order_by="ActionItem.id")

    @property
    def decisions(self):
        return [i for i in self.insights if i.kind == "decision"]

    @property
    def issues(self):
        return [i for i in self.insights if i.kind == "issue"]

    @property
    def speakers(self):
        seen = []
        for s in self.segments:
            if s.speaker not in seen:
                seen.append(s.speaker)
        return seen


class Segment(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    meeting_id = db.Column(db.Integer, db.ForeignKey("meeting.id"), nullable=False, index=True)
    idx = db.Column(db.Integer, default=0)
    speaker = db.Column(db.String(80), default="Speaker 1")
    start = db.Column(db.Float, default=0)
    end = db.Column(db.Float, default=0)
    text = db.Column(db.Text, default="")
    sentiment = db.Column(db.Float, default=0)


class Insight(db.Model):
    """Decisions and unresolved issues."""
    id = db.Column(db.Integer, primary_key=True)
    meeting_id = db.Column(db.Integer, db.ForeignKey("meeting.id"), nullable=False, index=True)
    kind = db.Column(db.String(16), nullable=False)          # decision | issue
    text = db.Column(db.Text, nullable=False)
    source = db.Column(db.String(8), default="auto")         # auto | manual


class ActionItem(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    meeting_id = db.Column(db.Integer, db.ForeignKey("meeting.id"), nullable=False, index=True)
    task = db.Column(db.Text, nullable=False)
    assignee = db.Column(db.String(120), default="")
    deadline = db.Column(db.Date)
    status = db.Column(db.String(12), default="pending")     # pending | done
    source = db.Column(db.String(8), default="auto")
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    completed_at = db.Column(db.DateTime)
    reminded_on = db.Column(db.Date)

    @property
    def overdue(self):
        return self.status == "pending" and self.deadline is not None and self.deadline < date.today()

    @property
    def days_left(self):
        return None if self.deadline is None else (self.deadline - date.today()).days
