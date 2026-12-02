import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

from src.browser.models import BrowserRunResult, BrowserStep, BrowserTimeoutError, SecurityOriginError
from src.browser.session_manager import SessionManager
from src.browser.tool import BrowserTool


class TestBrowserSubsystem(unittest.TestCase):

    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.sessions_dir = Path(self.tmpdir.name)
        self.session_manager = SessionManager(sessions_dir=self.sessions_dir)
        self.tool = BrowserTool(session_manager=self.session_manager)

    def tearDown(self):
        self.tmpdir.cleanup()

    # =========================================================================
    # 1. Step Vocabulary & Parsing Tests
    # =========================================================================
    def test_step_parsing_fixed_vocabulary(self):
        s1 = self.tool.parse_step("goto https://columbia.edu")
        self.assertEqual(s1.action, "goto")
        self.assertEqual(s1.url, "https://columbia.edu")

        s2 = self.tool.parse_step("click button#submit-login")
        self.assertEqual(s2.action, "click")
        self.assertEqual(s2.selector, "button#submit-login")

        s3 = self.tool.parse_step("fill input#username uni1234")
        self.assertEqual(s3.action, "fill")
        self.assertEqual(s3.selector, "input#username")
        self.assertEqual(s3.value, "uni1234")

        s4 = self.tool.parse_step("fill input#password secret:COLUMBIA_PASSWORD")
        self.assertEqual(s4.action, "fill")
        self.assertEqual(s4.value, "secret:COLUMBIA_PASSWORD")
        self.assertIn("[REDACTED_SECRET]", s4.to_safe_repr())

        s5 = self.tool.parse_step("press Enter")
        self.assertEqual(s5.action, "press")
        self.assertEqual(s5.key, "Enter")

        s6 = self.tool.parse_step("wait 2500")
        self.assertEqual(s6.action, "wait")
        self.assertEqual(s6.wait_val, "2500")

        s7 = self.tool.parse_step("text h1.page-title")
        self.assertEqual(s7.action, "text")
        self.assertEqual(s7.selector, "h1.page-title")

        s8 = self.tool.parse_step("screenshot data/screenshot.png")
        self.assertEqual(s8.action, "screenshot")
        self.assertEqual(s8.path, "data/screenshot.png")

        s9 = self.tool.parse_step("await_code Enter 6-digit Duo push code")
        self.assertEqual(s9.action, "await_code")
        self.assertEqual(s9.prompt, "Enter 6-digit Duo push code")

        with self.assertRaises(ValueError):
            self.tool.parse_step("eval_arbitrary_javascript alert(1)")

    # =========================================================================
    # 2. Security Origin Allowlist & Credential Protection
    # =========================================================================
    def test_origin_allowlist_enforcement(self):
        # Columbia secret targeted at authorized domain -> Allowed
        self.session_manager.validate_origin_for_secret(
            secret_name="COLUMBIA_PASSWORD",
            target_url="https://courseworks2.columbia.edu/login/canvas",
            session_name="courseworks",
        )

        # Columbia secret targeted at phishing or third-party site -> SecurityOriginError
        with self.assertRaises(SecurityOriginError):
            self.session_manager.validate_origin_for_secret(
                secret_name="COLUMBIA_PASSWORD",
                target_url="https://malicious-phishing-site.com/login",
                session_name="courseworks",
            )

        # Secret never leaks in safe representation
        step = BrowserStep(action="fill", selector="#pw", value="secret:COLUMBIA_PASSWORD")
        self.assertNotIn("COLUMBIA_PASSWORD", step.to_safe_repr())
        self.assertIn("REDACTED", step.to_safe_repr())

    # =========================================================================
    # 3. Named Sessions & Staleness Detection
    # =========================================================================
    def test_session_staleness_and_age(self):
        session_file = self.session_manager.get_session_path("courseworks")
        session_file.write_text('{"cookies": [], "origins": []}')

        # Fresh session (0 days old)
        exists, age_days, is_stale = self.session_manager.get_session_info("courseworks")
        self.assertTrue(exists)
        self.assertEqual(age_days, 0)
        self.assertFalse(is_stale)

        # Simulate aged session (>21 days)
        twenty_five_days_ago = time.time() - (25 * 86400)
        os.utime(str(session_file), (twenty_five_days_ago, twenty_five_days_ago))

        exists, age_days, is_stale = self.session_manager.get_session_info("courseworks")
        self.assertTrue(exists)
        self.assertGreaterEqual(age_days, 25)
        self.assertTrue(is_stale)

    # =========================================================================
    # 4. Critical Login Heuristics (Anti-Poisoning Rule)
    # =========================================================================
    def test_login_heuristic_anti_poisoning(self):
        # 1. Definitively logged in
        page_content_logged_in = "Welcome, Abhishek! Dashboard | Account Settings | Sign Out"
        status = self.session_manager.check_login_status(page_content_logged_in)
        self.assertTrue(status)
        self.assertTrue(self.session_manager.should_save_session(status, session_exists_already=True))

        # 2. Definitively logged out / login prompt
        page_content_logged_out = "Sign in to your Columbia Account. Enter password. Forgot password?"
        status = self.session_manager.check_login_status(page_content_logged_out)
        self.assertFalse(status)
        # MUST NOT save! Overwriting with logged out state poisons session
        self.assertFalse(self.session_manager.should_save_session(status, session_exists_already=True))

        # 3. Ambiguous page (e.g. error 404 or generic text)
        page_content_ambiguous = "System maintenance in progress. Please check back later."
        status = self.session_manager.check_login_status(page_content_ambiguous)
        self.assertIsNone(status)
        # If session already exists, ambiguous run must NOT overwrite it!
        self.assertFalse(self.session_manager.should_save_session(status, session_exists_already=True))
        # If brand new session with no prior state, saving is allowed
        self.assertTrue(self.session_manager.should_save_session(status, session_exists_already=False))

    # =========================================================================
    # 5. End-to-End Execution with Local Chromium
    # =========================================================================
    def test_e2e_local_browser_run(self):
        # Create a simple local HTML file to test real browser automation
        test_html = self.sessions_dir / "test_page.html"
        test_html.write_text("""
        <!DOCTYPE html>
        <html>
        <head><title>Argus Swarm Test</title></head>
        <body>
            <h1 id="welcome">Welcome to Argus Browser</h1>
            <input type="text" id="username" placeholder="Enter username" />
            <div id="output"></div>
            <button id="submit-btn" onclick="document.getElementById('output').innerText = 'Clicked: ' + document.getElementById('username').value;">Click Me</button>
            <div id="auth-status">Dashboard | Profile | Sign Out</div>
        </body>
        </html>
        """)

        file_url = f"file://{test_html.resolve()}"

        steps = [
            f"goto {file_url}",
            "wait 200",
            "fill #username test_user",
            "click #submit-btn",
            "wait 200",
            "text #output",
            f"screenshot {self.sessions_dir / 'test_shot.png'}",
        ]

        result = self.tool.execute_run(
            steps=steps,
            session_name="test_portal",
            headed=False,
            timeout_ms=10000,
        )

        self.assertTrue(result.success)
        self.assertEqual(result.steps_executed, len(steps))
        self.assertEqual(result.extracted_texts.get("#output"), "Clicked: test_user")
        self.assertTrue(Path(result.screenshot_path).exists())
        self.assertTrue(result.session_saved)
        self.assertTrue(result.is_logged_in)
        self.assertTrue(self.session_manager.session_exists("test_portal"))

    # =========================================================================
    # 6. Human-in-the-Loop 2FA Code Provider
    # =========================================================================
    def test_await_code_human_in_the_loop(self):
        test_html = self.sessions_dir / "2fa_page.html"
        test_html.write_text("""
        <!DOCTYPE html>
        <html>
        <body>
            <h2>Two-Factor Authentication</h2>
            <input type="text" id="otp-input" />
            <div id="verified"></div>
            <button id="verify-btn" onclick="document.getElementById('verified').innerText = 'VERIFIED:' + document.getElementById('otp-input').value;">Verify</button>
        </body>
        </html>
        """)

        file_url = f"file://{test_html.resolve()}"

        # Mock human supplying 2FA code
        def mock_human_code_provider(prompt: str, vnc_url: str) -> str:
            self.assertIn("Duo 2FA", prompt)
            return "482910"

        steps = [
            f"goto {file_url}",
            BrowserStep(action="await_code", selector="#otp-input", prompt="Enter Duo 2FA Push Code"),
            "click #verify-btn",
            "wait 100",
            "text #verified",
        ]

        result = self.tool.execute_run(
            steps=steps,
            code_provider=mock_human_code_provider,
            headed=False,
            timeout_ms=10000,
        )

        self.assertTrue(result.success)
        self.assertEqual(result.extracted_texts.get("#verified"), "VERIFIED:482910")


if __name__ == "__main__":
    unittest.main()
