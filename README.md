<div align="center">

<img src="docs/assets/argus-logo.png" alt="Argus logo" width="140">

# Argus

</div>

<div align="center">

![Python 3.11](https://img.shields.io/badge/Python-3.11-3776AB?style=flat-square&logo=python&logoColor=white)
![OpenAI + Gemini](https://img.shields.io/badge/LLM-OpenAI_%2B_Gemini-4285F4?style=flat-square)
![Qdrant](https://img.shields.io/badge/Vectors-Qdrant-DC382D?style=flat-square)
![Slack Bolt](https://img.shields.io/badge/Interface-Slack_Socket_Mode-4A154B?style=flat-square&logo=slack&logoColor=white)
![Docker](https://img.shields.io/badge/Runs_on-Docker_Compose-2496ED?style=flat-square&logo=docker&logoColor=white)
![License: MIT](https://img.shields.io/badge/License-MIT-green?style=flat-square)

**A hundred-eyed chief of staff for grad school.**
Argus watches your courses, inbox, calendar, job search and research feeds, and reports into one Slack workspace.
It answers from your own files and cites the source of every answer. Nothing leaves your accounts without your click.

[What it can do](#what-argus-can-do) · [Architecture](#architecture) · [Cited answers](#how-a-question-becomes-a-cited-answer) · [Ingestion](#document-ingestion) · [Approvals](#human-in-the-loop) · [Run it](#running-argus)

</div>

---

## What Argus can do

Argus is a set of specialist agents behind one router, the **Chief of Staff**. You talk to it in Slack (channels, DMs, threads, file uploads, voice notes). It also runs on a schedule, so the useful things show up before you ask.

### Academic co-pilot · `#academic-copilot`

| Ask it | What happens |
| :--- | :--- |
| *"What's the difference between minimax and expectimax?"* | Answers from **your own course materials** and cites each claim: `[1] COMSW 4701 · lecture-07.pdf · Slide 18`. If your files don't cover it, it says so. |
| *"Build a cheat sheet for COMS 4701 Exam 3"* | A cited cheat sheet (concepts, formulas, comparison tables, exam traps) as a downloadable PDF. |
| *"Quiz me on lectures 1–5"* / *"mock quiz, 10 questions"* | Practice questions with an answer key, an Anki deck (`.tsv`), or an interactive HTML quiz served at `localhost:8000/quizzes/…`. |
| *"Solve assignment 1"* | **Never auto-solves.** It shows a confirmation card first. Only after **Solve & Generate Document** does it produce a cited worked solution (PDF / MD / HTML). |
| *"Prep me for class"* | A 3-minute pre-class brief: reading takeaways, frameworks, cold-call talking points. These also post automatically about 12 hours before each class. |
| *"What's due this week?"* | Deadlines from CourseWorks, Gradescope and the syllabus, filtered to `today` / `tomorrow` / `this week` / `next week`. |
| *"sync courseworks"*, *"sync gradescope"*, *"sync ed"* | Pulls new files, assignments and events. Gradescope and Ed go through a Playwright browser you can watch over noVNC. |
| Drop a screenshot, PDF, Word, PowerPoint or Excel file in a thread | Reads it and answers in context, alongside your course materials. |

### Calendar and inbox · `#calendar-inbox`

- **Morning briefing (08:00):** today's classes, what's due, open to-dos and inbox highlights.
- **Inbox triage:** important emails arrive with a drafted reply and **Approve & Send** / **Snooze 24h** / **Mark read & archive** buttons.
- **Study blocks:** *"propose study blocks"* finds free 90-minute gaps before your deadlines. **Book** puts them on a dedicated Argus Google Calendar.
- **Meeting dossiers:** about 30 minutes before a non-class meeting, it sends a one-page brief built from your past email threads with the attendees.
- **Natural-language scheduling:** *"Coffee with Priya Thursday 3pm"* becomes a correctly time-zoned calendar event. Office Hours are never treated as blockers.

### Career pipeline · `#career-outreach`

- **Paste a job URL or description:** you get a fit score, keyword gaps, three tailored resume bullets and a hiring-manager outreach draft. The role is logged to an Excel tracker.
- *"Sync recruiting emails"*: classifies interview invites, online assessments (OAs), recruiter replies and rejections, and flags outreach that needs a follow-up.
- *"Interview prep for [company]"*: likely systems questions with a grading rubric.
- Outreach drafts wait for **Approve (Mark Sent)**. Argus tracks the pipeline; you send the message.

### AI Radar · `#ai-radar`

- Every third day at 09:00 it posts a digest of new arXiv papers (cs.DC, cs.AR, cs.LG, cs.AI), GitHub releases and Hacker News threads.
- Questions in the channel are answered **from indexed papers, with links**.

### Project mentor and LinkedIn content

- Guidance on AI-systems projects, plus LinkedIn post drafts. These can be chained: *"take today's top inference paper, tie it to my Triton project, draft a post"* runs AI Radar → Project mentor → LinkedIn content. Drafts carry no source footer.

### Memory and rules

- **Slack memory:** every channel is indexed every 30 minutes. Relevant messages from other channels are cited with permalinks.
- **Profile and rules:** *"remember that…"* and *"from now on…"* become persistent facts and rules (`LEARNINGS.md`). You can edit them in the dashboard.
- **To-dos:** captured from Slack messages, voice notes and CourseWorks, and listed in briefings and the dashboard.

### Mission Control · `localhost:8000`

A local dashboard with:

- health lights for CourseWorks, Google OAuth, Qdrant, Postgres, the browser and Gemini
- one-click job triggers
- a searchable document inspector with per-course re-index
- LLM telemetry with Helpful / Needs work feedback
- a rules editor

> The dashboard has no authentication. Keep port 8000 on a trusted machine or network.

### What runs on its own

| When | Job | Posts to |
| :--- | :--- | :--- |
| 08:00 daily | Morning briefing | `#calendar-inbox`, `#academic-copilot` |
| 15:00 daily | Deadline scan: due items, follow-ups, pending to-dos | `#academic-copilot` |
| 09:00 every 3rd day | AI Radar newsletter | `#ai-radar` |
| every 15 min | Meeting dossier check (fires about 30 min before a meeting) | `#calendar-inbox` |
| every 30 min | Slack memory backfill | silent |
| every 3 h | Pre-class brief check (about 12 h before class) | `#academic-copilot` |
| every 6 h | CourseWorks sync and calendar events | `#argus-logs` |
| every 6 h | Health watchdog (alerts only on failure) | `#argus-logs` |

Each job has a run-once guard: a slow run never overlaps itself, and a daily job posts once a day. A failed run is retried at the next tick, not skipped until tomorrow.

---

## Architecture

![Argus architecture: triggers, entry points, the Chief of Staff router, six specialist agents and shared services](docs/diagrams/architecture.svg)

- **Triggers → Entry.** Slack events arrive over Socket Mode, with no public port. Each message is *claimed once*, so Slack retries can't produce duplicate answers. A thread poller follows threads Argus is part of. Scheduled jobs and dashboard buttons enter the same way.
- **Router.** The Chief of Staff triages by channel and intent. When that isn't enough, an LLM tool planner picks the action. Long-running approvals (outreach) are held in a small LangGraph state graph, so a click hours later resumes the right run.
- **Agents.** Each specialist has its own prompt and tools. All of them share one `BaseAgent` that handles model failover, citations and telemetry.
- **Services.** Only generation goes to a hosted model (OpenAI first, then Gemini). Embeddings run locally (fastembed), so indexing costs no API quota.

### How a question becomes a cited answer

![Eight steps from a Slack message to a reply that lists its sources](docs/diagrams/answer-path.svg)

Retrieved chunks and relevant Slack messages are handed to the model as numbered **SOURCES** and cited inline as `[n]`. The model's own reference list is stripped. Argus then builds the footer **in code**, from the sources the answer actually cites, each with its course, file and page (or a Slack permalink). Uncited retrievals are left out. Drafts that leave Argus (emails, LinkedIn posts) and JSON outputs carry no footer. The mechanism lives in [`src/utils/citations.py`](src/utils/citations.py).

### How course material is found

Nothing in recall is specific to a course or a kind of document. The same steps apply to every course folder that is synced.

- **Which course.** Course names are derived from the folder names: initials (with Roman numerals, so "BA3" finds Business Analytics III), course codes, instructor names and title words, each weighted by how rare it is. A course the request names restricts the search. A tie, or a topic question that names no course, is settled by which course the best-matching passages come from, and then it only nudges the ranking. See [`src/services/course_registry.py`](src/services/course_registry.py).
- **Candidates.** Dense search over the whole index and within the course, plus files whose names carry a distinctive word or a numbered reference from the question ("Babelton", "lecture 18", "HW02").
- **Ranking.** A local cross-encoder (`ACADEMIC_RERANKER`, default `Xenova/ms-marco-MiniLM-L-6-v2`) reads each question and passage together and orders the top candidates, with course, file-name and recency signals on top. For date questions the most recent post wins, and each dated source tells the model what "today" and "tomorrow" meant on the day it was posted.

### Document ingestion

![Every course document type is extracted, chunked, embedded locally and indexed in Qdrant](docs/diagrams/ingestion.svg)

| Format | Extracted as | Citation locator |
| :--- | :--- | :--- |
| PDF | text per page, plus slide images for vision answers | `Slide 12` |
| Word `.docx` / `.doc` | sections by heading, tables as rows (`.doc` via antiword) | `§ Problem 2` |
| PowerPoint `.pptx` | slide text, tables and speaker notes | `Slide 4` |
| Excel `.xlsx` `.xls`, `.csv` `.tsv` | each sheet as a table; numeric datasets summarised as columns plus preview rows | `Sheet Budget` |
| Images `.png` `.jpg` `.heic` `.gif` … | OCR with tesseract (photos without text are skipped) | `Image text (OCR)` |
| Jupyter `.ipynb` | markdown, code and text outputs | `Notebook` |
| `.md` `.txt` `.py` `.tex` `.json` … | plain text | `Document` |
| HTML, RTF | readable text | `Page` |
| `.zip` | every supported file inside | `hw3/Displayer.py · Document` |

Audio, video and CAD files are skipped and reported. Ingestion is incremental: a file is re-read only when its hash changes, and a half-indexed file is retried on the next scan. See [`src/services/document_extractors.py`](src/services/document_extractors.py) and [`src/services/academic_ingestor.py`](src/services/academic_ingestor.py).

### Human in the loop

![Approve-once state machine for outbound actions](docs/diagrams/approvals.svg)

Every button claims its action atomically before acting ([`src/services/pending_actions.py`](src/services/pending_actions.py)):

- A double click, or a click from a second device, gets *"Already handled"*.
- A failed send goes back to pending and says plainly that nothing was sent.
- Email can only be sent from an approval click. Nothing reports a "simulated" send as if it were real.

### Which model answers

![OpenAI first under a spending cap, then Gemini, then three Gemini fallbacks raced in parallel](docs/diagrams/failover.svg)

- **OpenAI first.** With `OPENAI_API_KEY` set, all calls go to OpenAI under a hard cap, split by job:
  - answers people read: `gpt-5-mini` at low reasoning effort (about $0.002 each)
  - full assignment solutions: `gpt-5-mini` at medium effort, with the assignment's pages attached as images (about $0.04 each)
  - tool planning, rule checks and JSON parsing: `gpt-4o-mini`

  Spend is priced per model from the API's own token counts and kept in `data/openai_spend.json`: $0.30 a day and $9 in total by default.
- **Gemini on any OpenAI problem.** An error, a 429 or a reached budget hands the call to `gemini-3.8-flash`. If that fails, three Gemini fallbacks race with the same prompt and images.
- **Benching.** A provider that says *"retry in 3h36m"* (or sends `Retry-After`) is benched for exactly that long, capped at 6 h. A rejected OpenAI key or exhausted credit benches OpenAI for 6 h, so a dead key costs one fast failure instead of one per message.
- **Total outage.** If every model fails, Argus says it couldn't answer and why, and notes when the OpenAI budget was the reason. Course questions still get the raw retrieved excerpts. It never returns a canned answer.

---

## Running Argus

### Containers

| Service | Port | Role |
| :--- | :--- | :--- |
| `argus-core` | `8000` | Slack bot, scheduler, agents, Mission Control |
| `argus-qdrant` | `6333` / `6334` | Vector index (`QDRANT_COLLECTION`, default `argus_corpus`) |
| `argus-postgres` | `5432` | To-do records |
| `argus-browser` | `3000`, `6080` | Playwright server; watch it live at `localhost:6080/vnc.html` |

`argus-core` mounts `./src`, `./data` and your course folder. The image adds `antiword` and `tesseract-ocr` for `.doc` and image ingestion.

### 1. Configure

```bash
cp .env.example .env
```

| Variable | Needed for |
| :--- | :--- |
| `SLACK_BOT_TOKEN`, `SLACK_APP_TOKEN` | Slack (Socket Mode app) |
| `OPENAI_API_KEY`, optional `OPENAI_MODEL` | Primary model. Optional: without it, Gemini answers everything. |
| `OPENAI_DAILY_BUDGET_USD`, `OPENAI_TOTAL_BUDGET_USD`, `OPENAI_PRICE_IN_PER_M`, `OPENAI_PRICE_OUT_PER_M` | Spending cap and the per-token prices it is computed from (defaults: $0.30/day, $9 total, gpt-4o-mini prices) |
| `GEMINI_API_KEY`, optional `GEMINI_MODEL` | Fallback model, or the only model without OpenAI |
| `COURSEWORKS_API_TOKEN`, `COURSEWORKS_BASE_URL` (or `CANVAS_API_TOKEN`) | Course files, assignments, events |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` + `credentials.json` / `token.json` | Gmail and Calendar (`python scripts/setup_google_auth.py`) |
| `COURSE_DOCS_HOST_DIR` | Your course folder on the host (mounted into the container) |
| `ACADEMIC_DOCS_DIR` | Where course files live inside the container |
| `QDRANT_COLLECTION` | Which vector collection to read and write |
| `APOLLO_API_KEY` (optional) | Lead search for outreach. Without it, Argus says it has no leads instead of inventing any. |
| `SLACK_CHANNEL_*`, `USER_TIMEZONE` | Channel names and time zone (default `America/New_York`) |

Set `COURSE_DOCS_HOST_DIR` in `.env` to the folder on your machine that holds your course files; `docker-compose.yml` mounts it into `argus-core`.

### 2. Start

```bash
docker compose up -d --build
docker compose logs -f argus-core
```

For local development, run `python3 main.py --cli` (terminal chat) or `python3 main.py` (Slack daemon) against a running `qdrant` container.

### 3. First index

The first scan embeds every course file locally. This takes a while on a large folder, and later scans only touch changed files. To start it, trigger **Re-index** in Mission Control or wait for the 6-hourly sync.

### Tests

```bash
python3 -m unittest discover tests
```

> **Note:** Several tests use the real `data/` directory and call OpenAI or Gemini when `OPENAI_API_KEY` or `GEMINI_API_KEY` is set. Run them with a throwaway `.env` (no API keys, scratch `QDRANT_COLLECTION`), or they will spend your credit and quota and write to live state.

---

## Repository layout

```
argus/
├── main.py                      # entrypoint: Slack daemon or --cli
├── config.py                    # environment and paths
├── docker-compose.yml, Dockerfile
├── docs/diagrams/               # README diagrams (SVG) + build_diagrams.py to regenerate them
└── src/
    ├── gateway/                 # slack_app (events, buttons, thread poller), ui_cards, slack_formatter, web_server (:8000)
    ├── orchestrator/            # chief_of_staff (router, planner, multi-agent chains), state_graph (approvals)
    ├── agents/                  # base (failover, citations, telemetry), academic, comms_calendar,
    │                            # career_outreach, ai_radar, project_mentor, linkedin_content
    ├── services/                # academic_ingestor, document_extractors, courseworks_client, canvas_client,
    │                            # google_workspace, gradescope_ed_sync, paper_scanner, hn/news/github scanners,
    │                            # pending_actions, todo_manager, health_watchdog, observability
    ├── memory/                  # vector_store (Qdrant + fastembed), slack_memory, user_memory, learnings
    ├── scheduler/cron_runner.py # the 8 scheduled jobs and their run-once guards
    ├── storage/                 # excel_tracker (outreach pipeline), db (Postgres to-dos)
    └── utils/                   # citations, event_filters (Office Hours), formatting helpers
```

To regenerate the diagrams after changing the architecture:

```bash
python3 docs/diagrams/build_diagrams.py
```

---

## License

MIT. Built by [Abhishek](https://github.com/shakeabhishek).
