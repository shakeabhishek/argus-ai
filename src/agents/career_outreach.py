from typing import Any, Dict, List, Optional
from config import config
from src.agents.base import BaseAgent
from src.storage.excel_tracker import ExcelCareerTracker


class CareerOutreachAgent(BaseAgent):
    """Manages job search, cold email/LinkedIn outreach generation, and Excel tracking."""

    SYSTEM_PROMPT = """You are the Career & Cold Outreach Specialist for an AI/Systems Engineer.
Your job is to craft concise, deeply compelling, personalized cold outreach messages for:
- Engineering Managers, Founders, and Heads of AI Infrastructure / Systems.
- Roles: AI Systems Engineer, LLM Infra Engineer, High Performance Computing (HPC) Engineer.

Rules for outreach messages:
1. Maximum 75-110 words. Busy engineering leaders delete long essays.
2. Hook them with a specific technical observation (e.g. their recent post, their company's inference latency challenges, open-source work).
3. Connect your expertise directly to their problems (e.g. kernel optimization, distributed inference, custom KV caching).
4. Low-friction Call-to-Action (e.g. 'Open to a 10-min chat next Tuesday?', 'Happy to send over a 2-page design doc I wrote on this')."""

    def __init__(self, tracker: Optional[ExcelCareerTracker] = None):
        super().__init__(
            name="CareerOutreachAgent",
            role="Career & Cold Outreach Pipeline Specialist",
            system_prompt=self.SYSTEM_PROMPT,
        )
        self.tracker = tracker or ExcelCareerTracker(config.CAREER_TRACKER_PATH)

    def draft_outreach(
        self,
        name: str,
        company: str,
        role: str,
        email: str = "",
        linkedin_url: str = "",
        context_notes: str = "",
    ) -> Dict[str, Any]:
        """Drafts a personalized outreach message and logs it to the Excel tracker as DRAFT."""
        prompt = (
            f"Draft a cold outreach message to {name} ({role} at {company}).\n"
            f"Context: {context_notes or 'Focus on AI infrastructure, GPU optimization, and distributed systems.'}"
        )
        message_body = self.generate_response(prompt, context={"name": name, "company": company, "role": role})

        outreach_id = self.tracker.add_outreach(
            name=name,
            company=company,
            role=role,
            email=email,
            linkedin_url=linkedin_url,
            draft_message=message_body,
            notes=context_notes,
        )

        return {
            "id": outreach_id,
            "name": name,
            "company": company,
            "role": role,
            "email": email,
            "linkedin_url": linkedin_url,
            "draft_message": message_body,
            "status": "DRAFT",
        }

    def approve_and_send(self, outreach_id: int) -> bool:
        """Marks outreach as APPROVED / SENT in Excel and queues follow-up due in 5 days."""
        return self.tracker.update_status(outreach_id, ExcelCareerTracker.STATUS_SENT)

    def get_pipeline_summary(self) -> Dict[str, Any]:
        """Retrieves stats and pending follow-ups from the spreadsheet."""
        stats = self.tracker.get_summary_stats()
        followups = self.tracker.get_pending_followups()
        return {
            "stats": stats,
            "pending_followups": followups,
        }

    def execute(self, user_prompt: str, context: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        response_text = self.generate_response(user_prompt, context)
        return {
            "agent": self.name,
            "text": response_text,
            "stats": self.tracker.get_summary_stats(),
        }

    def fallback_response(self, user_prompt: str, context: Optional[Dict[str, Any]] = None) -> str:
        ctx = context or {}
        name = ctx.get("name", "Engineering Leader")
        company = ctx.get("company", "Scale AI / Together AI")
        return (
            f"Hi {name},\n\n"
            f"I've been following {company}'s work scaling distributed inference clusters. "
            f"I've recently been building low-latency LLM serving runtimes with custom PagedAttention implementations "
            f"and continuous batching to minimize TTFT and memory fragmentation.\n\n"
            f"Are you open to a brief 10-minute chat this Thursday to discuss how your team tackles KV cache offloading?"
        )
