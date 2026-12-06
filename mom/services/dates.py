"""Deadline extraction from English / Hindi / Marathi text."""
import calendar
import re
from datetime import date, timedelta

MONTHS = {
    "january": 1, "jan": 1, "february": 2, "feb": 2, "march": 3, "mar": 3, "april": 4, "apr": 4,
    "may": 5, "june": 6, "jun": 6, "july": 7, "jul": 7, "august": 8, "aug": 8,
    "september": 9, "sept": 9, "sep": 9, "october": 10, "oct": 10, "november": 11, "nov": 11,
    "december": 12, "dec": 12,
}
WD_EN = {"monday": 0, "mon": 0, "tuesday": 1, "tue": 1, "tues": 1, "wednesday": 2, "wed": 2,
         "thursday": 3, "thu": 3, "thur": 3, "thurs": 3, "friday": 4, "fri": 4,
         "saturday": 5, "sat": 5, "sunday": 6, "sun": 6}
WD_IN = {"सोमवार": 0, "मंगळवार": 1, "मंगलवार": 1, "बुधवार": 2, "गुरुवार": 3, "गुरूवार": 3,
         "बृहस्पतिवार": 3, "शुक्रवार": 4, "शनिवार": 5, "रविवार": 6}
NEXT_WORDS_IN = ("पुढच्या", "पुढील", "पुढचा", "अगले", "अगली", "अगला")


def _add_months(d: date, n: int) -> date:
    m = d.month - 1 + n
    y = d.year + m // 12
    m = m % 12 + 1
    return date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


def _safe(y, m, d):
    try:
        return date(y, m, d)
    except ValueError:
        return None


def _day_of_month(ref: date, day: int):
    if not 1 <= day <= 31:
        return None
    for k in (0, 1, 2):
        base = _add_months(ref.replace(day=1), k)
        c = _safe(base.year, base.month, day)
        if c and c >= ref:
            return c
    return None


def extract_deadline(text: str, ref: date):
    """Return a date or None. `ref` is the meeting date."""
    t = text.lower()

    m = re.search(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b", t)
    if m and (d := _safe(int(m[1]), int(m[2]), int(m[3]))):
        return d
    m = re.search(r"\b(\d{1,2})[/\-.](\d{1,2})(?:[/\-.](\d{2,4}))?\b", t)
    if m:
        y = int(m[3]) if m[3] else ref.year
        y += 2000 if y < 100 else 0
        d = _safe(y, int(m[2]), int(m[1]))          # day-first (India)
        if d:
            if not m[3] and d < ref:
                d = _safe(y + 1, int(m[2]), int(m[1])) or d
            return d
    mon_names = "|".join(sorted(MONTHS, key=len, reverse=True))
    m = re.search(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?({mon_names})\b(?:,?\s+(\d{{4}}))?", t)
    m2 = re.search(rf"\b({mon_names})\s+(\d{{1,2}})(?:st|nd|rd|th)?\b(?:,?\s+(\d{{4}}))?", t)
    for mm, di, mi in ((m, 1, 2), (m2, 2, 1)):
        if mm:
            day, mon = int(mm[di]), MONTHS[mm[mi]]
            y = int(mm[3]) if mm[3] else ref.year
            d = _safe(y, mon, day)
            if d and not mm[3] and d < ref:
                d = _safe(y + 1, mon, day)
            if d:
                return d
    m = re.search(r"\b(\d{1,2})(?:st|nd|rd|th)\b", t) or re.search(
        r"(\d{1,2})\s*(?:तारखेपर्यंत|तारखेला|तारखे|तारीख)", text)
    if m:
        d = _day_of_month(ref, int(m[1]))
        if d:
            return d

    # relative words
    if re.search(r"\bday after tomorrow\b", t) or "परसों" in text or "परवा" in text:
        return ref + timedelta(days=2)
    if re.search(r"\b(tomorrow|tmrw)\b", t) or "उद्या" in text or re.search(r"(^|\s)कल(\s|$|[,.])", text):
        return ref + timedelta(days=1)
    if re.search(r"\b(today|tonight|eod|end of (the )?day|asap)\b", t) or "आज" in text:
        return ref
    m = re.search(r"\bin (\d{1,3}|a|one|two|three|four|five|six|seven|ten)\s+(day|days|week|weeks|month|months)\b", t)
    if m:
        words = {"a": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "ten": 10}
        n = int(m[1]) if m[1].isdigit() else words[m[1]]
        unit = m[2]
        if unit.startswith("day"):
            return ref + timedelta(days=n)
        if unit.startswith("week"):
            return ref + timedelta(weeks=n)
        return _add_months(ref, n)
    m = re.search(r"(\d{1,3})\s*(दिवसात|दिवसांत|दिनों में|दिन में|दिवसांनी)", text)
    if m:
        return ref + timedelta(days=int(m[1]))

    # weekdays
    for name, wd in list(WD_EN.items()) + list(WD_IN.items()):
        latin = name in WD_EN
        hay = t if latin else text
        mm = re.search(rf"\b{name}\b" if latin else re.escape(name), hay)
        if mm:
            before = hay[max(0, mm.start() - 14):mm.start()]
            nxt = bool(re.search(r"\bnext\s*$", before)) or any(w in before for w in NEXT_WORDS_IN)
            if nxt:
                return ref - timedelta(days=ref.weekday()) + timedelta(days=7 + wd)
            delta = (wd - ref.weekday()) % 7 or 7
            return ref + timedelta(days=delta)

    if re.search(r"\bnext week\b", t) or "पुढच्या आठवड्यात" in text or "अगले हफ्ते" in text or "अगले सप्ताह" in text:
        return ref - timedelta(days=ref.weekday()) + timedelta(days=11)  # Friday of next week
    if re.search(r"\b(this week|end of (the )?week|eow)\b", t) or "या आठवड्यात" in text or "इस हफ्ते" in text:
        return ref + timedelta(days=(4 - ref.weekday()) % 7)
    if re.search(r"\b(end of (the )?month|month[- ]end|eom)\b", t) or "महिन्याच्या शेवटी" in text or "महीने के अंत" in text:
        return date(ref.year, ref.month, calendar.monthrange(ref.year, ref.month)[1])
    if re.search(r"\bnext month\b", t) or "पुढच्या महिन्यात" in text or "अगले महीने" in text:
        return _add_months(ref, 1)
    return None
