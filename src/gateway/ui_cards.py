import re
from datetime import datetime
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo


class SlackCardBuilder:
    """Next-Gen 2026 Slack Block Kit Widget Builder for Argus.

    Leverages verified native Slack Block Kit primitives:
    - `plan` + `task_card`: Interactive vertical Day Timeline & multi-agent execution traces
      (complete ✓ / in_progress live spinner / pending dot + expandable details & links)
    - `layout` (`rows` -> `items` -> `block`): Multi-column KPI metric strips
    - `carousel` + `card`: Horizontally swipeable interactive cards (Gmail triage, study blocks)
    - `table` with `rich_text` cells: Styled native data tables (bold titles, `code` badges, inline links)
    - `markdown`: Native GitHub-flavored Markdown (headings, lists, code blocks, checklists)
    - `context_actions` + `feedback_buttons`: Sleek native Slack AI thumbs-up/down bar
    """

    COLOR_URGENT = "#EF4444"    # Crimson — due today / P0 / degraded / conflicts
    COLOR_UPCOMING = "#F59E0B"  # Amber — upcoming / reminders / approval required
    COLOR_SUCCESS = "#10B981"   # Emerald — active items / healthy / booked
    COLOR_PRIMARY = "#6366F1"   # Indigo — schedule / academic / solver
    COLOR_ACCENT = "#8B5CF6"    # Violet — AI radar / career
    COLOR_INFO = "#0EA5E9"      # Sky — LinkedIn / calendar / dossiers
    COLOR_MUTED = "#64748B"     # Slate — secondary / actionable / logs

    # ------------------------------------------------------------------
    # Core Primitives: Course/Event Cleaners, Rich Cells, Tables, KPI Layouts
    # ------------------------------------------------------------------

    @staticmethod
    def shorten_course_name(raw_course: Optional[str], max_len: int = 22) -> str:
        """Condenses verbose CourseWorks course names into clean, scannable labels."""
        if not raw_course:
            return "General"
        c = str(raw_course).strip()
        low = c.lower()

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
        from src.utils.slack_formatter import SlackFormatter
        s = SlackFormatter.strip_decorative_emojis(str(val or ""))
        s = " ".join(s.split()).strip()
        if not s:
            return "—"
        if len(s) > max_len:
            return s[: max_len - 1].rstrip() + "…"
        return s

    @classmethod
    def _rt_cell(
        cls,
        text: Any,
        bold: bool = False,
        code: bool = False,
        italic: bool = False,
        url: str = "",
        max_len: int = 84,
    ) -> Dict[str, Any]:
        """Creates a styled `rich_text` cell for native Slack `table` blocks."""
        clean = cls._clean_cell(text, max_len=max_len)
        style: Dict[str, bool] = {}
        if bold:
            style["bold"] = True
        if code:
            style["code"] = True
        if italic:
            style["italic"] = True

        if url and url.startswith(("http://", "https://")):
            elem: Dict[str, Any] = {"type": "link", "url": url, "text": clean}
            if style:
                elem["style"] = style
        else:
            elem = {"type": "text", "text": clean}
            if style:
                elem["style"] = style

        return {
            "type": "rich_text",
            "elements": [{"type": "rich_text_section", "elements": [elem]}],
        }

    @classmethod
    def build_native_table(
        cls,
        headers: List[str],
        rows: List[List[Any]],
        alignments: Optional[List[str]] = None,
        wrap_cols: Optional[List[bool]] = None,
    ) -> Dict[str, Any]:
        """Builds a native Slack `table` block supporting both raw_text and pre-built rich_text cells."""
        num_cols = len(headers)
        col_settings = []
        for idx in range(num_cols):
            align = alignments[idx] if (alignments and idx < len(alignments)) else "left"
            is_wrapped = wrap_cols[idx] if (wrap_cols and idx < len(wrap_cols)) else (idx == 0)
            col_settings.append({"align": align, "is_wrapped": is_wrapped})

        table_rows: List[List[Dict[str, Any]]] = [
            [{"type": "raw_text", "text": cls._clean_cell(h, 40)} for h in headers]
        ]
        for r in rows[:25]:
            padded = list(r[:num_cols]) + ["—"] * max(0, num_cols - len(r))
            formatted_row = []
            for cell in padded:
                if isinstance(cell, dict) and cell.get("type") in ("rich_text", "raw_text"):
                    formatted_row.append(cell)
                else:
                    formatted_row.append({"type": "raw_text", "text": cls._clean_cell(cell, 90)})
            table_rows.append(formatted_row)

        return {
            "type": "table",
            "column_settings": col_settings,
            "rows": table_rows,
        }

    @staticmethod
    def build_kpi_layout(label: str, metrics: List[tuple]) -> Dict[str, Any]:
        """Builds a native Slack multi-column `layout` KPI strip: [(title, value), ...]."""
        items = []
        for k, v in metrics[:4]:
            items.append({
                "block": {
                    "type": "section",
                    "text": {"type": "mrkdwn", "text": f"_{k}_\n*{v}*"},
                }
            })
        return {
            "type": "layout",
            "label": label,
            "rows": [{"items": items}],
        }

    @staticmethod
    def accent_card(color: str, blocks: List[Dict[str, Any]], fallback: str = "Argus") -> Dict[str, Any]:
        """Wraps Block Kit blocks inside a colored left-border Slack attachment."""
        return {"color": color, "fallback": fallback, "blocks": blocks}

    @staticmethod
    def post_payload(
        client: Any,
        channel: str,
        payload: Dict[str, Any],
        thread_ts: Optional[str] = None,
    ) -> Any:
        """Posts a structured payload (`text`, optional `blocks`, optional `attachments`) cleanly to Slack."""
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

    @classmethod
    def clean_event_title(cls, raw_title: Optional[str], calendar_name: str = "") -> tuple:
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

        # Clean Columbia course-registration calendar format: "MECE4611E · Section 001 · ROBOTICS STUDIO"
        m_reg = re.match(r"^[A-Z]{4}\d{4}[A-Z]?(?:\s*\(Waitlisted\))?\s*[·\-]\s*Section\s*\d+\s*[·\-]\s*(.+)$", s, flags=re.IGNORECASE)
        if m_reg:
            raw_cname = m_reg.group(1).strip()
            s = raw_cname.title() if raw_cname.isupper() else raw_cname
            context = "Class"

        # Strip trailing "| Partiful" or "| Luma" (preserved as context)
        m_feed = re.search(r"\s*\|\s*(Partiful|Luma)\s*$", s, flags=re.IGNORECASE)
        if m_feed:
            if not context:
                context = m_feed.group(1).title()
            s = s[: m_feed.start()].strip()

        low = s.lower()
        if low.startswith(("due:", "quiz:", "reading:", "assignment:", "homework:")):
            is_deadline = True
            s = re.sub(r"^(?:due|reading):\s*", "", s, flags=re.IGNORECASE).strip()

        s = re.sub(r"\s*\([A-Z]{3,}[A-Z0-9_]*\d{3,}.*$", "", s).strip()
        s = re.sub(r"\s+", " ", s).strip(" -–—:")
        if not context:
            cal_clean = (calendar_name or "").strip()
            if cal_clean and cal_clean.lower() not in {"argus", "primary"}:
                context = "Class" if "class" in cal_clean.lower() else cal_clean[:20]
            else:
                context = "Personal"
        return (s or "Event", context, is_deadline)

    @staticmethod
    def _parse_local_dt(val: str) -> Optional[datetime]:
        if not val:
            return None
        tz = ZoneInfo("America/New_York")
        try:
            if "T" not in val and len(val) == 10:
                d = datetime.strptime(val, "%Y-%m-%d")
                return datetime(d.year, d.month, d.day, 0, 0, 0, tzinfo=tz)
            dt = datetime.fromisoformat(val.replace("Z", "+00:00"))
            return dt.replace(tzinfo=tz) if dt.tzinfo is None else dt.astimezone(tz)
        except Exception:
            return None

    @classmethod
    def format_event_time(cls, ev: Dict[str, Any]) -> tuple:
        """Returns (sort_timestamp_float, clean_12h_range_str) in America/New_York local time."""
        start_raw = str(ev.get("start") or "")
        end_raw = str(ev.get("end") or "")
        st = cls._parse_local_dt(start_raw)
        et = cls._parse_local_dt(end_raw)

        # Handle all-day events (YYYY-MM-DD with no T)
        if start_raw and "T" not in start_raw and st:
            return (st.timestamp(), "All Day")

        if st and et:
            st_ampm = st.strftime("%p")
            et_ampm = et.strftime("%p")
            st_hm = st.strftime("%I:%M").lstrip("0")
            et_hm = et.strftime("%I:%M").lstrip("0")
            label = f"{st_hm} – {et_hm} {et_ampm}" if st_ampm == et_ampm else f"{st_hm} {st_ampm} – {et_hm} {et_ampm}"
            return (st.timestamp(), label)
        if st:
            return (st.timestamp(), st.strftime("%I:%M %p").lstrip("0"))
        th = str(ev.get("time_human") or ev.get("time") or "All Day")
        return (float("inf"), th)

    @staticmethod
    def clean_location(ev: Dict[str, Any]) -> tuple:
        """Returns (short_location_label, video_url_or_empty). Never outputs '(No location)'."""
        raw_loc = str(ev.get("location") or "").strip()
        meet_link = str(ev.get("meet_link") or "").strip()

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

    @staticmethod
    def _is_due_today(due_label: str) -> bool:
        low = (due_label or "").lower()
        return any(k in low for k in ["today", "overdue", "due now", "in ", "0d"])

    @staticmethod
    def _clean_due_label(due_label: str) -> str:
        s = (due_label or "TBD").strip()
        return s.replace("Today at ", "Today · ").replace("Tomorrow at ", "Tomorrow · ")

    # ------------------------------------------------------------------
    # 1. Interactive Day Timeline Agenda (`layout` KPI + `plan` Timeline)
    # ------------------------------------------------------------------

    @classmethod
    def _enrich_events(cls, agenda_items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        tz = ZoneInfo("America/New_York")
        now_dt = datetime.now(tz)
        enriched = []
        seen_deadlines = set()
        for idx, ev in enumerate(agenda_items):
            sort_ts, time_lbl = cls.format_event_time(ev)
            st = cls._parse_local_dt(str(ev.get("start") or ""))
            et = cls._parse_local_dt(str(ev.get("end") or ""))
            title, ctx_short, is_dl = cls.clean_event_title(
                ev.get("title") or ev.get("summary") or "Event",
                calendar_name=ev.get("calendar_name", ""),
            )
            loc_lbl, video_url = cls.clean_location(ev)

            if is_dl:
                dedup_k = (title.lower().replace("quiz: ", ""), ctx_short.lower())
                if dedup_k in seen_deadlines:
                    continue
                seen_deadlines.add(dedup_k)

            # Determine live timeline status: complete (past) / in_progress (now) / pending (upcoming)
            if st and et:
                if et < now_dt:
                    tl_status = "complete"
                elif st <= now_dt <= et:
                    tl_status = "in_progress"
                else:
                    tl_status = "pending"
            elif st:
                tl_status = "complete" if st < now_dt else "pending"
            else:
                tl_status = "pending"

            enriched.append({
                "id": f"ev_{idx}",
                "sort_ts": sort_ts,
                "start_dt": st,
                "end_dt": et,
                "time_lbl": time_lbl,
                "title": title,
                "context": ctx_short,
                "is_deadline": is_dl,
                "loc_lbl": loc_lbl,
                "video_url": video_url,
                "tl_status": tl_status,
            })

        enriched.sort(key=lambda x: (x["sort_ts"], x["title"]))
        return enriched

    @classmethod
    def _build_timeline_plan_block(
        cls,
        enriched: List[Dict[str, Any]],
        date_label: str,
        multi_day: bool = False,
    ) -> Dict[str, Any]:
        """Builds Slack's native `plan` vertical Timeline block with live past/now/upcoming status."""
        tasks = []
        for e in enriched[:18]:
            day_prefix = ""
            if multi_day and e.get("start_dt"):
                day_prefix = e["start_dt"].strftime("%a %b %d · ")
            if e["is_deadline"]:
                if "–" in e["time_lbl"]:
                    st_p, en_p = [p.strip() for p in e["time_lbl"].split("–", 1)]
                    ap_m = re.search(r"\b(AM|PM)\b", en_p)
                    t_show = f"{st_p} {ap_m.group(1)}" if (ap_m and not any(x in st_p for x in ("AM", "PM"))) else st_p
                else:
                    t_show = e["time_lbl"]
                node_title = f"{day_prefix}{t_show}  ·  Due: {e['title']}"
            else:
                node_title = f"{day_prefix}{e['time_lbl']}  ·  {e['title']}"

            detail_elems: List[Dict[str, Any]] = [
                {"type": "text", "text": e["context"], "style": {"bold": True}}
            ]
            if e["loc_lbl"] and e["loc_lbl"] != "—":
                detail_elems.append({"type": "text", "text": "  ·  "})
                if e["video_url"]:
                    detail_elems.append({"type": "link", "url": e["video_url"], "text": f"Join {e['loc_lbl']}"})
                else:
                    detail_elems.append({"type": "text", "text": e["loc_lbl"]})
            elif e["video_url"]:
                detail_elems.append({"type": "text", "text": "  ·  "})
                detail_elems.append({"type": "link", "url": e["video_url"], "text": "Join Link"})

            if e["tl_status"] == "in_progress":
                detail_elems.append({"type": "text", "text": "  ·  "})
                detail_elems.append({"type": "text", "text": "LIVE NOW", "style": {"code": True}})

            tasks.append({
                "task_id": e["id"],
                "title": node_title[:120],
                "status": e["tl_status"],
                "details": {
                    "type": "rich_text",
                    "elements": [{"type": "rich_text_section", "elements": detail_elems}],
                },
            })

        return {
            "type": "plan",
            "title": f"{'Schedule Timeline' if multi_day else 'Day Timeline'} — {date_label}",
            "tasks": tasks,
        }

    @classmethod
    def _filter_real_conflicts(cls, conflicts_data: Optional[Dict[str, Any]]) -> List[List[Any]]:
        if not conflicts_data:
            return []
        conf_rows = []
        seen = set()
        for c in conflicts_data.get("conflicts", []):
            ta, _, dla = cls.clean_event_title(c.get("event_a", ""))
            tb, _, dlb = cls.clean_event_title(c.get("event_b", ""))
            if dla or dlb:
                continue
            pk = tuple(sorted([ta.lower(), tb.lower()]))
            if pk in seen:
                continue
            seen.add(pk)
            conf_rows.append([
                cls._rt_cell("Overlap", code=True),
                cls._rt_cell(f"{ta}  /  {tb}", bold=True),
                cls._rt_cell(f"{c.get('overlap_minutes', 0):.0f}m", code=True),
            ])
        for t in conflicts_data.get("tight_turnarounds", []):
            ta, _, dla = cls.clean_event_title(t.get("from_event", ""))
            tb, _, dlb = cls.clean_event_title(t.get("to_event", ""))
            if dla or dlb:
                continue
            conf_rows.append([
                cls._rt_cell("Tight", code=True),
                cls._rt_cell(f"{ta} → {tb}", bold=True),
                cls._rt_cell(f"{t.get('buffer_minutes', 0):.0f}m", code=True),
            ])
        return conf_rows

    @classmethod
    def _build_schedule_cards(
        cls,
        enriched: List[Dict[str, Any]],
        date_label: str,
        due_header_label: str = "Due Today",
        multi_day: bool = False,
    ) -> List[Dict[str, Any]]:
        """Builds sleek color-accented rich_text native Slack tables (Schedule Indigo + Due Amber) with zero fake loading spinners."""
        meetings = [e for e in enriched if not e["is_deadline"]]
        reminders = [e for e in enriched if e["is_deadline"]]
        attachments: List[Dict[str, Any]] = []

        # 1. Meetings & Classes Table (Indigo)
        if meetings:
            rows = []
            join_buttons = []
            for m in meetings[:14]:
                day_prefix = f"{m['start_dt'].strftime('%a %b %d')} · " if (multi_day and m.get("start_dt")) else ""
                status_tag = " (Live)" if m["tl_status"] == "in_progress" else ""
                time_cell = cls._rt_cell(f"{day_prefix}{m['time_lbl']}{status_tag}", code=True, max_len=34)
                event_cell = cls._rt_cell(m["title"], bold=True, max_len=64)
                right_txt = m["loc_lbl"] if m["loc_lbl"] != "—" else m["context"]
                loc_cell = cls._rt_cell(right_txt, url=m["video_url"] if m["loc_lbl"] != "—" else "", max_len=24)
                rows.append([time_cell, event_cell, loc_cell])
                if m["video_url"] and len(join_buttons) < 3:
                    join_buttons.append({
                        "type": "button",
                        "text": {"type": "plain_text", "text": f"Join {m['title'][:18]} ↗", "emoji": False},
                        "url": m["video_url"],
                    })

            meet_blocks: List[Dict[str, Any]] = [
                {"type": "context", "elements": [{"type": "mrkdwn", "text": f"*Schedule*  ·  {date_label}  ·  {len(meetings)} session{'s' if len(meetings) != 1 else ''}"}]},
                cls.build_native_table(["Time", "Event", "Location / Course"], rows, ["left", "left", "right"], [False, True, False]),
            ]
            if join_buttons:
                meet_blocks.append({"type": "actions", "elements": join_buttons})
            attachments.append(cls.accent_card(cls.COLOR_PRIMARY, meet_blocks, fallback=f"Schedule — {date_label}"))
        elif not reminders:
            attachments.append(cls.accent_card(
                cls.COLOR_SUCCESS,
                [{"type": "section", "text": {"type": "mrkdwn", "text": f"*Clear Schedule* — Nothing booked for {date_label}."}}],
                fallback=f"Clear schedule for {date_label}",
            ))

        # 2. Due Reminders & Deliverables on Calendar (Amber)
        if reminders:
            rem_rows = []
            for r in reminders[:12]:
                day_prefix = f"{r['start_dt'].strftime('%a %b %d')} · " if (multi_day and r.get("start_dt")) else ""
                if "–" in r["time_lbl"]:
                    st_p, en_p = [p.strip() for p in r["time_lbl"].split("–", 1)]
                    ap_m = re.search(r"\b(AM|PM)\b", en_p)
                    t_show = f"{st_p} {ap_m.group(1)}" if (ap_m and not any(x in st_p for x in ("AM", "PM"))) else st_p
                else:
                    t_show = r["time_lbl"]
                rem_rows.append([
                    cls._rt_cell(r["title"], bold=True, max_len=64),
                    cls._rt_cell(r["context"], max_len=24),
                    cls._rt_cell(f"{day_prefix}{t_show}", code=True, max_len=24),
                ])
            attachments.append(cls.accent_card(
                cls.COLOR_UPCOMING,
                [
                    {"type": "context", "elements": [{"type": "mrkdwn", "text": f"*{due_header_label}*  ·  {len(rem_rows)} item{'s' if len(rem_rows) != 1 else ''}"}]},
                    cls.build_native_table(["Deliverable", "Course", "Time"], rem_rows, ["left", "left", "right"], [True, False, False]),
                ],
                fallback=f"{due_header_label} ({len(rem_rows)})",
            ))

        return attachments

    @classmethod
    def build_agenda_payload(
        cls,
        agenda_items: List[Dict[str, Any]],
        conflicts_data: Optional[Dict[str, Any]] = None,
        title: Optional[str] = None,
        target_date: Any = None,
        days: int = 1,
    ) -> Dict[str, Any]:
        """Builds the Minimalist Agenda Dashboard (`layout` KPI strip + color-accented `rich_text` native tables)."""
        from datetime import timedelta
        tz = ZoneInfo("America/New_York")
        now_local = datetime.now(tz)
        if target_date is None:
            d_obj = now_local.date()
        elif isinstance(target_date, datetime):
            d_obj = target_date.date()
        else:
            d_obj = target_date

        span_days = max(1, int(days or 1))
        if span_days > 1:
            end_d = d_obj + timedelta(days=span_days - 1)
            current_date_str = f"{d_obj.strftime('%b %d')} – {end_d.strftime('%b %d')}"
            due_kpi_lbl = "Due in Range"
        else:
            current_date_str = d_obj.strftime("%A, %b %d")
            due_kpi_lbl = "Due Today" if d_obj == now_local.date() else f"Due {d_obj.strftime('%b %d')}"
        hdr = title or f"Agenda — {current_date_str}"

        enriched = cls._enrich_events(agenda_items)
        meetings = [e for e in enriched if not e["is_deadline"]]
        reminders = [e for e in enriched if e["is_deadline"]]
        conf_rows = cls._filter_real_conflicts(conflicts_data)

        top_blocks: List[Dict[str, Any]] = [
            {"type": "header", "text": {"type": "plain_text", "text": hdr, "emoji": False}},
            cls.build_kpi_layout(
                hdr,
                [
                    ("Sessions", str(len(meetings))),
                    (due_kpi_lbl, str(len(reminders))),
                    ("Conflicts", "None" if not conf_rows else str(len(conf_rows))),
                ],
            ),
        ]

        attachments = cls._build_schedule_cards(
            enriched,
            date_label=current_date_str,
            due_header_label=due_kpi_lbl,
            multi_day=(span_days > 1),
        )

        if conf_rows:
            attachments.append(cls.accent_card(
                cls.COLOR_URGENT,
                [
                    {"type": "context", "elements": [{"type": "mrkdwn", "text": f"*Schedule Alerts*  ·  {len(conf_rows)} conflict(s)"}]},
                    cls.build_native_table(["Type", "Events", "Window"], conf_rows[:6], ["left", "left", "right"], [False, True, False]),
                ],
                fallback=f"{len(conf_rows)} schedule conflict(s)",
            ))

        return {
            "text": f"{hdr} ({len(meetings)} sessions, {len(reminders)} due)",
            "blocks": top_blocks,
            "attachments": attachments or None,
        }

    # ------------------------------------------------------------------
    # 2. Morning Calendar & Priority Inbox (`layout` + rich tables + `carousel`)
    # ------------------------------------------------------------------

    @classmethod
    def build_calendar_morning_payload(
        cls,
        agenda_items: List[Dict[str, Any]],
        inbox_triage: Optional[Dict[str, Any]] = None,
        conflicts_data: Optional[Dict[str, Any]] = None,
        is_catchup: bool = False,
    ) -> Dict[str, Any]:
        """Minimalist Morning Brief combining `layout` KPI strip + `rich_text` Schedule Tables + swipeable Inbox `carousel`."""
        tz = ZoneInfo("America/New_York")
        current_date_str = datetime.now(tz).strftime("%A, %b %d")
        enriched = cls._enrich_events(agenda_items)
        meetings = [e for e in enriched if not e["is_deadline"]]
        priority = (inbox_triage or {}).get("priority", [])
        actionable = (inbox_triage or {}).get("actionable", [])
        muted_count = (inbox_triage or {}).get("muted_count", 0)
        total_unread = (inbox_triage or {}).get("total_unread", 0)
        conf_rows = cls._filter_real_conflicts(conflicts_data)

        top_blocks: List[Dict[str, Any]] = [
            {"type": "header", "text": {"type": "plain_text", "text": f"Daily Brief — {current_date_str}", "emoji": False}},
            cls.build_kpi_layout(
                f"Daily Brief — {current_date_str}",
                [
                    ("Sessions", str(len(meetings))),
                    ("Priority Mail", str(len(priority))),
                    ("Muted", str(muted_count)),
                ],
            ),
        ]
        if is_catchup:
            top_blocks.append({
                "type": "context",
                "elements": [{"type": "mrkdwn", "text": "Caught up automatically after host wake."}],
            })

        attachments: List[Dict[str, Any]] = cls._build_schedule_cards(
            enriched,
            date_label=current_date_str,
            due_header_label="Due Today",
            multi_day=False,
        )

        # Swipeable Carousel of Priority Inbox Cards!
        if priority:
            from src.services.pending_actions import pending_actions
            carousel_cards = []
            for m in priority[:5]:
                sender = cls._clean_cell(m.get("from", "Unknown"), 45)
                subj = cls._clean_cell(m.get("subject", "No Subject"), 65)
                date_lbl = m.get("date", "")
                reply = (m.get("suggested_reply") or "").strip()
                snip = (m.get("snippet") or "").strip()

                act_key = pending_actions.put(
                    "gmail_triage",
                    {
                        "message_id": m.get("id", ""),
                        "thread_id": m.get("thread_id", ""),
                        "from": m.get("from", "Unknown"),
                        "subject": m.get("subject", "No Subject"),
                        "draft_text": reply,
                    },
                )
                actions = []
                if reply:
                    actions.append({
                        "type": "button",
                        "text": {"type": "plain_text", "text": "Approve & Send", "emoji": False},
                        "style": "primary",
                        "value": act_key,
                        "action_id": "gmail_send_draft",
                    })
                actions.extend([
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

                body_txt = f"Draft: {reply[:240]}" if reply else (snip[:220] or "Requires review.")
                carousel_cards.append({
                    "type": "card",
                    "title": {"type": "plain_text", "text": sender[:60], "emoji": False},
                    "subtitle": {"type": "plain_text", "text": (f"{subj} · {date_lbl}" if date_lbl else subj)[:80], "emoji": False},
                    "body": {"type": "plain_text", "text": body_txt[:280], "emoji": False},
                    "actions": actions,
                })

            top_blocks.append({"type": "context", "elements": [{"type": "mrkdwn", "text": f"*Priority Inbox*  ·  Swipe cards ({len(carousel_cards)})"}]})
            top_blocks.append({"type": "carousel", "elements": carousel_cards})

        if conf_rows:
            attachments.append(cls.accent_card(
                cls.COLOR_URGENT,
                [
                    {"type": "context", "elements": [{"type": "mrkdwn", "text": f"*Schedule Alerts*  ·  {len(conf_rows)} conflict(s)"}]},
                    cls.build_native_table(["Type", "Events", "Window"], conf_rows[:6], ["left", "left", "right"], [False, True, False]),
                ],
                fallback="Schedule Conflicts",
            ))

        if inbox_triage:
            if actionable:
                act_rows = [
                    [cls._rt_cell(m.get("from", "Unknown"), bold=True, max_len=28), cls._rt_cell(m.get("subject", "No Subject"), max_len=55), cls._rt_cell(m.get("date", "—"), code=True, max_len=18)]
                    for m in actionable[:6]
                ]
                attachments.append(cls.accent_card(
                    cls.COLOR_MUTED,
                    [
                        {"type": "context", "elements": [{"type": "mrkdwn", "text": f"*Actionable Unread*  ·  {len(actionable)} items  ·  {muted_count} muted of {total_unread} scanned"}]},
                        cls.build_native_table(["From", "Subject", "Date"], act_rows, ["left", "left", "right"], [False, True, False]),
                    ],
                    fallback="Actionable Unread",
                ))
            elif not priority:
                attachments.append(cls.accent_card(
                    cls.COLOR_SUCCESS,
                    [{"type": "context", "elements": [{"type": "mrkdwn", "text": f"*Inbox Zero*  ·  {muted_count} newsletters muted · {total_unread} scanned"}]}],
                    fallback="Inbox Zero",
                ))

        return {
            "text": f"Daily Brief — {current_date_str}",
            "blocks": top_blocks,
            "attachments": attachments or None,
        }

    @classmethod
    def build_calendar_morning_card(
        cls,
        agenda_items: List[Dict[str, Any]],
        inbox_triage: Optional[Dict[str, Any]] = None,
        conflicts_data: Optional[Dict[str, Any]] = None,
        is_catchup: bool = False,
    ) -> List[Dict[str, Any]]:
        payload = cls.build_calendar_morning_payload(agenda_items, inbox_triage, conflicts_data, is_catchup)
        return payload.get("blocks", [])

    # ------------------------------------------------------------------
    # 3. Academic Deadlines (`layout` KPI + Rich-Text Native Tables)
    # ------------------------------------------------------------------

    @classmethod
    def build_deadline_scan_payload(
        cls,
        deadlines: List[Dict[str, Any]],
        pending_todos: Optional[List[Dict[str, Any]]] = None,
        title: str = "Priority & Deadline Brief",
        is_catchup: bool = False,
    ) -> Dict[str, Any]:
        """Minimalist grouped native-table dashboard with `layout` KPI strip and `rich_text` cells."""
        urgent_rows: List[List[Any]] = []
        upcoming_rows: List[List[Any]] = []
        for d in deadlines[:14]:
            course = cls.shorten_course_name(d.get("course", ""))
            item = d.get("item") or d.get("title") or "Deliverable"
            url = d.get("url") or ""
            due_str = cls._clean_due_label(d.get("due_human") or d.get("due") or "TBD")
            row = [
                cls._rt_cell(item, bold=True, url=url, max_len=65),
                cls._rt_cell(course, max_len=24),
                cls._rt_cell(due_str, code=True, max_len=26),
            ]
            if cls._is_due_today(due_str):
                urgent_rows.append(row)
            else:
                upcoming_rows.append(row)

        kpis = [("Due Today", str(len(urgent_rows))), ("Upcoming", str(len(upcoming_rows)))]
        if pending_todos is not None:
            kpis.append(("Open Tasks", str(len(pending_todos))))

        top_blocks: List[Dict[str, Any]] = [cls.build_kpi_layout(title, kpis)]
        if is_catchup:
            top_blocks.append({"type": "context", "elements": [{"type": "mrkdwn", "text": "Caught up after host wake."}]})

        attachments: List[Dict[str, Any]] = []
        if urgent_rows:
            attachments.append(cls.accent_card(
                cls.COLOR_URGENT,
                [
                    {"type": "context", "elements": [{"type": "mrkdwn", "text": f"*Due Today*  ·  {len(urgent_rows)} item{'s' if len(urgent_rows) != 1 else ''}"}]},
                    cls.build_native_table(["Deliverable", "Course", "Due"], urgent_rows[:8], ["left", "left", "right"], [True, False, False]),
                ],
                fallback=f"Due Today ({len(urgent_rows)})",
            ))

        if upcoming_rows:
            attachments.append(cls.accent_card(
                cls.COLOR_UPCOMING,
                [
                    {"type": "context", "elements": [{"type": "mrkdwn", "text": f"*Upcoming*  ·  {len(upcoming_rows)} item{'s' if len(upcoming_rows) != 1 else ''}"}]},
                    cls.build_native_table(["Deliverable", "Course", "Due"], upcoming_rows[:8], ["left", "left", "right"], [True, False, False]),
                ],
                fallback=f"Upcoming ({len(upcoming_rows)})",
            ))

        if not urgent_rows and not upcoming_rows:
            attachments.append(cls.accent_card(
                cls.COLOR_SUCCESS,
                [{"type": "section", "text": {"type": "mrkdwn", "text": "*All Clear* — No academic deadlines due in this window."}}],
                fallback="All Clear",
            ))

        if pending_todos:
            todo_rows = []
            for t in pending_todos[:6]:
                cat = (t.get("category") or "Task").replace("_", " ").title()
                prio_raw = t.get("priority", "P2_MEDIUM")
                prio = "P0" if "P0" in prio_raw else ("P1" if "P1" in prio_raw else "P2")
                due_lbl = cls._clean_due_label(t.get("due_human") or "—")
                todo_rows.append([
                    cls._rt_cell(t.get("title", "Task"), bold=True, url=t.get("url", ""), max_len=60),
                    cls._rt_cell(cat, max_len=18),
                    cls._rt_cell(f"{prio} · {due_lbl}", code=True, max_len=24),
                ])

            attachments.append(cls.accent_card(
                cls.COLOR_SUCCESS,
                [
                    {"type": "context", "elements": [{"type": "mrkdwn", "text": f"*Active Action Items*  ·  Top {len(todo_rows)} of {len(pending_todos)}"}]},
                    cls.build_native_table(["Task", "Category", "Priority"], todo_rows, ["left", "left", "right"], [True, False, False]),
                    {
                        "type": "actions",
                        "elements": [
                            {"type": "button", "text": {"type": "plain_text", "text": "Sync Now", "emoji": False}, "action_id": "todo_sync_action"},
                            {"type": "button", "text": {"type": "plain_text", "text": "Mission Control ↗", "emoji": False}, "url": "http://localhost:8000"},
                        ],
                    },
                ],
                fallback=f"Active Action Items ({len(pending_todos)})",
            ))

        return {
            "text": f"{title} ({len(deadlines)} deadlines)",
            "blocks": top_blocks,
            "attachments": attachments,
        }

    @classmethod
    def build_academic_morning_payload(
        cls,
        deadlines: List[Dict[str, Any]],
        pending_todos: Optional[List[Dict[str, Any]]] = None,
        is_catchup: bool = False,
    ) -> Dict[str, Any]:
        return cls.build_deadline_scan_payload(deadlines, pending_todos, title="Academic Daily Digest", is_catchup=is_catchup)

    @classmethod
    def build_academic_morning_card(cls, deadlines: List[Dict[str, Any]], todos_text: str = "", is_catchup: bool = False) -> List[Dict[str, Any]]:
        payload = cls.build_deadline_scan_payload(deadlines, None, title="Academic Daily Digest", is_catchup=is_catchup)
        return payload.get("blocks", [])

    # ------------------------------------------------------------------
    # 4. Swipeable Study Timeblocks Carousel (`carousel` + `card`)
    # ------------------------------------------------------------------

    @classmethod
    def build_study_timeblocks_card(cls, proposals: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Builds a swipeable Slack `carousel` of interactive 90-min deep-work `card`s."""
        from src.services.pending_actions import pending_actions

        blocks: List[Dict[str, Any]] = [
            cls.build_kpi_layout(
                "Proposed Study Timeblocks",
                [("Open Slots", str(len(proposals))), ("Block Length", "90 min"), ("Target Cal", "Argus")],
            )
        ]

        if not proposals:
            blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": "No open study blocks needed right now."}})
            return blocks

        cards = []
        for prop in proposals[:5]:
            act_key = pending_actions.put("study_block", prop)
            cards.append({
                "type": "card",
                "title": {"type": "plain_text", "text": cls._clean_cell(prop.get("summary", "Study Block"), 60), "emoji": False},
                "subtitle": {"type": "plain_text", "text": cls._clean_cell(prop.get("slot_label", "90m Slot"), 60), "emoji": False},
                "body": {"type": "plain_text", "text": cls._clean_cell(prop.get("reason", "Upcoming CourseWorks deliverable"), 180), "emoji": False},
                "actions": [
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

        blocks.append({"type": "carousel", "elements": cards})
        return blocks

    # ------------------------------------------------------------------
    # 5. Native Feedback Bar (`context_actions` + `feedback_buttons`)
    # ------------------------------------------------------------------

    @staticmethod
    def build_feedback_actions_block(trace_id: str) -> Dict[str, Any]:
        """Slack's native compact AI feedback bar wired to Langfuse + local telemetry."""
        return {
            "type": "context_actions",
            "block_id": f"argus_fb_{trace_id[:16]}",
            "elements": [
                {
                    "type": "feedback_buttons",
                    "action_id": "argus_feedback",
                    "positive_button": {
                        "text": {"type": "plain_text", "text": "Helpful"},
                        "value": f"up:{trace_id}",
                    },
                    "negative_button": {
                        "text": {"type": "plain_text", "text": "Needs Work"},
                        "value": f"down:{trace_id}",
                    },
                }
            ],
        }

    # ------------------------------------------------------------------
    # 6. Career, System Health, Multi-Agent Plan, AI Radar & Content
    # ------------------------------------------------------------------

    @classmethod
    def build_career_followups_payload(cls, followups: List[Dict[str, Any]]) -> Dict[str, Any]:
        rows = [
            [
                cls._rt_cell(f.get("name", "Contact"), bold=True, url=f.get("linkedin_url", "")),
                cls._rt_cell(f.get("company", "—")),
                cls._rt_cell(f.get("status", "Pending"), code=True),
            ]
            for f in followups[:8]
        ]
        return {
            "text": f"Career Follow-ups ({len(followups)})",
            "attachments": [
                cls.accent_card(
                    cls.COLOR_ACCENT,
                    [
                        {"type": "context", "elements": [{"type": "mrkdwn", "text": f"*Career Follow-ups*  ·  {len(followups)} pending"}]},
                        cls.build_native_table(["Contact", "Company", "Status"], rows, ["left", "left", "right"], [True, False, False]),
                    ],
                    fallback=f"Career Follow-ups ({len(followups)})",
                )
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
            rows.append([
                cls._rt_cell(c.get("service", "Service"), bold=True, max_len=24),
                cls._rt_cell(st, code=True, max_len=10),
                cls._rt_cell(c.get("detail", "—"), max_len=72),
            ])

        kpis = [("Services", f"{report.get('healthy_count', 0)}/{report.get('total_count', 0)} {status_label}")]
        if telemetry_summary:
            kpis.append(("Avg Latency", f"{telemetry_summary.get('avg_latency_ms', 0)}ms"))
            kpis.append(("Failover", f"{telemetry_summary.get('fallback_rate_pct', 0)}%"))

        top_blocks: List[Dict[str, Any]] = [cls.build_kpi_layout("System Health", kpis)]
        att_blocks: List[Dict[str, Any]] = [
            cls.build_native_table(["Service", "State", "Detail"], rows, ["left", "center", "left"], [False, False, True])
        ]

        return {
            "text": f"System Health: {status_label} ({report.get('healthy_count', 0)}/{report.get('total_count', 0)})",
            "blocks": top_blocks,
            "attachments": [cls.accent_card(color, att_blocks, fallback=f"System Health: {status_label}")],
        }

    @classmethod
    def build_chain_plan_payload(
        cls,
        title: str,
        steps: List[Dict[str, str]],
        body_markdown: str,
        color: str = COLOR_ACCENT,
        trace_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Builds a native Slack `plan` execution stepper + native `markdown` synthesis card for multi-agent chains."""
        plan_tasks = []
        for idx, s in enumerate(steps):
            plan_tasks.append({
                "task_id": f"step_{idx + 1}",
                "title": cls._clean_cell(s.get("title", f"Step {idx + 1}"), 100),
                "status": s.get("status", "complete"),
                "details": {
                    "type": "rich_text",
                    "elements": [{"type": "rich_text_section", "elements": [{"type": "text", "text": cls._clean_cell(s.get("detail", "Completed"), 120)}]}],
                },
            })

        top_blocks = [{"type": "plan", "title": title, "tasks": plan_tasks}]
        card = cls.build_universal_response_payload("Argus", body_markdown, trace_id=trace_id)
        # Apply custom chain color
        if card.get("attachments"):
            card["attachments"][0]["color"] = color
        return {
            "text": title,
            "blocks": top_blocks,
            "attachments": card.get("attachments"),
        }

    @classmethod
    def build_ai_radar_newsletter_payload(cls, briefing_text: str, is_catchup: bool = False) -> Dict[str, Any]:
        from src.utils.slack_formatter import SlackFormatter
        clean_md = SlackFormatter.strip_decorative_emojis(briefing_text or "No new breakthroughs detected.")
        meta = "Curated from arXiv & GitHub" + ("  ·  Caught up after wake" if is_catchup else "")
        return {
            "text": "AI Radar Digest",
            "attachments": [
                cls.accent_card(
                    cls.COLOR_ACCENT,
                    [
                        {"type": "context", "elements": [{"type": "mrkdwn", "text": f"*AI Radar Digest*  ·  {meta}"}]},
                        {"type": "markdown", "text": clean_md[:11000]},
                    ],
                    fallback="AI Radar Digest",
                )
            ],
        }

    @classmethod
    def build_ai_radar_newsletter_card(cls, briefing_text: str) -> List[Dict[str, Any]]:
        return cls.build_ai_radar_newsletter_payload(briefing_text)["attachments"][0]["blocks"]

    @staticmethod
    def build_ai_radar_card(radar_text: str, is_catchup: bool = False) -> List[Dict[str, Any]]:
        from src.utils.slack_formatter import SlackFormatter
        return [
            {"type": "context", "elements": [{"type": "mrkdwn", "text": "*AI Knowledge Radar*" + ("  ·  Caught up after wake" if is_catchup else "")}]},
            {"type": "markdown", "text": SlackFormatter.strip_decorative_emojis(radar_text or "No updates.")[:11000]},
        ]

    # ------------------------------------------------------------------
    # 7. Approval Gates & Interactive Modals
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
            {"type": "header", "text": {"type": "plain_text", "text": "Outreach Approval", "emoji": False}},
            {
                "type": "section",
                "fields": [
                    {"type": "mrkdwn", "text": f"*Target*\n{name}"},
                    {"type": "mrkdwn", "text": f"*Role*\n{role} @ {company}"},
                    {"type": "mrkdwn", "text": f"*Email*\n{email or 'N/A'}"},
                    {"type": "mrkdwn", "text": f"*LinkedIn*\n<{linkedin_url}|Profile>" if linkedin_url else "*LinkedIn*\n—"},
                ],
            },
            {"type": "section", "text": {"type": "mrkdwn", "text": f"*Draft*\n```{draft_message}```"}},
            {
                "type": "actions",
                "block_id": f"outreach_actions_{outreach_id}",
                "elements": [
                    {"type": "button", "text": {"type": "plain_text", "text": "Approve (Mark Sent)", "emoji": False}, "style": "primary", "value": str(outreach_id), "action_id": "approve_outreach_action"},
                    {"type": "button", "text": {"type": "plain_text", "text": "Edit Draft", "emoji": False}, "value": str(outreach_id), "action_id": "edit_outreach_action"},
                    {"type": "button", "text": {"type": "plain_text", "text": "Skip", "emoji": False}, "style": "danger", "value": str(outreach_id), "action_id": "skip_outreach_action"},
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

        blocks = [{"type": "header", "text": {"type": "plain_text", "text": "Morning Briefing", "emoji": False}}]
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
    def build_outbound_email_approval_card(
        action_key: str,
        to_email: str,
        subject: str,
        draft_body: str,
    ) -> List[Dict[str, Any]]:
        return [
            {"type": "header", "text": {"type": "plain_text", "text": "Outbound Email — Approval Required", "emoji": False}},
            {
                "type": "section",
                "fields": [
                    {"type": "mrkdwn", "text": f"*To*\n{to_email}"},
                    {"type": "mrkdwn", "text": f"*Subject*\n{subject}"},
                ],
            },
            {"type": "section", "text": {"type": "mrkdwn", "text": f"*Draft*\n```{draft_body[:2400]}```"}},
            {"type": "context", "elements": [{"type": "mrkdwn", "text": "Zero-Trust Gate  ·  Held until you click Approve & Send."}]},
            {
                "type": "actions",
                "block_id": f"outbound_email_{action_key}",
                "elements": [
                    {"type": "button", "text": {"type": "plain_text", "text": "Approve & Send", "emoji": False}, "style": "primary", "value": action_key, "action_id": "gmail_send_draft"},
                    {"type": "button", "text": {"type": "plain_text", "text": "Discard", "emoji": False}, "style": "danger", "value": action_key, "action_id": "gmail_discard_draft"},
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
        return [
            {"type": "header", "text": {"type": "plain_text", "text": "Assignment Solver — Confirm", "emoji": False}},
            {
                "type": "section",
                "fields": [
                    {"type": "mrkdwn", "text": f"*Course*\n{cls.shorten_course_name(course_name, 40)}"},
                    {"type": "mrkdwn", "text": f"*Assignment*\n{assignment_name[:80]}"},
                ],
            },
            {"type": "section", "text": {"type": "mrkdwn", "text": f"*Scope*\n{summary_preview[:1500]}"}},
            {"type": "context", "elements": [{"type": "mrkdwn", "text": "Click below to generate downloadable PDF, Markdown, and HTML solution documents."}]},
            {
                "type": "actions",
                "block_id": f"solve_assign_{action_key}",
                "elements": [
                    {"type": "button", "text": {"type": "plain_text", "text": "Solve & Generate Document", "emoji": False}, "style": "primary", "value": action_key, "action_id": "confirm_solve_assignment"},
                    {"type": "button", "text": {"type": "plain_text", "text": "Cancel", "emoji": False}, "style": "danger", "value": action_key, "action_id": "cancel_solve_assignment"},
                ],
            },
        ]

    @staticmethod
    def build_linkedin_suggestion_card(suggestion: Dict[str, Any]) -> List[Dict[str, Any]]:
        topic = suggestion.get("topic", "AI Systems")
        draft = suggestion.get("draft", "")
        visual = suggestion.get("visual_recommendation", "")
        return [
            {"type": "header", "text": {"type": "plain_text", "text": f"LinkedIn Draft — {topic}", "emoji": False}},
            {"type": "markdown", "text": draft[:10000]},
            {"type": "context", "elements": [{"type": "mrkdwn", "text": f"Visual: {visual or 'Clean architecture diagram'}"}]},
            {
                "type": "actions",
                "elements": [
                    {"type": "button", "text": {"type": "plain_text", "text": "Schedule Post", "emoji": False}, "style": "primary", "action_id": "schedule_linkedin_action"},
                    {"type": "button", "text": {"type": "plain_text", "text": "Another Angle", "emoji": False}, "action_id": "reroll_linkedin_action"},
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
                    "element": {"type": "plain_text_input", "action_id": "task_title_input", "placeholder": {"type": "plain_text", "text": "e.g. Review FP&A lecture 4 notes"}},
                    "label": {"type": "plain_text", "text": "Task Title"},
                },
                {
                    "type": "input",
                    "block_id": "task_context_block",
                    "element": {"type": "plain_text_input", "action_id": "task_context_input", "placeholder": {"type": "plain_text", "text": "e.g. FP&A, Personal, Recruiting"}},
                    "label": {"type": "plain_text", "text": "Category / Context"},
                    "optional": True,
                },
                {
                    "type": "input",
                    "block_id": "task_priority_block",
                    "element": {
                        "type": "static_select",
                        "action_id": "task_priority_input",
                        "initial_option": {"text": {"type": "plain_text", "text": "P1 High (48–72h)"}, "value": "P1_HIGH"},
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
                    "element": {"type": "plain_text_input", "action_id": "task_notes_input", "multiline": True, "placeholder": {"type": "plain_text", "text": "Optional notes or link..."}},
                    "label": {"type": "plain_text", "text": "Notes"},
                    "optional": True,
                },
            ],
        }

    # ------------------------------------------------------------------
    # 8. App Home Dashboard & Calendar Confirmation Cards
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
        enriched_agenda = cls._enrich_events(agenda)
        agenda_lines = "\n".join([
            f"`{e['time_lbl']}`  {e['title']}"
            for e in enriched_agenda[:5]
        ]) or "Clear schedule today."
        deadline_lines = "\n".join([
            f"*{cls.shorten_course_name(d.get('course'))}*  ·  {d.get('item')}  `{cls._clean_due_label(d.get('due_human', d.get('due', '')))}`"
            for d in deadlines[:6]
        ]) or "No upcoming deadlines."
        todos = active_todos or []
        completed = completed_todos or []

        blocks: List[Dict[str, Any]] = [
            {"type": "header", "text": {"type": "plain_text", "text": "Argus  //  Mission Control", "emoji": False}},
            {"type": "context", "elements": [{"type": "mrkdwn", "text": "Operational  ·  Gemini Engine  ·  Logs in `#argus-logs`  ·  Dashboard `http://localhost:8000`"}]},
            {
                "type": "actions",
                "elements": [
                    {"type": "button", "text": {"type": "plain_text", "text": "New Task", "emoji": False}, "style": "primary", "action_id": "open_add_task_modal"},
                    {"type": "button", "text": {"type": "plain_text", "text": "Sync All", "emoji": False}, "action_id": "todo_sync_action"},
                    {"type": "button", "text": {"type": "plain_text", "text": "Clean Newsletters", "emoji": False}, "action_id": "todo_mark_read_action"},
                    {"type": "button", "text": {"type": "plain_text", "text": "Web Dashboard ↗", "emoji": False}, "url": "http://localhost:8000"},
                ],
            },
            {"type": "divider"},
            {"type": "header", "text": {"type": "plain_text", "text": f"Active Tasks ({len(todos)})", "emoji": False}},
        ]

        if not todos:
            blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": "*Zero pending tasks* across CourseWorks, Gmail, and Career."}})
        else:
            for t in todos[:8]:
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
                    "text": {"type": "mrkdwn", "text": f"*{t['title']}*{context_str}\n`{p_label}`  {cls._clean_due_label(t.get('due_human', 'No deadline'))}{hours_badge}"},
                    "accessory": done_btn,
                })

        if completed:
            blocks.append({"type": "divider"})
            blocks.append({"type": "header", "text": {"type": "plain_text", "text": f"Completed ({len(completed)})", "emoji": False}})
            for t in completed[:4]:
                blocks.append({
                    "type": "section",
                    "text": {"type": "mrkdwn", "text": f"~{t['title']}~"},
                    "accessory": {"type": "button", "text": {"type": "plain_text", "text": "Undo", "emoji": False}, "value": t["id"], "action_id": "todo_uncomplete_action"},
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
                "elements": [{"type": "mrkdwn", "text": f"Career Pipeline  ·  Total `{pipeline_stats.get('total', 0)}`  ·  Sent `{pipeline_stats.get('sent', 0)}`  ·  Drafts `{pipeline_stats.get('draft', 0)}`"}],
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
            {"type": "header", "text": {"type": "plain_text", "text": status_header, "emoji": False}},
            {"type": "section", "text": {"type": "mrkdwn", "text": f"*{summary}*"}, "fields": fields},
        ]
        if description:
            blocks.append({"type": "context", "elements": [{"type": "mrkdwn", "text": description[:240]}]})

        action_elements = []
        if html_link:
            action_elements.append({"type": "button", "text": {"type": "plain_text", "text": "Open Calendar ↗", "emoji": False}, "url": html_link, "action_id": "open_google_calendar"})
        action_elements.append({"type": "button", "text": {"type": "plain_text", "text": "Today's Agenda", "emoji": False}, "value": "view_agenda", "action_id": "home_inbox_action"})
        blocks.append({"type": "actions", "elements": action_elements})
        return blocks

    @staticmethod
    def build_calendar_capability_card() -> List[Dict[str, Any]]:
        return [
            {"type": "header", "text": {"type": "plain_text", "text": "Calendar Scheduling", "emoji": False}},
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": (
                        "Schedule events on your *Argus* Google Calendar in natural language:\n"
                        "• `Schedule coffee with Sarah tomorrow at 3pm`\n"
                        "• `Add FP&A study block Sunday 2-4pm`\n"
                        "• `Propose study timeblocks for this week`\n"
                        "• `Show my visual timeline for today`"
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
    # 9. Materials Inventory & Universal Native-Markdown Agent Wrapper
    # ------------------------------------------------------------------

    @classmethod
    def build_announcements_payload(
        cls,
        announcements: List[Dict[str, Any]],
        title: str = "CourseWorks Announcements",
    ) -> Dict[str, Any]:
        """Builds a minimalist native Slack table widget for recent CourseWorks announcements."""
        courses_seen = {cls.shorten_course_name(a.get("course", "")) for a in announcements}
        top_blocks: List[Dict[str, Any]] = [
            {"type": "header", "text": {"type": "plain_text", "text": title, "emoji": False}},
            cls.build_kpi_layout(
                title,
                [
                    ("Announcements", str(len(announcements))),
                    ("Courses", str(len(courses_seen))),
                ],
            ),
        ]

        if not announcements:
            return {
                "text": f"{title} (0)",
                "blocks": top_blocks,
                "attachments": [
                    cls.accent_card(
                        cls.COLOR_MUTED,
                        [{"type": "section", "text": {"type": "mrkdwn", "text": "No recent announcements found in this window."}}],
                        fallback="No recent announcements",
                    )
                ],
            }

        rows = []
        for a in announcements[:14]:
            posted = a.get("posted_human") or a.get("posted_date") or "—"
            course = cls.shorten_course_name(a.get("course", ""), 22)
            ann_title = a.get("title") or "Announcement"
            url = a.get("url") or ""
            rows.append([
                cls._rt_cell(posted, code=True, max_len=20),
                cls._rt_cell(course, max_len=22),
                cls._rt_cell(ann_title, bold=True, url=url, max_len=72),
            ])

        return {
            "text": f"{title} ({len(announcements)} items)",
            "blocks": top_blocks,
            "attachments": [
                cls.accent_card(
                    cls.COLOR_PRIMARY,
                    [
                        {"type": "context", "elements": [{"type": "mrkdwn", "text": f"*Latest Posts*  ·  Showing {len(rows)} of {len(announcements)}"}]},
                        cls.build_native_table(["Posted", "Course", "Announcement"], rows, ["left", "left", "left"], [False, False, True]),
                    ],
                    fallback=f"{title} ({len(announcements)})",
                )
            ],
        }

    @classmethod
    def build_materials_inventory_payload(cls, display_materials: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
        rows = []
        total_files = 0
        for course, subfolders in sorted(display_materials.items()):
            short_c = cls.shorten_course_name(course, 24)
            for folder, files in sorted(subfolders.items()):
                f_list = sorted(list(files))
                total_files += len(f_list)
                sample = ", ".join(f_list[:3]) + (f" (+{len(f_list) - 3})" if len(f_list) > 3 else "")
                rows.append([
                    cls._rt_cell(short_c, bold=True, max_len=24),
                    cls._rt_cell(folder, code=True, max_len=20),
                    cls._rt_cell(f"{len(f_list)} · {sample}", max_len=80),
                ])

        if not rows:
            return {
                "text": "No indexed CourseWorks materials found.",
                "attachments": [cls.accent_card(cls.COLOR_MUTED, [{"type": "section", "text": {"type": "mrkdwn", "text": "No indexed materials found in Qdrant."}}])],
            }

        return {
            "text": f"Indexed CourseWorks Materials ({total_files} files)",
            "attachments": [
                cls.accent_card(
                    cls.COLOR_PRIMARY,
                    [
                        {"type": "context", "elements": [{"type": "mrkdwn", "text": f"*Indexed Course Materials*  ·  {total_files} files across {len(display_materials)} course(s)"}]},
                        cls.build_native_table(["Course", "Folder", "Files"], rows[:20], ["left", "left", "left"], [False, False, True]),
                    ],
                    fallback=f"Indexed CourseWorks Materials ({total_files} files)",
                )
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
        """Wraps ANY conversational/LLM agent response in a clean 2026 Slack accent card.

        - Strips decorative emojis via SlackFormatter.strip_decorative_emojis.
        - Uses Slack's native `markdown` block (crisp headings, lists, blockquotes, syntax-highlighted code).
        - Promotes Markdown pipe tables directly into native Slack `table` blocks with `rich_text` cells.
        - Attaches Slack's native compact `context_actions` `feedback_buttons` bar when `trace_id` is set.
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

        stripped = SlackFormatter.strip_decorative_emojis(raw_text or "")
        # Split off the code-built Sources footer (src/utils/citations.py) to render it as small text.
        sources_lines: List[str] = []
        fm = re.search(
            r"\n+\*(Sources|Retrieved, not cited in the answer)\*\n((?:\[\d+\].*(?:\n|$))+)\s*$", stripped
        )
        if fm:
            sources_lines = [f"*{fm.group(1)}*"] + [l for l in fm.group(2).splitlines() if l.strip()]
            stripped = stripped[: fm.start()]
        # Convert Slack-style <url|label> links into standard [label](url) for native `markdown` blocks
        md_text = re.sub(r"<(https?://[^|>]+)\|([^>]+)>", r"[\2](\1)", stripped)
        # Convert single-asterisk Slack bold (*Label:*) safely only when not already **bold**
        md_text = re.sub(r"(?<!\*)\*([^*\n]{2,60})\*(?!\*)", r"**\1**", md_text)
        lines = md_text.split("\n")

        blocks: List[Dict[str, Any]] = [
            {"type": "context", "elements": [{"type": "mrkdwn", "text": f"*{label}*"}]}
        ]

        prose_buf: List[str] = []
        has_native_table = False

        def _flush_prose():
            if not prose_buf:
                return
            chunk_text = "\n".join(prose_buf).strip()
            prose_buf.clear()
            if not chunk_text:
                return
            # Native `markdown` block supports up to 12,000 chars cleanly!
            if len(chunk_text) <= 10500:
                blocks.append({"type": "markdown", "text": chunk_text})
            else:
                for start in range(0, len(chunk_text), 10000):
                    blocks.append({"type": "markdown", "text": chunk_text[start : start + 10000]})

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
                    body_rows = [
                        [cls._rt_cell(c, bold=(c_idx == 0)) for c_idx, c in enumerate(r)]
                        for r in parsed_rows[1:]
                    ]
                    blocks.append(cls.build_native_table(headers, body_rows))
                    has_native_table = True
                else:
                    prose_buf.append("\n".join([table_lines[0], "| " + " | ".join(["---"] * len(parsed_rows[0])) + " |"] + table_lines[1:]))
                continue

            prose_buf.append(line)
            i += 1

        _flush_prose()

        if sources_lines:
            # One context element per ~2,800 chars (Slack caps an element at 3,000).
            elements, buf = [], ""
            for line in sources_lines:
                if buf and len(buf) + len(line) + 1 > 2800:
                    elements.append({"type": "mrkdwn", "text": buf})
                    buf = ""
                buf = f"{buf}\n{line}" if buf else line
            if buf:
                elements.append({"type": "mrkdwn", "text": buf})
            blocks.append({"type": "context", "elements": elements[:10]})

        if extra_blocks:
            blocks.extend(extra_blocks)

        if trace_id:
            blocks.append(cls.build_feedback_actions_block(trace_id))

        plain_fallback = SlackFormatter.format_for_slack(raw_text or "Done.")
        return {
            "text": plain_fallback,
            "attachments": [cls.accent_card(color, blocks, fallback=f"{label}: {plain_fallback[:120]}")],
        }
