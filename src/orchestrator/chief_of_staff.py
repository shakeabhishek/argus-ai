import logging
from typing import Any, Dict, Optional
from config import config
from src.agents.ai_radar import AIRadarAgent
from src.agents.career_outreach import CareerOutreachAgent
from src.agents.academic import AcademicAgent
from src.agents.comms_calendar import CommsCalendarAgent
from src.agents.project_mentor import ProjectMentorAgent
from src.agents.linkedin_content import LinkedInContentAgent

logger = logging.getLogger(__name__)


class ChiefOfStaff:
    """Master Orchestrator coordinating all domain specialist agents in the swarm."""

    def __init__(self):
        logger.info("Initializing Chief of Staff Orchestrator...")
        self.radar_agent = AIRadarAgent()
        self.career_agent = CareerOutreachAgent()
        self.academic_agent = AcademicAgent()
        self.comms_agent = CommsCalendarAgent()
        self.project_agent = ProjectMentorAgent()
        self.linkedin_agent = LinkedInContentAgent()

        self.specialists = {
            "radar": self.radar_agent,
            "career": self.career_agent,
            "academic": self.academic_agent,
            "comms": self.comms_agent,
            "project": self.project_agent,
            "linkedin": self.linkedin_agent,
        }

    def route_by_channel(self, channel_name: str, message: str, context: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Routes message directly to the appropriate specialist if it arrives in a dedicated channel."""
        clean_channel = channel_name.strip("#").lower()

        if clean_channel == config.SLACK_CHANNEL_AI_RADAR.lower():
            return self.radar_agent.execute(message, context)
        elif clean_channel == config.SLACK_CHANNEL_CAREER.lower():
            return self.career_agent.execute(message, context)
        elif clean_channel == config.SLACK_CHANNEL_ACADEMIC.lower():
            return self.academic_agent.execute(message, context)
        elif clean_channel == config.SLACK_CHANNEL_CALENDAR.lower():
            return self.comms_agent.execute(message, context)
        elif clean_channel == config.SLACK_CHANNEL_LINKEDIN.lower():
            return self.linkedin_agent.execute(message, context)

        # Fallback to intelligent intent-based routing (e.g. for Direct Messages or #general)
        return self.route_by_intent(message, context)

    def route_by_intent(self, message: str, context: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Classifies user intent and delegates to the appropriate specialist."""
        msg_lower = message.lower()

        # Keyword heuristics for high-speed deterministic routing
        if any(w in msg_lower for w in ["paper", "arxiv", "radar", "model launch", "weights", "trending repo", "vllm", "sglang"]):
            return self.radar_agent.execute(message, context)

        if any(w in msg_lower for w in ["job", "outreach", "apollo", "cold email", "application", "tracker", "excel", "recruiter"]):
            return self.career_agent.execute(message, context)

        if any(w in msg_lower for w in ["homework", "exam", "course", "syllabus", "deadline", "class", "lecture", "school"]):
            return self.academic_agent.execute(message, context)

        if any(w in msg_lower for w in ["calendar", "meeting", "schedule", "agenda", "email", "inbox"]):
            return self.comms_agent.execute(message, context)

        if any(w in msg_lower for w in ["project", "build", "portfolio", "triton", "kernel", "cuda", "systems engineer"]):
            return self.project_agent.execute(message, context)

        if any(w in msg_lower for w in ["linkedin", "post", "thought leadership", "content", "brand"]):
            return self.linkedin_agent.execute(message, context)

        # If general inquiry, generate high-level orchestration greeting
        return {
            "agent": "Argus",
            "text": (
                "👁️ *Argus Control Center at your service.*\n\n"
                "I am your all-seeing Chief of Staff, orchestrating your specialist swarm 24/7. "
                "You can talk to me directly here, or visit our dedicated channels:\n"
                f"• `#{config.SLACK_CHANNEL_AI_RADAR}` – AI Knowledge Radar & arXiv digests\n"
                f"• `#{config.SLACK_CHANNEL_CAREER}` – Job applications, Apollo leads, & Excel outreach tracker\n"
                f"• `#{config.SLACK_CHANNEL_ACADEMIC}` – Schoolwork grounding, homework tutor, & deadline alerts\n"
                f"• `#{config.SLACK_CHANNEL_CALENDAR}` – Daily agenda & priority inbox triage\n"
                f"• `#{config.SLACK_CHANNEL_LINKEDIN}` – High-signal technical LinkedIn post ideas\n\n"
                "How can Argus assist you right now?"
            ),
        }


    def generate_full_morning_briefing(self) -> Dict[str, Any]:
        """Synthesizes a combined morning briefing from all relevant agents."""
        radar_text = self.radar_agent.generate_morning_briefing()
        agenda_data = self.comms_agent.get_todays_agenda()
        deadlines = self.academic_agent.get_upcoming_deadlines()
        pipeline_stats = self.career_agent.get_pipeline_summary()["stats"]

        return {
            "radar": radar_text,
            "agenda": agenda_data,
            "deadlines": deadlines,
            "pipeline": pipeline_stats,
        }
