import os
import uuid
from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path

from flask import (Blueprint, Response, abort, current_app, jsonify, redirect, render_template, request,
                   send_file, url_for)
from flask_login import current_user, login_required

from .extensions import db
from .models import ActionItem, Insight, Meeting, Segment
from .services import compare as compare_svc
from .services import nlp, pipeline, reports
from .services.textparse import parse_transcript

bp = Blueprint("views", __name__)

AUDIO_EXT = {".wav", ".mp3", ".m4a", ".ogg", ".oga", ".opus", ".webm", ".flac", ".aac", ".mp4", ".mkv", ".wma", ".amr"}
TEXT_EXT = {".txt", ".srt", ".vtt"}


@bp.app_template_filter("ts")
def ts_filter(v):
    return nlp.fmt_ts(v)


@bp.app_context_processor
def inject():
    return {"llm_on": nlp.llm_available(), "today": date.today()}


def owned_meeting(mid) -> Meeting:
    m = db.session.get(Meeting, mid)
    if not m or m.user_id != current_user.id:
        abort(404)
    return m


@bp.route("/")
def dashboard():
    if not current_user.is_authenticated:      # public landing page for visitors
        return render_template("landing.html")
    ms = Meeting.query.filter_by(user_id=current_user.id).order_by(Meeting.meeting_date.desc()).all()
    ready = [m for m in ms if m.status == "ready"]
    acts = [a for m in ms for a in m.actions]
    pending = [a for a in acts if a.status == "pending"]
    stats = {
        "meetings": len(ms), "pending": len(pending), "done": sum(a.status == "done" for a in acts),
        "overdue": sum(a.overdue for a in pending),
        "hours": round(sum(m.duration or 0 for m in ms) / 3600, 1),
    }
    upcoming = sorted([a for a in pending if a.deadline], key=lambda a: a.deadline)[:8]
    decisions = [(m, d) for m in ready[:5] for d in m.decisions][:8]
    latest = ready[0] if ready else None
    trend = [(m.title, m.sentiment_score or 0, m.sentiment_label) for m in reversed(ready[:10])]
    speaker_time = Counter()
    if latest:
        for s in latest.segments:
            speaker_time[s.speaker] += max(0, s.end - s.start)
    return render_template("dashboard.html", ms=ms[:6], stats=stats, upcoming=upcoming, decisions=decisions,
                           latest=latest, trend=trend, speaker_time=speaker_time.most_common())


@bp.route("/meetings")
@login_required
def meetings():
    q = request.args.get("q", "").strip().lower()
    ms = Meeting.query.filter_by(user_id=current_user.id).order_by(Meeting.meeting_date.desc()).all()
    if q:
        ms = [m for m in ms if q in m.title.lower() or q in (m.summary or "").lower()
              or any(q in s.text.lower() or q in s.speaker.lower() for s in m.segments)
              or any(q in a.task.lower() for a in m.actions)]
    return render_template("meetings.html", ms=ms, q=q)


@bp.route("/meetings/new")
@login_required
def new_meeting():
    return render_template("new_meeting.html", now=datetime.now().strftime("%Y-%m-%dT%H:%M"))


def _decode(b: bytes) -> str:
    for enc in ("utf-8-sig", "utf-16", "cp1252"):
        try:
            return b.decode(enc)
        except UnicodeError:
            continue
    return b.decode("utf-8", "replace")


@bp.route("/meetings/create", methods=["POST"])
@login_required
def create_meeting():
    f = request.form
    title = (f.get("title") or "").strip()[:255] or f"Meeting {datetime.now():%d %b %Y %H:%M}"
    try:
        when = datetime.strptime(f.get("meeting_date", ""), "%Y-%m-%dT%H:%M")
    except ValueError:
        when = datetime.now()
    lang = f.get("language", "auto")
    if lang not in ("auto", "en", "hi", "mr", "mixed"):
        lang = "auto"
    try:
        nspk = int(f.get("num_speakers") or 0) or None
        if nspk is not None and not 1 < nspk <= 10:
            nspk = None
    except ValueError:
        nspk = None

    m = Meeting(user_id=current_user.id, title=title, meeting_date=when, language=lang, status="queued")
    text_segments = None
    up = request.files.get("audio")
    pasted = (f.get("transcript") or "").strip()
    if up and up.filename:
        ext = Path(up.filename).suffix.lower()
        if ext in TEXT_EXT:
            text_segments = parse_transcript(_decode(up.read()))
        elif ext in AUDIO_EXT:
            name = f"{uuid.uuid4().hex}{ext}"
            up.save(Path(current_app.config["UPLOAD_DIR"], name))
            m.audio_path = str(Path(current_app.config["UPLOAD_DIR"], name))
        else:
            return jsonify(error=f"Unsupported file type '{ext}'. Upload audio ({', '.join(sorted(AUDIO_EXT))}) or a .txt/.srt/.vtt transcript."), 400
    elif pasted:
        text_segments = parse_transcript(pasted)
    else:
        return jsonify(error="Record or upload audio, or paste a transcript."), 400
    if text_segments is not None and not text_segments:
        return jsonify(error="The transcript is empty."), 400

    db.session.add(m)
    db.session.commit()
    pipeline.submit(current_app._get_current_object(), m.id, text_segments, nspk)
    return jsonify(id=m.id, url=url_for("views.meeting", mid=m.id))


@bp.route("/meetings/<int:mid>")
@login_required
def meeting(mid):
    m = owned_meeting(mid)
    talk = Counter()
    for s in m.segments:
        talk[s.speaker] += max(0.0, s.end - s.start)
    total = sum(talk.values()) or 1
    words, tsum, tn = Counter(), Counter(), Counter()
    for s in m.segments:
        w = max(1, len(s.text.split()))
        words[s.speaker] += len(s.text.split())
        tsum[s.speaker] += (s.sentiment or 0) * w
        tn[s.speaker] += w
    tone = {k: round(tsum[k] / tn[k], 3) for k in tn}
    return render_template("meeting.html", m=m, tone=tone, talk=[(k, v, round(100 * v / total)) for k, v in talk.most_common()],
                           words=words, counts=Counter(nlp.label_for(s.sentiment or 0) for s in m.segments))


@bp.route("/meetings/<int:mid>/audio")
@login_required
def audio(mid):
    m = owned_meeting(mid)
    if not m.audio_path or not Path(m.audio_path).exists():
        abort(404)
    return send_file(m.audio_path, conditional=True)


def _safe_name(m, ext):
    base = "".join(c if c.isalnum() or c in "-_ " else "_" for c in m.title).strip().replace(" ", "_")[:60] or "meeting"
    return f"Minutes_{base}.{ext}"


@bp.route("/meetings/<int:mid>/export.<fmt>")
@login_required
def export(mid, fmt):
    m = owned_meeting(mid)
    if m.status != "ready":
        abort(400, "Meeting is not processed yet.")
    if fmt == "pdf":
        html = render_template("report.html", m=m)
        data, mime = reports.make_pdf(m, html), "application/pdf"
    elif fmt == "docx":
        data, mime = reports.make_docx(m), "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    else:
        abort(404)
    return Response(data, mimetype=mime, headers={"Content-Disposition": f'attachment; filename="{_safe_name(m, fmt)}"'})


@bp.route("/tasks")
@login_required
def tasks():
    status = request.args.get("status", "pending")
    who = request.args.get("who", "").strip()
    rows = (ActionItem.query.join(Meeting).filter(Meeting.user_id == current_user.id)
            .order_by(ActionItem.deadline.is_(None), ActionItem.deadline).all())
    people = sorted({a.assignee for a in rows if a.assignee})
    if status in ("pending", "done"):
        rows = [a for a in rows if a.status == status]
    elif status == "overdue":
        rows = [a for a in rows if a.overdue]
    if who:
        rows = [a for a in rows if a.assignee == who]
    return render_template("tasks.html", rows=rows, status=status, who=who, people=people)


@bp.route("/compare")
@login_required
def compare():
    ms = Meeting.query.filter_by(user_id=current_user.id, status="ready").order_by(Meeting.meeting_date.desc()).all()
    a, b = request.args.get("a", type=int), request.args.get("b", type=int)
    result = ma = mb = None
    if a and b and a != b:
        ma, mb = owned_meeting(a), owned_meeting(b)
        if ma.meeting_date > mb.meeting_date:
            ma, mb = mb, ma
        result = compare_svc.compare(ma, mb)
    return render_template("compare.html", ms=ms, a=a, b=b, result=result, ma=ma, mb=mb)


@bp.route("/chat")
@login_required
def chat():
    ms = Meeting.query.filter_by(user_id=current_user.id, status="ready").order_by(Meeting.meeting_date.desc()).all()
    return render_template("chat.html", ms=ms)
