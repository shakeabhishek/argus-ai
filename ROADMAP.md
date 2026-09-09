# Argus: Master Engineering Roadmap 🗺️⚡️

This roadmap outlines the progressive evolution of **Argus** from its core foundation into a fully autonomous personal AI operations center.

---

## 📍 Phase Status Overview

| Phase | Milestone | Focus Area | Status |
| :--- | :--- | :--- | :--- |
| **Phase 1** | **Core Foundation & Swarm Scaffolding** | Architecture, 6 Specialists, Slack Bolt Gateway | ✅ **Completed** |
| **Phase 2** | **Memory & Vector Infrastructure** | Qdrant Container, arXiv Ingestion, StateGraph DAG | ✅ **Completed** |
| **Phase 3** | **Specialist Deep Dives (Current)** | Academic RAG, Apollo Lead Gen, GitHub Radar | 🔄 **Up Next** |
| **Phase 4** | **External Comms & Integrations** | Google Workspace / Outlook, Canvas LMS | ⏳ **Queued** |
| **Phase 5** | **Autonomous Self-Improvement** | Fine-tuning, Local Ollama/Gemma Fallback | ⏳ **Future** |

---

## 🎯 Phase 3: The Immediate Build Menu (Pick Your Priority)

### 1. Academic Co-Pilot & Coursework RAG Engine 📚
* **Objective:** Ground Argus on your exact syllabi, lecture slides, and homework rubrics.
* **Architecture:**
  * File watcher on `data/academic_docs/` for automatic ingestion.
  * Multi-format document parser (`pypdf`, Markdown, text).
  * Sliding-window semantic chunker with course and lecture metadata tagging.
  * Qdrant collection partition (`domain="academic"`).
* **Deliverable:**
  * Ask: *"Explain slide 14 of lecture 3"* or *"What invariants are tested in Lab 2?"* ➔ Argus quotes your professor's slides verbatim with citations.
  * Proactive deadline reminders: 72h, 24h, and 3h before assignments are due.

---

### 2. Apollo API & Automated Recruiter Lead Gen 🎯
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

### 3. GitHub Trending & Systems Release Scanner 🐙
* **Objective:** Expand the AI Knowledge Radar beyond papers into open-source code and kernels.
* **Architecture:**
  * Scrapes GitHub GraphQL / REST API for trending repositories in `python`, `cuda`, `c++`.
  * Monitors releases for: `vllm-project/vllm`, `sgl-project/sglang`, `triton-lang/triton`, `Dao-AILab/flash-attention`.
  * Diffs changelogs to extract performance benchmarks, new kernel PRs, and architectural shifts.
* **Deliverable:**
  * Real-time Slack alert when a major AI infrastructure framework releases a new version.
  * Daily summary of the top 3 fastest-growing AI systems repos on GitHub.

---

### 4. Executive Calendar & Email Assistant (Google Workspace / Outlook) 📬
* **Objective:** Automate daily agenda triage and priority email handling.
* **Architecture:**
  * Google Calendar API / Microsoft Graph API integration.
  * Meeting conflict detection & smart buffer calculation.
  * Priority Inbox classifier: Flags emails from professors, recruiters, and collaborators while silencing newsletters.
* **Deliverable:**
  * 8:00 AM Morning Slack Briefing: Schedule breakdown + tight turnaround alerts.
  * One-click reply drafts for pending emails.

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
