# Argus: Master Engineering Roadmap 🗺️⚡️

This roadmap outlines the progressive evolution of **Argus** from its core foundation into a fully autonomous personal AI operations center.

---

## 📍 Phase Status Overview

| Phase | Milestone | Focus Area | Status |
| :--- | :--- | :--- | :--- |
| **Phase 1** | **Core Foundation & Swarm Scaffolding** | Architecture, 6 Specialists, Slack Bolt Gateway | ✅ **Completed** |
| **Phase 2** | **Memory & Vector Infrastructure** | Qdrant Container, arXiv Ingestion, StateGraph DAG | ✅ **Completed** |
| **Phase 3** | **Specialist Deep Dives** | CourseWorks RAG, Google Workspace, Apollo, GitHub Radar | ✅ **Completed** |
| **Phase 4** | **Live Slack & Mobile Operations** | Slack Socket Mode, Mobile Testing, Cron Triggers | 🔄 **Current Focus** |
| **Phase 5** | **Autonomous Self-Improvement** | Fine-tuning, Local Ollama/Gemma Fallback | ⏳ **Future** |

---

## 🎯 Phase 3: The Immediate Build Menu

### 1. Academic Co-Pilot & Coursework RAG Engine 📚 (✅ Completed)
* **Objective:** Ground Argus on your exact syllabi, lecture slides, and homework rubrics.
* **Architecture:**
  * File watcher & scanner on `data/academic_docs/` for automatic ingestion.
  * Columbia CourseWorks LMS crawler (`src/services/courseworks_client.py`) supporting API tokens and browser session cookies.
  * Multi-format document parser (`pypdf`, Markdown, text) & sliding-window semantic chunker (`src/services/academic_ingestor.py`).
  * Qdrant collection partition (`domain="academic"`).
* **Deliverable:**
  * Ask: *"Explain slide 14 of lecture 3"* or *"What invariants are tested in Lab 2?"* ➔ Argus quotes your professor's slides verbatim with source citations (`[Course | File | Slide]`).
  * Proactive deadline reminders: 72h, 24h, and 3h urgency alerts with CourseWorks synchronization.

---

### 2. Apollo API & Automated Recruiter Lead Gen 🎯 (✅ Completed)
* **Objective:** Power the cold outreach pipeline with real, verified engineering leads.
* **Architecture:**
  * `src/services/apollo_client.py` connecting to Apollo’s People Search API.
  * Persona targeting: *"VP of Infrastructure"*, *"Head of Machine Learning Systems"*, *"Inference Engineering Manager"*.
  * Company tier filters: Scale AI, Modal, Together AI, CoreWeave, NVIDIA, Anyscale, Lambda Labs.
* **Deliverable:**
  * Auto-discovers 5 fresh leads weekly.
  * Drafts tailored 90-word cold emails referencing their company's tech stack.
  * Logs to `data/career_outreach_tracker.xlsx` with status `DRAFT`.
  * Sends interactive approval cards to Slack.

---

### 3. GitHub Trending & Systems Release Scanner 🐙 (✅ Completed)
* **Objective:** Expand the AI Knowledge Radar beyond papers into open-source code and kernels.
* **Architecture:**
  * Scrapes GitHub REST API for releases & trending repositories (`src/services/github_scanner.py`).
  * Monitors releases for: `vllm-project/vllm`, `sgl-project/sglang`, `triton-lang/triton`, `Dao-AILab/flash-attention`.
  * Synthesizes changelogs, GPU kernel PRs, and architectural shifts into morning briefings.
* **Deliverable:**
  * Real-time framework alerts when a major AI infrastructure engine releases a new version.
  * Daily summary of trending AI systems repos on GitHub.

---

### 4. Executive Calendar & Email Assistant (Google Workspace / Outlook) 📬 (✅ Completed)
* **Objective:** Automate daily agenda triage and priority email handling.
* **Architecture:**
  * Google Calendar API & Gmail API integration (`src/services/google_workspace.py`).
  * Meeting conflict detection & tight turnaround (<15 min buffer) calculation.
  * Priority Inbox classifier: Flags emails from professors (`.edu`) and recruiters while silencing newsletters.
  * One-click reply drafts generated for high-priority threads.
  * Automated OAuth setup script (`scripts/setup_google_auth.py`).
* **Deliverable:**
  * 8:00 AM Morning Briefing: Schedule breakdown + tight turnaround alerts.
  * Interactive one-click reply drafts for pending emails.

---

### 5. Live Slack Workspace Connection & Mobile Testing 📱
* **Objective:** Connect Argus to your actual phone and desktop Slack workspace.
* **Steps:**
  1. Create Slack App at [api.slack.com/apps](https://api.slack.com/apps).
  2. Enable Socket Mode (generates `xapp-...`).
  3. Grant Bot Scopes (`chat:write`, `channels:history`, `im:history`, `app_mentions:read`) and install to workspace (generates `xoxb-...`).
  4. Create channels: `#ai-radar`, `#career-outreach`, `#academic-copilot`, `#calendar-inbox`, `#linkedin-content`.
  5. Add tokens to `.env` and start the daemon.

---

## 🛠️ Systems Engineering Learning Outcomes

Building these modules trains you in:
* **Retrieval Augmented Generation (RAG):** Document parsing, dense vector indexing, chunk overlap tuning, re-ranking.
* **External API Integration:** Rate limiting, pagination, exponential backoff, JSON schema validation.
* **State Machine Serialization:** LangGraph checkpointer persistence and crash-recovery patterns.
* **Asynchronous Event Loops:** Concurrent WebSocket handling with non-blocking worker pools.
