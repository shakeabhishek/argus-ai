import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional
from config import config

logger = logging.getLogger(__name__)


class DailyLogManager:
    """Maintains daily operational activity logs and executive audit summaries for Argus."""

    DEFAULT_LOGS_DIR = config.DATA_DIR / "logs"

    def __init__(self, logs_dir: Optional[Path] = None):
        self.logs_dir = logs_dir or self.DEFAULT_LOGS_DIR
        self.logs_dir.mkdir(parents=True, exist_ok=True)

    def _get_log_file(self, date_str: Optional[str] = None) -> Path:
        target_date = date_str or datetime.now().strftime("%Y-%m-%d")
        return self.logs_dir / f"daily_{target_date}.jsonl"

    def log_event(
        self,
        event_type: str,
        user_id: str = "system",
        user_name: str = "System",
        channel: str = "general",
        agent: str = "Argus",
        summary: str = "",
        status: str = "SUCCESS",
        metadata: Optional[Dict[str, Any]] = None,
    ):
        """Appends a structured operational event to today's log file."""
        now = datetime.now()
        event = {
            "timestamp": now.isoformat(),
            "time": now.strftime("%H:%M:%S"),
            "date": now.strftime("%Y-%m-%d"),
            "event_type": event_type,
            "user_id": user_id,
            "user_name": user_name or user_id,
            "channel": channel,
            "agent": agent,
            "summary": summary[:250],
            "status": status,
            **(metadata or {}),
        }

        log_path = self._get_log_file()
        try:
            with open(log_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(event) + "\n")
        except Exception as e:
            logger.debug(f"Failed to append to daily log: {e}")

    def log_interaction(
        self,
        user_id: str,
        user_name: str,
        channel: str,
        agent: str,
        query: str,
        response_summary: str,
        status: str = "SUCCESS",
    ):
        """Logs a user query and agent response."""
        clean_query = query.replace("\n", " ")[:80]
        clean_summary = response_summary.replace("\n", " ")[:120]
        self.log_event(
            event_type="INTERACTION",
            user_id=user_id,
            user_name=user_name,
            channel=channel,
            agent=agent,
            summary=f"User: '{clean_query}' -> {clean_summary}",
            status=status,
        )

    def log_cron(self, job_name: str, status: str = "SUCCESS", details: str = ""):
        """Logs a background scheduler job run."""
        self.log_event(
            event_type="CRON_JOB",
            user_id="cron_runner",
            user_name="Scheduler",
            channel="background",
            agent="SwarmScheduler",
            summary=f"Scheduled Job: {job_name} ({details or 'executed cleanly'})",
            status=status,
        )

    def get_daily_events(self, date_str: Optional[str] = None) -> List[Dict[str, Any]]:
        """Reads all events for a given day."""
        log_path = self._get_log_file(date_str)
        if not log_path.exists():
            return []

        events = []
        try:
            with open(log_path, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line:
                        events.append(json.loads(line))
        except Exception as e:
            logger.warning(f"Error reading daily log from {log_path}: {e}")
        return events

    def get_daily_summary(self, date_str: Optional[str] = None) -> Dict[str, Any]:
        """Calculates executive stats and aggregates from today's log."""
        target_date = date_str or datetime.now().strftime("%Y-%m-%d")
        events = self.get_daily_events(target_date)

        total_events = len(events)
        interactions = [e for e in events if e.get("event_type") == "INTERACTION"]
        unique_users = set([e.get("user_name") for e in interactions if e.get("user_name")])

        agent_counts: Dict[str, int] = {}
        for e in interactions:
            ag = e.get("agent", "Argus")
            agent_counts[ag] = agent_counts.get(ag, 0) + 1

        cron_jobs = len([e for e in events if e.get("event_type") == "CRON_JOB"])

        return {
            "date": target_date,
            "total_events": total_events,
            "interactions_count": len(interactions),
            "unique_users": list(unique_users),
            "unique_users_count": len(unique_users),
            "agent_counts": agent_counts,
            "cron_jobs_count": cron_jobs,
            "recent_events": events[-8:],
        }

    def format_logs_for_slack(self, date_str: Optional[str] = None) -> str:
        """Renders a handsome, human-readable operational audit for Slack."""
        summary = self.get_daily_summary(date_str)
        target_date = summary["date"]
        total_q = summary["interactions_count"]
        users = summary["unique_users"]
        cron = summary["cron_jobs_count"]
        agent_counts = summary["agent_counts"]
        recent = summary["recent_events"]

        if not recent:
            return f"📋 *Argus Daily Activity Log ({target_date})*\n\nNo operational events recorded yet today."

        users_label = ", ".join([f"`{u}`" for u in users[:5]]) if users else "None yet"
        agents_label = " | ".join([f"*{ag}*: {cnt}" for ag, cnt in agent_counts.items()]) if agent_counts else "No agents called"

        lines = [
            f"📊 *Argus Daily Operational Audit — {target_date}*\n",
            f"• *Interactions Today:* {total_q} queries",
            f"• *Active Users:* {len(users)} ({users_label})",
            f"• *Background Cron Jobs:* {cron} runs",
            f"• *Specialist Activity:* {agents_label}\n",
            "*Recent Operational Stream:*",
        ]

        for ev in reversed(recent[-6:]):
            time_tag = ev.get("time", "")
            ag = ev.get("agent", "Argus")
            user = ev.get("user_name", "System")
            ch = ev.get("channel", "")
            ch_str = f" in `#{ch}`" if ch and ch not in ["general", "background", "im", "assistant"] else ""
            summary_txt = ev.get("summary", "")[:90]
            status_icon = "🟢" if ev.get("status") == "SUCCESS" else "⚠️"
            lines.append(f"• `{time_tag}` {status_icon} *{user}*{ch_str} ➔ *{ag}*: _{summary_txt}_")

        lines.append(f"\n💡 _Audit log stored locally at `data/logs/daily_{target_date}.jsonl`._")
        return "\n".join(lines)
