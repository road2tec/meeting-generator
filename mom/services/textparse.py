"""Parse plain-text / SRT / VTT transcripts into segments."""
import re

_TS = r"(\d{1,2}:\d{2}(?::\d{2})?(?:[.,]\d{1,3})?)"
LINE = re.compile(rf"^\s*[\[(]?{_TS}?[\])]?\s*[-–]?\s*([^:\n\[\]]{{1,40}}?)\s*[:：]\s*(.+)$")
SRT_TIME = re.compile(rf"^{_TS}\s*-->\s*{_TS}")


def _secs(ts: str) -> float:
    s = 0.0
    for p in ts.replace(",", ".").split(":"):
        s = s * 60 + float(p)
    return s


def parse_transcript(raw: str):
    """Return list of dict(start, end, speaker, text)."""
    out, cur_t, last_speaker = [], None, "Speaker 1"
    for line in raw.replace("\r", "").split("\n"):
        line = line.strip()
        if not line or line.upper() == "WEBVTT" or re.fullmatch(r"\d+", line):
            continue
        m = SRT_TIME.match(line)
        if m:
            cur_t = (_secs(m[1]), _secs(m[2]))
            continue
        m = LINE.match(line)
        if m and not re.fullmatch(r"[\d:.,]+", m[2].strip()):
            ts, speaker, text = m[1], m[2].strip(), m[3].strip()
            last_speaker = speaker
            start = _secs(ts) if ts else (cur_t[0] if cur_t else None)
            end = cur_t[1] if cur_t else None
        else:
            text, speaker = line, last_speaker
            start, end = cur_t if cur_t else (None, None)
        cur_t = None
        out.append({"start": start, "end": end, "speaker": speaker, "text": text})
    # fill missing timestamps from word counts (~2.6 words / second)
    t = 0.0
    for i, s in enumerate(out):
        dur = max(1.5, len(s["text"].split()) / 2.6)
        if s["start"] is None:
            s["start"] = t
        if s["end"] is None:
            nxt = out[i + 1]["start"] if i + 1 < len(out) else None
            s["end"] = nxt if (nxt is not None and nxt > s["start"]) else s["start"] + dur
        t = s["end"]
    return out
