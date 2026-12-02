from typing import Any, Dict, List, Optional


class SlackCardBuilder:
    """Builds interactive Slack Block Kit message payloads."""

    @staticmethod
    def build_outreach_approval_card(
        outreach_id: int,
        name: str,
        company: str,
        role: str,
        email: str,
        draft_message: str,
        linkedin_url: str = "",
    ) -> List[Dict[str, Any]]:
        blocks = [
            {
                "type": "header",
                "text": {
                    "type": "plain_text",
                    "text": "Outreach Approval Required",
                    "emoji": False,
                },
            },
            {
                "type": "section",
                "fields": [
                    {"type": "mrkdwn", "text": f"*Target:*\n{name}"},
                    {"type": "mrkdwn", "text": f"*Role & Company:*\n{role} @ {company}"},
                    {"type": "mrkdwn", "text": f"*Email:*\n{email or 'N/A'}"},
                    {"type": "mrkdwn", "text": f"*LinkedIn:*\n<{linkedin_url}|View Profile>" if linkedin_url else "*LinkedIn:*\nN/A"},
                ],
            },
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": f"*Draft Message:*\n```{draft_message}```",
                },
            },
            {
                "type": "actions",
                "block_id": f"outreach_actions_{outreach_id}",
                "elements": [
                    {
                        "type": "button",
                        "text": {"type": "plain_text", "text": "Approve & Send", "emoji": False},
                        "style": "primary",
                        "value": str(outreach_id),
                        "action_id": "approve_outreach_action",
                    },
                    {
                        "type": "button",
                        "text": {"type": "plain_text", "text": "Edit Draft", "emoji": False},
                        "value": str(outreach_id),
                        "action_id": "edit_outreach_action",
                    },
                    {
                        "type": "button",
                        "text": {"type": "plain_text", "text": "Skip", "emoji": False},
                        "style": "danger",
                        "value": str(outreach_id),
                        "action_id": "skip_outreach_action",
                    },
                ],
            },
            {"type": "divider"},
        ]
        return blocks

    @staticmethod
    def build_morning_briefing_card(briefing: Dict[str, Any]) -> List[Dict[str, Any]]:
        agenda_items = briefing.get("agenda", [])
        deadlines = briefing.get("deadlines", [])
        radar_text = briefing.get("radar", "No updates")
        todos_text = briefing.get("todos", "")

        agenda_text = "\n".join([f"• *{a.get('time_human', a.get('time', ''))}*: {a.get('title')}" for a in agenda_items]) or "No scheduled events."
        deadline_text = "\n".join([f"• *{d.get('course')}*: {d.get('item')} (Due: {d.get('due_human', d.get('due', ''))})" for d in deadlines]) or "No upcoming deadlines."

        blocks = [
            {
                "type": "header",
                "text": {"type": "plain_text", "text": "Daily Morning Briefing", "emoji": False},
            },
        ]

        if todos_text:
            blocks.append({
                "type": "section",
                "text": {"type": "mrkdwn", "text": f"*Top Priority Action Items (CourseWorks & Gmail):*\n{todos_text}"},
            })
            blocks.append({"type": "divider"})

        blocks.extend([
            {
                "type": "section",
                "text": {"type": "mrkdwn", "text": f"*Today's Agenda:*\n{agenda_text}"},
            },
            {
                "type": "section",
                "text": {"type": "mrkdwn", "text": f"*Academic Deadlines:*\n{deadline_text}"},
            },
            {"type": "divider"},
            {
                "type": "section",
                "text": {"type": "mrkdwn", "text": f"*AI Knowledge Radar:*\n{radar_text}"},
            },
        ])
        return blocks

    @staticmethod
    def build_ai_radar_card(radar_text: str, is_catchup: bool = False) -> List[Dict[str, Any]]:
        """Dedicated high-signal card for #ai-radar: arXiv breakthroughs and framework releases."""
        blocks = [
            {
                "type": "header",
                "text": {"type": "plain_text", "text": "📡 AI Knowledge Radar Briefing", "emoji": False},
            },
        ]
        if is_catchup:
            blocks.append({
                "type": "context",
                "elements": [{"type": "mrkdwn", "text": "⚡️ _Caught up automatically after host laptop wake._"}],
            })
        blocks.append({
            "type": "section",
            "text": {"type": "mrkdwn", "text": radar_text or "No new breakthroughs detected today."},
        })
        return blocks

    @staticmethod
    def build_calendar_morning_card(
        agenda_items: List[Dict[str, Any]],
        inbox_triage: Optional[Dict[str, Any]] = None,
        conflicts_data: Optional[Dict[str, Any]] = None,
        is_catchup: bool = False,
    ) -> List[Dict[str, Any]]:
        """Dedicated card for #calendar-inbox: today's Google Calendar agenda and Priority Inbox Sweep."""
        blocks = [
            {
                "type": "header",
                "text": {"type": "plain_text", "text": "Executive Agenda & Priority Inbox Sweep", "emoji": False},
            },
        ]
        if is_catchup:
            blocks.append({
                "type": "context",
                "elements": [{"type": "mrkdwn", "text": "_Caught up automatically after host laptop wake._"}],
            })

        # 1. Calendar Agenda Section
        from datetime import datetime
        agenda_lines = []
        for a in agenda_items:
            time_lbl = a.get("time_human") or a.get("time")
            if not time_lbl:
                start_raw = a.get("start", "")
                end_raw = a.get("end", "")
                try:
                    st = datetime.fromisoformat(start_raw)
                    et = datetime.fromisoformat(end_raw)
                    time_lbl = f"{st.strftime('%I:%M %p').lstrip('0')} – {et.strftime('%I:%M %p').lstrip('0')}"
                except Exception:
                    if len(start_raw) >= 16 and len(end_raw) >= 16:
                        time_lbl = f"{start_raw[11:16]} – {end_raw[11:16]}"
                    else:
                        time_lbl = "Scheduled"
            raw_loc = a.get("location")
            loc = f" ({raw_loc})" if raw_loc and raw_loc != "No location" else ""
            meet = f" · <{a['meet_link']}|Join Meet>" if a.get("meet_link") else ""
            agenda_lines.append(f"• `{time_lbl}`  {a.get('title')}{loc}{meet}")

        agenda_text = "\n".join(agenda_lines) if agenda_lines else "No scheduled events today."

        # Add calendar header with date
        current_date_str = datetime.now().strftime("%A, %b %d")
        agenda_text = f"*Calendar Agenda — {current_date_str}*\n" + agenda_text

        # Conflicts / Tight Turnaround Warnings
        if conflicts_data:
            if conflicts_data.get("conflicts"):
                conflict_lines = [
                    f"*Overlap:* {c['event_a']} overlaps with {c['event_b']} by {c['overlap_minutes']:.0f}m!"
                    for c in conflicts_data["conflicts"]
                ]
                agenda_text += "\n\n*Schedule Conflicts:*\n" + "\n".join(conflict_lines)
            if conflicts_data.get("tight_turnarounds"):
                tight_lines = [
                    f"*Tight Buffer:* {t['from_event']} ➔ {t['to_event']} ({t['buffer_minutes']:.0f}m buffer)"
                    for t in conflicts_data["tight_turnarounds"]
                ]
                agenda_text += "\n\n*Tight Turnarounds (< 10 min):*\n" + "\n".join(tight_lines)

        blocks.append({
            "type": "section",
            "text": {"type": "mrkdwn", "text": agenda_text},
        })

        # 2. Inbox Sweep Section
        if inbox_triage:
            blocks.append({"type": "divider"})
            priority = inbox_triage.get("priority", [])
            actionable = inbox_triage.get("actionable", [])
            muted_count = inbox_triage.get("muted_count", 0)
            total_unread = inbox_triage.get("total_unread", 0)

            inbox_sections = []

            if priority:
                from src.services.pending_actions import pending_actions
                blocks.append({
                    "type": "section",
                    "text": {"type": "mrkdwn", "text": "*High-Priority Emails (Interactive Triage)*"},
                })
                for m in priority[:3]:
                    sender = m.get("from", "Unknown")
                    subj = m.get("subject", "No Subject")
                    date_lbl = m.get("date", "")
                    date_str = f" (`{date_lbl}`)" if date_lbl else ""
                    snip = m.get("snippet", "")[:120].strip()
                    reply = m.get("suggested_reply", "").strip()
                    entry = f"• {m.get('urgency_badge', '[PRIORITY]')} | *{sender}*{date_str}\n  Subject: {subj}"
                    if snip:
                        entry += f"\n  _\"{snip}...\"_"
                    if reply:
                        entry += f"\n  *Suggested Draft:* _{reply[:220]}_"
                    blocks.append({
                        "type": "section",
                        "text": {"type": "mrkdwn", "text": entry},
                    })

                    act_key = pending_actions.put(
                        "gmail_triage",
                        {
                            "message_id": m.get("id", ""),
                            "thread_id": m.get("thread_id", ""),
                            "from": sender,
                            "subject": subj,
                            "draft_text": reply,
                        },
                    )
                    action_elements = []
                    if reply:
                        action_elements.append({
                            "type": "button",
                            "text": {"type": "plain_text", "text": "Approve & Send Draft", "emoji": False},
                            "style": "primary",
                            "value": act_key,
                            "action_id": "gmail_send_draft",
                        })
                    action_elements.extend([
                        {
                            "type": "button",
                            "text": {"type": "plain_text", "text": "Snooze 24h", "emoji": False},
                            "value": act_key,
                            "action_id": "gmail_snooze_email",
                        },
                        {
                            "type": "button",
                            "text": {"type": "plain_text", "text": "Mark Read & Archive", "emoji": False},
                            "style": "danger",
                            "value": act_key,
                            "action_id": "gmail_archive_email",
                        },
                    ])
                    blocks.append({
                        "type": "actions",
                        "block_id": f"gmail_act_{act_key}",
                        "elements": action_elements,
                    })

            if actionable:
                inbox_sections.append("*Actionable Unread Emails*")
                for m in actionable[:4]:
                    sender = m.get("from", "Unknown")
                    subj = m.get("subject", "No Subject")
                    date_lbl = m.get("date", "")
                    date_str = f" (`{date_lbl}`)" if date_lbl else ""
                    inbox_sections.append(f"• *{sender}*{date_str} — {subj}")
                inbox_sections.append("")

            if not priority and not actionable:
                inbox_sections.append("*Inbox zero maintained!* No emails require your immediate attention.")

            if inbox_sections:
                blocks.append({
                    "type": "section",
                    "text": {"type": "mrkdwn", "text": "\n".join(inbox_sections).strip()},
                })

            blocks.append({
                "type": "context",
                "elements": [
                    {
                        "type": "mrkdwn",
                        "text": f"{muted_count} automated newsletters/digests muted · Total unread scanned: {total_unread}",
                    }
                ],
            })

        return blocks

    @staticmethod
    def build_study_timeblocks_card(proposals: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Builds an interactive Slack Block Kit card proposing protected 90-min study/prep focus blocks."""
        from src.services.pending_actions import pending_actions

        blocks: List[Dict[str, Any]] = [
            {
                "type": "header",
                "text": {"type": "plain_text", "text": "Proposed Deep-Work & Study Timeblocks", "emoji": False},
            },
            {
                "type": "context",
                "elements": [
                    {"type": "mrkdwn", "text": "Scanned your open Google Calendar gaps ahead of upcoming exams & assignments. Click *Book Block* to add directly to your Argus calendar."}
                ],
            },
            {"type": "divider"},
        ]

        if not proposals:
            blocks.append({
                "type": "section",
                "text": {"type": "mrkdwn", "text": "✅ No open study blocks needed right now."},
            })
            return blocks

        for prop in proposals[:5]:
            act_key = pending_actions.put("study_block", prop)
            blocks.append({
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": (
                        f"• *{prop['summary']}*\n"
                        f"  Slot: `{prop['slot_label']}`\n"
                        f"  Target: _{prop.get('reason', 'Upcoming CourseWorks deliverable')}_"
                    ),
                },
            })
            blocks.append({
                "type": "actions",
                "block_id": f"study_blk_{act_key}",
                "elements": [
                    {
                        "type": "button",
                        "text": {"type": "plain_text", "text": "Book Block", "emoji": False},
                        "style": "primary",
                        "value": act_key,
                        "action_id": "cal_book_study_block",
                    },
                    {
                        "type": "button",
                        "text": {"type": "plain_text", "text": "Skip", "emoji": False},
                        "value": act_key,
                        "action_id": "cal_skip_study_block",
                    },
                ],
            })

        return blocks

    @staticmethod
    def build_feedback_actions_block(trace_id: str) -> Dict[str, Any]:
        """Compact 👍 / 👎 Block Kit actions block wired to Langfuse + local feedback telemetry."""
        return {
            "type": "actions",
            "block_id": f"argus_fb_{trace_id[:16]}",
            "elements": [
                {
                    "type": "button",
                    "text": {"type": "plain_text", "text": "👍 Helpful", "emoji": True},
                    "value": trace_id,
                    "action_id": "argus_feedback_up",
                },
                {
                    "type": "button",
                    "text": {"type": "plain_text", "text": "👎 Needs Work", "emoji": True},
                    "value": trace_id,
                    "action_id": "argus_feedback_down",
                },
            ],
        }

    @staticmethod
    def build_outbound_email_approval_card(
        action_key: str,
        to_email: str,
        subject: str,
        draft_body: str,
    ) -> List[Dict[str, Any]]:
        """Builds a strict HITL Slack Block Kit approval card before any outbound email is sent."""
        return [
            {
                "type": "header",
                "text": {"type": "plain_text", "text": "Approval Required: Outbound Email", "emoji": False},
            },
            {
                "type": "section",
                "fields": [
                    {"type": "mrkdwn", "text": f"*To:*\n{to_email}"},
                    {"type": "mrkdwn", "text": f"*Subject:*\n{subject}"},
                ],
            },
            {
                "type": "section",
                "text": {"type": "mrkdwn", "text": f"*Draft Body:*\n```{draft_body[:2400]}```"},
            },
            {
                "type": "context",
                "elements": [{"type": "mrkdwn", "text": "🛡️ _Zero-Trust Gate: Argus will NEVER send this email until you click Approve & Send._"}],
            },
            {
                "type": "actions",
                "block_id": f"outbound_email_{action_key}",
                "elements": [
                    {
                        "type": "button",
                        "text": {"type": "plain_text", "text": "Approve & Send Email", "emoji": False},
                        "style": "primary",
                        "value": action_key,
                        "action_id": "gmail_send_draft",
                    },
                    {
                        "type": "button",
                        "text": {"type": "plain_text", "text": "Discard Draft", "emoji": False},
                        "style": "danger",
                        "value": action_key,
                        "action_id": "gmail_discard_draft",
                    },
                ],
            },
        ]

    @staticmethod
    def build_assignment_solve_approval_card(
        action_key: str,
        course_name: str,
        assignment_name: str,
        summary_preview: str,
    ) -> List[Dict[str, Any]]:
        """Builds a confirmation gate card with a [Solve & Generate Document] button for assignments."""
        return [
            {
                "type": "header",
                "text": {"type": "plain_text", "text": "Assignment Solution Gate", "emoji": False},
            },
            {
                "type": "section",
                "fields": [
                    {"type": "mrkdwn", "text": f"*Course:*\n{course_name[:80]}"},
                    {"type": "mrkdwn", "text": f"*Target Assignment:*\n{assignment_name[:80]}"},
                ],
            },
            {
                "type": "section",
                "text": {"type": "mrkdwn", "text": f"*Detected Scope:*\n{summary_preview[:1500]}"},
            },
            {
                "type": "context",
                "elements": [
                    {"type": "mrkdwn", "text": "📄 _Click below to have Argus work through the full assignment and return downloadable PDF & Markdown solution documents directly in this thread._"}
                ],
            },
            {
                "type": "actions",
                "block_id": f"solve_assign_{action_key}",
                "elements": [
                    {
                        "type": "button",
                        "text": {"type": "plain_text", "text": "Solve & Generate Document", "emoji": False},
                        "style": "primary",
                        "value": action_key,
                        "action_id": "confirm_solve_assignment",
                    },
                    {
                        "type": "button",
                        "text": {"type": "plain_text", "text": "Cancel", "emoji": False},
                        "style": "danger",
                        "value": action_key,
                        "action_id": "cancel_solve_assignment",
                    },
                ],
            },
        ]

    @staticmethod
    def build_academic_morning_card(deadlines: List[Dict[str, Any]], todos_text: str = "", is_catchup: bool = False) -> List[Dict[str, Any]]:
        """Dedicated card for #academic-copilot: CourseWorks readings and upcoming deadlines."""
        blocks = [
            {
                "type": "header",
                "text": {"type": "plain_text", "text": "📚 CourseWorks Daily Academic Digest", "emoji": False},
            },
        ]
        if is_catchup:
            blocks.append({
                "type": "context",
                "elements": [{"type": "mrkdwn", "text": "⚡️ _Caught up automatically after host laptop wake._"}],
            })
        if todos_text:
            blocks.append({
                "type": "section",
                "text": {"type": "mrkdwn", "text": f"*Priority CourseWorks & Academic Action Items:*\n{todos_text}"},
            })
            blocks.append({"type": "divider"})

        deadline_text = "\n".join([f"• *{d.get('course')}*: {d.get('item')} (Due: *{d.get('due_human', d.get('due', ''))}*)" for d in deadlines]) or "No immediate deadlines in the next 48 hours."
        blocks.append({
            "type": "section",
            "text": {"type": "mrkdwn", "text": f"*Upcoming Course Deadlines & Readings:*\n{deadline_text}"},
        })
        return blocks

    @staticmethod
    def build_linkedin_suggestion_card(suggestion: Dict[str, Any]) -> List[Dict[str, Any]]:
        topic = suggestion.get("topic", "AI Systems")
        draft = suggestion.get("draft", "")
        visual = suggestion.get("visual_recommendation", "")

        blocks = [
            {
                "type": "header",
                "text": {"type": "plain_text", "text": f"LinkedIn Post Idea: {topic}", "emoji": False},
            },
            {
                "type": "section",
                "text": {"type": "mrkdwn", "text": f"*Draft Content:*\n{draft}"},
            },
            {
                "type": "context",
                "elements": [
                    {"type": "mrkdwn", "text": f"*Visual Suggestion:* {visual}"}
                ],
            },
            {
                "type": "actions",
                "elements": [
                    {
                        "type": "button",
                        "text": {"type": "plain_text", "text": "Schedule Post", "emoji": False},
                        "style": "primary",
                        "action_id": "schedule_linkedin_action",
                    },
                    {
                        "type": "button",
                        "text": {"type": "plain_text", "text": "Another Angle", "emoji": False},
                        "action_id": "reroll_linkedin_action",
                    },
                ],
            },
        ]
        return blocks

    @staticmethod
    def build_add_task_modal() -> Dict[str, Any]:
        """Builds an executive Slack Modal dialog to add a manual task."""
        return {
            "type": "modal",
            "callback_id": "add_task_modal_submit",
            "title": {"type": "plain_text", "text": "New Task"},
            "submit": {"type": "plain_text", "text": "Create Task"},
            "close": {"type": "plain_text", "text": "Cancel"},
            "blocks": [
                {
                    "type": "input",
                    "block_id": "task_title_block",
                    "element": {
                        "type": "plain_text_input",
                        "action_id": "task_title_input",
                        "placeholder": {"type": "plain_text", "text": "e.g. Cancel Google Pro subscription before Sunday"},
                    },
                    "label": {"type": "plain_text", "text": "Task Title"},
                },
                {
                    "type": "input",
                    "block_id": "task_context_block",
                    "element": {
                        "type": "plain_text_input",
                        "action_id": "task_context_input",
                        "placeholder": {"type": "plain_text", "text": "e.g. Personal, Subscriptions, Lab 2"},
                    },
                    "label": {"type": "plain_text", "text": "Category / Context"},
                    "optional": True,
                },
                {
                    "type": "input",
                    "block_id": "task_priority_block",
                    "element": {
                        "type": "static_select",
                        "action_id": "task_priority_input",
                        "initial_option": {
                            "text": {"type": "plain_text", "text": "P1 High (48–72h / Key Deliverable)"},
                            "value": "P1_HIGH",
                        },
                        "options": [
                            {"text": {"type": "plain_text", "text": "P0 Critical (< 24h / Immediate)"}, "value": "P0_CRITICAL"},
                            {"text": {"type": "plain_text", "text": "P1 High (48–72h / Key Deliverable)"}, "value": "P1_HIGH"},
                            {"text": {"type": "plain_text", "text": "P2 Upcoming (Within 7 Days)"}, "value": "P2_MEDIUM"},
                        ],
                    },
                    "label": {"type": "plain_text", "text": "Priority Tier"},
                },
                {
                    "type": "input",
                    "block_id": "task_notes_block",
                    "element": {
                        "type": "plain_text_input",
                        "action_id": "task_notes_input",
                        "multiline": True,
                        "placeholder": {"type": "plain_text", "text": "Optional background notes or link..."},
                    },
                    "label": {"type": "plain_text", "text": "Notes"},
                    "optional": True,
                },
            ],
        }

    @staticmethod
    def build_app_home_view(
        agenda: List[Dict[str, Any]],
        deadlines: List[Dict[str, Any]],
        pipeline_stats: Dict[str, Any],
        active_todos: Optional[List[Dict[str, Any]]] = None,
        completed_todos: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """Builds an executive App Home dashboard for Argus in Slack with minimal, polished typography."""
        agenda_lines = "\n".join([f"• *{a.get('time_human', a.get('time', ''))}* — {a.get('title')}" for a in agenda[:4]]) or "No scheduled events today."
        deadline_lines = "\n".join([f"• *{d.get('course')}*: {d.get('item')} ({d.get('due_human', d.get('due', ''))})" for d in deadlines[:4]]) or "No upcoming milestones."
        todos = active_todos or []
        completed = completed_todos or []

        blocks = [
            {
                "type": "header",
                "text": {"type": "plain_text", "text": "Argus // Mission Control", "emoji": False},
            },
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": "*Status:* Operational · Semantic Vector Memory Online · Web Dashboard at `http://localhost:8000`",
                },
            },
            {
                "type": "actions",
                "elements": [
                    {
                        "type": "button",
                        "text": {"type": "plain_text", "text": "Add Task", "emoji": False},
                        "style": "primary",
                        "action_id": "open_add_task_modal",
                    },
                    {
                        "type": "button",
                        "text": {"type": "plain_text", "text": "Sync All", "emoji": False},
                        "action_id": "todo_sync_action",
                    },
                    {
                        "type": "button",
                        "text": {"type": "plain_text", "text": "Clean Newsletters", "emoji": False},
                        "action_id": "todo_mark_read_action",
                    },
                    {
                        "type": "button",
                        "text": {"type": "plain_text", "text": "Open Web Dashboard ↗", "emoji": False},
                        "url": "http://localhost:8000",
                    },
                ],
            },
            {"type": "divider"},
            {
                "type": "header",
                "text": {"type": "plain_text", "text": f"Active Action Items ({len(todos)})", "emoji": False},
            },
        ]

        if not todos:
            blocks.append({
                "type": "section",
                "text": {"type": "mrkdwn", "text": "*All tasks completed.* Zero pending items across CourseWorks, Gmail, and Career pipeline."},
            })
        else:
            for idx, t in enumerate(todos[:8], 1):
                hours = t.get("hours_remaining")
                hours_badge = f" `[{hours:.0f}h left]`" if hours is not None and hours < 72 else ""
                context_str = f" · *{t['context']}*" if t.get("context") else ""
                is_p0 = t.get("priority") == "P0_CRITICAL"
                p_label = "🔴 P0" if is_p0 else "🟡 P1" if t.get("priority") == "P1_HIGH" else "⚪ P2"

                blocks.append({
                    "type": "section",
                    "text": {
                        "type": "mrkdwn",
                        "text": f"*{idx}.* *{t['title']}*{context_str}\n`{p_label}` Due: *{t.get('due_human', 'No deadline')}*{hours_badge}",
                    },
                    "accessory": {
                        "type": "button",
                        "text": {"type": "plain_text", "text": "Done", "emoji": False},
                        "style": "primary" if is_p0 else "default",
                        "value": t["id"],
                        "action_id": "todo_complete_action",
                    },
                })

        if completed:
            blocks.append({"type": "divider"})
            blocks.append({
                "type": "header",
                "text": {"type": "plain_text", "text": f"Recently Completed ({len(completed)})", "emoji": False},
            })
            for t in completed[:5]:
                context_str = f" · _{t['context']}_" if t.get("context") else ""
                blocks.append({
                    "type": "section",
                    "text": {
                        "type": "mrkdwn",
                        "text": f"~{t['title']}~{context_str}\n_Status: Completed_",
                    },
                    "accessory": {
                        "type": "button",
                        "text": {"type": "plain_text", "text": "Mark Undone", "emoji": False},
                        "value": t["id"],
                        "action_id": "todo_uncomplete_action",
                    },
                })

        blocks.extend([
            {"type": "divider"},
            {
                "type": "section",
                "text": {"type": "mrkdwn", "text": f"*Today's Agenda (Google Calendar):*\n{agenda_lines}"},
            },
            {
                "type": "section",
                "text": {"type": "mrkdwn", "text": f"*Upcoming Academic Milestones:*\n{deadline_lines}"},
            },
            {
                "type": "section",
                "text": {"type": "mrkdwn", "text": f"*Career Outreach Pipeline:*\nTotal: {pipeline_stats.get('total', 0)} · Sent: {pipeline_stats.get('sent', 0)} · Pending Drafts: {pipeline_stats.get('draft', 0)}"},
            },
            {"type": "divider"},
            {
                "type": "actions",
                "elements": [
                    {
                        "type": "button",
                        "text": {"type": "plain_text", "text": "Morning Briefing", "emoji": False},
                        "action_id": "home_briefing_action",
                    },
                    {
                        "type": "button",
                        "text": {"type": "plain_text", "text": "CourseWorks Check", "emoji": False},
                        "action_id": "home_courseworks_action",
                    },
                    {
                        "type": "button",
                        "text": {"type": "plain_text", "text": "Triage Gmail", "emoji": False},
                        "action_id": "home_inbox_action",
                    },
                    {
                        "type": "button",
                        "text": {"type": "plain_text", "text": "Discover Apollo Leads", "emoji": False},
                        "action_id": "home_apollo_action",
                    },
                ],
            },
            {
                "type": "actions",
                "elements": [
                    {
                        "type": "button",
                        "text": {"type": "plain_text", "text": "Swarm Rules", "emoji": False},
                        "action_id": "home_rules_action",
                    },
                    {
                        "type": "button",
                        "text": {"type": "plain_text", "text": "Activity Logs", "emoji": False},
                        "action_id": "home_logs_action",
                    },
                ],
            },
        ])
        return {"type": "home", "blocks": blocks}

    @staticmethod
    def build_calendar_event_card(event: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Builds a polished Slack Block Kit card confirming a scheduled calendar event."""
        summary = event.get("summary", "New Event")
        start_fmt = event.get("start_formatted", event.get("start", ""))
        end_fmt = event.get("end_formatted", event.get("end", ""))
        location = event.get("location", "")
        description = event.get("description", "")
        html_link = event.get("html_link") or event.get("htmlLink", "")
        cal_name = event.get("calendar_name", "Argus")
        status = event.get("status", "created")

        status_header = "Event Scheduled" if status == "created" else "Event Already on Calendar"
        status_prefix = "✅ " if status == "created" else "ℹ️ "
        time_display = f"{start_fmt} – {end_fmt}" if end_fmt and end_fmt != start_fmt else start_fmt

        fields = [
            {"type": "mrkdwn", "text": f"*When:*\n{time_display}"},
            {"type": "mrkdwn", "text": f"*Calendar:*\nGoogle Calendar (`{cal_name}`)"},
        ]
        if location:
            fields.append({"type": "mrkdwn", "text": f"*Location:*\n{location}"})
        fields.append({"type": "mrkdwn", "text": "*Alerts:*\n24h & 3h before"})

        blocks = [
            {
                "type": "header",
                "text": {"type": "plain_text", "text": f"{status_prefix}{status_header}", "emoji": True},
            },
            {
                "type": "section",
                "text": {"type": "mrkdwn", "text": f"*{summary}*"},
                "fields": fields,
            },
        ]

        if description:
            blocks.append({
                "type": "section",
                "text": {"type": "mrkdwn", "text": f"*Notes:*\n_{description}_"},
            })

        action_elements = []
        if html_link:
            action_elements.append({
                "type": "button",
                "text": {"type": "plain_text", "text": "Open in Google Calendar", "emoji": False},
                "url": html_link,
                "action_id": "open_google_calendar",
            })
        action_elements.append({
            "type": "button",
            "text": {"type": "plain_text", "text": "View Today's Agenda", "emoji": False},
            "value": "view_agenda",
            "action_id": "home_inbox_action",
        })

        if action_elements:
            blocks.append({
                "type": "actions",
                "elements": action_elements,
            })
        blocks.append({"type": "divider"})
        return blocks

    @staticmethod
    def build_calendar_capability_card() -> List[Dict[str, Any]]:
        """Builds an interactive capability card explaining natural language calendar scheduling."""
        return [
            {
                "type": "header",
                "text": {"type": "plain_text", "text": "Google Calendar Scheduling", "emoji": True},
            },
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": (
                        "*Yes, absolutely!* I can add entries directly to your Google Calendar in natural language.\n\n"
                        "Just tell me what to schedule and I will resolve the date, time, duration, and reminders automatically on your dedicated *Argus* calendar."
                    ),
                },
            },
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": (
                        "*Try saying:*\n"
                        "• `Schedule coffee with Sarah tomorrow at 3pm`\n"
                        "• `Add study session for Tech Ethics on Sunday from 2 to 4pm`\n"
                        "• `Put meeting with Professor Baldenius on Monday at 2pm on my calendar`\n"
                        "• `Schedule dinner at Osteria Morini on Saturday at 7:30pm`\n"
                        "• `Schedule 30-min sync with Alex today at 5pm`"
                    ),
                },
            },
            {
                "type": "actions",
                "elements": [
                    {
                        "type": "button",
                        "text": {"type": "plain_text", "text": "View Today's Agenda", "emoji": False},
                        "action_id": "home_inbox_action",
                    },
                    {
                        "type": "button",
                        "text": {"type": "plain_text", "text": "Sync CourseWorks Deadlines", "emoji": False},
                        "action_id": "home_courseworks_action",
                    },
                ],
            },
            {"type": "divider"},
        ]


    @classmethod
    def build_ai_radar_newsletter_card(cls, briefing_text: str) -> List[Dict[str, Any]]:
        """Formats the AI Radar briefing output into a clean Slack card."""
        blocks = [
            {
                "type": "header",
                "text": {
                    "type": "plain_text",
                    "text": "📡 AI Radar Technical Digest",
                    "emoji": True
                }
            },
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": briefing_text
                }
            },
            {"type": "divider"},
            {
                "type": "context",
                "elements": [
                    {
                        "type": "mrkdwn",
                        "text": "_This is your scheduled technical scout digest. Curated from arXiv and GitHub._"
                    }
                ]
            }
        ]
        return blocks
