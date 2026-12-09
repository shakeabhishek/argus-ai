import logging
from typing import Any, Dict, List, Optional
from config import config
from src.agents.base import BaseAgent
from src.services.apollo_client import ApolloClient
from src.storage.excel_tracker import ExcelCareerTracker

logger = logging.getLogger(__name__)


class CareerOutreachAgent(BaseAgent):
    """Manages job search, Apollo lead discovery, cold email/LinkedIn drafting, and Excel tracking."""

    SYSTEM_PROMPT = """You are the Career & Cold Outreach Specialist for an AI/Systems Engineer.
Your job is to craft concise, deeply compelling, personalized cold outreach messages for:
- Engineering Managers, Founders, and Heads of AI Infrastructure / Systems.
- Roles: AI Systems Engineer, LLM Infra Engineer, High Performance Computing (HPC) Engineer.

Rules for outreach messages:
1. Maximum 75-110 words. Busy engineering leaders delete long essays.
2. Hook them with a specific technical observation (e.g. their recent post, their company's inference latency challenges, open-source work).
3. Connect your expertise directly to their problems (e.g. kernel optimization, distributed inference, custom KV caching).
4. Low-friction Call-to-Action (e.g. 'Open to a 10-min chat next Tuesday?', 'Happy to send over a 2-page design doc I wrote on this')."""

    def __init__(
        self,
        tracker: Optional[ExcelCareerTracker] = None,
        apollo_client: Optional[ApolloClient] = None,
    ):
        super().__init__(
            name="CareerOutreachAgent",
            role="Career & Cold Outreach Pipeline Specialist",
            system_prompt=self.SYSTEM_PROMPT,
        )
        self.tracker = tracker or ExcelCareerTracker(config.CAREER_TRACKER_PATH)
        self.apollo = apollo_client or ApolloClient()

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

    def discover_and_queue_leads(self, count: int = 5) -> List[Dict[str, Any]]:
        """Queries Apollo API for high-target AI infrastructure engineering leaders,
        drafts personalized cold emails referencing their tech stack, and logs them to Excel as DRAFT.
        """
        leads = self.apollo.search_leads(limit=count)
        queued_drafts = []

        for lead in leads:
            notes = lead.get("notes") or f"Tech stack: {', '.join(lead.get('tech_stack', []))}"
            draft = self.draft_outreach(
                name=lead["name"],
                company=lead["company"],
                role=lead["role"],
                email=lead.get("email", ""),
                linkedin_url=lead.get("linkedin_url", ""),
                context_notes=notes,
            )
            queued_drafts.append(draft)

        return queued_drafts

    def format_discovered_leads_summary(self, drafts: List[Dict[str, Any]]) -> str:
        """Formats discovered leads and drafts into an approval summary."""
        if not drafts:
            reason = getattr(self.apollo, "last_error", "") or "No leads returned."
            return f"*Apollo Lead Discovery:* no leads queued. {reason}"
        lines = [
            f"🎯 *Apollo Lead Discovery: {len(drafts)} High-Tier AI Systems Leads Queued*\n",
            "All drafts have been logged to `data/career_outreach_tracker.xlsx` as `DRAFT` pending your approval:\n",
        ]
        for d in drafts:
            lines.append(
                f"• *#{d['id']}*: *{d['name']}* – {d['role']} @ *{d['company']}*\n"
                f"  Email: `{d['email'] or 'N/A'}` | LinkedIn: <{d['linkedin_url']}|Profile>\n"
                f"  > _{d['draft_message'].replace(chr(10), ' ')[:140]}..._\n"
            )
        lines.append("💡 Click *Approve* in Slack or say `'approve outreach #ID'` once you've sent it, to mark it SENT in the tracker.")
        return "\n".join(lines)

    def approve_and_send(self, outreach_id: int) -> bool:
        """Records an approved outreach as SENT (Argus does not send it; you do) and queues a
        follow-up in 5 days. Only a DRAFT can be approved, so a repeat click is a no-op (False)."""
        return self.tracker.update_status(
            outreach_id, ExcelCareerTracker.STATUS_SENT, only_from=[ExcelCareerTracker.STATUS_DRAFT]
        )

    def skip_outreach(self, outreach_id: int) -> bool:
        """Skips a DRAFT. Never overwrites an outreach already approved/sent."""
        return self.tracker.update_status(outreach_id, "SKIPPED", only_from=[ExcelCareerTracker.STATUS_DRAFT])

    def get_pipeline_summary(self) -> Dict[str, Any]:
        """Retrieves stats and pending follow-ups from the spreadsheet."""
        stats = self.tracker.get_summary_stats()
        followups = self.tracker.get_pending_followups()
        return {
            "stats": stats,
            "pending_followups": followups,
        }

    def _fetch_job_url_text(self, url: str) -> str:
        """Fetches job posting text via HTTP first, falling back to Playwright argus-browser for JS-rendered boards."""
        import re
        import urllib.request
        try:
            req = urllib.request.Request(
                url,
                headers={"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"},
            )
            with urllib.request.urlopen(req, timeout=10) as resp:
                html = resp.read().decode("utf-8", errors="ignore")
            from bs4 import BeautifulSoup
            soup = BeautifulSoup(html, "html.parser")
            for tag in soup(["script", "style", "nav", "footer"]):
                tag.decompose()
            txt = re.sub(r"\s+", " ", soup.get_text(" ")).strip()
            if len(txt) >= 350:
                return txt[:6000]
        except Exception as e:
            logger.debug(f"[CareerOutreachAgent] Direct JD fetch failed ({url}): {e}")

        try:
            from src.browser.tool import BrowserTool
            browser = BrowserTool()
            res = browser.execute_run(
                steps=[f"goto {url}", "wait 2000", "extract_text body"],
                headed=False,
            )
            raw = "\n".join(res.step_logs or [])
            if raw.strip():
                return raw[:6000]
        except Exception as be:
            logger.debug(f"[CareerOutreachAgent] Browser JD scrape failed: {be}")
        return ""

    def analyze_job_posting(self, user_prompt: str, context: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Scrapes a job URL or pasted JD, scores fit, tailors resume bullets, drafts outreach, and logs to Excel tracker."""
        import re
        url_match = re.search(r"(https?://[^\s>|]+)", user_prompt)
        job_url = url_match.group(1).rstrip(".,);") if url_match else ""
        jd_text = ""

        if job_url:
            self.report_status(context, "Scraping job posting via browser...")
            jd_text = self._fetch_job_url_text(job_url)

        source_content = jd_text or user_prompt
        self.report_status(context, "Scoring fit & tailoring resume bullets...")

        prompt = (
            f"Analyze this job posting for Abhishek (Columbia MBA×MS candidate focusing on AI Systems, LLM Infrastructure, Distributed Systems, and Product/Tech Leadership).\n\n"
            f"Job URL: {job_url or 'Pasted JD'}\n"
            f"Job Description Content:\n{source_content[:5000]}\n\n"
            f"Provide a structured, actionable recruiting packet:\n"
            f"1. *Role Summary & Fit Score (`X/10`):* Company, exact title, core stack, and why Abhishek fits.\n"
            f"2. *Keyword & Experience Gaps:* 2–3 gaps to proactively address in interviews.\n"
            f"3. *Tailored Resume Bullet Diffs:* 3 sharp, quantified resume bullets tailored directly to this JD.\n"
            f"4. *Hiring Manager Cold Outreach Draft (<= 95 words):* Crisp, technical hook + low-friction CTA.\n"
            f"5. At the very bottom, include one machine-readable line: `TRACKER_META: Company=<name> | Role=<title>`"
        )
        analysis = self.generate_response(prompt, context=context)

        # Auto-log into ExcelCareerTracker
        company_name = "Target Company"
        role_title = "AI Systems Engineer"
        meta_m = re.search(r"TRACKER_META:\s*Company=([^|\n]+)\|\s*Role=([^\n]+)", analysis)
        if meta_m:
            company_name = meta_m.group(1).strip()
            role_title = meta_m.group(2).strip()
            analysis = re.sub(r"\n?TRACKER_META:.*$", "", analysis).strip()

        outreach_id = self.tracker.add_outreach(
            name="Hiring Manager",
            company=company_name,
            role=role_title,
            linkedin_url=job_url,
            draft_message=analysis[:900],
            notes=f"Auto-logged from JD URL: {job_url}" if job_url else "Auto-logged from pasted JD",
        )
        return {
            "agent": self.name,
            "text": f"{analysis}\n\n📊 _Auto-logged to `{config.CAREER_TRACKER_PATH.name}` as Row `#{outreach_id}` (`{role_title}` @ `{company_name}`, status `DRAFT`)._",
            "outreach_id": outreach_id,
            "trace_id": (context or {}).get("_last_trace_id"),
        }

    def sync_recruiting_emails_to_tracker(self, context: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Scans Gmail for interview invites, OAs, recruiter replies, and rejections, syncing them into ExcelCareerTracker."""
        from src.services.google_workspace import GoogleWorkspaceClient
        self.report_status(context, "Scanning Gmail for recruiting updates...")
        gw = GoogleWorkspaceClient()
        query = 'subject:(interview OR application OR recruiter OR assessment OR "coding challenge" OR "next steps" OR offer OR "thank you for applying") newer_than:21d'
        mails = gw.search_gmail_by_query(query, max_results=12)
        if not mails:
            return {
                "agent": self.name,
                "text": "📬 *Recruiting Gmail Sync:* No new interview invites, OAs, or recruiter updates found in the past 21 days.",
                "updates": [],
            }

        updates = []
        for m in mails:
            subj_low = (m.get("subject") or "").lower()
            snip_low = (m.get("snippet") or "").lower()
            combined = f"{subj_low} {snip_low}"
            if any(w in combined for w in ["unfortunately", "not moving forward", "other candidates", "regret to inform", "decided not to proceed"]):
                stage = "REJECTED"
            elif any(w in combined for w in ["offer", "congratulations"]):
                stage = "OFFER"
            elif any(w in combined for w in ["interview", "phone screen", "technical screen", "schedule a call", "availability"]):
                stage = "INTERVIEW"
            elif any(w in combined for w in ["assessment", "hackerrank", "codesignal", "coding challenge", "take-home"]):
                stage = "OA_PENDING"
            else:
                stage = "REPLIED"

            sender = m.get("from", "Recruiter")
            company_guess = sender.split("@")[-1].split(".")[0].replace(">", "").strip().title() if "@" in sender else sender[:28]
            updates.append({
                "company": company_guess,
                "from": sender,
                "subject": m.get("subject", ""),
                "date": m.get("date", ""),
                "stage": stage,
            })

        # Also check stale followups in Excel tracker
        followups = self.tracker.get_pending_followups()
        lines = [f"📬 *Recruiting Gmail Pipeline Sync* (`{len(updates)}` threads scanned)\n"]
        for u in updates[:8]:
            icon = "🎯" if u["stage"] in ("INTERVIEW", "OFFER") else ("🧪" if u["stage"] == "OA_PENDING" else ("❌" if u["stage"] == "REJECTED" else "💬"))
            lines.append(f"• {icon} *[{u['stage']}]* *{u['company']}* — {u['subject']} (`{u['date'][:16]}`)")

        if followups:
            lines.append("\n⏰ *Stale Outreach Needing 5-Day Follow-Up:*")
            for f in followups[:5]:
                lines.append(f"• *{f.get('name')}* @ *{f.get('company')}* ({f.get('role')}) — Status: `{f.get('status')}`")

        return {
            "agent": self.name,
            "text": "\n".join(lines),
            "updates": updates,
            "pending_followups": followups,
        }

    def run_interview_prep(self, user_prompt: str, context: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Runs a structured Company & AI Systems Technical Interview Simulator combining AI Radar + Project Mentor context."""
        from src.memory.vector_store import ArgusVectorStore
        self.report_status(context, "Building AI systems interview simulation...")
        vs = ArgusVectorStore()
        research_hits = vs.search(user_prompt, domain="research", limit=3)
        research_ctx = "\n".join(
            f"- {r.get('payload', {}).get('text', '')[:260]}" for r in research_hits
        ) or "Focus on modern LLM serving (vLLM, PagedAttention, continuous batching, speculative decoding, FP8/INT4 quantization, Triton kernels)."

        prompt = (
            f"Act as a Staff AI Systems Engineer & Hiring Committee Lead running a rigorous technical + behavioral interview prep session.\n"
            f"User Request: {user_prompt}\n\n"
            f"Recent Research / Technical Context:\n{research_ctx}\n\n"
            f"Deliver a crisp, structured *Interview Prep & Mock Round* packet:\n"
            f"*1. Company Technical Angle & Likely Architecture Questions*\n"
            f"*2. 3 Deep Systems Design / Coding Questions* (tailored to LLM infra, GPU memory hierarchy, distributed inference, and product tradeoffs)\n"
            f"*3. 2 Behavioral / Leadership Questions* (aligned with Columbia MBA×MS background)\n"
            f"*4. Staff-Level Rubric & What Separates a Strong Hire*\n"
            f"End by inviting Abhishek to answer Question 1 in-thread for live rubric grading."
        )
        prep_text = self.generate_response(prompt, context=context)
        return {
            "agent": self.name,
            "text": f"🎤 *Technical Interview Simulator*\n\n{prep_text}",
            "trace_id": (context or {}).get("_last_trace_id"),
        }

    def execute(self, user_prompt: str, context: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        import re
        p_lower = user_prompt.lower()

        # Case 0a: URL-to-Tailored Application & Resume Diff
        if re.search(r"https?://", user_prompt) or any(w in p_lower for w in ["tailor resume", "job description", "analyze jd", "analyze job", "resume bullets for"]):
            return self.analyze_job_posting(user_prompt, context=context)

        # Case 0b: Gmail Recruiting Pipeline Sync
        if any(w in p_lower for w in ["sync recruiting", "recruiter email", "recruiting gmail", "pipeline sync", "interview emails", "application status"]):
            return self.sync_recruiting_emails_to_tracker(context=context)

        # Case 0c: Company & Technical Interview Simulator
        if any(w in p_lower for w in ["interview prep", "mock interview", "interview simulator", "prep me for", "interview for", "technical screen"]):
            return self.run_interview_prep(user_prompt, context=context)

        # Case 1: Apollo Lead Search & Auto-Drafting
        if any(w in p_lower for w in ["apollo", "find leads", "discover leads", "search recruiter", "source leaders", "fresh leads"]):
            drafts = self.discover_and_queue_leads(count=5)
            summary_text = self.format_discovered_leads_summary(drafts)
            return {
                "agent": self.name,
                "text": summary_text,
                "drafts": drafts,
                "stats": self.tracker.get_summary_stats(),
            }

        # Case 2: Specific one-off drafting (always returns interactive [Approve & Send] Block Kit gate!)
        if "draft" in p_lower or "send cold email" in p_lower or "reach out to" in p_lower:
            from src.gateway.ui_cards import SlackCardBuilder
            ctx = context or {}
            lead_name = ctx.get("name") or "Target Leader"
            company = ctx.get("company") or "Scale AI / Modal"
            role = ctx.get("role") or "Head of AI Infrastructure"
            draft_res = self.draft_outreach(
                name=lead_name,
                company=company,
                role=role,
                context_notes=user_prompt,
            )
            blocks = SlackCardBuilder.build_outreach_approval_card(
                outreach_id=draft_res["id"],
                name=draft_res["name"],
                company=draft_res["company"],
                role=draft_res["role"],
                email=draft_res.get("email", ""),
                draft_message=draft_res["draft_message"],
                linkedin_url=draft_res.get("linkedin_url", ""),
            )
            return {
                "agent": self.name,
                "status": "pending_approval",
                "text": f"🛡️ *Outreach Draft #{draft_res['id']} Ready for Your Approval* ({draft_res['name']} @ {draft_res['company']})\n\n{draft_res['draft_message']}",
                "blocks": blocks,
                "draft": draft_res,
            }

        # Default: General summary / inquiry
        response_text = self.generate_response(user_prompt, context)
        return {
            "agent": self.name,
            "text": response_text,
            "stats": self.tracker.get_summary_stats(),
            "trace_id": (context or {}).get("_last_trace_id"),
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
