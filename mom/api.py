from datetime import date, datetime

from flask import Blueprint, abort, jsonify, request
from flask_login import current_user, login_required

from .extensions import db
from .models import ActionItem, Insight, Meeting, Segment
from .services import chat as chat_svc
from .services import pipeline, reminders

bp = Blueprint("api", __name__, url_prefix="/api")


def _meeting(mid) -> Meeting:
    m = db.session.get(Meeting, mid)
    if not m or m.user_id != current_user.id:
        abort(404)
    return m


def _child(model, cid):
    obj = db.session.get(model, cid)
    if not obj or obj.meeting.user_id != current_user.id:
        abort(404)
    return obj


def _json():
    return request.get_json(silent=True) or {}


def _date(v):
    if v in (None, ""):
        return None
    try:
        return date.fromisoformat(str(v)[:10])
    except ValueError:
        abort(400, "Invalid date (use YYYY-MM-DD).")


@bp.get("/meetings/<int:mid>/status")
@login_required
def status(mid):
    m = _meeting(mid)
    return jsonify(status=m.status, error=m.error)


@bp.patch("/meetings/<int:mid>")
@login_required
def update_meeting(mid):
    m, d = _meeting(mid), _json()
    if "title" in d and str(d["title"]).strip():
        m.title = str(d["title"]).strip()[:255]
    if "summary" in d:
        m.summary = str(d["summary"])[:20000]
    if "verified" in d:
        m.verified = bool(d["verified"])
    db.session.commit()
    return jsonify(ok=True)


@bp.delete("/meetings/<int:mid>")
@login_required
def delete_meeting(mid):
    import os
    m = _meeting(mid)
    if m.audio_path and os.path.exists(m.audio_path):
        os.remove(m.audio_path)
    db.session.delete(m)
    db.session.commit()
    return jsonify(ok=True)


@bp.post("/meetings/<int:mid>/reanalyze")
@login_required
def reanalyze(mid):
    m = _meeting(mid)
    if m.status != "ready":
        abort(400, "Meeting is still processing.")
    pipeline.run_analysis(m)
    m.verified = False
    db.session.commit()
    return jsonify(ok=True)


@bp.post("/meetings/<int:mid>/rename-speaker")
@login_required
def rename_speaker(mid):
    m, d = _meeting(mid), _json()
    old, new = str(d.get("old", "")), str(d.get("new", "")).strip()[:80]
    if not new:
        abort(400, "Name required.")
    n = 0
    for s in m.segments:
        if s.speaker == old:
            s.speaker, n = new, n + 1
    # keep action-item owners in step with the renamed speaker
    for a in m.actions:
        if a.assignee == old:
            a.assignee = new
    db.session.commit()
    return jsonify(ok=True, updated=n)


@bp.patch("/segments/<int:sid>")
@login_required
def update_segment(sid):
    s, d = _child(Segment, sid), _json()
    if "text" in d:
        s.text = str(d["text"])[:5000]
    if "speaker" in d and str(d["speaker"]).strip():
        s.speaker = str(d["speaker"]).strip()[:80]
    db.session.commit()
    return jsonify(ok=True)


@bp.delete("/segments/<int:sid>")
@login_required
def delete_segment(sid):
    s = _child(Segment, sid)
    db.session.delete(s)
    db.session.commit()
    return jsonify(ok=True)


@bp.post("/meetings/<int:mid>/insights")
@login_required
def add_insight(mid):
    m, d = _meeting(mid), _json()
    kind, text = d.get("kind"), str(d.get("text", "")).strip()
    if kind not in ("decision", "issue") or not text:
        abort(400, "kind and text required.")
    i = Insight(meeting_id=m.id, kind=kind, text=text[:2000], source="manual")
    db.session.add(i)
    db.session.commit()
    return jsonify(id=i.id)


@bp.patch("/insights/<int:iid>")
@login_required
def update_insight(iid):
    i, d = _child(Insight, iid), _json()
    if str(d.get("text", "")).strip():
        i.text, i.source = str(d["text"]).strip()[:2000], "manual"
    db.session.commit()
    return jsonify(ok=True)


@bp.delete("/insights/<int:iid>")
@login_required
def delete_insight(iid):
    db.session.delete(_child(Insight, iid))
    db.session.commit()
    return jsonify(ok=True)


@bp.post("/meetings/<int:mid>/actions")
@login_required
def add_action(mid):
    m, d = _meeting(mid), _json()
    task = str(d.get("task", "")).strip()
    if not task:
        abort(400, "Task required.")
    a = ActionItem(meeting_id=m.id, task=task[:2000], assignee=str(d.get("assignee", "")).strip()[:120],
                   deadline=_date(d.get("deadline")), source="manual")
    db.session.add(a)
    db.session.commit()
    return jsonify(id=a.id)


@bp.patch("/actions/<int:aid>")
@login_required
def update_action(aid):
    a, d = _child(ActionItem, aid), _json()
    if "task" in d and str(d["task"]).strip():
        a.task = str(d["task"]).strip()[:2000]
    if "assignee" in d:
        a.assignee = str(d["assignee"]).strip()[:120]
    if "deadline" in d:
        a.deadline = _date(d["deadline"])
        a.reminded_on = None
    if d.get("status") in ("pending", "done"):
        a.status = d["status"]
        a.completed_at = datetime.utcnow() if a.status == "done" else None
    a.source = "manual"
    db.session.commit()
    return jsonify(ok=True)


@bp.delete("/actions/<int:aid>")
@login_required
def delete_action(aid):
    db.session.delete(_child(ActionItem, aid))
    db.session.commit()
    return jsonify(ok=True)


@bp.get("/reminders")
@login_required
def get_reminders():
    items = reminders.upcoming_for_user(current_user.id, 3)
    return jsonify(items=[{
        "id": a.id, "task": a.task, "assignee": a.assignee, "deadline": a.deadline.isoformat(),
        "days_left": a.days_left, "overdue": a.overdue, "meeting": a.meeting.title, "meeting_id": a.meeting_id,
    } for a in items])


@bp.post("/chat")
@login_required
def chat():
    d = _json()
    q = str(d.get("question", "")).strip()
    if not q:
        abort(400, "Question required.")
    if d.get("meeting_id"):
        ms = [_meeting(int(d["meeting_id"]))]
    else:
        ms = (Meeting.query.filter_by(user_id=current_user.id, status="ready")
              .order_by(Meeting.meeting_date.desc()).limit(50).all())
    text, engine = chat_svc.answer(q[:2000], ms, d.get("history"))
    return jsonify(answer=text, engine=engine)
