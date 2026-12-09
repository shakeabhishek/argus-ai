import logging
import os
import re
from typing import Any, Dict, Optional
from config import config
from src.agents.base import BaseAgent
from src.agents.ai_radar import AIRadarAgent
from src.agents.career_outreach import CareerOutreachAgent
from src.agents.academic import AcademicAgent
from src.agents.comms_calendar import CommsCalendarAgent
from src.agents.project_mentor import ProjectMentorAgent
from src.agents.linkedin_content import LinkedInContentAgent
from src.memory.user_memory import UserMemoryStore
from src.memory.learnings_manager import LearningsManager
from src.memory.daily_logger import DailyLogManager
from src.memory.channel_registry import ChannelRegistry
from src.memory.auto_learning import AutoLearningEngine
from src.memory.slack_memory import SlackWorkspaceMemory
from src.browser.tool import BrowserTool
from src.utils.slack_formatter import SlackFormatter
from src.services.todo_manager import UnifiedTodoManager

logger = logging.getLogger(__name__)


class ChiefOfStaff(BaseAgent):
    """Master Orchestrator coordinating all domain specialist agents in the swarm."""

    SYSTEM_PROMPT = """You are Argus, the autonomous AI Chief of Staff and master operations lead for an advanced AI & Systems Engineer.
You oversee and coordinate an elite swarm of 5 domain specialist agents:
1. AIRadarAgent (Channel: #ai-radar):
   - Continuously scans arXiv research papers (cs.DC, cs.AR, cs.LG, cs.AI) and extracts practical systems takeaways.
   - Monitors open-source releases for AI runtime frameworks (vLLM, SGLang, Triton, FlashAttention).
2. CareerOutreachAgent (Channel: #career-outreach):
   - Searches Apollo for VP/Head of AI Infrastructure & ML Systems leaders.
   - Drafts high-converting 90-word cold emails tailored to their infra stack.
   - Maintains the Excel outreach pipeline tracker (DRAFT -> SENT).
3. AcademicAgent (Channel: #academic-copilot):
   - Integrated with the Columbia University CourseWorks LMS (the user's actual enrolled courses come from CourseWorks; never assume a course list).
   - Ingests lecture slides and notes into Qdrant vector memory.
   - Provides Socratic tutoring with verbatim slide citations and alerts on upcoming deadlines.
4. CommsCalendarAgent (Channel: #calendar-inbox):
   - Google Calendar schedule triage: warns on tight turnarounds (<15m) and meeting conflicts.
   - Gmail priority triage: prioritizes recruiters/professors, mutes spam, auto-drafts replies.
5. LinkedInContentAgent (Channel: #linkedin-content):
   - Formulates technical, high-signal LinkedIn thought leadership posts for AI systems engineers.

Multi-User & Personalized Memory:
- You maintain isolated, person-specific memory for every user interacting with the swarm.
- When answering, address the user by name if known and adapt your technical depth to their role and background.
- Remember facts and preferences that users tell you across sessions.

Operational Rules & Learnings:
- You strictly adhere to user-specified rules recorded in your Learnings Doc.
- You log operational actions to the daily audit log."""

    def __init__(
        self,
        user_memory: Optional[UserMemoryStore] = None,
        learnings: Optional[LearningsManager] = None,
        daily_logger: Optional[DailyLogManager] = None,
    ):
        super().__init__(
            name="ChiefOfStaff",
            role="Master Swarm Orchestrator & AI Operations Lead",
            system_prompt=self.SYSTEM_PROMPT,
        )
        logger.info("Initializing Chief of Staff Orchestrator...")
        self.user_memory = user_memory or UserMemoryStore()
        self.learnings = learnings or LearningsManager()
        self.daily_logger = daily_logger or DailyLogManager()
        self.channel_registry = ChannelRegistry()
        self.slack_memory = SlackWorkspaceMemory(
            vector_store=self.user_memory.vector_store,
            channel_registry=self.channel_registry,
        )
        self.auto_learning = AutoLearningEngine(
            learnings_manager=self.learnings,
            daily_logger=self.daily_logger,
            channel_registry=self.channel_registry,
        )

        self.radar_agent = AIRadarAgent()
        self.career_agent = CareerOutreachAgent()
        self.academic_agent = AcademicAgent()
        self.comms_agent = CommsCalendarAgent()
        self.project_agent = ProjectMentorAgent()
        self.linkedin_agent = LinkedInContentAgent()

        self.todo_manager = UnifiedTodoManager(
            courseworks_client=self.academic_agent.courseworks,
            workspace_client=self.comms_agent.workspace,
            career_tracker=self.career_agent.tracker,
        )

        self.specialists = {
            "radar": self.radar_agent,
            "career": self.career_agent,
            "academic": self.academic_agent,
            "comms": self.comms_agent,
            "project": self.project_agent,
            "linkedin": self.linkedin_agent,
        }
        self.browser = BrowserTool()

    def _format_result(self, res: Dict[str, Any]) -> Dict[str, Any]:
        if isinstance(res, dict) and "text" in res and res["text"]:
            text = res["text"]
            blocks = []
            
            import re, base64, json, urllib.request, urllib.parse
            
            def mermaid_replacer(match):
                try:
                    code = match.group(1).strip()
                    # Ensure node labels containing colons, parentheses, or ampersands are wrapped in double quotes for mermaid.ink
                    def _quote_label(m):
                        node_id = m.group(1)
                        label = m.group(2).strip()
                        if not (label.startswith('"') and label.endswith('"')):
                            label = label.replace('"', "'")
                            return f'{node_id}["{label}"]'
                        return m.group(0)
                    code = re.sub(r"\b([A-Za-z0-9_]+)\[([^\[\]\n]+)\]", _quote_label, code)
                    encoded = base64.urlsafe_b64encode(code.encode('utf-8')).decode('utf-8')
                    url = f"https://mermaid.ink/img/{encoded}"
                    blocks.append({
                        "type": "image",
                        "image_url": url,
                        "alt_text": "Mermaid Diagram"
                    })
                except Exception as e:
                    logger.warning(f"Failed to build Mermaid image block: {e}")
                return ""
            
            text = re.sub(r"```\s*mermaid\s*\n(.*?)\n```", mermaid_replacer, text, flags=re.DOTALL | re.IGNORECASE)
            
            def quickchart_replacer(match):
                try:
                    code = match.group(1).strip()
                    payload = json.loads(code)
                    if "chart" not in payload and "type" in payload:
                        payload = {"chart": payload}
                        
                    data = json.dumps(payload).encode('utf-8')
                    req = urllib.request.Request("https://quickchart.io/chart/create", data=data, headers={'Content-Type': 'application/json'}, method="POST")
                    with urllib.request.urlopen(req, timeout=5) as response:
                        body = json.loads(response.read().decode('utf-8'))
                        if body.get("success") and body.get("url"):
                            blocks.append({
                                "type": "image",
                                "image_url": body["url"],
                                "alt_text": "Data Chart"
                            })
                except Exception as e:
                    import logging
                    logging.warning(f"Failed to generate quickchart: {e}")
                return ""

            text = re.sub(r"```(?:quickchart|chart)\s*\n(\{.*?\})\n```", quickchart_replacer, text, flags=re.DOTALL)

            def latex_replacer(match):
                raw_latex = match.group(1).strip()
                if not raw_latex:
                    return ""
                try:
                    # Render crisp high-DPI PNG via CodeCogs LaTeX engine
                    clean_tex = " ".join(line.strip() for line in raw_latex.splitlines() if line.strip())
                    tex_query = f"\\dpi{{200}}\\bg{{white}} {clean_tex}"
                    url = f"https://latex.codecogs.com/png.image?{urllib.parse.quote(tex_query)}"
                    blocks.append({
                        "type": "image",
                        "image_url": url,
                        "alt_text": f"Formula: {clean_tex[:120]}"
                    })
                except Exception as e:
                    logger.warning(f"Failed to build LaTeX image block: {e}")
                # Also return a clean inline-code readable formula in the text body so it reads naturally in place
                readable = SlackFormatter._clean_inline_latex(raw_latex)
                return f"\n> {readable}\n"

            text = re.sub(r"```(?:latex|math)\s*\n(.*?)\n```", latex_replacer, text, flags=re.DOTALL)
            text = re.sub(r"\$\$\s*(.*?)\s*\$\$", latex_replacer, text, flags=re.DOTALL)

            raw_after_visuals = text
            res["text"] = SlackFormatter.format_for_slack(raw_after_visuals)

            from src.gateway.ui_cards import SlackCardBuilder
            trace_id = res.get("trace_id")
            has_custom_ui = bool(res.get("blocks") or res.get("attachments"))

            if has_custom_ui:
                if blocks and res.get("blocks"):
                    res["blocks"].extend(blocks)
                if trace_id and res.get("blocks") and not res.get("attachments"):
                    fb_block = SlackCardBuilder.build_feedback_actions_block(trace_id)
                    if not any(b.get("type") == "actions" and str(b.get("block_id", "")).startswith("argus_fb_") for b in res["blocks"]):
                        res["blocks"].append(fb_block)
            elif res.get("text"):
                # Universal minimalist UI wrapper: guarantees EVERY Argus output renders as a clean,
                # color-accented Slack card with zero decorative emojis and native Slack tables.
                card_payload = SlackCardBuilder.build_universal_response_payload(
                    agent_name=res.get("agent", "Argus"),
                    raw_text=raw_after_visuals,
                    trace_id=trace_id,
                    extra_blocks=blocks or None,
                )
                res["attachments"] = card_payload["attachments"]

        return res

    def run_multi_agent_chain(self, message: str, ctx: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Executes cross-agent specialist chains for compound workflows."""
        msg_lower = message.lower()

        # Chain 1: Paper -> Project Mentor -> LinkedIn Content
        is_paper_project_linkedin = (
            any(w in msg_lower for w in ["paper", "arxiv", "inference", "research"])
            and any(w in msg_lower for w in ["linkedin", "post", "thought leadership"])
        )
        if is_paper_project_linkedin:
            self.report_status(ctx, "Chain 1/3: Scanning AI Radar papers...")
            radar_res = self.radar_agent.execute(message, ctx)
            radar_text = radar_res.get("text", "")

            self.report_status(ctx, "Chain 2/3: Linking to systems projects...")
            mentor_prompt = (
                f"Connect these recent AI research insights to Abhishek's AI systems / Triton / LLM inference portfolio:\n"
                f"Original Request: {message}\n\nResearch Digest:\n{radar_text[:2000]}\n\n"
                f"Give 3 concrete architectural connections and benchmark angles."
            )
            mentor_text = self.project_agent.generate_response(mentor_prompt, ctx)

            self.report_status(ctx, "Chain 3/3: Drafting LinkedIn post...")
            li_prompt = (
                f"Draft a high-signal technical LinkedIn post based on:\n"
                f"1. Research Insights:\n{radar_text[:1500]}\n\n"
                f"2. Systems Engineering Angle:\n{mentor_text[:1500]}\n\n"
                f"Make it punchy, authoritative, zero fluff, ready to publish."
            )
            li_text = self.linkedin_agent.generate_uncited(li_prompt, ctx)
            from src.gateway.ui_cards import SlackCardBuilder
            combined = (
                f"### 1. Research Signal (AIRadar)\n{radar_text[:900]}\n\n"
                f"### 2. Systems Engineering Tie-In (ProjectMentor)\n{mentor_text[:1000]}\n\n"
                f"### 3. Ready-to-Publish LinkedIn Draft (LinkedInContent)\n{li_text}"
            )
            chain_payload = SlackCardBuilder.build_chain_plan_payload(
                title="Multi-Agent Workflow — Research to LinkedIn",
                steps=[
                    {"title": "AIRadar · Scan top inference papers", "status": "complete", "detail": "Extracted recent arXiv & GitHub breakthroughs"},
                    {"title": "ProjectMentor · Link to systems portfolio", "status": "complete", "detail": "Mapped Triton / LLM inference benchmark angles"},
                    {"title": "LinkedInContent · Draft technical post", "status": "complete", "detail": "Synthesized publish-ready narrative"},
                ],
                body_markdown=combined,
                color=SlackCardBuilder.COLOR_ACCENT,
                trace_id=ctx.get("_last_trace_id"),
            )
            return {
                "agent": "ArgusChain(Radar→Mentor→LinkedIn)",
                "text": combined,
                "blocks": chain_payload.get("blocks"),
                "attachments": chain_payload.get("attachments"),
                "trace_id": ctx.get("_last_trace_id"),
            }

        # Chain 2: Unified "Prep Me for Tomorrow" Executive Brief
        is_prep_tomorrow = any(p in msg_lower for p in [
            "prep me for tomorrow", "prepare me for tomorrow", "tomorrow's brief",
            "tomorrow brief", "plan my tomorrow", "what do i have tomorrow",
        ])
        if is_prep_tomorrow:
            self.report_status(ctx, "Chain 1/3: Checking tomorrow's deadlines...")
            acad_tom = self.academic_agent.format_deadlines_summary(query="tomorrow")
            self.report_status(ctx, "Chain 2/3: Scanning calendar & inbox...")
            cal_text = self.comms_agent.format_schedule_briefing()
            self.report_status(ctx, "Chain 3/3: Checking career follow-ups...")
            pipe = self.career_agent.get_pipeline_summary()
            followups = pipe.get("pending_followups", [])
            fu_lines = "\n".join(
                f"• *{f.get('name')}* @ *{f.get('company')}* ({f.get('role')})"
                for f in followups[:4]
            ) or "• No overdue recruiting follow-ups."

            synth_prompt = (
                f"Synthesize a crisp, executive Tomorrow Prep Plan for Abhishek from these three specialist reports:\n\n"
                f"--- ACADEMIC DEADLINES (TOMORROW) ---\n{acad_tom}\n\n"
                f"--- CALENDAR & SCHEDULE ---\n{cal_text[:1400]}\n\n"
                f"--- CAREER FOLLOW-UPS ---\n{fu_lines}\n\n"
                f"Output an organized battle plan with: ### Top 3 Priorities, ### Academic Deliverables, ### Schedule & Focus Blocks, and ### Recruiting Actions."
            )
            brief = self.generate_response(synth_prompt, ctx)
            from src.gateway.ui_cards import SlackCardBuilder
            chain_payload = SlackCardBuilder.build_chain_plan_payload(
                title="Tomorrow Executive Prep — 3 Specialists",
                steps=[
                    {"title": "AcademicAgent · Tomorrow's deliverables", "status": "complete", "detail": "Checked CourseWorks deadlines & readings"},
                    {"title": "CommsCalendarAgent · Schedule & conflicts", "status": "complete", "detail": "Reviewed Google Calendar & focus gaps"},
                    {"title": "CareerOutreachAgent · Pipeline follow-ups", "status": "complete", "detail": f"{len(followups)} pending follow-up(s) checked"},
                ],
                body_markdown=brief,
                color=SlackCardBuilder.COLOR_PRIMARY,
                trace_id=ctx.get("_last_trace_id"),
            )
            return {
                "agent": "ArgusChain(Academic+Comms+Career)",
                "text": brief,
                "blocks": chain_payload.get("blocks"),
                "attachments": chain_payload.get("attachments"),
                "trace_id": ctx.get("_last_trace_id"),
            }

        return None

    def _prepare_user_context(self, message: str, context: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        ctx = dict(context or {})
        user_id = ctx.get("user") or "default_owner"
        user_name = ctx.get("user_name")
        self.user_memory.get_or_create_user(user_id, name=user_name)
        ctx["user_context"] = self.user_memory.get_user_context(user_id, query=message)
        ctx["rules_context"] = self.learnings.format_rules_for_system_prompt()
        clean_channel = ctx.get("channel", "general").strip("#").lower()
        ctx["_sources"] = list(ctx.get("_sources") or []) + self.slack_memory.get_cross_channel_sources(
            query=message,
            current_channel=clean_channel,
            limit=4,
        )
        return ctx

    def _finalize_result(self, res: Dict[str, Any], user_id: str, message: str, channel: str, user_name: str = "") -> Dict[str, Any]:
        formatted = self._format_result(res)
        text_out = formatted.get("text", "")
        if text_out:
            self.user_memory.record_interaction(user_id, message, text_out, channel=channel)
            self.daily_logger.log_interaction(
                user_id=user_id,
                user_name=user_name or user_id,
                channel=channel,
                agent=formatted.get("agent", "Argus"),
                query=message,
                response_summary=text_out[:120],
            )
        return formatted

    def _describe_channel(self, channel: str) -> str:
        info = self.channel_registry.get_channel_info(channel)
        if info:
            return f"In this channel, I serve as your *{info['title']}* (`{info['agent']}`). {info['description']}"
        return "In this channel, I orchestrate the Argus multi-agent swarm."

    ORCHESTRATOR_TOOLS = """
1. comms_calendar
   - When: Anything involving Google Calendar, agenda, schedule, timeline, meetings, availability, scheduling events, Gmail inbox triage, drafting/sending emails, study timeblocks, or meeting dossiers.
   - Args: {}
2. academic
   - When: Anything involving Columbia courses, lectures, slides, syllabi, course announcements, homework, assignments, solving assignments, exams, mock quizzes, flashcards, cheat sheets, CourseWorks/Gradescope/Ed Discussion, academic deadlines, or uploaded study files/screenshots.
   - Args: {}
3. todos
   - When: Managing or viewing the unified task / todo list (view todos, mark a task done/completed, reopen/undo a completed task, or add a new personal task).
   - Args: {"action": "view | complete | uncomplete | add", "target": "task id, number, or title substring (for complete/uncomplete/add)", "show_all": false}
4. career
   - When: Job postings/URLs, resume bullet diffs, recruiting pipeline, recruiter emails, Apollo lead discovery, cold outreach drafts, Excel outreach tracker, or technical interview prep.
   - Args: {}
5. ai_radar
   - When: AI research papers, arXiv, trending GitHub repos, model launches, vLLM/SGLang/inference research digests.
   - Args: {}
6. project_mentor
   - When: Software/AI systems engineering architecture advice, Triton/CUDA kernels, technical portfolio projects.
   - Args: {}
7. linkedin
   - When: Drafting or brainstorming LinkedIn posts and technical thought leadership.
   - Args: {}
8. health_watchdog
   - When: Checking Argus system health, service uptime, CourseWorks/Google/Qdrant/Postgres/Gemini token or credential status.
   - Args: {}
9. multi_agent_chain
   - When: Compound cross-agent workflows explicitly combining multiple domains:
     - "research_to_linkedin": find an AI paper/research insight AND connect it to systems projects AND draft a LinkedIn post.
     - "prep_tomorrow": a unified cross-domain tomorrow battle plan combining academic deadlines + calendar + career follow-ups (NOTE: if the user ONLY asks for their calendar/agenda for tomorrow, pick `comms_calendar` instead!).
   - Args: {"chain": "research_to_linkedin | prep_tomorrow"}
10. rules_memory
   - When: Managing Argus rules/learnings (add/view/delete rule), viewing daily operational logs, checking or clearing personal user memory profile, searching Slack history/overview, or asking what the current channel is for.
   - Args: {"action": "add_rule | list_rules | delete_rule | check_logs | show_profile | clear_memory | slack_search | slack_channel_digest | slack_overview | channel_info", "value": "rule text, rule id, search query, or channel name if applicable"}
11. browse_url
   - When: User explicitly asks Argus to open/browse/screenshot a specific http(s) URL in the Playwright browser sidecar.
   - Args: {"url": "https://..."}
12. direct_chat
   - When: General conversation, greeting, brainstorming, or questions not tied to any specific specialist tool above.
   - Args: {}
"""

    def _execute_orchestrator_plan(
        self,
        plan: Dict[str, Any],
        message: str,
        ctx: Dict[str, Any],
        user_id: str,
        user_name: str,
        channel_name: str,
    ) -> Optional[Dict[str, Any]]:
        """Executes the LLM-chosen specialist or orchestrator action."""
        tool = plan.get("tool", "")
        args = plan.get("args") or {}

        if tool == "comms_calendar":
            return self.comms_agent.execute(message, ctx)

        if tool == "academic":
            return self.academic_agent.execute(message, ctx)

        if tool == "career":
            self.report_status(ctx, "Querying Career & Recruiting pipeline...")
            return self.career_agent.execute(message, ctx)

        if tool == "ai_radar":
            self.report_status(ctx, "Scanning AI Radar feeds...")
            return self.radar_agent.execute(message, ctx)

        if tool == "project_mentor":
            self.report_status(ctx, "Consulting Project Mentor...")
            return self.project_agent.execute(message, ctx)

        if tool == "linkedin":
            self.report_status(ctx, "Drafting LinkedIn content...")
            return self.linkedin_agent.execute(message, ctx)

        if tool == "health_watchdog":
            from src.services.health_watchdog import HealthWatchdog
            self.report_status(ctx, "Running unified health watchdog...")
            wd = HealthWatchdog(orchestrator=self)
            rep = wd.check_all()
            payload = wd.build_slack_payload(rep)
            return {
                "agent": "ArgusWatchdog",
                "text": payload["text"],
                "blocks": payload.get("blocks"),
                "attachments": payload.get("attachments"),
                "health": rep,
            }

        if tool == "multi_agent_chain":
            chain_name = args.get("chain", "")
            forced_msg = message
            if chain_name == "prep_tomorrow" and "prep me for tomorrow" not in message.lower():
                forced_msg = f"prep me for tomorrow ({message})"
            elif chain_name == "research_to_linkedin" and "linkedin" not in message.lower():
                forced_msg = f"{message} paper linkedin post"
            chain_res = self.run_multi_agent_chain(forced_msg, ctx)
            if chain_res:
                return chain_res

        if tool == "todos":
            action = (args.get("action") or "view").lower()
            target = str(args.get("target") or "").strip()
            if action == "complete" and target:
                task = self.todo_manager.complete_task(target, auto_mark_email_read=True)
                if task:
                    email_note = " (Gmail email marked read)" if task.get("source") == "GMAIL" else ""
                    disp_id = self.todo_manager.get_display_id(task["id"])
                    active_cnt = len(self.todo_manager.get_active_todos())
                    return {"agent": "Argus", "text": f"**Completed:** {task['title']} (`#{disp_id}`){email_note}\n_{active_cnt} active tasks remaining._"}
                return {"agent": "Argus", "text": f"Could not find an active task matching `{target}`. Ask for your todo list to view open items."}
            if action == "uncomplete" and target:
                task = self.todo_manager.uncomplete_task(target)
                if task:
                    disp_id = self.todo_manager.get_display_id(task["id"])
                    return {"agent": "Argus", "text": f"**Reopened:** {task['title']} (`#{disp_id}`) is back on your active list."}
                return {"agent": "Argus", "text": f"Could not find a completed task matching `{target}`."}
            if action == "add" and target:
                task = self.todo_manager.add_manual_task(target, priority=self.todo_manager.PRIORITY_P1)
                disp_id = self.todo_manager.get_display_id(task["id"])
                return {"agent": "Argus", "text": f"**Added Task:** {task['title']} (`#{disp_id}`) · Due: {task['due_human']}"}
            show_all = bool(args.get("show_all", False))
            return {
                "agent": "Argus",
                "text": self.todo_manager.format_slack_todo_list(show_all=show_all),
                "blocks": self.todo_manager.build_slack_todo_blocks(),
                "tasks": self.todo_manager.get_active_todos(),
            }

        if tool == "rules_memory":
            action = (args.get("action") or "").lower()
            val = str(args.get("value") or "").strip()
            if action == "add_rule" and val:
                new_rule = self.learnings.add_rule(val, author=user_name)
                return {"agent": "Argus", "text": f"**Rule Recorded** (`#{new_rule['id']}` · `{new_rule['category']}`)\n> {new_rule['rule']}"}
            if action == "list_rules":
                return {"agent": "Argus", "text": self.learnings.format_rules_for_slack()}
            if action == "delete_rule" and val.isdigit():
                if self.learnings.remove_rule(int(val)):
                    return {"agent": "Argus", "text": f"Rule `#{val}` deactivated."}
                return {"agent": "Argus", "text": f"Could not find active rule `#{val}`."}
            if action == "check_logs":
                return {"agent": "Argus", "text": self.daily_logger.format_logs_for_slack()}
            if action == "show_profile":
                profile = self.user_memory.get_or_create_user(user_id)
                facts_list = "\n".join([f"• {f}" for f in profile.get("facts", [])]) or "• No personal facts recorded yet."
                return {"agent": "Argus", "text": f"**Memory Profile — {profile.get('name', 'User')}**\n\n{facts_list}"}
            if action == "clear_memory":
                self.user_memory.clear_user_memory(user_id)
                return {"agent": "Argus", "text": f"Memory cleared for {user_name}."}
            if action == "slack_search" and val:
                matches = self.slack_memory.search_workspace(val, limit=5)
                if matches:
                    lines = [f"**Slack Search:** `{val}`\n"] + [
                        f"• **#{m['channel']}** ({m['user_name']}, {m['time_human']}): {re.sub(r'<@[A-Za-z0-9_]+>', '', m['text']).strip()[:160]}"
                        for m in matches
                    ]
                    return {"agent": "Argus", "text": "\n".join(lines), "results": matches}
                return {"agent": "Argus", "text": f"No discussions matching `{val}` found across Slack."}
            if action == "slack_channel_digest" and val:
                digest = self.slack_memory.get_channel_digest(val.lstrip("#"))
                return {"agent": "Argus", "text": digest["summary"], "data": digest}
            if action == "slack_overview":
                return {"agent": "Argus", "text": self.slack_memory.get_workspace_overview()}
            if action == "channel_info":
                return {"agent": "Argus", "text": f"**Channel: #{channel_name}**\n\n{self._describe_channel(channel_name)}"}

        if tool == "browse_url" and args.get("url"):
            url = str(args["url"]).strip()
            run_res = self.browser.execute_run(steps=[f"goto {url}", "wait 1500", "screenshot"], headed=True)
            return {
                "agent": "ArgusBrowser",
                "text": f"**Browser Run** · `{run_res.status}` · {run_res.last_url or url}\n```\n{chr(10).join(run_res.step_logs)}\n```",
            }

        if tool == "direct_chat":
            self.report_status(ctx, "Synthesizing response...")
            return {"agent": "Argus", "text": self.generate_response(message, ctx), "trace_id": ctx.get("_last_trace_id")}

        return None

    def route_by_channel(self, channel_name: str, message: str, context: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """LLM-first orchestrator router (uses channel affinity as context, never brittle hardcoded shortcuts)."""
        clean_channel = channel_name.strip("#").lower()
        channel_id = (context or {}).get("channel_id", "")

        if clean_channel in ["general", "", "none"] and channel_id:
            resolved = self.channel_registry.resolve_channel_name(channel_id, default="general")
            if resolved != "general":
                clean_channel = resolved
                channel_name = resolved

        ctx = self._prepare_user_context(message, context)
        user_id = ctx.get("user") or "default_owner"
        user_name = ctx.get("user_name") or user_id

        learning_res = self.auto_learning.inspect_and_learn(
            user_message=message,
            user_name=user_name,
            user_id=user_id,
            channel=clean_channel,
            channel_id=channel_id,
        )
        if learning_res.get("type") == "CHANNEL" and learning_res.get("channel"):
            clean_channel = learning_res["channel"]
            channel_name = clean_channel

        # LLM-first orchestration: Gemini decides the right specialist/tool using message + channel + thread context
        self.report_status(ctx, "Routing request...")
        plan = self.plan_tool_call(
            user_prompt=message,
            tools_catalog=self.ORCHESTRATOR_TOOLS,
            context=ctx,
            extra_instructions=(
                f"- Current channel is `#{clean_channel}`. Use channel domain as a strong tie-breaker when the message is ambiguous "
                f"(e.g., `#academic-qna`/`#academic-copilot` -> `academic`, `#calendar-inbox` -> `comms_calendar`, "
                f"`#career-outreach` -> `career`, `#ai-radar` -> `ai_radar`, `#linkedin-content` -> `linkedin`).\n"
                f"- HOWEVER, if the user clearly asks for a different domain (e.g. asking about their calendar/agenda inside `#academic-copilot`, "
                f"or asking to complete a todo inside `#calendar-inbox`), ALWAYS route to the domain the user actually asked for!\n"
                f"- If the user ONLY asks for their calendar/agenda/timeline (even for tomorrow or Friday), route to `comms_calendar`, NOT `multi_agent_chain`."
            ),
        )

        res = None
        if plan:
            res = self._execute_orchestrator_plan(plan, message, ctx, user_id, user_name, channel_name)

        # Offline fallback ONLY when Gemini API is unavailable
        if res is None:
            ai_radar_targets = {config.SLACK_CHANNEL_AI_RADAR.lower(), os.getenv("SLACK_CHANNEL_ID_AI_RADAR", "").lower()} - {""}
            career_targets = {config.SLACK_CHANNEL_CAREER.lower(), os.getenv("SLACK_CHANNEL_ID_CAREER", "").lower()} - {""}
            academic_targets = {config.SLACK_CHANNEL_ACADEMIC.lower(), os.getenv("SLACK_CHANNEL_ID_ACADEMIC", "").lower(), "academic-qna"} - {""}
            calendar_targets = {config.SLACK_CHANNEL_CALENDAR.lower(), os.getenv("SLACK_CHANNEL_ID_CALENDAR", "").lower()} - {""}
            linkedin_targets = {config.SLACK_CHANNEL_LINKEDIN.lower(), os.getenv("SLACK_CHANNEL_ID_LINKEDIN", "").lower()} - {""}

            if clean_channel in ai_radar_targets or (channel_id and channel_id.lower() in ai_radar_targets):
                res = self.radar_agent.execute(message, ctx)
            elif clean_channel in career_targets or (channel_id and channel_id.lower() in career_targets):
                res = self.career_agent.execute(message, ctx)
            elif clean_channel in academic_targets or clean_channel.startswith("academic") or (channel_id and channel_id.lower() in academic_targets):
                res = self.academic_agent.execute(message, ctx)
            elif clean_channel in calendar_targets or (channel_id and channel_id.lower() in calendar_targets):
                res = self.comms_agent.execute(message, ctx)
            elif clean_channel in linkedin_targets or (channel_id and channel_id.lower() in linkedin_targets):
                res = self.linkedin_agent.execute(message, ctx)
            else:
                res = self.route_by_intent(message, ctx)

        if learning_res.get("learned") and learning_res.get("notice"):
            if "text" in res and res["text"]:
                res["text"] = res["text"] + "\n\n" + learning_res["notice"]

        return self._finalize_result(res, user_id, message, channel_name, user_name=user_name)

    def route_by_intent(self, message: str, context: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Classifies user intent and delegates to the appropriate specialist,
        handles rules/learnings commands, daily log inspections, or general inquiries."""
        ctx = self._prepare_user_context(message, context)
        user_id = ctx.get("user") or "default_owner"
        user_name = ctx.get("user_name") or user_id
        channel_name = ctx.get("channel", "").lower().strip("#")
        channel_id_val = ctx.get("channel_id", "")
        msg_lower = message.lower().strip()

        # Inquiries about the current channel or its job
        if any(p in msg_lower for p in ["what is this channel", "what's this channel", "what channel is this", "what do you do in this channel", "what is your job in this channel", "what is your role in this channel", "what's your job in this channel"]):
            if channel_name and channel_name not in ["general", "im"]:
                return {
                    "agent": "Argus",
                    "text": (
                        f"📍 *Channel: #{channel_name}*\n\n"
                        f"{self._describe_channel(channel_name)}"
                    ),
                }
            else:
                scope_note = (
                    f"⚠️ *Channel Awareness Note:* I received channel ID `{channel_id_val}` rather than the channel name because my Slack Bot Token is missing the `channels:read` (and `groups:read`) OAuth scopes.\n\n"
                    if channel_id_val else ""
                )
                return {
                    "agent": "Argus",
                    "text": (
                        f"{scope_note}📍 *Argus Swarm Dedicated Channels & Roles:*\n\n"
                        f"• *#{config.SLACK_CHANNEL_AI_RADAR}* – AI Knowledge Radar: arXiv systems breakthroughs, inference engines, vLLM/Triton releases\n"
                        f"• *#{config.SLACK_CHANNEL_CAREER}* – Career Outreach: Recruiter leads, Apollo prospecting, Excel outreach pipeline\n"
                        f"• *#{config.SLACK_CHANNEL_ACADEMIC}* – Academic Co-Pilot: Columbia CourseWorks grounding, homework tutoring, deadline tracking\n"
                        f"• *#{config.SLACK_CHANNEL_CALENDAR}* – Calendar & Inbox: Google Calendar scheduling, turnaround risks, priority inbox triage\n"
                        f"• *#{config.SLACK_CHANNEL_LINKEDIN}* – LinkedIn Content: High-signal technical thought leadership posts\n\n"
                        "💡 *To let Argus auto-detect this channel:* In *api.slack.com* under *OAuth & Permissions* > *Bot Token Scopes*, add `channels:read` and `groups:read`, then click *Reinstall to Workspace*.\n"
                        "💡 *Or simply tell me:* '_Argus, this is the ai-radar channel_' and I will auto-learn it immediately!"
                    ),
                }

        # ==========================================
        # 0. Intelligent Unified Todo & Action Items
        # ==========================================
        # Complete task: '@Argus todo done <id>' or '@Argus done <id>'
        done_match = re.search(r"^(?:(?:todo|task)\s+done|done|complete\s+task|finish\s+task)\s+([a-zA-Z0-9_\-]+)", msg_lower)
        if done_match:
            target_id = done_match.group(1).strip()
            task = self.todo_manager.complete_task(target_id, auto_mark_email_read=True)
            if task:
                email_note = " (Associated Gmail email auto-marked as read)" if task.get("source") == "GMAIL" else ""
                disp_id = self.todo_manager.get_display_id(task["id"])
                active_cnt = len(self.todo_manager.get_active_todos())
                return {
                    "agent": "Argus",
                    "text": f"✅ *Completed:* *{task['title']}* (`#{disp_id}`){email_note} 🎉\n_{active_cnt} active tasks remaining._",
                }
            return {
                "agent": "Argus",
                "text": f"⚠️ Could not find active task matching `{target_id}`. Reply `@Argus todo` to view current item numbers.",
            }

        # Undo / Re-open task: '@Argus todo undo <id>' or '@Argus undo <id>'
        undo_match = re.search(r"^(?:(?:todo|task)\s+undo|undo|uncomplete\s+task|uncomplete)\s+([a-zA-Z0-9_\-]+)", msg_lower)
        if undo_match:
            target_id = undo_match.group(1).strip()
            task = self.todo_manager.uncomplete_task(target_id)
            if task:
                disp_id = self.todo_manager.get_display_id(task["id"])
                return {
                    "agent": "Argus",
                    "text": f"↩️ *Reopened Task:* *{task['title']}* (`#{disp_id}`) is back on your active list.",
                }
            return {
                "agent": "Argus",
                "text": f"⚠️ Could not find completed task matching `{target_id}` to reopen.",
            }

        # Add manual task: '@Argus todo add <title>'
        add_match = re.search(r"^(?:todo\s+add|add\s+task|add\s+todo)\s+(.+)$", message.strip(), re.IGNORECASE)
        if add_match:
            task_title = add_match.group(1).strip()
            task = self.todo_manager.add_manual_task(task_title, priority=self.todo_manager.PRIORITY_P1)
            disp_id = self.todo_manager.get_display_id(task["id"])
            return {
                "agent": "Argus",
                "text": f"📌 *Added Task:* *{task['title']}* (`#{disp_id}`)\n⏰ Due: *{task['due_human']}*",
            }

        # View / check todo list
        if any(w in msg_lower for w in [
            "todo", "todos", "action items", "what should i do", "my tasks",
            "check tasks", "list tasks", "show tasks", "what's on my plate",
            "what to do", "show todos", "get todos", "view todos", "task list",
            "my todo list", "what's on my todo list", "whats on my todo list",
        ]):
            show_all = "all" in msg_lower
            todo_text = self.todo_manager.format_slack_todo_list(show_all=show_all)
            todo_blocks = self.todo_manager.build_slack_todo_blocks()
            return {
                "agent": "Argus",
                "text": todo_text,
                "blocks": todo_blocks,
                "tasks": self.todo_manager.get_active_todos(),
            }

        # ==========================================
        # 0.5 Google Calendar Scheduling & Inquiries
        # ==========================================
        from src.agents.comms_calendar import CommsCalendarAgent
        if CommsCalendarAgent.is_calendar_capability_inquiry(message):
            return self.comms_agent.get_calendar_capability_response()

        if CommsCalendarAgent.is_calendar_schedule_request(message):
            return self.comms_agent.schedule_natural_language_event(message, ctx)

        # ==========================================
        # 1. Operational Rules & Learnings Doc
        # ==========================================
        # Case A: Adding a new rule or learning
        rule_add_match = re.search(r"^(?:add\s+)?(?:rule|learning):\s*(.+)$", message.strip(), re.IGNORECASE)
        if rule_add_match:
            rule_text = rule_add_match.group(1).strip()
            new_rule = self.learnings.add_rule(rule_text, author=user_name)
            self.daily_logger.log_event(
                event_type="RULE_ADDED",
                user_id=user_id,
                user_name=user_name,
                channel=channel_name,
                summary=f"Added Rule #{new_rule['id']}: {rule_text[:80]}",
            )
            return {
                "agent": "Argus",
                "text": (
                    f"📜 *New Operational Rule Recorded:* `#{new_rule['id']}` `[{new_rule['category']}]`\n"
                    f"> {new_rule['rule']}\n\n"
                    f"• *Author:* {user_name}\n"
                    f"• *Enforcement:* Instantly applied to all swarm specialist agents\n"
                    "• *Document:* Persisted to `LEARNINGS.md`"
                ),
            }

        # Case B: Showing active rules / learnings
        if (
            any(p in msg_lower for p in ["show rules", "view rules", "list rules", "show learnings", "view learnings", "what are your rules", "see rules"])
            or ("rule" in msg_lower and any(w in msg_lower for w in ["what", "learnt", "learned", "know", "remember", "have"]))
            or ("learning" in msg_lower and any(w in msg_lower for w in ["what", "learnt", "learned", "know", "remember", "have"]))
        ):
            return {
                "agent": "Argus",
                "text": self.learnings.format_rules_for_slack(),
            }

        # Case C: Deleting / deactivating a rule
        del_match = re.search(r"(?:delete|remove)\s+rule\s+#?(\d+)", msg_lower)
        if del_match:
            rule_id = int(del_match.group(1))
            if self.learnings.remove_rule(rule_id):
                return {"agent": "Argus", "text": f"🗑️ *Rule #{rule_id} has been deactivated and removed from prompt enforcement.*"}
            return {"agent": "Argus", "text": f"⚠️ Could not find active Rule `#{rule_id}`."}

        # ==========================================
        # 2. Daily Activity & Operational Logs
        # ==========================================
        if any(p in msg_lower for p in ["check logs", "show logs", "view logs", "daily log", "operational log", "audit log", "show daily log", "check log"]):
            return {
                "agent": "Argus",
                "text": self.daily_logger.format_logs_for_slack(),
            }

        # ==========================================
        # 3. Person-Specific Memory Profiles
        # ==========================================
        if any(p in msg_lower for p in ["what do you remember", "what do you know about me", "who am i", "my profile", "what's my background", "what do you recall"]):
            profile = self.user_memory.get_or_create_user(user_id)
            facts_list = "\n".join([f"• {f}" for f in profile.get("facts", [])]) or "• No personal facts recorded yet."
            return {
                "agent": "Argus",
                "text": (
                    f"🧠 *Personal Memory Profile for {profile.get('name', 'User')}:*\n\n"
                    f"*Role:* {profile.get('role', 'Collaborator')}\n"
                    f"*Recorded Facts:*\n{facts_list}\n\n"
                    f"*Total Interactions:* {profile.get('interaction_count', 1)}\n\n"
                    "💡 _Tell me 'remember that <fact>' to add to your profile or 'clear my memory' to wipe it._"
                ),
            }

        if any(p in msg_lower for p in ["clear my memory", "forget what you know", "forget me"]):
            self.user_memory.clear_user_memory(user_id)
            return {
                "agent": "Argus",
                "text": f"🧹 *Memory cleared for {user_name}.* All your recorded personal facts have been wiped.",
            }

        # ==========================================
        # 3.5 Slack Workspace Situational Awareness & Cross-Channel Inquiries
        # ==========================================
        # Specific channel query: e.g. "what happened in #ai-radar today?", "what was discussed in academic-copilot?"
        ch_match = re.search(r"(?:what happened in|what was discussed in|activity in|what did we say in|what's going on in|whats going on in)\s+#?([a-zA-Z0-9_\-]+)", msg_lower)
        if ch_match:
            target_ch = ch_match.group(1).strip()
            digest = self.slack_memory.get_channel_digest(target_ch)
            return {
                "agent": "Argus",
                "text": digest["summary"],
                "data": digest,
            }

        # Workspace-wide Slack summary / what's happening on Slack
        if any(p in msg_lower for p in [
            "what's going on on slack", "whats going on on slack", "what is going on on slack",
            "what's happening on slack", "whats happening on slack", "what is happening on slack",
            "what happened on slack", "slack overview", "slack summary", "workspace overview",
            "slack activity", "what's going on across slack", "cross channel summary", "slack status",
            "what is going on across channels", "what's going on across channels"
        ]):
            overview = self.slack_memory.get_workspace_overview()
            return {
                "agent": "Argus",
                "text": overview,
            }

        # Search across Slack workspace messages: e.g. "search slack for Triton", "did anyone mention X on slack?"
        search_slack_match = re.search(r"(?:search slack for|who mentioned|did anyone (?:talk about|mention)|who talked about)\s+(.+?)(?:\s+on slack|\s+in slack|$)", msg_lower)
        if search_slack_match:
            search_term = search_slack_match.group(1).strip()
            matches = self.slack_memory.search_workspace(search_term, limit=5)
            if matches:
                lines = [f"🔍 *Slack Workspace Search for:* `{search_term}`\n"]
                for m in matches:
                    clean_m = re.sub(r"<@[A-Za-z0-9_]+>", "", m["text"]).strip().replace("\n", " ")
                    lines.append(f"• *#{m['channel']}* ({m['user_name']}, {m['time_human']}):\n  _{clean_m[:160]}_")
                return {
                    "agent": "Argus",
                    "text": "\n".join(lines),
                    "results": matches,
                }
            return {
                "agent": "Argus",
                "text": f"🔍 No discussions matching `{search_term}` found across Slack workspace channels.",
            }

        # ==========================================
        # 4. Browser Automation & Live Peep-In
        # ==========================================
        if msg_lower.startswith(("browse ", "browser:", "open browser", "goto ")):
            target = re.sub(r"^(?:browse\s+|browser:\s*|open\s+browser\s+|goto\s+)", "", message, flags=re.IGNORECASE).strip()
            if target.startswith("http://") or target.startswith("https://"):
                run_res = self.browser.execute_run(
                    steps=[
                        f"goto {target}",
                        "wait 1500",
                        "screenshot",
                    ],
                    headed=True,
                )
            else:
                step_lines = [s.strip() for s in target.split("\n") if s.strip()]
                run_res = self.browser.execute_run(steps=step_lines, headed=True)

            status_emoji = "✅" if run_res.success else "❌"
            peep_link = f"\n👀 *Live View (Peep In):* <{config.BROWSER_VNC_URL}|Open Browser Window>" if config.BROWSER_VNC_URL else ""
            shot_info = f"\n📸 *Screenshot:* `{run_res.screenshot_path}`" if run_res.screenshot_path else ""
            login_info = f"\n🔑 *Auth Status:* {'Logged In' if run_res.is_logged_in else 'Not Logged In'}" if run_res.is_logged_in is not None else ""

            return {
                "agent": "ArgusBrowser",
                "text": (
                    f"{status_emoji} *Browser Run {'Succeeded' if run_res.success else 'Failed'}*\n"
                    f"• *URL:* {run_res.last_url or 'None'}\n"
                    f"• *Steps Executed:* {run_res.steps_executed}"
                    f"{login_info}{peep_link}{shot_info}\n\n"
                    f"```{chr(10).join(run_res.step_logs)}```"
                ),
            }

        # ==========================================
        # 5. Specialist Domain Routing
        # ==========================================
        # AI Radar / Research
        if any(w in msg_lower for w in ["paper", "arxiv", "radar", "model launch", "weights", "trending repo", "vllm", "sglang", "ai-radar", "ai radar"]) or channel_name == config.SLACK_CHANNEL_AI_RADAR.lower():
            self.report_status(ctx, "Scanning arXiv & AI Radar feeds...")
            return self.radar_agent.execute(message, ctx)

        # Career Outreach / Apollo
        if any(w in msg_lower for w in ["job", "outreach", "apollo", "cold email", "application", "tracker", "excel", "recruiter", "career-outreach"]) or channel_name == config.SLACK_CHANNEL_CAREER.lower():
            self.report_status(ctx, "Querying Career Outreach tracker & Apollo pipeline...")
            return self.career_agent.execute(message, ctx)

        # Academic Co-Pilot / Columbia CourseWorks
        if any(w in msg_lower for w in ["homework", "exam", "course", "syllabus", "deadline", "class", "lecture", "school", "courseworks", "coursework", "cw", "canvas", "slide", "rubric", "assignment", "academic-copilot"]) or channel_name == config.SLACK_CHANNEL_ACADEMIC.lower():
            return self.academic_agent.execute(message, ctx)

        # Calendar & Gmail
        if any(w in msg_lower for w in ["calendar", "meeting", "schedule", "agenda", "email", "inbox", "gmail", "conflict", "unread", "mark read", "mark as read", "mark processed", "calendar-inbox"]) or channel_name == config.SLACK_CHANNEL_CALENDAR.lower():
            return self.comms_agent.execute(message, ctx)

        # Project Mentor / Systems
        if any(w in msg_lower for w in ["project", "build", "portfolio", "triton", "kernel", "cuda", "systems engineer"]):
            self.report_status(ctx, "Analyzing systems architecture with Project Mentor...")
            return self.project_agent.execute(message, ctx)

        # LinkedIn Content
        if any(w in msg_lower for w in ["linkedin", "post", "thought leadership", "content", "brand", "linkedin-content"]) or channel_name == config.SLACK_CHANNEL_LINKEDIN.lower():
            self.report_status(ctx, "Drafting technical LinkedIn content...")
            return self.linkedin_agent.execute(message, ctx)

        # ==========================================
        # 5. Intelligent Chief of Staff Response
        # ==========================================
        self.report_status(ctx, "Synthesizing Chief of Staff response...")
        response_text = self.generate_response(message, ctx)
        return {
            "agent": "Argus",
            "text": response_text,
        }

    def fallback_response(self, user_prompt: str, context: Optional[Dict[str, Any]] = None) -> str:
        """Deterministic response if LLM API is unavailable."""
        return (
            "👁️ *Argus Control Center at your service.*\n\n"
            "I am your all-seeing Chief of Staff, orchestrating your specialist swarm 24/7. "
            "You can talk to me directly here, or visit our dedicated channels:\n"
            f"• `#{config.SLACK_CHANNEL_AI_RADAR}` – AI Knowledge Radar & arXiv digests\n"
            f"• `#{config.SLACK_CHANNEL_CAREER}` – Job applications, Apollo leads, & Excel outreach tracker\n"
            f"• `#{config.SLACK_CHANNEL_ACADEMIC}` – Schoolwork grounding, homework tutor, & deadline alerts\n"
            f"• `#{config.SLACK_CHANNEL_CALENDAR}` – Daily agenda & priority inbox triage\n"
            f"• `#{config.SLACK_CHANNEL_LINKEDIN}` – High-signal technical LinkedIn post ideas\n\n"
            "Commands you can try:\n"
            "• `todo` – View unified CourseWorks & Gmail tasks\n"
            "• `todo done <id>` – Complete a task (auto-marks email as read)\n"
            "• `mark processed read` – Auto-mark newsletters and notifications as read\n"
            "• `rule: <instruction>` – Teach Argus a new operational rule\n"
            "• `show rules` – View active swarm rules\n"
            "• `check logs` – Inspect today's operational activity log\n"
            "• `what do you remember about me?` – Inspect your personalized memory\n\n"
            "How can Argus assist you right now?"
        )

    def execute(self, user_prompt: str, context: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        return self.route_by_intent(user_prompt, context)

    def generate_full_morning_briefing(self) -> Dict[str, Any]:
        """Synthesizes a combined morning briefing from all relevant agents."""
        radar_text = self.radar_agent.generate_morning_briefing()
        agenda_data = self.comms_agent.get_todays_agenda()
        deadlines = self.academic_agent.get_upcoming_deadlines()
        pipeline_stats = self.career_agent.get_pipeline_summary()["stats"]
        todos_snippet = self.todo_manager.format_briefing_snippet(max_items=5)

        return {
            "radar": radar_text,
            "agenda": agenda_data,
            "deadlines": deadlines,
            "pipeline": pipeline_stats,
            "todos": todos_snippet,
        }
