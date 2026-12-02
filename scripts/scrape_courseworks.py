#!/usr/bin/env python3
"""Argus Academic Co-Pilot :: Columbia CourseWorks Browser Scraper & Ingestor

Connects to Columbia CourseWorks via the Argus Browser Sidecar (or local Chromium),
allows interactive login with Duo 2FA via live noVNC (http://localhost:6080/vnc.html),
persists the portable session, crawls all active Fall 2026 courses & lecture materials,
downloads them to /Users/shakeitabhishek/Documents/columbia/Fall 2026/argus/,
and semantic-indexes them into Qdrant vector memory.
"""


import argparse
import logging
import os
import sys
import time
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

from config import config
from src.browser.session_manager import SessionManager
from src.browser.tool import BrowserTool
from src.services.courseworks_client import CourseWorksClient
from src.services.academic_ingestor import AcademicIngestor

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("CourseWorksScraper")


def run_courseworks_scraper(
    uni: Optional[str] = None,
    password: Optional[str] = None,
    max_wait_seconds: int = 300,
    force_login: bool = False,
):
    print("\n" + "=" * 75)
    print("👁️⚡️ ARGUS ACADEMIC COPILOT :: COLUMBIA COURSEWORKS SCRAPER")
    print("=" * 75)
    print(f"📁 Target Docs Directory: {config.ACADEMIC_DOCS_DIR}")
    print(f"🌐 CourseWorks URL:       {config.COURSEWORKS_BASE_URL}")
    print(f"👀 Live Peep-In (noVNC):  {config.BROWSER_VNC_URL}")
    print("=" * 75 + "\n")

    session_mgr = SessionManager()
    session_file = session_mgr.get_session_path("courseworks")
    session_exists, session_age, is_stale = session_mgr.get_session_info("courseworks")

    client = CourseWorksClient(docs_dir=config.ACADEMIC_DOCS_DIR)
    ingestor = AcademicIngestor(docs_dir=config.ACADEMIC_DOCS_DIR)

    # 1. Check if existing session is active
    if session_exists and not is_stale and not force_login and client.is_configured:
        print(f"🔍 Found existing CourseWorks session (Age: {session_age}d). Verifying authentication...")
        courses = client.get_active_courses()
        if courses and any(c.get("id") not in [101, 102] for c in courses):
            print(f"✅ Session active! Found {len(courses)} live enrolled courses.")
            _sync_and_ingest(client, ingestor)
            return
        else:
            print("⚠️ Session expired or unauthenticated. Launching interactive browser login...")

    # 2. Launch browser sidecar for interactive login / Duo 2FA
    print("🚀 Launching Argus Browser Sidecar for Columbia SSO & Duo 2FA...")
    print(f"\n👉 OPEN YOUR BROWSER TO: {config.BROWSER_VNC_URL}")
    print("👉 Log in with your Columbia UNI, password, and approve your Duo 2FA push.\n")

    columbia_uni = uni or os.getenv("COLUMBIA_UNI", "")
    columbia_pw = password or os.getenv("COLUMBIA_PASSWORD", "")

    from playwright.sync_api import sync_playwright

    tool = BrowserTool(session_manager=session_mgr)
    with sync_playwright() as p:
        browser = tool._connect_or_launch_browser(p, headed=True)
        context_args = {
            "viewport": {"width": 1280, "height": 800},
            "user_agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/123.0.0.0 Safari/537.36",
        }
        if session_exists and session_file.exists() and not force_login:
            context_args["storage_state"] = str(session_file)

        context = browser.new_context(**context_args)
        page = context.new_page()

        print(f"🌐 Navigating to {config.COURSEWORKS_BASE_URL}...")
        page.goto(config.COURSEWORKS_BASE_URL, wait_until="domcontentloaded")

        # Check if on CAS login page and credentials provided
        time.sleep(2)
        if "cas.columbia.edu" in page.url and columbia_uni and columbia_pw:
            print(f"🔑 Auto-filling Columbia UNI '{columbia_uni}'...")
            page.fill("#username", columbia_uni)
            page.fill("#password", columbia_pw)
            page.click("input[name='submit']")
            print("📲 Submitted login credentials! Please approve the Duo 2FA push notification on your device.")

        start_time = time.time()
        logged_in = False

        print("⏳ Waiting for login completion (timeout: 5 minutes)...")
        while (time.time() - start_time) < max_wait_seconds:
            curr_url = page.url.lower()
            try:
                body_text = page.locator("body").inner_text(timeout=2000)
            except Exception:
                body_text = ""

            # Check if navigated back to courseworks dashboard
            is_canvas = "courseworks2.columbia.edu" in curr_url or "canvas" in curr_url
            has_login_cue = session_mgr.check_login_status(body_text)

            if is_canvas and (has_login_cue is True or "/courses" in curr_url or "dashboard" in curr_url):
                if "cas.columbia.edu" not in curr_url and "login" not in curr_url:
                    print("\n🎉 [Argus] Columbia CourseWorks login detected!")
                    logged_in = True
                    time.sleep(3)
                    context.storage_state(path=str(session_file))
                    print(f"💾 Saved updated session state to {session_file}")
                    break

            time.sleep(3)
            elapsed = int(time.time() - start_time)
            print(f"   Waiting for Duo 2FA / SSO approval... ({elapsed}s elapsed)", end="\r", flush=True)

        page.screenshot(path=str(config.BROWSER_SESSIONS_DIR / "courseworks_login_status.png"))
        context.close()
        browser.close()

    if not logged_in:
        print("\n⚠️ Login timed out or was not completed.")
        return

    # 3. Synchronize materials and ingest into Qdrant
    client = CourseWorksClient(docs_dir=config.ACADEMIC_DOCS_DIR)
    _sync_and_ingest(client, ingestor)


def _sync_and_ingest(client: CourseWorksClient, ingestor: AcademicIngestor):
    print("\n📚 Fetching active courses & downloading lecture materials...")
    sync_res = client.sync_course_materials(max_files_per_course=15)
    print(f"✅ Downloaded {sync_res['files_synced']} files across {sync_res['courses_count']} courses.")
    print(f"📂 Saved into: {config.ACADEMIC_DOCS_DIR}")

    print("\n🧠 Indexing course slides, rubrics, and notes into Qdrant vector memory...")
    ingest_res = ingestor.ingest_all_courses(force_reindex=False)
    print(f"✨ Qdrant RAG Ingestion Complete:")
    print(f"   • Files scanned:   {ingest_res['files_scanned']}")
    print(f"   • Semantic chunks: {ingest_res['total_chunks_indexed']}")
    print("\n🎯 Academic Co-Pilot is now fully grounded in your CourseWorks materials!")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Argus CourseWorks Browser Scraper")
    parser.add_argument("--uni", help="Columbia UNI")
    parser.add_argument("--password", help="Columbia Password")
    parser.add_argument("--force-login", action="store_true", help="Force new login session")
    parser.add_argument("--timeout", type=int, default=300, help="Max wait seconds for Duo 2FA")
    args = parser.parse_args()

    run_courseworks_scraper(
        uni=args.uni,
        password=args.password,
        max_wait_seconds=args.timeout,
        force_login=args.force_login,
    )
