# Argus 👁️⚡️
### The All-Seeing Multi-Agent Control Center

**Argus** is a modular, production-ready multi-agent system designed to automate knowledge scouting, academic workflows, email/calendar triage, LinkedIn technical branding, and cold career outreach with an interactive Excel tracking pipeline.


Operates over **Slack Socket Mode** (no public IP, ngrok, or port-forwarding required) with interactive **Block Kit cards** and automated **APScheduler** background cron triggers.

---

## 🏗️ Architecture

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
   │  GitHub,  │  │  Agenda)  │     │  Syllabi, │    │  LinkedIn,│  │ (AI Infra │
   │  HuggingF)│  └───────────┘     │  Deadlines│    │  Excel)   │  │  Roadmap) │
   └───────────┘                    └───────────┘    └───────────┘  └───────────┘
```

---

## 🚀 Quickstart

### 1. Installation

```bash
cd /Users/shakeitabhishek/.gemini/antigravity/scratch/agent-swarm

# Create and activate virtual environment (optional but recommended)
python3 -m venv venv
source venv/bin/activate

# Install dependencies
pip install -r requirements.txt
```

### 2. Configuration (`.env`)

Copy the example configuration:
```bash
cp .env.example .env
```

Open `.env` and fill in:
1. `SLACK_BOT_TOKEN` (`xoxb-...`): Created under **OAuth & Permissions** on Slack API.
2. `SLACK_APP_TOKEN` (`xapp-...`): Created under **Socket Mode** on Slack API.
3. `GEMINI_API_KEY`: Get from [Google AI Studio](https://aistudio.google.com/app/api-keys).

### 3. Slack Workspace Setup (5 Minutes)

1. Go to [api.slack.com/apps](https://api.slack.com/apps) -> **Create New App** -> **From scratch**.
2. **Enable Socket Mode**:
   * Navigate to **Settings** -> **Socket Mode** -> Toggle **Enable Socket Mode** to ON.
   * Generate an **App-Level Token** named `socket-token` with the `connections:write` scope. Paste this as `SLACK_APP_TOKEN` in `.env`.
3. **Configure Bot Permissions**:
   * Navigate to **Features** -> **OAuth & Permissions** -> **Bot Token Scopes** and add:
     - `chat:write`
     - `channels:history`
     - `groups:history`
     - `im:history`
     - `im:write`
     - `app_mentions:read`
4. **Install App to Workspace**:
   * Click **Install to Workspace** and authorize.
   * Copy the **Bot User OAuth Token** (`xoxb-...`) into `.env` as `SLACK_BOT_TOKEN`.
5. **Create Channels**:
   * Create channels in your workspace: `#ai-radar`, `#career-outreach`, `#academic-copilot`, `#calendar-inbox`, `#linkedin-content`.
   * Invite your bot to these channels by typing `/invite @YourBotName`.

---

## 🏃 Running the Swarm

### Option A: Slack Daemon Mode (Primary)
```bash
python main.py
```
Your bot will connect via secure WebSockets and start listening for mentions, direct messages, and interactive button clicks.

### Option B: Interactive Terminal / CLI Mode (No Slack Needed)
```bash
python main.py --cli
```
Allows immediate local testing and pair programming with your Chief of Staff and specialists directly in your terminal or inside `agy` CLI!

---

## 📊 Career Outreach & Excel Tracker

All generated cold leads and personalized outreach drafts are logged to `data/career_outreach_tracker.xlsx`.

When an outreach suggestion is posted to Slack, it includes interactive buttons:
* **✅ Approve & Send**: Marks the row as `SENT`, records the sent timestamp, and schedules a follow-up due in 5 days.
* **✏️ Edit Draft**: Prompts for revisions in the thread.
* **❌ Skip**: Marks the lead as `SKIPPED`.
