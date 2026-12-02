import hashlib
import json
import logging
import re
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo
from config import config

logger = logging.getLogger(__name__)


class UnifiedTodoManager:
    """Intelligent cross-platform Todo and deadline manager for Argus.
    
    Synthesizes and prioritizes action items across:
    1. Columbia CourseWorks: Homework assignments, programming labs, readings, pre-class quizzes.
    2. Gmail Inbox: Professor questions, recruiter interview invites, urgent replies.
    3. Career Outreach Tracker: 5-day follow-ups due with engineering leaders.
    4. Personal / Manual: Custom tasks added via Slack or CLI.
    
    Features:
    - Deterministic IDs to prevent duplicate tasks across refreshes.
    - State preservation: Completed/dismissed tasks are remembered and never resurrected.
    - Auto-action: Completing an email task can automatically mark the email as read in Gmail.
    - Urgency-ranked prioritization: P0 (Critical <24h), P1 (High <72h), P2 (Medium <7d), P3 (Low).
    - Persistent storage in data/unified_todo_list.json (git-ignored).
    """

    PRIORITY_P0 = "P0_CRITICAL"
    PRIORITY_P1 = "P1_HIGH"
    PRIORITY_P2 = "P2_MEDIUM"
    PRIORITY_P3 = "P3_LOW"

    STATUS_PENDING = "PENDING"
    STATUS_IN_PROGRESS = "IN_PROGRESS"
    STATUS_COMPLETED = "COMPLETED"
    STATUS_DISMISSED = "DISMISSED"

    SOURCE_COURSEWORKS = "COURSEWORKS"
    SOURCE_GMAIL = "GMAIL"
    SOURCE_CAREER = "CAREER"
    SOURCE_MANUAL = "MANUAL"

    LOCAL_TZ = ZoneInfo("America/New_York")

    def __init__(
        self,
        storage_file: Optional[Path] = None,
        courseworks_client: Optional[Any] = None,
        workspace_client: Optional[Any] = None,
        career_tracker: Optional[Any] = None,
    ):
        self.storage_file = storage_file or (config.DATA_DIR / "unified_todo_list.json")
        self.cw_client = courseworks_client
        self.ws_client = workspace_client
        self.career_tracker = career_tracker
        self._tasks: Dict[str, Dict[str, Any]] = self._load()

    @staticmethod
    def _clean_html_text(raw_html: Optional[str]) -> str:
        """Strips HTML tags, styles, scripts, links, and normalizes entities into clean plain text."""
        if not raw_html:
            return ""
        try:
            from bs4 import BeautifulSoup
            soup = BeautifulSoup(raw_html, "html.parser")
            for tag in soup(["script", "style", "link", "meta"]):
                tag.decompose()
            text = soup.get_text(separator=" ")
            return re.sub(r"\s+", " ", text).strip()
        except Exception:
            import html
            clean = re.sub(r"<(script|style|link)[^>]*>.*?</\1>", "", raw_html, flags=re.DOTALL | re.IGNORECASE)
            clean = re.sub(r"<[^>]+>", " ", clean)
            return re.sub(r"\s+", " ", html.unescape(clean)).strip()

    @staticmethod
    def _strip_emojis(text: str) -> str:
        """Removes emojis and decorative symbols from text for clean, executive typography."""
        if not text:
            return ""
        emoji_pattern = re.compile(
            "[\U0001F1E0-\U0001F1FF\U0001F300-\U0001F5FF\U0001F600-\U0001F64F\U0001F680-\U0001F6FF"
            "\U0001F700-\U0001F77F\U0001F780-\U0001F7FF\U0001F800-\U0001F8FF\U0001F900-\U0001F9FF"
            "\U0001FA00-\U0001FA6F\U0001FA70-\U0001FAFF\U00002702-\U000027B0\U000024C2-\U0001F251"
            "\u2600-\u26FF\u2700-\u27BF]+",
            flags=re.UNICODE,
        )
        cleaned = emoji_pattern.sub("", text)
        return re.sub(r"\s+", " ", cleaned).strip()

    @classmethod
    def clean_context(cls, name: Optional[str]) -> str:
        """Strips semester terms, instructor names, course codes, and parenthetical noise."""
        if not name:
            return ""
        s = name.strip()
        # Clean email sender format: 'Careers <cmc@gsb.columbia.edu>' -> 'CBS Careers'
        if "<" in s and ">" in s:
            m = re.match(r"^([^<]+)", s)
            if m and m.group(1).strip():
                cand = m.group(1).strip()
                if "cmc@" in s or "gsb" in s.lower():
                    return "CBS Careers" if ("cbs" in s.lower() or "gsb" in s.lower()) else cand
                return cand
        # Clean course codes like COMSW4701_001_2026_3 - ARTIFICIAL INTELLIGENCE
        code_match = re.search(r"[A-Z]{3,5}\s*[A-Z0-9_]+\s*[-:]\s*(.+)", s)
        if code_match:
            s = code_match.group(1).strip()
        # Strip term suffixes like FA2026, SP2026, SU2026, Fall 2026, etc.
        s = re.sub(r"\b(?:FA|SP|SU)\d{4}\b", "", s, flags=re.IGNORECASE)
        s = re.sub(r"\b(?:Fall|Spring|Summer)\s+\d{4}\b", "", s, flags=re.IGNORECASE)
        # Strip (formerly ...)
        s = re.sub(r"\(formerly\s+[^)]+\)", "", s, flags=re.IGNORECASE)
        # Strip instructor names in parentheses like (William Duggan), (Tim Baldenius)
        s = re.sub(r"\([A-Z][^)]+\)", "", s)
        # Strip EMBA or MBA prefix
        s = re.sub(r"\b(?:EMBA|MBA)\s+", "", s)
        # Strip empty parentheses
        s = re.sub(r"\(\s*\)", "", s)
        # If all caps, title case it
        if s.isupper() and len(s) > 3:
            s = s.title()
        return re.sub(r"\s+", " ", s).strip(" -·:,()")

    @classmethod
    def clean_task_title(cls, title: Optional[str]) -> str:
        """Removes internal course code tags and cleans task titles for high legibility."""
        if not title:
            return "Untitled Task"
        s = cls._strip_emojis(title.strip())
        # Strip course code parentheticals like (DROMB8103_001_2026_3 - ...)
        s = re.sub(r"\s*\([A-Z0-9_]+[-:\s][^)]+\)", "", s)
        return re.sub(r"\s+", " ", s).strip()

    @classmethod
    def _format_relative_date(cls, dt_utc_str: Optional[str]) -> str:
        """Converts UTC ISO timestamp to natural, localized New York time."""
        if not dt_utc_str:
            return "No deadline"
        try:
            now = datetime.now(timezone.utc).astimezone(cls.LOCAL_TZ)
            clean = dt_utc_str.replace("Z", "+00:00")
            dt = datetime.fromisoformat(clean)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            dt_local = dt.astimezone(cls.LOCAL_TZ)

            time_str = dt_local.strftime("%I:%M %p").lstrip("0")
            date_str = dt_local.strftime("%b %d").replace(" 0", " ")
            diff_days = (dt_local.date() - now.date()).days

            if diff_days == 0:
                return f"Today, {date_str} at {time_str}"
            elif diff_days == 1:
                return f"Tomorrow, {date_str} at {time_str}"
            elif diff_days == -1:
                return f"Yesterday, {date_str} at {time_str}"
            else:
                return f"{dt_local.strftime('%a, %b %d').replace(' 0', ' ')} at {time_str}"
        except Exception:
            return dt_utc_str

    @classmethod
    def get_display_id(cls, task_id: str) -> str:
        """Returns a clean, compact, human-readable display ID."""
        if not task_id:
            return ""
        if task_id.startswith("cw_assignment_"):
            return task_id.replace("cw_assignment_", "")
        if task_id.startswith("cw_"):
            return task_id.replace("cw_", "")
        if task_id.startswith("manual_"):
            return task_id.replace("manual_", "")
        if task_id.startswith("mail_"):
            raw = task_id.replace("mail_", "")
            return raw[-6:] if len(raw) > 6 else raw
        if task_id.startswith("career_"):
            return task_id.replace("career_", "")
        return task_id

    @classmethod
    def is_noise_item(cls, title: str, category: str = "", points_possible: Any = 0) -> bool:
        """Filters out non-deliverable calendar noise: TA office hours, routine lectures without assignments."""
        t_low = (title or "").lower().strip()
        # 1. Office hours are ALWAYS noise on a todo list
        if any(kw in t_low for kw in [
            "office hour", "office hours", " oh", "oh ", "'s oh", "ta hours", "open office"
        ]) or t_low.endswith(" oh"):
            return True
        # 2. Routine class lectures without assignments or deliverables
        try:
            pts = float(points_possible or 0)
        except Exception:
            pts = 0.0
        if category == "CLASS_SESSION" and pts == 0:
            if any(kw in t_low for kw in ["case", "prep", "reading", "readings", "homework", "assignment", "deliverable"]):
                return False
            return True
        return False

    def _load(self) -> Dict[str, Dict[str, Any]]:
        """Loads persistent tasks from Postgres (primary) or disk, and filters out noise."""
        tasks = {}
        db_loaded = False
        try:
            from src.storage.db import SessionLocal, TaskRecord
            if SessionLocal:
                with SessionLocal() as db:
                    records = db.query(TaskRecord).all()
                    if records:
                        for r in records:
                            t = {
                                "id": r.id, "title": r.title, "status": r.status,
                                "priority": r.priority, "source": r.source, "context": r.context,
                                "due_at": r.due_at, "due_human": r.due_human, "hours_remaining": r.hours_remaining,
                                "notes": r.notes, "url": r.url, "category": r.category,
                                "points_possible": r.points_possible, "created_at": r.created_at,
                                "updated_at": r.updated_at,
                            }
                            if r.metadata_json:
                                t.update(r.metadata_json)
                            tasks[t["id"]] = t
                        db_loaded = True
        except Exception as e:
            logger.error(f"Postgres load failed: {e}")

        if not db_loaded and self.storage_file.exists():
            try:
                data = json.loads(self.storage_file.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    tasks = data.get("tasks", {})
            except Exception as e:
                logger.warning(f"Could not load todo list from {self.storage_file}: {e}")

        # Post-process tasks
        for tid, t in list(tasks.items()):
            n = t.get("notes")
            if n and ("<" in n and ">" in n):
                t["notes"] = self._clean_html_text(n)
            if t.get("title"):
                t["title"] = self.clean_task_title(t["title"])
            t["context"] = self.clean_context(t.get("context"))
            rel_due = self._format_relative_date(t.get("due_at"))
            if rel_due and rel_due != "No deadline":
                t["due_human"] = rel_due
            # Dismiss noise items
            if t.get("status") == self.STATUS_PENDING and self.is_noise_item(
                t.get("title", ""), t.get("category", ""), t.get("points_possible", 0)
            ):
                t["status"] = self.STATUS_DISMISSED

        return tasks

    def _save(self) -> None:
        """Persists task list to Postgres and falls back to disk."""
        db_saved = False
        try:
            from src.storage.db import SessionLocal, TaskRecord
            if SessionLocal:
                with SessionLocal() as db:
                    for tid, task in self._tasks.items():
                        record = db.query(TaskRecord).filter_by(id=tid).first()
                        if not record:
                            record = TaskRecord(id=tid)
                            db.add(record)
                        
                        record.title = task.get("title")
                        record.status = task.get("status", self.STATUS_PENDING)
                        record.priority = task.get("priority", self.PRIORITY_P1)
                        record.source = task.get("source", "UNKNOWN")
                        record.context = task.get("context")
                        record.due_at = task.get("due_at")
                        record.due_human = task.get("due_human")
                        record.hours_remaining = task.get("hours_remaining")
                        record.notes = task.get("notes")
                        record.url = task.get("url")
                        record.category = task.get("category")
                        record.points_possible = task.get("points_possible")
                        record.created_at = task.get("created_at")
                        record.updated_at = task.get("updated_at")
                        
                        known = {"id", "title", "status", "priority", "source", "context", "due_at", "due_human", "hours_remaining", "notes", "url", "category", "points_possible", "created_at", "updated_at"}
                        meta = {k: v for k, v in task.items() if k not in known}
                        record.metadata_json = meta
                    db.commit()
                db_saved = True
        except Exception as e:
            logger.error(f"Postgres save failed: {e}")

        if not db_saved:
            try:
                self.storage_file.parent.mkdir(parents=True, exist_ok=True)
                payload = {
                    "updated_at": datetime.now(timezone.utc).isoformat(),
                    "total_tasks": len(self._tasks),
                    "tasks": self._tasks,
                }
                self.storage_file.write_text(json.dumps(payload, indent=2), encoding="utf-8")
            except Exception as e:
                logger.warning(f"Failed to persist todo list to {self.storage_file}: {e}")

    # --------------------------------------------------------------------------
    # Multi-Source Ingestion & Sync
    # --------------------------------------------------------------------------

    def sync_all(self, force_refresh: bool = False) -> Dict[str, Any]:
        """Synchronizes action items from CourseWorks, Gmail inbox triage, and Career follow-ups."""
        self._tasks = self._load()
        synced_cw = self.sync_courseworks()
        synced_mail = self.sync_gmail()
        synced_career = self.sync_career_followups()

        return {
            "status": "success",
            "courseworks_synced": synced_cw,
            "gmail_synced": synced_mail,
            "career_synced": synced_career,
            "total_active": len(self.get_active_todos()),
        }

    def sync_courseworks(self, items: Optional[List[Dict[str, Any]]] = None) -> int:
        """Syncs upcoming CourseWorks assignments, quizzes, and readings into the Todo list."""
        if items is None:
            if not self.cw_client:
                from src.services.courseworks_client import CourseWorksClient
                self.cw_client = CourseWorksClient()
            items = self.cw_client.get_upcoming_items()

        synced = 0
        now = datetime.now(timezone.utc)

        for it in items:
            raw_id = str(it.get("id") or "")
            task_id = f"cw_{raw_id}" if raw_id else f"cw_{hashlib.md5(it.get('title', '').encode()).hexdigest()[:8]}"

            raw_title = it.get("title") or "Untitled Assignment"
            category = it.get("category", "ASSIGNMENT")
            points = it.get("points_possible", 0)

            # Filter out routine calendar noise: TA office hours, routine lectures
            if self.is_noise_item(raw_title, category, points):
                continue

            # Preserve state if already existing (by exact ID OR by normalized title+course to avoid case/source duplicates)
            existing = self._tasks.get(task_id)
            if existing and existing.get("status") in [self.STATUS_COMPLETED, self.STATUS_DISMISSED]:
                continue

            task_title = self.clean_task_title(raw_title)
            context = self.clean_context(it.get("course", "CourseWorks"))
            norm_key = (task_title.lower().strip(), context.lower().strip())
            dup_match = None
            for etid, et in self._tasks.items():
                if etid == task_id:
                    continue
                if (
                    et.get("source") == self.SOURCE_COURSEWORKS
                    and (et.get("title", "").lower().strip(), et.get("context", "").lower().strip()) == norm_key
                ):
                    dup_match = et
                    if et.get("status") in [self.STATUS_COMPLETED, self.STATUS_DISMISSED]:
                        break
            if dup_match:
                # If the duplicate is already completed/dismissed or pending under another ID, don't recreate it
                continue

            # Calculate remaining hours and priority
            due_at_str = it.get("due_at") or it.get("start_at")
            hours_left = None
            if due_at_str:
                try:
                    clean_iso = due_at_str.replace("Z", "+00:00")
                    due_dt = datetime.fromisoformat(clean_iso)
                    if due_dt.tzinfo is None:
                        due_dt = due_dt.replace(tzinfo=timezone.utc)
                    hours_left = (due_dt - now).total_seconds() / 3600.0
                except Exception:
                    hours_left = it.get("hours_remaining", 48.0)
            elif it.get("hours_remaining") is not None:
                hours_left = it.get("hours_remaining")

            hours_val = float(hours_left if hours_left is not None else 48.0)
            priority = self._calculate_courseworks_priority(category, hours_val)

            due_human = self._format_relative_date(due_at_str) or it.get("due_human") or "No deadline"

            self._tasks[task_id] = {
                "id": task_id,
                "title": task_title,
                "raw_title": raw_title,
                "source": self.SOURCE_COURSEWORKS,
                "category": category,
                "context": context,
                "due_at": due_at_str,
                "due_human": due_human,
                "hours_remaining": round(hours_val, 1),
                "priority": priority,
                "status": existing.get("status") if existing else self.STATUS_PENDING,
                "url": it.get("url", ""),
                "notes": self._clean_html_text(it.get("description") or "")[:250],
                "points_possible": points,
                "created_at": existing.get("created_at") if existing else now.isoformat(),
                "completed_at": existing.get("completed_at") if existing else None,
            }
            synced += 1

        self._save()
        return synced

    def sync_gmail(self, triage_data: Optional[Dict[str, Any]] = None) -> int:
        """Extracts actionable priority emails (professors, recruiter screens) into actionable Todos."""
        if triage_data is None:
            if not self.ws_client:
                from src.services.google_workspace import GoogleWorkspaceClient
                self.ws_client = GoogleWorkspaceClient()
            triage_data = self.ws_client.triage_inbox()

        now = datetime.now(timezone.utc)
        synced = 0
        priority_emails = triage_data.get("priority", [])

        for mail in priority_emails:
            # 1. Skip calendar invites, RSVPs, automated meeting acceptances
            subj_lower = (mail.get("subject") or "").lower()
            snip_lower = (mail.get("snippet") or "").lower()
            from_lower = (mail.get("from") or "").lower()
            if any(kw in subj_lower for kw in [
                "accepted:", "declined:", "tentatively accepted:", "invitation:",
                "updated invitation:", "canceled event:", "cancelled event:", "rsvp:"
            ]):
                continue
            if any(kw in snip_lower for kw in [
                "has accepted this invitation", "has declined this invitation", "google meet meeting link"
            ]):
                continue
            if "calendar-notification" in from_lower or "google calendar" in from_lower:
                continue

            mid = mail.get("id") or hashlib.md5(mail.get("subject", "").encode()).hexdigest()[:8]
            task_id = f"mail_{mid}"

            existing = self._tasks.get(task_id)
            if existing and existing.get("status") in [self.STATUS_COMPLETED, self.STATUS_DISMISSED]:
                continue

            category = mail.get("category", "")
            is_career = "CAREER" in category
            is_academic = "ACADEMIC" in category
            subject_clean = self.clean_task_title(mail.get("subject", "No Subject"))

            if is_career:
                title = f"Recruiter: {subject_clean}"
                priority = self.PRIORITY_P0
                due_hours = 12.0
            elif is_academic:
                if any(kw in from_lower for kw in ["prof", "instructor", "faculty", "ta@"]):
                    title = f"Professor: {subject_clean}"
                else:
                    title = f"Academic: {subject_clean}"
                priority = self.PRIORITY_P1
                due_hours = 24.0
            else:
                title = f"Email: {subject_clean}"
                priority = self.PRIORITY_P1
                due_hours = 24.0

            if existing and existing.get("due_at"):
                due_at_iso = existing["due_at"]
                created_at_iso = existing.get("created_at") or now.isoformat()
            else:
                due_dt = now + timedelta(hours=due_hours)
                due_at_iso = due_dt.isoformat()
                created_at_iso = now.isoformat()

            due_human = self._format_relative_date(due_at_iso)
            context = self.clean_context(mail.get("from", "Gmail Inbox"))

            self._tasks[task_id] = {
                "id": task_id,
                "email_id": mail.get("id"),
                "title": title,
                "raw_title": mail.get("subject"),
                "source": self.SOURCE_GMAIL,
                "category": "EMAIL_REPLY",
                "context": context,
                "due_at": due_at_iso,
                "due_human": due_human,
                "hours_remaining": due_hours,
                "priority": priority,
                "status": existing.get("status") if existing else self.STATUS_PENDING,
                "url": f"https://mail.google.com/mail/u/0/#inbox/{mail.get('id')}" if mail.get("id") else "",
                "notes": f"Snippet: {(mail.get('snippet') or '')[:120]}\nSuggested Reply: {(mail.get('suggested_reply') or '')[:100]}",
                "created_at": created_at_iso,
                "completed_at": existing.get("completed_at") if existing else None,
            }
            synced += 1

        self._save()
        return synced

    def sync_career_followups(self) -> int:
        """Surfaces pending 5-day follow-ups from Excel Outreach tracker."""
        if not self.career_tracker:
            try:
                from src.agents.career_outreach import OutreachTracker
                self.career_tracker = OutreachTracker()
            except Exception:
                return 0

        now = datetime.now(timezone.utc)
        synced = 0
        followups = self.career_tracker.get_pending_followups()

        for f in followups:
            oid = f.get("id") or hashlib.md5(f.get("name", "").encode()).hexdigest()[:8]
            task_id = f"career_{oid}"

            existing = self._tasks.get(task_id)
            if existing and existing.get("status") in [self.STATUS_COMPLETED, self.STATUS_DISMISSED]:
                continue

            target_name = f.get("name", "Engineering Lead")
            company = f.get("company", "Tech Company")
            title = f"Follow-up: {target_name} ({company})"

            due_date = f.get("follow_up_due") or now.strftime("%Y-%m-%d")
            due_dt_str = f"{due_date}T18:00:00Z"
            due_human = self._format_relative_date(due_dt_str)

            self._tasks[task_id] = {
                "id": task_id,
                "outreach_id": f.get("id"),
                "title": title,
                "raw_title": title,
                "source": self.SOURCE_CAREER,
                "category": "FOLLOWUP",
                "context": f"{f.get('role', 'Leader')} @ {company}",
                "due_at": due_dt_str,
                "due_human": due_human,
                "hours_remaining": 12.0,
                "priority": self.PRIORITY_P1,
                "status": existing.get("status") if existing else self.STATUS_PENDING,
                "url": f.get("linkedin_url", ""),
                "notes": f"Email: {f.get('email', '')} | Sent: {f.get('date_sent', '')}",
                "created_at": existing.get("created_at") if existing else now.isoformat(),
                "completed_at": existing.get("completed_at") if existing else None,
            }
            synced += 1

        self._save()
        return synced

    def add_manual_task(
        self,
        title: str,
        due_at: Optional[str] = None,
        priority: str = PRIORITY_P1,
        notes: str = "",
        context: str = "Personal",
    ) -> Dict[str, Any]:
        """Adds a custom task directly (e.g. from Slack '@Argus todo add ...')."""
        now = datetime.now(timezone.utc)
        tid = f"manual_{hashlib.md5((title + now.isoformat()).encode()).hexdigest()[:6]}"

        clean_title = self.clean_task_title(title.strip())
        clean_ctx = self.clean_context(context)
        due_str = due_at or (now + timedelta(days=1)).isoformat()
        due_human = self._format_relative_date(due_str)

        task = {
            "id": tid,
            "title": clean_title,
            "raw_title": title.strip(),
            "source": self.SOURCE_MANUAL,
            "category": "PERSONAL",
            "context": clean_ctx,
            "due_at": due_str,
            "due_human": due_human,
            "hours_remaining": 24.0,
            "priority": priority,
            "status": self.STATUS_PENDING,
            "url": "",
            "notes": notes,
            "created_at": now.isoformat(),
            "completed_at": None,
        }
        self._tasks[tid] = task
        self._save()
        return task

    # --------------------------------------------------------------------------
    # Task Operations (Complete, Dismiss, Query)
    # --------------------------------------------------------------------------

    def complete_task(self, task_id_or_index: str, auto_mark_email_read: bool = True) -> Optional[Dict[str, Any]]:
        """Marks a task as completed with support for 1-based indices, exact/case-sensitive IDs, short IDs, or title substrings."""
        self._tasks = self._load()
        raw_query = str(task_id_or_index).strip()
        query = raw_query.lower()
        if not query:
            return None

        active = self.get_active_todos()
        matched_id = None

        # 1. Match by 1-based index in current active todo list (e.g. "1", "2")
        if query.isdigit():
            idx = int(query)
            if 1 <= idx <= len(active):
                matched_id = active[idx - 1]["id"]

        # 2. Match by exact case-sensitive task ID first (fixes uppercase IDs like FINAL_EXAM)
        if not matched_id and raw_query in self._tasks:
            matched_id = raw_query

        # 2b. Case-insensitive exact ID match (preferring PENDING tasks over already-completed duplicates)
        if not matched_id:
            for tid, t in self._tasks.items():
                if tid.lower() == query and t.get("status") == self.STATUS_PENDING:
                    matched_id = tid
                    break
        if not matched_id and query in self._tasks:
            matched_id = query

        # 3. Match by short display ID (preferring PENDING tasks)
        if not matched_id:
            for tid, t in self._tasks.items():
                if t.get("status") == self.STATUS_PENDING and self.get_display_id(tid).lower() == query:
                    matched_id = tid
                    break
        if not matched_id:
            for tid, t in self._tasks.items():
                disp = self.get_display_id(tid).lower()
                if disp and query == disp:
                    matched_id = tid
                    break

        # 4. Match by ID suffix or prefix (preferring PENDING tasks)
        if not matched_id:
            for tid, t in self._tasks.items():
                if t.get("status") == self.STATUS_PENDING and query in tid.lower():
                    matched_id = tid
                    break
        if not matched_id:
            for tid in self._tasks:
                if query in tid.lower():
                    matched_id = tid
                    break

        # 5. Match by title substring (preferring PENDING tasks)
        if not matched_id:
            for tid, t in self._tasks.items():
                if t.get("status") == self.STATUS_PENDING and (
                    query in t.get("title", "").lower() or query in t.get("raw_title", "").lower()
                ):
                    matched_id = tid
                    break
        if not matched_id:
            for tid, t in self._tasks.items():
                if query in t.get("title", "").lower() or query in t.get("raw_title", "").lower():
                    matched_id = tid
                    break

        if not matched_id:
            return None

        now_iso = datetime.now(timezone.utc).isoformat()
        task = self._tasks[matched_id]
        task["status"] = self.STATUS_COMPLETED
        task["completed_at"] = now_iso

        # Also complete any case-variant duplicate PENDING tasks with identical normalized title + context
        norm_title = (task.get("title") or "").lower().strip()
        norm_ctx = (task.get("context") or "").lower().strip()
        if norm_title:
            for other_tid, other_t in self._tasks.items():
                if other_tid != matched_id and other_t.get("status") == self.STATUS_PENDING:
                    if (other_t.get("title") or "").lower().strip() == norm_title and (other_t.get("context") or "").lower().strip() == norm_ctx:
                        other_t["status"] = self.STATUS_COMPLETED
                        other_t["completed_at"] = now_iso

        # If it's a Gmail task and email client is available, mark email as read
        if auto_mark_email_read and task.get("source") == self.SOURCE_GMAIL and task.get("email_id"):
            if not self.ws_client:
                from src.services.google_workspace import GoogleWorkspaceClient
                self.ws_client = GoogleWorkspaceClient()
            try:
                self.ws_client.mark_email_as_read(task["email_id"])
                task["notes"] = f"{task.get('notes', '')}\n[Auto-marked as read in Gmail]"
            except Exception as e:
                logger.warning(f"Could not auto-mark email as read: {e}")

        self._save()
        return task

    def uncomplete_task(self, task_id_or_index: str) -> Optional[Dict[str, Any]]:
        """Re-opens a completed or dismissed task, setting it back to active/pending."""
        self._tasks = self._load()
        query = str(task_id_or_index).strip().lower()
        if not query:
            return None

        completed = self.get_completed_todos(limit=100)
        matched_id = None

        # 1. Match by 1-based index in completed list
        if query.isdigit():
            idx = int(query)
            if 1 <= idx <= len(completed):
                matched_id = completed[idx - 1]["id"]

        # 2. Match by exact task ID
        if not matched_id and query in self._tasks:
            matched_id = query

        # 3. Match by short display ID
        if not matched_id:
            for tid, t in self._tasks.items():
                disp = self.get_display_id(tid).lower()
                if disp and query == disp:
                    matched_id = tid
                    break

        # 4. Match by ID suffix or prefix
        if not matched_id:
            for tid in self._tasks:
                if query in tid.lower():
                    matched_id = tid
                    break

        # 5. Match by title substring in completed tasks
        if not matched_id:
            for tid, t in self._tasks.items():
                if t.get("status") == self.STATUS_COMPLETED:
                    if query in t.get("title", "").lower() or query in t.get("raw_title", "").lower():
                        matched_id = tid
                        break

        if not matched_id:
            return None

        task = self._tasks[matched_id]
        task["status"] = self.STATUS_PENDING
        task["completed_at"] = None
        self._save()
        return task

    def dismiss_task(self, task_id: str) -> bool:
        """Dismisses an unneeded task."""
        matched_id = task_id if task_id in self._tasks else None
        if not matched_id:
            for k in self._tasks:
                if task_id.lower() in k.lower():
                    matched_id = k
                    break

        if matched_id:
            self._tasks[matched_id]["status"] = self.STATUS_DISMISSED
            self._save()
            return True
        return False

    def recalculate_task_dynamics(self, task: Dict[str, Any], now: Optional[datetime] = None) -> Dict[str, Any]:
        """Dynamically computes hours_remaining, overdue status, priority, and relative human date based on current time."""
        if now is None:
            now = datetime.now(timezone.utc)

        due_at_str = task.get("due_at")
        if due_at_str:
            try:
                clean_iso = due_at_str.replace("Z", "+00:00")
                due_dt = datetime.fromisoformat(clean_iso)
                if due_dt.tzinfo is None:
                    due_dt = due_dt.replace(tzinfo=timezone.utc)

                diff_hours = (due_dt - now).total_seconds() / 3600.0
                task["hours_remaining"] = round(diff_hours, 1)
                task["due_human"] = self._format_relative_date(due_at_str)

                # Dynamic priority calculation for pending tasks
                if task.get("status") in [self.STATUS_PENDING, self.STATUS_IN_PROGRESS]:
                    category = task.get("category", "ASSIGNMENT")
                    if diff_hours < 0:
                        task["is_overdue"] = True
                        task["priority"] = self.PRIORITY_P0
                    elif diff_hours <= 24:
                        task["is_overdue"] = False
                        task["priority"] = self.PRIORITY_P0
                    elif diff_hours <= 72 or category == "ASSIGNMENT":
                        task["is_overdue"] = False
                        task["priority"] = self.PRIORITY_P1
                    else:
                        task["is_overdue"] = False
                        if task.get("priority") not in [self.PRIORITY_P0, self.PRIORITY_P1]:
                            task["priority"] = self.PRIORITY_P2
            except Exception as e:
                logger.debug(f"Failed to recalculate task dynamics for {task.get('id')}: {e}")
        return task

    def get_completed_todos(self, limit: int = 50) -> List[Dict[str, Any]]:
        """Returns completed tasks sorted by most recently completed."""
        now = datetime.now(timezone.utc)
        for t in self._tasks.values():
            self.recalculate_task_dynamics(t, now)

        completed = [
            t for t in self._tasks.values()
            if t.get("status") == self.STATUS_COMPLETED
        ]
        completed.sort(
            key=lambda x: x.get("completed_at") or x.get("created_at") or "",
            reverse=True,
        )
        return completed[:limit]

    def get_active_todos(
        self,
        priority: Optional[str] = None,
        source: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Returns all pending and in-progress tasks dynamically recalculated and sorted by urgency."""
        now = datetime.now(timezone.utc)
        for t in self._tasks.values():
            self.recalculate_task_dynamics(t, now)

        active = [
            t for t in self._tasks.values()
            if t.get("status") in [self.STATUS_PENDING, self.STATUS_IN_PROGRESS]
        ]

        if priority:
            active = [t for t in active if t.get("priority") == priority]
        if source:
            active = [t for t in active if t.get("source") == source]

        priority_order = {
            self.PRIORITY_P0: 0,
            self.PRIORITY_P1: 1,
            self.PRIORITY_P2: 2,
            self.PRIORITY_P3: 3,
        }

        # Sort: Overdue items first (most overdue / oldest due first), then by priority tier, then hours remaining
        def sort_key(x):
            h = x.get("hours_remaining")
            if h is not None and h < 0:
                return (-1, h)
            p = priority_order.get(x.get("priority", self.PRIORITY_P2), 2)
            return (p, h if h is not None else 9999.0)

        active.sort(key=sort_key)
        return active

    # Aliases for cross-module compatibility
    get_all_todos = get_active_todos
    sync_courseworks_items = sync_courseworks

    # --------------------------------------------------------------------------
    # Formatting for Slack & Briefings
    # --------------------------------------------------------------------------

    def format_slack_todo_list(self, limit: int = 10, filter_source: Optional[str] = None, show_all: bool = False) -> str:
        """Generates a clean, executive Todo list formatted for Slack with beautiful typography."""
        self.sync_all()
        active = self.get_active_todos(source=filter_source)

        if not active:
            return "✨ *All caught up!* Zero pending tasks across CourseWorks, Gmail, and Career pipeline."

        overdue = [t for t in active if t.get("hours_remaining") is not None and t.get("hours_remaining") < 0]
        p0 = [t for t in active if t.get("priority") == self.PRIORITY_P0 and (t.get("hours_remaining") is None or t.get("hours_remaining") >= 0)]
        p1 = [t for t in active if t.get("priority") == self.PRIORITY_P1 and (t.get("hours_remaining") is None or t.get("hours_remaining") >= 0)]
        p2 = [t for t in active if t.get("priority") in [self.PRIORITY_P2, self.PRIORITY_P3] and (t.get("hours_remaining") is None or t.get("hours_remaining") >= 0)]

        lines = [
            f"*Argus Action Items* · *{len(active)} active tasks*",
        ]
        status_badges = []
        if overdue:
            status_badges.append(f"🚨 {len(overdue)} Overdue")
        if p0:
            status_badges.append(f"🔴 {len(p0)} Critical")
        if p1:
            status_badges.append(f"🟡 {len(p1)} High")
        if p2:
            status_badges.append(f"⚪ {len(p2)} Upcoming")
        lines.append("   ".join(status_badges) + "\n")

        item_num = 1

        if overdue:
            lines.append("*🚨 Overdue Items (Past Deadline)*")
            for t in overdue:
                lines.append(self._format_task_row(t, item_num))
                item_num += 1
            lines.append("")

        if p0:
            lines.append("*🔴 Critical (Next 24 Hours)*")
            for t in p0:
                lines.append(self._format_task_row(t, item_num))
                item_num += 1
            lines.append("")

        if p1:
            lines.append("*🟡 High Priority (24–72h)*")
            p1_items = p1 if show_all else p1[:6]
            for t in p1_items:
                lines.append(self._format_task_row(t, item_num))
                item_num += 1
            if not show_all and len(p1) > len(p1_items):
                lines.append(f"_...and {len(p1) - len(p1_items)} more high-priority items_")
            lines.append("")

        if p2:
            lines.append(f"*⚪ Upcoming (Next 7 Days)*")
            p2_items = p2 if show_all else p2[:4]
            for t in p2_items:
                lines.append(self._format_task_row(t, item_num))
                item_num += 1
            if not show_all and len(p2) > len(p2_items):
                lines.append(f"_...and {len(p2) - len(p2_items)} more upcoming deliverables_")
            lines.append("")

        lines.append("💡 *To complete a task:* Click *Done* or reply `@Argus done <#>` (e.g. `@Argus done 1`).")
        return "\n".join(lines)

    def _format_task_row(self, t: Dict[str, Any], num: int) -> str:
        """Formats an executive 2-line clean item without visual clutter or exposed raw hashes."""
        title = self.clean_task_title(t.get("title", "Untitled"))
        context = self.clean_context(t.get("context", ""))
        context_str = f"*{context}*" if context else ""

        due_str = self._format_relative_date(t.get("due_at")) or t.get("due_human") or "No deadline"
        hours = t.get("hours_remaining")

        def _fmt(h: float) -> str:
            total = int(round(abs(h)))
            d, hr = divmod(total, 24)
            if d == 0:
                return f"{hr}h"
            return f"{d}d" if hr == 0 else f"{d}d {hr}h"

        if hours is None:
            badge = ""
        elif hours < 0:
            badge = f"`[OVERDUE by {_fmt(hours)}]`"
        elif round(hours) == 0:
            badge = "`[DUE NOW]`"
        elif hours < 168:
            badge = f"`[{_fmt(hours)} left]`"
        else:
            badge = ""

        disp_id = self.get_display_id(t["id"])
        url = t.get("url", "")
        link = f"  <{url}|↗ Open>" if url else ""

        meta_parts = []
        if badge:
            meta_parts.append(badge)
        if context_str:
            meta_parts.append(context_str)
        meta_parts.append(f"Due: {due_str}")
        meta_parts.append(f"`#{disp_id}`")

        meta_line = " · ".join(meta_parts)
        return f"*{num}.* *{title}*{link}\n    {meta_line}"

    def build_slack_todo_blocks(self, limit: int = 8) -> List[Dict[str, Any]]:
        """Generates rich, interactive Slack Block Kit cards for the Todo list."""
        self.sync_all()
        active = self.get_active_todos()

        if not active:
            return [
                {
                    "type": "header",
                    "text": {"type": "plain_text", "text": "Argus Action Items", "emoji": False},
                },
                {
                    "type": "section",
                    "text": {"type": "mrkdwn", "text": "✨ *All caught up!* Zero pending tasks across CourseWorks, Gmail, and Career pipeline."},
                },
            ]

        p0 = [t for t in active if t.get("priority") == self.PRIORITY_P0]
        p1 = [t for t in active if t.get("priority") == self.PRIORITY_P1]
        p2 = [t for t in active if t.get("priority") in [self.PRIORITY_P2, self.PRIORITY_P3]]

        blocks: List[Dict[str, Any]] = [
            {
                "type": "header",
                "text": {"type": "plain_text", "text": f"Argus Action Items · {len(active)} Pending", "emoji": False},
            },
            {
                "type": "context",
                "elements": [
                    {
                        "type": "mrkdwn",
                        "text": f"🔴 *{len(p0)} Critical* (< 24h)   |   🟡 *{len(p1)} High* (24–72h)   |   ⚪ *{len(p2)} Upcoming*",
                    }
                ],
            },
            {"type": "divider"},
        ]

        display_tasks = active[:limit]
        for idx, t in enumerate(display_tasks, 1):
            title = self.clean_task_title(t.get("title", "Untitled"))
            context = self.clean_context(t.get("context", ""))
            due_str = self._format_relative_date(t.get("due_at")) or t.get("due_human") or "No deadline"
            hours = t.get("hours_remaining")

            badge = f"`[{hours:.0f}h left]` " if hours is not None and hours < 72 else ""
            ctx_badge = f"*{context}* · " if context else ""
            disp_id = self.get_display_id(t["id"])
            url = t.get("url", "")
            link = f" <{url}|↗>" if url else ""

            is_p0 = t.get("priority") == self.PRIORITY_P0
            priority_dot = "🔴" if is_p0 else "🟡" if t.get("priority") == self.PRIORITY_P1 else "⚪"

            blocks.append({
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": f"{priority_dot} *{idx}.* *{title}*{link}\n      {badge}{ctx_badge}Due: {due_str} · `#{disp_id}`",
                },
                "accessory": {
                    "type": "button",
                    "text": {"type": "plain_text", "text": "Done", "emoji": False},
                    "style": "primary" if is_p0 else "default",
                    "value": t["id"],
                    "action_id": "todo_complete_action",
                },
            })

        if len(active) > len(display_tasks):
            remaining_cnt = len(active) - len(display_tasks)
            blocks.append({
                "type": "context",
                "elements": [
                    {
                        "type": "mrkdwn",
                        "text": f"_...and {remaining_cnt} more upcoming tasks. Reply `@Argus todo all` or open the <http://localhost:8000|Mission Control Dashboard> to view all._",
                    }
                ],
            })

        blocks.extend([
            {"type": "divider"},
            {
                "type": "actions",
                "elements": [
                    {
                        "type": "button",
                        "text": {"type": "plain_text", "text": "Sync All", "emoji": False},
                        "action_id": "todo_sync_action",
                    },
                    {
                        "type": "button",
                        "text": {"type": "plain_text", "text": "Add Personal Task", "emoji": False},
                        "action_id": "open_add_task_modal",
                    },
                    {
                        "type": "button",
                        "text": {"type": "plain_text", "text": "Open Web Dashboard ↗", "emoji": False},
                        "url": "http://localhost:8000",
                    },
                ],
            },
            {
                "type": "context",
                "elements": [
                    {
                        "type": "mrkdwn",
                        "text": "💡 *Quick Actions:* Click *Done* button or reply `@Argus done <#>` (e.g. `@Argus done 1`). Undo via `@Argus undo <#>`.",
                    }
                ],
            },
        ])
        return blocks

    def format_briefing_snippet(self, max_items: int = 4, source: Optional[str] = None) -> str:
        """Condensed summary of top critical tasks for the Morning Briefing, optionally filtered by source."""
        self.sync_all()
        active = self.get_active_todos(source=source)[:max_items]
        if not active:
            return "• No urgent tasks pending today."

        rows = []
        for idx, t in enumerate(active, 1):
            title = self.clean_task_title(t.get("title", "Untitled"))
            due_badge = f" ({t.get('due_human')})" if t.get("due_human") else ""
            disp_id = self.get_display_id(t["id"])
            rows.append(f"• *{idx}.* *{title}*{due_badge} (`#{disp_id}`)")
        return "\n".join(rows)

    # --------------------------------------------------------------------------
    # Private Helpers
    # --------------------------------------------------------------------------

    def _calculate_courseworks_priority(self, category: str, hours_left: float) -> str:
        if hours_left <= 24:
            return self.PRIORITY_P0
        if hours_left <= 72 or category == "ASSIGNMENT":
            return self.PRIORITY_P1
        return self.PRIORITY_P2

    def _format_human_date(self, iso_str: Optional[str]) -> str:
        return self._format_relative_date(iso_str)
