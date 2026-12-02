import logging
import os
import re
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Union

try:
    from playwright.sync_api import sync_playwright, Browser, BrowserContext, Page, Error as PlaywrightError
except ImportError:
    sync_playwright, Browser, BrowserContext, Page, PlaywrightError = None, None, None, None, Exception

from config import config
from src.browser.models import BrowserRunResult, BrowserStep, BrowserTimeoutError, SecurityOriginError
from src.browser.session_manager import SessionManager

logger = logging.getLogger(__name__)


class BrowserTool:
    """Agent Browser Automation Tool adhering to Ivy-One Architecture Principles:
    
    1. Shared sidecar service / local fallback: One tool call = one complete run.
    2. Fixed, constrained step vocabulary (goto, click, fill, press, wait, text, screenshot, await_code).
    3. Named sessions instead of machine-welded profile directories.
    4. Credential resolution strictly inside tool with declared origin allowlists.
    5. Headless by default, headed / virtual display (noVNC) for live peeping and 2FA.
    6. Human-in-the-loop escape hatch for OTP/2FA or visual challenges.
    """

    def __init__(
        self,
        session_manager: Optional[SessionManager] = None,
        default_timeout_ms: int = 30000,
        vnc_url: Optional[str] = None,
    ):
        self.session_manager = session_manager or SessionManager()
        self.default_timeout_ms = default_timeout_ms or config.BROWSER_DEFAULT_TIMEOUT_MS
        self.vnc_url = vnc_url or config.BROWSER_VNC_URL

    def parse_step(self, step_input: Union[str, Dict[str, Any], BrowserStep]) -> BrowserStep:
        """Parses a step from a command string, dict, or BrowserStep."""
        if isinstance(step_input, BrowserStep):
            return step_input
        if isinstance(step_input, dict):
            return BrowserStep(
                action=step_input.get("action", "").lower().strip(),
                selector=step_input.get("selector"),
                value=step_input.get("value"),
                url=step_input.get("url"),
                key=step_input.get("key"),
                wait_val=step_input.get("wait_val"),
                path=step_input.get("path"),
                prompt=step_input.get("prompt"),
            )

        # Parse command string: e.g. "goto https://example.com"
        raw = step_input.strip()
        parts = raw.split(maxsplit=1)
        if not parts:
            raise ValueError("Empty browser step provided.")
        action = parts[0].lower()
        arg = parts[1] if len(parts) > 1 else ""

        if action == "goto":
            return BrowserStep(action="goto", url=arg.strip())
        elif action == "click":
            return BrowserStep(action="click", selector=arg.strip())
        elif action == "fill":
            # format: fill <selector> <value>
            fill_parts = arg.split(maxsplit=1)
            if len(fill_parts) < 2:
                raise ValueError(f"Invalid fill command: '{raw}'. Expected: fill <selector> <value>")
            return BrowserStep(action="fill", selector=fill_parts[0].strip(), value=fill_parts[1].strip())
        elif action == "press":
            return BrowserStep(action="press", key=arg.strip())
        elif action == "wait":
            return BrowserStep(action="wait", wait_val=arg.strip())
        elif action == "text":
            return BrowserStep(action="text", selector=arg.strip())
        elif action == "screenshot":
            return BrowserStep(action="screenshot", path=arg.strip() if arg else None)
        elif action == "await_code":
            return BrowserStep(action="await_code", prompt=arg.strip())
        else:
            raise ValueError(f"Unknown browser step action: '{action}'. Allowed: goto, click, fill, press, wait, text, screenshot, await_code")

    def _connect_or_launch_browser(self, p, headed: bool) -> Browser:
        """Connects to remote container sidecar or falls back to local Chromium."""
        # 1. Check WebSocket endpoint (Playwright Server)
        if config.BROWSER_WS_ENDPOINT:
            try:
                logger.info(f"[BrowserTool] Connecting to browser sidecar at {config.BROWSER_WS_ENDPOINT}...")
                return p.chromium.connect(config.BROWSER_WS_ENDPOINT)
            except Exception as e:
                logger.warning(f"[BrowserTool] Could not connect to BROWSER_WS_ENDPOINT: {e}. Trying fallback.")

        # 2. Check CDP endpoint
        if config.BROWSER_CDP_ENDPOINT:
            try:
                logger.info(f"[BrowserTool] Connecting to CDP browser at {config.BROWSER_CDP_ENDPOINT}...")
                return p.chromium.connect_over_cdp(config.BROWSER_CDP_ENDPOINT)
            except Exception as e:
                logger.warning(f"[BrowserTool] Could not connect to BROWSER_CDP_ENDPOINT: {e}. Trying local fallback.")

        # 3. Fallback: Launch local Chromium
        logger.info(f"[BrowserTool] Launching local Chromium (headed={headed})...")
        return p.chromium.launch(
            headless=not headed,
            args=[
                "--no-sandbox",
                "--disable-setuid-sandbox",
                "--disable-dev-shm-usage",
            ],
        )

    def execute_run(
        self,
        steps: List[Union[str, Dict[str, Any], BrowserStep]],
        session_name: Optional[str] = None,
        headed: bool = False,
        timeout_ms: Optional[int] = None,
        code_provider: Optional[Callable[[str, str], str]] = None,
    ) -> BrowserRunResult:
        """Executes a complete, atomic browser run.
        
        Guarantees:
        - Fresh browser context created and destroyed.
        - Zero leaked browser processes on crash or error.
        - Session loaded before steps, evaluated, and saved safely after steps.
        - Secrets resolved inside tool and never leaked.
        """
        timeout = timeout_ms or self.default_timeout_ms
        step_logs: List[str] = []
        extracted_texts: Dict[str, str] = {}
        parsed_steps = [self.parse_step(s) for s in steps]

        session_path = self.session_manager.get_session_path(session_name) if session_name else None
        session_exists, session_age, is_stale = (
            self.session_manager.get_session_info(session_name)
            if session_name
            else (False, None, False)
        )

        last_url = ""
        screenshot_path = None
        is_logged_in = None
        session_saved = False

        with sync_playwright() as p:
            browser = None
            context = None
            page = None
            try:
                browser = self._connect_or_launch_browser(p, headed=headed)

                # Initialize context with portable session if present
                context_args: Dict[str, Any] = {
                    "viewport": {"width": 1280, "height": 800},
                    "user_agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/123.0.0.0 Safari/537.36",
                }
                if session_exists and session_path:
                    logger.info(f"[BrowserTool] Loading session '{session_name}' (age: {session_age}d, stale={is_stale})")
                    context_args["storage_state"] = str(session_path)

                context = browser.new_context(**context_args)
                context.set_default_timeout(timeout)
                page = context.new_page()

                for idx, step in enumerate(parsed_steps, start=1):
                    safe_desc = step.to_safe_repr()
                    step_logs.append(f"Step {idx}: {safe_desc}")
                    logger.info(f"[BrowserTool] Executing Step {idx}/{len(parsed_steps)}: {safe_desc}")

                    if step.action == "goto":
                        if not step.url:
                            raise ValueError("goto step missing url")
                        page.goto(step.url, timeout=timeout, wait_until="domcontentloaded")
                        last_url = page.url

                    elif step.action == "click":
                        if not step.selector:
                            raise ValueError("click step missing selector")
                        page.click(step.selector, timeout=timeout)

                    elif step.action == "fill":
                        if not step.selector:
                            raise ValueError("fill step missing selector")
                        raw_val = step.value or ""

                        # Resolve secrets securely
                        if raw_val.startswith("secret:"):
                            secret_name = raw_val[len("secret:"):].strip()
                            # 1. Enforce origin allowlist check before injecting secret
                            self.session_manager.validate_origin_for_secret(
                                secret_name=secret_name,
                                target_url=page.url,
                                session_name=session_name,
                            )
                            # 2. Resolve secret value
                            resolved = self.session_manager.resolve_secret_value(secret_name)
                            if not resolved:
                                raise ValueError(f"Secret '{secret_name}' could not be resolved from environment or configuration.")
                            page.fill(step.selector, resolved, timeout=timeout)
                        else:
                            page.fill(step.selector, raw_val, timeout=timeout)

                    elif step.action == "press":
                        if not step.key:
                            raise ValueError("press step missing key")
                        page.keyboard.press(step.key)

                    elif step.action == "wait":
                        w_val = step.wait_val or "1000"
                        if w_val.isdigit():
                            page.wait_for_timeout(float(w_val))
                        else:
                            page.wait_for_selector(w_val, timeout=timeout)

                    elif step.action == "text":
                        if not step.selector:
                            raise ValueError("text step missing selector")
                        elem = page.wait_for_selector(step.selector, timeout=timeout)
                        content = elem.inner_text() if elem else ""
                        extracted_texts[step.selector] = content

                    elif step.action == "screenshot":
                        target_path = step.path or f"data/browser_sessions/screenshot_{int(time.time())}.png"
                        Path(target_path).parent.mkdir(parents=True, exist_ok=True)
                        page.screenshot(path=target_path, full_page=False)
                        screenshot_path = target_path

                    elif step.action == "await_code":
                        prompt_text = step.prompt or "Enter verification code sent to your device"
                        logger.warning(
                            f"🔐 [BrowserTool :: Human-in-the-Loop] Awaiting 2FA code: '{prompt_text}' "
                            f"(Peep in at {self.vnc_url})"
                        )
                        if code_provider:
                            code = code_provider(prompt_text, self.vnc_url)
                            if not code:
                                raise BrowserTimeoutError(f"Human-in-the-loop timed out waiting for code: '{prompt_text}'")
                            # If step has a selector, fill it; otherwise type into focused field
                            if step.selector:
                                page.fill(step.selector, code.strip())
                            else:
                                page.keyboard.type(code.strip())
                        else:
                            raise BrowserTimeoutError("Encountered await_code step but no human-in-the-loop code_provider was configured.")

                    last_url = page.url

                # Post-run: Evaluate login heuristic
                try:
                    body_text = page.locator("body").inner_text(timeout=2000)
                except Exception:
                    body_text = ""

                is_logged_in = self.session_manager.check_login_status(body_text)

                # Save updated session if permitted by heuristic
                if session_name and session_path:
                    if self.session_manager.should_save_session(is_logged_in, session_exists):
                        context.storage_state(path=str(session_path))
                        session_saved = True
                        logger.info(f"✅ [BrowserTool] Saved updated session state for '{session_name}' to {session_path}")

                return BrowserRunResult(
                    success=True,
                    steps_executed=len(parsed_steps),
                    step_logs=step_logs,
                    extracted_texts=extracted_texts,
                    last_url=last_url,
                    screenshot_path=screenshot_path,
                    session_name=session_name,
                    session_saved=session_saved,
                    is_logged_in=is_logged_in,
                    session_age_days=session_age,
                    is_stale=is_stale,
                    vnc_url=self.vnc_url if headed else None,
                )

            except Exception as e:
                err_msg = str(e)
                logger.error(f"[BrowserTool] Run failed: {err_msg}", exc_info=True)
                step_logs.append(f"FAILED: {err_msg}")
                return BrowserRunResult(
                    success=False,
                    steps_executed=len(step_logs) - 1,
                    step_logs=step_logs,
                    extracted_texts=extracted_texts,
                    last_url=last_url,
                    screenshot_path=screenshot_path,
                    session_name=session_name,
                    session_saved=False,
                    is_logged_in=is_logged_in,
                    session_age_days=session_age,
                    is_stale=is_stale,
                    vnc_url=self.vnc_url if headed else None,
                    error=err_msg,
                )

            finally:
                # Guarantee context & browser closure to prevent orphaned processes
                if context:
                    try:
                        context.close()
                    except Exception:
                        pass
                if browser:
                    try:
                        browser.close()
                    except Exception:
                        pass
