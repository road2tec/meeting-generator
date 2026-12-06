"""Smart reminders: in-app (API) + optional e-mail digest."""
import os
import smtplib
import threading
import time
from datetime import date, timedelta
from email.message import EmailMessage

from ..extensions import db
from ..models import ActionItem, Meeting, User


def upcoming_for_user(user_id, days=3):
    """Overdue + due within `days` pending tasks."""
    horizon = date.today() + timedelta(days=days)
    return (ActionItem.query.join(Meeting).filter(Meeting.user_id == user_id, ActionItem.status == "pending",
                                                  ActionItem.deadline.isnot(None), ActionItem.deadline <= horizon)
            .order_by(ActionItem.deadline).all())


def smtp_configured():
    return bool(os.environ.get("SMTP_HOST") and os.environ.get("SMTP_FROM"))


def _send(to, subject, body):
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = os.environ["SMTP_FROM"], to, subject
    msg.set_content(body)
    with smtplib.SMTP(os.environ["SMTP_HOST"], int(os.environ.get("SMTP_PORT", 587)), timeout=30) as s:
        s.starttls()
        if os.environ.get("SMTP_USER"):
            s.login(os.environ["SMTP_USER"], os.environ.get("SMTP_PASSWORD", ""))
        s.send_message(msg)


def send_digests(app):
    """Send one e-mail per user per day listing overdue / due-soon tasks."""
    with app.app_context():
        for u in User.query.all():
            items = [a for a in upcoming_for_user(u.id, 1) if a.reminded_on != date.today()]
            if not items:
                continue
            lines = [f"- {a.task} (owner: {a.assignee or 'unassigned'}, due {a.deadline}"
                     f"{', OVERDUE' if a.overdue else ''}) — {a.meeting.title}" for a in items]
            try:
                _send(u.email, f"{len(items)} meeting task(s) need attention", f"Hi {u.name},\n\n" + "\n".join(lines))
                for a in items:
                    a.reminded_on = date.today()
                db.session.commit()
            except Exception as e:
                app.logger.warning("reminder e-mail failed for %s: %s", u.email, e)


def start_scheduler(app, interval=3600):
    if not smtp_configured() or os.environ.get("MOM_DISABLE_SCHEDULER"):
        return

    def loop():
        while True:
            try:
                send_digests(app)
            except Exception:
                app.logger.exception("reminder scheduler")
            time.sleep(interval)

    threading.Thread(target=loop, daemon=True, name="reminders").start()
