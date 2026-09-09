import json
import logging
import sqlite3
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional
from config import config
from src.memory.vector_store import ArgusVectorStore
from src.orchestrator.chief_of_staff import ChiefOfStaff

logger = logging.getLogger(__name__)


@dataclass
class ArgusState:
    """The central typed state passed across all nodes in the Argus StateGraph."""

    session_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    user_query: str = ""
    channel: str = "general"
    active_domain: str = "general"
    agent_output: Dict[str, Any] = field(default_factory=dict)
    pending_action: Optional[Dict[str, Any]] = None
    approval_status: str = "NONE"  # 'NONE', 'PENDING', 'APPROVED', 'SKIPPED'
    status: str = "running"  # 'running', 'interrupted_for_approval', 'completed'
    timestamp: str = field(default_factory=lambda: datetime.now().isoformat())


class SqliteCheckpointer:
    """Lightweight ACID-compliant state checkpointer for LangGraph durability."""

    def __init__(self, db_path: Path):
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _init_db(self):
        conn = sqlite3.connect(self.db_path)
        try:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS graph_checkpoints (
                    session_id TEXT PRIMARY KEY,
                    state_json TEXT NOT NULL,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            conn.commit()
        finally:
            conn.close()

    def save_checkpoint(self, state: ArgusState):
        state_dict = asdict(state)
        conn = sqlite3.connect(self.db_path)
        try:
            conn.execute(
                """
                INSERT INTO graph_checkpoints (session_id, state_json, updated_at)
                VALUES (?, ?, CURRENT_TIMESTAMP)
                ON CONFLICT(session_id) DO UPDATE SET
                    state_json=excluded.state_json,
                    updated_at=CURRENT_TIMESTAMP
                """,
                (state.session_id, json.dumps(state_dict)),
            )
            conn.commit()
        finally:
            conn.close()

    def load_checkpoint(self, session_id: str) -> Optional[ArgusState]:
        conn = sqlite3.connect(self.db_path)
        try:
            cursor = conn.cursor()
            cursor.execute("SELECT state_json FROM graph_checkpoints WHERE session_id = ?", (session_id,))
            row = cursor.fetchone()
            if row:
                data = json.loads(row[0])
                return ArgusState(**data)
        finally:
            conn.close()
        return None



class ArgusStateGraph:
    """StateGraph orchestrating multi-agent flows, Qdrant memory indexing, and human approvals."""

    def __init__(self, orchestrator: Optional[ChiefOfStaff] = None, vector_store: Optional[ArgusVectorStore] = None):
        self.orchestrator = orchestrator or ChiefOfStaff()
        self.vector_store = vector_store or ArgusVectorStore()
        self.checkpointer = SqliteCheckpointer(config.DATA_DIR / "argus_state_graph.db")

    def triage_node(self, state: ArgusState) -> ArgusState:
        """Analyzes channel origin or semantic intent to route to the appropriate domain."""
        query_lower = state.user_query.lower()
        channel_lower = state.channel.strip("#").lower()

        if channel_lower == config.SLACK_CHANNEL_AI_RADAR.lower() or any(w in query_lower for w in ["paper", "arxiv", "radar", "weights", "vllm"]):
            state.active_domain = "ai_radar"
        elif channel_lower == config.SLACK_CHANNEL_CAREER.lower() or any(w in query_lower for w in ["job", "outreach", "apollo", "cold email", "tracker", "recruiter"]):
            state.active_domain = "career_outreach"
        elif channel_lower == config.SLACK_CHANNEL_ACADEMIC.lower() or any(w in query_lower for w in ["homework", "exam", "course", "deadline", "lecture"]):
            state.active_domain = "academic"
        elif channel_lower == config.SLACK_CHANNEL_CALENDAR.lower() or any(w in query_lower for w in ["calendar", "meeting", "agenda", "schedule"]):
            state.active_domain = "comms_calendar"
        elif channel_lower == config.SLACK_CHANNEL_LINKEDIN.lower() or any(w in query_lower for w in ["linkedin", "post idea", "thought leadership"]):
            state.active_domain = "linkedin_content"
        elif any(w in query_lower for w in ["project", "triton", "kernel", "cuda", "build"]):
            state.active_domain = "project_mentor"
        else:
            state.active_domain = "general"

        logger.info(f"[StateGraph] Triage Node: Routed query to '{state.active_domain}'")
        return state

    def specialist_node(self, state: ArgusState) -> ArgusState:
        """Executes the specialized agent corresponding to the triaged domain."""
        domain = state.active_domain
        query = state.user_query

        if domain == "ai_radar":
            state.agent_output = self.orchestrator.radar_agent.execute(query)
        elif domain == "career_outreach":
            # If prompt requests drafting, handle drafting lifecycle
            if "draft" in query.lower():
                draft_res = self.orchestrator.career_agent.draft_outreach(
                    name="Target Leader",
                    company="AI Infrastructure Co",
                    role="Head of AI Systems",
                    context_notes=query,
                )
                state.agent_output = {"text": f"Generated Draft #{draft_res['id']}", "draft": draft_res}
                state.pending_action = draft_res
                state.approval_status = "PENDING"
            else:
                state.agent_output = self.orchestrator.career_agent.execute(query)
        elif domain == "academic":
            state.agent_output = self.orchestrator.academic_agent.execute(query)
        elif domain == "comms_calendar":
            state.agent_output = self.orchestrator.comms_agent.execute(query)
        elif domain == "project_mentor":
            state.agent_output = self.orchestrator.project_agent.execute(query)
        elif domain == "linkedin_content":
            state.agent_output = self.orchestrator.linkedin_agent.execute(query)
        else:
            state.agent_output = self.orchestrator.route_by_intent(query)

        return state

    def qdrant_memory_node(self, state: ArgusState) -> ArgusState:
        """Automatically indexes the conversation interaction into Qdrant for semantic recall."""
        output_text = state.agent_output.get("text", "")
        if output_text:
            doc_id = f"chat_{state.session_id}_{int(datetime.now().timestamp())}"
            self.vector_store.index_document(
                doc_id=doc_id,
                title=f"Chat: {state.user_query[:50]}",
                text=f"User: {state.user_query}\nArgus ({state.active_domain}): {output_text}",
                domain="chat_interaction",
                metadata={
                    "session_id": state.session_id,
                    "active_domain": state.active_domain,
                    "channel": state.channel,
                    "timestamp": state.timestamp,
                },
            )
            logger.info(f"[StateGraph] Indexed conversation turn into Qdrant: [{doc_id}]")
        return state

    def human_approval_node(self, state: ArgusState) -> ArgusState:
        """Pauses the graph execution and waits for user click in Slack."""
        state.status = "interrupted_for_approval"
        logger.info(f"[StateGraph] Human-in-the-Loop Interrupt: Paused state for Session ID '{state.session_id}'")
        return state

    def run(self, user_query: str, channel: str = "general", session_id: Optional[str] = None) -> ArgusState:
        """Runs the cyclical state machine from start to finish (or until an interrupt)."""
        state = ArgusState(
            session_id=session_id or str(uuid.uuid4()),
            user_query=user_query,
            channel=channel,
        )

        # 1. Triage Node
        state = self.triage_node(state)

        # 2. Specialist Execution Node
        state = self.specialist_node(state)

        # 3. Conditional Edge: Human Approval vs Memory Indexing
        if state.pending_action and state.approval_status == "PENDING":
            state = self.human_approval_node(state)
        else:
            state = self.qdrant_memory_node(state)
            state.status = "completed"

        # Checkpoint the state to SQLite for durability
        self.checkpointer.save_checkpoint(state)
        return state

    def resume_after_approval(self, session_id: str, action: str) -> Optional[ArgusState]:
        """Resumes an interrupted graph checkpoint after the user clicks Approve/Skip in Slack."""
        state = self.checkpointer.load_checkpoint(session_id)
        if not state:
            logger.error(f"Cannot resume: Session ID '{session_id}' not found in checkpointer.")
            return None

        if action == "approve":
            state.approval_status = "APPROVED"
            if state.pending_action and "id" in state.pending_action:
                outreach_id = state.pending_action["id"]
                self.orchestrator.career_agent.approve_and_send(outreach_id)
            logger.info(f"[StateGraph] Resumed Session '{session_id}': Approved.")
        else:
            state.approval_status = "SKIPPED"
            logger.info(f"[StateGraph] Resumed Session '{session_id}': Skipped.")

        # Complete workflow and index memory
        state = self.qdrant_memory_node(state)
        state.status = "completed"
        self.checkpointer.save_checkpoint(state)
        return state
