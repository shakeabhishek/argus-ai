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
- [x] Automated Unit Test suite (7/7 passing)
- [ ] User provides `SLACK_BOT_TOKEN`, `SLACK_APP_TOKEN`, and `GEMINI_API_KEY` in `.env`




## Running the System
```bash
# Install dependencies
pip install -r requirements.txt

# Run the swarm daemon
python main.py
```
