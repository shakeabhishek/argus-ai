import logging
import re
from pathlib import Path
from typing import Any, Dict, List, Optional
from config import config
from src.agents.base import BaseAgent
from src.memory.vector_store import ArgusVectorStore
from src.services.academic_ingestor import AcademicIngestor
from src.services.courseworks_client import CourseWorksClient
from src.services.google_workspace import GoogleWorkspaceClient
from src.browser.tool import BrowserTool

logger = logging.getLogger(__name__)


class AcademicAgent(BaseAgent):
    """Grounded Academic Co-Pilot connected to Columbia CourseWorks LMS and Qdrant RAG Memory.
    
    Capabilities:
    1. Crawls CourseWorks for enrolled courses, assignments, readings, and lecture materials.
    2. Incremental change detection and indexing into Qdrant (`domain='academic'`).
    3. Two-stage hybrid retrieval & reranker with exact slide/page citations.
    4. Auto-syncs deadlines, readings, and pre-class quizzes to Google Calendar with 24h/3h alerts.
    5. Headless/headed Browser Automation for Canvas SSO, Duo 2FA, and interactive tasks.
    """

    SYSTEM_PROMPT = """You are the Academic Co-Pilot for an advanced Computer Science, Business, & AI Systems degree at Columbia University, fully grounded in CourseWorks.
Your objectives:
1. Ground every answer in the course's exact lecture materials, slides, syllabi, and notation conventions.
2. Cite the numbered SOURCES you are given as [n] after each claim (e.g. [2]); Argus adds the full source list itself.
3. Structure every explanation cleanly with numbered bold section headers, clear visual spacing, and zero text blobs:
   - Present key standalone equations inside a ```latex ... ``` fenced block so Argus renders a crisp typeset LaTeX formula card.
   - Present short inline formulas inside backticks (`Rate × Quantity`).
   - Present multi-method comparisons (e.g. Actual vs. Normal vs. Budgeted Costing, or algorithm complexity comparisons) as a Markdown pipe table (`| Method | Direct | Overhead |`) so Argus renders an aligned monospace table instead of repetitive nested bullets.
4. Act as an expert Socratic tutor: explain underlying theory, formal invariants, numerical examples, and implementation tradeoffs."""

    def __init__(
        self,
        vector_store: Optional[ArgusVectorStore] = None,
        courseworks_client: Optional[CourseWorksClient] = None,
        ingestor: Optional[AcademicIngestor] = None,
        browser: Optional[BrowserTool] = None,
        workspace_client: Optional[GoogleWorkspaceClient] = None,
    ):
        super().__init__(
            name="AcademicAgent",
            role="Academic Co-Pilot & CourseWorks RAG Specialist",
            system_prompt=self.SYSTEM_PROMPT,
        )
        self.vector_store = vector_store or ArgusVectorStore()
        self.courseworks = courseworks_client or CourseWorksClient()
        self.ingestor = ingestor or AcademicIngestor(vector_store=self.vector_store)
        self.browser = browser or BrowserTool()
        self.workspace = workspace_client or GoogleWorkspaceClient()

    def browse_courseworks(
        self,
        path: str = "",
        steps: Optional[List[str]] = None,
        headed: bool = False,
    ) -> Dict[str, Any]:
        """Automates CourseWorks interactions via the Browser Sidecar with the 'courseworks' session."""
        target_url = f"{config.COURSEWORKS_BASE_URL}/{path.lstrip('/')}"
        run_steps = steps or [
            f"goto {target_url}",
            "wait 1500",
            "screenshot data/browser_sessions/courseworks_latest.png",
        ]
        res = self.browser.execute_run(
            steps=run_steps,
            session_name="courseworks",
            headed=headed,
        )
        return res.to_dict()

    def get_upcoming_deadlines(self) -> List[Dict[str, Any]]:
        """Queries CourseWorks LMS or stored schedule for assignments and due dates."""
        return self.courseworks.get_upcoming_deadlines()

    def format_deadlines_summary(self, query: str = "") -> str:
        """Formats upcoming deadlines filtered by timeframe (today, tomorrow, this week, etc.) with urgency badges."""
        from datetime import datetime, timedelta, timezone
        from zoneinfo import ZoneInfo

        all_deadlines = self.get_upcoming_deadlines()
        if not all_deadlines:
            return "🎉 *No upcoming school deadlines found on CourseWorks!*"

        q_low = (query or "").lower()
        nyc_tz = ZoneInfo("America/New_York")
        now_local = datetime.now(nyc_tz)
        today_date = now_local.date()

        window_label = "Upcoming (Next 14 Days)"
        filter_mode = "default"
        if any(w in q_low for w in ["today", "tonight"]):
            filter_mode = "today"
            window_label = f"Today ({now_local.strftime('%A, %b %d')})"
        elif "tomorrow" in q_low:
            filter_mode = "tomorrow"
            tom = today_date + timedelta(days=1)
            window_label = f"Tomorrow ({tom.strftime('%A, %b %d')})"
        elif any(w in q_low for w in ["this week", "next 7 days", "next week"]):
            if "next week" in q_low:
                filter_mode = "next_week"
                window_label = "Next Week (Days 7–14)"
            else:
                filter_mode = "this_week"
                window_label = "This Week (Next 7 Days)"
        elif any(w in q_low for w in ["all ", "everything", "entire semester", "full list"]):
            filter_mode = "all"
            window_label = "All Upcoming Deadlines"

        filtered = []
        for d in all_deadlines:
            due_str = d.get("due_at") or ""
            try:
                due_dt = datetime.fromisoformat(due_str.replace("Z", "+00:00"))
                if due_dt.tzinfo is None:
                    due_dt = due_dt.replace(tzinfo=timezone.utc)
                due_local = due_dt.astimezone(nyc_tz)
                diff_days = (due_local.date() - today_date).days
            except Exception:
                diff_days = 0

            if filter_mode == "today" and diff_days != 0:
                continue
            elif filter_mode == "tomorrow" and diff_days != 1:
                continue
            elif filter_mode == "this_week" and not (0 <= diff_days <= 7):
                continue
            elif filter_mode == "next_week" and not (7 <= diff_days <= 14):
                continue
            elif filter_mode == "default" and not (0 <= diff_days <= 14):
                continue

            filtered.append(d)

        if not filtered:
            next_few = [d for d in all_deadlines if d.get("hours_remaining", 0) > 0][:3]
            if next_few:
                next_lines = [
                    f"• *{d['course']}* — {d['item']} (`{d['due_human']}`)"
                    for d in next_few
                ]
                return (
                    f"✅ *No CourseWorks deadlines due for {window_label}!*\n\n"
                    f"*Next Upcoming Deadlines:*\n" + "\n".join(next_lines)
                )
            return f"✅ *No CourseWorks deadlines due for {window_label}!*"

        lines = [f"📚 *Academic Deadlines — {window_label}:*\n"]
        display_items = filtered if filter_mode != "default" else filtered[:12]
        for d in display_items:
            urgency = d.get("urgency", "UPCOMING")
            hours = d.get("hours_remaining", 0)
            if hours < 0:
                badge = "⏰ *EARLIER TODAY / PAST DUE*" if filter_mode == "today" else "⏰ *OVERDUE*"
                hours_str = f"({abs(hours):.1f}h ago)"
            elif urgency == "CRITICAL":
                badge = "🚨 *DUE IN < 24 HOURS*"
                hours_str = f"({hours:.1f}h left)"
            elif urgency == "WARNING":
                badge = "⚠️ *DUE IN < 72 HOURS*"
                hours_str = f"({hours:.1f}h left)"
            else:
                badge = "📅 *UPCOMING*"
                hours_str = f"({hours:.1f}h left)"

            pts = d.get("points_possible")
            pts_str = f" | Points: {pts}" if pts not in (None, "", 0, 0.0) else ""
            desc = (d.get("description") or "").strip().replace("\n", " ")
            desc_line = f"\n  _{desc[:110]}..._" if desc else ""
            lines.append(
                f"• {badge} | *{d['course']}*\n"
                f"  *{d['item']}*\n"
                f"  Due: `{d['due_human']}` {hours_str}{pts_str}{desc_line}\n"
            )

        if filter_mode == "default" and len(all_deadlines) > len(display_items):
            lines.append(f"_...and {len(all_deadlines) - len(display_items)} more deadlines beyond 14 days. Ask for 'all deadlines' to view everything._")

        return "\n".join(lines)

    def sync_courseworks_materials(self) -> Dict[str, Any]:
        """Crawls CourseWorks for lecture materials and indexes them into Qdrant."""
        crawl_result = self.courseworks.sync_course_materials()
        ingest_result = self.ingestor.scan_and_ingest()

        crawl_warning = ""
        if crawl_result.get("status") == "error":
            crawl_warning = f"*CourseWorks crawl failed:* {crawl_result.get('error')}\nRe-indexed local files only.\n\n"

        summary_text = crawl_warning + (
            f"🔄 *CourseWorks Materials Sync & RAG Ingestion Complete*\n\n"
            f"• *Courses Synced:* {crawl_result.get('courses_count', 0)}\n"
            f"• *Files Downloaded:* {crawl_result.get('files_synced', 0)}\n"
            f"• *New Chunks Indexed to Qdrant:* {ingest_result.get('new_chunks_indexed', 0)}\n"
            f"• *Total Files Ingested:* {ingest_result.get('files_scanned', 0)}\n\n"
            f"💡 You can now ask: _'Explain slide 14 of lecture 3'_ or _'What invariants are tested in Lab 2?'_"
        )

        return {
            "crawl": crawl_result,
            "ingest": ingest_result,
            "text": summary_text,
        }

    def _resolve_target_document(
        self,
        query: str,
        context: Optional[Dict[str, Any]],
        target_course: Optional[str] = None,
    ) -> Optional[str]:
        """Resolves target reading/document from thread context or explicit query."""
        import re
        from pathlib import Path
        q_lower = query.lower()
        thread_ctx = ""
        if context:
            thread_ctx = f"{(context.get('thread_context') or '')} {(context.get('thread_history') or '')}".strip()

        def _match_indexed_filename(partial_name: str) -> str:
            """Matches a partial reference like 'Assignment 1' to the exact indexed filename in target_course."""
            p_low = partial_name.lower().strip()
            files_map = getattr(self.ingestor, "_state", {}).get("files", {})
            course_tokens = []
            if target_course:
                course_tokens = [
                    t for t in re.findall(r"\b[a-zA-Z0-9]{4,}\b", target_course.lower())
                    if t not in {"fall", "2026", "fa2026", "emba", "course"}
                ]
            best_match = None
            for fp_str in files_map.keys():
                fp_low = fp_str.lower()
                fname = Path(fp_str).name
                if p_low in fname.lower():
                    if not course_tokens or any(ct in fp_low for ct in course_tokens):
                        if fname.lower().endswith(".pdf"):
                            return fname
                        best_match = fname
            return best_match or partial_name

        # 1. Look for explicit document filenames in the query first (supporting # and & in filenames)
        fn_query_matches = re.findall(r"[\w\s\#\&\-–—,._()]+\.(?:pdf|md|pptx|docx|txt)", query, re.IGNORECASE)
        if fn_query_matches:
            return fn_query_matches[-1].strip()

        # 1b. If user explicitly asks about a numbered/ordinal assignment, handout, or case
        # (e.g. "assignment 1", "first assignment", "handout 2"), resolve that target instead of the previous thread's reading!
        ordinal_map = {"first": "1", "1st": "1", "second": "2", "2nd": "2", "third": "3", "3rd": "3", "fourth": "4", "4th": "4", "fifth": "5", "5th": "5", "sixth": "6", "6th": "6", "seventh": "7", "7th": "7"}
        explicit_assign = re.search(r"\b(assignment|handout|case|hw|homework)\s*#?\s*(\d+)\b", q_lower)
        ordinal_assign = re.search(r"\b(first|1st|second|2nd|third|3rd|fourth|4th|fifth|5th|sixth|6th|seventh|7th)\s+(?:individual\s+|group\s+)?(assignment|handout|case|hw|homework)\b", q_lower)
        if explicit_assign or ordinal_assign:
            if explicit_assign:
                kind = explicit_assign.group(1)
                num = explicit_assign.group(2)
            else:
                num = ordinal_map.get(ordinal_assign.group(1), "1")
                kind = ordinal_assign.group(2)
            if "assignment" in kind or "hw" in kind or "homework" in kind:
                return _match_indexed_filename(f"Assignment {num}")
            if "handout" in kind:
                return _match_indexed_filename(f"Handout #{num}")

        # 1c. If user asks about an exam / final exam / midterm in a known course, match the indexed exam doc (preferring actual FINAL_EXAM over notes upload/survey/practice test)
        if target_course and any(w in q_lower for w in ["final exam", "exam", "midterm"]):
            files_map = getattr(self.ingestor, "_state", {}).get("files", {})
            course_tokens = [
                t for t in re.findall(r"\b[a-zA-Z0-9]{4,}\b", target_course.lower())
                if t not in {"fall", "2026", "fa2026", "emba", "course"}
            ]
            exam_candidates = []
            for fp_str in files_map.keys():
                fp_low = fp_str.lower()
                fname = Path(fp_str).name
                fn_low = fname.lower()
                if "exam" in fn_low and (not course_tokens or any(ct in fp_low for ct in course_tokens)):
                    if any(skip in fn_low for skip in ["test_exam", "proctorio_test", "notes_upload", "availability", "survey", "review_session", "practice", "sample", "exemption"]):
                        continue
                    exam_candidates.append(fname)
            if exam_candidates:
                for ec in exam_candidates:
                    if "final_exam" in ec.lower():
                        return ec
                return exam_candidates[0]

        # 2. If inside a thread, look for cited documents or explicit filenames in the thread context
        if thread_ctx:
            # Also check if a recent user message in the thread asked for a numbered/ordinal assignment/handout
            thread_user_lines = [line for line in thread_ctx.split("\n") if line.strip().startswith("User:")]
            for uline in reversed(thread_user_lines):
                ul_low = uline.lower()
                exp_m = re.search(r"\b(assignment|handout|case|hw|homework)\s*#?\s*(\d+)\b", ul_low)
                ord_m = re.search(r"\b(first|1st|second|2nd|third|3rd|fourth|4th|fifth|5th|sixth|6th|seventh|7th)\s+(?:individual\s+|group\s+)?(assignment|handout|case|hw|homework)\b", ul_low)
                if exp_m or ord_m:
                    num = exp_m.group(2) if exp_m else ordinal_map.get(ord_m.group(1), "1")
                    kind = exp_m.group(1) if exp_m else ord_m.group(2)
                    if "assignment" in kind or "hw" in kind or "homework" in kind:
                        return _match_indexed_filename(f"Assignment {num}")
                    if "handout" in kind:
                        return _match_indexed_filename(f"Handout #{num}")

            # Check structured citations next: [Course | Filename.pdf | Slide X] (prefer most recent citation)
            citation_matches = re.findall(r"\[[^|\]]+\|\s*([^|\]]+\.(?:pdf|md|pptx|docx|txt))\s*\|[^\]]+\]", thread_ctx, re.IGNORECASE)
            if citation_matches:
                pdf_cites = [c.strip() for c in citation_matches if c.strip().lower().endswith(".pdf")]
                if pdf_cites:
                    return pdf_cites[-1]
                return citation_matches[-1].strip()

            fn_matches = re.findall(r"[\w\s\#\&\-–—,._()]+\.(?:pdf|md|pptx|docx|txt)", thread_ctx, re.IGNORECASE)
            if fn_matches:
                pdf_fns = [f.strip() for f in fn_matches if f.strip().lower().endswith(".pdf")]
                if pdf_fns:
                    return pdf_fns[-1]
                return fn_matches[-1].strip()

            # Look for prominent reading keywords / titles in thread context
            known_readings = [
                ("Schultz", "Session 3_ Starbucks I_ Schultz, Pour Your Heart Into It (excerpt).pdf"),
                ("Starbucks", "Session 3_ Starbucks I_ Schultz, Pour Your Heart Into It (excerpt).pdf"),
                ("Pour Your Heart Into It", "Session 3_ Starbucks I_ Schultz, Pour Your Heart Into It (excerpt).pdf"),
                ("Accidental Empires", "Session 2: Microsoft: Cringely, Accidental Empires (excerpt); Gates, The Road Ahead (excerpt); Wallace + Erickson, Hard Drive (excerpt) .pdf"),
                ("The Road Ahead", "Session 2: Microsoft: Cringely, Accidental Empires (excerpt); Gates, The Road Ahead (excerpt); Wallace + Erickson, Hard Drive (excerpt) .pdf"),
                ("Gates", "Session 2: Microsoft: Cringely, Accidental Empires (excerpt); Gates, The Road Ahead (excerpt); Wallace + Erickson, Hard Drive (excerpt) .pdf"),
                ("Dawn Hudson", "Session 4_Dawn Hudson_230401_8.5.22_SAMPLE.pdf"),
                ("23andMe", "23andMe"),
                ("KV Cache", "lecture_04_kv_cache_and_paged_attention.md"),
                ("Raft", "lecture_03_consensus_and_raft.md"),
            ]
            for kw, target in known_readings:
                if kw.lower() in thread_ctx.lower() or kw.lower() in q_lower:
                    return target

        return None

    def _get_indexed_courses(self) -> List[str]:
        """Dynamically returns canonical course names from the indexed academic docs directory."""
        courses: List[str] = []
        try:
            docs_root = self.ingestor.docs_dir
            if docs_root.exists():
                for child in sorted(docs_root.iterdir()):
                    if child.is_dir() and not child.name.startswith("."):
                        cleaned = self.ingestor.clean_course_name(child.name)
                        if cleaned and cleaned not in courses:
                            courses.append(cleaned)
        except Exception:
            pass
        return courses

    def _resolve_target_course(self, query: str, context: Optional[Dict[str, Any]]) -> Optional[str]:
        """Resolves the active course using LLM-selected course_hint first, then dynamic indexed course matching."""
        import re

        # 0. Prefer exact canonical course chosen by the LLM tool router!
        if context and context.get("_llm_target_course"):
            hint = str(context["_llm_target_course"]).strip()
            if hint:
                indexed = self._get_indexed_courses()
                norm_h = re.sub(r"[^a-z0-9]+", " ", hint.lower()).strip()
                # Exact or substring match against real indexed courses
                for ic in indexed:
                    norm_ic = re.sub(r"[^a-z0-9]+", " ", ic.lower()).strip()
                    if norm_h == norm_ic or norm_h in norm_ic or norm_ic in norm_h:
                        return ic
                # Token overlap against real indexed courses
                h_toks = {t for t in norm_h.split() if len(t) >= 3 and t not in {"class", "course", "the", "for", "and"}}
                best_ic, best_ratio = None, 0.0
                for ic in indexed:
                    ic_toks = set(re.sub(r"[^a-z0-9]+", " ", ic.lower()).split())
                    if h_toks:
                        ratio = len(h_toks & ic_toks) / len(h_toks)
                        if ratio > best_ratio:
                            best_ratio = ratio
                            best_ic = ic
                if best_ic and best_ratio >= 0.5:
                    return best_ic

        thread_ctx = ""
        if context:
            thread_ctx = f"{(context.get('thread_context') or '')} {(context.get('thread_history') or '')}".strip()

        norm_query = query.replace("’", "'").replace("‘", "'")
        norm_thread = thread_ctx.replace("’", "'").replace("‘", "'")

        clean_q = re.sub(r"\b(?:and\s+)?(?:not|instead\s+of|rather\s+than)\s+[a-zA-Z0-9\s&'\-]+$", "", norm_query.strip(), flags=re.IGNORECASE)
        q_pos_lower = clean_q.lower()
        combined = f"{clean_q}\n{norm_thread}"
        c_lower = combined.lower()

        course_aliases = [
            (["gen ai for business", "genai for business", "generative ai for business", "korst", "sliman", "ben sliman"], "Generative AI for Business  Jeremy Korst  Malek Ben Sliman  FA2026"),
            (["financial planning", "fp&a", "fpa", "baldenius", "overhead", "oh rate", "cost allocation", "normal costing"], "EMBA Financial Planning   Analysis  Tim Baldenius  FA2026"),
            (["corporate innovator", "napoleon", "duggan"], "Corporate Innovator  formerly Napoleon s Glance   William Duggan  FA2026"),
            (["4701", "artificial intelligence", "ai class", "ai course", "ai assignment", "ai homework", "ai exam", "the ai ", "ansaf", "gofai", "expectiminimax"], "COMSW 4701: 001 2026 3 - ARTIFICIAL INTELLIGENCE"),
            (["foundations of ai", "business analytics ii"], "Business Analytics II  Foundations of AI  Daniel Guetta  FA2026"),
            (["business analytics iii", "business analytics 3", "daniel guetta", "guetta", "modern ai", "deep learning"], "Business Analytics III  Modern AI  Deep Learning  and Generative AI  Daniel Guetta  FA2026"),
            (["4000", "prof development", "leadership"], "ENGIE 4000: 016 2025 3 - PROF DEVELOPMENT LEADERSHIP"),
            (["robotics studio", "robotics"], "ROBOTICS STUDIO  Fall 2026"),
            (["tech ethics", "lasala", "jeremy ney"], "Tech Ethics  Christopher LaSala Jeremy Ney  FA2026"),
            (["managerial decision", "brockner"], "Managerial Decision Making  Full-Term   Joel Brockner  FA2026"),
            (["leader's voice", "leaders voice", "leader s voice", "aspel", "tlv"], "The Leader s Voice  Communication Skills for Leading Organizations  Brad Aspel  FA2026"),
        ]
        for keywords, canonical_course in course_aliases:
            if any(kw in q_pos_lower for kw in keywords):
                return canonical_course
        for keywords, canonical_course in course_aliases:
            if any(kw in c_lower for kw in keywords):
                return canonical_course

        if thread_ctx:
            cit_courses = re.findall(r"\[([^|\]]+)\|\s*[^|\]]+\|\s*[^\]]+\]", thread_ctx)
            for cc in cit_courses:
                cc_clean = cc.strip()
                if cc_clean and cc_clean.lower() not in ["readings", "class 1", "class 2", "class 3", "class 4", "class 5", "class 6", "02 handouts", "03 cases", "04 assignments"]:
                    return cc_clean

        return None

    def answer_coursework_question(self, user_prompt: str, context: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Retrieves grounded slide chunks from Qdrant and generates a cited Socratic response."""
        import re
        from datetime import datetime
        from zoneinfo import ZoneInfo

        target_course = self._resolve_target_course(user_prompt, context)
        target_doc = self._resolve_target_document(user_prompt, context, target_course=target_course)
        # Pin a document only when the user (or the thread) names it. An inferred guess, e.g. "the file with
        # 'exam' in its name", gets a large ranking bonus and crowds out newer material on the same topic.
        named_in = f"{user_prompt}\n{(context or {}).get('thread_context') or ''}".lower()
        if target_doc and Path(target_doc).stem.lower().replace("_", " ") not in named_in.replace("_", " ") \
                and target_doc.lower() not in named_in:
            target_doc = None
        p_low = user_prompt.lower()
        is_schedule_or_due_query = any(
            w in p_low for w in ["due", "deadline", "when", "schedule", "next", "upcoming", "exam", "homework", "assignment", "hw", "date"]
        )

        if target_doc:
            self.report_status(context, f"Looking up {target_doc[:32]}...")
        elif target_course:
            if is_schedule_or_due_query:
                self.report_status(context, f"Checking {target_course[:24]} deadlines...")
            else:
                self.report_status(context, f"Searching {target_course[:28]}...")
        else:
            self.report_status(context, f"Searching CourseWorks index...")

        expanded_prompt = re.sub(
            r"\b([A-Z]{3,4})\b",
            lambda m: f"{m.group(1)} {'-'.join(m.group(1))}",
            user_prompt,
        )
        search_query = f"{expanded_prompt} {target_doc}" if target_doc else expanded_prompt
        if is_schedule_or_due_query:
            if "exam" in p_low or "midterm" in p_low:
                search_query = f"{search_query} Final Exam date window schedule Due Date"
            else:
                search_query = f"{search_query} syllabus HW release and due dates Due date Homework Assignment"
        # Do NOT prepend the 10-word canonical course name into search_query when target_course
        # is already passed as a Qdrant payload filter — otherwise course-title tokens swamp the topic tokens!

        # Anchor conversational follow-ups using the thread context
        if context and context.get("thread_context"):
            thread_lines = context["thread_context"].split("\n")
            user_questions = [line.replace("User: ", "").strip() for line in thread_lines if line.startswith("User: ") and line.replace("User: ", "").strip()]
            if user_questions:
                # Include both the root question and the most recent question in the thread as semantic anchors
                anchors = [user_questions[0][:250]]
                if len(user_questions) > 1 and user_questions[-1] != user_questions[0]:
                    anchors.append(user_questions[-1][:200])
                anchor_str = " ".join(anchors)
                if anchor_str.lower() not in search_query.lower():
                    search_query = f"{anchor_str} {search_query}"

        # 1. Retrieve top matching chunks from Qdrant targeting the specific document and course if resolved
        results = self.ingestor.search_academic(
            search_query,
            limit=6,
            target_filename=target_doc,
            target_course=target_course,
            prefer_recent=is_schedule_or_due_query,
        )

        # If asking about deadlines/schedule for a course and syllabus_overview.md exists, ensure its substantive schedule chunks are included
        if is_schedule_or_due_query and target_course and not target_doc:
            syl_results = self.ingestor.search_academic(
                f"{target_course} HW release and due dates Conceptual P1 P2 Coding C1 C2 Exam Due date schedule",
                limit=4,
                target_filename="syllabus_overview.md",
                target_course=target_course,
            )
            seen_keys = {(r.get("citation"), r.get("text", "")[:100]) for r in results}
            substantive_syl = [
                sr for sr in syl_results
                if len((sr.get("text") or "").strip()) >= 100
            ]
            for sr in substantive_syl[:2]:
                sr_key = (sr.get("citation"), sr.get("text", "")[:100])
                if sr_key not in seen_keys:
                    # Insert after top 2 primary hits unless it is the HW schedule table
                    if "hw release and due dates" in (sr.get("text") or "").lower():
                        results.insert(0, sr)
                    else:
                        results.append(sr)
                    seen_keys.add(sr_key)
            results = results[:8]

        # Only when the index holds NO course material at all (first run) is it worth syncing
        # inside the request. An empty result for a real query, or Qdrant being down, is not.
        if not results and self.vector_store.count(domain="academic") == 0:
            self.report_status(context, "Syncing & indexing CourseWorks materials into Qdrant...")
            self.sync_courseworks_materials()
            results = self.ingestor.search_academic(
                search_query,
                limit=6,
                target_filename=target_doc,
                target_course=target_course,
            )

        if not results:
            return {
                "agent": self.name,
                "text": (
                    "📚 *Academic Co-Pilot*\n\n"
                    "No relevant lecture slides or coursework documents found in Qdrant memory.\n"
                    "Drop slides or notes into `data/academic_docs/` or type `'academic: sync courseworks'` to download materials."
                ),
                "citations": [],
            }

        matched_files = []
        for r in results:
            fn = r.get("filename")
            pg = r.get("page")
            label = f"{fn} ({pg})" if fn and pg else (fn or "document")
            if label not in matched_files:
                matched_files.append(label)
        top_sources_preview = ", ".join(matched_files[:2])
        self.report_status(context, f"Reading {top_sources_preview} & synthesizing answer...")
        if context is not None:
            context["_custom_gen_status_sent"] = True

        citations = [r["citation"] for r in results]

        today_str = datetime.now(ZoneInfo("America/New_York")).strftime("%A, %B %d, %Y")
        focus_parts = [f"Today's Date: {today_str}"]
        if target_course:
            focus_parts.append(f"Course: '{target_course}'")
        if target_doc:
            focus_parts.append(f"Assigned reading/material: '{target_doc}'")
        doc_focus_str = (
            f"IMPORTANT CONTEXT: {' | '.join(focus_parts)}.\n"
            f"Stay strictly within the context of the requested course. Do NOT cite or drift into unrelated courses. "
            f"When answering questions about 'next' or 'upcoming' assignments/exams, compare the schedule dates against Today's Date ({today_str}).\n"
            f"Sources carry their post dates. When sources disagree or one updates another, the most recently posted one is current.\n"
        )

        thread_history_str = ""
        if context and context.get("thread_context"):
            thread_history_str = f"\n\n[RECENT CONVERSATION THREAD]\n{context['thread_context']}\n"

        attached_file_str = ""
        if context and context.get("attached_file_context"):
            attached_file_str = f"\n\n[USER UPLOADED FILE CONTENT]\n{context['attached_file_context']}\n"

        prompt = (
            f"User Question: {user_prompt}\n"
            f"{thread_history_str}"
            f"{attached_file_str}\n"
            f"{doc_focus_str}"
            f"Answer from the numbered SOURCES (the user's CourseWorks materials) provided above, "
            f"citing each claim with its source number, e.g. [1]. If they don't answer the question, say so."
        )

        # Preserve any user-uploaded Slack screenshots ahead of slide images
        image_paths = list((context or {}).get("image_paths") or [])
        for r in results:
            for ipath in r.get("image_paths", []):
                if ipath not in image_paths:
                    image_paths.append(ipath)
                    
        context = context or {}
        context["_grounded_results"] = results
        self._ground(context, results)  # course material first ([1..k]), then ambient Slack sources
        if image_paths:
            context["image_paths"] = image_paths

        if self._client:
            response_text = self.generate_response(prompt, context=context)
        else:
            response_text = self._generate_grounded_mock_response(user_prompt, results)

        return {
            "agent": self.name,
            "text": response_text,
            "citations": citations,
            "results_count": len(results),
            "trace_id": context.get("_last_trace_id"),
        }

    @staticmethod
    def _dated_preamble(r: Dict[str, Any]) -> str:
        """For dated material (announcements, discussions): when it was posted, so 'tomorrow' / 'next week' in it resolve from that day, not today."""
        from datetime import datetime, timedelta

        from src.services.academic_ingestor import AcademicIngestor

        posted = AcademicIngestor.document_date(str(r.get("filename") or ""))
        if not posted:
            return ""
        d = datetime(posted.year, posted.month, posted.day)
        fmt = lambda x: f"{x:%A}, {x:%B} {x.day}, {x.year}"
        nxt = d + timedelta(days=7 - d.weekday())  # Monday of the following week
        return (f"[Posted {fmt(d)}. In this post: 'today' = {fmt(d)}; 'tomorrow' = {fmt(d + timedelta(days=1))}; "
                f"'next week' = the week of {fmt(nxt)}. State the resolved dates, not the post's relative words.]\n")

    @classmethod
    def _course_sources(cls, results: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """One numbered source per course/file/page: several chunks of the same slide are merged,
        so the model can't cite one slide under two numbers."""
        from src.utils.source_labels import describe

        merged: Dict[str, Dict[str, Any]] = {}
        for r in results:
            d = describe(r)
            if d["label"] in merged:
                merged[d["label"]]["text"] += "\n…\n" + r.get("text", "")
            else:
                merged[d["label"]] = {**d, "text": cls._dated_preamble(r) + r.get("text", ""), "kind": "course"}
        return list(merged.values())

    def _ground(self, context: Dict[str, Any], results: List[Dict[str, Any]]) -> str:
        """Register retrieved chunks as numbered, citable sources on `context` (course material
        first, then ambient Slack sources) and return the prompt phrase that points at them."""
        context["_sources"] = self._course_sources(results) + [
            s for s in (context.get("_sources") or []) if s.get("kind") != "course"
        ]
        return "the numbered SOURCES provided above (cite them as [n])"

    def llm_unavailable_extra(self, user_prompt: str, context: Optional[Dict[str, Any]] = None) -> str:
        """When no model answered, the retrieved course excerpts are still real and citable."""
        results = (context or {}).get("_grounded_results") or []
        if not results:
            return ""
        return "Closest course excerpts I retrieved (raw, not an answer):\n\n" + self._generate_grounded_mock_response(user_prompt, results)

    def _generate_grounded_mock_response(self, query: str, results: List[Dict[str, Any]]) -> str:
        """Produces a rich grounded answer using retrieved chunks when LLM endpoints are temporarily unavailable."""
        lines = ["📚 *Academic Co-Pilot (CourseWorks Grounded Materials)*\n"]
        shown = 0
        for r in results:
            txt = (r.get("text") or "").strip()
            if not txt or "contains visual diagrams or images with no extractable text" in txt.lower():
                continue
            shown += 1
            lines.append(f"*{shown}. {r.get('filename', 'Document')} ({r.get('page', 'Slide')})*")
            lines.append(f"`{r.get('citation', '')}`")
            lines.append(f"{txt[:600]}\n")
            if shown >= 4:
                break
        return "\n".join(lines)

    def sync_deadlines_to_calendar(self) -> Dict[str, Any]:
        """Auto-syncs upcoming assignments, readings, and pre-class quizzes to Google Calendar."""
        items = self.courseworks.get_upcoming_items()
        sync_result = self.workspace.sync_courseworks_items_to_calendar(items)

        created_cnt = sync_result.get("events_created", 0)
        existing_cnt = sync_result.get("events_already_existed", 0)
        total_cnt = sync_result.get("total_items", 0)

        lines = [
            "📅 *Google Calendar CourseWorks Auto-Sync Complete!*\n",
            f"• *Total Academic Items Evaluated:* {total_cnt}",
            f"• *New Calendar Events Scheduled:* `{created_cnt}`",
            f"• *Already on Calendar (Skipped):* `{existing_cnt}`",
            "• *Reminders Configured:* `24 hours` and `3 hours` before each due date\n",
        ]

        if sync_result.get("created"):
            lines.append("*Newly Added Events:*")
            for ev in sync_result["created"][:5]:
                lines.append(f"  • `{ev['summary']}` ({ev.get('start', '')})")
            if len(sync_result["created"]) > 5:
                lines.append(f"  _...and {len(sync_result['created']) - 5} more._")

        summary_text = "\n".join(lines)
        return {
            "agent": self.name,
            "status": "success",
            "text": summary_text,
            "sync_details": sync_result,
        }

    def sync_gradescope_and_ed(self, target: str = "both", context: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Scrapes Gradescope deadlines and/or Ed Discussion clarifications via argus-browser and indexes into Qdrant."""
        from src.services.gradescope_ed_sync import GradescopeEdSyncService

        self.report_status(context, "Syncing Gradescope & Ed via browser...")
        svc = GradescopeEdSyncService(browser=self.browser, docs_dir=self.courseworks.docs_dir)
        messages = []
        details: Dict[str, Any] = {}
        ingested = 0

        if target in ("both", "gradescope"):
            gs = svc.sync_gradescope()
            details["gradescope"] = gs
            messages.append(gs.get("message", ""))
        if target in ("both", "ed"):
            ed = svc.sync_ed_discussion()
            details["ed"] = ed
            messages.append(ed.get("message", ""))

        if any(v.get("status") == "success" for v in details.values()):
            self.report_status(context, "Indexing Gradescope/Ed into Qdrant...")
            ingest_res = self.ingestor.scan_and_ingest()
            ingested = ingest_res.get("new_chunks_indexed", 0)
            messages.append(f"🧠 Indexed `{ingested}` new chunks into Qdrant.")

        return {
            "agent": self.name,
            "text": "\n\n".join(m for m in messages if m),
            "details": details,
            "new_chunks_indexed": ingested,
        }

    def _render_text_to_pdf(self, title: str, body_text: str, out_path: Path) -> Optional[Path]:
        """Renders clean multi-page study sheet PDF using Pillow (zero external PDF library needed)."""
        try:
            import textwrap
            from PIL import Image, ImageDraw, ImageFont

            out_path.parent.mkdir(parents=True, exist_ok=True)
            W, H = 1240, 1754  # A4 at ~150 DPI
            margin_x, margin_y = 80, 80
            line_h = 26
            max_chars = 92

            try:
                font_body = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 19)
                font_bold = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 22)
                font_title = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 28)
            except Exception:
                font_body = ImageFont.load_default()
                font_bold = font_body
                font_title = font_body

            # Clean Slack markdown symbols for print
            clean_lines: List[tuple] = [(title, "title"), ("", "body")]
            for raw_line in body_text.splitlines():
                stripped = raw_line.strip()
                if not stripped:
                    clean_lines.append(("", "body"))
                    continue
                is_header = stripped.startswith(("*", "#")) and len(stripped) < 110
                plain = re.sub(r"[*_`#]+", "", stripped).strip()
                wrapped = textwrap.wrap(plain, width=max_chars) or [""]
                for wline in wrapped:
                    clean_lines.append((wline, "header" if is_header else "body"))

            pages = []
            img = Image.new("RGB", (W, H), "white")
            draw = ImageDraw.Draw(img)
            y = margin_y

            for line_text, kind in clean_lines:
                step = 36 if kind == "title" else (30 if kind == "header" else line_h)
                if y + step > H - margin_y:
                    pages.append(img)
                    img = Image.new("RGB", (W, H), "white")
                    draw = ImageDraw.Draw(img)
                    y = margin_y
                fnt = font_title if kind == "title" else (font_bold if kind == "header" else font_body)
                color = (15, 23, 42) if kind != "body" else (30, 41, 59)
                draw.text((margin_x, y), line_text, fill=color, font=fnt)
                y += step
                if kind == "title":
                    draw.line([(margin_x, y), (W - margin_x, y)], fill=(56, 189, 248), width=3)
                    y += 14

            pages.append(img)
            pages[0].save(str(out_path), "PDF", resolution=150.0, save_all=True, append_images=pages[1:])
            return out_path
        except Exception as e:
            logger.warning(f"Failed to render PDF cheat sheet: {e}")
            return None

    def generate_exam_cheat_sheet(self, user_prompt: str, context: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Compiles a structured, high-yield exam cheat sheet grounded in course slides and exports PDF + Markdown."""
        target_course = self._resolve_target_course(user_prompt, context)
        self.report_status(context, f"Building cheat sheet for {(target_course or 'course')[:22]}...")
        search_q = f"{target_course or ''} {user_prompt} formulas definitions equations invariants key concepts"
        results = self.ingestor.search_academic(search_q, limit=12, candidate_pool=28, target_course=target_course)
        if not results:
            return {
                "agent": self.name,
                "text": "📚 No matching course slides found in Qdrant to build a cheat sheet. Specify the course name (e.g., `COMS 4701` or `FP&A`).",
            }

        context = context if context is not None else {}
        grounded_context = self._ground(context, results)
        self.report_status(context, "Synthesizing exam cheat sheet & PDF...")
        if context is not None:
            context["_custom_gen_status_sent"] = True
            context["_grounded_results"] = results

        prompt = (
            f"User Request: {user_prompt}\n"
            f"Course: {target_course or 'Specified Course'}\n\n"
            f"Build an ultra-high-yield, exam-ready *Cheat Sheet* strictly grounded in {grounded_context}.\n\n"
            f"Structure the cheat sheet with:\n"
            f"1. *Core Concepts & Definitions* (concise, high-density bullets)\n"
            f"2. *Key Formulas & Equations* (use ```latex blocks for standalone equations and backticks for inline)\n"
            f"3. *Comparison Table / Decision Matrix* (Markdown pipe table comparing methods/models)\n"
            f"4. *Common Exam Traps & Edge Cases*\n"
            f"Cite the source number [n] for every concept, formula and trap.\n"
        )
        sheet_text = self.generate_response(prompt, context=context)

        export_dir = config.DATA_DIR / "exports"
        export_dir.mkdir(parents=True, exist_ok=True)
        safe_slug = re.sub(r"[^a-zA-Z0-9]+", "_", (target_course or "exam")[:32]).strip("_")
        md_path = export_dir / f"cheat_sheet_{safe_slug}.md"
        pdf_path = export_dir / f"cheat_sheet_{safe_slug}.pdf"
        md_path.write_text(f"# Exam Cheat Sheet: {target_course or user_prompt}\n\n{sheet_text}\n", encoding="utf-8")
        rendered_pdf = self._render_text_to_pdf(f"Exam Cheat Sheet — {target_course or 'Coursework'}", sheet_text, pdf_path)

        file_paths = [str(rendered_pdf)] if rendered_pdf else [str(md_path)]
        return {
            "agent": self.name,
            "text": f"📄 *Exam Cheat Sheet Generated* (attached as downloadable file)\n\n{sheet_text}",
            "file_paths": file_paths,
            "trace_id": (context or {}).get("_last_trace_id"),
        }

    def generate_practice_quiz(self, user_prompt: str, context: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Generates Socratic exam-style practice questions + an Anki-importable TSV flashcard deck."""
        target_course = self._resolve_target_course(user_prompt, context)
        self.report_status(context, f"Building quiz for {(target_course or 'course')[:24]}...")
        results = self.ingestor.search_academic(
            f"{target_course or ''} {user_prompt} concepts formulas examples problems",
            limit=10,
            candidate_pool=24,
            target_course=target_course,
        )
        if not results:
            return {
                "agent": self.name,
                "text": "📚 No matching course materials found in Qdrant to generate a quiz. Mention a course (e.g., `AI`, `FP&A`, `Leader's Voice`).",
            }

        context = context if context is not None else {}
        grounded_context = self._ground(context, results)
        self.report_status(context, "Generating practice quiz & Anki deck...")
        if context is not None:
            context["_custom_gen_status_sent"] = True
            context["_grounded_results"] = results

        prompt = (
            f"User Request: {user_prompt}\n"
            f"Course: {target_course or 'Specified Course'}\n\n"
            f"Using ONLY {grounded_context}:\n\n"
            f"Generate:\n"
            f"1. *5 Exam-Style Practice Questions* (mix of conceptual, edge-case, and quantitative questions) with citations.\n"
            f"2. *Answer Key & Socratic Explanations* (at the bottom so the student can self-test first).\n"
            f"3. At the very end, include a section titled `ANKI_CARDS` with 8 concise `Front || Back` lines (one flashcard per line) suitable for Anki import."
        )
        quiz_text = self.generate_response(prompt, context=context)

        # Extract ANKI_CARDS lines into an importable .tsv file
        file_paths: List[str] = []
        anki_lines = []
        display_text = quiz_text
        if "ANKI_CARDS" in quiz_text:
            parts = quiz_text.split("ANKI_CARDS", 1)
            display_text = parts[0].strip()
            for raw_ln in parts[1].splitlines():
                if "||" in raw_ln:
                    front, back = raw_ln.split("||", 1)
                    f_clean = re.sub(r"^[•\-\*\d\.\s]+", "", front).strip()
                    b_clean = back.strip()
                    if f_clean and b_clean:
                        anki_lines.append(f"{f_clean}\t{b_clean}")

        if anki_lines:
            export_dir = config.DATA_DIR / "exports"
            export_dir.mkdir(parents=True, exist_ok=True)
            safe_slug = re.sub(r"[^a-zA-Z0-9]+", "_", (target_course or "study")[:30]).strip("_")
            tsv_path = export_dir / f"anki_flashcards_{safe_slug}.tsv"
            tsv_path.write_text("\n".join(anki_lines) + "\n", encoding="utf-8")
            file_paths.append(str(tsv_path))
            display_text += f"\n\n🃏 *Anki Flashcard Deck Exported:* Attached `{tsv_path.name}` ({len(anki_lines)} cards — import directly into Anki via *File → Import*)."

        return {
            "agent": self.name,
            "text": display_text,
            "file_paths": file_paths,
            "trace_id": (context or {}).get("_last_trace_id"),
        }

    def generate_pre_class_brief(
        self,
        course_name: str,
        session_title: str = "",
        context: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Generates a 3-minute Pre-Class Prep Card (readings summary, frameworks, 3 cold-call talking points)."""
        target_course = self._resolve_target_course(f"{course_name} {session_title}", context) or course_name
        self.report_status(context, f"Prepping brief for {target_course[:24]}...")
        results = self.ingestor.search_academic(
            f"{target_course} {session_title} reading case handout discussion questions",
            limit=7,
            candidate_pool=20,
            target_course=target_course,
        )
        if not results:
            return {
                "agent": self.name,
                "text": f"📖 *Pre-Class Prep — {course_name}*\nNo indexed readings found yet for `{session_title or course_name}`.",
            }

        context = context if context is not None else {}
        grounded_context = self._ground(context, results)
        context["_grounded_results"] = results
        context["_custom_gen_status_sent"] = True

        prompt = (
            f"Create a crisp, 3-minute *Pre-Class Prep Brief* for *{target_course}* "
            f"(Session: `{session_title or 'Upcoming Class'}`).\n\n"
            f"Ground every point in {grounded_context}.\n\n"
            f"Include:\n"
            f"• *1. Core Reading / Case Takeaways* (3–4 high-signal bullets with citations)\n"
            f"• *2. Key Frameworks & Quantitative Metrics* to have at your fingertips\n"
            f"• *3. 3 Cold-Call Talking Points* (sharp, executive-ready answers if called on in class)\n"
        )
        brief_text = self.generate_response(prompt, context=context)
        return {
            "agent": self.name,
            "text": f"🎓 *Pre-Class Prep Brief — {session_title or target_course}*\n\n{brief_text}",
            "trace_id": (context or {}).get("_last_trace_id"),
        }

    _ORDINAL_NUMS = {"first": "1", "1st": "1", "second": "2", "2nd": "2", "third": "3", "3rd": "3", "fourth": "4",
                     "4th": "4", "fifth": "5", "5th": "5", "sixth": "6", "6th": "6", "seventh": "7", "7th": "7"}
    _HW_NUM_RE = re.compile(
        r"\b(?:assignment|homework|problem\s*set|hw|pset)\s*#?\s*(\d{1,2})\b|\b(?:p|hw|ps|a)(\d{1,2})\b"
    )
    _HW_ORD_RE = re.compile(
        r"\b(first|1st|second|2nd|third|3rd|fourth|4th|fifth|5th|sixth|6th|seventh|7th)\s+(?:\w+\s+)?(?:assignment|homework|hw|problem\s*set)\b"
    )
    _PATH_STOP = {"assignment", "homework", "solve", "solution", "solutions", "give", "file", "with", "that", "this",
                  "folder", "inside", "called", "check", "please", "questions", "question", "argus", "course", "from"}

    def _course_folders(self, target_course: Optional[str]) -> List[str]:
        """Top-level course folders (as in the ingest state) that best match a course name."""
        files = getattr(self.ingestor, "_state", {}).get("files", {})
        folders = sorted({k.split("/", 1)[0] for k in files if "/" in k})
        norm = lambda s: " ".join(str(s or "").split()).lower()
        exact = [f for f in folders if norm(self.ingestor.clean_course_name(f)) == norm(target_course)]
        if exact:
            return exact
        tokens = [t for t in re.findall(r"[a-z0-9]{4,}", (target_course or "").lower())
                  if t not in {"fall", "2026", "fa2026", "emba", "course", "coursework"}]
        if not tokens:
            return []
        scored = [(sum(t in f.lower() for t in tokens), f) for f in folders]
        top = max((s for s, _ in scored), default=0)
        return [f for s, f in scored if s == top and s > 0]

    def _find_assignment_file(self, user_prompt: str, context: Optional[Dict[str, Any]],
                              target_course: Optional[str]) -> Optional[str]:
        """Ingest-state key (course-relative path) of the assignment the user means, or None.

        The number is matched against folder AND file names, in the forms courses actually use
        (p3, hw3, Assignment_3, Homework 3), so "conceptual assignment 3" finds conceptual/P3/p3.pdf.
        Words in the request ("conceptual", "coding") pick between sibling series; problem files
        beat solutions, recitations and exams.
        """
        thread = ""
        if context:
            thread = f"{context.get('thread_context') or ''}\n{context.get('thread_history') or ''}"
        user_lines = [l for l in thread.split("\n") if l.strip().startswith("User:")]
        texts = [user_prompt.lower()] + [l.lower() for l in reversed(user_lines)]

        num = None
        for t in texts:
            m = self._HW_NUM_RE.search(t)
            if m:
                num = m.group(1) or m.group(2)
                break
            om = self._HW_ORD_RE.search(t)
            if om:
                num = self._ORDINAL_NUMS[om.group(1)]
                break
        folders = self._course_folders(target_course)
        if not num or not folders:
            return None

        words = set(re.findall(r"[a-z]{4,}", " ".join(texts))) - self._PATH_STOP
        num_tok = re.compile(rf"^(?:assignment|homework|hw|pset|ps|p|a|c)0?{num}$")
        best, best_score = None, 0.0
        for rel, meta in getattr(self.ingestor, "_state", {}).get("files", {}).items():
            parts = rel.split("/")
            if parts[0] not in folders or len(parts) < 2 or not meta.get("doc_ids"):
                continue
            inner = "/".join(parts[1:]).lower()
            toks = [x for x in re.split(r"[^a-z0-9]+", inner) if x]
            hit = any(num_tok.match(x) for x in toks) or any(
                a in {"assignment", "homework", "hw", "pset"} and b in {num, "0" + num} for a, b in zip(toks, toks[1:])
            )
            if not hit:
                continue
            score = 3.0 + sum(1 for w in words if w in toks)
            if re.search(r"solution|answer|_sol\b|\bkey\b|graded|submission", inner):
                score -= 2.5
            if re.search(r"recitation|exam|lecture|announcement", inner):
                score -= 2.0
            if inner.endswith(".pdf"):
                score += 0.3
            if score > best_score:
                best, best_score = rel, score
        return best

    def _render_pdf_pages(self, rel: str, max_pages: int = 8) -> List[str]:
        """PNG renders of a course PDF's pages (cached under data/exports/.pages), for the model to see diagrams."""
        if not rel.lower().endswith(".pdf"):
            return []
        src = Path(self.ingestor.docs_dir) / rel
        try:
            import pypdfium2 as pdfium
        except ImportError:
            logger.info("pypdfium2 not installed; solving from extracted text only")
            return []
        out_dir = config.DATA_DIR / "exports" / ".pages"
        out_dir.mkdir(parents=True, exist_ok=True)
        stem = re.sub(r"[^a-zA-Z0-9]+", "_", rel)[-80:]
        paths: List[str] = []
        try:
            pdf = pdfium.PdfDocument(str(src))
            for i in range(min(len(pdf), max_pages)):
                png = out_dir / f"{stem}_p{i + 1}.png"
                if not png.exists() or png.stat().st_mtime < src.stat().st_mtime:
                    pdf[i].render(scale=1.6).to_pil().save(png)
                paths.append(str(png))
            pdf.close()
        except Exception as e:
            logger.warning(f"Could not render pages of {rel}: {e}")
        return paths

    def _load_course_file(self, rel: str) -> List[Dict[str, Any]]:
        """Every indexed chunk of one course file, in document order, shaped like search results."""
        meta = getattr(self.ingestor, "_state", {}).get("files", {}).get(rel) or {}
        payloads = self.vector_store.get_documents(meta.get("doc_ids") or [])  # doc_ids are in document order
        return [
            {
                "course": p.get("course", ""),
                "filename": p.get("filename", Path(rel).name),
                "file_path": p.get("file_path", ""),
                "page": p.get("page", ""),
                "text": p.get("text", ""),
                "citation": f"{p.get('filename', '')} | {p.get('page', '')}",
            }
            for p in payloads
        ]

    def propose_assignment_solve(self, user_prompt: str, context: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Presents an explicit Slack confirmation button gate before solving an assignment and generating documents."""
        from src.gateway.ui_cards import SlackCardBuilder
        from src.services.pending_actions import pending_actions

        target_course = self._resolve_target_course(user_prompt, context) or "Coursework"
        self.report_status(context, f"Locating assignment in {target_course[:22]}...")
        target_path = self._find_assignment_file(user_prompt, context, target_course)
        if target_path:
            target_doc = Path(target_path).name
            results = self._load_course_file(target_path)[:3]
        else:
            target_doc = self._resolve_target_document(user_prompt, context, target_course=target_course)
            results = self.ingestor.search_academic(
                f"{target_course} {target_doc or user_prompt}",
                limit=5,
                target_filename=target_doc,
                target_course=target_course if target_course != "Coursework" else None,
            )
        if not target_doc and results:
            target_doc = results[0].get("filename", "Assignment")
            target_course = results[0].get("course", target_course)

        preview_lines = []
        for r in results[:2]:
            snip = (r.get("text") or "").strip().replace("\n", " ")[:220]
            if snip:
                preview_lines.append(f"• `{r.get('filename', 'Doc')} ({r.get('page', 'Page')})`: _{snip}..._")
        preview_txt = "\n".join(preview_lines) or f"Target prompt: `{user_prompt}`"

        act_key = pending_actions.put(
            "solve_assignment",
            {
                "user_prompt": user_prompt,
                "target_course": target_course,
                "target_doc": target_doc or "",
                "target_path": target_path or "",
                "channel_id": (context or {}).get("channel_id", ""),
                "thread_ts": (context or {}).get("thread_ts", ""),
            },
        )
        blocks = SlackCardBuilder.build_assignment_solve_approval_card(
            action_key=act_key,
            course_name=target_course,
            assignment_name=(target_path.split("/", 1)[-1] if target_path else target_doc) or user_prompt[:60],
            summary_preview=preview_txt,
        )
        return {
            "agent": self.name,
            "status": "pending_approval",
            "text": (
                f"*Assignment Solution Gate* — *{(target_path.split('/', 1)[-1] if target_path else target_doc) or user_prompt}* ({target_course})\n\n"
                f"Click *Solve & Generate Document* below to produce the worked solution as a Word document and PDF."
            ),
            "blocks": blocks,
        }

    def execute_confirmed_assignment_solve(
        self,
        action_payload: Dict[str, Any],
        context: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Executes full assignment solving ONLY after user clicks the [Solve & Generate Document] button."""
        import html as html_lib
        from datetime import datetime

        user_prompt = action_payload.get("user_prompt", "Solve assignment")
        target_course = action_payload.get("target_course") or None
        target_doc = action_payload.get("target_doc") or None
        target_path = action_payload.get("target_path") or None

        self.report_status(context, f"Reading {(target_doc or 'assignment')[:26]}...")
        assign_chunks = self._load_course_file(target_path) if target_path else []
        if assign_chunks:
            # Whole assignment, in order, capped near 40k characters.
            kept, total = [], 0
            for ch in assign_chunks:
                total += len(ch.get("text", ""))
                if total > 40000:
                    break
                kept.append(ch)
            assign_chunks = kept
        else:
            assign_chunks = self.ingestor.search_academic(
                f"{target_course or ''} {target_doc or ''} {user_prompt}",
                limit=10,
                candidate_pool=30,
                target_filename=target_doc,
                target_course=target_course if target_course and target_course != "Coursework" else None,
            )
        # Also pull supporting lecture/handout context from the same course
        support_chunks = self.ingestor.search_academic(
            f"{target_course or ''} {user_prompt} concepts formulas method",
            limit=4,
            target_course=target_course if target_course and target_course != "Coursework" else None,
        )
        seen = {(r.get("citation"), r.get("text", "")[:80]) for r in assign_chunks}
        merged = list(assign_chunks)
        for sc in support_chunks:
            k = (sc.get("citation"), sc.get("text", "")[:80])
            if k not in seen:
                merged.append(sc)
                seen.add(k)

        self.report_status(context, "Solving assignment & building PDF/MD...")
        ctx = dict(context or {})
        merged = merged[: max(14, len(assign_chunks) + 4)]
        grounded_context = self._ground(ctx, merged)
        ctx["_custom_gen_status_sent"] = True
        ctx["_grounded_results"] = merged
        ctx["_max_tokens"] = 24000  # reasoning tokens count against this
        ctx["_timeout"] = 300
        ctx["_openai_tier"] = "solve"
        page_images = self._render_pdf_pages(target_path) if target_path else []
        if page_images:
            # Diagrams (Bayes nets, trees, plots) are drawings the text extraction can't see.
            ctx["image_paths"] = page_images
            ctx["_max_images"] = len(page_images)
            ctx["_image_detail"] = "high"

        prompt = (
            f"The student has explicitly confirmed they want a complete worked solution document.\n"
            f"Course: {target_course or 'Coursework'}\n"
            f"Target Assignment: {target_doc or user_prompt}\n"
            f"Original Request: {user_prompt}\n\n"
            f"Work from {grounded_context}.\n\n"
            + (f"The full text of the assignment ({target_doc}) is in the first sources, and images of its pages are attached "
               f"(read network structures, tables and numbers from them). Answer every question in it, in order.\n\n"
               if target_path and assign_chunks else "")
            + f"Produce a thorough, submission-grade worked solution document:\n"
            f"1. Break down EVERY question/part clearly (e.g., *Question 1*, *Question 2*, etc.).\n"
            f"2. Show full step-by-step derivations, formulas, quantitative calculations, and Markdown comparison tables where applicable.\n"
            f"3. Carry every calculation through to a final number (or a definite yes/no with the reason). Never leave a "
            f"placeholder, 'compute similarly', or '[calculation]'; if a value truly cannot be read from the sources, say which value is missing.\n"
            f"4. Write the conditional bar as ∣ (P(r ∣ c)), never the | character, so tables stay intact.\n"
            f"5. Check conditional-independence answers against d-separation rules (conditioning on a common effect makes its causes dependent).\n"
            f"6. Cite the source number [n] for the question text and every method used.\n"
            f"7. End with a *Final Answers* table with one row per question part and its final value. Nothing after it: no offers or follow-up suggestions.\n"
        )
        solution_text = self.generate_response(prompt, context=ctx)
        solution_text = re.sub(r"\s?\[[^\[\]|\n]{2,60}\|[^\[\]|\n]{2,80}\|[^\[\]\n]{1,40}\](?=\[\d+\])", "", solution_text)

        export_dir = config.DATA_DIR / "exports"
        export_dir.mkdir(parents=True, exist_ok=True)
        ts_slug = datetime.now().strftime("%Y%m%d_%H%M")
        safe_slug = re.sub(r"[^a-zA-Z0-9]+", "_", (target_doc or target_course or "assignment")[:32]).strip("_")
        md_path = export_dir / f"solution_{safe_slug}_{ts_slug}.md"
        pdf_path = export_dir / f"solution_{safe_slug}_{ts_slug}.pdf"
        html_path = export_dir / f"solution_{safe_slug}_{ts_slug}.html"

        md_path.write_text(f"# Worked Solution: {target_doc or user_prompt}\n**Course:** {target_course}\n\n{solution_text}\n", encoding="utf-8")
        rendered_pdf = self._render_text_to_pdf(f"Solution — {target_doc or target_course or 'Assignment'}", solution_text, pdf_path)

        # Clean printable HTML version viewable in browser
        safe_body = html_lib.escape(solution_text).replace("\n", "<br/>")
        html_doc = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="UTF-8"><title>Solution — {html_lib.escape(str(target_doc or 'Assignment'))}</title>
<style>
body{{font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;max-width:900px;margin:32px auto;padding:24px 32px;background:#0b0f19;color:#e5e7eb;line-height:1.65;}}
h1{{color:#38bdf8;border-bottom:1px solid rgba(255,255,255,0.12);padding-bottom:10px;}}
.meta{{color:#94a3b8;font-size:13px;margin-bottom:20px;}}
.content{{background:#111827;border:1px solid rgba(255,255,255,0.08);border-radius:12px;padding:24px;white-space:pre-wrap;}}
.btn{{display:inline-block;margin-bottom:16px;padding:8px 14px;background:#38bdf8;color:#090a0f;font-weight:600;border-radius:8px;text-decoration:none;cursor:pointer;border:none;}}
@media print{{body{{background:#fff;color:#111;}} .content{{background:#fff;border:none;}} .btn{{display:none;}}}}
</style></head><body>
<button class="btn" onclick="window.print()">Print / Save as PDF</button>
<h1>Worked Solution: {html_lib.escape(str(target_doc or user_prompt))}</h1>
<div class="meta">Course: {html_lib.escape(str(target_course or 'Coursework'))} · Generated by Argus</div>
<div class="content">{safe_body}</div>
</body></html>"""
        html_path.write_text(html_doc, encoding="utf-8")

        docx_path = export_dir / f"solution_{safe_slug}_{ts_slug}.docx"
        try:
            from src.utils.docx_export import write_docx

            write_docx(
                docx_path,
                f"Worked Solution: {target_doc or 'Assignment'}",
                re.sub(r"\n+\*(Sources|Retrieved, not cited in the answer)\*\n", "\n\n## \\1\n", solution_text),
                subtitle=f"{target_course or 'Coursework'} · Generated by Argus {datetime.now():%b %d, %Y}",
            )
        except Exception as e:
            logger.warning(f"Word export failed for {docx_path.name}: {e}")
            docx_path = None

        file_paths = [str(docx_path)] if docx_path else []
        if rendered_pdf:
            file_paths.append(str(rendered_pdf))
        base_url = "http://localhost:8000/exports"
        links = []
        if docx_path:
            links.append(f"<{base_url}/{docx_path.name}|Word document>")
        if rendered_pdf:
            links.append(f"<{base_url}/{pdf_path.name}|PDF>")
        links.append(f"<{base_url}/{html_path.name}|Printable page>")
        links_line = "*Download:* " + " · ".join(links)

        return {
            "agent": self.name,
            "text": f"*Assignment Solution Generated* (`{target_doc or 'Assignment'}`)\n{links_line}\n\n{solution_text}",
            "file_paths": file_paths,
            "trace_id": ctx.get("_last_trace_id"),
        }

    def generate_mock_quiz_html(self, user_prompt: str, context: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Generates an interactive dark-mode HTML mock quiz for a specified lecture/handout range and question count,
        serves it on Mission Control (`http://localhost:8000/quizzes/<file>.html`), and returns the clickable link."""
        import html as html_lib
        import json as json_lib
        from datetime import datetime

        p_low = user_prompt.lower()
        target_course = self._resolve_target_course(user_prompt, context)

        # Parse question count (default 10, range 3..30)
        q_match = re.search(r"\b(\d{1,2})\s*(?:questions?|qs?|problems?|items?|mcqs?)\b", p_low)
        num_questions = int(q_match.group(1)) if q_match else 10
        num_questions = max(3, min(30, num_questions))

        # Parse lecture/handout/session/chapter range (e.g. "lectures 1-5", "handouts 1 to 3", "sessions 2-4")
        range_match = re.search(
            r"\b(lectures?|handouts?|sessions?|classes?|chapters?|modules?|decks?|weeks?)\s*#?\s*(\d+)\s*(?:-|–|—|to|through)\s*#?\s*(\d+)\b",
            p_low,
        )
        single_match = re.search(
            r"\b(lecture|handout|session|class|chapter|module|deck|week)\s*#?\s*(\d+)\b",
            p_low,
        )
        unit_label = ""
        unit_nums: List[int] = []
        if range_match:
            unit_label = range_match.group(1).rstrip("s").title()
            a, b = int(range_match.group(2)), int(range_match.group(3))
            if a <= b and (b - a) <= 15:
                unit_nums = list(range(a, b + 1))
        elif single_match:
            unit_label = single_match.group(1).title()
            unit_nums = [int(single_match.group(2))]

        scope_str = f"{unit_label}s {unit_nums[0]}–{unit_nums[-1]}" if len(unit_nums) > 1 else (
            f"{unit_label} {unit_nums[0]}" if len(unit_nums) == 1 else "Course Materials"
        )
        include_solutions = "without solutions" not in p_low and "no solutions" not in p_low

        self.report_status(context, f"Gathering {scope_str[:22]} slides...")
        results: List[Dict[str, Any]] = []
        seen_keys = set()

        # If a lecture/handout range was given, pull grounded chunks per lecture number so coverage spans the entire range!
        if unit_nums:
            files_map = getattr(self.ingestor, "_state", {}).get("files", {})
            course_tokens = [
                t for t in re.findall(r"\b[a-zA-Z0-9]{4,}\b", (target_course or "").lower())
                if t not in {"fall", "2026", "fa2026", "emba", "course"}
            ]
            for num in unit_nums:
                matched_fn = None
                for fp_str in files_map.keys():
                    fp_low = fp_str.lower()
                    fn = Path(fp_str).name
                    fn_low = fn.lower()
                    if course_tokens and not any(ct in fp_low for ct in course_tokens):
                        continue
                    if (
                        re.match(rf"^{num}[\s_\-\.]", fn_low)
                        or re.search(rf"(?:lecture|handout|session|class|ppt|chapter|tlv|s)[_\s\#\-]*0?{num}\b", fn_low)
                    ) and fn_low.endswith(".pdf"):
                        matched_fn = fn
                        break
                sub_hits = self.ingestor.search_academic(
                    f"{target_course or ''} {unit_label} {num} key concepts definitions formulas examples",
                    limit=3,
                    target_filename=matched_fn,
                    target_course=target_course,
                )
                for h in sub_hits:
                    k = (h.get("citation"), h.get("text", "")[:80])
                    if k not in seen_keys:
                        results.append(h)
                        seen_keys.add(k)
        else:
            results = self.ingestor.search_academic(
                f"{target_course or ''} {user_prompt} key concepts definitions formulas exam",
                limit=14,
                candidate_pool=30,
                target_course=target_course,
            )

        if not results:
            return {
                "agent": self.name,
                "text": "📚 No matching course materials found in Qdrant for this quiz. Include the course name (e.g. `COMS 4701`, `FP&A`, `Leader's Voice`).",
            }

        grounded_context = self.ingestor.format_grounded_context(results[:16])
        self.report_status(context, f"Generating {num_questions}-question HTML quiz...")
        ctx = dict(context or {})
        ctx["_custom_gen_status_sent"] = True
        ctx["_grounded_results"] = results[:16]

        prompt = (
            f"Create a rigorous, exam-calibrated mock quiz strictly grounded in these CourseWorks materials.\n"
            f"Course: {target_course or 'Coursework'}\n"
            f"Scope: {scope_str}\n"
            f"Exact Question Count: {num_questions}\n\n"
            f"Grounded Materials:\n{grounded_context}\n\n"
            f"Return ONLY a valid JSON array of EXACTLY {num_questions} objects (no markdown fences, no commentary outside JSON). "
            f"Each object must have:\n"
            f'{{"number": 1, "topic": "Short topic/lecture label", "citation": "[Course | File | Slide]", '
            f'"question": "Clear exam-level question text", '
            f'"options": ["A) ...", "B) ...", "C) ...", "D) ..."], '
            f'"correct_index": 0, '
            f'"solution": "Detailed step-by-step explanation of why the correct option is right and why key distractors are wrong."}}\n'
        )
        raw_out = self.generate_uncited(prompt, context=ctx)  # JSON output

        # Robust JSON extraction
        questions: List[Dict[str, Any]] = []
        try:
            cleaned_json = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_out.strip(), flags=re.IGNORECASE)
            arr_m = re.search(r"\[\s*\{.*\}\s*\]", cleaned_json, flags=re.DOTALL)
            parsed = json_lib.loads(arr_m.group(0) if arr_m else cleaned_json)
            if isinstance(parsed, list):
                questions = parsed
        except Exception as je:
            logger.warning(f"Mock quiz JSON parse fallback: {je}")

        if not questions:
            # Graceful fallback if LLM returned prose instead of strict JSON
            return self.generate_practice_quiz(user_prompt, context=context)

        quiz_dir = config.DATA_DIR / "quizzes"
        quiz_dir.mkdir(parents=True, exist_ok=True)
        ts_slug = datetime.now().strftime("%Y%m%d_%H%M%S")
        safe_slug = re.sub(r"[^a-zA-Z0-9]+", "_", f"{(target_course or 'course')[:22]}_{scope_str[:16]}").strip("_").lower()
        html_filename = f"quiz_{safe_slug}_{len(questions)}q_{ts_slug}.html"
        html_path = quiz_dir / html_filename

        title_text = f"{target_course or 'Coursework'} — Mock Quiz ({scope_str})"
        questions_json = json_lib.dumps(questions).replace("</", "<\\/")
        sol_flag = "true" if include_solutions else "false"

        quiz_html = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>{html_lib.escape(title_text)}</title>
  <style>
    :root {{ --bg:#090b12; --card:#111624; --border:rgba(255,255,255,0.09); --text:#f1f5f9; --muted:#94a3b8; --accent:#38bdf8; --ok:#34d399; --bad:#f87171; }}
    * {{ box-sizing:border-box; margin:0; padding:0; }}
    body {{ background:var(--bg); color:var(--text); font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif; line-height:1.6; padding-bottom:64px; }}
    header {{ position:sticky; top:0; z-index:40; background:rgba(9,11,18,0.92); backdrop-filter:blur(14px); border-bottom:1px solid var(--border); padding:14px 24px; display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:12px; }}
    .title {{ font-size:16px; font-weight:700; }}
    .sub {{ font-size:12px; color:var(--muted); }}
    .toolbar {{ display:flex; align-items:center; gap:10px; flex-wrap:wrap; }}
    .pill {{ padding:5px 12px; border-radius:20px; background:rgba(56,189,248,0.12); border:1px solid rgba(56,189,248,0.3); color:var(--accent); font-weight:600; font-size:13px; }}
    button {{ cursor:pointer; border:1px solid var(--border); background:#1c2333; color:var(--text); padding:7px 14px; border-radius:8px; font-size:13px; font-weight:600; transition:all .15s; }}
    button:hover {{ border-color:var(--accent); }}
    button.primary {{ background:var(--accent); color:#090b12; border-color:var(--accent); }}
    main {{ max-width:860px; margin:28px auto; padding:0 20px; display:flex; flex-direction:column; gap:18px; }}
    .progress-wrap {{ height:6px; background:#1e293b; border-radius:99px; overflow:hidden; margin-bottom:4px; }}
    .progress-bar {{ height:100%; width:0%; background:linear-gradient(90deg,#38bdf8,#818cf8); transition:width .25s; }}
    .q-card {{ background:var(--card); border:1px solid var(--border); border-radius:14px; padding:22px; }}
    .q-meta {{ display:flex; justify-content:space-between; gap:10px; font-size:12px; color:var(--muted); margin-bottom:10px; flex-wrap:wrap; }}
    .q-topic {{ color:var(--accent); font-weight:600; }}
    .q-text {{ font-size:16px; font-weight:600; margin-bottom:16px; }}
    .options {{ display:flex; flex-direction:column; gap:9px; }}
    .opt {{ display:flex; align-items:flex-start; gap:10px; padding:11px 14px; border-radius:10px; border:1px solid var(--border); background:rgba(255,255,255,0.02); cursor:pointer; transition:all .15s; }}
    .opt:hover {{ background:rgba(56,189,248,0.06); border-color:rgba(56,189,248,0.35); }}
    .opt.selected {{ border-color:var(--accent); background:rgba(56,189,248,0.12); }}
    .opt.correct {{ border-color:var(--ok); background:rgba(52,211,153,0.14); }}
    .opt.wrong {{ border-color:var(--bad); background:rgba(248,113,113,0.14); }}
    .opt input {{ margin-top:4px; accent-color:var(--accent); }}
    .q-actions {{ margin-top:14px; display:flex; gap:10px; align-items:center; }}
    .sol-box {{ margin-top:14px; padding:14px 16px; border-radius:10px; background:rgba(52,211,153,0.07); border:1px solid rgba(52,211,153,0.28); font-size:14px; display:none; }}
    .sol-box.open {{ display:block; }}
    .cite {{ margin-top:8px; font-size:11px; color:var(--muted); font-family:ui-monospace,Menlo,monospace; }}
    @media print {{ header .toolbar button {{ display:none; }} .sol-box {{ display:block !important; }} body {{ background:#fff; color:#111; }} .q-card {{ background:#fff; border-color:#ccc; }} }}
  </style>
</head>
<body>
  <header>
    <div>
      <div class="title">👁️ Argus Interactive Mock Quiz</div>
      <div class="sub">{html_lib.escape(title_text)} · {len(questions)} Questions</div>
    </div>
    <div class="toolbar">
      <span class="pill" id="score-pill">Score: 0 / {len(questions)}</span>
      <button class="primary" onclick="gradeAll()">Grade Quiz</button>
      <button onclick="toggleAllSolutions()">Reveal All Solutions</button>
      <button onclick="resetQuiz()">Reset</button>
      <button onclick="window.print()">Print / PDF</button>
    </div>
  </header>
  <main>
    <div class="progress-wrap"><div class="progress-bar" id="progress-bar"></div></div>
    <div id="quiz-root"></div>
  </main>
  <script>
    const QUESTIONS = {questions_json};
    const INCLUDE_SOLUTIONS = {sol_flag};
    const selections = {{}};
    let allRevealed = false;

    function escapeHtml(s) {{
      return String(s || "").replace(/[&<>"']/g, m => ({{ "&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;" }}[m]));
    }}

    function render() {{
      const root = document.getElementById("quiz-root");
      root.innerHTML = QUESTIONS.map((q, idx) => {{
        const opts = (q.options || []).map((opt, oi) => `
          <label class="opt" id="opt-${{idx}}-${{oi}}" onclick="selectOption(${{idx}}, ${{oi}})">
            <input type="radio" name="q_${{idx}}" value="${{oi}}" ${{selections[idx] === oi ? "checked" : ""}} />
            <span>${{escapeHtml(opt)}}</span>
          </label>
        `).join("");
        const solBtn = INCLUDE_SOLUTIONS ? `<button onclick="toggleSol(${{idx}})">Show Solution</button>` : "";
        return `
          <div class="q-card" id="card-${{idx}}">
            <div class="q-meta">
              <span class="q-topic">Question ${{idx + 1}} · ${{escapeHtml(q.topic || "Core Concept")}}</span>
              <span>${{escapeHtml(q.citation || "")}}</span>
            </div>
            <div class="q-text">${{escapeHtml(q.question)}}</div>
            <div class="options">${{opts}}</div>
            <div class="q-actions">
              <button onclick="checkOne(${{idx}})">Check Answer</button>
              ${{solBtn}}
              <span id="status-${{idx}}" style="font-size:13px;font-weight:600;"></span>
            </div>
            <div class="sol-box" id="sol-${{idx}}">
              <div><strong>Answer:</strong> ${{escapeHtml((q.options || [])[q.correct_index] || "")}}</div>
              <div style="margin-top:6px;">${{escapeHtml(q.solution || "")}}</div>
              <div class="cite">Source: ${{escapeHtml(q.citation || "CourseWorks")}}</div>
            </div>
          </div>
        `;
      }}).join("");
      updateProgress();
    }}

    function selectOption(qIdx, oIdx) {{
      selections[qIdx] = oIdx;
      const q = QUESTIONS[qIdx];
      (q.options || []).forEach((_, i) => {{
        const el = document.getElementById(`opt-${{qIdx}}-${{i}}`);
        if (el) el.classList.toggle("selected", i === oIdx);
      }});
      updateProgress();
    }}

    function updateProgress() {{
      const answered = Object.keys(selections).length;
      document.getElementById("progress-bar").style.width = `${{(answered / Math.max(QUESTIONS.length, 1)) * 100}}%`;
    }}

    function checkOne(qIdx) {{
      const q = QUESTIONS[qIdx];
      const chosen = selections[qIdx];
      const st = document.getElementById(`status-${{qIdx}}`);
      if (chosen === undefined) {{ st.textContent = "Select an option first"; st.style.color = "var(--muted)"; return; }}
      (q.options || []).forEach((_, i) => {{
        const el = document.getElementById(`opt-${{qIdx}}-${{i}}`);
        if (!el) return;
        el.classList.remove("correct", "wrong");
        if (i === q.correct_index) el.classList.add("correct");
        else if (i === chosen) el.classList.add("wrong");
      }});
      if (chosen === q.correct_index) {{ st.textContent = "✅ Correct!"; st.style.color = "var(--ok)"; }}
      else {{ st.textContent = "❌ Incorrect"; st.style.color = "var(--bad)"; }}
      if (INCLUDE_SOLUTIONS) document.getElementById(`sol-${{qIdx}}`).classList.add("open");
      updateScore();
    }}

    function gradeAll() {{
      QUESTIONS.forEach((_, idx) => {{ if (selections[idx] !== undefined) checkOne(idx); }});
      updateScore();
    }}

    function updateScore() {{
      let correct = 0;
      QUESTIONS.forEach((q, idx) => {{ if (selections[idx] === q.correct_index) correct++; }});
      document.getElementById("score-pill").textContent = `Score: ${{correct}} / ${{QUESTIONS.length}}`;
    }}

    function toggleSol(qIdx) {{
      document.getElementById(`sol-${{qIdx}}`).classList.toggle("open");
    }}

    function toggleAllSolutions() {{
      allRevealed = !allRevealed;
      QUESTIONS.forEach((_, idx) => {{
        const el = document.getElementById(`sol-${{idx}}`);
        if (el) el.classList.toggle("open", allRevealed);
      }});
    }}

    function resetQuiz() {{
      for (const k of Object.keys(selections)) delete selections[k];
      allRevealed = false;
      document.getElementById("score-pill").textContent = `Score: 0 / ${{QUESTIONS.length}}`;
      render();
    }}

    render();
  </script>
</body>
</html>"""
        html_path.write_text(quiz_html, encoding="utf-8")
        quiz_url = f"http://localhost:8000/quizzes/{html_filename}"

        topics_preview = ", ".join(dict.fromkeys((q.get("topic") or "Concept") for q in questions[:5]))
        summary_text = (
            f"📝 *Interactive Mock Quiz Ready — {target_course or 'Coursework'}*\n\n"
            f"• *Scope:* {scope_str}\n"
            f"• *Questions:* `{len(questions)}` exam-style questions {'(with interactive solutions & slide citations)' if include_solutions else ''}\n"
            f"• *Topics Covered:* {topics_preview}\n\n"
            f"🔗 *Launch Interactive Quiz:* <{quiz_url}|Open Mock Quiz in Browser ({len(questions)} Questions)>\n"
            f"_I also attached the standalone `{html_filename}` file below so you can open it offline or print to PDF._"
        )
        return {
            "agent": self.name,
            "text": summary_text,
            "quiz_url": quiz_url,
            "file_paths": [str(html_path)],
            "trace_id": ctx.get("_last_trace_id"),
        }

    TOOLS_CATALOG = """
1. answer_coursework_question
   - When: User asks a conceptual, lecture, slide, syllabus, rubric, exam date/format, specific announcement content question (e.g. "what did the professor announce about the exam?"), specific course assignment/deadline question, or uploaded an image/file to analyze. ALWAYS prefer this if the user asks a specific question about a course, exam, or announcement details!
   - Args: {"course_hint": "course name if mentioned else ''", "doc_hint": "document/lecture/assignment name if mentioned else ''"}
2. view_deadlines
   - When: User wants a global overview of upcoming CourseWorks deadlines/assignments across ALL courses (no specific course question).
   - Args: {"timeframe": "today | tomorrow | this_week | all"}
3. view_announcements
   - When: User wants to browse or list recent CourseWorks announcements (across all courses or filtered to a specific course).
   - Args: {"course_hint": "course name if specified else ''", "days_back": 14}
4. generate_mock_quiz_html
   - When: User wants an interactive mock quiz / mock exam / practice test (especially specifying lecture ranges, number of questions, or HTML/solutions).
   - Args: {}
5. generate_practice_quiz
   - When: User specifically wants Anki flashcards or conversational Socratic practice questions.
   - Args: {}
6. generate_exam_cheat_sheet
   - When: User wants an exam cheat sheet, formula sheet, cram sheet, or downloadable PDF study guide.
   - Args: {}
7. propose_assignment_solve
   - When: User asks Argus to solve, complete, or write worked solutions for an assignment/homework/case study (ALWAYS opens a confirmation button gate first — never auto-solves).
   - Args: {}
8. generate_pre_class_brief
   - When: User wants a 3-minute pre-class prep brief or cold-call talking points for an upcoming class session.
   - Args: {"course_hint": "course name if mentioned else ''"}
9. list_indexed_materials
   - When: User asks for an overview of which course files, slides, lectures, or materials Argus has indexed. NOT when the user is telling you where a specific file is (that continues the earlier request).
   - Args: {}
10. sync_announcements
   - When: User explicitly asks to sync/index CourseWorks announcements.
   - Args: {}
11. sync_courseworks
   - When: User explicitly asks to sync/crawl/download all fresh materials (files, syllabi, assignments, announcements) from Columbia CourseWorks.
   - Args: {}
12. sync_gradescope_ed
   - When: User explicitly asks to sync/scrape Gradescope or Ed Discussion.
   - Args: {"target": "gradescope | ed | both"}
13. sync_calendar_deadlines
   - When: User asks to push/sync CourseWorks deadlines onto Google Calendar.
   - Args: {}
"""

    def sync_courseworks_announcements(self, context: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Syncs all CourseWorks announcements incrementally and indexes new/updated ones into Qdrant."""
        from src.gateway.slack_logger import slack_log_router
        self.report_status(context, "Syncing CourseWorks announcements...")
        ann_res = self.courseworks.sync_announcements_only()
        self.report_status(context, "Indexing announcements into Qdrant...")
        ingest_res = self.ingestor.scan_and_ingest()

        total_anns = ann_res.get("announcements_synced", 0)
        new_anns = ann_res.get("new_or_updated", 0)
        new_chunks = ingest_res.get("new_chunks_indexed", 0)
        courses_cnt = ann_res.get("courses_count", 0)

        slack_log_router.post_log(
            category="CourseWorks Announcements Sync",
            summary=f"Synced {total_anns} announcements ({new_anns} new/updated) and indexed {new_chunks} new chunks into Qdrant",
            level="success" if new_chunks > 0 else "info",
            metrics={"courses": courses_cnt, "announcements": total_anns, "new_chunks": new_chunks},
        )
        return {
            "agent": self.name,
            "status": "success",
            "text": (
                f"**CourseWorks Announcements Synced & Indexed**\n"
                f"• **Courses scanned:** {courses_cnt}\n"
                f"• **Total announcements synced:** {total_anns} (`{new_anns}` new/updated)\n"
                f"• **New Qdrant chunks indexed:** `{new_chunks}`"
            ),
            "sync_data": ann_res,
            "ingest_data": ingest_res,
        }

    def view_recent_announcements(
        self,
        course_hint: str = "",
        days_back: int = 14,
        context: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Fetches recent CourseWorks announcements and renders them in a minimalist native Slack table."""
        from src.gateway.ui_cards import SlackCardBuilder
        self.report_status(context, "Fetching CourseWorks announcements...")
        anns = self.courseworks.get_announcements(days_back=days_back)
        title = f"Announcements — Last {days_back} Days"
        if course_hint:
            hint_low = course_hint.lower()
            filtered = [a for a in anns if hint_low in (a.get("course") or "").lower() or hint_low in SlackCardBuilder.shorten_course_name(a.get("course", "")).lower()]
            if not filtered:
                # Broaden search without days_back limit for specific course
                all_anns = self.courseworks.get_announcements(days_back=None)
                filtered = [a for a in all_anns if hint_low in (a.get("course") or "").lower() or hint_low in SlackCardBuilder.shorten_course_name(a.get("course", "")).lower()]
            anns = filtered
            title = f"Announcements — {course_hint}"

        payload = SlackCardBuilder.build_announcements_payload(anns, title=title)
        return {
            "agent": self.name,
            "text": payload["text"],
            "blocks": payload.get("blocks"),
            "attachments": payload.get("attachments"),
            "announcements": anns,
        }

    def _build_deadlines_widget_response(self, timeframe: str = "all", context: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        from src.gateway.ui_cards import SlackCardBuilder
        self.report_status(context, "Checking CourseWorks deadlines...")
        all_dl = self.get_upcoming_deadlines()
        tf = (timeframe or "all").lower()
        if tf == "today":
            filtered_dl = [d for d in all_dl if "today" in (d.get("due_human") or "").lower() or "overdue" in (d.get("due_human") or "").lower()]
            card_title = "Deadlines Due Today"
        elif tf == "tomorrow":
            filtered_dl = [d for d in all_dl if "tomorrow" in (d.get("due_human") or "").lower()]
            card_title = "Deadlines Due Tomorrow"
        elif tf == "this_week":
            filtered_dl = [d for d in all_dl if float(d.get("hours_remaining", 999)) <= 24 * 7]
            card_title = "Deadlines This Week"
        else:
            filtered_dl = all_dl
            card_title = "Upcoming Deadlines"
        payload = SlackCardBuilder.build_deadline_scan_payload(
            deadlines=filtered_dl,
            pending_todos=None,
            title=card_title,
        )
        return {
            "agent": self.name,
            "text": payload["text"],
            "blocks": payload.get("blocks"),
            "attachments": payload.get("attachments"),
            "deadlines": filtered_dl,
        }

    def execute(self, user_prompt: str, context: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """LLM-first academic tool router with dynamic indexed course catalog (no hardcoded shortcuts)."""
        self.report_status(context, "Thinking about academic request...")
        indexed_courses = self._get_indexed_courses()
        courses_list_str = "\n".join(f"  - {c}" for c in indexed_courses[:30])
        plan = self.plan_tool_call(
            user_prompt=user_prompt,
            tools_catalog=self.TOOLS_CATALOG,
            context=context,
            extra_instructions=(
                f"Available Indexed Courses (pick the EXACT matching name for `course_hint` when a course is referenced):\n{courses_list_str}\n\n"
                "- Carefully distinguish similar course names! For example, 'Gen AI for business' is "
                "'Generative AI for Business  Jeremy Korst  Malek Ben Sliman  FA2026', NOT 'Business Analytics III'.\n"
                "- If the user asks about a SPECIFIC course's exam, assignment, syllabus, presentation, announcement details, or concept, ALWAYS pick `answer_coursework_question` and populate `course_hint` with the EXACT course name from the list above.\n"
                "- Only pick `view_deadlines` when asking for a global deadline overview across courses.\n"
                "- If the user asks to solve an assignment/homework/case, ALWAYS pick `propose_assignment_solve`.\n"
                "- If the thread is about solving an assignment and the new message says where it is (a folder, file name or number, e.g. 'it's in conceptual > P3'), pick `propose_assignment_solve` again.\n"
                "- If the user asks to create/generate a mock quiz, practice exam, or quiz for specific lectures/questions, pick `generate_mock_quiz_html`."
            ),
        )

        if plan:
            tool = plan.get("tool", "")
            args = plan.get("args") or {}
            ctx = dict(context or {})
            if args.get("course_hint"):
                ctx["_llm_target_course"] = str(args["course_hint"]).strip()

            if tool == "answer_coursework_question":
                return self.answer_coursework_question(user_prompt, context=ctx)
            if tool == "view_deadlines":
                return self._build_deadlines_widget_response(timeframe=args.get("timeframe", "all"), context=ctx)
            if tool == "view_announcements":
                return self.view_recent_announcements(
                    course_hint=args.get("course_hint", ""),
                    days_back=int(args.get("days_back") or 14),
                    context=ctx,
                )
            if tool == "sync_announcements":
                return self.sync_courseworks_announcements(context=ctx)
            if tool == "generate_mock_quiz_html":
                return self.generate_mock_quiz_html(user_prompt, context=ctx)
            if tool == "generate_practice_quiz":
                return self.generate_practice_quiz(user_prompt, context=ctx)
            if tool == "generate_exam_cheat_sheet":
                return self.generate_exam_cheat_sheet(user_prompt, context=ctx)
            if tool == "propose_assignment_solve":
                return self.propose_assignment_solve(user_prompt, context=ctx)
            if tool == "generate_pre_class_brief":
                target_c = args.get("course_hint") or self._resolve_target_course(user_prompt, ctx) or user_prompt
                return self.generate_pre_class_brief(target_c, session_title=user_prompt, context=ctx)
            if tool == "list_indexed_materials":
                return self._list_indexed_materials(user_prompt)
            if tool == "sync_courseworks":
                sync_res = self.sync_courseworks_materials()
                return {"agent": self.name, "text": sync_res["text"], "sync_data": sync_res}
            if tool == "sync_gradescope_ed":
                return self.sync_gradescope_and_ed(target=args.get("target", "both"), context=ctx)
            if tool == "sync_calendar_deadlines":
                return self.sync_deadlines_to_calendar()

        # Offline fallback ONLY when Gemini API is unreachable
        p_lower = user_prompt.lower()
        if re.search(r"\b(?:solve|complete|write\s+solutions?\s+for)\b", p_lower) and any(w in p_lower for w in ["assignment", "homework", "hw", "case"]):
            return self.propose_assignment_solve(user_prompt, context=context)
        if any(w in p_lower for w in ["mock quiz", "mock exam", "practice test", "html quiz"]):
            return self.generate_mock_quiz_html(user_prompt, context=context)
        if any(w in p_lower for w in ["cheat sheet", "formula sheet"]):
            return self.generate_exam_cheat_sheet(user_prompt, context=context)
        if any(w in p_lower for w in ["deadline", "deadlines", "due"]) and not self._resolve_target_course(user_prompt, context):
            tf = "today" if "today" in p_lower else ("tomorrow" if "tomorrow" in p_lower else "all")
            return self._build_deadlines_widget_response(timeframe=tf, context=context)
        return self.answer_coursework_question(user_prompt, context=context)

    def _list_indexed_materials(self, user_prompt: str) -> Dict[str, Any]:
        """Lists every indexed file per course (from the ingest state), grouped by course and subfolder."""
        all_files: Dict[str, Dict[str, set]] = {}  # course folder -> {subfolder -> {filenames}}
        for rel, meta in getattr(self.ingestor, "_state", {}).get("files", {}).items():
            if not meta.get("doc_ids"):
                continue
            parts = rel.split("/")
            if len(parts) < 2:
                continue
            course = parts[0].replace("_", " ")
            sub = parts[1] if len(parts) > 2 else "(top level)"
            all_files.setdefault(course, {}).setdefault(sub, set()).add(parts[-1])

        # Filter to the course the user is asking about using keyword overlap
        p_lower = user_prompt.lower()
        # Extract meaningful words from the query (skip common stop words)
        stop_words = {"what", "which", "do", "you", "have", "access", "to", "in", "the", "a", "an",
                       "my", "for", "of", "and", "or", "materials", "files", "course", "class",
                       "show", "list", "get", "me", "are", "is", "can", "all", "from"}
        query_words = [w for w in p_lower.split() if w not in stop_words and len(w) > 2]
        
        filtered = {}
        for course, subfolders in all_files.items():
            course_lower = course.lower()
            # Count how many query words appear in the course name
            matches = sum(1 for w in query_words if w in course_lower)
            if matches >= 1:
                filtered[course] = subfolders
        
        # If no specific course matched, show everything
        display = filtered if filtered else all_files

        from src.gateway.ui_cards import SlackCardBuilder
        payload = SlackCardBuilder.build_materials_inventory_payload(display)
        return {
            "agent": self.name,
            "text": payload["text"],
            "attachments": payload.get("attachments"),
            "materials": {c: {f: list(fls) for f, fls in subs.items()} for c, subs in display.items()},
        }

    def fallback_response(self, user_prompt: str, context: Optional[Dict[str, Any]] = None) -> str:
        if context and context.get("_grounded_results"):
            return self._generate_grounded_mock_response(user_prompt, context["_grounded_results"])
        return self.format_deadlines_summary()

