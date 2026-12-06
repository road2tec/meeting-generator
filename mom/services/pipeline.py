"""Background processing: audio -> transcript -> analysis -> stored records."""
import threading
import traceback
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

from ..extensions import db
from ..models import ActionItem, Insight, Meeting, Segment
from . import asr, nlp
from .compare import _ratio

_pool = ThreadPoolExecutor(max_workers=2)
_lock = threading.Lock()


def run_analysis(m: Meeting):
    """(Re)generate summary / decisions / issues / actions / sentiment from the current transcript.
    Manually added items are preserved."""
    segs = [{"speaker": s.speaker, "text": s.text, "start": s.start, "end": s.end} for s in m.segments]
    ref = (m.meeting_date or datetime.utcnow()).date()
    res = nlp.analyze(segs, ref, m.title)
    Insight.query.filter_by(meeting_id=m.id, source="auto").delete()
    ActionItem.query.filter_by(meeting_id=m.id, source="auto").delete()
    kept_i = [(i.kind, i.text) for i in Insight.query.filter_by(meeting_id=m.id).all()]
    kept_a = [a.task for a in ActionItem.query.filter_by(meeting_id=m.id).all()]
    for kind, key in (("decision", "decisions"), ("issue", "issues")):
        for t in res[key]:
            if not any(k == kind and _ratio(t, x) > 0.7 for k, x in kept_i):
                db.session.add(Insight(meeting_id=m.id, kind=kind, text=t))
    for a in res["actions"]:
        if any(_ratio(a["task"], x) > 0.7 for x in kept_a):      # already present (user-edited)
            continue
        db.session.add(ActionItem(meeting_id=m.id, task=a["task"], assignee=a["assignee"], deadline=a["deadline"]))
    for seg, sc in zip(m.segments, res["segment_sentiment"]):
        seg.sentiment = sc
    m.summary = res["summary"]
    s = res["sentiment"]
    m.sentiment_label, m.sentiment_score, m.sentiment_note = s["label"], s["score"], s.get("note", "")
    m.engine = res["engine"]


def _process(app, meeting_id, text_segments, num_speakers):
    with app.app_context():
        m = db.session.get(Meeting, meeting_id)
        try:
            if m.audio_path:
                m.status = "transcribing"
                db.session.commit()
                segs, lang, dur = asr.transcribe(m.audio_path, m.language)
                if not segs:
                    raise RuntimeError("No speech was detected in the audio.")
                labels = asr.diarize(m.audio_path, segs, num_speakers)
                m.detected_language, m.duration = lang, dur
                for i, (s, spk) in enumerate(zip(segs, labels)):
                    db.session.add(Segment(meeting_id=m.id, idx=i, speaker=spk, start=s["start"], end=s["end"], text=s["text"]))
            else:
                for i, s in enumerate(text_segments):
                    db.session.add(Segment(meeting_id=m.id, idx=i, speaker=s["speaker"], start=s["start"], end=s["end"], text=s["text"]))
                m.duration = text_segments[-1]["end"] if text_segments else 0
            db.session.commit()
            db.session.refresh(m)
            m.status = "analyzing"
            db.session.commit()
            run_analysis(m)
            m.status = "ready"
            m.error = None
            db.session.commit()
        except Exception as e:
            db.session.rollback()
            m = db.session.get(Meeting, meeting_id)
            m.status = "failed"
            m.error = f"{type(e).__name__}: {e}"
            db.session.commit()
            traceback.print_exc()


def submit(app, meeting_id, text_segments=None, num_speakers=None):
    _pool.submit(_process, app, meeting_id, text_segments or [], num_speakers)
