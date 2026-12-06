# Minutes of Meeting Generator

AI-assisted web app that records/uploads meetings, transcribes English / Hindi / Marathi / mixed speech, separates
speakers, and produces structured minutes: summary, decisions, open issues, action items (owner + deadline),
sentiment, reminders, a meeting chatbot, history & comparison, and PDF/DOCX reports.

## Quick start (Windows / macOS / Linux)

```bash
pip install -r requirements.txt
python run.py            # http://127.0.0.1:5000   (set PORT=5055 to change)
python -m unittest discover -s tests -v    # run the tests
```

Register an account, then **New meeting → Record / Upload audio / Paste transcript** (a *Load sample* button is included).
The first audio run downloads the Whisper model (`small` ≈ 460 MB; set `WHISPER_MODEL=tiny` for a fast demo,
`large-v3` for best Hindi/Marathi accuracy). Copy `.env.example` to `.env` to configure.

## Requirement coverage

| # | Requirement | Where |
|---|---|---|
| 1 | Registration / login | `mom/auth.py` – hashed passwords, CSRF, login throttling, per-user data isolation |
| 2 | Record or upload audio | `new_meeting.html` – browser microphone recorder, file upload (wav/mp3/m4a/ogg/webm/flac/mp4…), text/SRT/VTT import |
| 3 | Multilingual ASR | `services/asr.py` – faster-whisper; English, Hindi, Marathi, auto-detect, and a *mixed* mode |
| 4 | Speaker identification + timestamps | `asr.diarize` – pyannote if `HF_TOKEN` is set, otherwise built-in MFCC voice clustering; transcript shows `[mm:ss] Speaker` |
| 5 | Summarisation | `services/nlp.py` – Claude if `ANTHROPIC_API_KEY` is set, else extractive summariser |
| 6 | Decisions & issues | NLP (EN/HI/MR keyword rules or LLM) |
| 7 | Action items, owners, deadlines | NLP + `services/dates.py` (resolves "by Friday", "उद्या", "पुढच्या सोमवारपर्यंत", "20 तारखेपर्यंत" …) |
| 8 | Smart reminders | bell icon (overdue / due ≤3 days, browser notifications) + optional daily e-mail digest (`SMTP_*`) |
| 9 | AI chatbot | `services/chat.py` – BM25 retrieval over all transcripts + LLM; offline fallback answers tasks/decisions/issues/search |
| 10 | History & comparison | Meeting history with full-text search; **Compare** shows carried-over/completed/pending/new tasks, changed/dropped decisions, persisting issues |
| 11 | Sentiment | per-statement, per-speaker, overall + timeline |
| 12 | Dashboard | stats, latest summary, talk time, deadlines, decisions, sentiment trend |
| 13 | PDF / DOCX | `services/reports.py` – PDF via headless Edge/Chrome (correct Devanagari), ReportLab fallback |
| 14 | Editing & verification | inline edit of transcript, speakers (bulk rename), summary, decisions, tasks; "Mark as verified"; regenerate keeps manual edits |

## Notes & limits

* **Without an API key** the app is fully functional but uses heuristic NLP (good for clear, direct statements). Set
  `ANTHROPIC_API_KEY` for much better summaries, action extraction and chat in all three languages.
* Speaker separation without pyannote works well for distinct voices; always verify labels (editing is built in).
* Data lives in `data/` (SQLite + uploaded audio + generated secret key). Back it up; keep it private.
* For production use a real WSGI server (e.g. `waitress-serve --call mom:create_app`), HTTPS, and set `SECRET_KEY`.

## Appearance

Five switchable themes (4 light, 1 dark), a public landing page and a two-panel sign-in. See [docs/THEMES.md](docs/THEMES.md).
Tests: `python -m unittest discover -s tests` and `node --test tests/js/theme.test.js`.
