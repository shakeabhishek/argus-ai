import logging
import os
import time
from datetime import datetime
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo

from config import config

logger = logging.getLogger(__name__)


class SlackLogRouter:
    """Routes operational/system logs (calendar sync, CourseWorks scrapes, watchdog checks,
    Slack backfill, cron heartbeats) to a dedicated #argus-logs channel so primary channels
    remain completely uncluttered.

    Auto-discovers #argus-logs via ChannelRegistry or live Slack conversations_list (cached
    for 120s when unresolved), so creating #argus-logs and inviting @Argus takes effect
    immediately without restarting the container.
    """

    LEVEL_COLORS = {
        "info": "#64748B",     # Slate
        "success": "#10B981",  # Emerald
        "warn": "#F59E0B",     # Amber
        "error": "#EF4444",    # Crimson
        "critical": "#DC2626", # Deep Red
    }

    LEVEL_LABELS = {
        "info": "INFO",
        "success": "OK",
        "warn": "WARN",
        "error": "ERROR",
        "critical": "CRITICAL",
    }

    def __init__(self):
        self._cached_channel_id: Optional[str] = None
        self._last_lookup_ts: float = 0.0
        self._client: Optional[Any] = None

    def set_client(self, client: Any):
        """Registers the active Slack WebClient for log routing."""
        if client is not None:
            self._client = client

    def _get_client(self, client: Optional[Any] = None) -> Optional[Any]:
        if client is not None:
            return client
        if self._client is not None:
            return self._client
        if config.SLACK_BOT_TOKEN:
            try:
                from slack_sdk import WebClient
                self._client = WebClient(token=config.SLACK_BOT_TOKEN)
                return self._client
            except Exception:
                return None
        return None

    def resolve_logs_channel(
        self,
        client: Optional[Any] = None,
        channel_registry: Optional[Any] = None,
        force_refresh: bool = False,
    ) -> Optional[str]:
        """Resolves the Slack channel ID for #argus-logs (or SLACK_CHANNEL_LOGS)."""
        # Explicit env override by channel ID
        env_cid = os.getenv("SLACK_CHANNEL_ID_LOGS", "").strip()
        if env_cid:
            return env_cid

        target_names = {
            (getattr(config, "SLACK_CHANNEL_LOGS", "argus-logs") or "argus-logs").lstrip("#").lower(),
            "argus-logs",
            "system-logs",
            "bot-logs",
            "logs",
        }

        if self._cached_channel_id and not force_refresh:
            return self._cached_channel_id

        # Check ChannelRegistry first
        if channel_registry:
            for name in target_names:
                cid = channel_registry.resolve_channel_id(name)
                if cid and cid.startswith(("C", "G")):
                    self._cached_channel_id = cid
                    return cid

        # Throttle live API lookups if unresolved (every 120s)
        now = time.time()
        if not force_refresh and (now - self._last_lookup_ts) < 120.0:
            return None

        self._last_lookup_ts = now
        cli = self._get_client(client)
        if not cli:
            return None

        try:
            resp = cli.conversations_list(types="public_channel,private_channel", limit=200)
            for ch in resp.get("channels", []):
                cname = (ch.get("name") or "").lower()
                if cname in target_names and not ch.get("is_archived"):
                    if ch.get("is_member"):
                        cid = ch.get("id")
                        self._cached_channel_id = cid
                        if channel_registry and cid:
                            channel_registry.register_channel_id(cid, cname)
                        logger.info(f"[SlackLogRouter] Connected to #{cname} ({cid}) for operational logs.")
                        return cid
                    else:
                        logger.debug(f"[SlackLogRouter] Found #{cname} ({ch.get('id')}) but Argus is not a member yet.")
        except Exception as e:
            logger.debug(f"[SlackLogRouter] Channel discovery lookup failed: {e}")

        return None

    def post_log(
        self,
        category: str,
        summary: str,
        level: str = "info",
        details: Optional[str] = None,
        metrics: Optional[Dict[str, Any]] = None,
        client: Optional[Any] = None,
        channel_registry: Optional[Any] = None,
        fallback_channel: Optional[str] = None,
    ) -> bool:
        """Posts a lean, minimalist operational log card to #argus-logs.

        Only falls back to `fallback_channel` if explicitly passed AND level is critical/error.
        """
        cli = self._get_client(client)
        if not cli:
            return False

        target_cid = self.resolve_logs_channel(client=cli, channel_registry=channel_registry)
        if not target_cid:
            if fallback_channel and level in ("error", "critical"):
                target_cid = fallback_channel
            else:
                logger.debug(f"[SlackLogRouter] #argus-logs not yet available; kept local log: [{category}] {summary}")
                return False

        color = self.LEVEL_COLORS.get(level, self.LEVEL_COLORS["info"])
        lvl_tag = self.LEVEL_LABELS.get(level, "INFO")

        try:
            tz = ZoneInfo(getattr(config, "USER_TIMEZONE", "America/New_York"))
            ts_label = datetime.now(tz).strftime("%I:%M %p · %b %d").lstrip("0")
        except Exception:
            ts_label = datetime.utcnow().strftime("%H:%M UTC")

        blocks: List[Dict[str, Any]] = [
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": f"*{category}*  `{lvl_tag}`\n{summary}",
                },
            }
        ]

        if details:
            blocks.append({
                "type": "section",
                "text": {"type": "mrkdwn", "text": details[:1800]},
            })

        context_parts = [ts_label]
        if metrics:
            for k, v in list(metrics.items())[:5]:
                context_parts.append(f"{k}: `{v}`")

        blocks.append({
            "type": "context",
            "elements": [{"type": "mrkdwn", "text": "  ·  ".join(context_parts)}],
        })

        try:
            cli.chat_postMessage(
                channel=target_cid,
                text="",
                attachments=[{"color": color, "fallback": f"[{category}] {summary}", "blocks": blocks}],
            )
            return True
        except Exception as e:
            err_str = str(e)
            if "not_in_channel" in err_str or "channel_not_found" in err_str:
                self._cached_channel_id = None
            logger.warning(f"[SlackLogRouter] Failed posting log to {target_cid}: {e}")
            return False


slack_log_router = SlackLogRouter()
