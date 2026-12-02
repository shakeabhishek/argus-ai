import logging
import os
import socket
import time
import urllib.request
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from config import config

logger = logging.getLogger(__name__)


class HealthWatchdog:
    """Unified health & credential watchdog for all Argus integrations and backing services.

    Monitors:
    - Columbia CourseWorks API token validity (/api/v1/users/self)
    - Google Workspace OAuth (Calendar + Gmail refresh state)
    - Qdrant Vector Database (/collections)
    - PostgreSQL Database (TCP / query check)
    - Playwright Browser Sidecar (argus-browser)
    - Gemini API configuration & recent error telemetry
    """

    def __init__(self, orchestrator: Any = None):
        self.orchestrator = orchestrator
        self._last_alert_ts: float = 0.0

    def check_all(self) -> Dict[str, Any]:
        checks: List[Dict[str, Any]] = []
        checks.append(self._check_courseworks())
        checks.append(self._check_google_workspace())
        checks.append(self._check_qdrant())
        checks.append(self._check_postgres())
        checks.append(self._check_browser_sidecar())
        checks.append(self._check_gemini())

        degraded = [c for c in checks if c["status"] != "ok"]
        overall = "healthy" if not degraded else ("critical" if any(c["status"] == "error" for c in degraded) else "degraded")

        return {
            "overall": overall,
            "checked_at": datetime.now(timezone.utc).isoformat(),
            "healthy_count": len(checks) - len(degraded),
            "total_count": len(checks),
            "checks": checks,
        }

    def _check_courseworks(self) -> Dict[str, Any]:
        try:
            cw = self.orchestrator.academic_agent.courseworks if self.orchestrator else None
            if not cw:
                from src.services.courseworks_client import CourseWorksClient
                cw = CourseWorksClient()
            res = cw.verify_token()
            if res.get("valid"):
                return {"service": "CourseWorks API", "status": "ok", "detail": f"Valid ({res.get('user', 'authenticated')})"}
            return {"service": "CourseWorks API", "status": "error", "detail": res.get("error", "Token invalid/expired")}
        except Exception as e:
            return {"service": "CourseWorks API", "status": "error", "detail": str(e)[:120]}

    def _check_google_workspace(self) -> Dict[str, Any]:
        try:
            gw = self.orchestrator.comms_agent.workspace if self.orchestrator else None
            if not gw:
                from src.services.google_workspace import GoogleWorkspaceClient
                gw = GoogleWorkspaceClient()
            if not gw.is_authenticated:
                return {"service": "Google Workspace", "status": "error", "detail": "Not authenticated (missing/expired token.json)"}
            cal_id = gw.get_target_calendar_id("Argus")
            if cal_id:
                return {"service": "Google Workspace", "status": "ok", "detail": f"OAuth active (Calendar ready)"}
            return {"service": "Google Workspace", "status": "warn", "detail": "Authenticated, using primary calendar"}
        except Exception as e:
            return {"service": "Google Workspace", "status": "error", "detail": str(e)[:120]}

    def _check_qdrant(self) -> Dict[str, Any]:
        host = os.getenv("QDRANT_HOST", "qdrant")
        port = os.getenv("QDRANT_PORT", "6333")
        try:
            with urllib.request.urlopen(f"http://{host}:{port}/collections", timeout=3) as resp:
                if resp.status == 200:
                    return {"service": "Qdrant Vector DB", "status": "ok", "detail": f"Online ({host}:{port})"}
        except Exception as e:
            return {"service": "Qdrant Vector DB", "status": "error", "detail": f"Unreachable ({host}:{port}): {str(e)[:80]}"}
        return {"service": "Qdrant Vector DB", "status": "warn", "detail": "Non-200 status"}

    def _check_postgres(self) -> Dict[str, Any]:
        try:
            with socket.create_connection(("postgres", 5432), timeout=2):
                return {"service": "PostgreSQL", "status": "ok", "detail": "Online (postgres:5432)"}
        except Exception as e:
            return {"service": "PostgreSQL", "status": "warn", "detail": f"Unreachable: {str(e)[:80]}"}

    def _check_browser_sidecar(self) -> Dict[str, Any]:
        try:
            with socket.create_connection(("browser", 3000), timeout=2):
                return {"service": "Playwright Browser", "status": "ok", "detail": "Online (browser:3000 / noVNC :6080)"}
        except Exception as e:
            return {"service": "Playwright Browser", "status": "warn", "detail": f"Offline: {str(e)[:80]}"}

    def _check_gemini(self) -> Dict[str, Any]:
        if not config.GEMINI_API_KEY:
            return {"service": "Gemini LLM", "status": "error", "detail": "GEMINI_API_KEY missing"}
        try:
            from src.services.observability import telemetry
            summary = telemetry.get_summary(limit=10)
            avg_ms = summary.get("avg_latency_ms", 0)
            succ = summary.get("success_rate_pct", 100.0)
            status = "ok" if succ >= 80 else "warn"
            return {
                "service": "Gemini LLM",
                "status": status,
                "detail": f"Model: {config.GEMINI_MODEL} | Recent success: {succ}% ({avg_ms}ms avg)",
            }
        except Exception:
            return {"service": "Gemini LLM", "status": "ok", "detail": f"Configured ({config.GEMINI_MODEL})"}

    def build_slack_payload(self, report: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Builds a minimalist native-table Slack payload for System Health."""
        from src.gateway.ui_cards import SlackCardBuilder
        rep = report or self.check_all()
        t_sum = None
        try:
            from src.services.observability import telemetry
            t_sum = telemetry.get_summary(limit=25)
        except Exception:
            pass
        return SlackCardBuilder.build_health_watchdog_payload(rep, telemetry_summary=t_sum)

    def format_slack_report(self, report: Optional[Dict[str, Any]] = None) -> str:
        rep = report or self.check_all()
        overall_badge = "HEALTHY" if rep["overall"] == "healthy" else (
            "CRITICAL" if rep["overall"] == "critical" else "DEGRADED"
        )
        lines = [
            f"*System Health* · `{overall_badge}` ({rep['healthy_count']}/{rep['total_count']} online)",
        ]
        for c in rep["checks"]:
            st = "OK" if c["status"] == "ok" else ("WARN" if c["status"] == "warn" else "ERROR")
            lines.append(f"• `{st}`  *{c['service']}* — {c['detail']}")

        try:
            from src.services.observability import telemetry
            t_sum = telemetry.get_summary(limit=25)
            fb = t_sum.get("feedback", {})
            sat = f"{fb['satisfaction_pct']}%" if fb.get("satisfaction_pct") is not None else "n/a"
            lines.append(
                f"\nTelemetry ({t_sum['total_traces']} calls) · Avg `{t_sum['avg_latency_ms']}ms` · "
                f"Failover `{t_sum['fallback_rate_pct']}%` · Satisfaction `{sat}`"
            )
        except Exception:
            pass

        return "\n".join(lines)

    def alert_if_degraded(self, slack_client: Any = None, channel_id: Optional[str] = None) -> Dict[str, Any]:
        """Runs check_all and notifies #argus-logs (rate-limited to 6h) if any critical service is down."""
        report = self.check_all()
        errors = [c for c in report["checks"] if c["status"] == "error"]
        if not errors:
            return report

        now_ts = time.time()
        if now_ts - self._last_alert_ts < 6 * 3600:
            return report

        try:
            from src.gateway.slack_logger import slack_log_router
            failing = ", ".join(c["service"] for c in errors)
            detail_lines = "\n".join(f"• *{c['service']}*: {c['detail']}" for c in errors)
            sent = slack_log_router.post_log(
                category="Health Watchdog",
                summary=f"Degraded service(s): {failing}",
                level="error",
                details=detail_lines,
                metrics={"healthy": f"{report['healthy_count']}/{report['total_count']}"},
                client=slack_client,
                fallback_channel=channel_id,
            )
            if sent:
                self._last_alert_ts = now_ts
        except Exception as e:
            logger.warning(f"[HealthWatchdog] Failed to post Slack alert: {e}")

        return report
