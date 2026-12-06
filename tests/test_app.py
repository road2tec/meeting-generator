import re
import tempfile
import time
import unittest
from datetime import date

from mom import create_app
from mom.services import nlp
from mom.services.dates import extract_deadline
from mom.services.textparse import parse_transcript

SAMPLE = """[00:00] Priya: Good morning everyone. Let's start the weekly project sync.
[00:12] Rahul: The login module is complete, but we have an issue with the payment gateway integration. It is still unresolved.
[00:30] Priya: We decided to postpone the payment feature to the next sprint and focus on the attendance module first.
[00:48] Amit: Agreed. I will finish the attendance API by Friday.
[01:05] Priya: Rahul, please share the payment gateway documentation with the team by tomorrow.
[01:40] Sneha: मी UI चे डिझाइन पुढच्या सोमवारपर्यंत पूर्ण करेन.
[01:55] Priya: बहुत बढ़िया. Amit, तुम्हाला test cases लिहायचे आहेत, 20 तारखेपर्यंत करा.
[02:10] Amit: Great progress team, I am happy with how this is going.
"""


class Units(unittest.TestCase):
    ref = date(2026, 12, 7)  # a Monday

    def test_dates(self):
        d = lambda t: extract_deadline(t, self.ref)
        self.assertEqual(d("by tomorrow"), date(2026, 12, 8))
        self.assertEqual(d("by Friday"), date(2026, 12, 11))
        self.assertEqual(d("next Monday"), date(2026, 12, 14))
        self.assertEqual(d("on 15 January"), date(2027, 1, 15))
        self.assertEqual(d("2026-12-31"), date(2026, 12, 31))
        self.assertEqual(d("by the 20th"), date(2026, 12, 20))
        self.assertEqual(d("end of the month"), date(2026, 12, 31))
        self.assertEqual(d("in 3 days"), date(2026, 12, 10))
        self.assertEqual(d("उद्या पर्यंत"), date(2026, 12, 8))
        self.assertEqual(d("पुढच्या सोमवारपर्यंत"), date(2026, 12, 14))
        self.assertEqual(d("20 तारखेपर्यंत"), date(2026, 12, 20))
        self.assertIsNone(d("we talked about the budget"))

    def test_parse(self):
        segs = parse_transcript(SAMPLE)
        self.assertEqual(len(segs), 8)
        self.assertEqual(segs[1]["speaker"], "Rahul")
        self.assertEqual(segs[1]["start"], 12)
        srt = "1\n00:00:01,000 --> 00:00:03,000\nAlice: Hello there\n"
        self.assertEqual(parse_transcript(srt)[0]["speaker"], "Alice")

    def test_rules(self):
        segs = parse_transcript(SAMPLE)
        r = nlp._analyze_rules(segs, self.ref)
        owners = {a["assignee"] for a in r["actions"]}
        self.assertTrue({"Amit", "Rahul", "Sneha"} <= owners, r["actions"])
        self.assertTrue(any("postpone" in d for d in r["decisions"]))
        self.assertTrue(any("payment gateway" in i for i in r["issues"]))
        self.assertTrue(r["summary"])

    def test_sentiment(self):
        self.assertGreater(nlp.sentence_sentiment("Great progress, I am happy"), 0.12)
        self.assertLess(nlp.sentence_sentiment("This is a serious problem and a big delay"), -0.12)
        self.assertGreaterEqual(nlp.sentence_sentiment("This is not good"), -1)
        self.assertLess(nlp.sentence_sentiment("This is not good"), 0)


class Integration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import os
        os.environ.pop("ANTHROPIC_API_KEY", None)
        cls.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        os.environ["MOM_DATA_DIR"] = cls.tmp.name
        cls.app = create_app({"TESTING": True, "WTF_CSRF_ENABLED": False})
        cls.c = cls.app.test_client()

    def _login(self, c, email="a@example.com"):
        c.post("/register", data={"name": "Asha", "email": email, "password": "Passw0rd!", "confirm": "Passw0rd!"})

    def _make(self, c, title="Sync"):
        r = c.post("/meetings/create", data={"title": title, "language": "en", "transcript": SAMPLE})
        self.assertEqual(r.status_code, 200, r.data)
        mid = r.get_json()["id"]
        for _ in range(60):
            st = c.get(f"/api/meetings/{mid}/status").get_json()
            if st["status"] in ("ready", "failed"):
                break
            time.sleep(0.2)
        self.assertEqual(st["status"], "ready", st)
        return mid

    def test_full_flow(self):
        c = self.app.test_client()
        self.assertIn(b"Get started", c.get("/").data)                 # public landing
        self.assertEqual(c.get("/meetings").status_code, 302)         # login required
        self.assertEqual(c.get("/api/reminders").status_code, 401)
        r = c.post("/register", data={"name": "A", "email": "x@example.com", "password": "short", "confirm": "short"})
        self.assertEqual(r.status_code, 400)
        self._login(c)
        self.assertEqual(c.get("/").status_code, 200)
        mid = self._make(c)
        page = c.get(f"/meetings/{mid}")
        self.assertEqual(page.status_code, 200)
        self.assertIn("Priya".encode(), page.data)
        m = c.get(f"/meetings/{mid}").data.decode()
        self.assertIn("attendance", m)

        # edit transcript / speakers / summary / actions
        from mom.models import ActionItem, Segment
        with self.app.app_context():
            sid = Segment.query.filter_by(meeting_id=mid).first().id
            aid = ActionItem.query.filter_by(meeting_id=mid).first().id
        self.assertEqual(c.patch(f"/api/segments/{sid}", json={"text": "Edited text"}).status_code, 200)
        self.assertEqual(c.post(f"/api/meetings/{mid}/rename-speaker", json={"old": "Priya", "new": "Priya S"}).get_json()["updated"], 4)
        self.assertEqual(c.patch(f"/api/meetings/{mid}", json={"summary": "S", "verified": True}).status_code, 200)
        self.assertEqual(c.patch(f"/api/actions/{aid}", json={"status": "done", "deadline": "2026-12-01"}).status_code, 200)
        self.assertEqual(c.patch(f"/api/actions/{aid}", json={"deadline": "bad"}).status_code, 400)
        self.assertEqual(c.post(f"/api/meetings/{mid}/actions", json={"task": "Book room", "assignee": "Asha", "deadline": "2020-01-01"}).status_code, 200)
        self.assertEqual(c.post(f"/api/meetings/{mid}/reanalyze").status_code, 200)

        # reminders include the overdue manual task
        items = c.get("/api/reminders").get_json()["items"]
        self.assertTrue(any(i["task"] == "Book room" and i["overdue"] for i in items))

        # chatbot (offline)
        a = c.post("/api/chat", json={"question": "What decisions were made?", "meeting_id": mid}).get_json()
        self.assertIn("postpone", a["answer"])
        a = c.post("/api/chat", json={"question": "pending tasks for Rahul"}).get_json()
        self.assertIn("payment gateway", a["answer"].lower())

        # exports
        pdf = c.get(f"/meetings/{mid}/export.pdf")
        self.assertEqual(pdf.status_code, 200)
        self.assertTrue(pdf.data.startswith(b"%PDF"))
        docx = c.get(f"/meetings/{mid}/export.docx")
        self.assertTrue(docx.data.startswith(b"PK"))

        # compare, tasks, history
        mid2 = self._make(c, "Sync 2")
        self.assertEqual(c.get(f"/compare?a={mid}&b={mid2}").status_code, 200)
        self.assertEqual(c.get("/tasks?status=all").status_code, 200)
        self.assertIn("Sync 2", c.get("/meetings?q=attendance").data.decode())

        # isolation between users
        other = self.app.test_client()
        self._login(other, "b@example.com")
        self.assertEqual(other.get(f"/meetings/{mid}").status_code, 404)
        self.assertEqual(other.patch(f"/api/segments/{sid}", json={"text": "x"}).status_code, 404)
        self.assertEqual(other.get(f"/meetings/{mid}/export.pdf").status_code, 404)
        self.assertEqual(other.post("/api/chat", json={"question": "x", "meeting_id": mid}).status_code, 404)

        self.assertEqual(c.delete(f"/api/meetings/{mid}").status_code, 200)
        self.assertEqual(c.get(f"/meetings/{mid}").status_code, 404)

    def test_upload_validation(self):
        c = self.app.test_client()
        self._login(c, "v@example.com")
        import io
        r = c.post("/meetings/create", data={"audio": (io.BytesIO(b"x"), "evil.exe")})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(c.post("/meetings/create", data={}).status_code, 400)

    def test_csrf_enforced(self):
        app = create_app({"TESTING": True, "WTF_CSRF_ENABLED": True})
        c = app.test_client()
        r = c.post("/login", data={"email": "a", "password": "b"})
        self.assertEqual(r.status_code, 400)


if __name__ == "__main__":
    unittest.main()
