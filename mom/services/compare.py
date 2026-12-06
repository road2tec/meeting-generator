"""Compare two meetings: carried-over / completed / new tasks, changed decisions."""
import difflib
import re


def _norm(t):
    return re.sub(r"\s+", " ", re.sub(r"[^\wऀ-ॿ ]", "", t.lower())).strip()


def _ratio(a, b):
    return difflib.SequenceMatcher(None, _norm(a), _norm(b)).ratio()


def _match(items_a, items_b, key, lo=0.55):
    """Greedy best-match pairing. Returns (pairs, only_a, only_b)."""
    used, pairs = set(), []
    for a in items_a:
        best, bi = 0, None
        for i, b in enumerate(items_b):
            if i in used:
                continue
            r = _ratio(key(a), key(b))
            if r > best:
                best, bi = r, i
        if bi is not None and best >= lo:
            used.add(bi)
            pairs.append((a, items_b[bi], best))
    matched_a = {id(p[0]) for p in pairs}
    return pairs, [a for a in items_a if id(a) not in matched_a], [b for i, b in enumerate(items_b) if i not in used]


def compare(a, b):
    """a = earlier meeting, b = later meeting."""
    t_pairs, t_only_a, t_only_b = _match(a.actions, b.actions, lambda x: x.task)
    d_pairs, d_only_a, d_only_b = _match(a.decisions, b.decisions, lambda x: x.text, lo=0.5)
    i_pairs, i_only_a, i_only_b = _match(a.issues, b.issues, lambda x: x.text, lo=0.5)

    def st(x): return {"task": x.task, "assignee": x.assignee, "deadline": x.deadline, "status": x.status}

    carried = [{"before": st(x), "after": st(y)} for x, y, _ in t_pairs]
    return {
        "tasks": {
            "carried": carried,
            "still_pending": [c for c in carried if c["after"]["status"] == "pending"],
            "completed_since": [st(x) for x in t_only_a if x.status == "done"] + [c["after"] for c in carried if c["after"]["status"] == "done"],
            "pending_not_rediscussed": [st(x) for x in t_only_a if x.status == "pending"],
            "new": [st(y) for y in t_only_b],
        },
        "decisions": {
            "unchanged": [{"before": x.text, "after": y.text} for x, y, r in d_pairs if r >= 0.85],
            "changed": [{"before": x.text, "after": y.text} for x, y, r in d_pairs if r < 0.85],
            "dropped": [x.text for x in d_only_a],
            "new": [y.text for y in d_only_b],
        },
        "issues": {
            "persisting": [{"before": x.text, "after": y.text} for x, y, _ in i_pairs],
            "resolved": [x.text for x in i_only_a],
            "new": [y.text for y in i_only_b],
        },
        "sentiment": {"before": (a.sentiment_label, a.sentiment_score), "after": (b.sentiment_label, b.sentiment_score)},
    }
