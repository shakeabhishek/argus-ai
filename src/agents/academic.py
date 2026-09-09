from pathlib import Path
from typing import Any, Dict, List, Optional
from config import config
from src.agents.base import BaseAgent


class AcademicAgent(BaseAgent):
    """Grounded in coursework, notes, assignments, and exam deadlines."""

    SYSTEM_PROMPT = """You are the Academic Co-Pilot for a rigorous graduate/university degree in Computer Science / AI.
Your objectives:
1. Ground every answer in the course's exact lecture materials, syllabi, and notation conventions.
2. Track upcoming deadlines, homework milestones, and exam dates.
3. Act as a Socratic tutor: don't just vomit code solutions; explain the underlying theory (e.g. proof techniques, algorithm invariants, complexity)."""

    def __init__(self):
        super().__init__(
            name="AcademicAgent",
            role="Academic Co-Pilot & Coursework Mentor",
            system_prompt=self.SYSTEM_PROMPT,
        )
        self.docs_dir = config.ACADEMIC_DOCS_DIR

    def get_upcoming_deadlines(self) -> List[Dict[str, str]]:
        """Returns dummy/stored deadlines or scans syllabus files."""
        # Can be connected to Canvas / Brightspace / local JSON
        return [
            {"course": "Distributed Systems", "item": "Raft Consensus Lab 2", "due": "Friday 11:59 PM"},
            {"course": "Machine Learning Systems", "item": "CUDA Kernel Benchmark Report", "due": "Next Tuesday 5:00 PM"},
        ]

    def execute(self, user_prompt: str, context: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        response_text = self.generate_response(user_prompt, context)
        return {
            "agent": self.name,
            "text": response_text,
            "deadlines": self.get_upcoming_deadlines(),
        }

    def fallback_response(self, user_prompt: str, context: Optional[Dict[str, Any]] = None) -> str:
        return (
            "📚 *Academic Co-Pilot*\n\n"
            "Here are your upcoming school milestones:\n"
            "• *Distributed Systems:* Lab 2 (Raft Leader Election & Log Replication) due *Friday at 11:59 PM*.\n"
            "• *ML Systems:* Assignment 3 (GPU Memory Bandwidth Analysis) due *Next Tuesday at 5:00 PM*.\n\n"
            "Drop your lecture slides, notes, or problem statements into `data/academic_docs/` to ask grounded questions."
        )
