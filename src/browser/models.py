from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


class SecurityOriginError(Exception):
    """Raised when an attempt is made to type a secret into an unauthorized domain/origin."""
    pass


class BrowserTimeoutError(Exception):
    """Raised when a browser operation or human-in-the-loop await times out."""
    pass


@dataclass
class BrowserStep:
    """Represents a discrete browser step adhering to the fixed vocabulary:
    goto <url>
    click <selector>
    fill <selector> <value>
    press <key>
    wait <ms_or_selector>
    text <selector>
    screenshot [path]
    await_code <prompt>
    """
    action: str
    selector: Optional[str] = None
    value: Optional[str] = None
    url: Optional[str] = None
    key: Optional[str] = None
    wait_val: Optional[str] = None
    path: Optional[str] = None
    prompt: Optional[str] = None

    def to_safe_repr(self) -> str:
        """Returns a string representation with secrets redacted."""
        if self.action == "goto":
            return f"goto {self.url}"
        elif self.action == "click":
            return f"click {self.selector}"
        elif self.action == "fill":
            val_display = "[REDACTED_SECRET]" if (self.value and self.value.startswith("secret:")) else self.value
            return f"fill {self.selector} {val_display}"
        elif self.action == "press":
            return f"press {self.key}"
        elif self.action == "wait":
            return f"wait {self.wait_val}"
        elif self.action == "text":
            return f"text {self.selector}"
        elif self.action == "screenshot":
            return f"screenshot {self.path or 'default'}"
        elif self.action == "await_code":
            return f"await_code {self.prompt}"
        return f"{self.action} {self.selector or ''}"


@dataclass
class BrowserRunResult:
    """Outcome of a complete browser run."""
    success: bool
    steps_executed: int = 0
    step_logs: List[str] = field(default_factory=list)
    extracted_texts: Dict[str, str] = field(default_factory=dict)
    last_url: str = ""
    screenshot_path: Optional[str] = None
    session_name: Optional[str] = None
    session_saved: bool = False
    is_logged_in: Optional[bool] = None
    session_age_days: Optional[int] = None
    is_stale: bool = False
    vnc_url: Optional[str] = None
    error: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "success": self.success,
            "steps_executed": self.steps_executed,
            "step_logs": self.step_logs,
            "extracted_texts": self.extracted_texts,
            "last_url": self.last_url,
            "screenshot_path": self.screenshot_path,
            "session_name": self.session_name,
            "session_saved": self.session_saved,
            "is_logged_in": self.is_logged_in,
            "session_age_days": self.session_age_days,
            "is_stale": self.is_stale,
            "vnc_url": self.vnc_url,
            "error": self.error,
        }
