"""Meeting chatbot: retrieval over saved transcripts + LLM (or offline rule-based answers)."""
import math
import re
from collections import Counter
from datetime import date

from . import nlp
from .nlp import WORD, STOP, fmt_ts


def _tok(t):
    return [w for w in WORD.findall(t.lower()) if w not in STOP and len(w) > 1]


def _chunks(meetings, window=3):
    out = []
    for m in meetings:
        segs = m.segments
        for i in range(0, len(segs), max(1, window - 1)):
            part = segs[i:i + window]
            if not part:
                continue
            txt = " ".join(f"{s.speaker}: {s.text}" for s in part)
            out.append({"meeting": m, "start": part[0].start, "text": txt})
    return out


def retrieve(question, meetings, k=8):
    docs = _chunks(meetings)
    if not docs:
        return []
    q = _tok(question)
    toks = [_tok(d["text"]) for d in docs]
    N = len(docs)
    avg = sum(len(t) for t in toks) / N or 1
    df = Counter(w for t in toks for w in set(t))
    scored = []
    for d, t in zip(docs, toks):
        tf = Counter(t)
        sc = 0.0
        for w in q:
            if w in tf:
                idf = math.log(1 + (N - df[w] + 0.5) / (df[w] + 0.5))
                sc += idf * tf[w] * 2.2 / (tf[w] + 1.2 * (0.25 + 0.75 * len(t) / avg))
        if sc > 0:
            scored.append((sc, d))
    scored.sort(key=lambda x: -x[0])
    return [d for _, d in scored[:k]]


def _structured(m):
    lines = [f"### Meeting: {m.title} (id {m.id}, {m.meeting_date:%Y-%m-%d})", f"Participants: {', '.join(m.speakers)}",
             f"Summary:\n{m.summary or '(none)'}"]
    if m.decisions:
        lines.append("Decisions:\n" + "\n".join(f"- {d.text}" for d in m.decisions))
    if m.issues:
        lines.append("Open issues:\n" + "\n".join(f"- {d.text}" for d in m.issues))
    if m.actions:
        lines.append("Action items:\n" + "\n".join(
            f"- {a.task} | owner: {a.assignee or 'unassigned'} | due: {a.deadline or 'n/a'} | {a.status}" for a in m.actions))
    lines.append(f"Overall tone: {m.sentiment_label}")
    return "\n".join(lines)


SYSTEM = """You are the AI assistant of a Minutes-of-Meeting application. Answer the user's question ONLY from the meeting records provided
(summaries, decisions, action items and transcript excerpts). Answer in the language the user wrote in (English, Hindi or Marathi).
Be concise. Mention the meeting title and timestamp [mm:ss] when you quote or refer to the discussion. If the records do not contain the
answer, say that clearly instead of guessing. Today's date is {today}."""


def _llm_answer(question, meetings, history):
    import anthropic
    client = anthropic.Anthropic()
    if len(meetings) == 1 and sum(len(s.text) for s in meetings[0].segments) < 60_000:
        m = meetings[0]
        ctx = _structured(m) + "\n\nFull transcript:\n" + nlp.transcript_text(
            [{"speaker": s.speaker, "text": s.text, "start": s.start} for s in m.segments])
    else:
        hits = retrieve(question, meetings, 12)
        ctx = "\n\n".join(_structured(m) for m in meetings[:30])[:80_000]
        ctx += "\n\nRelevant transcript excerpts:\n" + "\n".join(
            f"- [{h['meeting'].title} @ {fmt_ts(h['start'])}] {h['text']}" for h in hits)
    msgs = [{"role": h["role"], "content": h["content"]} for h in (history or [])[-6:]
            if h.get("role") in ("user", "assistant") and h.get("content")]
    msgs.append({"role": "user", "content": f"Meeting records:\n{ctx}\n\nQuestion: {question}"})
    r = client.messages.create(model=nlp.llm_model(), max_tokens=1200,
                               system=SYSTEM.format(today=date.today().isoformat()), messages=msgs)
    return "".join(b.text for b in r.content if getattr(b, "text", None)).strip()


def _rule_answer(question, meetings):
    q = question.lower()
    ql = question
    if not meetings:
        return "There are no processed meetings to search yet."
    names = {w.lower() for m in meetings for sp in m.speakers for w in [sp.split()[0]]}
    asked_names = [n for n in names if re.search(rf"\b{re.escape(n)}\b", q)]

    def title(m): return f"**{m.title}** ({m.meeting_date:%d %b %Y})"

    if re.search(r"action|task|todo|to-do|deadline|due|assign|pending|कार्य|काम|कार्यवाही|कामे", q + ql):
        rows = []
        for m in meetings:
            for a in m.actions:
                if "pending" in q and a.status != "pending":
                    continue
                if re.search(r"\b(done|completed|finished)\b", q) and a.status != "done":
                    continue
                if asked_names and a.assignee.lower().split(" ")[0] not in asked_names:
                    continue
                rows.append(f"• {a.task} — {a.assignee or 'unassigned'}, due {a.deadline or 'n/a'} [{a.status}] — {title(m)}")
        return "Action items:\n" + "\n".join(rows[:25]) if rows else "I couldn't find matching action items."
    if re.search(r"decid|decision|निर्णय|ठरल|फैसला", q + ql):
        rows = [f"• {d.text} — {title(m)}" for m in meetings for d in m.decisions]
        return "Decisions:\n" + "\n".join(rows[:25]) if rows else "No decisions were recorded."
    if re.search(r"issue|problem|unresolved|blocker|risk|concern|समस्या|अडचण", q + ql):
        rows = [f"• {d.text} — {title(m)}" for m in meetings for d in m.issues]
        return "Open issues:\n" + "\n".join(rows[:25]) if rows else "No unresolved issues were recorded."
    if re.search(r"sentiment|mood|tone|feel|मूड|वातावरण", q):
        return "\n".join(f"• {title(m)}: {m.sentiment_label} ({m.sentiment_score})" for m in meetings[:15])
    if re.search(r"summar|overview|recap|सारांश|about", q + ql):
        return "\n\n".join(f"{title(m)}\n{m.summary}" for m in meetings[:5])
    hits = retrieve(question, meetings, 4)
    if not hits:
        return "I couldn't find anything about that in the saved meetings."
    return "Most relevant parts of the discussion:\n" + "\n".join(
        f"• [{h['meeting'].title} @ {fmt_ts(h['start'])}] {h['text']}" for h in hits)


def answer(question, meetings, history=None):
    if nlp.llm_available():
        try:
            return _llm_answer(question, meetings, history), nlp.llm_model()
        except Exception as e:
            return _rule_answer(question, meetings) + f"\n\n(LLM unavailable: {type(e).__name__}; offline answer shown.)", "rules"
    return _rule_answer(question, meetings), "rules"
