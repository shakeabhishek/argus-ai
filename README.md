# Argus: Autonomous Multi-Agent Control Center 👁️⚡️

<div align="center">

![Python 3.11+](https://img.shields.io/badge/Python-3.11+-3776AB?style=flat-square&logo=python&logoColor=white)
![Qdrant](https://img.shields.io/badge/Vector_DB-Qdrant_v1.12-DC382D?style=flat-square&logo=qdrant&logoColor=white)
![Docker](https://img.shields.io/badge/Container-Docker_Compose-2496ED?style=flat-square&logo=docker&logoColor=white)
![LangGraph](https://img.shields.io/badge/Orchestration-StateGraph_DAG-FF6F00?style=flat-square)
![Slack Bolt](https://img.shields.io/badge/Interface-Slack_Socket_Mode-4A154B?style=flat-square&logo=slack&logoColor=white)
![Google Gemini](https://img.shields.io/badge/Inference-Gemini_2.5_Flash-4285F4?style=flat-square&logo=google&logoColor=white)
![License: MIT](https://img.shields.io/badge/License-MIT-green?style=flat-square)

**An event-driven, production-grade AI control plane orchestrating specialized agent swarms over Slack Socket Mode.**  
*Engineered with cyclical state machines, durable ACID checkpointing, vector semantic memory, and zero-trust human-in-the-loop approval gates.*

[Architecture](#-system-architecture) • [State Machine & DAG](#-cyclical-stategraph--dag-engine) • [Vector Memory (Qdrant)](#-tiered-memory--vector-retrieval-qdrant) • [Research Radar](#-automated-research-paper-pipeline) • [Quickstart](#-quickstart--deployment)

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

## 🐳 Infrastructure & Deployment

Argus runs as a 2-tier containerized stack via `docker-compose.yml`:

```
                         docker-compose.yml
               ┌───────────────────────────────────┐
               │                                   │
               │   ┌───────────────────────────┐   │
               │   │         qdrant            │   │
               │   │  - Port 6333 (Dashboard)  │   │
               │   │  - Persistent Volume      │   │
               │   └─────────────▲─────────────┘   │
               │                 │ (Docker Network)│
               │   ┌─────────────┴─────────────┐   │
               │   │        argus-core         │   │
               │   │  - Slack Socket Mode      │   │
               │   │  - LangGraph StateGraph   │   │
               │   │  - APScheduler Daemon     │   │
               │   └───────────────────────────┘   │
               └───────────────────────────────────┘
```

### Container Specifications
* **`qdrant`**: Official image `qdrant/qdrant:latest`, mounted to `./data/qdrant_storage`.
* **`argus-core`**: Multi-stage `Dockerfile` built on `python:3.11-slim`, mounting local code for hot reloading and `./data` for ACID SQLite checkpointer and Excel state.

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
│   │   ├── chief_of_staff.py   # Multi-agent coordinator
│   │   └── state_graph.py      # LangGraph cyclical StateGraph & SQLite checkpointer
│   ├── memory/
│   │   └── vector_store.py     # Qdrant client, HNSW collection setup, search
│   ├── services/
│   │   └── paper_scanner.py    # arXiv API parser, categorizer, and auto-indexer
│   ├── storage/
│   │   └── excel_tracker.py    # Styled Excel career outreach pipeline manager
│   ├── gateway/
│   │   ├── slack_app.py        # Slack Bolt Socket Mode listener & event router
│   │   └── ui_cards.py         # Slack Block Kit approval cards & morning briefings
│   ├── scheduler/
│   │   └── cron_runner.py      # APScheduler background triggers (briefings, scans)
│   └── agents/
│       ├── base.py             # BaseAgent with Gemini integration & fallback
│       ├── ai_radar.py         # AI Knowledge Scout & arXiv integration
│       ├── career_outreach.py  # Cold outreach drafter & pipeline tracker
│       ├── academic.py         # Coursework grounding & deadline reminders
│       ├── comms_calendar.py   # Daily agenda breakdown & inbox triage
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
