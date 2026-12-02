import re
from datetime import datetime
from typing import Any, Dict, List, Optional


class SlackCardBuilder:
    """Minimalist Slack Block Kit widget builder.

    Design principles:
    - Zero emoji clutter; crisp typography and subtle status labels.
    - Color-coded accent cards (via Slack attachments) grouping items by urgency/category.
    - Native Slack Block Kit `table` widgets for structured tabular data (deadlines,
      schedules, action items, recruiting follow-ups, system health).
    - Smart course-name shortening so tables stay lean and scannable.
    """

    # Minimalist color palette (Tailwind-inspired)
    COLOR_URGENT = "#EF4444"    # Crimson — due today / P0 / degraded
    COLOR_UPCOMING = "#F59E0B"  # Amber — upcoming / approval required
    COLOR_SUCCESS = "#10B981"   # Emerald — active items / on track / booked
    COLOR_PRIMARY = "#6366F1"   # Indigo — schedule / academic / solver
    COLOR_ACCENT = "#8B5CF6"    # Violet — AI radar / career
    COLOR_INFO = "#0EA5E9"      # Sky — LinkedIn / content
    COLOR_MUTED = "#64748B"     # Slate — secondary / actionable / logs

    # ------------------------------------------------------------------
    # Core Primitives: Course Shortening, Native Tables, Accent Wrappers
    # ------------------------------------------------------------------

    @staticmethod
    def shorten_course_name(raw_course: Optional[str], max_len: int = 22) -> str:
        """Condenses verbose CourseWorks course names into clean, scannable labels."""
        if not raw_course:
            return "General"
        c = str(raw_course).strip()
        low = c.lower()

        # Known Columbia EMBA / CS shortcuts
        shortcuts = [
            ("leader's voice", "Leader's Voice"),
            ("leaders voice", "Leader's Voice"),
            ("business analytics iii", "Bus Analytics III"),
            ("business analytics", "Bus Analytics"),
            ("generative ai for business", "GenAI for Business"),
            ("robotics studio", "Robotics Studio"),
            ("financial planning", "FP&A"),
            ("financial accounting", "Fin Accounting"),
            ("corporate finance", "Corp Finance"),
            ("artificial intelligence", "AI (W4701)"),
            ("4701", "AI (W4701)"),
            ("technology ethics", "Tech Ethics"),
            ("tech ethics", "Tech Ethics"),
            ("managerial economics", "Managerial Econ"),
            ("managerial statistics", "Managerial Stats"),
            ("marketing", "Marketing"),
            ("operations", "Operations"),
            ("strategy", "Strategy"),
            ("leadership", "Leadership"),
            ("macroeconomics", "Macroeconomics"),
            ("global economic", "Global Econ"),
            ("decision models", "Decision Models"),
            ("capital markets", "Capital Markets"),
        ]
        for needle, label in shortcuts:
            if needle in low:
                return label

        # Strip common boilerplate: (Professor Name), FA2026/SP2026, EMBA prefix, subtitle after ":"
        c = re.sub(r"\([^)]*\)", "", c)
        c = re.sub(r"\b(?:FA|SP|SU|WN)20\d{2}\b", "", c, flags=re.IGNORECASE)
        c = re.sub(r"^EMBA\s+", "", c, flags=re.IGNORECASE)
        if ":" in c:
            c = c.split(":", 1)[0]
        c = re.sub(r"\s+", " ", c).strip(" -–—:")
        if not c:
            return "General"
        return c[: max_len - 1].rstrip() + "…" if len(c) > max_len else c

    @staticmethod
    def _clean_cell(val: Any, max_len: int = 80) -> str:
        """Sanitizes a table cell for Slack raw_text (never empty, single line, no decorative emojis)."""
        from src.utils.slack_formatter import SlackFormatter
        s = SlackFormatter.strip_decorative_emojis(str(val or ""))
        s = " ".join(s.split()).strip()
        if not s:
            return "—"
        if len(s) > max_len:
            return s[: max_len - 1].rstrip() + "…"
        return s

    @classmethod
    def clean_event_title(cls, raw_title: Optional[str]) -> tuple:
        """Cleans noisy Calendar/CourseWorks titles into (clean_title, short_context, is_deadline)."""
        from src.utils.slack_formatter import SlackFormatter
        s = SlackFormatter.strip_decorative_emojis(str(raw_title or "Untitled")).strip()
        context = ""
        is_deadline = False

        # Extract leading [Course Name (...)] bracket
        m = re.match(r"^\[([^\]]+)\]\s*(.*)$", s)
        if m:
            context = cls.shorten_course_name(m.group(1), max_len=20)
            s = m.group(2).strip()

        # Detect deadline / quiz / survey reminders vs real classes/meetings
        low = s.lower()
        if low.startswith(("due:", "quiz:", "reading:", "assignment:", "homework:")):
            is_deadline = True
            s = re.sub(r"^(?:due|reading):\s*", "", s, flags=re.IGNORECASE).strip()

        # Strip trailing CourseWorks course codes like (DROMB8117_001_2026_3 - Business Analytics (Half-Term))
        s = re.sub(r"\s*\([A-Z]{3,}[A-Z0-9_]*\d{3,}.*$", "", s).strip()
        s = re.sub(r"\s+", " ", s).strip(" -–—:")
        return (s or "Event", context or "Personal", is_deadline)

    @staticmethod
    def format_event_time(ev: Dict[str, Any]) -> tuple:
        """Returns (sort_timestamp_float, clean_12h_range_str) in America/New_York local time."""
        from zoneinfo import ZoneInfo
        tz = ZoneInfo("America/New_York")
        start_raw = str(ev.get("start") or "")
        end_raw = str(ev.get("end") or "")

        def _parse_dt(val: str):
            if not val:
                return None
            try:
                dt = datetime.fromisoformat(val.replace("Z", "+00:00"))
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=tz)
                return dt.astimezone(tz)
            except Exception:
                return None

        st = _parse_dt(start_raw)
        et = _parse_dt(end_raw)

        if st and et:
            st_ampm = st.strftime("%p")
            et_ampm = et.strftime("%p")
            st_hm = st.strftime("%I:%M").lstrip("0")
            et_hm = et.strftime("%I:%M").lstrip("0")
            if st_ampm == et_ampm:
                label = f"{st_hm} – {et_hm} {et_ampm}"
            else:
                label = f"{st_hm} {st_ampm} – {et_hm} {et_ampm}"
            return (st.timestamp(), label)
        if st:
            return (st.timestamp(), st.strftime("%I:%M %p").lstrip("0"))

        # Fallback: parse time_human if present
        th = str(ev.get("time_human") or ev.get("time") or "All Day")
        return (float("inf"), th)

    @staticmethod
    def clean_location(ev: Dict[str, Any]) -> tuple:
        """Returns (short_location_label, video_url_or_empty). Never outputs '(No location)'."""
        raw_loc = str(ev.get("location") or "").strip()
        meet_link = str(ev.get("meet_link") or "").strip()

        # Find any embedded Zoom/Meet/Teams URL in location
        url_match = re.search(r"https?://[^\s)>]+", raw_loc)
        video_url = meet_link or (url_match.group(0) if url_match else "")

        low_url = video_url.lower()
        if "zoom.us" in low_url:
            return ("Zoom", video_url)
        if "meet.google.com" in low_url:
            return ("Google Meet", video_url)
        if "teams.microsoft.com" in low_url:
            return ("Teams", video_url)

        if not raw_loc or raw_loc.lower() in {"no location", "none", "n/a", "tbd"}:
            return ("—", video_url)
        if url_match:
            return ("Online", video_url)
        return (raw_loc[:28], video_url)

    @classmethod
    def build_native_table(
        cls,
        headers: List[str],
        rows: List[List[Any]],
        alignments: Optional[List[str]] = None,
        wrap_cols: Optional[List[bool]] = None,
    ) -> Dict[str, Any]:
        """Builds a native Slack Block Kit `table` block."""
        num_cols = len(headers)
        col_settings = []
        for idx in range(num_cols):
            align = alignments[idx] if (alignments and idx < len(alignments)) else "left"
            is_wrapped = wrap_cols[idx] if (wrap_cols and idx < len(wrap_cols)) else (idx == 0)
            col_settings.append({"align": align, "is_wrapped": is_wrapped})

        table_rows = [[{"type": "raw_text", "text": cls._clean_cell(h, 40)} for h in headers]]
        for r in rows[:25]:
            padded = list(r[:num_cols]) + ["—"] * max(0, num_cols - len(r))
            table_rows.append([{"type": "raw_text", "text": cls._clean_cell(cell, 90)} for cell in padded])

        return {
            "type": "table",
            "column_settings": col_settings,
            "rows": table_rows,
        }

    @staticmethod
    def accent_card(color: str, blocks: List[Dict[str, Any]], fallback: str = "Argus") -> Dict[str, Any]:
        """Wraps a list of Block Kit blocks inside a colored left-border Slack attachment."""
        return {"color": color, "fallback": fallback, "blocks": blocks}

    @staticmethod
    def post_payload(
        client: Any,
        channel: str,
        payload: Dict[str, Any],
        thread_ts: Optional[str] = None,
    ) -> Any:
        """Posts a structured payload (`text`, optional `blocks`, optional `attachments`) to Slack."""
        has_blocks = bool(payload.get("blocks"))
        has_attachments = bool(payload.get("attachments"))
        kwargs: Dict[str, Any] = {
            "channel": channel,
            "text": "" if (has_attachments and not has_blocks) else payload.get("text", "Argus Update"),
        }
        if has_blocks:
            kwargs["blocks"] = payload["blocks"]
        if has_attachments:
            kwargs["attachments"] = payload["attachments"]
        if thread_ts:
            kwargs["thread_ts"] = thread_ts
        return client.chat_postMessage(**kwargs)

    @staticmethod
    def _is_due_today(due_label: str) -> bool:
        low = (due_label or "").lower()
        return any(k in low for k in ["today", "overdue", "due now", "in ", "0d"])

    @staticmethod
    def _clean_due_label(due_label: str) -> str:
        s = (due_label or "TBD").strip()
        s = s.replace("Today at ", "Today · ").replace("Tomorrow at ", "Tomorrow · ")
        return s

    # ------------------------------------------------------------------
    # Academic & Deadline Widgets (Minimalist Grouped Native Tables)
    # ------------------------------------------------------------------

    @classmethod
    def build_deadline_scan_payload(
        cls,
        deadlines: List[Dict[str, Any]],
        pending_todos: Optional[List[Dict[str, Any]]] = None,
        title: str = "Priority & Deadline Brief",
        is_catchup: bool = False,
    ) -> Dict[str, Any]:
        """Builds a minimalist, grouped native-table Slack payload for deadlines & action items."""
        header_blocks: List[Dict[str, Any]] = [
            {
                "type": "header",
                "text": {"type": "plain_text", "text": title, "emoji": False},
            }
        ]
        now_label = datetime.now().strftime("%a, %b %d · %I:%M %p").replace(" 0", " ")
        meta = f"{now_label}  ·  {len(deadlines)} deadlines"
        if pending_todos:
            meta += f"  ·  {len(pending_todos)} active tasks"
        if is_catchup:
            meta += "  ·  Caught up after wake"
        header_blocks.append({
            "type": "context",
            "elements": [{"type": "mrkdwn", "text": meta}],
        })

        attachments: List[Dict[str, Any]] = []

        urgent_rows: List[List[str]] = []
        upcoming_rows: List[List[str]] = []
        for d in deadlines[:12]:
            course = cls.shorten_course_name(d.get("course", ""))
            item = d.get("item") or d.get("title") or "Deliverable"
            due_str = cls._clean_due_label(d.get("due_human") or d.get("due") or "TBD")
            row = [item, course, due_str]
            if cls._is_due_today(due_str):
                urgent_rows.append(row)
            else:
                upcoming_rows.append(row)

        if urgent_rows:
            attachments.append(cls.accent_card(cls.COLOR_URGENT, [
                {
                    "type": "context",
                    "elements": [{"type": "mrkdwn", "text": f"*Due Today*  ·  {len(urgent_rows)} item{'s' if len(urgent_rows) != 1 else ''}"}],
                },
                cls.build_native_table(
                    ["Deliverable", "Course", "Due"],
                    urgent_rows[:8],
                    alignments=["left", "left", "right"],
                    wrap_cols=[True, False, False],
                ),
            ]))

        if upcoming_rows:
            attachments.append(cls.accent_card(cls.COLOR_UPCOMING, [
                {
                    "type": "context",
                    "elements": [{"type": "mrkdwn", "text": f"*Upcoming*  ·  {len(upcoming_rows)} item{'s' if len(upcoming_rows) != 1 else ''}"}],
                },
                cls.build_native_table(
                    ["Deliverable", "Course", "Due"],
                    upcoming_rows[:8],
                    alignments=["left", "left", "right"],
                    wrap_cols=[True, False, False],
                ),
            ]))

        if not urgent_rows and not upcoming_rows:
            attachments.append(cls.accent_card(cls.COLOR_SUCCESS, [
                {
                    "type": "section",
                    "text": {"type": "mrkdwn", "text": "*All Clear* — No academic deadlines due in the next 48 hours."},
                }
            ]))

        if pending_todos:
            todo_rows = []
            for t in pending_todos[:6]:
                cat = (t.get("category") or "Task").replace("_", " ").title()
                prio_raw = t.get("priority", "P2_MEDIUM")
                prio = "P0" if "P0" in prio_raw else ("P1" if "P1" in prio_raw else "P2")
                due_lbl = cls._clean_due_label(t.get("due_human") or "—")
                todo_rows.append([t.get("title", "Task"), cat, f"{prio} · {due_lbl}"])

            attachments.append(cls.accent_card(cls.COLOR_SUCCESS, [
                {
                    "type": "context",
                    "elements": [{"type": "mrkdwn", "text": f"*Active Action Items*  ·  Top {len(todo_rows)} of {len(pending_todos)}"}],
                },
                cls.build_native_table(
                    ["Task", "Category", "Priority"],
                    todo_rows,
                    alignments=["left", "left", "right"],
                    wrap_cols=[True, False, False],
                ),
                {
                    "type": "actions",
                    "elements": [
                        {
                            "type": "button",
                            "text": {"type": "plain_text", "text": "Sync Now", "emoji": False},
                            "action_id": "todo_sync_action",
                        },
                        {
                            "type": "button",
                            "text": {"type": "plain_text", "text": "Mission Control ↗", "emoji": False},
                            "url": "http://localhost:8000",
                        },
                    ],
                },
            ]))

        return {
            "text": f"{title} ({len(deadlines)} deadlines)",
            "blocks": header_blocks,
            "attachments": attachments,
        }

    @classmethod
    def build_academic_morning_payload(
        cls,
        deadlines: List[Dict[str, Any]],
        pending_todos: Optional[List[Dict[str, Any]]] = None,
        is_catchup: bool = False,
    ) -> Dict[str, Any]:
        return cls.build_deadline_scan_payload(
            deadlines=deadlines,
            pending_todos=pending_todos,
            title="Academic Daily Digest",
            is_catchup=is_catchup,
        )

    @classmethod
    def build_academic_morning_card(
        cls,
        deadlines: List[Dict[str, Any]],
        todos_text: str = "",
        is_catchup: bool = False,
    ) -> List[Dict[str, Any]]:
        """Legacy blocks-only helper retained for backward compatibility."""
        blocks: List[Dict[str, Any]] = [
            {
                "type": "header",
                "text": {"type": "plain_text", "text": "Academic Daily Digest", "emoji": False},
            }
        ]
        if is_catchup:
            blocks.append({
                "type": "context",
                "elements": [{"type": "mrkdwn", "text": "Caught up automatically after host wake."}],
            })
        if deadlines:
            rows = [
                [
                    d.get("item", "Deliverable"),
                    cls.shorten_course_name(d.get("course", "")),
                    cls._clean_due_label(d.get("due_human") or d.get("due") or "TBD"),
                ]
                for d in deadlines[:8]
            ]
            blocks.append(cls.build_native_table(["Deliverable", "Course", "Due"], rows, ["left", "left", "right"]))
        else:
            blocks.append({
                "type": "section",
                "text": {"type": "mrkdwn", "text": "No immediate deadlines in the next 48 hours."},
            })
        if todos_text:
            blocks.append({"type": "divider"})
            blocks.append({
                "type": "section",
                "text": {"type": "mrkdwn", "text": f"*Action Items*\n{todos_text}"},
            })
        return blocks

    # ------------------------------------------------------------------
    # Calendar & Priority Inbox Widget (Minimalist Tables + Actions)
    # ------------------------------------------------------------------

    @classmethod
    def _build_schedule_attachments(
        cls,
        agenda_items: List[Dict[str, Any]],
        conflicts_data: Optional[Dict[str, Any]] = None,
        date_label: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Builds chronologically sorted Indigo (Meetings/Classes), Amber (Deadlines), and Crimson (Conflicts) table cards."""
        current_date_str = date_label or datetime.now().strftime("%A, %b %d")
        enriched = []
        for ev in agenda_items:
            sort_ts, time_lbl = cls.format_event_time(ev)
            title, ctx_short, is_dl = cls.clean_event_title(ev.get("title") or ev.get("summary") or "Event")
            loc_lbl, video_url = cls.clean_location(ev)
            enriched.append({
                "sort_ts": sort_ts,
                "time_lbl": time_lbl,
                "title": title,
                "context": ctx_short,
                "is_deadline": is_dl,
                "loc_lbl": loc_lbl,
                "video_url": video_url,
            })

        # Sort chronologically by local timestamp!
        enriched.sort(key=lambda x: (x["sort_ts"], x["title"]))

        meetings = [e for e in enriched if not e["is_deadline"]]
        reminders = [e for e in enriched if e["is_deadline"]]
        attachments: List[Dict[str, Any]] = []

        # 1. Meetings & Classes Table (Indigo)
        meeting_blocks: List[Dict[str, Any]] = [
            {
                "type": "context",
                "elements": [{"type": "mrkdwn", "text": f"*Schedule*  ·  {current_date_str}  ·  {len(meetings)} session{'s' if len(meetings) != 1 else ''}"}],
            }
        ]
        if meetings:
            rows = []
            join_buttons = []
            for m in meetings[:12]:
                right_col = m["loc_lbl"] if m["loc_lbl"] != "—" else m["context"]
                rows.append([m["time_lbl"], m["title"], right_col])
                if m["video_url"] and len(join_buttons) < 3:
                    btn_label = f"Join {m['title'][:18]} ↗"
                    join_buttons.append({
                        "type": "button",
                        "text": {"type": "plain_text", "text": btn_label, "emoji": False},
                        "url": m["video_url"],
                    })
            meeting_blocks.append(cls.build_native_table(
                ["Time", "Event", "Location / Course"],
                rows,
                alignments=["left", "left", "right"],
                wrap_cols=[False, True, False],
            ))
            if join_buttons:
                meeting_blocks.append({"type": "actions", "elements": join_buttons})
        else:
            meeting_blocks.append({
                "type": "section",
                "text": {"type": "mrkdwn", "text": "No meetings or classes scheduled."},
            })
        attachments.append(cls.accent_card(cls.COLOR_PRIMARY, meeting_blocks))

        # 2. Due Reminders & Quizzes on Calendar Today (Amber)
        if reminders:
            rem_rows = []
            seen_rem = set()
            for r in reminders[:10]:
                # Deduplicate identical Survey/Quiz reminders
                dedup_k = (r["title"].lower().replace("quiz: ", ""), r["context"].lower())
                if dedup_k in seen_rem:
                    continue
                seen_rem.add(dedup_k)
                # Preserve AM/PM on start time (e.g. '5:00 – 6:00 PM' -> '5:00 PM')
                if "–" in r["time_lbl"]:
                    st_part, en_part = [p.strip() for p in r["time_lbl"].split("–", 1)]
                    if not any(ap in st_part for ap in ("AM", "PM")):
                        ap_m = re.search(r"\b(AM|PM)\b", en_part)
                        due_t = f"{st_part} {ap_m.group(1)}" if ap_m else st_part
                    else:
                        due_t = st_part
                else:
                    due_t = r["time_lbl"]
                rem_rows.append([r["title"], r["context"], due_t])
            if rem_rows:
                attachments.append(cls.accent_card(cls.COLOR_UPCOMING, [
                    {
                        "type": "context",
                        "elements": [{"type": "mrkdwn", "text": f"*Due Today (Calendar)*  ·  {len(rem_rows)} item{'s' if len(rem_rows) != 1 else ''}"}],
                    },
                    cls.build_native_table(
                        ["Deliverable", "Course", "Time"],
                        rem_rows,
                        alignments=["left", "left", "right"],
                        wrap_cols=[True, False, False],
                    ),
                ]))

        # 3. Conflicts / Tight Buffers (Crimson — only real meeting/class overlaps, ignore deadline reminders)
        if conflicts_data:
            conf_rows = []
            seen_conf = set()
            for c in conflicts_data.get("conflicts", []):
                ta, ca, dla = cls.clean_event_title(c.get("event_a", ""))
                tb, cb, dlb = cls.clean_event_title(c.get("event_b", ""))
                if dla or dlb:
                    continue
                pair_k = tuple(sorted([ta.lower(), tb.lower()]))
                if pair_k in seen_conf:
                    continue
                seen_conf.add(pair_k)
                conf_rows.append(["Overlap", f"{ta}  /  {tb}", f"{c.get('overlap_minutes', 0):.0f}m"])
            for t in conflicts_data.get("tight_turnarounds", []):
                ta, _, dla = cls.clean_event_title(t.get("from_event", ""))
                tb, _, dlb = cls.clean_event_title(t.get("to_event", ""))
                if dla or dlb:
                    continue
                conf_rows.append(["Tight Buffer", f"{ta} → {tb}", f"{t.get('buffer_minutes', 0):.0f}m"])
            if conf_rows:
                attachments.append(cls.accent_card(cls.COLOR_URGENT, [
                    {
                        "type": "context",
                        "elements": [{"type": "mrkdwn", "text": f"*Schedule Alerts*  ·  {len(conf_rows)} conflict{'s' if len(conf_rows) != 1 else ''}"}],
                    },
                    cls.build_native_table(
                        ["Type", "Events", "Window"],
                        conf_rows[:6],
                        alignments=["left", "left", "right"],
                        wrap_cols=[False, True, False],
                    ),
                ]))

        return attachments

    @classmethod
    def build_agenda_payload(
        cls,
        agenda_items: List[Dict[str, Any]],
        conflicts_data: Optional[Dict[str, Any]] = None,
        title: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Dedicated minimalist native-table widget for `@Argus what's on my agenda today?`."""
        current_date_str = datetime.now().strftime("%A, %b %d")
        hdr = title or f"Agenda — {current_date_str}"
        attachments = cls._build_schedule_attachments(agenda_items, conflicts_data=conflicts_data, date_label=current_date_str)
        return {
            "text": f"{hdr} ({len(agenda_items)} events)",
            "blocks": [
                {
                    "type": "header",
                    "text": {"type": "plain_text", "text": hdr, "emoji": False},
                }
            ],
            "attachments": attachments,
        }

    @classmethod
    def build_calendar_morning_payload(
        cls,
        agenda_items: List[Dict[str, Any]],
        inbox_triage: Optional[Dict[str, Any]] = None,
        conflicts_data: Optional[Dict[str, Any]] = None,
        is_catchup: bool = False,
    ) -> Dict[str, Any]:
        """Minimalist Agenda & Priority Inbox Sweep with native Slack tables and accent strips."""
        current_date_str = datetime.now().strftime("%A, %b %d")
        header_blocks: List[Dict[str, Any]] = [
            {
                "type": "header",
                "text": {"type": "plain_text", "text": f"Daily Brief — {current_date_str}", "emoji": False},
            }
        ]
        meta_parts = [f"{len(agenda_items)} calendar items"]
        if inbox_triage:
            meta_parts.append(f"{len(inbox_triage.get('priority', []))} priority emails")
            meta_parts.append(f"{inbox_triage.get('muted_count', 0)} muted")
        if is_catchup:
            meta_parts.append("Caught up after wake")
        header_blocks.append({
            "type": "context",
            "elements": [{"type": "mrkdwn", "text": "  ·  ".join(meta_parts)}],
        })

        attachments: List[Dict[str, Any]] = cls._build_schedule_attachments(
            agenda_items,
            conflicts_data=conflicts_data,
            date_label=current_date_str,
        )

        # 2. Priority Inbox Triage Card (Crimson)
        if inbox_triage:
            priority = inbox_triage.get("priority", [])
            actionable = inbox_triage.get("actionable", [])
            muted_count = inbox_triage.get("muted_count", 0)
            total_unread = inbox_triage.get("total_unread", 0)

            if priority:
                from src.services.pending_actions import pending_actions
                prio_blocks: List[Dict[str, Any]] = [
                    {
                        "type": "context",
                        "elements": [{"type": "mrkdwn", "text": f"*Priority Inbox*  ·  {len(priority)} requiring attention"}],
                    }
                ]
                for m in priority[:3]:
                    sender = m.get("from", "Unknown")
                    subj = m.get("subject", "No Subject")
                    date_lbl = m.get("date", "")
                    reply = (m.get("suggested_reply") or "").strip()
                    line = f"*{sender}*  ·  {subj}" + (f"  `{date_lbl}`" if date_lbl else "")
                    if reply:
                        line += f"\n_Draft:_ {reply[:200]}"
                    prio_blocks.append({
                        "type": "section",
                        "text": {"type": "mrkdwn", "text": line},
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
                            "text": {"type": "plain_text", "text": "Approve & Send", "emoji": False},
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
                            "text": {"type": "plain_text", "text": "Archive", "emoji": False},
                            "style": "danger",
                            "value": act_key,
                            "action_id": "gmail_archive_email",
                        },
                    ])
                    prio_blocks.append({
                        "type": "actions",
                        "block_id": f"gmail_act_{act_key}",
                        "elements": action_elements,
                    })
                attachments.append(cls.accent_card(cls.COLOR_URGENT, prio_blocks))

            if actionable:
                act_rows = [
                    [m.get("from", "Unknown"), m.get("subject", "No Subject"), m.get("date", "—")]
                    for m in actionable[:5]
                ]
                attachments.append(cls.accent_card(cls.COLOR_MUTED, [
                    {
                        "type": "context",
                        "elements": [{"type": "mrkdwn", "text": f"*Actionable Unread*  ·  {len(actionable)} items  ·  {muted_count} muted of {total_unread} scanned"}],
                    },
                    cls.build_native_table(
                        ["From", "Subject", "Date"],
                        act_rows,
                        alignments=["left", "left", "right"],
                        wrap_cols=[False, True, False],
                    ),
                ]))
            elif not priority:
                attachments.append(cls.accent_card(cls.COLOR_SUCCESS, [
                    {
                        "type": "context",
                        "elements": [{"type": "mrkdwn", "text": f"*Inbox Zero*  ·  {muted_count} newsletters muted · {total_unread} scanned"}],
                    }
                ]))

        return {
            "text": f"Daily Brief — {current_date_str}",
            "blocks": header_blocks,
            "attachments": attachments,
        }

    @classmethod
    def build_calendar_morning_card(
        cls,
        agenda_items: List[Dict[str, Any]],
        inbox_triage: Optional[Dict[str, Any]] = None,
        conflicts_data: Optional[Dict[str, Any]] = None,
        is_catchup: bool = False,
    ) -> List[Dict[str, Any]]:
        """Legacy blocks-only signature delegating cleanly for interactive button refreshes."""
        payload = cls.build_calendar_morning_payload(
            agenda_items=agenda_items,
            inbox_triage=inbox_triage,
            conflicts_data=conflicts_data,
            is_catchup=is_catchup,
        )
        flat_blocks = list(payload.get("blocks", []))
        for att in payload.get("attachments", []):
            # Keep only non-table blocks if multiple tables would collide in top-level blocks
            for b in att.get("blocks", []):
                if b.get("type") == "table" and any(x.get("type") == "table" for x in flat_blocks):
                    # Convert additional table to compact lines for top-level compatibility
                    rows = b.get("rows", [])[1:]
                    lines = "\n".join(" · ".join(c.get("text", "") for c in r) for r in rows)
                    flat_blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": lines or "—"}})
                else:
                    flat_blocks.append(b)
        return flat_blocks

    # ------------------------------------------------------------------
    # Career, Health Watchdog, AI Radar & Content Widgets
    # ------------------------------------------------------------------

    @classmethod
    def build_career_followups_payload(cls, followups: List[Dict[str, Any]]) -> Dict[str, Any]:
        rows = [
            [f.get("name", "Contact"), f.get("company", "—"), f.get("status", "Pending")]
            for f in followups[:8]
        ]
        return {
            "text": f"Career Outreach Follow-ups ({len(followups)})",
            "attachments": [
                cls.accent_card(cls.COLOR_ACCENT, [
                    {
                        "type": "context",
                        "elements": [{"type": "mrkdwn", "text": f"*Career Follow-ups*  ·  {len(followups)} pending"}],
                    },
                    cls.build_native_table(
                        ["Contact", "Company", "Status"],
                        rows,
                        alignments=["left", "left", "right"],
                        wrap_cols=[True, False, False],
                    ),
                ])
            ],
        }

    @classmethod
    def build_health_watchdog_payload(
        cls,
        report: Dict[str, Any],
        telemetry_summary: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        overall = report.get("overall", "healthy")
        color = cls.COLOR_SUCCESS if overall == "healthy" else (cls.COLOR_URGENT if overall == "critical" else cls.COLOR_UPCOMING)
        status_label = "Healthy" if overall == "healthy" else ("Critical" if overall == "critical" else "Degraded")

        rows = []
        for c in report.get("checks", []):
            st = "OK" if c["status"] == "ok" else ("WARN" if c["status"] == "warn" else "ERROR")
            rows.append([c.get("service", "Service"), st, c.get("detail", "—")])

        blocks: List[Dict[str, Any]] = [
            {
                "type": "context",
                "elements": [
                    {
                        "type": "mrkdwn",
                        "text": f"*System Health*  ·  `{status_label.upper()}`  ·  {report.get('healthy_count', 0)}/{report.get('total_count', 0)} online",
                    }
                ],
            },
            cls.build_native_table(
                ["Service", "State", "Detail"],
                rows,
                alignments=["left", "center", "left"],
                wrap_cols=[False, False, True],
            ),
        ]

        if telemetry_summary:
            fb = telemetry_summary.get("feedback", {})
            sat = f"{fb['satisfaction_pct']}%" if fb.get("satisfaction_pct") is not None else "n/a"
            blocks.append({
                "type": "context",
                "elements": [
                    {
                        "type": "mrkdwn",
                        "text": (
                            f"Telemetry ({telemetry_summary.get('total_traces', 0)} calls)  ·  "
                            f"Avg `{telemetry_summary.get('avg_latency_ms', 0)}ms`  ·  "
                            f"Failover `{telemetry_summary.get('fallback_rate_pct', 0)}%`  ·  "
                            f"Satisfaction `{sat}`"
                        ),
                    }
                ],
            })

        return {
            "text": f"System Health: {status_label} ({report.get('healthy_count', 0)}/{report.get('total_count', 0)})",
            "attachments": [cls.accent_card(color, blocks)],
        }

    @classmethod
    def build_ai_radar_newsletter_payload(cls, briefing_text: str, is_catchup: bool = False) -> Dict[str, Any]:
        meta = "Curated from arXiv & GitHub" + ("  ·  Caught up after wake" if is_catchup else "")
        return {
            "text": "AI Radar Technical Digest",
            "attachments": [
                cls.accent_card(cls.COLOR_ACCENT, [
                    {
                        "type": "header",
                        "text": {"type": "plain_text", "text": "AI Radar Digest", "emoji": False},
                    },
                    {
                        "type": "context",
                        "elements": [{"type": "mrkdwn", "text": meta}],
                    },
                    {
                        "type": "section",
                        "text": {"type": "mrkdwn", "text": (briefing_text or "No new breakthroughs detected.")[:2950]},
                    },
                ])
            ],
        }

    @classmethod
    def build_ai_radar_newsletter_card(cls, briefing_text: str) -> List[Dict[str, Any]]:
        return cls.build_ai_radar_newsletter_payload(briefing_text)["attachments"][0]["blocks"]

    @staticmethod
    def build_ai_radar_card(radar_text: str, is_catchup: bool = False) -> List[Dict[str, Any]]:
        blocks = [
            {
                "type": "header",
                "text": {"type": "plain_text", "text": "AI Knowledge Radar", "emoji": False},
            },
        ]
        if is_catchup:
            blocks.append({
                "type": "context",
                "elements": [{"type": "mrkdwn", "text": "Caught up after host wake."}],
            })
        blocks.append({
            "type": "section",
            "text": {"type": "mrkdwn", "text": radar_text or "No new breakthroughs detected."},
        })
        return blocks

    # ------------------------------------------------------------------
    # Interactive Approval & Action Widgets (Zero-Emoji Minimalist)
    # ------------------------------------------------------------------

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
        return [
            {
                "type": "header",
                "text": {"type": "plain_text", "text": "Outreach Approval", "emoji": False},
            },
            {
                "type": "section",
                "fields": [
                    {"type": "mrkdwn", "text": f"*Target*\n{name}"},
                    {"type": "mrkdwn", "text": f"*Role*\n{role} @ {company}"},
                    {"type": "mrkdwn", "text": f"*Email*\n{email or 'N/A'}"},
                    {"type": "mrkdwn", "text": f"*LinkedIn*\n<{linkedin_url}|Profile>" if linkedin_url else "*LinkedIn*\n—"},
                ],
            },
            {
                "type": "section",
                "text": {"type": "mrkdwn", "text": f"*Draft*\n```{draft_message}```"},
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
        ]

    @staticmethod
    def build_morning_briefing_card(briefing: Dict[str, Any]) -> List[Dict[str, Any]]:
        agenda_items = briefing.get("agenda", [])
        deadlines = briefing.get("deadlines", [])
        radar_text = briefing.get("radar", "No updates")
        todos_text = briefing.get("todos", "")

        agenda_text = "\n".join([f"• `{a.get('time_human', a.get('time', ''))}`  {a.get('title')}" for a in agenda_items]) or "No scheduled events."
        deadline_text = "\n".join([
            f"• *{SlackCardBuilder.shorten_course_name(d.get('course'))}* — {d.get('item')} (`{d.get('due_human', d.get('due', ''))}`)"
            for d in deadlines
        ]) or "No upcoming deadlines."

        blocks = [
            {
                "type": "header",
                "text": {"type": "plain_text", "text": "Morning Briefing", "emoji": False},
            },
        ]
        if todos_text:
            blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": f"*Action Items*\n{todos_text}"}})
            blocks.append({"type": "divider"})
        blocks.extend([
            {"type": "section", "text": {"type": "mrkdwn", "text": f"*Schedule*\n{agenda_text}"}},
            {"type": "section", "text": {"type": "mrkdwn", "text": f"*Deadlines*\n{deadline_text}"}},
            {"type": "divider"},
            {"type": "section", "text": {"type": "mrkdwn", "text": f"*AI Radar*\n{radar_text}"}},
        ])
        return blocks

    @staticmethod
    def build_study_timeblocks_card(proposals: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        from src.services.pending_actions import pending_actions

        blocks: List[Dict[str, Any]] = [
            {
                "type": "header",
                "text": {"type": "plain_text", "text": "Proposed Study Timeblocks", "emoji": False},
            },
            {
                "type": "context",
                "elements": [{"type": "mrkdwn", "text": "Open 90-minute gaps ahead of upcoming deliverables. Click Book to add to your Argus calendar."}],
            },
            {"type": "divider"},
        ]

        if not proposals:
            blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": "No open study blocks needed right now."}})
            return blocks

        for prop in proposals[:5]:
            act_key = pending_actions.put("study_block", prop)
            blocks.append({
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": f"*{prop['summary']}*\n`{prop['slot_label']}`  ·  {prop.get('reason', 'CourseWorks prep')}",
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
        """Minimalist feedback actions wired to Langfuse + local telemetry."""
        return {
            "type": "actions",
            "block_id": f"argus_fb_{trace_id[:16]}",
            "elements": [
                {
                    "type": "button",
                    "text": {"type": "plain_text", "text": "Helpful", "emoji": False},
                    "value": trace_id,
                    "action_id": "argus_feedback_up",
                },
                {
                    "type": "button",
                    "text": {"type": "plain_text", "text": "Needs Work", "emoji": False},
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
        """Strict HITL Slack approval card before any outbound email is dispatched."""
        return [
            {
                "type": "header",
                "text": {"type": "plain_text", "text": "Outbound Email — Approval Required", "emoji": False},
            },
            {
                "type": "section",
                "fields": [
                    {"type": "mrkdwn", "text": f"*To*\n{to_email}"},
                    {"type": "mrkdwn", "text": f"*Subject*\n{subject}"},
                ],
            },
            {
                "type": "section",
                "text": {"type": "mrkdwn", "text": f"*Draft*\n```{draft_body[:2400]}```"},
            },
            {
                "type": "context",
                "elements": [{"type": "mrkdwn", "text": "Zero-Trust Gate · Held until you click Approve & Send."}],
            },
            {
                "type": "actions",
                "block_id": f"outbound_email_{action_key}",
                "elements": [
                    {
                        "type": "button",
                        "text": {"type": "plain_text", "text": "Approve & Send", "emoji": False},
                        "style": "primary",
                        "value": action_key,
                        "action_id": "gmail_send_draft",
                    },
                    {
                        "type": "button",
                        "text": {"type": "plain_text", "text": "Discard", "emoji": False},
                        "style": "danger",
                        "value": action_key,
                        "action_id": "gmail_discard_draft",
                    },
                ],
            },
        ]

    @classmethod
    def build_assignment_solve_approval_card(
        cls,
        action_key: str,
        course_name: str,
        assignment_name: str,
        summary_preview: str,
    ) -> List[Dict[str, Any]]:
        """Button-gated confirmation card for solving assignments."""
        return [
            {
                "type": "header",
                "text": {"type": "plain_text", "text": "Assignment Solver — Confirm", "emoji": False},
            },
            {
                "type": "section",
                "fields": [
                    {"type": "mrkdwn", "text": f"*Course*\n{cls.shorten_course_name(course_name, 40)}"},
                    {"type": "mrkdwn", "text": f"*Assignment*\n{assignment_name[:80]}"},
                ],
            },
            {
                "type": "section",
                "text": {"type": "mrkdwn", "text": f"*Scope*\n{summary_preview[:1500]}"},
            },
            {
                "type": "context",
                "elements": [{"type": "mrkdwn", "text": "Click below to generate downloadable PDF, Markdown, and HTML solution documents."}],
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
    def build_linkedin_suggestion_card(suggestion: Dict[str, Any]) -> List[Dict[str, Any]]:
        topic = suggestion.get("topic", "AI Systems")
        draft = suggestion.get("draft", "")
        visual = suggestion.get("visual_recommendation", "")

        return [
            {
                "type": "header",
                "text": {"type": "plain_text", "text": f"LinkedIn Draft — {topic}", "emoji": False},
            },
            {
                "type": "section",
                "text": {"type": "mrkdwn", "text": draft},
            },
            {
                "type": "context",
                "elements": [{"type": "mrkdwn", "text": f"Visual: {visual or 'Clean architecture diagram'}"}],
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

    @staticmethod
    def build_add_task_modal() -> Dict[str, Any]:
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
                        "placeholder": {"type": "plain_text", "text": "e.g. Review FP&A lecture 4 notes"},
                    },
                    "label": {"type": "plain_text", "text": "Task Title"},
                },
                {
                    "type": "input",
                    "block_id": "task_context_block",
                    "element": {
                        "type": "plain_text_input",
                        "action_id": "task_context_input",
                        "placeholder": {"type": "plain_text", "text": "e.g. FP&A, Personal, Recruiting"},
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
                            "text": {"type": "plain_text", "text": "P1 High (48–72h)"},
                            "value": "P1_HIGH",
                        },
                        "options": [
                            {"text": {"type": "plain_text", "text": "P0 Critical (< 24h)"}, "value": "P0_CRITICAL"},
                            {"text": {"type": "plain_text", "text": "P1 High (48–72h)"}, "value": "P1_HIGH"},
                            {"text": {"type": "plain_text", "text": "P2 Upcoming (7 days)"}, "value": "P2_MEDIUM"},
                        ],
                    },
                    "label": {"type": "plain_text", "text": "Priority"},
                },
                {
                    "type": "input",
                    "block_id": "task_notes_block",
                    "element": {
                        "type": "plain_text_input",
                        "action_id": "task_notes_input",
                        "multiline": True,
                        "placeholder": {"type": "plain_text", "text": "Optional notes or link..."},
                    },
                    "label": {"type": "plain_text", "text": "Notes"},
                    "optional": True,
                },
            ],
        }

    # ------------------------------------------------------------------
    # Minimalist App Home Dashboard (Zero Emoji Clutter)
    # ------------------------------------------------------------------

    @classmethod
    def build_app_home_view(
        cls,
        agenda: List[Dict[str, Any]],
        deadlines: List[Dict[str, Any]],
        pipeline_stats: Dict[str, Any],
        active_todos: Optional[List[Dict[str, Any]]] = None,
        completed_todos: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """Minimalist App Home view in Slack (Argus -> Home tab)."""
        agenda_lines = "\n".join([
            f"`{a.get('time_human', a.get('time', ''))}`  {a.get('title')}"
            for a in agenda[:5]
        ]) or "Clear schedule today."
        deadline_lines = "\n".join([
            f"*{cls.shorten_course_name(d.get('course'))}*  ·  {d.get('item')}  `{cls._clean_due_label(d.get('due_human', d.get('due', '')))}`"
            for d in deadlines[:6]
        ]) or "No upcoming deadlines."
        todos = active_todos or []
        completed = completed_todos or []

        blocks: List[Dict[str, Any]] = [
            {
                "type": "header",
                "text": {"type": "plain_text", "text": "Argus  //  Mission Control", "emoji": False},
            },
            {
                "type": "context",
                "elements": [{"type": "mrkdwn", "text": "Operational  ·  Gemini Engine  ·  Logs routed to `#argus-logs`  ·  Dashboard `http://localhost:8000`"}],
            },
            {
                "type": "actions",
                "elements": [
                    {
                        "type": "button",
                        "text": {"type": "plain_text", "text": "New Task", "emoji": False},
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
                        "text": {"type": "plain_text", "text": "Web Dashboard ↗", "emoji": False},
                        "url": "http://localhost:8000",
                    },
                ],
            },
            {"type": "divider"},
            {
                "type": "header",
                "text": {"type": "plain_text", "text": f"Active Tasks ({len(todos)})", "emoji": False},
            },
        ]

        if not todos:
            blocks.append({
                "type": "section",
                "text": {"type": "mrkdwn", "text": "*Zero pending tasks* across CourseWorks, Gmail, and Career."},
            })
        else:
            for idx, t in enumerate(todos[:8], 1):
                hours = t.get("hours_remaining")
                hours_badge = f" · `{hours:.0f}h`" if hours is not None and hours < 72 else ""
                ctx_short = cls.shorten_course_name(t.get("context")) if t.get("context") else ""
                context_str = f"  ·  {ctx_short}" if ctx_short and ctx_short != "General" else ""
                is_p0 = t.get("priority") == "P0_CRITICAL"
                p_label = "P0" if is_p0 else ("P1" if t.get("priority") == "P1_HIGH" else "P2")

                done_btn: Dict[str, Any] = {
                    "type": "button",
                    "text": {"type": "plain_text", "text": "Done", "emoji": False},
                    "value": t["id"],
                    "action_id": "todo_complete_action",
                }
                if is_p0:
                    done_btn["style"] = "primary"

                blocks.append({
                    "type": "section",
                    "text": {
                        "type": "mrkdwn",
                        "text": f"*{t['title']}*{context_str}\n`{p_label}`  {cls._clean_due_label(t.get('due_human', 'No deadline'))}{hours_badge}",
                    },
                    "accessory": done_btn,
                })

        if completed:
            blocks.append({"type": "divider"})
            blocks.append({
                "type": "header",
                "text": {"type": "plain_text", "text": f"Completed ({len(completed)})", "emoji": False},
            })
            for t in completed[:4]:
                blocks.append({
                    "type": "section",
                    "text": {"type": "mrkdwn", "text": f"~{t['title']}~"},
                    "accessory": {
                        "type": "button",
                        "text": {"type": "plain_text", "text": "Undo", "emoji": False},
                        "value": t["id"],
                        "action_id": "todo_uncomplete_action",
                    },
                })

        blocks.extend([
            {"type": "divider"},
            {
                "type": "section",
                "fields": [
                    {"type": "mrkdwn", "text": f"*Today's Schedule*\n{agenda_lines}"},
                    {"type": "mrkdwn", "text": f"*Upcoming Deadlines*\n{deadline_lines}"},
                ],
            },
            {
                "type": "context",
                "elements": [
                    {
                        "type": "mrkdwn",
                        "text": f"Career Pipeline  ·  Total `{pipeline_stats.get('total', 0)}`  ·  Sent `{pipeline_stats.get('sent', 0)}`  ·  Drafts `{pipeline_stats.get('draft', 0)}`",
                    }
                ],
            },
            {"type": "divider"},
            {
                "type": "actions",
                "elements": [
                    {"type": "button", "text": {"type": "plain_text", "text": "Briefing", "emoji": False}, "action_id": "home_briefing_action"},
                    {"type": "button", "text": {"type": "plain_text", "text": "Deadlines", "emoji": False}, "action_id": "home_courseworks_action"},
                    {"type": "button", "text": {"type": "plain_text", "text": "Triage Gmail", "emoji": False}, "action_id": "home_inbox_action"},
                    {"type": "button", "text": {"type": "plain_text", "text": "Swarm Rules", "emoji": False}, "action_id": "home_rules_action"},
                ],
            },
        ])
        return {"type": "home", "blocks": blocks}

    @staticmethod
    def build_calendar_event_card(event: Dict[str, Any]) -> List[Dict[str, Any]]:
        summary = event.get("summary", "New Event")
        start_fmt = event.get("start_formatted", event.get("start", ""))
        end_fmt = event.get("end_formatted", event.get("end", ""))
        location = event.get("location", "")
        description = event.get("description", "")
        html_link = event.get("html_link") or event.get("htmlLink", "")
        cal_name = event.get("calendar_name", "Argus")
        status = event.get("status", "created")

        status_header = "Event Scheduled" if status == "created" else "Already on Calendar"
        time_display = f"{start_fmt} – {end_fmt}" if end_fmt and end_fmt != start_fmt else start_fmt

        fields = [
            {"type": "mrkdwn", "text": f"*When*\n{time_display}"},
            {"type": "mrkdwn", "text": f"*Calendar*\n`{cal_name}`"},
        ]
        if location:
            fields.append({"type": "mrkdwn", "text": f"*Location*\n{location}"})
        fields.append({"type": "mrkdwn", "text": "*Reminders*\n24h & 3h prior"})

        blocks: List[Dict[str, Any]] = [
            {
                "type": "header",
                "text": {"type": "plain_text", "text": status_header, "emoji": False},
            },
            {
                "type": "section",
                "text": {"type": "mrkdwn", "text": f"*{summary}*"},
                "fields": fields,
            },
        ]
        if description:
            blocks.append({"type": "context", "elements": [{"type": "mrkdwn", "text": description[:240]}]})

        action_elements = []
        if html_link:
            action_elements.append({
                "type": "button",
                "text": {"type": "plain_text", "text": "Open Calendar ↗", "emoji": False},
                "url": html_link,
                "action_id": "open_google_calendar",
            })
        action_elements.append({
            "type": "button",
            "text": {"type": "plain_text", "text": "Today's Agenda", "emoji": False},
            "value": "view_agenda",
            "action_id": "home_inbox_action",
        })
        blocks.append({"type": "actions", "elements": action_elements})
        return blocks

    @staticmethod
    def build_calendar_capability_card() -> List[Dict[str, Any]]:
        return [
            {
                "type": "header",
                "text": {"type": "plain_text", "text": "Calendar Scheduling", "emoji": False},
            },
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": (
                        "Schedule events on your *Argus* Google Calendar in natural language:\n"
                        "• `Schedule coffee with Sarah tomorrow at 3pm`\n"
                        "• `Add FP&A study block Sunday 2-4pm`\n"
                        "• `Propose study timeblocks for this week`"
                    ),
                },
            },
            {
                "type": "actions",
                "elements": [
                    {"type": "button", "text": {"type": "plain_text", "text": "Today's Agenda", "emoji": False}, "action_id": "home_inbox_action"},
                    {"type": "button", "text": {"type": "plain_text", "text": "Sync Deadlines", "emoji": False}, "action_id": "home_courseworks_action"},
                ],
            },
        ]

    # ------------------------------------------------------------------
    # Materials Inventory & Universal Minimalist Agent Response Wrapper
    # ------------------------------------------------------------------

    @classmethod
    def build_materials_inventory_payload(cls, display_materials: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
        """Renders indexed CourseWorks Qdrant materials as a clean native Slack table."""
        rows = []
        total_files = 0
        for course, subfolders in sorted(display_materials.items()):
            short_c = cls.shorten_course_name(course, 24)
            for folder, files in sorted(subfolders.items()):
                f_list = sorted(list(files))
                total_files += len(f_list)
                sample = ", ".join(f_list[:3]) + (f" (+{len(f_list) - 3})" if len(f_list) > 3 else "")
                rows.append([short_c, folder, f"{len(f_list)} · {sample}"])

        if not rows:
            return {
                "text": "No indexed CourseWorks materials found.",
                "attachments": [
                    cls.accent_card(cls.COLOR_MUTED, [
                        {"type": "section", "text": {"type": "mrkdwn", "text": "No indexed materials found in Qdrant."}}
                    ])
                ],
            }

        return {
            "text": f"Indexed CourseWorks Materials ({total_files} files)",
            "attachments": [
                cls.accent_card(cls.COLOR_PRIMARY, [
                    {
                        "type": "context",
                        "elements": [{"type": "mrkdwn", "text": f"*Indexed Course Materials*  ·  {total_files} files across {len(display_materials)} course(s)"}],
                    },
                    cls.build_native_table(
                        ["Course", "Folder", "Files"],
                        rows[:20],
                        alignments=["left", "left", "left"],
                        wrap_cols=[False, False, True],
                    ),
                ])
            ],
        }

    @classmethod
    def build_universal_response_payload(
        cls,
        agent_name: str,
        raw_text: str,
        trace_id: Optional[str] = None,
        extra_blocks: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """Wraps ANY conversational / LLM agent response into a sleek, minimalist accent card.

        - Strips decorative emojis and collapses noisy markdown.
        - Converts Markdown pipe tables inside the text into real native Slack `table` widgets.
        - Splits long responses cleanly across Slack section blocks (<= 2900 chars each).
        - Attaches subtle domain label + optional Helpful / Needs Work telemetry actions.
        """
        from src.utils.slack_formatter import SlackFormatter

        agent_styles = {
            "AcademicAgent": ("Academic Co-Pilot", cls.COLOR_PRIMARY),
            "CommsCalendarAgent": ("Calendar & Inbox", cls.COLOR_INFO),
            "CareerOutreachAgent": ("Career & Recruiting", cls.COLOR_ACCENT),
            "AIRadarAgent": ("AI Radar", cls.COLOR_ACCENT),
            "ProjectMentorAgent": ("Systems Mentor", cls.COLOR_SUCCESS),
            "LinkedInContentAgent": ("LinkedIn Content", cls.COLOR_INFO),
            "ArgusWatchdog": ("System Health", cls.COLOR_SUCCESS),
        }
        label, color = agent_styles.get(agent_name, (agent_name or "Argus", cls.COLOR_MUTED))

        # Keep markdown tables intact on first pass so we can promote them to native Slack `table` blocks
        cleaned = SlackFormatter.format_for_slack(raw_text or "", keep_markdown_tables=True)
        lines = cleaned.split("\n")

        blocks: List[Dict[str, Any]] = [
            {
                "type": "context",
                "elements": [{"type": "mrkdwn", "text": f"*{label}*"}],
            }
        ]

        # Walk lines, extracting Markdown pipe tables into native Slack table blocks (at most 1 table per attachment)
        prose_buf: List[str] = []
        has_native_table = False

        def _flush_prose():
            if not prose_buf:
                return
            chunk_text = "\n".join(prose_buf).strip()
            prose_buf.clear()
            if not chunk_text:
                return
            if len(chunk_text) <= 2900:
                blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": chunk_text}})
            else:
                cur = ""
                for para in chunk_text.split("\n\n"):
                    cand = f"{cur}\n\n{para}" if cur else para
                    if len(cand) <= 2850:
                        cur = cand
                    else:
                        if cur:
                            blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": cur}})
                        cur = para[:2850]
                if cur:
                    blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": cur}})

        i = 0
        while i < len(lines):
            line = lines[i]
            if (
                "|" in line
                and i + 1 < len(lines)
                and re.match(r"^\s*\|?[\s:\-|]+\|[\s:\-|]*$", lines[i + 1])
                and "-" in lines[i + 1]
            ):
                table_lines = [line]
                i += 2
                while i < len(lines) and "|" in lines[i] and lines[i].strip():
                    if re.match(r"^\s*\|?[\s:\-|]+\|[\s:\-|]*$", lines[i]) and "-" in lines[i]:
                        i += 1
                        continue
                    table_lines.append(lines[i])
                    i += 1

                parsed_rows = []
                for tl in table_lines:
                    raw_cells = [c.strip() for c in tl.strip().strip("|").split("|")]
                    parsed_rows.append([re.sub(r"[*_`]+", "", c).strip() or "—" for c in raw_cells])

                if len(parsed_rows) >= 2 and not has_native_table and len(parsed_rows[0]) <= 6:
                    _flush_prose()
                    headers = parsed_rows[0]
                    body_rows = parsed_rows[1:]
                    blocks.append(cls.build_native_table(headers, body_rows))
                    has_native_table = True
                else:
                    # Secondary table -> clean aligned monospace fallback
                    prose_buf.append(SlackFormatter._convert_markdown_tables("\n".join([table_lines[0], "|---|"] + table_lines[1:])))
                continue

            prose_buf.append(line)
            i += 1

        _flush_prose()

        if extra_blocks:
            blocks.extend(extra_blocks)

        if trace_id:
            blocks.append(cls.build_feedback_actions_block(trace_id))

        # Fallback plain-text preview for Slack notifications
        plain_fallback = SlackFormatter.format_for_slack(raw_text or "Done.")
        return {
            "text": plain_fallback,
            "attachments": [cls.accent_card(color, blocks)],
        }
