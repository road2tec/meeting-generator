"""Summaries, decisions, issues, action items and sentiment.

Two engines:
  * LLM  (Anthropic Claude) when ANTHROPIC_API_KEY is set  - best quality, any language.
  * rules (built in, offline)                              - English / Hindi / Marathi heuristics.
"""
import json
import math
import os
import re
from collections import Counter
from datetime import date

from .dates import extract_deadline

WORD = re.compile(r"[\wऀ-ॿ]+", re.UNICODE)
SENT_SPLIT = re.compile(r"(?<=[.!?।])\s+|\n+")

STOP = set("""a an the and or but if so then than that this these those is are was were be been being am do does did
have has had will would shall should can could may might must to of in on at by for with about as into from up out
over under again further once here there when where why how all any both each few more most other some such no nor
not only own same too very just i me my we our you your he him his she her it its they them their what which who
whom okay ok yes yeah well also let lets going get got like one two""".split())
STOP |= set("""है हैं था थे थी और या से को का की के में पर यह वह ये वो हम आप मैं तो भी नहीं कि जो कर करना होगा
आहे आहेत होते आणि किंवा ला चा ची चे मध्ये वर हा हे ही तो ते मी आम्ही तुम्ही नाही पण की जे""".split())

DECISION_EN = r"\b(decided|decision|agreed|agree|approved|approve|finali[sz]ed?|confirmed|resolved|conclude[d]?|we will go with|let'?s go with|go ahead|postpone[d]?|cancel+ed|settled|signed off|green[- ]?light)\b"
DECISION_IN = ["निर्णय", "ठरले", "ठरवले", "ठरवलं", "तय किया", "तय हुआ", "तय करण्यात", "मंजूर", "सहमत", "मान्य", "फैसला", "मान्यता", "अंतिम"]
ISSUE_EN = r"\b(issue|issues|problem|problems|blocker|blocked|concern|concerns|risk|risks|delay|delayed|unresolved|pending|not sure|yet to|open question|unclear|bottleneck|challenge|struggling|failing|bug|outstanding)\b"
ISSUE_IN = ["अडचण", "समस्या", "प्रलंबित", "चिंता", "धोका", "विलंब", "देरी", "उशीर", "मुद्दा", "बाकी आहे", "बाकी है", "प्रश्न", "त्रुटी", "रुका", "रखडले", "अडकले"]
ACTION_EN = r"\b(will|shall|should|need(?:s)? to|has to|have to|must|going to|please|action item|todo|to-do|take care of|responsible for|assigned? to|follow[- ]up|make sure|ensure|i'll|we'll|can you|could you|to be done|deliver|submit|share|send|prepare|complete|finish|update|review|schedule|arrange|write|fix)\b"
ACTION_IN = ["करना है", "करना होगा", "करेगा", "करेगी", "करेंगे", "करूंगा", "करूँगा", "करूंगी", "करूँगी", "देना है", "भेजना है", "भेजेगा",
             "करायचे", "करायचं", "करावे", "करेल", "करीन", "करतो", "करते", "करणार", "पाठवायचे", "पाठवेन", "द्यायचे", "जबाबदारी", "पूर्ण करेन",
             "लिहायचे", "तयार करा", "पूर्ण करा", "करा.", "करो.", "कृपया", "कृपा करून", "ही जबाबदारी"]
ACTION_STRONG = re.compile(r"\b(action item|todo|to-do|assigned? to|responsible for|please|by (?:tomorrow|today|eod|monday|tuesday|wednesday|thursday|friday|saturday|sunday))\b", re.I)

NOT_NAMES = set("""I We You They He She It The This That These Those There Here Okay Ok Yes No Also And But So Then Please Thanks
Thank Good Great Sure Let Lets Can Could Will Would Should Shall Must And Or If When What Why How Who Next Today Tomorrow
Monday Tuesday Wednesday Thursday Friday Saturday Sunday January February March April May June July August September October
November December Team Everyone All Anyone Someone Nobody Also Just Now Well Right Alright Meanwhile However Finally First
Second Third Another Each Both Once Any""".split())

POS_EN = set("""good great excellent happy thanks thank appreciate progress success successful glad perfect awesome smooth completed
done resolved agree agreed confident improve improved improving better well love nice fantastic pleased productive positive
helpful easy ahead wonderful amazing brilliant superb outstanding impressive satisfied delighted proud""".split())
NEG_EN = set("""problem problems issue issues delay delayed late concern concerns risk risks fail failed failure bad worse slow bug bugs
blocked blocker unresolved difficult hard angry upset unhappy disappointed disappointing complaint missed behind confusing
confused wrong error errors crash broken worried worry pending cannot unable frustrating frustrated trouble poor terrible
awful stuck""".split())
POS_IN = ["अच्छा", "अच्छी", "बढ़िया", "बहुत बढ़िया", "शानदार", "धन्यवाद", "आभार", "खुश", "उत्कृष्ट", "सफल", "छान", "उत्तम", "आनंद", "समाधान",
          "मस्त", "चांगले", "चांगला", "चांगली", "उत्तम", "शाबास", "प्रगती"]
NEG_IN = ["समस्या", "अडचण", "देरी", "विलंब", "चिंता", "धोका", "खराब", "गलत", "त्रुटी", "अयशस्वी", "नाराज", "तक्रार", "प्रलंबित", "मुश्किल",
          "कठीण", "उशीर", "चूक", "फेल", "धीमा", "हळू", "रखडले", "अडकले", "निराश"]
NEGATORS = {"not", "no", "never", "n't", "cannot", "without", "hardly"}


def fmt_ts(sec: float) -> str:
    sec = int(sec or 0)
    h, r = divmod(sec, 3600)
    m, s = divmod(r, 60)
    return f"{h:d}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


# ------------------------------------------------------------------ sentiment
def sentence_sentiment(text: str) -> float:
    toks = [w.lower() for w in re.findall(r"[A-Za-z']+", text)]
    pos = neg = 0
    for i, w in enumerate(toks):
        flip = i > 0 and toks[i - 1] in NEGATORS or w.endswith("n't")
        base = w[:-3] if w.endswith("n't") else w
        if base in POS_EN:
            pos, neg = (pos, neg + 1) if flip else (pos + 1, neg)
        elif base in NEG_EN:
            pos, neg = (pos + 1, neg) if flip else (pos, neg + 1)
    for w in POS_IN:
        pos += text.count(w)
    for w in NEG_IN:
        neg += text.count(w)
    return (pos - neg) / (pos + neg + 2)


def label_for(score: float) -> str:
    return "positive" if score > 0.12 else "negative" if score < -0.12 else "neutral"


def sentiment_analysis(segments):
    """segments: list of dicts with speaker/text. Returns (per_segment_scores, summary dict)."""
    scores = [sentence_sentiment(s["text"]) for s in segments]
    weights = [max(1, len(s["text"].split())) for s in segments]
    tot = sum(weights) or 1
    overall = sum(sc * w for sc, w in zip(scores, weights)) / tot
    counts = Counter(label_for(s) for s in scores)
    per_speaker = {}
    for s, sc, w in zip(segments, scores, weights):
        d = per_speaker.setdefault(s["speaker"], [0.0, 0])
        d[0] += sc * w
        d[1] += w
    per_speaker = {k: round(v[0] / v[1], 3) for k, v in per_speaker.items()}
    return scores, {"score": round(overall, 3), "label": label_for(overall),
                    "counts": {k: counts.get(k, 0) for k in ("positive", "neutral", "negative")},
                    "per_speaker": per_speaker}


# ----------------------------------------------------------------- rule engine
def _sentences(segments):
    out = []
    for seg in segments:
        for part in SENT_SPLIT.split(seg["text"]):
            part = part.strip()
            if len(part) > 3:
                out.append({"text": part, "speaker": seg["speaker"], "start": seg.get("start", 0)})
    return out


def _clean(s: str) -> str:
    s = re.sub(r"^(okay|ok|so|alright|right|well|yes|yeah|and|also|then|ठीक आहे|ठीक है|हाँ|हो)[,.\s]+", "", s.strip(), flags=re.I)
    s = s.strip(" -–,")
    return (s[0].upper() + s[1:])[:300] if s else s


def _has_any(text: str, words) -> bool:
    return any(w in text for w in words)


def _similar(a: str, b: str) -> bool:
    ta, tb = set(WORD.findall(a.lower())), set(WORD.findall(b.lower()))
    return bool(ta and tb) and len(ta & tb) / min(len(ta), len(tb)) > 0.75


def _summarize_rules(sents, speakers):
    if not sents:
        return ""
    freq = Counter(w for s in sents for w in WORD.findall(s["text"].lower()) if w not in STOP and len(w) > 2)
    scored = []
    for i, s in enumerate(sents):
        toks = [w for w in WORD.findall(s["text"].lower()) if w not in STOP and len(w) > 2]
        if len(s["text"].split()) < 5 or not toks:
            continue
        sc = sum(freq[w] for w in toks) / math.sqrt(len(toks))
        if _has_any(s["text"].lower(), ["decided", "agreed", "deadline", "important"]) or _has_any(s["text"], DECISION_IN):
            sc *= 1.25
        scored.append((sc, i))
    n = max(3, min(7, len(sents) // 6))
    keep = sorted(i for _, i in sorted(scored, reverse=True)[:n])
    lines = [f"• {_clean(sents[i]['text'])}" for i in keep]
    head = f"Participants: {', '.join(speakers)}." if speakers else ""
    return (head + "\n" if head else "") + "\n".join(lines)


def _find_assignee(sentence, speaker, names):
    low = sentence
    first = None
    for n in names:
        m = re.search(rf"(?<![\w]){re.escape(n)}(?![\w])", low, flags=re.I)
        if m and (first is None or m.start() < first[0]):
            first = (m.start(), n)
    if first:
        return first[1]
    m = re.search(r"\bassign(?:ed)?\s+to\s+([A-Z][a-z]+)", sentence)
    if m:
        return m[1]
    m = re.search(r"\b([A-Z][a-z]{2,})\s+(?:will|should|needs? to|has to|shall|to|is going to|must)\b", sentence)
    if m and m[1] not in NOT_NAMES:
        return m[1]
    m = re.search(r"\b([A-Z][a-z]{2,})[,]?\s+(?:please|can you|could you)\b", sentence)
    if m and m[1] not in NOT_NAMES:
        return m[1]
    if re.search(r"\b(i will|i'll|i can|i am going to|i'm going to|let me)\b", sentence, re.I) or _has_any(
            sentence, ["मैं ", "मी ", "करूंगा", "करूँगा", "करेन", "करीन", "करतो", "करते "]):
        return speaker
    return ""


def _analyze_rules(segments, ref: date):
    sents = _sentences(segments)
    speakers = []
    for s in segments:
        if s["speaker"] not in speakers:
            speakers.append(s["speaker"])
    names = [sp.split()[0] for sp in speakers if not re.match(r"(?i)^(speaker|spk|unknown)\b", sp)]

    decisions, issues, actions = [], [], []
    for s in sents:
        t = s["text"]
        low = t.lower()
        is_q = t.rstrip().endswith("?")
        dec = re.search(DECISION_EN, low) or _has_any(t, DECISION_IN)
        iss = re.search(ISSUE_EN, low) or _has_any(t, ISSUE_IN)
        act = re.search(ACTION_EN, low) or _has_any(t, ACTION_IN)
        deadline = extract_deadline(t, ref)
        assignee = _find_assignee(t, s["speaker"], names)
        if not is_q and act and len(t.split()) >= 4 and not (dec and not (deadline or assignee)):
            score = 1 + (1 if deadline else 0) + (1 if assignee else 0) + (1 if ACTION_STRONG.search(t) else 0)
            if score >= 2 and not _has_any(low, ["we decided", "was decided"]):
                if not any(_similar(t, a["task"]) for a in actions):
                    actions.append({"task": _clean(t), "assignee": assignee, "deadline": deadline})
                continue
        if dec and not is_q and len(t.split()) >= 4:
            if not any(_similar(t, d) for d in decisions):
                decisions.append(_clean(t))
        elif iss and len(t.split()) >= 4:
            resolved = re.search(r"\b(resolved|fixed|solved|completed|done)\b", low)
            if not resolved and not any(_similar(t, d) for d in issues):
                issues.append(_clean(t))
    return {"summary": _summarize_rules(sents, speakers), "decisions": decisions[:15], "issues": issues[:15],
            "actions": actions[:25], "engine": "rules"}


# ------------------------------------------------------------------- LLM engine
def llm_available() -> bool:
    return bool(os.environ.get("ANTHROPIC_API_KEY"))


def llm_model() -> str:
    return os.environ.get("MOM_LLM_MODEL", "claude-sonnet-5-5")


def transcript_text(segments, limit=150_000) -> str:
    lines = [f"[{fmt_ts(s.get('start', 0))}] {s['speaker']}: {s['text']}" for s in segments]
    txt = "\n".join(lines)
    return txt[:limit]


def _extract_json(txt: str):
    a, b = txt.find("{"), txt.rfind("}")
    if a < 0 or b < 0:
        raise ValueError("no JSON in LLM reply")
    return json.loads(txt[a:b + 1])


ANALYSIS_SYSTEM = """You are an expert meeting secretary. You receive a meeting transcript (English, Hindi, Marathi or a mix) with speaker labels and timestamps.
Return ONLY a JSON object, no prose, with this exact shape:
{
 "summary": "concise summary (4-8 sentences or bullet lines starting with '• ') written in the main language of the meeting (English if mixed)",
 "decisions": ["important decisions made"],
 "issues": ["unresolved issues, blockers, risks, open questions"],
 "actions": [{"task": "what must be done", "assignee": "person name or empty string", "deadline": "YYYY-MM-DD or null"}],
 "sentiment": {"label": "positive|neutral|negative", "score": -1.0 to 1.0, "note": "one short sentence on the tone"}
}
Rules: Resolve relative deadlines ("by Friday", "tomorrow", "next week") against the meeting date given by the user. Use speaker names as assignees when a speaker commits ("I will ..."). Never invent facts that are not in the transcript. Keep each item to one sentence."""


def _analyze_llm(segments, ref: date, title: str):
    import anthropic
    client = anthropic.Anthropic()
    user = f"Meeting title: {title}\nMeeting date: {ref.isoformat()} ({ref.strftime('%A')})\n\nTranscript:\n{transcript_text(segments)}"
    resp = client.messages.create(model=llm_model(), max_tokens=4096, system=ANALYSIS_SYSTEM,
                                  messages=[{"role": "user", "content": user}])
    data = _extract_json("".join(b.text for b in resp.content if getattr(b, "text", None)))
    acts = []
    for a in data.get("actions", []) or []:
        if not a.get("task"):
            continue
        dl = None
        if a.get("deadline"):
            try:
                dl = date.fromisoformat(str(a["deadline"])[:10])
            except ValueError:
                dl = extract_deadline(str(a["deadline"]), ref)
        acts.append({"task": str(a["task"])[:400], "assignee": str(a.get("assignee") or "")[:120], "deadline": dl})
    return {"summary": str(data.get("summary", "")).strip(),
            "decisions": [str(x) for x in data.get("decisions", []) if x],
            "issues": [str(x) for x in data.get("issues", []) if x],
            "actions": acts, "sentiment": data.get("sentiment") or {}, "engine": f"llm:{llm_model()}"}


# ------------------------------------------------------------------- public API
def analyze(segments, ref: date, title: str = ""):
    """segments: [{speaker,text,start,end}]. Returns dict incl. per-segment sentiment list."""
    seg_scores, sent = sentiment_analysis(segments)
    result = None
    fallback_note = ""
    if llm_available() and segments:
        try:
            result = _analyze_llm(segments, ref, title)
            ls = result.pop("sentiment", {}) or {}
            if ls.get("label") in ("positive", "neutral", "negative"):
                sent["label"] = ls["label"]
                try:
                    sent["score"] = round(float(ls.get("score", sent["score"])), 3)
                except (TypeError, ValueError):
                    pass
                sent["note"] = str(ls.get("note", ""))
        except Exception as e:  # network / quota / parse problems -> fall back
            result = None
            fallback_note = f"LLM unavailable ({type(e).__name__}); used built-in rules."
    if result is None:
        result = _analyze_rules(segments, ref)
        if fallback_note:
            sent["note"] = fallback_note
    result["sentiment"] = sent
    result["segment_sentiment"] = seg_scores
    return result
