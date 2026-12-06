"""PDF / DOCX minutes.

PDF: rendered from HTML by headless Edge/Chrome when available (correct Devanagari shaping);
     otherwise falls back to ReportLab (Latin text is perfect, Devanagari may lack ligature shaping).
"""
import io
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from xml.sax.saxutils import escape

from .nlp import fmt_ts

BROWSERS = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
]


def _find_browser():
    env = os.environ.get("PDF_BROWSER")
    if env and Path(env).exists():
        return env
    for p in BROWSERS:
        if Path(p).exists():
            return p
    for n in ("msedge", "microsoft-edge", "google-chrome", "chromium", "chromium-browser", "chrome"):
        if shutil.which(n):
            return shutil.which(n)
    return None


def pdf_from_html(html: str):
    exe = _find_browser()
    if not exe:
        return None
    with tempfile.TemporaryDirectory() as tmp:
        src, out = Path(tmp, "m.html"), Path(tmp, "m.pdf")
        src.write_text(html, encoding="utf-8")
        cmd = [exe, "--headless=new", "--disable-gpu", "--no-sandbox", "--no-pdf-header-footer",
               f"--user-data-dir={Path(tmp, 'profile')}", f"--print-to-pdf={out}", src.as_uri()]
        try:
            subprocess.run(cmd, check=True, timeout=90, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception:
            return None
        return out.read_bytes() if out.exists() and out.stat().st_size > 500 else None


def _register_font():
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    cands = [(r"C:\Windows\Fonts\Nirmala.ttc", 0, r"C:\Windows\Fonts\Nirmala.ttc", 1),
             ("/usr/share/fonts/truetype/noto/NotoSansDevanagari-Regular.ttf", None, "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Bold.ttf", None),
             ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", None, "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", None)]
    for reg, ri, bold, bi in cands:
        if Path(reg).exists():
            try:
                pdfmetrics.registerFont(TTFont("MomFont", reg, subfontIndex=ri or 0))
                pdfmetrics.registerFont(TTFont("MomFont-Bold", bold if Path(bold).exists() else reg, subfontIndex=bi or 0))
                return "MomFont", "MomFont-Bold"
            except Exception:
                continue
    return "Helvetica", "Helvetica-Bold"


def pdf_reportlab(m) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    f, fb = _register_font()
    st = {
        "t": ParagraphStyle("t", fontName=fb, fontSize=20, leading=24, spaceAfter=4),
        "h": ParagraphStyle("h", fontName=fb, fontSize=13, leading=16, spaceBefore=12, spaceAfter=4, textColor=colors.HexColor("#3730a3")),
        "p": ParagraphStyle("p", fontName=f, fontSize=10, leading=14),
        "s": ParagraphStyle("s", fontName=f, fontSize=9, leading=12, textColor=colors.grey),
    }
    P = lambda t, s="p": Paragraph(escape(t or "").replace("\n", "<br/>"), st[s])
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm, bottomMargin=16 * mm,
                            title=f"Minutes of Meeting - {m.title}")
    el = [P(m.title, "t"), P(f"{m.meeting_date:%d %B %Y, %H:%M}  |  Duration {fmt_ts(m.duration)}  |  Participants: {', '.join(m.speakers)}", "s"),
          P("Summary", "h"), P(m.summary or "-")]
    for title, items in (("Decisions", m.decisions), ("Open issues", m.issues)):
        el.append(P(title, "h"))
        el += [P("• " + i.text) for i in items] or [P("None recorded.")]
    el.append(P("Action items", "h"))
    if m.actions:
        rows = [[P("Task"), P("Owner"), P("Due"), P("Status")]] + [
            [P(a.task), P(a.assignee or "-"), P(a.deadline.strftime("%d %b %Y") if a.deadline else "-"), P(a.status)] for a in m.actions]
        t = Table(rows, colWidths=[85 * mm, 32 * mm, 28 * mm, 20 * mm], repeatRows=1)
        t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), .4, colors.lightgrey), ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eef2ff")),
                               ("VALIGN", (0, 0), (-1, -1), "TOP")]))
        el.append(t)
    else:
        el.append(P("None recorded."))
    el += [P("Sentiment", "h"), P(f"{(m.sentiment_label or '-').title()} ({m.sentiment_score}) {m.sentiment_note or ''}"), P("Transcript", "h")]
    for s in m.segments:
        el.append(P(f"[{fmt_ts(s.start)}] {s.speaker}: {s.text}"))
        el.append(Spacer(1, 2))
    doc.build(el)
    return buf.getvalue()


def make_pdf(m, html: str) -> bytes:
    return pdf_from_html(html) or pdf_reportlab(m)


def make_docx(m) -> bytes:
    from docx import Document
    from docx.oxml.ns import qn
    from docx.shared import Pt, RGBColor
    d = Document()
    stl = d.styles["Normal"]
    stl.font.name, stl.font.size = "Calibri", Pt(10.5)
    rpr = stl.element.get_or_add_rPr()
    fonts = rpr.find(qn("w:rFonts"))
    if fonts is not None:
        fonts.set(qn("w:cs"), "Nirmala UI")
    d.add_heading("Minutes of Meeting", 0)
    d.add_heading(m.title, 1)
    p = d.add_paragraph()
    p.add_run(f"Date: {m.meeting_date:%d %B %Y, %H:%M}\nDuration: {fmt_ts(m.duration)}\nParticipants: {', '.join(m.speakers)}\n"
              f"Status: {'Verified' if m.verified else 'Not yet verified'}").font.color.rgb = RGBColor(0x55, 0x55, 0x55)
    d.add_heading("Summary", 2)
    for line in (m.summary or "-").split("\n"):
        d.add_paragraph(line)
    for title, items in (("Decisions", m.decisions), ("Open issues", m.issues)):
        d.add_heading(title, 2)
        if items:
            for i in items:
                d.add_paragraph(i.text, style="List Bullet")
        else:
            d.add_paragraph("None recorded.")
    d.add_heading("Action items", 2)
    if m.actions:
        t = d.add_table(rows=1, cols=4)
        t.style = "Light Grid Accent 1"
        for c, h in zip(t.rows[0].cells, ("Task", "Owner", "Due", "Status")):
            c.text = h
        for a in m.actions:
            r = t.add_row().cells
            r[0].text, r[1].text = a.task, a.assignee or "-"
            r[2].text = a.deadline.strftime("%d %b %Y") if a.deadline else "-"
            r[3].text = a.status
    else:
        d.add_paragraph("None recorded.")
    d.add_heading("Sentiment", 2)
    d.add_paragraph(f"{(m.sentiment_label or '-').title()} ({m.sentiment_score}). {m.sentiment_note or ''}")
    d.add_heading("Transcript", 2)
    for s in m.segments:
        p = d.add_paragraph()
        p.add_run(f"[{fmt_ts(s.start)}] {s.speaker}: ").bold = True
        p.add_run(s.text)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()
