# Argus 👁️⚡️
### The All-Seeing Multi-Agent Control Center

**Argus** is an autonomous multi-agent operating system designed to automate knowledge scouting, academic research, email/calendar triage, LinkedIn technical branding, and cold career outreach with an interactive Excel tracking pipeline.

Operates over **Slack Socket Mode** (zero-port forwarding / no ngrok) with interactive **Block Kit cards**, automated **APScheduler** background cron triggers, and a containerized **Qdrant Vector Database** for long-term semantic memory.

---

## 🏗️ System Architecture

```
                                  [ Slack / Mobile ]
                                          │
                                          ▼
                            ┌──────────────────────────┐
                            │   Orchestrator Agent     │
                            │   ("Chief of Staff")     │
                            │  - Intent & Channel Triage
                            │  - Human approval loop   │
                            └─────────────┬────────────┘
                                          │
         ┌──────────────┬─────────────────┼────────────────┬──────────────┐
         ▼              ▼                 ▼                ▼              ▼
   ┌───────────┐  ┌───────────┐     ┌───────────┐    ┌───────────┐  ┌───────────┐
   │ AI Radar  │  │ Comms &   │     │  Academic │    │  Career & │  │ Systems & │
   │  Scout    │  │ Calendar  │     │ Grounding │    │ Outreach  │  │  Project  │
   │ (arXiv,   │  │ (Inbox,   │     │ (Notes,   │    │ (Apollo,  │  │  Mentor   │
   │  Journals,│  │  Agenda)  │     │  Syllabi, │    │  LinkedIn,│  │ (AI Infra │
   │  GitHub)  │  └───────────┘     │  Deadlines│    │  Excel)   │  │  Roadmap) │
   └─────┬─────┘                    └─────┬─────┘    └─────┬─────┘  └───────────┘
         │                                │                │
         └───────────────────┬────────────┴────────────────┘
                             ▼
                ┌──────────────────────────┐
                │   QDRANT VECTOR STORE    │
                │  (Docker: localhost:6333)│
                │ - HNSW Vector Indexing   │
                │ - Hybrid Search & Filters│
                │ - Persistent Deduplication
                └──────────────────────────┘
```

---

## 🐳 Infrastructure & Container Setup

Argus follows a **2-tier containerized architecture** using Docker Compose:

```
                         docker-compose.yml
               ┌───────────────────────────────────┐
               │                                   │
               │   ┌───────────────────────────┐   │
               │   │         qdrant            │   │
               │   │  - Port 6333 (Dashboard)  │   │
               │   │  - Persistent Volume      │   │
               │   └─────────────▲─────────────┘   │
               │                 │ (Network)       │
               │   ┌─────────────┴─────────────┐   │
               │   │        argus-core         │   │
               │   │  - Slack Socket Mode      │   │
               │   │  - LangGraph Orchestrator │   │
               │   │  - APScheduler Daemon     │   │
               │   └───────────────────────────┘   │
               └───────────────────────────────────┘
```

### 1. Vector Database: Qdrant
* **Engine:** Written in Rust, optimized for high-throughput cosine/dot-product similarity search and payload filtering.
* **Web UI / Dashboard:** Accessible at **`http://localhost:6333/dashboard`**
  * Visually inspect collections, payload metadata, and live vector queries in your browser.
* **Storage:** Data is mounted to `./data/qdrant_storage` on your host.

### 2. Launching Services
```bash
# Start Qdrant in the background
docker compose up -d qdrant

# Verify Qdrant is healthy
curl http://localhost:6333
# Expected output: {"title":"qdrant - vector search engine","version":"..."}

# Launch entire Argus stack (Qdrant + Argus Core Daemon) in containers
docker compose up -d
```

---

## 📄 Live Research Paper & Journal Ingestion Pipeline

Argus features an automated research pipeline (`src/services/paper_scanner.py`) tailored for an **AI Systems & Infrastructure Engineer**:

### 1. Targeted Categories
Argus queries the arXiv API and academic feeds across 4 core systems and ML categories:
* **`cs.DC`**: Distributed, Parallel, and Cluster Computing (distributed training, vLLM/SGLang runtime clusters, KV cache offloading)
* **`cs.AR`**: Hardware Architecture (GPU architecture, memory bandwidth, accelerator designs)
* **`cs.LG`**: Machine Learning (model architectures, optimization algorithms)
* **`cs.AI`**: Artificial Intelligence (reasoning, speculative decoding, agentic paradigms)

### 2. Ingestion & Deduplication Flow
1. **Automated Fetch:** Scans arXiv Atom feeds for recent submissions matching categories and high-signal keywords (e.g. `KV cache`, `PagedAttention`, `Triton`, `speculative decoding`).
2. **Deterministic Deduplication:** Checks Qdrant if `arxiv_id` already exists before processing.
3. **Vector Embedding:** Embeds title + abstract into a 384-dimensional dense vector.
4. **Payload Storage:** Stores structured metadata (`authors`, `published_date`, `categories`, `url`, `pdf_url`) into the Qdrant `argus_corpus` collection.

---

## 🔄 Cyclical StateGraph & Human-in-the-Loop Architecture

Argus implements a deterministic **LangGraph-style State Machine** (`src/orchestrator/state_graph.py`) with persistent ACID checkpointing in SQLite:

```
[User Request] ──> [ 1. Triage Node ] 
                          │
                          ▼
                  [ 2. Specialist Node ]
                          │
            ┌─────────────┴─────────────┐
            ▼                           ▼
  {High-Stakes Action?}         {Normal Query}
            │                           │
            ▼                           ▼
[ 3. Human Approval Node ]    [ 4. Qdrant Memory Node ]
  • Pauses graph execution      • Auto-embeds turn into Qdrant
  • Saves state to SQLite DB    • Domain: "chat_interaction"
  • Waits for Slack button      • Status: "completed"
```

### Key Engineering Features:
1. **Typed State (`ArgusState`)**: Tracks `session_id`, `active_domain`, `messages`, `pending_action`, and `approval_status`.
2. **ACID Checkpointer (`SqliteCheckpointer`)**: Serializes graph checkpoints to `data/argus_state_graph.db`. If you close your terminal or Slack, the pending state persists indefinitely.
3. **Interruptible Execution**: High-stakes operations (sending cold emails or LinkedIn outreach) pause at `human_approval_node`. When you click `[Approve]` in Slack, `resume_after_approval()` seamlessly reloads the checkpoint and finishes the job.
4. **Autonomous Memory Ingestion**: Every interaction (both your prompt and Argus's response) is automatically vectorized and saved into Qdrant under `domain="chat_interaction"` for future semantic recall.

---

## 🚀 Quickstart & Running Modes


### Option A: Local Development Mode (Recommended during feature building)
Run Qdrant in Docker, but run Python directly on your Mac for instant code reload:
```bash
# 1. Start Qdrant
docker compose up -d qdrant

# 2. Interactive CLI Mode
python3 main.py --cli

# 3. Slack Gateway Daemon Mode
python3 main.py
```

### Option B: Full Containerized Daemon (Production)
```bash
docker compose up -d
docker compose logs -f argus-core
```

---

## 🧪 Verification & Testing

Run the automated test suite covering the Excel Tracker, Chief of Staff routing, Card Builder, and live Qdrant indexing:

```bash
python3 -m unittest tests/test_swarm.py
```

---

## 📊 Career Outreach & Excel Tracker

All generated cold leads and personalized outreach drafts are logged to `data/career_outreach_tracker.xlsx`.

When an outreach suggestion is posted to Slack, it includes interactive buttons:
* **✅ Approve & Send**: Marks the row as `SENT`, records the sent timestamp, and schedules a follow-up due in 5 days.
* **✏️ Edit Draft**: Prompts for revisions in the thread.
* **❌ Skip**: Marks the lead as `SKIPPED`.
