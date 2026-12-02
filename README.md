# Argus: Autonomous Multi-Agent Control Center 👁️⚡️

<div align="center">

![Python 3.11+](https://img.shields.io/badge/Python-3.11+-3776AB?style=flat-square&logo=python&logoColor=white)
![Qdrant](https://img.shields.io/badge/Vector_DB-Qdrant_v1.12-DC382D?style=flat-square&logo=qdrant&logoColor=white)
![Docker](https://img.shields.io/badge/Container-Docker_Compose-2496ED?style=flat-square&logo=docker&logoColor=white)
![LangGraph](https://img.shields.io/badge/Orchestration-StateGraph_DAG-FF6F00?style=flat-square)
![Slack Bolt](https://img.shields.io/badge/Interface-Slack_Socket_Mode-4A154B?style=flat-square&logo=slack&logoColor=white)
![Google Gemini](https://img.shields.io/badge/Inference-Gemini_3.8_Flash-4285F4?style=flat-square&logo=google&logoColor=white)
![Langfuse](https://img.shields.io/badge/Observability-Langfuse_Telemetry-10B981?style=flat-square)
![License: MIT](https://img.shields.io/badge/License-MIT-green?style=flat-square)

**An event-driven, production-grade AI control plane orchestrating specialized agent swarms over Slack Socket Mode & Mission Control.**  
*Engineered with cyclical state machines, durable ACID checkpointing, hybrid Qdrant RAG, Playwright browser automation, Langfuse telemetry, and human-in-the-loop Slack Block Kit controls.*

[Feature Suite](#-feature-suite) • [Architecture](#-system-architecture) • [State Machine & DAG](#-cyclical-stategraph--dag-engine) • [Vector Memory (Qdrant)](#-tiered-memory--vector-retrieval-qdrant) • [Mission Control & APIs](#-mission-control-web-dashboard) • [Quickstart](#-quickstart--deployment)

</div>

---

## Executive Summary

**Argus** is an autonomous personal AI operating system built from the ground up for high-throughput task triage, technical research aggregation, and automated outreach pipelines.

Unlike naive prompt wrappers or monolithic chatbots, Argus enforces:
1. **Context Isolation**: Independent domain agents (AI Research Scout, Academic Co-Pilot, Career Pipeline, Systems Mentor) operate in isolated scopes to prevent context pollution and token bloat.
2. **Deterministic State Transitions**: Built upon a **LangGraph-style Cyclical Directed Acyclic Graph (DAG)** with deterministic routing, eliminating open-loop hallucination spirals.
3. **Durable Human-in-the-Loop (HITL) Checkpointing**: Irreversible actions (cold email dispatch, LinkedIn messaging) trigger state interrupts that persist to SQLite, allowing asynchronous multi-hour review via Slack interactive buttons.
4. **Unified Hybrid Retrieval (Dense + Sparse)**: Real-time research ingestion from arXiv and technical journals auto-vectorized into a containerized **Qdrant** cluster with metadata payload indexing.

---

## 🚀 Feature Suite

### 1. Academic & Finals Superpowers (`AcademicAgent` + `argus-browser`)
- **CourseWorks Full Sync + Gradescope & Ed Discussion Scraping**: Syncs syllabi, lecture slides, assignments, and readings across all enrolled Columbia CourseWorks courses, plus Playwright-powered scraping of **Gradescope** deadlines and **Ed Discussion** TA clarifications (`sync gradescope`, `sync ed`).
- **Exam Cheat-Sheet PDF & Markdown Generator**: Ask *"Build a cheat sheet for COMS 4701 Exam 3"* or *"Formula sheet for FP&A"* — compiles high-yield concepts, LaTeX formulas, and comparison tables from Qdrant, renders a downloadable multi-page `.pdf`, and uploads it directly into your Slack thread.
- **Button-Gated Assignment Solver (`[Solve & Generate Document]`)**: Asking Argus to solve an assignment (e.g., *"solve assignment 1"*) NEVER auto-solves—it presents an explicit Slack confirmation card. Only after clicking **`[Solve & Generate Document]`** does Argus produce a full step-by-step worked solution exported as downloadable `.pdf`, `.md`, and printable `.html` documents returned straight in-thread and at `/exports/<filename>`.
- **Interactive HTML Mock Quiz Generator (with Shareable Link)**: Ask *"Generate a mock quiz for lectures 1-5 for 10 questions with solutions"* — targets those exact lecture/handout files in Qdrant, builds a self-contained dark-mode interactive quiz app (live grading, progress bar, per-question solution & slide-citation toggles, print-to-PDF), serves it at **`http://localhost:8000/quizzes/<file>.html`**, and returns the clickable link + standalone HTML attachment in Slack (plus Anki `.tsv` flashcard decks via *"quiz me / flashcards"*).
- **Automated Pre-Class Prep Briefs**: Scheduled every 3 hours (and on demand via *"prep me for class"*), auto-posts a 3-minute briefing ~12 hours before each upcoming class with core reading takeaways, key frameworks, and 3 cold-call talking points.
- **Inline Slack File & Screenshot Analysis**: Drop problem screenshots (`.png`/`.jpg`), PDF case studies, or Excel models (`.xlsx`/`.csv`) directly into `#academic-qna` or any thread — Argus downloads, parses, and analyzes them inline with Gemini Vision + course context.
- **Rich Visual Rendering & Live Agent Steps**: Automatically renders ` ```latex ` equations as crisp 200-DPI PNGs, ` ```mermaid ` diagrams via `mermaid.ink`, Markdown pipe tables as aligned monospace blocks, and real-time behind-the-scenes Slack status updates (`assistant.threads.setStatus`).

### 2. Calendar, Gmail & Execution Autopilot (`CommsCalendarAgent`)
- **Zero-Trust Outbound Approval Gate (`approved_by_user=True` Required)**: Every outbound email or outreach message is structurally locked inside `GoogleWorkspaceClient.send_email()` behind an explicit human-in-the-loop gate—nothing ever leaves Gmail or outreach pipelines until you click **`[Approve & Send Email]`** / **`[Approve & Send]`** in Slack.
- **Interactive Slack Inbox Triage Desk**: High-priority emails in `#calendar-inbox` include drafted replies and interactive Block Kit buttons: **`[Approve & Send Draft]`**, **`[Snooze 24h]`**, and **`[Mark Read & Archive]`** (persisted via `data/pending_actions.json`).
- **Smart Deep-Work & Study Timeblocking**: Ask *"Propose study blocks"* or trigger from Mission Control — scans open 90-minute gaps on Google Calendar ahead of upcoming deliverables and presents interactive **`[Book Block]`** / **`[Skip]`** Slack cards.
- **Auto Meeting & Coffee-Chat Prep Dossiers**: Runs every 15 minutes (and on demand via *"meeting dossier"*), automatically pulling prior Gmail threads with attendees ~30 minutes before non-class meetings and posting a 1-page briefing with talking points.
- **Timeframe-Aware Deadlines & Zero-Clutter Calendar Sync**: Asking *"what assignments are due for today?"* filters strictly to today's `America/New_York` date window (supporting `today`, `tomorrow`, `this week`, `next week`, `all deadlines`), while strictly filtering out TA Office Hours (`OH`) from calendar blockers.

### 3. Career & Recruiting Command Center (`CareerOutreachAgent`)
- **URL-to-Tailored Application & Resume Diff**: Paste any job posting URL or JD into `#career-outreach` — Argus scrapes the role, scores fit (`X/10`), highlights keyword gaps, drafts 3 tailored resume bullet diffs + a hiring-manager cold outreach message, and auto-logs the role into `data/career_outreach_tracker.xlsx`.
- **Gmail Recruiting Pipeline Sync**: Ask *"sync recruiting emails"* — scans Gmail for interview invites, OAs, recruiter replies, and rejections, classifies pipeline stages, and highlights stale outreach needing a 5-day follow-up nudge.
- **Company & AI Systems Interview Simulator**: Ask *"Interview prep for [Company]"* — combines recent research context from Qdrant (`AIRadar`) with AI infrastructure architecture questions and staff-level rubric grading.

### 4. Observability, Fast Failover & Unified Health Watchdog (`BaseAgent` + Langfuse)
- **Fast Single-Attempt Gemini Parallel Failover**: Uses `HttpRetryOptions(attempts=1)` with a 90s cooldown cache on `503`/`429` models and parallel racing across backup Gemini Flash/Flash-Lite pools so transient AI Studio demand spikes resolve in ~3–10 seconds instead of stalling.
- **Langfuse Telemetry + Slack `👍` / `👎` Feedback**: Instruments every LLM generation with latency, model, failover status, and RAG citation count (`data/traces.jsonl` + asynchronous Langfuse HTTP Ingestion API on `:3100`). Responses include compact **`👍 Helpful`** / **`👎 Needs Work`** Slack buttons that log scores directly into Langfuse and Mission Control.
- **Unified Health & Credential Watchdog**: Monitors **CourseWorks API**, **Google Workspace OAuth**, **Qdrant**, **PostgreSQL**, **Playwright Browser**, and **Gemini LLM** every 6 hours (or via `health` / `status` in Slack) and posts immediate rate-limited Slack alerts if any token returns `401`/`403` or a service degrades.

### 5. Cross-Agent Workflows, Voice Capture & Mission Control UI
- **Multi-Agent Collaboration Chains (`ChiefOfStaff.run_multi_agent_chain`)**:
  - *Research-to-Portfolio-to-LinkedIn*: *"Take today's top inference paper, tie it to my Triton project, and draft a LinkedIn post"* (`AIRadar` → `ProjectMentor` → `LinkedInContent`).
  - *Unified Tomorrow Executive Brief*: *"Prep me for tomorrow"* (`AcademicAgent` + `CommsCalendarAgent` + `CareerOutreachAgent`).
- **Voice-Note Quick Capture**: Upload an audio clip (`.m4a`, `.mp3`, `.wav`, `.ogg`, `.webm`) in Slack DM or any thread — Argus transcribes it natively with Gemini multimodal audio and routes the spoken intent straight into Todos, Calendar, Rules, or Q&A.
- **Minimalist Native-Table Slack Widgets & `#argus-logs` Routing**: Replaces verbose text/emoji dumps with color-coded Slack Block Kit `table` widgets (`Due Today`, `Upcoming`, `Schedule`, `System Health`, `Action Items`) with shortened course labels. All operational logs (CourseWorks scrapes, Google Calendar syncs, Slack memory backfill, health watchdog heartbeats, auth alerts) route cleanly to `#argus-logs` (`src/gateway/slack_logger.py`) so primary channels stay uncluttered.
- **Interactive Mission Control Web Dashboard (`http://localhost:8000`)**: Live Health Watchdog lights, one-click manual cron triggers, searchable Qdrant Course Document Inspector with single-course **Re-Index**, live LLM Telemetry & Slack Feedback panel (with direct Langfuse link), and an inline Operational Rules (`LEARNINGS`) editor.

---

## 🏗️ System Architecture

```mermaid
flowchart TD
    subgraph ClientLayer ["Client & Interface Layer"]
        Slack["Slack Client (Desktop / Mobile)"]
        CLI["Argus Terminal CLI (main.py)"]
    end

    subgraph GatewayLayer ["Gateway & Ingestion Layer"]
        SocketGateway["Slack Bolt Socket Mode Gateway<br/>(WebSocket / Zero-Port Forwarding)"]
        BlockKit["Block Kit UI Engine<br/>(Interactive Approval Cards)"]
    end

    subgraph OrchestrationLayer ["Control Plane (Chief of Staff)"]
        StateGraph["ArgusStateGraph Engine<br/>(Typed ArgusState)"]
        TriageNode["Intent & Channel Triage Node"]
        Checkpointer[("SQLite ACID Checkpointer<br/>(argus_state_graph.db)")]
    end

    subgraph Specialists ["Specialist Worker Swarm"]
        Radar["AIRadarAgent<br/>(arXiv, Journals, Systems)"]
        Career["CareerOutreachAgent<br/>(Apollo, LinkedIn, Excel)"]
        Academic["AcademicAgent<br/>(Syllabi, Coursework RAG)"]
        Comms["CommsCalendarAgent<br/>(Agenda & Inbox Triage)"]
        Mentor["ProjectMentorAgent<br/>(AI Infra Architecture)"]
        Content["LinkedInContentAgent<br/>(Technical Thought Leadership)"]
    end

    subgraph StorageLayer ["Persistence & Vector Engine"]
        Qdrant[("Qdrant Vector DB<br/>(HNSW Cosine Index / Port 6333)")]
        ExcelStore[("Excel Pipeline Tracker<br/>(career_outreach_tracker.xlsx)")]
        ArxivAPI["arXiv REST / Atom API<br/>(cs.DC, cs.AR, cs.LG, cs.AI)"]
    end

    Slack <--> SocketGateway
    CLI <--> StateGraph
    SocketGateway <--> BlockKit
    SocketGateway <--> StateGraph

    StateGraph <--> TriageNode
    StateGraph <--> Checkpointer
    TriageNode --> Specialists

    Radar <--> ArxivAPI
    Radar --> Qdrant
    Career <--> ExcelStore
    Specialists --> StateGraph
    StateGraph --> Qdrant
```

---

## 🔄 Cyclical StateGraph & DAG Engine

Argus replaces unstructured LLM loops with a deterministic, typed state machine implemented in `src/orchestrator/state_graph.py`.

### State Lifecycle & Interrupt Mechanism

```mermaid
stateDiagram-v2
    [*] --> TriageNode: User Query Received
    TriageNode --> SpecialistNode: Channel / Intent Match

    state SpecialistNode {
        [*] --> ExecuteSpecialist
        ExecuteSpecialist --> EvaluateActionRisk
    }

    EvaluateActionRisk --> HumanApprovalNode: High-Stakes Action (Outreach / Comms)
    EvaluateActionRisk --> QdrantMemoryNode: Low-Risk / Read-Only Query

    state HumanApprovalNode {
        [*] --> PauseExecution
        PauseExecution --> CheckpointToSQLite: Save Session State
        CheckpointToSQLite --> WaitForSlackAction: Push Block Kit Card
        WaitForSlackAction --> ResumeExecution: User clicks [Approve / Skip]
    }

    ResumeExecution --> QdrantMemoryNode: Execute Action & Finalize
    QdrantMemoryNode --> Complete: Auto-Embed Query + Response
    Complete --> [*]
```

### Typed State Schema (`ArgusState`)
```python
@dataclass
class ArgusState:
    session_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    user_query: str = ""
    channel: str = "general"
    active_domain: str = "general"
    agent_output: Dict[str, Any] = field(default_factory=dict)
    pending_action: Optional[Dict[str, Any]] = None
    approval_status: str = "NONE"      # 'NONE' | 'PENDING' | 'APPROVED' | 'SKIPPED'
    status: str = "running"            # 'running' | 'interrupted_for_approval' | 'completed'
    timestamp: str = field(default_factory=lambda: datetime.now().isoformat())
```

### Durability & Checkpoint Recovery
* **Crash-Resilience**: When a task triggers an approval gate, the state is serialized to `data/argus_state_graph.db` with an atomic transaction.
* **Asynchronous Resumption**: If the bot is restarted while an approval is pending, the state reloads cleanly on click via `resume_after_approval(session_id, action="approve")`.

---

## 🧠 Tiered Memory & Vector Retrieval (Qdrant)

Argus utilizes a multi-tier memory architecture to balance access speed, relational structure, and semantic recall:

```mermaid
flowchart LR
    subgraph MemoryHierarchy ["Argus Memory Hierarchy"]
        direction TB
        L1["L1: Ephemeral Working Memory<br/>(Slack thread context, active state)"]
        L2["L2: Structured Relational Store<br/>(SQLite checkpoints, Excel pipeline tracker)"]
        L3["L3: Dense Vector Semantic Corpus<br/>(Qdrant HNSW vector index, payload filters)"]
    end
```

### Qdrant Vector Engine Specifications
* **Index Topology**: Hierarchical Navigable Small World (**HNSW**) graph index ($M = 16$, $ef\_construct = 100$).
* **Distance Metric**: **Cosine Similarity** ($\cos(\theta) = \frac{\mathbf{u} \cdot \mathbf{v}}{\|\mathbf{u}\|\|\mathbf{v}\|}$).
* **Dimensionality**: $384$-dimensional normalized dense vectors.
* **Payload Indexing**: Dedicated keyword indices on `domain`, `category`, and `published_date` ensure pre-filtering without pruning recall before the nearest-neighbor search.
* **Web UI Dashboard**: Live at `http://localhost:6333/dashboard` for visual vector exploration and query testing.

```python
# Semantic search with domain pre-filtering
results = vector_store.search(
    query="KV cache paging memory management",
    domain="research_paper",
    limit=5
)
```

---

## 📄 Automated Research Paper Pipeline

The **`AIRadarAgent`** and **`PaperScanner`** (`src/services/paper_scanner.py`) continuously monitor cutting-edge research across 4 primary computer science fields:

| Category Code | Domain | Systems Focus |
| :--- | :--- | :--- |
| **`cs.DC`** | Distributed & Cluster Computing | Distributed training (FSDP, Megatron), vLLM / SGLang inference clusters, KV offload. |
| **`cs.AR`** | Hardware Architecture | GPU memory hierarchies (HBM3e, SRAM), custom Triton/CUDA kernels, tensor cores. |
| **`cs.LG`** | Machine Learning | Optimization algorithms, quantization (FP8, INT4, AWQ), model architectures. |
| **`cs.AI`** | Artificial Intelligence | Long-context distillation, speculative decoding, agentic reasoning models. |

### Ingestion Algorithm
```
1. Fetch XML/Atom feed from http://export.arxiv.org/api/query
2. Parse XML DOM ➔ Extract arxiv_id, Title, Summary, Authors, Categories, PDF URL
3. Query Qdrant with MD5(arxiv_id) ➔ O(1) existence check (Deduplication)
4. IF NOT exists:
     Vectorize [Title + Summary] ➔ 384-d normalized vector
     Upsert point to Qdrant collection `argus_corpus` with payload metadata
```

---

## 🎯 Human-in-the-Loop Career Outreach & Excel Tracker

To protect professional credibility, cold outreach generation uses a strict **Human-in-the-Loop (HITL)** protocol:

```mermaid
sequenceDiagram
    autonumber
    actor User as Engineer / User
    participant Slack as Slack Channel (#career-outreach)
    participant Core as Argus StateGraph
    participant DB as SQLite Checkpointer
    participant Excel as Excel Tracker (.xlsx)

    User->>Slack: "Draft outreach to VP of Infra at Scale AI"
    Slack->>Core: Dispatches event
    Core->>Core: Generates tailored 90-word cold message
    Core->>Excel: Logs row with Status = 'DRAFT'
    Core->>DB: Checkpoints state (Status = 'interrupted_for_approval')
    Core->>Slack: Renders Block Kit Card with [Approve & Send] [Edit] [Skip]
    Note over User,Slack: Multi-hour pause while user reviews on mobile
    User->>Slack: Clicks [✅ Approve & Send]
    Slack->>Core: Dispatches interactive block_action event
    Core->>DB: Reloads checkpoint by session_id
    Core->>Excel: Updates Status = 'SENT', logs Date Sent, calculates Follow-up (+5d)
    Core->>Slack: Confirms: "Outreach approved & tracked in Excel"
```

---

## 🌐 Mission Control Web Dashboard

Argus serves an interactive real-time Control Plane at **`http://localhost:8000`** (`src/gateway/web_server.py`) alongside Langfuse at **`http://localhost:3100`** and Playwright noVNC live peep-in at **`http://localhost:6080/vnc.html`**:

| Endpoint | Method | Purpose |
| :--- | :--- | :--- |
| `/api/todos` | `GET` | Unified CourseWorks, Gmail & personal task board with P0/P1/P2 stats |
| `/api/health-watchdog` | `GET` | Live credential & service health checks (CourseWorks, Google OAuth, Qdrant, Postgres, Browser, Gemini) |
| `/api/telemetry` | `GET` | Recent LLM latency, failover rate, model usage breakdown, and Slack 👍/👎 feedback metrics |
| `/api/qdrant/documents` | `GET` | Searchable course-grouped inventory of all indexed PDFs, slides, and markdown chunks |
| `/api/qdrant/reindex` | `POST` | Incremental or targeted single-course Qdrant re-indexing |
| `/api/cron/run` | `POST` | On-demand triggers (`courseworks_sync`, `recruiting_sync`, `study_blocks`, `reindex_qdrant`) |
| `/api/learnings` | `GET` / `POST` | Inspect and add persistent operational rules (`LEARNINGS.md` / `learnings.json`) |
| `/quizzes/<file>.html` | `GET` | Serves interactive dark-mode HTML mock quizzes generated by `AcademicAgent` |
| `/exports/<file>` | `GET` | Serves generated exam cheat sheets, Anki decks, and confirmed assignment solution PDFs/HTML |

---

## 🐳 Infrastructure & Deployment

Argus runs as a multi-container stack via `docker-compose.yml`:

* **`argus-core`**: Python 3.11 daemon running Slack Socket Mode, Mission Control (`:8000`), LangGraph StateGraph, and APScheduler (8 automated jobs including morning briefings, CourseWorks sync, pre-class prep briefs, meeting dossiers, AI Radar, and Health Watchdog).
* **`argus-qdrant`**: Official `qdrant/qdrant:latest` vector database (`:6333` dashboard, `:6334` gRPC) mounted to `./data/qdrant_storage`.
* **`argus-postgres`**: `postgres:15-alpine` relational state store (`:5432`).
* **`argus-browser`**: Dedicated Playwright browser sidecar (`:3000` WebSocket, `:6080` noVNC live peep-in) for Gradescope, Ed Discussion, job board scraping, and authenticated web tasks.
* **Langfuse Stack** *(optional, `:3100`)*: Self-hosted LLM observability UI wired via `LANGFUSE_HOST`, `LANGFUSE_PUBLIC_KEY`, and `LANGFUSE_SECRET_KEY`.

---

## 🚀 Quickstart & Deployment

### 1. Clone & Set Up Environment

```bash
git clone https://github.com/shakeabhishek/argus-ai.git
cd argus-ai

# Create virtual environment
python3 -m venv .venv
source .venv/bin/activate

# Install dependencies
pip install -r requirements.txt
```

### 2. Configure Credentials (`.env`)

```bash
cp .env.example .env
```
Fill in the following:
* `SLACK_BOT_TOKEN`: `xoxb-...` *(OAuth Bot token with `chat:write`, `channels:history`, `im:history`, `app_mentions:read`)*
* `SLACK_APP_TOKEN`: `xapp-...` *(Socket Mode token with `connections:write`)*
* `GEMINI_API_KEY`: Google AI Studio API key *(Optional for local dry-run mode)*

### 3. Launching Argus

#### Development Mode (Local Python + Containerized Qdrant)
```bash
# 1. Start Qdrant
docker compose up -d qdrant

# 2. Launch Argus Interactive CLI
python3 main.py --cli

# 3. Or launch the Slack Socket Mode Daemon
python3 main.py
```

#### Production Daemon Mode (Full Container Stack)
```bash
docker compose up -d
docker compose logs -f argus-core
```

---

## 🧪 Verification & Automated Testing

Argus includes comprehensive unit tests verifying the vector engine, state graphs, and lifecycle operations:

```bash
python3 -m unittest discover tests
```

### Test Suite Coverage
```
Ran 7 tests in 0.215s

[PASS] test_end_to_end_radar_flow            (Triage -> arXiv Fetch -> Memory Index)
[PASS] test_human_approval_interrupt_resume  (StateGraph Interrupt -> SQLite -> Resume)
[PASS] test_vector_store_indexing_and_search (Qdrant Point Upsert -> Cosine Search)
[PASS] test_excel_tracker_lifecycle          (Row Insert -> Status SENT -> Follow-up Calc)
[PASS] test_orchestrator_channel_routing     (Channel isolation across 5 channels)
[PASS] test_orchestrator_intent_routing      (Zero-shot keyword triage to specialists)
[PASS] test_card_builder                     (Slack Block Kit JSON generation)
```

---

## 📂 Repository Structure

```
argus-ai/
├── docker-compose.yml          # Container orchestration (Qdrant + Argus Core)
├── Dockerfile                  # Production multi-stage Python 3.11 image
├── requirements.txt            # Locked dependencies (Qdrant, Slack Bolt, APScheduler)
├── PROJECT_STATE.md            # Cross-session ground-truth file for agy CLI & IDE
├── README.md                   # Technical system architecture documentation
├── config.py                   # Centralized configuration & environment loader
├── main.py                     # Entrypoint (CLI interactive mode & Slack Socket Mode)
│
├── src/
│   ├── orchestrator/
│   │   ├── chief_of_staff.py   # Multi-agent coordinator & cross-agent collaboration chains
│   │   └── state_graph.py      # LangGraph cyclical StateGraph & SQLite checkpointer
│   ├── memory/
│   │   ├── vector_store.py     # Qdrant client, HNSW collection setup, search
│   │   ├── slack_memory.py     # Workspace-wide cross-channel Slack memory & backfill
│   │   └── learnings_manager.py# Persistent operational rules & auto-learning
│   ├── services/
│   │   ├── academic_ingestor.py# Hybrid PDF/Markdown chunker, reranker & Qdrant indexer
│   │   ├── courseworks_client.py# Columbia CourseWorks API client + 401/403 Slack auth alerts
│   │   ├── gradescope_ed_sync.py# Playwright scraper for Gradescope deadlines & Ed Discussion
│   │   ├── google_workspace.py # Google Calendar (Argus secondary cal, study slots) & Gmail
│   │   ├── observability.py    # Langfuse HTTP telemetry & 👍/👎 Slack feedback logger
│   │   ├── health_watchdog.py  # Unified credential & backing-service health watchdog
│   │   ├── pending_actions.py  # Persistent JSON store for interactive Slack Block Kit buttons
│   │   └── paper_scanner.py    # arXiv API parser, categorizer, and auto-indexer
│   ├── storage/
│   │   └── excel_tracker.py    # Styled Excel career outreach pipeline manager
│   ├── gateway/
│   │   ├── slack_app.py        # Slack Socket Mode gateway, file/voice capture & interactive actions
│   │   ├── ui_cards.py         # Block Kit approval cards, study timeblocks & feedback widgets
│   │   └── web_server.py       # Interactive Mission Control web dashboard & REST API (:8000)
│   ├── scheduler/
│   │   └── cron_runner.py      # APScheduler daemon (briefings, pre-class prep, dossiers, watchdog)
│   └── agents/
│       ├── base.py             # BaseAgent with fast Gemini failover, audio transcription & telemetry
│       ├── ai_radar.py         # AI Knowledge Scout & arXiv integration
│       ├── career_outreach.py  # JD URL tailoring, Gmail recruiting sync & interview simulator
│       ├── academic.py         # CourseWorks RAG, exam cheat sheets (PDF), quizzes (Anki) & prep briefs
│       ├── comms_calendar.py   # Agenda, interactive Gmail triage, study blocks & meeting dossiers
│       ├── project_mentor.py   # AI systems engineering roadmap architect
│       └── linkedin_content.py # High-signal technical thought leadership drafts
│
└── tests/
    ├── test_swarm.py           # Core agent, Excel, and routing unit tests
    └── test_state_graph.py     # StateGraph interrupt & approval resume tests
```

---

## 🛡️ License

Distributed under the **MIT License**. Created by [Abhishek](https://github.com/shakeabhishek).
