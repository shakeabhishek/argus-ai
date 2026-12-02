import json
import logging
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from config import config
from src.browser.tool import BrowserTool

logger = logging.getLogger(__name__)


class GradescopeEdSyncService:
    """Scrapes active Gradescope assignment deadlines and Ed Discussion pinned/endorsed TA clarifications
    using the persistent Playwright `argus-browser` sidecar.

    Uses saved browser sessions (`gradescope` and `ed`) under `data/browser_sessions/`.
    If a session is not logged in yet, returns a clean prompt with the live noVNC URL so the
    user can sign in once and persist cookies automatically.
    """

    GRADESCOPE_URL = "https://www.gradescope.com/"
    ED_URL = "https://edstem.org/us/dashboard"

    def __init__(self, browser: Optional[BrowserTool] = None, docs_dir: Optional[Path] = None):
        self.browser = browser or BrowserTool()
        self.docs_dir = docs_dir or config.ACADEMIC_DOCS_DIR

    def sync_gradescope(self) -> Dict[str, Any]:
        """Scrapes active Gradescope courses and open assignment deadlines via argus-browser."""
        out_dir = self.docs_dir / "Gradescope_Sync"
        out_dir.mkdir(parents=True, exist_ok=True)
        run_res = self.browser.execute_run(
            steps=[
                f"goto {self.GRADESCOPE_URL}",
                "wait 2500",
                "extract_text body",
            ],
            session_name="gradescope",
            headed=False,
        )
        raw_text = "\n".join(run_res.step_logs or [])
        needs_login = (
            not run_res.success
            or "log in" in raw_text.lower()
            or "sign in" in raw_text.lower()
            or (run_res.last_url and "login" in run_res.last_url.lower())
        )
        if needs_login:
            vnc = config.BROWSER_VNC_URL or "http://localhost:6080/vnc.html"
            return {
                "status": "auth_required",
                "platform": "Gradescope",
                "deadlines": [],
                "message": (
                    f"🔑 *Gradescope Login Required*\n"
                    f"Open the live browser window (<{vnc}|noVNC Peep-In>), run `browse {self.GRADESCOPE_URL}`, "
                    f"sign in once with Columbia SSO, and re-run `sync gradescope`."
                ),
            }

        # Parse course & due-date lines from extracted page text
        date_lines = [
            ln.strip() for ln in raw_text.splitlines()
            if ln.strip() and re.search(r"\b(?:due|late due|jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)\b", ln, re.IGNORECASE)
        ]
        md_path = out_dir / "gradescope_deadlines.md"
        now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        content = (
            f"# Gradescope Active Assignments & Deadlines\n"
            f"Course: Gradescope Sync\n"
            f"Last Synced: {now_iso}\n\n"
            f"## Extracted Active Schedule\n"
            + ("\n".join(f"- {ln}" for ln in date_lines[:80]) if date_lines else raw_text[:2500])
            + "\n"
        )
        md_path.write_text(content, encoding="utf-8")

        return {
            "status": "success",
            "platform": "Gradescope",
            "file_path": str(md_path),
            "lines_captured": len(date_lines),
            "deadlines": date_lines[:20],
            "message": f"✅ Synced Gradescope dashboard (`{len(date_lines)}` schedule entries saved to `{md_path.name}`).",
        }

    def sync_ed_discussion(self) -> Dict[str, Any]:
        """Scrapes pinned and instructor-endorsed threads from Ed Discussion via argus-browser."""
        out_dir = self.docs_dir / "Ed_Discussion_Sync"
        out_dir.mkdir(parents=True, exist_ok=True)
        run_res = self.browser.execute_run(
            steps=[
                f"goto {self.ED_URL}",
                "wait 2500",
                "extract_text body",
            ],
            session_name="ed",
            headed=False,
        )
        raw_text = "\n".join(run_res.step_logs or [])
        needs_login = (
            not run_res.success
            or "sign in" in raw_text.lower()
            or "log in" in raw_text.lower()
            or (run_res.last_url and "login" in run_res.last_url.lower())
        )
        if needs_login:
            vnc = config.BROWSER_VNC_URL or "http://localhost:6080/vnc.html"
            return {
                "status": "auth_required",
                "platform": "Ed Discussion",
                "threads": [],
                "message": (
                    f"🔑 *Ed Discussion Login Required*\n"
                    f"Open the live browser window (<{vnc}|noVNC Peep-In>), run `browse {self.ED_URL}`, "
                    f"sign in once with Columbia SSO, and re-run `sync ed`."
                ),
            }

        thread_lines = [
            ln.strip() for ln in raw_text.splitlines()
            if len(ln.strip()) > 12
        ]
        md_path = out_dir / "ed_clarifications.md"
        now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        content = (
            f"# Ed Discussion — Pinned & Endorsed TA Clarifications\n"
            f"Course: Ed Discussion Sync\n"
            f"Last Synced: {now_iso}\n\n"
            f"## Active Course Announcements & Q&A\n"
            + "\n".join(f"- {ln}" for ln in thread_lines[:100])
            + "\n"
        )
        md_path.write_text(content, encoding="utf-8")

        return {
            "status": "success",
            "platform": "Ed Discussion",
            "file_path": str(md_path),
            "lines_captured": len(thread_lines),
            "message": f"✅ Synced Ed Discussion threads (`{len(thread_lines)}` lines saved to `{md_path.name}`).",
        }
