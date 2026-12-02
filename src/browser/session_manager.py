import json
import logging
import os
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple
from urllib.parse import urlparse

from config import config
from src.browser.models import SecurityOriginError

logger = logging.getLogger(__name__)


class SessionManager:
    """Manages portable browser sessions (Playwright storage_state) and security allowlists.
    
    Adheres to Ivy-One Architecture principles:
    - Sessions are small JSON files (cookies + localStorage), not heavy profile directories.
    - Saved under secure, gitignored storage.
    - Reports session age on every run; flags stale sessions (>21 days).
    - Critical Rule: Only saves session if the run ended logged in, preventing poisoned logins.
    - Security Rule: Origin allowlists strictly enforce where secrets may be typed.
    """

    STALE_THRESHOLD_DAYS = 21

    # Declared origin allowlists for named sessions and known secret domains
    DEFAULT_ORIGIN_ALLOWLIST: Dict[str, List[str]] = {
        "courseworks": [
            "courseworks2.columbia.edu",
            "cas.columbia.edu",
            "columbia.edu",
            "canvas.instructure.com",
        ],
        "columbia": [
            "courseworks2.columbia.edu",
            "cas.columbia.edu",
            "columbia.edu",
        ],
        "apollo": [
            "app.apollo.io",
            "apollo.io",
        ],
        "linkedin": [
            "linkedin.com",
            "www.linkedin.com",
        ],
        "github": [
            "github.com",
        ],
        "google": [
            "accounts.google.com",
            "mail.google.com",
            "calendar.google.com",
        ],
    }

    # Heuristic keywords for login status detection
    LOGGED_IN_INDICATORS = [
        "sign out",
        "log out",
        "logout",
        "my account",
        "account settings",
        "dashboard",
        "profile",
        "signed in as",
        "logged in as",
    ]

    LOGGED_OUT_INDICATORS = [
        "sign in",
        "log in",
        "login",
        "enter password",
        "forgot password",
        "authentication failed",
        "invalid email or password",
        "username or email",
    ]

    def __init__(
        self,
        sessions_dir: Optional[Path] = None,
        custom_allowlists: Optional[Dict[str, List[str]]] = None,
    ):
        self.sessions_dir = sessions_dir or config.BROWSER_SESSIONS_DIR
        self.sessions_dir.mkdir(parents=True, exist_ok=True)
        self.allowlists = dict(self.DEFAULT_ORIGIN_ALLOWLIST)
        if custom_allowlists:
            self.allowlists.update(custom_allowlists)

    def get_session_path(self, session_name: str) -> Path:
        clean_name = "".join(c for c in session_name if c.isalnum() or c in ("-", "_")).lower()
        return self.sessions_dir / f"{clean_name}.json"

    def session_exists(self, session_name: str) -> bool:
        return self.get_session_path(session_name).exists()

    def get_session_info(self, session_name: str) -> Tuple[bool, Optional[int], bool]:
        """Returns (exists, age_in_days, is_stale)."""
        path = self.get_session_path(session_name)
        if not path.exists():
            return False, None, False

        mtime = path.stat().st_mtime
        age_seconds = time.time() - mtime
        age_days = int(age_seconds // 86400)
        is_stale = age_days >= self.STALE_THRESHOLD_DAYS
        if is_stale:
            logger.warning(
                f"[SessionManager] Browser session '{session_name}' is {age_days} days old "
                f"(exceeds {self.STALE_THRESHOLD_DAYS}d threshold - marked as STALE)."
            )
        return True, age_days, is_stale

    def check_login_status(self, page_text: str) -> Optional[bool]:
        """Heuristic check on page content:
        - Returns True if definitively logged in.
        - Returns False if definitively logged out / login prompt.
        - Returns None if ambiguous (neither or both found).
        """
        text_lower = page_text.lower()
        has_logged_in_cue = any(cue in text_lower for cue in self.LOGGED_IN_INDICATORS)
        has_logged_out_cue = any(cue in text_lower for cue in self.LOGGED_OUT_INDICATORS)

        if has_logged_in_cue and not has_logged_out_cue:
            return True
        elif has_logged_out_cue and not has_logged_in_cue:
            return False
        elif has_logged_in_cue and has_logged_out_cue:
            # If both, give slight precedence to logout button/link if present as standalone action
            if any(cue in text_lower for cue in ["sign out", "log out", "logout"]):
                return True
            return None
        return None

    def should_save_session(self, is_logged_in: Optional[bool], session_exists_already: bool) -> bool:
        """Applies the Critical Safety Rule:
        - Only save if run ended logged in.
        - If run ended logged out, NEVER save (avoid poisoning good session).
        - If ambiguous, do NOT overwrite an existing session.
        """
        if is_logged_in is True:
            return True
        if is_logged_in is False:
            logger.warning(
                "[SessionManager] Run ended in LOGGED-OUT state. Refusing to save state "
                "to prevent poisoning active session credentials."
            )
            return False
        # Ambiguous: only save if there was no prior session
        if session_exists_already:
            logger.info(
                "[SessionManager] Run ended in AMBIGUOUS login state. Preserving existing session."
            )
            return False
        return True

    def validate_origin_for_secret(
        self,
        secret_name: str,
        target_url: str,
        session_name: Optional[str] = None,
    ) -> None:
        """Ensures secrets are only typed into declared allowed origins.
        
        Raises SecurityOriginError if target_url doesn't match allowlist.
        """
        parsed = urlparse(target_url)
        target_host = (parsed.hostname or "").lower()

        allowed_hosts: Set[str] = set()

        # Check by session name
        if session_name and session_name.lower() in self.allowlists:
            allowed_hosts.update(self.allowlists[session_name.lower()])

        # Check by secret name prefix (e.g. COLUMBIA_PASSWORD -> columbia)
        sec_clean = secret_name.lower().split("_")[0]
        if sec_clean in self.allowlists:
            allowed_hosts.update(self.allowlists[sec_clean])

        # If no explicit allowlist configured, fallback to localhost/safe dev origins
        if not allowed_hosts:
            logger.warning(
                f"[SessionManager] No explicit allowlist defined for secret '{secret_name}' or session '{session_name}'. "
                "Rejecting secret injection for defense-in-depth."
            )
            raise SecurityOriginError(
                f"Security Violation: No declared origin allowlist for secret '{secret_name}'. "
                f"Refusing to fill into '{target_host}'."
            )

        # Match against allowed domain suffixes (e.g. columbia.edu matches courseworks2.columbia.edu)
        matched = any(
            target_host == allowed or target_host.endswith("." + allowed)
            for allowed in allowed_hosts
        )

        if not matched:
            raise SecurityOriginError(
                f"🚨 Security Alert: Attempted to inject secret '{secret_name}' into unauthorized domain '{target_host}'! "
                f"Allowed domains: {sorted(list(allowed_hosts))}."
            )

    def resolve_secret_value(self, secret_name: str) -> Optional[str]:
        """Resolves secret value from environment or config without exposing it in logs."""
        val = os.getenv(secret_name)
        if not val and hasattr(config, secret_name):
            val = str(getattr(config, secret_name))
        return val
