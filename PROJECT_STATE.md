# Argus: Personal AI Swarm & Control Center 👁️⚡️

> **Ground Truth File**: Read by both the Antigravity Desktop App and the `agy` CLI to synchronize context across sessions.

## Overview
**Argus** is an autonomous multi-agent operations center running a hierarchical swarm over Slack Socket Mode.
Named after the mythical all-seeing sentinel, Argus monitors knowledge feeds, school deadlines, emails, and job outreaches 24/7.


## Architecture
- **Gateway**: Slack Bolt with Socket Mode (`src/gateway/slack_app.py`)
- **Orchestrator**: `ChiefOfStaff` (`src/orchestrator/chief_of_staff.py`)
- **Specialists**:
  1. `AIRadarAgent` (`src/agents/ai_radar.py`): AI tech intelligence & morning briefing
  2. `CareerOutreachAgent` (`src/agents/career_outreach.py`): Apollo lead search, LinkedIn messages, Excel tracking
  3. `AcademicAgent` (`src/agents/academic.py`): Syllabus grounding, homework pairing, deadline alerts
  4. `CommsCalendarAgent` (`src/agents/comms_calendar.py`): Email & calendar triage
  5. `ProjectMentorAgent` (`src/agents/project_mentor.py`): AI infrastructure engineering roadmaps
  6. `LinkedInContentAgent` (`src/agents/linkedin_content.py`): Technical thought leadership drafts
- **Storage**: Excel Tracker (`src/storage/excel_tracker.py`)
- **Scheduler**: APScheduler (`src/scheduler/cron_runner.py`) for proactive triggers

## Current Status
- [x] Foundation & Architecture designed
- [x] Project scaffolding & dependencies configured
- [x] Excel Career Tracker implemented
- [x] Base agent & specialist agents implemented
- [x] Chief of Staff Orchestrator implemented
- [x] Slack Bolt Socket Mode gateway & Block Kit UI cards created
- [x] Background cron runner configured
- [x] Connected to GitHub repo: `https://github.com/shakeabhishek/argus-ai`
- [x] Containerized Infrastructure with Docker Compose (`qdrant` + `argus-core`)
- [x] Live Qdrant Vector Store with Web UI (`http://localhost:6333/dashboard`)
- [x] Live Research Paper & Journal Ingestion Pipeline (`src/services/paper_scanner.py`)
- [x] LangGraph StateGraph refactor with SQLite checkpointer & Human-in-the-Loop (`src/orchestrator/state_graph.py`)
- [x] Columbia CourseWorks LMS Integration & Material Crawler (`src/services/courseworks_client.py`)
- [x] Academic Coursework RAG Engine & Sliding-Window Chunker (`src/services/academic_ingestor.py`)
- [x] Grounded Coursework Q&A with Verbatim Slide Citations (`src/agents/academic.py`)
- [x] Google Workspace (Calendar & Gmail) Client (`src/services/google_workspace.py`)
- [x] Google Calendar Meeting Conflict & Tight Turnaround Analyzer (`src/agents/comms_calendar.py`)
- [x] Gmail Priority Inbox Classifier & Auto-Drafting Engine (`src/agents/comms_calendar.py`)
- [x] Google OAuth Setup Utility (`scripts/setup_google_auth.py`)
- [x] Apollo People Search & Recruiter Lead Discovery Client (`src/services/apollo_client.py`)
- [x] Automated 90-Word Cold Outreach & Excel Queueing Pipeline (`src/agents/career_outreach.py`)
- [x] GitHub Framework Release Scanner & CUDA Trending Monitor (`src/services/github_scanner.py`)
- [x] Upgraded Gemini LLM engine to `gemini-3.6-flash` with resilient fallbacks
- [x] Native Slack mrkdwn Formatter Engine (`src/utils/slack_formatter.py`) converting headers, asterisks, bullets, links, and code blocks
- [x] Slack Assistant Experience & Native Shimmer Thinking Effect (`assistant.threads.setStatus`)
- [x] Person-Specific Multi-User Memory Architecture (`src/memory/user_memory.py`): isolated user profiles, automated fact learning, Qdrant episodic memory recall filtered by `user_id`, and profile inspection/clearing commands
- [x] Swarm Rules & Learnings System (`src/memory/learnings_manager.py`): human-readable `LEARNINGS.md` synchronization, prompt-injected operational rules, and conversational `@Argus rule:` commands
- [x] Autonomous Learning Engine (`src/memory/auto_learning.py`): passive observation of natural corrections and conversational feedback with auto-distillation of rules without manual commands
- [x] Channel Topology & Registry (`src/memory/channel_registry.py`): persistent channel ID mapping, channel awareness descriptions, and conversational channel auto-learning
- [x] Multi-Model LLM Resilience Cascade (`src/agents/base.py`): automatic fallback from `gemini-3.6-flash` to `gemini-3.5-flash-lite`, `gemini-3.1-flash-lite`, and latest lite endpoints for zero rate-limit dropouts
- [x] Daily Operational Audit Logger (`src/memory/daily_logger.py`): structured `data/logs/daily_YYYY-MM-DD.jsonl`, cron logging, and `@Argus check logs` audit summaries in Slack
- [x] LangGraph StateGraph Engine (`src/orchestrator/state_graph.py`): Native step-level ACID checkpointing using SQLite WAL mode (`SqliteSaver`), thread rehydration across restarts, human-in-the-loop interrupts (`Command(resume=...)`), and startup crash recovery scanning
- [x] Dedicated Browser Automation Sidecar (`docker/browser/`, `argus-browser` container): Pinned Playwright 1.62.0 WebSocket server (`ws://browser:3000`), Xvfb display `:99`, x11vnc, and HTML5 noVNC live viewer (`http://localhost:6080/vnc.html`) for real-time visual inspection, manual password entry, and 2FA challenge solving
- [x] Ivy-One Agent Browser Subsystem (`src/browser/`): Fixed vocabulary (`goto`, `click`, `fill`, `press`, `wait`, `text`, `screenshot`, `await_code`), portable named sessions (`data/browser_sessions/`), 21-day staleness detection, critical login heuristic anti-poisoning, origin security allowlists (`SecurityOriginError`), credential resolution inside tool, and atomic context cleanup
- [x] Columbia CourseWorks LMS Crawler & Materials Exporter (`src/services/courseworks_client.py`): Downloads lecture slides, readings, assignment rubrics, and pre-class quizzes with size/mtime change detection
- [x] Incremental Academic Ingestion Engine (`src/services/academic_ingestor.py`): SHA-256 persistent registry (`data/academic_ingest_state.json`), instant skipping of unchanged files, and automated cleanup of stale/orphaned vector chunks
- [x] Two-Stage Hybrid Retrieval & Cross-Feature Reranker (`src/services/academic_ingestor.py`): 16-candidate dense retrieval expanded with BM25 lexical token overlap, exact slide number matching, and metadata bonus
- [x] Automated CourseWorks to Google Calendar Sync (`src/services/google_workspace.py`): Categorizes assignments, readings, quizzes, and class sessions with custom emoji badges, 1-hour focus/deadline blocks, 24h & 3h reminders, and cross-process persistent idempotency (`data/synced_calendar_events.json`)
- [x] Periodic 6-Hour Scraping & Calendar Sync Cron (`src/scheduler/cron_runner.py`): Background APScheduler job scanning materials and syncing calendars
- [x] Repository Security & Secret Leak Prevention: Hardened `.gitignore` covering `credentials.json`, `token.json`, `client_secret*.json`, `.env*`, and database WAL files; verified 100% clean git commit history ready for public open-source sharing
- [x] Automated Test Suite: 42/42 tests passing across all test suites (including `test_academic_copilot.py`, `test_google_workspace.py`, `test_browser_tool.py`, `test_state_graph.py`)

## Running & Deploying the System
```bash
# Development: Run local host session
.venv/bin/python main.py

# Deployment: Package into Docker image and run containerized
./scripts/deploy.sh

# Peep into the live browser automation window (noVNC):
open http://localhost:6080/vnc.html

# View live Docker container logs
docker logs -f argus-core
docker logs -f argus-browser
```
