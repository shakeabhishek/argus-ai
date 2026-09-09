from datetime import datetime
from typing import Any, Dict, List, Optional
from src.agents.base import BaseAgent


class CommsCalendarAgent(BaseAgent):
    """Handles personal and school email triage, meeting schedules, and conflict resolution."""

    SYSTEM_PROMPT = """You are the Executive Calendar & Communications Assistant.
Your objectives:
1. Daily morning briefing: summarize today's calendar events, highlight tight turnarounds or conflicts.
2. Email triage: filter spam/newsletters, highlight emails from professors, recruiters, or key collaborators.
3. Draft professional, concise replies for human approval before sending."""

    def __init__(self):
        super().__init__(
            name="CommsCalendarAgent",
            role="Communications & Calendar Coordinator",
            system_prompt=self.SYSTEM_PROMPT,
        )

    def get_todays_agenda(self) -> List[Dict[str, str]]:
        now = datetime.now()
        return [
            {"time": "10:00 AM - 11:30 AM", "title": "Advanced ML Systems Lecture", "location": "Room 402"},
            {"time": "02:00 PM - 02:45 PM", "title": "Research Sync: Distributed KV Caching", "location": "Google Meet"},
            {"time": "04:30 PM - 05:00 PM", "title": "Recruiter Screen / AI Infra Chat", "location": "Phone"},
        ]

    def execute(self, user_prompt: str, context: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        response_text = self.generate_response(user_prompt, context)
        return {
            "agent": self.name,
            "text": response_text,
            "agenda": self.get_todays_agenda(),
        }

    def fallback_response(self, user_prompt: str, context: Optional[Dict[str, Any]] = None) -> str:
        agenda = self.get_todays_agenda()
        agenda_str = "\n".join([f"• *{item['time']}*: {item['title']} ({item['location']})" for item in agenda])
        return (
            "📅 *Daily Schedule & Comms Briefing*\n\n"
            f"{agenda_str}\n\n"
            "📬 *Inbox Triage:* 2 priority emails pending (1 from Professor on lab extension, 1 recruiter follow-up)."
        )
