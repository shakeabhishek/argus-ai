import logging
from typing import Any, Dict, List, Optional
from src.agents.base import BaseAgent
from src.services.google_workspace import GoogleWorkspaceClient

logger = logging.getLogger(__name__)


class CommsCalendarAgent(BaseAgent):
    """Monitors Google Calendar and Gmail for meeting conflicts and priority communication."""

    SYSTEM_PROMPT = """You are the Executive Calendar & Communications Specialist for an AI Systems Engineer.
Your objectives:
1. Daily morning schedule triage: summarize today's calendar events, alert on tight turnarounds (<15 min) or overlapping conflicts.
2. Email triage: filter out marketing/newsletters; prioritize emails from professors, recruiters, and technical collaborators.
3. Automated drafting: generate concise, high-converting replies for priority messages."""

    def __init__(self, workspace_client: Optional[GoogleWorkspaceClient] = None):
        super().__init__(
            name="CommsCalendarAgent",
            role="Executive Calendar & Communications Specialist",
            system_prompt=self.SYSTEM_PROMPT,
        )
        self.workspace = workspace_client or GoogleWorkspaceClient()

    def get_todays_agenda(self) -> List[Dict[str, Any]]:
        """Retrieves raw calendar events for today."""
        return self.workspace.get_todays_calendar_events()

    def format_schedule_briefing(self) -> str:
        """Formats today's agenda cleanly (chronologically sorted, 12h time, no emoji clutter)."""
        from src.gateway.ui_cards import SlackCardBuilder
        events = self.workspace.get_todays_calendar_events()
        analysis = self.workspace.analyze_calendar_schedule(events)

        enriched = []
        for ev in events:
            sort_ts, time_lbl = SlackCardBuilder.format_event_time(ev)
            title, ctx_short, _ = SlackCardBuilder.clean_event_title(ev.get("title") or ev.get("summary") or "Event")
            loc_lbl, video_url = SlackCardBuilder.clean_location(ev)
            enriched.append((sort_ts, time_lbl, title, ctx_short, loc_lbl, video_url))
        enriched.sort(key=lambda x: x[0])

        lines = ["*Today's Schedule*"]
        for _, time_lbl, title, ctx_short, loc_lbl, video_url in enriched:
            meta = loc_lbl if loc_lbl != "—" else ctx_short
            link = f" · <{video_url}|Join>" if video_url else ""
            lines.append(f"• `{time_lbl}`  {title} ({meta}){link}")

        if analysis["conflicts"]:
            lines.append("\n*Schedule Overlaps*")
            for c in analysis["conflicts"]:
                ta, _, dla = SlackCardBuilder.clean_event_title(c["event_a"])
                tb, _, dlb = SlackCardBuilder.clean_event_title(c["event_b"])
                if dla and dlb:
                    continue
                lines.append(f"• {ta} / {tb} ({c['overlap_minutes']:.0f}m overlap)")

        return "\n".join(lines)

    @staticmethod
    def _resolve_requested_date(user_prompt: str):
        """Resolves natural-language day references ('today', 'tomorrow', 'yesterday', weekday, 'Dec 5') to a local date."""
        import re
        from datetime import datetime, timedelta, date as date_cls
        from zoneinfo import ZoneInfo

        tz = ZoneInfo("America/New_York")
        today = datetime.now(tz).date()
        t = (user_prompt or "").lower()

        if "tomorrow" in t or "tmrw" in t or "tmr" in t:
            return today + timedelta(days=1)
        if "yesterday" in t:
            return today - timedelta(days=1)
        if "today" in t or "tonight" in t:
            return today

        # Explicit month + day (e.g. "Dec 5", "December 5")
        months = {
            "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
            "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7,
            "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9,
            "oct": 10, "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
        }
        m_md = re.search(r"\b(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep(?:t|tember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\s+(\d{1,2})\b", t)
        if m_md:
            mon = months[m_md.group(1)]
            day = int(m_md.group(2))
            try:
                cand = date_cls(today.year, mon, day)
                if cand < today - timedelta(days=30):
                    cand = date_cls(today.year + 1, mon, day)
                return cand
            except Exception:
                pass

        # Weekday names (e.g. "friday", "next monday", "on thursday")
        weekdays = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
        for idx, wd in enumerate(weekdays):
            if re.search(rf"\b{wd}\b", t):
                delta = (idx - today.weekday()) % 7
                if delta == 0 and "next" in t:
                    delta = 7
                return today + timedelta(days=delta)

        return today

    def get_agenda_response(
        self,
        target_date: Any = None,
        days: int = 1,
        include_visual_png: bool = False,
    ) -> Dict[str, Any]:
        """Returns an interactive Day/Multi-Day Timeline (`plan` + `layout` KPI strip) and optional visual PNG."""
        from src.gateway.ui_cards import SlackCardBuilder
        from datetime import datetime
        from zoneinfo import ZoneInfo

        tz = ZoneInfo("America/New_York")
        if isinstance(target_date, str):
            try:
                d = datetime.strptime(target_date[:10], "%Y-%m-%d").date()
            except Exception:
                d = datetime.now(tz).date()
        else:
            d = target_date or datetime.now(tz).date()

        span_days = max(1, min(int(days or 1), 14))
        events = (
            self.workspace.get_calendar_events_for_date(d, days=span_days)
            if hasattr(self.workspace, "get_calendar_events_for_date")
            else self.workspace.get_todays_calendar_events()
        )
        analysis = self.workspace.analyze_calendar_schedule(events) if span_days == 1 else {"conflicts": [], "tight_turnarounds": []}
        payload = SlackCardBuilder.build_agenda_payload(events, conflicts_data=analysis, target_date=d, days=span_days)
        file_paths = []
        if include_visual_png and span_days == 1:
            try:
                from src.gateway.visual_widgets import render_agenda_timeline_png
                png_path = render_agenda_timeline_png(events, title=d.strftime("%A, %b %d"))
                if png_path:
                    file_paths.append(str(png_path))
            except Exception as e:
                logger.debug(f"Visual timeline PNG render skipped: {e}")
        return {
            "agent": self.name,
            "text": payload["text"],
            "blocks": payload.get("blocks"),
            "attachments": payload.get("attachments"),
            "file_paths": file_paths or None,
            "events": events,
            "target_date": str(d),
            "days": span_days,
        }

    def format_inbox_briefing(self) -> str:
        """Categorizes Gmail unread messages and displays priority threads."""
        triage = self.workspace.triage_inbox()
        priority = triage["priority"]
        actionable = triage["actionable"]

        lines = [
            "📬 *Gmail Priority Inbox Triage:*\n",
            f"• *Unread Messages:* {triage['total_unread']} ({triage['muted_count']} newsletters muted)\n",
        ]

        if priority:
            lines.append("🔥 *HIGH-PRIORITY COMMUNICATIONS:*")
            for m in priority:
                lines.append(
                    f"• {m['urgency_badge']} | *{m['from']}*\n"
                    f"  *Subject:* {m['subject']}\n"
                    f"  _\"{m['snippet'][:140]}...\"_\n"
                    f"  💡 *Suggested Reply:*\n"
                    f"  > _{m.get('suggested_reply', '').replace(chr(10), chr(10) + '  > ')}_\n"
                )

        if actionable:
            lines.append("📋 *OTHER ACTIONABLE EMAILS:*")
            for m in actionable:
                lines.append(f"• *{m['from']}*: {m['subject']}")

        if not priority and not actionable:
            lines.append("🎉 *Zero urgent unread emails. Inbox zero maintained!*")

        return "\n".join(lines)

    def format_full_briefing(self) -> str:
        """Combines Calendar agenda and Gmail triage into an executive daily briefing."""
        sched = self.format_schedule_briefing()
        inbox = self.format_inbox_briefing()
        return f"{sched}\n\n{'=' * 40}\n\n{inbox}"

    def draft_reply_to_email(self, email_id: str, custom_note: str = "") -> Dict[str, Any]:
        """Creates an email draft in Gmail or prepares it for user approval."""
        emails = self.workspace.get_unread_emails()
        target_email = next((e for e in emails if e["id"] == email_id), None)

        if not target_email:
            target_email = {"id": email_id, "subject": "Re: Inquiry", "from": "Collaborator"}

        reply_body = (
            f"Hi,\n\n"
            f"Thank you for reaching out regarding {target_email.get('subject', 'this topic')}. "
            f"{custom_note or 'I have reviewed your note and would be glad to coordinate next steps.'}\n\n"
            f"Best regards,\nAbhishek"
        )

        draft_result = self.workspace.create_email_reply_draft(email_id, reply_body)
        return {
            "agent": self.name,
            "email_id": email_id,
            "draft": reply_body,
            "status": draft_result.get("status"),
            "text": f"✅ Draft reply prepared for message `{email_id}`:\n\n{reply_body}",
        }

    def mark_email_as_read(self, email_id: str) -> Dict[str, Any]:
        """Marks a specific email as read in Gmail."""
        success = self.workspace.mark_email_as_read(email_id)
        if success:
            return {
                "agent": self.name,
                "status": "success",
                "email_id": email_id,
                "text": f"✅ Email `{email_id}` has been marked as read in Gmail.",
            }
        return {
            "agent": self.name,
            "status": "failed",
            "email_id": email_id,
            "text": f"⚠️ Could not mark email `{email_id}` as read.",
        }

    def mark_processed_emails_as_read(self) -> Dict[str, Any]:
        """Triages inbox and marks processed newsletters and notification emails as read."""
        triage = self.workspace.triage_inbox(auto_mark_muted=True)
        muted_count = triage.get("muted_count", 0)
        return {
            "agent": self.name,
            "status": "success",
            "marked_count": muted_count,
            "text": f"✅ Processed and marked {muted_count} newsletters / automated emails as read in Gmail.",
        }

    @staticmethod
    def is_calendar_capability_inquiry(text: str) -> bool:
        """Detects if user is asking whether Argus has the ability to schedule or add calendar entries."""
        if not text:
            return False
        import re
        t = text.lower().strip()
        capability_patterns = [
            r"\bcan\s+you\s+(?:add|schedule|create|put|insert|manage)\s+(?:.*?calendar|events?|entries|meetings?|appointments?)\b",
            r"\bare\s+you\s+able\s+to\s+(?:add|schedule|create|put|insert|manage)\s+(?:.*?calendar|events?|entries|meetings?|appointments?)\b",
            r"\bhow\s+(?:do|can)\s+(?:i|we)\s+(?:add|schedule|create|put)\s+(?:.*?to\s+calendar|an?\s+)?(?:calendar\s+entry|event|meeting|to\s+calendar)?\b",
            r"\bhow\s+(?:do|can)\s+(?:i|we)\s+add\s+(?:to\s+)?calendar\b",
            r"\bdo\s+you\s+(?:support|have)\s+(?:calendar\s+scheduling|scheduling|adding\s+to\s+calendar)\b",
            r"\bcan\s+(?:i|we)\s+ask\s+you\s+to\s+add\s+(?:calendar|events?|entries)\b",
            r"can\s+you\s+add\s+entries\s+to\s+calendar",
            r"can\s+you\s+add\s+calendar\s+entries",
        ]
        return any(re.search(pat, t) for pat in capability_patterns)

    @staticmethod
    def is_calendar_schedule_request(text: str) -> bool:
        """Detects if user is commanding Argus to schedule or add an event to calendar in natural language."""
        if not text:
            return False
        import re
        t = text.lower().strip()
        if CommsCalendarAgent.is_calendar_capability_inquiry(t):
            return False

        if any(kw in t for kw in ["sync courseworks", "sync academic", "sync canvas", "sync deadlines to calendar", "crawl courseworks"]):
            return False

        patterns = [
            r"\b(?:schedule|book|add|put)\s+.*?\s+(?:today|tomorrow|tonight|next\s+\w+|on\s+(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday|mon|tue|wed|thu|fri|sat|sun|\w+)|\bat\s+\d+|from\s+\d+)\b",
            r"\badd\s+(?:.*?to\s+(?:my\s+)?calendar|to\s+(?:my\s+)?calendar\b.*)",
            r"\bput\s+.*?\s+on\s+(?:my\s+)?calendar\b",
            r"\bcreate\s+(?:a\s+)?(?:calendar\s+)?(?:event|meeting|entry)\s+(?:for|called|named|at|on)?\b",
            r"\b(?:set|make)\s+(?:an?\s+)?(?:meeting|calendar\s+entry|event|appointment)\b",
        ]
        return any(re.search(pat, t) for pat in patterns)

    def _fallback_calendar_parse(self, text: str, now_local: Any) -> Dict[str, Any]:
        """Deterministic regex-based parsing fallback when LLM is unavailable."""
        import re
        from datetime import timedelta
        clean = text
        clean = re.sub(r"^(?:please\s+)?(?:schedule|add\s+to\s+calendar|add|put|create\s+(?:a\s+)?calendar\s+event\s+for)\s+", "", clean, flags=re.IGNORECASE)
        clean = re.sub(r"\s+on\s+my\s+calendar.*$", "", clean, flags=re.IGNORECASE)
        clean = re.sub(r"\s+to\s+my\s+calendar.*$", "", clean, flags=re.IGNORECASE)

        target_date = now_local.date()
        t_lower = text.lower()
        if "tomorrow" in t_lower:
            target_date = target_date + timedelta(days=1)
        elif "today" in t_lower or "tonight" in t_lower:
            target_date = target_date
        else:
            weekdays = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
            for idx, w in enumerate(weekdays):
                if re.search(rf"\b{w}\b", t_lower):
                    current_idx = now_local.weekday()
                    days_ahead = (idx - current_idx) % 7
                    if days_ahead == 0 and ("next" in t_lower or now_local.hour >= 18):
                        days_ahead = 7
                    target_date = target_date + timedelta(days=days_ahead if days_ahead > 0 else 7)
                    break

        time_m = re.search(r"\b(?:at\s+)?(\d{1,2})(?::(\d{2}))?\s*(am|pm)?\b", t_lower)
        start_hour = 15
        start_min = 0
        if time_m:
            h = int(time_m.group(1))
            m = int(time_m.group(2) or 0)
            ampm = time_m.group(3)
            if ampm == "pm" and h < 12:
                h += 12
            elif ampm == "am" and h == 12:
                h = 0
            start_hour = h
            start_min = m

        start_dt = now_local.replace(year=target_date.year, month=target_date.month, day=target_date.day, hour=start_hour, minute=start_min, second=0, microsecond=0)
        end_dt = start_dt + timedelta(hours=1)

        title = re.sub(r"\b(?:today|tomorrow|tonight|next\s+\w+|on\s+\w+|at\s+\d+(?::\d+)?\s*(?:am|pm)?)\b", "", clean, flags=re.IGNORECASE)
        title = re.sub(r"\s+", " ", title).strip(" :,-") or "New Meeting"

        return {
            "summary": title.title(),
            "start_iso": start_dt.isoformat(),
            "end_iso": end_dt.isoformat(),
            "location": "",
            "description": f"Scheduled by Argus from: \"{text}\"",
        }

    @staticmethod
    def _localize_wall_clock(value: str, tz) -> str:
        """Interpret a model-produced time as New York wall-clock time and attach the offset
        that is correct for THAT date (EST -05:00 / EDT -04:00), ignoring any offset the
        model guessed. Fixes events landing an hour off across DST."""
        from datetime import datetime
        dt = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
        return dt.replace(tzinfo=None).replace(tzinfo=tz).isoformat()

    def parse_natural_language_event(self, text: str, context: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Parses natural language scheduling request into structured event data using Gemini with fallback."""
        import json
        import re
        from datetime import datetime
        from zoneinfo import ZoneInfo

        tz = ZoneInfo("America/New_York")
        now_local = datetime.now(tz)
        now_str = now_local.strftime("%A, %Y-%m-%d %I:%M %p %Z")

        if self._client:
            prompt = (
                f"You are an executive assistant parsing a calendar scheduling request.\n"
                f"Current local time: {now_str} (Timezone: America/New_York).\n\n"
                f"User request: \"{text}\"\n\n"
                f"Extract the event details. Return strictly valid JSON with no markdown wrapping:\n"
                f"{{\n"
                f'  "summary": "Short clean title of event",\n'
                f'  "start_iso": "YYYY-MM-DDTHH:MM:SS",\n'
                f'  "end_iso": "YYYY-MM-DDTHH:MM:SS",\n'
                f'  "location": "",\n'
                f'  "description": ""\n'
                f"}}\n"
                f"Rules:\n"
                f"- If duration is unspecified, default to 60 minutes.\n"
                f"- If start time is unspecified, default to 09:00:00.\n"
                f"- ISO strings are LOCAL America/New_York wall-clock time with NO timezone offset.\n"
                f"- 'summary' should be clean without 'schedule' or 'add to calendar' prefix."
            )
            from src.services import openai_client

            def _openai_text(model_name):
                return openai_client.generate(prompt, max_tokens=400, json_mode=True, timeout=20)

            def _gemini_text(model_name):
                resp = self._client.models.generate_content(model=model_name, contents=prompt)
                return resp.text if resp else ""

            attempts = ([("openai", _openai_text)] if openai_client.available() else []) + (
                [(m, _gemini_text) for m in ["gemini-3.8-flash", "gemini-3.6-flash", "gemini-3.5-flash", "gemini-3.5-flash-lite"]]
                if self._client else []
            )
            for model_name, call in attempts:
                try:
                    raw_text = call(model_name)
                    if raw_text:
                        clean_json = raw_text.strip()
                        if clean_json.startswith("```"):
                            clean_json = re.sub(r"^```(?:json)?\n?", "", clean_json)
                            clean_json = re.sub(r"\n?```$", "", clean_json)
                        data = json.loads(clean_json.strip())
                        if "summary" in data and "start_iso" in data:
                            for key in ("start_iso", "end_iso"):
                                if data.get(key):
                                    data[key] = self._localize_wall_clock(data[key], tz)
                            return data
                except Exception as e:
                    logger.debug(f"Gemini calendar parsing with {model_name} failed: {e}")

        return self._fallback_calendar_parse(text, now_local)

    def schedule_natural_language_event(self, user_prompt: str, context: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Extracts event details and schedules it directly on Google Calendar."""
        from src.gateway.ui_cards import SlackCardBuilder
        from datetime import datetime
        from zoneinfo import ZoneInfo

        parsed = self.parse_natural_language_event(user_prompt, context)
        summary = parsed.get("summary", "New Event")
        start_iso = parsed.get("start_iso")
        end_iso = parsed.get("end_iso")
        location = parsed.get("location", "")
        tz = ZoneInfo("America/New_York")
        now_local = datetime.now(tz)
        user_name = (context or {}).get("user_name") or "Abhishek"
        ch_label = f" in #{context.get('channel')}" if (context or {}).get("channel") else ""
        default_desc = f"Scheduled by Argus on {now_local.strftime('%Y-%m-%d %I:%M %p %Z')} for {user_name}{ch_label} via Slack request: \"{user_prompt}\""
        description = parsed.get("description") or default_desc

        created = self.workspace.create_calendar_event(
            summary=summary,
            start_time=start_iso,
            end_time=end_iso,
            description=description,
            location=location,
        )

        tz = ZoneInfo("America/New_York")
        try:
            st = datetime.fromisoformat(start_iso).astimezone(tz)
            et = datetime.fromisoformat(end_iso).astimezone(tz)
            start_formatted = st.strftime("%A, %b %d · %I:%M %p").replace(" 0", " ")
            end_formatted = et.strftime("%I:%M %p %Z").replace(" 0", " ")
        except Exception:
            start_formatted = start_iso
            end_formatted = end_iso

        event_card_data = {
            "summary": summary,
            "start_formatted": start_formatted,
            "end_formatted": end_formatted,
            "location": location,
            "description": description,
            "html_link": created.get("html_link", ""),
            "status": created.get("status", "created"),
            "calendar_name": "Argus",
        }

        if created.get("status") == "failed":
            return {
                "agent": self.name,
                "status": "failed",
                "text": (
                    f"*Not scheduled:* {summary} ({start_formatted})\n"
                    f"{created.get('message', 'Google Calendar error.')}"
                ),
                "event": created,
            }

        blocks = SlackCardBuilder.build_calendar_event_card(event_card_data)
        cal_link_str = f" · <{created['html_link']}|View in Google Calendar>" if created.get("html_link") else ""
        text_summary = (
            f"{'✅ *Scheduled on Google Calendar:*' if created.get('status') != 'exists' else '*Already on Google Calendar:*'}\n"
            f"• *Event:* *{summary}*\n"
            f"• *Time:* {start_formatted} – {end_formatted}\n"
            f"• *Calendar:* Google Calendar (`Argus`){cal_link_str}\n"
            f"• *Reminders:* Configured for `24h` and `3h` before"
        )

        return {
            "agent": self.name,
            "status": created.get("status", "created"),
            "text": text_summary,
            "blocks": blocks,
            "event": created,
        }

    def get_calendar_capability_response(self) -> Dict[str, Any]:
        """Provides capability confirmation and examples for natural language scheduling."""
        from src.gateway.ui_cards import SlackCardBuilder
        blocks = SlackCardBuilder.build_calendar_capability_card()
        text_summary = (
            "📅 *Google Calendar Scheduling with Argus*\n\n"
            "Yes, absolutely! I can add events and meetings directly to your Google Calendar using natural language.\n\n"
            "*Examples:*\n"
            "• `Schedule coffee with Sarah tomorrow at 3pm`\n"
            "• `Add study session for Tech Ethics on Sunday from 2 to 4pm`\n"
            "• `Put meeting with Professor Baldenius on Monday at 2pm on my calendar`\n"
            "• `Schedule dinner at Osteria Morini on Saturday at 7:30pm`\n\n"
            "I'll automatically parse the time, add it to your dedicated *Argus* Google Calendar, and set popup reminders!"
        )
        return {
            "agent": self.name,
            "text": text_summary,
            "blocks": blocks,
        }


    def get_triaged_inbox_with_drafts(self) -> Dict[str, Any]:
        """Runs the workspace triage and uses the LLM to write highly contextual suggested replies for priority emails."""
        triage = self.workspace.triage_inbox()
        
        # Rewrite the hardcoded suggested replies for high priority emails
        for mail in triage.get("priority", []):
            subject = mail.get("subject", "No Subject")
            sender = mail.get("from", "Unknown Sender")
            snippet = mail.get("snippet", "")
            
            prompt = (
                f"You are the Executive Communications Assistant for Abhishek.\n"
                f"Draft a short, highly personalized, and thread-aware response to the following email.\n"
                f"Sender: {sender}\n"
                f"Subject: {subject}\n"
                f"Snippet: {snippet}\n\n"
                f"Rules:\n"
                f"1. Keep it under 60 words.\n"
                f"2. Acknowledge the specific content of the email.\n"
                f"3. Do not mention generic test suites unless the email is specifically about software testing.\n"
                f"4. Output ONLY the email draft text starting with 'Hi' or 'Dear'. Do not include markdown formatting or commentary.\n"
            )
            
            try:
                # Use the agent's LLM to generate the draft
                draft = self.generate_response(prompt)
                mail["suggested_reply"] = draft.strip()
            except Exception as e:
                # Fallback if generation fails
                pass
                
        return triage

    def propose_study_timeblocks(
        self,
        deadlines: Optional[List[Dict[str, Any]]] = None,
        days_ahead: int = 4,
        context: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Scans open 90-minute calendar slots ahead of upcoming assignments/exams and builds interactive Slack booking cards."""
        from src.gateway.ui_cards import SlackCardBuilder
        from src.services.courseworks_client import CourseWorksClient

        self.report_status(context, "Scanning calendar gaps for study blocks...")
        if deadlines is None:
            cw = CourseWorksClient()
            deadlines = [d for d in cw.get_upcoming_deadlines() if 0 < d.get("hours_remaining", 0) <= 24 * 10]

        slots = self.workspace.find_free_study_slots(days_ahead=days_ahead, duration_minutes=90)
        if not slots:
            return {
                "agent": self.name,
                "text": "📅 Your calendar is completely packed over the next few days — no free 90-minute focus slots found.",
            }

        proposals: List[Dict[str, Any]] = []
        targets = deadlines[:len(slots)] if deadlines else [
            {"course": "Deep Work", "item": "Focused Systems & Coursework Prep", "due_human": "This week"}
        ]
        for slot, dl in zip(slots, targets):
            course_short = (dl.get("course") or "Study")[:34]
            item_title = dl.get("item") or "Focused Study"
            proposals.append({
                "summary": f"🎯 Deep Work: {item_title[:48]} ({course_short})",
                "start_iso": slot["start_iso"],
                "end_iso": slot["end_iso"],
                "slot_label": slot["label"],
                "reason": f"Prep ahead of {course_short} — due {dl.get('due_human', 'soon')}",
                "description": f"Protected 90-minute focus block proposed by Argus ahead of: {item_title} (Due: {dl.get('due_human', 'upcoming')}).",
            })

        blocks = SlackCardBuilder.build_study_timeblocks_card(proposals)
        lines = ["🎯 *Proposed Deep-Work & Study Timeblocks:*\n"]
        for p in proposals:
            lines.append(f"• *{p['summary']}* — `{p['slot_label']}`")
        return {
            "agent": self.name,
            "text": "\n".join(lines),
            "blocks": blocks,
            "proposals": proposals,
        }

    def generate_meeting_dossier(
        self,
        event: Dict[str, Any],
        context: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Builds a 1-page Meeting / Coffee-Chat Prep Dossier pulling prior Gmail context with attendees."""
        title = event.get("title") or event.get("summary") or "Upcoming Meeting"
        attendees = event.get("attendees") or []
        time_lbl = event.get("time_human") or event.get("start", "Soon")
        self.report_status(context, f"Building prep dossier for {title[:24]}...")

        # Search Gmail for prior correspondence with attendees or meeting subject keywords
        mail_hits: List[Dict[str, Any]] = []
        search_terms = [a for a in attendees if "@" in str(a) and "calendar.google.com" not in str(a)][:3]
        if not search_terms:
            clean_words = [w for w in title.split() if len(w) > 3 and w.lower() not in {"meeting", "call", "chat", "coffee", "sync", "with"}]
            if clean_words:
                search_terms = [" ".join(clean_words[:3])]

        seen_mids = set()
        for q in search_terms:
            for msg in self.workspace.search_gmail_by_query(q, max_results=4):
                if msg["id"] not in seen_mids:
                    seen_mids.add(msg["id"])
                    mail_hits.append(msg)

        email_ctx = "\n".join(
            f"- [{m['date']}] From: {m['from']} | Subject: {m['subject']} | Snippet: {m['snippet'][:180]}"
            for m in mail_hits[:6]
        ) or "No prior Gmail threads found for these attendees."

        prompt = (
            f"Prepare a crisp 1-page *Meeting / Coffee-Chat Prep Dossier* for Abhishek ahead of:\n"
            f"• Event: {title}\n"
            f"• Time: {time_lbl}\n"
            f"• Attendees: {', '.join(str(a) for a in attendees) or 'Not listed'}\n"
            f"• Description/Location: {event.get('description', '')[:300]} | {event.get('location', '')}\n\n"
            f"Prior Gmail Threads:\n{email_ctx}\n\n"
            f"Structure with:\n"
            f"*1. Relationship & Prior Context* (2–3 bullets summarizing past threads/purpose)\n"
            f"*2. 3 High-Impact Talking Points / Questions*\n"
            f"*3. Desired Outcome & Follow-Up Action*\n"
        )
        dossier_text = self.generate_response(prompt, context=context)
        return {
            "agent": self.name,
            "text": f"📋 *Pre-Meeting Dossier — {title}* (`{time_lbl}`)\n\n{dossier_text}",
            "emails_referenced": len(mail_hits),
            "trace_id": (context or {}).get("_last_trace_id"),
        }

    TOOLS_CATALOG = """
1. view_agenda
   - When: User wants to see their calendar, schedule, agenda, events, or timeline for a specific day or range of days (e.g. today, tomorrow, Friday, Dec 5, this week, next 3 days).
   - Args: {"date": "YYYY-MM-DD (exact start date resolved from Current Local Time)", "days": 1 (integer 1-14, e.g. 7 for a week), "visual_png": false (true if user explicitly asks for a visual/graphic/image timeline)}
2. triage_inbox
   - When: User wants to check unread emails, triage/sweep Gmail, or see priority inbox messages with drafted replies.
   - Args: {}
3. schedule_event
   - When: User wants to CREATE / BOOK / ADD a new event, meeting, dinner, or study session on Google Calendar.
   - Args: {}
4. stage_outbound_email
   - When: User wants to compose, write, draft, or send an email to someone (ALWAYS staged behind a human approval card — never sent automatically).
   - Args: {"to_email": "recipient email if mentioned else ''", "subject": "concise subject if clear else ''"}
5. propose_study_timeblocks
   - When: User wants Argus to find open calendar gaps and propose 90-minute deep-work / study blocks.
   - Args: {"days_ahead": 4}
6. meeting_dossier
   - When: User wants a pre-meeting / coffee-chat prep briefing pulling prior email context for an upcoming meeting.
   - Args: {"event_query": "meeting or attendee name"}
7. mark_emails_read
   - When: User wants to mark newsletters/processed emails or a specific email ID as read.
   - Args: {"email_id": "specific email id if given else null"}
8. calendar_capabilities
   - When: User is asking whether/how Argus can add or manage calendar entries.
   - Args: {}
9. answer_comms_question
   - When: User is asking a specific analytical/conversational question about their calendar or emails (e.g. "am I free Thursday at 3pm?", "who sent me the exam email?", "why is coffee with Sarah on my calendar?", "when is my next meeting with Tim?").
   - Args: {}
"""

    def _stage_outbound_email_for_approval(self, user_prompt: str, args: Dict[str, Any], context: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        import re
        from src.gateway.ui_cards import SlackCardBuilder
        self.report_status(context, "Drafting outbound email for approval...")
        m_to = re.search(r"([a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,})", user_prompt)
        to_email = args.get("to_email") or (m_to.group(1) if m_to else "recipient@example.com")
        draft_prompt = (
            f"Draft a clear, concise professional email based on this instruction from Abhishek:\n"
            f"\"{user_prompt}\"\n\n"
            f"Output EXACTLY two parts:\n"
            f"SUBJECT: <concise subject line>\n"
            f"BODY:\n<email body text starting with greeting, no markdown fences>"
        )
        raw_draft = self.generate_uncited(draft_prompt, context=context)
        subj_m = re.search(r"SUBJECT:\s*(.+)", raw_draft)
        subject = args.get("subject") or (subj_m.group(1).strip() if subj_m else "Follow-up from Abhishek")
        body_text = raw_draft.split("BODY:", 1)[-1].strip() if "BODY:" in raw_draft else raw_draft.strip()
        staged = self.workspace.send_email(
            to=to_email,
            subject=subject,
            body=body_text,
            approved_by_user=False,
        )
        blocks = SlackCardBuilder.build_outbound_email_approval_card(
            action_key=staged["action_key"],
            to_email=to_email,
            subject=subject,
            draft_body=body_text,
        )
        return {
            "agent": self.name,
            "status": "pending_approval",
            "text": f"Outbound email staged for approval — To: {to_email} | Subject: {subject}",
            "blocks": blocks,
        }

    def execute(self, user_prompt: str, context: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """LLM-first tool execution for Calendar & Gmail (no hardcoded keyword shortcuts)."""
        from src.gateway.ui_cards import SlackCardBuilder

        self.report_status(context, "Thinking about calendar & inbox request...")
        plan = self.plan_tool_call(
            user_prompt=user_prompt,
            tools_catalog=self.TOOLS_CATALOG,
            context=context,
            extra_instructions=(
                "- Choose `view_agenda` whenever the user wants to view their schedule/agenda/timeline for ANY date or range (today, tomorrow, Friday, this week, etc.), resolving `date` to exact YYYY-MM-DD.\n"
                "- Choose `answer_comms_question` for specific questions (e.g., checking availability at a specific hour, asking who/why/where about an event or email).\n"
                "- Choose `stage_outbound_email` for ANY request to send, write, or draft an email."
            ),
        )

        if plan:
            tool = plan.get("tool", "")
            args = plan.get("args") or {}

            if tool == "view_agenda":
                req_date = args.get("date")
                days = int(args.get("days") or 1)
                visual_png = bool(args.get("visual_png", False))
                self.report_status(context, f"Building timeline ({req_date or 'today'})...")
                return self.get_agenda_response(target_date=req_date, days=days, include_visual_png=visual_png)

            if tool == "triage_inbox":
                self.report_status(context, "Triaging inbox & drafting replies...")
                triage = self.get_triaged_inbox_with_drafts()
                agenda = self.workspace.get_todays_calendar_events()
                analysis = self.workspace.analyze_calendar_schedule(agenda)
                payload = SlackCardBuilder.build_calendar_morning_payload(agenda, inbox_triage=triage, conflicts_data=analysis)
                return {
                    "agent": self.name,
                    "text": payload["text"],
                    "blocks": payload.get("blocks"),
                    "attachments": payload.get("attachments"),
                    "triage": triage,
                }

            if tool == "schedule_event":
                return self.schedule_natural_language_event(user_prompt, context=context)

            if tool == "stage_outbound_email":
                return self._stage_outbound_email_for_approval(user_prompt, args, context=context)

            if tool == "propose_study_timeblocks":
                return self.propose_study_timeblocks(days_ahead=int(args.get("days_ahead") or 4), context=context)

            if tool == "meeting_dossier":
                q = (args.get("event_query") or user_prompt).lower()
                events = self.workspace.get_todays_calendar_events()
                target_ev = next((ev for ev in events if any(tok in (ev.get("title") or "").lower() for tok in q.split() if len(tok) > 2)), None)
                if not target_ev:
                    target_ev = events[0] if events else {"title": args.get("event_query") or user_prompt, "time_human": "Upcoming"}
                return self.generate_meeting_dossier(target_ev, context=context)

            if tool == "mark_emails_read":
                eid = args.get("email_id")
                if eid:
                    return self.mark_email_as_read(str(eid))
                return self.mark_processed_emails_as_read()

            if tool == "calendar_capabilities":
                return self.get_calendar_capability_response()

            if tool == "answer_comms_question":
                return self.answer_calendar_or_comms_question(user_prompt, context=context)

        # Offline fallback ONLY when Gemini API is unreachable/unconfigured
        if self.is_calendar_capability_inquiry(user_prompt):
            return self.get_calendar_capability_response()
        if self.is_calendar_schedule_request(user_prompt):
            return self.schedule_natural_language_event(user_prompt, context=context)
        if any(w in user_prompt.lower() for w in ["email", "inbox", "gmail", "unread", "triage"]):
            triage = self.workspace.triage_inbox()
            agenda = self.workspace.get_todays_calendar_events()
            payload = SlackCardBuilder.build_calendar_morning_payload(agenda, inbox_triage=triage)
            return {"agent": self.name, "text": payload["text"], "blocks": payload.get("blocks"), "attachments": payload.get("attachments"), "triage": triage}
        return self.get_agenda_response(target_date=self._resolve_requested_date(user_prompt))

    def answer_calendar_or_comms_question(self, user_prompt: str, context: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Answers natural language questions about calendar events, meetings, or emails using grounded context and Gemini."""
        from datetime import datetime
        from zoneinfo import ZoneInfo

        tz = ZoneInfo("America/New_York")
        now_local = datetime.now(tz)
        now_str = now_local.strftime("%A, %Y-%m-%d %I:%M %p %Z")

        self.report_status(context, "Fetching upcoming Google Calendar schedule...")
        events = self.workspace.get_upcoming_calendar_events(days_ahead=7) if hasattr(self.workspace, "get_upcoming_calendar_events") else self.workspace.get_todays_calendar_events()

        agenda_lines = []
        for ev in events:
            time_lbl = ev.get("time_human") or f"{ev.get('start', '')} - {ev.get('end', '')}"
            desc_snip = f" | Description: {ev.get('description')}" if ev.get("description") else ""
            loc_snip = f" | Location: {ev.get('location')}" if ev.get("location") and ev.get("location") != "No location" else ""
            cal_snip = f" | Calendar: {ev.get('calendar_id', 'Argus')}"
            agenda_lines.append(f"• Event: {ev.get('title') or ev.get('summary')} | Time: {time_lbl}{loc_snip}{cal_snip}{desc_snip}")

        self.report_status(context, "Scanning unread Gmail priority inbox...")
        triage = self.workspace.triage_inbox()
        email_lines = []
        for m in triage.get("priority", [])[:5]:
            reply_snip = f" | Suggested Reply: {m.get('suggested_reply', '')[:100]}" if m.get("suggested_reply") else ""
            email_lines.append(f"• [HIGH PRIORITY] From: {m.get('from')} | Subject: {m.get('subject')} | Snippet: {m.get('snippet', '')[:120]}{reply_snip}")
        for m in triage.get("actionable", [])[:5]:
            email_lines.append(f"• [ACTIONABLE] From: {m.get('from')} | Subject: {m.get('subject')} | Snippet: {m.get('snippet', '')[:120]}")
        if triage.get("muted_count", 0) > 0:
            email_lines.append(f"• [{triage['muted_count']} newsletters/promotional emails muted]")

        thread_ctx = ""
        if context:
            thread_ctx = (context.get("thread_context") or context.get("thread_history") or "").strip()

        grounded_context = (
            f"[CURRENT TIME & TIMEZONE]\n{now_str}\n\n"
            f"[RECENT CONVERSATION THREAD CONTEXT]\n" + (thread_ctx if thread_ctx else "No prior thread messages.") + "\n\n"
            f"[CALENDAR EVENTS IN USER'S GOOGLE CALENDAR (NEXT 7 DAYS)]\n" + ("\n".join(agenda_lines) if agenda_lines else "No upcoming events scheduled on Google Calendar.") + "\n\n"
            f"[RECENT COMMUNICATIONS IN GMAIL]\n" + ("\n".join(email_lines) if email_lines else "No unread communications.") + "\n"
        )

        prompt = (
            f"You are the Executive Calendar & Communications Specialist for Abhishek.\n\n"
            f"{grounded_context}\n"
            f"User Question: {user_prompt}\n\n"
            f"Guidelines:\n"
            f"1. Provide a clear, accurate, direct answer strictly grounded in the calendar events, thread context, and emails above.\n"
            f"2. ONLY mention events that actually appear in [CALENDAR EVENTS IN USER'S GOOGLE CALENDAR (NEXT 7 DAYS)]. Never invent or include events that are not listed there.\n"
            f"3. If the user asks about an event that is NOT in the calendar list, explicitly state that it is not on their calendar.\n"
            f"4. If the user asks why an event was scheduled or where it came from, check its description and origin in the events list or thread context and explain accurately.\n"
            f"5. Be concise, transparent, and conversational. State times in local Eastern Time (EDT/EST)."
        )

        if self._client:
            answer = self.generate_response(prompt, context=context)
            return {
                "agent": self.name,
                "text": answer,
                "events": events,
            }

        # Deterministic grounded fallback
        p_terms = [w for w in (user_prompt + " " + thread_ctx).lower().split() if len(w) > 3]
        matched_events = [ev for ev in events if any(w in (ev.get("title") or ev.get("summary") or "").lower() for w in p_terms)]
        if matched_events:
            ev = matched_events[0]
            title = ev.get("title") or ev.get("summary")
            time_lbl = ev.get("time_human") or f"{ev.get('start')} – {ev.get('end')}"
            desc = ev.get("description") or "Scheduled via Argus natural language request"
            return {
                "agent": self.name,
                "text": (
                    f"📅 *Event Details:* *{title}*\n"
                    f"• *Time:* {time_lbl}\n"
                    f"• *Calendar:* Google Calendar (`Argus`)\n"
                    f"• *Origin / Source:* {desc}\n\n"
                    f"💡 If you would like me to remove or reschedule this event, just let me know!"
                ),
                "event": ev,
            }

        if any(w in (user_prompt + " " + thread_ctx).lower() for w in ["email", "inbox", "mail", "sweep", "unread", "reply", "respond"]):
            return {
                "agent": self.name,
                "text": self.format_inbox_briefing(),
                "triage": triage,
            }

        return {
            "agent": self.name,
            "text": (
                f"I checked your Google Calendar and recent communications.\n"
                f"There are no matching events found on your Google Calendar.\n"
                f"Let me know if you would like to schedule a meeting or review your upcoming agenda!"
            ),
            "events": events,
        }

    def fallback_response(self, user_prompt: str, context: Optional[Dict[str, Any]] = None) -> str:
        return self.format_full_briefing()

