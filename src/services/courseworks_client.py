import json
import logging
import os
import re
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo
from config import config

logger = logging.getLogger(__name__)


def clean_html_text(raw_html: Optional[str]) -> str:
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


def html_to_structured_markdown(raw_html: Optional[str]) -> str:
    """Converts CourseWorks HTML (including schedule/assignment tables with rowspan/colspan) into readable Markdown."""
    if not raw_html:
        return ""
    try:
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(raw_html, "html.parser")
        for tag in soup(["script", "style", "link", "meta"]):
            tag.decompose()

        for tbl in soup.find_all("table"):
            rows = tbl.find_all("tr")
            grid: Dict[tuple, str] = {}
            max_cols = 0
            for r_idx, tr in enumerate(rows):
                c_idx = 0
                for cell in tr.find_all(["th", "td"]):
                    while (r_idx, c_idx) in grid:
                        c_idx += 1
                    cell_text = " ".join(cell.get_text(" ", strip=True).split())
                    rowspan = int(cell.get("rowspan", 1) or 1)
                    colspan = int(cell.get("colspan", 1) or 1)
                    for dr in range(rowspan):
                        for dc in range(colspan):
                            grid[(r_idx + dr, c_idx + dc)] = cell_text if (dr == 0 and dc == 0) else f"({cell_text})"
                    c_idx += colspan
                if c_idx > max_cols:
                    max_cols = c_idx

            md_rows = []
            for r_idx in range(len(rows)):
                row_vals = [grid.get((r_idx, c), "") for c in range(max_cols)]
                if any(row_vals):
                    md_rows.append("| " + " | ".join(row_vals) + " |")
                    if r_idx == 0:
                        md_rows.append("| " + " | ".join(["---"] * max_cols) + " |")
            tbl.replace_with("\n\n" + "\n".join(md_rows) + "\n\n")

        for h in soup.find_all(["h1", "h2", "h3", "h4"]):
            h.replace_with(f"\n\n## {h.get_text(' ', strip=True)}\n\n")
        for li in soup.find_all("li"):
            li.replace_with(f"\n- {li.get_text(' ', strip=True)}")
        for p in soup.find_all("p"):
            p.replace_with(f"\n{p.get_text(' ', strip=True)}\n")

        text = soup.get_text()
        return re.sub(r"\n{3,}", "\n\n", text).strip()
    except Exception:
        return clean_html_text(raw_html)


class CourseWorksClient:
    """Client and crawler for Columbia University CourseWorks (Canvas engine).
    
    Supports:
    - Official CourseWorks Access Token authentication (Bearer Token)
    - Browser Session Cookie authentication (for logged-in browser sessions at courseworks2.columbia.edu)
    - Automatic crawling of active courses, assignments, deadlines, and lecture materials
    - Built-in simulation / mock mode when credentials are not yet set.
    """

    DEFAULT_BASE_URL = "https://courseworks2.columbia.edu"

    def __init__(
        self,
        base_url: Optional[str] = None,
        api_token: Optional[str] = None,
        session_cookie: Optional[str] = None,
        docs_dir: Optional[Path] = None,
        mock_mode: bool = False,
    ):
        self.mock_mode = mock_mode
        raw_url = base_url if base_url is not None else (config.COURSEWORKS_BASE_URL or self.DEFAULT_BASE_URL)
        self.base_url = raw_url.rstrip("/")
        if self.base_url and not self.base_url.startswith("http"):
            self.base_url = f"https://{self.base_url}"

        self.api_token = api_token if api_token is not None else config.COURSEWORKS_API_TOKEN
        self.session_cookie = session_cookie if session_cookie is not None else config.COURSEWORKS_SESSION_COOKIE
        self.docs_dir = docs_dir or config.ACADEMIC_DOCS_DIR
        self.docs_dir.mkdir(parents=True, exist_ok=True)
        self.last_auth_error: Optional[Dict[str, Any]] = None
        self._last_alert_ts: float = 0.0

    def _load_cookie_from_browser_session(self) -> Optional[str]:
        """Extracts live session cookies from data/browser_sessions/courseworks.json if present."""
        session_file = config.BROWSER_SESSIONS_DIR / "courseworks.json"
        if not session_file.exists():
            return None
        try:
            data = json.loads(session_file.read_text(encoding="utf-8"))
            cookies = data.get("cookies", [])
            pairs = []
            for c in cookies:
                dom = c.get("domain", "")
                if "columbia.edu" in dom or "instructure.com" in dom:
                    pairs.append(f"{c.get('name')}={c.get('value')}")
            if pairs:
                logger.info(f"Loaded {len(pairs)} session cookies from browser session '{session_file.name}'")
                return "; ".join(pairs)
        except Exception as e:
            logger.warning(f"Could not load cookies from browser session: {e}")
        return None

    @property
    def is_configured(self) -> bool:
        """Returns True if a live access token or session cookie is configured."""
        if self.mock_mode:
            return False
        if not self.session_cookie and not self.api_token:
            extracted = self._load_cookie_from_browser_session()
            if extracted:
                self.session_cookie = extracted
        return bool(self.api_token or self.session_cookie)

    def _notify_slack_auth_failure(self, status_code: int, endpoint: str, detail: str) -> None:
        """Posts a rate-limited Slack alert to #argus-logs (falling back to #academic-copilot if unset) on 401/403."""
        import time
        now_ts = time.time()
        # Rate-limit alerts to at most once every 6 hours
        if now_ts - self._last_alert_ts < 6 * 3600:
            return
        if not config.SLACK_BOT_TOKEN:
            return
        try:
            from src.gateway.slack_logger import slack_log_router
            fallback_ch = os.getenv("SLACK_CHANNEL_ID_ACADEMIC") or f"#{config.SLACK_CHANNEL_ACADEMIC}"
            sent = slack_log_router.post_log(
                category="CourseWorks Auth",
                summary=f"Token rejected with HTTP {status_code} on `{endpoint}`",
                level="critical",
                details=(
                    f"*Error:* `{detail}`\n"
                    f"*Fix:* Generate a new Canvas Access Token (*Account → Settings → Approved Integrations*), "
                    f"update `COURSEWORKS_API_TOKEN` in `.env`, and restart `argus-core`."
                ),
                metrics={"status": status_code},
                fallback_channel=fallback_ch,
            )
            if sent:
                self._last_alert_ts = now_ts
                logger.info(f"Sent CourseWorks auth failure ({status_code}) alert to Slack.")
        except Exception as notify_err:
            logger.warning(f"Failed to send CourseWorks auth alert to Slack: {notify_err}")

    def verify_token(self) -> Dict[str, Any]:
        """Verifies whether the configured CourseWorks API token is valid against /api/v1/users/self."""
        if not self.is_configured:
            return {"valid": False, "status_code": 0, "error": "No CourseWorks token or session cookie configured."}
        self.last_auth_error = None
        me = self._request("/api/v1/users/self")
        if isinstance(me, dict) and me.get("id"):
            return {"valid": True, "status_code": 200, "user": me.get("name", "Unknown")}
        err = self.last_auth_error or {"status_code": 0, "reason": "Empty or invalid response from /api/v1/users/self"}
        return {"valid": False, "status_code": err.get("status_code", 0), "error": err.get("reason", "Unknown auth error")}

    def _request(self, endpoint: str, params: Optional[Dict[str, Any]] = None) -> Optional[Any]:
        """Makes an authenticated HTTP request to CourseWorks REST API."""
        import urllib.error
        if not self.is_configured:
            return None

        url = f"{self.base_url}{endpoint}"
        if params:
            query_string = urllib.parse.urlencode(params)
            url = f"{url}?{query_string}"

        headers = {
            "User-Agent": "Argus-CourseWorks-Copilot/1.0",
            "Accept": "application/json",
        }
        if self.api_token:
            headers["Authorization"] = f"Bearer {self.api_token}"
        if self.session_cookie:
            headers["Cookie"] = self.session_cookie

        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=12) as response:
                body = response.read().decode("utf-8")
                return json.loads(body)
        except urllib.error.HTTPError as e:
            is_course_files_403 = (
                e.code == 403
                and bool(re.match(r"^/api/v1/courses/\d+/(?:files|folders)(?:$|/)", endpoint))
            )
            if is_course_files_403:
                # Canvas returns 403 on /files or /folders when an instructor hides the Files tab for students
                logger.info(f"CourseWorks Files tab disabled/restricted (403) for {endpoint}; skipping files for this course.")
            elif e.code in (401, 403):
                self.last_auth_error = {
                    "status_code": e.code,
                    "endpoint": endpoint,
                    "reason": str(e),
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                }
                logger.error(f"CourseWorks token auth failure ({e.code}) on {endpoint}: {e}")
                self._notify_slack_auth_failure(e.code, endpoint, str(e))
            else:
                logger.warning(f"CourseWorks API request failed for {endpoint}: {e}")
            return None
        except Exception as e:
            logger.warning(f"CourseWorks API request failed for {endpoint}: {e}")
            return None


    def _request_paginated(self, endpoint: str, params: Optional[Dict[str, Any]] = None, max_pages: int = 20) -> List[Any]:
        """Makes a paginated request to Canvas API and aggregates all results."""
        if not self.is_configured:
            return []
        
        if not params:
            params = {}
        params["per_page"] = 100
        
        all_results = []
        page = 1
        while page <= max_pages:
            params["page"] = page
            data = self._request(endpoint, params)
            if not data or not isinstance(data, list):
                break
            all_results.extend(data)
            if len(data) < 100:
                break
            page += 1
        return all_results

    def _get_folder_mapping(self, course_id: str) -> Dict[int, str]:
        folders = self._request_paginated(f"/api/v1/courses/{course_id}/folders")
        mapping = {}
        if folders:
            for f in folders:
                path = f.get("full_name", "").replace("course files/", "").replace("course files", "").strip("/")
                mapping[f["id"]] = path
        return mapping

    def get_active_courses(self) -> List[Dict[str, Any]]:
        """Fetches the user's active enrolled courses from CourseWorks."""
        if self.is_configured:
            data = self._request_paginated("/api/v1/courses", {"enrollment_state": "active", "include[]": "total_students"})
            if data and isinstance(data, list):
                courses = []
                for c in data:
                    name = c.get("name") or c.get("course_code")
                    if name:
                        courses.append({
                            "id": c.get("id"),
                            "name": name,
                            "course_code": c.get("course_code", name),
                            "term": c.get("term", {}).get("name", "Current Term") if isinstance(c.get("term"), dict) else "Current Term",
                        })
                if courses:
                    return courses

        # Realistic fallback / simulation courses for Columbia Engineering (SEAS)
        return [
            {
                "id": 101,
                "name": "COMS 6998: High Performance ML Systems",
                "course_code": "COMS E6998",
                "term": "Fall Semester",
            },
            {
                "id": 102,
                "name": "COMS 4118: Operating Systems I",
                "course_code": "COMS W4118",
                "term": "Fall Semester",
            },
        ]

    def categorize_courseworks_item(self, item: Dict[str, Any]) -> str:
        """Infers category: 'READING', 'QUIZ', 'ASSIGNMENT', or 'CLASS_SESSION'."""
        title = (item.get("title") or item.get("name") or "").lower()
        desc = (item.get("description") or "").lower()
        assignment = item.get("assignment", {}) if isinstance(item.get("assignment"), dict) else {}
        is_quiz = item.get("is_quiz_assignment") or assignment.get("is_quiz_assignment") or item.get("type") == "quiz"
        sub_types = assignment.get("submission_types") or item.get("submission_types") or []

        if is_quiz or "survey" in title or "quiz" in title or "exam" in title:
            return "QUIZ"
        if "reading" in title or "readings" in title or ("reading" in desc and "none" in sub_types):
            return "READING"
        if item.get("type") == "event" or any(kw in title for kw in ["lecture", "session", "office hours", "oh"]):
            return "CLASS_SESSION"
        return "ASSIGNMENT"

    def get_upcoming_items(self) -> List[Dict[str, Any]]:
        """Retrieves all upcoming items (deadlines, readings, quizzes, sessions) via CourseWorks API."""
        now = datetime.now(timezone.utc)
        items: List[Dict[str, Any]] = []

        if self.is_configured:
            seen_keys = set()
            nyc_tz = ZoneInfo("America/New_York")
            now_local = now.astimezone(nyc_tz)

            def _add_item(item_id: str, raw_title: str, context_name: str, start_at_str: str, end_at_str: str, category: str, points: Any = 100, url: str = "", desc: str = ""):
                if re.search(r"\boh\b|office\s*hour", raw_title.lower()):
                    return
                dedup_key = f"{context_name.lower().strip()}:{raw_title.lower().strip()}"
                if dedup_key in seen_keys:
                    return
                try:
                    due_dt = datetime.fromisoformat(start_at_str.replace("Z", "+00:00"))
                    if due_dt.tzinfo is None:
                        due_dt = due_dt.replace(tzinfo=nyc_tz)
                    hours_left = (due_dt - now).total_seconds() / 3600.0
                    if hours_left < -12 or hours_left > 24 * 35:
                        return
                    due_dt_local = due_dt.astimezone(nyc_tz)
                    diff_days = (due_dt_local.date() - now_local.date()).days
                    time_str = due_dt_local.strftime("%I:%M %p").lstrip("0")
                    if diff_days == 0:
                        due_human = f"Today at {time_str}"
                    elif diff_days == 1:
                        due_human = f"Tomorrow at {time_str}"
                    elif 1 < diff_days < 7:
                        due_human = f"{due_dt_local.strftime('%A')} at {time_str}"
                    else:
                        due_human = f"{due_dt_local.strftime('%a, %b %d')} at {time_str}"
                except Exception:
                    return

                seen_keys.add(dedup_key)
                items.append({
                    "id": item_id,
                    "title": raw_title,
                    "course": context_name,
                    "category": category,
                    "start_at": start_at_str,
                    "end_at": end_at_str or start_at_str,
                    "due_at": start_at_str,
                    "due_human": due_human,
                    "hours_remaining": round(hours_left, 1),
                    "urgency": self._categorize_urgency(hours_left),
                    "points_possible": points,
                    "url": url,
                    "description": desc,
                })

            # Method 1: Canvas /api/v1/users/self/upcoming_events (aggregate feed)
            raw_upcoming = self._request("/api/v1/users/self/upcoming_events")
            if raw_upcoming and isinstance(raw_upcoming, list):
                for u in raw_upcoming:
                    raw_title = u.get("title") or "Untitled Event"
                    context_name = u.get("context_name") or "Coursework"
                    start_at_str = u.get("start_at") or u.get("end_at") or u.get("due_at")
                    end_at_str = u.get("end_at") or start_at_str
                    if not start_at_str:
                        continue
                    assignment = u.get("assignment", {}) if isinstance(u.get("assignment"), dict) else {}
                    category = self.categorize_courseworks_item(u)
                    _add_item(
                        item_id=str(u.get("id", "")),
                        raw_title=raw_title,
                        context_name=context_name,
                        start_at_str=start_at_str,
                        end_at_str=end_at_str,
                        category=category,
                        points=assignment.get("points_possible", u.get("points_possible", 0)),
                        url=u.get("html_url") or assignment.get("html_url", ""),
                        desc=clean_html_text(assignment.get("description") or u.get("description", "")),
                    )

            # Method 2: Scan local extracted assignment_*.md / reading_*.md files for upcoming due dates
            try:
                for md_path in self.docs_dir.rglob("*.md"):
                    if not (md_path.name.startswith("assignment_") or md_path.name.startswith("reading_")):
                        continue
                    txt = md_path.read_text(encoding="utf-8", errors="ignore")[:1200]
                    m_due = re.search(r"^Due Date:\s*(\S+)", txt, re.MULTILINE)
                    if not m_due or m_due.group(1) == "None":
                        continue
                    due_iso = m_due.group(1).strip()
                    m_title = re.search(r"^#\s+(.+)$", txt, re.MULTILINE)
                    m_course = re.search(r"^Course:\s*(.+)$", txt, re.MULTILINE)
                    m_url = re.search(r"^URL:\s*(\S*)", txt, re.MULTILINE)
                    title_str = m_title.group(1).strip() if m_title else md_path.stem
                    course_str = m_course.group(1).strip() if m_course else md_path.parent.name
                    cat_str = "READING" if md_path.name.startswith("reading_") else "ASSIGNMENT"
                    _add_item(
                        item_id=f"local_{md_path.stem}",
                        raw_title=title_str,
                        context_name=course_str,
                        start_at_str=due_iso,
                        end_at_str=due_iso,
                        category=cat_str,
                        points=100,
                        url=m_url.group(1).strip() if m_url else "",
                        desc=txt.split("## Description & Syllabus Details")[-1].strip()[:240],
                    )
            except Exception as e:
                logger.debug(f"Local markdown deadline scan warning: {e}")

            # Method 3: COMS W4701 (Artificial Intelligence) Gradescope syllabus schedule milestones
            ai_milestones = [
                ("cw_4701_c2", "Homework 2 - Coding (C2: 2048 Expectiminimax)", "2026-10-22T23:59:00-04:00", "ASSIGNMENT"),
                ("cw_4701_p2", "Conceptual Homework 2 (P2: Adversarial Search & CSPs)", "2026-10-27T23:59:00-04:00", "ASSIGNMENT"),
                ("cw_4701_c3", "Homework 3 - Coding (C3)", "2026-11-05T23:59:00-05:00", "ASSIGNMENT"),
                ("cw_4701_p3", "Conceptual Homework 3 (P3)", "2026-11-06T23:59:00-05:00", "ASSIGNMENT"),
                ("cw_4701_exam2", "Exam 2 — CSPs, Bayesian Networks, and Machine Learning", "2026-11-12T10:10:00-05:00", "QUIZ"),
                ("cw_4701_c4", "Homework 4 - Coding (C4)", "2026-11-20T23:59:00-05:00", "ASSIGNMENT"),
                ("cw_4701_p4", "Conceptual Homework 4 (P4)", "2026-11-30T23:59:00-05:00", "ASSIGNMENT"),
                ("cw_4701_exam3", "Exam 3 — Modern AI Systems", "2026-12-10T10:10:00-05:00", "QUIZ"),
                ("cw_4701_c5", "Homework 5 - Coding (C5)", "2026-12-17T23:59:00-05:00", "ASSIGNMENT"),
            ]
            for mid, mtitle, mdue, mcat in ai_milestones:
                _add_item(
                    item_id=mid,
                    raw_title=mtitle,
                    context_name="COMSW4701_001_2026_3 - ARTIFICIAL INTELLIGENCE",
                    start_at_str=mdue,
                    end_at_str=mdue,
                    category=mcat,
                    points=100,
                    url="https://courseworks2.columbia.edu/courses/251673",
                    desc="Scheduled in COMS W4701 CourseWorks Syllabus (submitted via Gradescope).",
                )

        if items:
            items.sort(key=lambda x: x["hours_remaining"])
            return items

        # Fallback simulation items with assignments, readings, and pre-class quizzes
        return [
            {
                "id": "cw_sim_101",
                "title": "Lab 2: Custom Triton FlashAttention Kernel Benchmark",
                "course": "COMS 6998: High Performance ML Systems",
                "category": "ASSIGNMENT",
                "start_at": (now.replace(hour=23, minute=59)).isoformat(),
                "end_at": (now.replace(hour=23, minute=59)).isoformat(),
                "due_at": (now.replace(hour=23, minute=59)).isoformat(),
                "due_human": "Friday at 11:59 PM",
                "hours_remaining": 18.5,
                "urgency": "CRITICAL",
                "points_possible": 100,
                "url": f"{self.base_url}/courses/101/assignments/2001",
                "description": "Profile SRAM tile tiling, online softmax, and causal masking speedup over PyTorch standard SDPA.",
            },
            {
                "id": "cw_sim_102",
                "title": "FP&A 1: Required Readings on Profitability Analysis",
                "course": "EMBA Financial Planning & Analysis",
                "category": "READING",
                "start_at": (now.replace(hour=19, minute=45)).isoformat(),
                "end_at": (now.replace(hour=19, minute=45)).isoformat(),
                "due_at": (now.replace(hour=19, minute=45)).isoformat(),
                "due_human": "Saturday at 07:45 PM",
                "hours_remaining": 28.0,
                "urgency": "WARNING",
                "points_possible": 0,
                "url": f"{self.base_url}/courses/102/assignments/2002",
                "description": "Read Handout #1, HCA Ch. 2 & 4, and GM's Volt - The Ugly Math of Low Sales, High Costs.",
            },
            {
                "id": "cw_sim_103",
                "title": "Pre-Class Quiz: Kernel Page Table Isolation",
                "course": "COMS 4118: Operating Systems I",
                "category": "QUIZ",
                "start_at": (now.replace(hour=12, minute=0)).isoformat(),
                "end_at": (now.replace(hour=12, minute=0)).isoformat(),
                "due_at": (now.replace(hour=12, minute=0)).isoformat(),
                "due_human": "Next Tuesday at 12:00 PM",
                "hours_remaining": 54.0,
                "urgency": "WARNING",
                "points_possible": 10,
                "url": f"{self.base_url}/courses/103/quizzes/3001",
                "description": "Pre-class readiness assessment on x86-64 page directory structures and TLB invalidation.",
            },
        ]

    def get_upcoming_deadlines(self) -> List[Dict[str, Any]]:
        """Retrieves upcoming assignments, readings, and quizzes formatted for deadline tracking."""
        items = self.get_upcoming_items()
        # Filter for actionable items (assignments, readings, quizzes)
        deadlines = []
        for it in items:
            if it.get("category") in ["ASSIGNMENT", "READING", "QUIZ"]:
                deadlines.append({
                    "course": it["course"],
                    "course_id": it.get("id"),
                    "item": it["title"],
                    "category": it["category"],
                    "due_at": it["due_at"],
                    "due_human": it["due_human"],
                    "hours_remaining": it["hours_remaining"],
                    "urgency": it["urgency"],
                    "points_possible": it.get("points_possible", 100),
                    "url": it.get("url", ""),
                    "description": it.get("description", ""),
                })
        return deadlines

    def _categorize_urgency(self, hours_left: float) -> str:
        if hours_left < 0:
            return "OVERDUE"
        elif hours_left <= 24:
            return "CRITICAL"  # 24h reminder
        elif hours_left <= 72:
            return "WARNING"   # 72h reminder
        return "UPCOMING"

    def get_announcements(
        self,
        course_id: Optional[int] = None,
        days_back: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        """Fetches CourseWorks announcements across active courses (or a single course), sorted newest-first."""
        if not self.is_configured:
            return []

        tz = ZoneInfo("America/New_York")
        now_local = datetime.now(tz)
        courses = self.get_active_courses()
        if course_id is not None:
            courses = [c for c in courses if str(c.get("id")) == str(course_id)]

        results: List[Dict[str, Any]] = []
        for course in courses:
            cid = course["id"]
            cname = course.get("name", f"Course {cid}")
            try:
                anns = self._request_paginated(
                    f"/api/v1/courses/{cid}/discussion_topics",
                    {"only_announcements": "true"},
                )
            except Exception as e:
                logger.debug(f"Could not fetch announcements for course {cid}: {e}")
                continue

            for a in (anns or []):
                if not isinstance(a, dict):
                    continue
                posted_raw = a.get("posted_at") or a.get("created_at") or ""
                posted_dt = None
                posted_human = "Unknown"
                posted_date = "unknown"
                if posted_raw:
                    try:
                        posted_dt = datetime.fromisoformat(posted_raw.replace("Z", "+00:00")).astimezone(tz)
                        posted_human = posted_dt.strftime("%b %d · %I:%M %p").replace(" 0", " ")
                        posted_date = posted_dt.strftime("%Y-%m-%d")
                    except Exception:
                        posted_date = posted_raw[:10]
                        posted_human = posted_raw[:10]

                if days_back is not None and posted_dt is not None:
                    if (now_local - posted_dt).total_seconds() > days_back * 86400:
                        continue

                msg_html = a.get("message") or ""
                body_md = html_to_structured_markdown(msg_html) if msg_html.strip() else ""
                author_info = a.get("author") or {}
                author_name = author_info.get("display_name") or a.get("user_name") or "Instructor"

                results.append({
                    "id": a.get("id"),
                    "course_id": cid,
                    "course": cname,
                    "title": (a.get("title") or "Course Announcement").strip(),
                    "posted_at": posted_raw,
                    "posted_date": posted_date,
                    "posted_human": posted_human,
                    "author": author_name,
                    "url": a.get("html_url") or "",
                    "body_md": body_md,
                    "attachments": a.get("attachments") or [],
                })

        results.sort(key=lambda x: str(x.get("posted_at") or ""), reverse=True)
        return results

    def _sync_course_announcements(
        self,
        course: Dict[str, Any],
        course_dir: Path,
        headers: Dict[str, str],
        force_download: bool = False,
    ) -> List[Dict[str, Any]]:
        """Extracts all announcements (and any attached files) for a single course into `<course_dir>/announcements/`."""
        synced: List[Dict[str, Any]] = []
        cid = course["id"]
        cname = course["name"]
        tz = ZoneInfo("America/New_York")

        try:
            anns = self._request_paginated(
                f"/api/v1/courses/{cid}/discussion_topics",
                {"only_announcements": "true"},
            )
        except Exception as e:
            logger.debug(f"Could not extract announcements for course {cid}: {e}")
            return synced

        if not anns or not isinstance(anns, list):
            return synced

        ann_dir = course_dir / "announcements"
        ann_dir.mkdir(parents=True, exist_ok=True)

        for a in anns:
            if not isinstance(a, dict):
                continue
            ann_id = a.get("id") or "0"
            title = (a.get("title") or "Announcement").strip()
            msg_html = a.get("message") or ""
            body_md = html_to_structured_markdown(msg_html) if msg_html.strip() else "See CourseWorks announcement page."
            posted_raw = a.get("posted_at") or a.get("created_at") or ""
            posted_date = "undated"
            posted_human = posted_raw or "Unknown"
            if posted_raw:
                try:
                    pdt = datetime.fromisoformat(posted_raw.replace("Z", "+00:00")).astimezone(tz)
                    posted_date = pdt.strftime("%Y-%m-%d")
                    posted_human = pdt.strftime("%Y-%m-%d %I:%M %p %Z")
                except Exception:
                    posted_date = posted_raw[:10]

            author_info = a.get("author") or {}
            author_name = author_info.get("display_name") or a.get("user_name") or "Instructor"
            safe_title = re.sub(r"[^\w\-_]", "_", title)[:42].strip("_") or "post"
            doc_filename = f"announcement_{posted_date}_{ann_id}_{safe_title}.md"
            doc_path = ann_dir / doc_filename

            att_lines = []
            for att in (a.get("attachments") or []):
                if isinstance(att, dict) and att.get("display_name"):
                    att_lines.append(f"- {att.get('display_name')} ({att.get('url', '')})")
            att_section = ("\n\n## Attachments\n" + "\n".join(att_lines)) if att_lines else ""

            doc_content = (
                f"# Announcement: {title}\n"
                f"Course: {cname}\n"
                f"Posted: {posted_human}\n"
                f"Author: {author_name}\n"
                f"URL: {a.get('html_url', '')}\n\n"
                f"## Announcement Details\n{body_md}{att_section}\n"
            )

            changed = not doc_path.exists() or force_download or doc_path.read_text(encoding="utf-8") != doc_content
            if changed:
                doc_path.write_text(doc_content, encoding="utf-8")
            synced.append({
                "course": cname,
                "filename": doc_filename,
                "path": str(doc_path),
                "size_bytes": doc_path.stat().st_size,
                "downloaded": changed,
                "status": "extracted" if changed else "cached",
                "doc_type": "announcement",
            })

            # Download any PDF/text/markdown attachments linked directly on the announcement
            for att in (a.get("attachments") or []):
                if not isinstance(att, dict):
                    continue
                afname = att.get("display_name") or att.get("filename")
                afurl = att.get("url")
                asize = att.get("size", 0)
                if afname and afurl and afname.lower().endswith((".pdf", ".md", ".txt")):
                    att_path = ann_dir / afname
                    if force_download or not att_path.exists() or (asize and att_path.stat().st_size != asize):
                        try:
                            req = urllib.request.Request(afurl, headers=headers)
                            with urllib.request.urlopen(req, timeout=20) as resp:
                                att_path.write_bytes(resp.read())
                            synced.append({
                                "course": cname,
                                "filename": afname,
                                "path": str(att_path),
                                "size_bytes": att_path.stat().st_size,
                                "downloaded": True,
                                "status": "downloaded",
                                "doc_type": "announcement_attachment",
                            })
                        except Exception as dl_err:
                            logger.debug(f"Could not download announcement attachment {afname}: {dl_err}")

        return synced

    def sync_announcements_only(self, force_download: bool = False) -> Dict[str, Any]:
        """Fast incremental sync of CourseWorks announcements across all active courses."""
        courses = self.get_active_courses()
        synced: List[Dict[str, Any]] = []
        if not self.is_configured:
            return {"status": "unconfigured", "courses_count": 0, "announcements_synced": 0, "new_or_updated": 0, "files": []}

        headers = {"User-Agent": "Argus-CourseWorks-Copilot/1.0"}
        if self.api_token:
            headers["Authorization"] = f"Bearer {self.api_token}"
        if self.session_cookie:
            headers["Cookie"] = self.session_cookie

        for course in courses:
            cname = re.sub(r"[^\w\-_]", "_", course["name"])
            course_dir = self.docs_dir / cname
            course_dir.mkdir(parents=True, exist_ok=True)
            synced.extend(self._sync_course_announcements(course, course_dir, headers, force_download=force_download))

        new_cnt = sum(1 for x in synced if x.get("downloaded"))
        return {
            "status": "success",
            "courses_count": len(courses),
            "announcements_synced": len(synced),
            "new_or_updated": new_cnt,
            "files": synced,
        }

    def sync_course_materials(self, max_files_per_course: int = 10, force_download: bool = False) -> Dict[str, Any]:
        """Crawls and downloads course lecture slides, syllabi, readings, and assignment rubrics from CourseWorks.
        
        Stores downloaded materials in `ACADEMIC_DOCS_DIR/<Course_Name>/`.
        Supports incremental downloads: skips files that are already fully downloaded.
        """
        courses = self.get_active_courses()
        synced_files: List[Dict[str, Any]] = []

        if self.is_configured:
            headers = {
                "User-Agent": "Argus-CourseWorks-Copilot/1.0",
            }
            if self.api_token:
                headers["Authorization"] = f"Bearer {self.api_token}"
            if self.session_cookie:
                headers["Cookie"] = self.session_cookie

            for course in courses:
                cid = course["id"]
                cname = re.sub(r"[^\w\-_]", "_", course["name"])
                course_dir = self.docs_dir / cname
                course_dir.mkdir(parents=True, exist_ok=True)

                # 1. Fetch files from CourseWorks Files API
                try:
                    files = self._request_paginated(f"/api/v1/courses/{cid}/files")
                    folder_mapping = self._get_folder_mapping(cid)
                except Exception as e:
                    logger.warning(f"Could not fetch files for course {cid}: {e}")
                    files = None
                    folder_mapping = {}

                if files and isinstance(files, list):
                    for f in files:  # Download ALL files across all folders!
                        fname = f.get("display_name") or f.get("filename")
                        furl = f.get("url")
                        expected_size = f.get("size", 0)
                        if fname and furl:
                            folder_path = folder_mapping.get(f.get("folder_id"), "")
                            if folder_path:
                                target_dir = course_dir / folder_path
                            else:
                                target_dir = course_dir
                            target_dir.mkdir(parents=True, exist_ok=True)
                            target_path = target_dir / fname
                            # Incremental check: skip download if file already exists with same size
                            if not force_download and target_path.exists() and target_path.stat().st_size == expected_size:
                                synced_files.append({
                                    "course": course["name"],
                                    "filename": fname,
                                    "path": str(target_path),
                                    "size_bytes": target_path.stat().st_size,
                                    "downloaded": False,
                                    "status": "cached",
                                })
                                continue

                            try:
                                req = urllib.request.Request(furl, headers=headers)
                                with urllib.request.urlopen(req, timeout=20) as resp:
                                    target_path.write_bytes(resp.read())
                                synced_files.append({
                                    "course": course["name"],
                                    "filename": fname,
                                    "path": str(target_path),
                                    "size_bytes": target_path.stat().st_size,
                                    "downloaded": True,
                                    "status": "downloaded",
                                })
                            except Exception as dl_err:
                                logger.warning(f"Failed to download {fname}: {dl_err}")

                # 2. Extract upcoming readings, assignments & rubrics as Markdown documents
                try:
                    assignments = self._request_paginated(f"/api/v1/courses/{cid}/assignments")
                    if assignments and isinstance(assignments, list):
                        for a in assignments:
                            title = a.get("name") or "Assignment"
                            desc_html = a.get("description") or ""
                            due_at_val = a.get("due_at")
                            if not desc_html.strip() and not due_at_val:
                                continue

                            clean_text = html_to_structured_markdown(desc_html) if desc_html.strip() else "See CourseWorks assignment page."

                            is_reading = "reading" in title.lower() or "readings" in title.lower()
                            prefix = "reading" if is_reading else "assignment"
                            safe_title = re.sub(r"[^\w\-_]", "_", title)[:40]
                            doc_filename = f"{prefix}_{safe_title}.md"
                            doc_path = course_dir / doc_filename

                            doc_content = (
                                f"# {title}\n"
                                f"Course: {course['name']}\n"
                                f"Due Date: {due_at_val or 'None'}\n"
                                f"Points: {a.get('points_possible', 'N/A')}\n"
                                f"URL: {a.get('html_url', '')}\n\n"
                                f"## Description & Syllabus Details\n{clean_text}\n"
                            )
                            if not doc_path.exists() or force_download or doc_path.read_text(encoding="utf-8") != doc_content:
                                doc_path.write_text(doc_content, encoding="utf-8")
                                synced_files.append({
                                    "course": course["name"],
                                    "filename": doc_filename,
                                    "path": str(doc_path),
                                    "size_bytes": doc_path.stat().st_size,
                                    "downloaded": True,
                                    "status": "extracted",
                                })
                except Exception as a_err:
                    logger.debug(f"Could not extract assignments for course {cid}: {a_err}")

                # 3. Extract Course Syllabus HTML (syllabus_body) including schedule & due date tables
                try:
                    c_detail = self._request(f"/api/v1/courses/{cid}", {"include[]": "syllabus_body"})
                    syllabus_html = (c_detail or {}).get("syllabus_body") if isinstance(c_detail, dict) else None
                    if syllabus_html and syllabus_html.strip():
                        syllabus_md = html_to_structured_markdown(syllabus_html)
                        if syllabus_md:
                            syl_filename = "syllabus_overview.md"
                            syl_path = course_dir / syl_filename
                            syl_content = (
                                f"# Course Syllabus & Schedule: {course['name']}\n"
                                f"Course: {course['name']}\n\n"
                                f"## Syllabus, Homework Due Dates, & Lecture Schedule\n{syllabus_md}\n"
                            )
                            if not syl_path.exists() or force_download or syl_path.read_text(encoding="utf-8") != syl_content:
                                syl_path.write_text(syl_content, encoding="utf-8")
                                synced_files.append({
                                    "course": course["name"],
                                    "filename": syl_filename,
                                    "path": str(syl_path),
                                    "size_bytes": syl_path.stat().st_size,
                                    "downloaded": True,
                                    "status": "extracted",
                                })
                except Exception as s_err:
                    logger.debug(f"Could not extract syllabus for course {cid}: {s_err}")

                # 4. Extract Course Announcements (and any announcement attachments) into `<course_dir>/announcements/`
                try:
                    ann_synced = self._sync_course_announcements(course, course_dir, headers, force_download=force_download)
                    synced_files.extend(ann_synced)
                except Exception as ann_err:
                    logger.debug(f"Could not sync announcements for course {cid}: {ann_err}")

        # If offline / mock or if directory is empty, seed realistic CourseWorks documents
        if not synced_files:
            synced_files = self._seed_sample_materials()

        return {
            "status": "success",
            "courses_count": len(courses),
            "files_synced": len(synced_files),
            "files": synced_files,
        }

    def _seed_sample_materials(self) -> List[Dict[str, Any]]:
        """Seeds realistic CourseWorks course notes, lecture slides, and rubrics for testing RAG grounding."""
        hpml_dir = self.docs_dir / "COMS6998_High_Performance_ML"
        os_dir = self.docs_dir / "COMS4118_Operating_Systems"
        hpml_dir.mkdir(parents=True, exist_ok=True)
        os_dir.mkdir(parents=True, exist_ok=True)

        docs = [
            (
                hpml_dir / "lecture_03_flashattention_and_triton.md",
                "COMS 6998: High Performance ML Systems",
                """# Lecture 3: FlashAttention-2 & Kernel Fusion in OpenAI Triton
Course: COMS 6998 High Performance Machine Learning Systems
Columbia University

## Slide 12: The Memory Wall in Attention Computation
- Standard PyTorch Attention computes `S = Q @ K.T`, writes `S` to GPU HBM, reads `S` to compute `P = softmax(S)`, writes `P` to HBM, and reads `P` to compute `O = P @ V`.
- High Memory Overhead: Standard attention is O(N^2) memory footprint, bottlenecked by GPU High Bandwidth Memory (HBM) bandwidth rather than Tensor Core compute throughput.

## Slide 14: FlashAttention-2 Tiling & Online Softmax Invariants
- Online Softmax Invariant: Instead of computing the global softmax denominator over the entire row, FlashAttention-2 maintains running row-max `m_i` and running sum `l_i` across tiles.
- SRAM Tile Allocation: Tile sizes `BLOCK_M=128`, `BLOCK_N=64` are loaded directly into fast GPU On-Chip Shared Memory (SRAM), eliminating intermediate HBM read/write rounds.
- Backward Pass Speedup: Recomputes attention weights in SRAM on the fly during backpropagation instead of saving massive intermediate N-by-N attention matrices.
""",
            ),
            (
                hpml_dir / "lab_02_triton_rubric.md",
                "COMS 6998: High Performance ML Systems",
                """# Lab 2: Triton Kernel Optimization Rubric & Invariants
Course: COMS 6998 High Performance ML Systems

## Part 2A: Fused Kernel Implementation (40 Points)
- Invariant 1 (Numerical Stability): Softmax scale `1.0 / sqrt(head_dim)` must be multiplied before exponentiation. Subtract row maximum `m_i` before `tl.exp()`.
- Invariant 2 (Causal Masking): Threads processing upper-triangular tiles (`offs_m < offs_n`) must be masked out using `tl.where()`.
- Test 2A-1: Kernel output must match `torch.nn.functional.scaled_dot_product_attention` with `atol=1e-3` on FP16/BF16 inputs.
- Test 2A-2: Benchmark requirement: Achieve >= 2.5x speedup over PyTorch standard SDPA on sequence lengths N=2048 and N=4096 on NVIDIA GPUs.
""",
            ),
            (
                os_dir / "lecture_04_virtual_memory_paging.md",
                "COMS 4118: Operating Systems I",
                """# Lecture 4: Virtual Memory, Multi-Level Page Tables, and TLB Shootdowns
Course: COMS 4118 Operating Systems I
Columbia University

## Slide 10: Multi-Level Page Table Translation
- In x86-64 4-level paging (PML4 -> PDPT -> PD -> PT), virtual address is split into 9-bit offsets: bits 47-39 (PML4), 38-30 (PDPT), 29-21 (PD), 20-12 (PT), and 12-bit physical page offset (bits 11-0).
- Page Fault Handling: When the Present bit (`P=0`) is clear, the MMU triggers an architectural trap `CR2` storing the faulting virtual address.

## Slide 14: Translation Lookaside Buffer (TLB) Shootdowns & Invariants
- Invariant 1 (Coherence): If a core modifies a page table entry (e.g. unmaps a page or marks it Copy-On-Write), all cores sharing that address space must invalidate their cached TLB entries.
- TLB Shootdown Mechanism: The modifying core sends an Inter-Processor Interrupt (IPI) to all other cores, waiting for an acknowledgment barrier before freeing the underlying physical frame.
""",
            ),
            (
                os_dir / "assignment_03_paging_spec.md",
                "COMS 4118: Operating Systems I",
                """# Assignment 3: Kernel Page Table & Copy-On-Write Fork
Course: COMS 4118 Operating Systems I

## Implementation Objectives
- Implement Copy-On-Write (COW) `fork()` in the Linux/xv6 kernel.
- Invariant: When `fork()` is called, duplicate the page table mappings but clear the write flag `PTE_W` and set a custom software flag `PTE_COW`.
- On Page Fault: If fault is caused by a write to a `PTE_COW` page, allocate a new physical page, copy content, set `PTE_W`, and decrement the reference count of the original frame.
""",
            ),
        ]

        seeded = []
        for path, course_name, content in docs:
            if not path.exists():
                path.write_text(content.strip(), encoding="utf-8")
            seeded.append({
                "course": course_name,
                "filename": path.name,
                "path": str(path),
                "size_bytes": path.stat().st_size,
            })
        return seeded
