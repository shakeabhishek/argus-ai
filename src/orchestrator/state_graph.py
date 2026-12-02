import json
import logging
import sqlite3
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, TypedDict

from langgraph.graph import StateGraph, START, END
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import interrupt, Command

from config import config
from src.memory.vector_store import ArgusVectorStore
from src.orchestrator.chief_of_staff import ChiefOfStaff

logger = logging.getLogger(__name__)


class ArgusStateDict(TypedDict, total=False):
    """Internal LangGraph state dictionary."""
    session_id: str
    user_query: str
    user: str
    user_name: str
    channel: str
    active_domain: str
    agent_output: Dict[str, Any]
    pending_action: Optional[Dict[str, Any]]
    approval_status: str  # 'NONE', 'PENDING', 'APPROVED', 'SKIPPED'
    status: str           # 'running', 'interrupted_for_approval', 'completed', 'failed'
    current_node: str
    step_history: List[str]
    timestamp: str


@dataclass
class ArgusState:
    """The central typed state passed across all nodes in the Argus StateGraph."""
    session_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    user_query: str = ""
    user: str = "default_owner"
    user_name: str = ""
    channel: str = "general"
    active_domain: str = "general"
    agent_output: Dict[str, Any] = field(default_factory=dict)
    pending_action: Optional[Dict[str, Any]] = None
    approval_status: str = "NONE"  # 'NONE', 'PENDING', 'APPROVED', 'SKIPPED'
    status: str = "running"        # 'running', 'interrupted_for_approval', 'completed', 'failed'
    current_node: str = "triage"
    step_history: List[str] = field(default_factory=list)
    timestamp: str = field(default_factory=lambda: datetime.now().isoformat())

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


class SqliteCheckpointer:
    """ACID SQLite checkpointer adapter for LangGraph."""

    def __init__(self, db_path: Path):
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        # WAL mode for high performance concurrent transactions
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA synchronous=NORMAL")
        self.saver = SqliteSaver(self.conn)
        self.saver.setup()

    def close(self):
        try:
            self.conn.close()
        except Exception:
            pass


class ArgusStateGraph:
    """Durable multi-agent LangGraph orchestrator with SQLite checkpointing,
    human-in-the-loop interrupts, and automatic crash recovery."""

    def __init__(
        self,
        orchestrator: Optional[ChiefOfStaff] = None,
        vector_store: Optional[ArgusVectorStore] = None,
        db_path: Optional[Path] = None,
    ):
        self.orchestrator = orchestrator or ChiefOfStaff()
        self.vector_store = vector_store or ArgusVectorStore()
        self.db_path = db_path or (config.DATA_DIR / "argus_state_graph.db")
        self.checkpointer = SqliteCheckpointer(self.db_path)
        self.app = self._build_graph()

    def _build_graph(self):
        builder = StateGraph(ArgusStateDict)

        builder.add_node("triage", self._triage_node)
        builder.add_node("specialist", self._specialist_node)
        builder.add_node("human_approval", self._human_approval_node)
        builder.add_node("qdrant_memory", self._qdrant_memory_node)

        builder.add_edge(START, "triage")
        builder.add_edge("triage", "specialist")
        builder.add_conditional_edges(
            "specialist",
            self._route_after_specialist,
            {
                "human_approval": "human_approval",
                "qdrant_memory": "qdrant_memory",
            },
        )
        builder.add_edge("human_approval", "qdrant_memory")
        builder.add_edge("qdrant_memory", END)

        return builder.compile(checkpointer=self.checkpointer.saver)

    def _triage_node(self, state: ArgusStateDict) -> Dict[str, Any]:
        query_lower = state.get("user_query", "").lower()
        channel_lower = state.get("channel", "general").strip("#").lower()
        history = list(state.get("step_history", []))
        history.append("triage")

        if channel_lower == config.SLACK_CHANNEL_AI_RADAR.lower() or any(w in query_lower for w in ["paper", "arxiv", "radar", "weights", "vllm"]):
            active_domain = "ai_radar"
        elif channel_lower == config.SLACK_CHANNEL_CAREER.lower() or any(w in query_lower for w in ["job", "outreach", "apollo", "cold email", "tracker", "recruiter"]):
            active_domain = "career_outreach"
        elif channel_lower == config.SLACK_CHANNEL_ACADEMIC.lower() or any(w in query_lower for w in ["homework", "exam", "course", "deadline", "lecture", "courseworks", "coursework", "cw", "canvas", "slide", "rubric", "syllabus", "assignment"]):
            active_domain = "academic"
        elif channel_lower == config.SLACK_CHANNEL_CALENDAR.lower() or any(w in query_lower for w in ["calendar", "meeting", "agenda", "schedule", "email", "inbox", "gmail", "conflict", "unread"]):
            active_domain = "comms_calendar"
        elif channel_lower == config.SLACK_CHANNEL_LINKEDIN.lower() or any(w in query_lower for w in ["linkedin", "post idea", "thought leadership"]):
            active_domain = "linkedin_content"
        elif any(w in query_lower for w in ["project", "triton", "kernel", "cuda", "build"]):
            active_domain = "project_mentor"
        else:
            active_domain = "general"

        logger.info(f"[LangGraph] Triage Node: Routed query to '{active_domain}'")
        return {
            "active_domain": active_domain,
            "current_node": "triage",
            "step_history": history,
        }

    def _specialist_node(self, state: ArgusStateDict) -> Dict[str, Any]:
        domain = state.get("active_domain", "general")
        query = state.get("user_query", "")
        history = list(state.get("step_history", []))
        history.append("specialist")

        ctx = self.orchestrator._prepare_user_context(
            query,
            {
                "user": state.get("user", "default_owner"),
                "user_name": state.get("user_name", ""),
                "channel": state.get("channel", "general"),
            },
        )

        agent_output: Dict[str, Any] = {}
        pending_action: Optional[Dict[str, Any]] = None
        approval_status = "NONE"

        if domain == "ai_radar":
            agent_output = self.orchestrator.radar_agent.execute(query, ctx)
        elif domain == "career_outreach":
            if "draft" in query.lower():
                draft_res = self.orchestrator.career_agent.draft_outreach(
                    name="Target Leader",
                    company="AI Infrastructure Co",
                    role="Head of AI Systems",
                    context_notes=query,
                )
                agent_output = {"text": f"Generated Draft #{draft_res['id']}", "draft": draft_res}
                pending_action = draft_res
                approval_status = "PENDING"
            else:
                agent_output = self.orchestrator.career_agent.execute(query, ctx)
        elif domain == "academic":
            agent_output = self.orchestrator.academic_agent.execute(query, ctx)
        elif domain == "comms_calendar":
            agent_output = self.orchestrator.comms_agent.execute(query, ctx)
        elif domain == "project_mentor":
            agent_output = self.orchestrator.project_agent.execute(query, ctx)
        elif domain == "linkedin_content":
            agent_output = self.orchestrator.linkedin_agent.execute(query, ctx)
        else:
            agent_output = self.orchestrator.route_by_intent(query, ctx)

        updates: Dict[str, Any] = {
            "agent_output": agent_output,
            "current_node": "specialist",
            "step_history": history,
        }
        if pending_action:
            updates["pending_action"] = pending_action
            updates["approval_status"] = approval_status
            updates["status"] = "interrupted_for_approval"

        return updates

    def _route_after_specialist(self, state: ArgusStateDict) -> str:
        if state.get("pending_action") and state.get("approval_status") == "PENDING":
            return "human_approval"
        return "qdrant_memory"

    def _human_approval_node(self, state: ArgusStateDict) -> Dict[str, Any]:
        history = list(state.get("step_history", []))
        history.append("human_approval_paused")
        logger.info(f"[LangGraph] Human-in-the-Loop: Pausing execution for thread '{state.get('session_id')}'")

        # LangGraph native interrupt - pauses execution and checkpoints state to SQLite
        decision = interrupt({
            "prompt": "High-stakes action requires approval",
            "pending_action": state.get("pending_action"),
            "session_id": state.get("session_id"),
        })

        history.append("human_approval_resumed")
        logger.info(f"[LangGraph] Human-in-the-Loop: Resumed with decision '{decision}'")

        if decision == "approve":
            approval_status = "APPROVED"
            pending = state.get("pending_action")
            if pending and "id" in pending:
                self.orchestrator.career_agent.approve_and_send(pending["id"])
        else:
            approval_status = "SKIPPED"
            pending = state.get("pending_action")
            if pending and "id" in pending:
                self.orchestrator.career_agent.tracker.update_status(pending["id"], "SKIPPED")

        return {
            "approval_status": approval_status,
            "status": "running",
            "current_node": "human_approval",
            "step_history": history,
        }

    def _qdrant_memory_node(self, state: ArgusStateDict) -> Dict[str, Any]:
        history = list(state.get("step_history", []))
        history.append("qdrant_memory")

        output_text = state.get("agent_output", {}).get("text", "")
        if output_text:
            doc_id = f"chat_{state.get('session_id')}_{int(datetime.now().timestamp())}"
            self.vector_store.index_document(
                doc_id=doc_id,
                title=f"Chat: {state.get('user_query', '')[:50]}",
                text=f"User: {state.get('user_query', '')}\nArgus ({state.get('active_domain', 'general')}): {output_text}",
                domain="chat_interaction",
                metadata={
                    "session_id": state.get("session_id"),
                    "active_domain": state.get("active_domain"),
                    "channel": state.get("channel"),
                    "timestamp": state.get("timestamp"),
                },
            )
            logger.info(f"[LangGraph] Indexed conversation turn into Qdrant: [{doc_id}]")

        return {
            "status": "completed",
            "current_node": "completed",
            "step_history": history,
        }

    def run(
        self,
        user_query: str,
        channel: str = "general",
        session_id: Optional[str] = None,
        user: str = "default_owner",
        user_name: str = "",
    ) -> ArgusState:
        """Runs the state machine from start to finish or until an interrupt."""
        sid = session_id or str(uuid.uuid4())
        thread_config = {"configurable": {"thread_id": sid}}

        initial_state: ArgusStateDict = {
            "session_id": sid,
            "user_query": user_query,
            "user": user,
            "user_name": user_name,
            "channel": channel,
            "active_domain": "general",
            "agent_output": {},
            "pending_action": None,
            "approval_status": "NONE",
            "status": "running",
            "current_node": "triage",
            "step_history": [],
            "timestamp": datetime.now().isoformat(),
        }

        result_dict = self.app.invoke(initial_state, config=thread_config)

        # Convert result dict to ArgusState
        state = self._dict_to_state(result_dict, sid)
        if "__interrupt__" in result_dict or state.approval_status == "PENDING":
            state.status = "interrupted_for_approval"

        return state

    def resume_after_approval(self, session_id: str, action: str = "approve") -> Optional[ArgusState]:
        """Resumes an interrupted graph run from its exact checkpoint in SQLite."""
        thread_config = {"configurable": {"thread_id": session_id}}

        # Check if thread exists and is waiting
        snapshot = self.app.get_state(thread_config)
        if not snapshot or not snapshot.values:
            logger.error(f"[LangGraph] Cannot resume: Session ID '{session_id}' not found in checkpointer.")
            return None

        result_dict = self.app.invoke(Command(resume=action), config=thread_config)
        state = self._dict_to_state(result_dict, session_id)
        return state

    def get_run_state(self, session_id: str) -> Optional[ArgusState]:
        """Retrieves the current state snapshot for a thread from SQLite."""
        thread_config = {"configurable": {"thread_id": session_id}}
        snapshot = self.app.get_state(thread_config)
        if not snapshot or not snapshot.values:
            return None
        return self._dict_to_state(snapshot.values, session_id)

    def list_interrupted_runs(self) -> List[str]:
        """Lists all thread IDs currently paused on human approval or incomplete."""
        cursor = self.checkpointer.conn.cursor()
        try:
            cursor.execute("SELECT DISTINCT thread_id FROM checkpoints")
            threads = [row[0] for row in cursor.fetchall()]
        except Exception as e:
            logger.debug(f"[LangGraph] Could not query checkpoints table: {e}")
            return []

        interrupted = []
        for tid in threads:
            snapshot = self.app.get_state({"configurable": {"thread_id": tid}})
            if snapshot and (snapshot.next or any(getattr(t, "interrupts", None) for t in getattr(snapshot, "tasks", []))):
                interrupted.append(tid)
        return interrupted

    def recover_interrupted_runs_on_boot(self) -> List[str]:
        """Scans SQLite checkpoints on startup and reports any incomplete runs."""
        interrupted = self.list_interrupted_runs()
        if interrupted:
            logger.warning(f"🔄 [LangGraph Recovery] Found {len(interrupted)} incomplete/interrupted run(s) from prior session: {interrupted}")
        else:
            logger.info("✅ [LangGraph Recovery] All prior runs clean; no interrupted executions found.")
        return interrupted

    def _dict_to_state(self, d: Dict[str, Any], session_id: str) -> ArgusState:
        """Converts LangGraph dictionary output into strongly-typed ArgusState."""
        return ArgusState(
            session_id=d.get("session_id", session_id),
            user_query=d.get("user_query", ""),
            user=d.get("user", "default_owner"),
            user_name=d.get("user_name", ""),
            channel=d.get("channel", "general"),
            active_domain=d.get("active_domain", "general"),
            agent_output=d.get("agent_output", {}),
            pending_action=d.get("pending_action"),
            approval_status=d.get("approval_status", "NONE"),
            status=d.get("status", "completed"),
            current_node=d.get("current_node", "completed"),
            step_history=d.get("step_history", []),
            timestamp=d.get("timestamp", datetime.now().isoformat()),
        )
