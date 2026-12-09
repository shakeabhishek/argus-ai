import hashlib
import json
import logging
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional
from config import config
from src.memory.channel_registry import ChannelRegistry
from src.memory.vector_store import ArgusVectorStore

logger = logging.getLogger(__name__)


class SlackWorkspaceMemory:
    """Maintains cross-channel situational awareness across all Slack workspace activities.
    
    Capabilities:
    1. Real-time indexing of all channel chatter (both top-level and thread messages) into Qdrant (`domain='slack_workspace'`).
    2. In-memory & JSON-persisted rolling activity ring-buffer for fast lexical & temporal recency queries.
    3. Auto-backfills historical conversations across all public and private channels on boot and on demand.
    4. Provides cross-channel context injection so Argus specialist agents know what was discussed in other channels.
    5. Answers workspace situational queries like 'what happened in #ai-radar today?' or 'what is going on across Slack?'.
    """

    DEFAULT_STORE_PATH = config.DATA_DIR / "slack_workspace_activity.json"
    MAX_MESSAGES_PER_CHANNEL = 60
    MAX_GLOBAL_MESSAGES = 400

    def __init__(
        self,
        store_path: Optional[Path] = None,
        vector_store: Optional[ArgusVectorStore] = None,
        channel_registry: Optional[ChannelRegistry] = None,
    ):
        self.store_path = store_path or self.DEFAULT_STORE_PATH
        self.vector_store = vector_store or ArgusVectorStore()
        self.channel_registry = channel_registry or ChannelRegistry()
        self.channels_activity: Dict[str, List[Dict[str, Any]]] = {}
        self.user_names_cache: Dict[str, str] = {}
        self._load_store()

    def _load_store(self):
        """Loads rolling message logs from disk."""
        if self.store_path.exists():
            try:
                with open(self.store_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    self.channels_activity = data.get("channels", {})
                    self.user_names_cache = data.get("users", {})
                total_msgs = sum(len(msgs) for msgs in self.channels_activity.values())
                logger.info(f"Loaded Slack workspace activity: {len(self.channels_activity)} channels, {total_msgs} messages.")
            except Exception as e:
                logger.warning(f"Could not load Slack workspace activity: {e}")
                self.channels_activity = {}
                self.user_names_cache = {}

    def _save_store(self):
        """Persists rolling message logs to disk."""
        try:
            self.store_path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.store_path, "w", encoding="utf-8") as f:
                json.dump({
                    "channels": self.channels_activity,
                    "users": self.user_names_cache,
                    "updated_at": datetime.now(timezone.utc).isoformat(),
                }, f, indent=2)
        except Exception as e:
            logger.debug(f"Could not persist Slack workspace activity: {e}")

    def record_message(
        self,
        channel_id: str,
        channel_name: str,
        user_id: str,
        user_name: str,
        text: str,
        ts: str,
        thread_ts: Optional[str] = None,
        is_bot: bool = False,
        client: Optional[Any] = None,
    ) -> bool:
        """Records a single Slack message into the rolling log and Qdrant semantic index."""
        if not text or not text.strip():
            return False

        clean_text = text.strip()
        clean_channel = channel_name.strip("#").lower() if channel_name else "general"

        # Register channel mapping if unknown
        if channel_id and clean_channel != "general":
            self.channel_registry.register_channel_id(channel_id, clean_channel)

        # Never pollute conversation memory with operational log channel dumps
        logs_ch = (getattr(config, "SLACK_CHANNEL_LOGS", "argus-logs") or "argus-logs").lstrip("#").lower()
        if clean_channel in {logs_ch, "argus-logs", "system-logs", "bot-logs"}:
            return False

        # Cache user name
        if user_id and user_name:
            self.user_names_cache[user_id] = user_name

        if clean_channel not in self.channels_activity:
            self.channels_activity[clean_channel] = []

        channel_msgs = self.channels_activity[clean_channel]

        # Check for deduplication by timestamp
        if any(m.get("ts") == ts for m in channel_msgs):
            return False

        try:
            dt = datetime.fromtimestamp(float(ts), tz=timezone.utc)
            human_time = dt.strftime("%Y-%m-%d %H:%M:%S UTC")
        except Exception:
            human_time = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

        msg_entry = {
            "channel_id": channel_id,
            "channel_name": clean_channel,
            "user_id": user_id,
            "user_name": user_name or self.user_names_cache.get(user_id) or user_id,
            "text": clean_text,
            "ts": ts,
            "thread_ts": thread_ts,
            "is_thread": bool(thread_ts and thread_ts != ts),
            "is_bot": is_bot,
            "time_human": human_time,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }

        channel_msgs.append(msg_entry)
        if len(channel_msgs) > self.MAX_MESSAGES_PER_CHANNEL:
            self.channels_activity[clean_channel] = channel_msgs[-self.MAX_MESSAGES_PER_CHANNEL:]

        self._save_store()

        # Index into Qdrant for universal semantic retrieval
        doc_id = f"slack_{clean_channel}_{ts.replace('.', '_')}"
        title = f"Slack #{clean_channel}: {msg_entry['user_name']}"
        indexed_text = f"[#{clean_channel}] {msg_entry['user_name']}: {clean_text}"

        try:
            self.vector_store.index_document(
                doc_id=doc_id,
                title=title,
                text=indexed_text,
                domain="slack_workspace",
                metadata={
                    "channel": clean_channel,
                    "channel_id": channel_id,
                    "user_id": user_id,
                    "user_name": msg_entry["user_name"],
                    "ts": ts,
                    "thread_ts": thread_ts or "",
                    "is_bot": is_bot,
                    "time_human": human_time,
                },
            )
        except Exception as e:
            logger.debug(f"Could not index Slack message to Qdrant: {e}")

        return True

    def resolve_user_name(self, client: Any, user_id: str) -> str:
        """Resolves Slack user ID to real name with caching."""
        if not user_id:
            return "Unknown"
        if user_id in self.user_names_cache:
            return self.user_names_cache[user_id]
        if not client:
            return user_id

        try:
            info = client.users_info(user=user_id)
            if info.get("ok"):
                u = info.get("user", {})
                name = u.get("real_name") or u.get("profile", {}).get("display_name") or u.get("name") or user_id
                self.user_names_cache[user_id] = name
                return name
        except Exception:
            pass

        return user_id

    def backfill_from_slack(self, client: Any, limit_per_channel: int = 25) -> Dict[str, Any]:
        """Scans all Slack channels accessible to the bot and ingests recent messages."""
        if not client:
            return {"status": "error", "message": "No Slack client provided"}

        logger.info("🔍 Initiating workspace-wide Slack channel historical backfill...")
        channels_scanned = 0
        messages_ingested = 0

        try:
            convs = client.conversations_list(types="public_channel,private_channel")
            if not convs.get("ok"):
                logger.warning(f"Failed to list conversations: {convs.get('error')}")
                return {"status": "error", "error": convs.get("error")}

            channel_list = convs.get("channels", [])
            for ch in channel_list:
                cid = ch.get("id")
                cname = ch.get("name", "general")
                if not cid:
                    continue

                self.channel_registry.register_channel_id(cid, cname)
                channels_scanned += 1

                try:
                    hist = client.conversations_history(channel=cid, limit=limit_per_channel)
                    if not hist.get("ok"):
                        continue

                    msgs = hist.get("messages", [])
                    # Reverse so oldest ingested first
                    for m in reversed(msgs):
                        subtype = m.get("subtype")
                        if subtype in ["channel_join", "channel_leave", "message_deleted"]:
                            continue

                        txt = m.get("text", "").strip()
                        if not txt:
                            continue

                        u_id = m.get("user") or m.get("bot_id") or "unknown_user"
                        u_name = self.resolve_user_name(client, u_id)
                        ts = m.get("ts", "")
                        thread_ts = m.get("thread_ts")
                        is_bot = bool(m.get("bot_id"))

                        if self.record_message(
                            channel_id=cid,
                            channel_name=cname,
                            user_id=u_id,
                            user_name=u_name,
                            text=txt,
                            ts=ts,
                            thread_ts=thread_ts,
                            is_bot=is_bot,
                            client=client,
                        ):
                            messages_ingested += 1

                except Exception as c_err:
                    logger.debug(f"Could not read history for channel #{cname} ({cid}): {c_err}")

        except Exception as e:
            logger.error(f"Error during workspace backfill: {e}")
            return {"status": "error", "error": str(e)}

        self._save_store()
        logger.info(f"✅ Slack workspace backfill complete: {channels_scanned} channels scanned, {messages_ingested} new messages indexed.")
        return {
            "status": "success",
            "channels_scanned": channels_scanned,
            "messages_ingested": messages_ingested,
        }

    def search_workspace(
        self,
        query: str,
        limit: int = 5,
        target_channel: Optional[str] = None,
        exclude_channel: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Hybrid search across Slack workspace activity using Qdrant vector search and lexical fallback."""
        candidates = []

        # 1. Semantic Search via Qdrant
        try:
            qdrant_results = self.vector_store.search(
                query=query,
                domain="slack_workspace",
                limit=limit * 2,
            )
            for r in qdrant_results:
                payload = r.get("payload", {})
                ch = payload.get("channel", "")
                if target_channel and ch != target_channel.strip("#").lower():
                    continue
                if exclude_channel and ch == exclude_channel.strip("#").lower():
                    continue

                candidates.append({
                    "channel": ch,
                    "channel_id": payload.get("channel_id", ""),
                    "user_name": payload.get("user_name", "User"),
                    "text": payload.get("text", ""),
                    "time_human": payload.get("time_human", ""),
                    "ts": payload.get("ts", ""),
                    "score": float(r.get("score", 0.0)),
                    "source": "qdrant_semantic",
                })
        except Exception as e:
            logger.debug(f"Semantic search error in slack_workspace: {e}")

        # 2. Lexical & Recency check from in-memory activity ring-buffer
        q_tokens = set(re.findall(r"\b[a-zA-Z0-9_\-]{3,}\b", query.lower()))
        for ch, msgs in self.channels_activity.items():
            if target_channel and ch != target_channel.strip("#").lower():
                continue
            if exclude_channel and ch == exclude_channel.strip("#").lower():
                continue

            for m in reversed(msgs[-30:]):
                txt_lower = m.get("text", "").lower()
                matches = sum(1 for tok in q_tokens if tok in txt_lower)
                if matches > 0:
                    overlap_score = matches / max(len(q_tokens), 1)
                    if not any(c.get("ts") == m.get("ts") for c in candidates):
                        candidates.append({
                            "channel": ch,
                            "channel_id": m.get("channel_id", ""),
                            "user_name": m.get("user_name", "User"),
                            "text": m.get("text", ""),
                            "time_human": m.get("time_human", ""),
                            "ts": m.get("ts", ""),
                            "score": round(overlap_score * 0.75, 3),
                            "source": "lexical_buffer",
                        })

        candidates.sort(key=lambda x: x.get("score", 0.0), reverse=True)
        return candidates[:limit]

    def get_cross_channel_context(
        self,
        query: str,
        current_channel: Optional[str] = None,
        limit: int = 4,
    ) -> str:
        """Constructs a cross-channel context snippet for prompt injection."""
        clean_cur = (current_channel or "").strip("#").lower()
        matches = self.search_workspace(
            query=query,
            limit=limit,
            exclude_channel=clean_cur if clean_cur and clean_cur != "general" else None,
        )

        if not matches:
            return ""

        lines = ["[CROSS-CHANNEL SLACK CONVERSATIONS & RECENT ACTIVITY]"]
        for m in matches:
            clean_txt = re.sub(r"<@[A-Za-z0-9_]+>", "", m["text"]).strip()
            snippet = clean_txt.replace("\n", " ")[:180]
            lines.append(f"• #{m['channel']} ({m['user_name']}, {m['time_human']}): \"{snippet}\"")

        return "\n".join(lines)

    def get_cross_channel_sources(
        self,
        query: str,
        current_channel: Optional[str] = None,
        limit: int = 4,
    ) -> List[Dict[str, Any]]:
        """Relevant Slack messages from other channels, as citable sources (see src/utils/citations.py)."""
        from src.utils.citations import slack_permalink

        clean_cur = (current_channel or "").strip("#").lower()
        matches = self.search_workspace(
            query=query,
            limit=limit,
            exclude_channel=clean_cur if clean_cur and clean_cur != "general" else None,
        )
        # Only clearly related messages become sources: with real embeddings every message has
        # some similarity, and ambient noise in the prompt invites off-topic citations.
        matches = [
            m for m in matches
            if m.get("score", 0.0) >= (0.62 if m.get("source") == "qdrant_semantic" else 0.375)
        ]
        sources = []
        for m in matches:
            clean_txt = re.sub(r"<@[A-Za-z0-9_]+>", "", m.get("text", "")).strip()
            if not clean_txt:
                continue
            channel_id = m.get("channel_id") or self.channel_registry.resolve_channel_id(m.get("channel", "")) or ""
            sources.append({
                "label": f"#{m.get('channel', 'slack')} · {m.get('user_name', 'User')} · {m.get('time_human', '')}".rstrip(" ·"),
                "text": clean_txt[:600],
                "url": slack_permalink(channel_id, m.get("ts", "")),
                "kind": "slack",
            })
        return sources

    def get_channel_digest(self, channel_name_or_id: str, limit: int = 15) -> Dict[str, Any]:
        """Provides a chronological digest of recent discussions in a specific channel."""
        clean_name = self.channel_registry.resolve_channel_name(channel_name_or_id, default=channel_name_or_id).strip("#").lower()
        msgs = self.channels_activity.get(clean_name, [])

        if not msgs:
            return {
                "channel": clean_name,
                "count": 0,
                "summary": f"No recent messages recorded for #{clean_name}.",
                "messages": [],
            }

        recent = msgs[-limit:]
        lines = [f"📍 *Recent Activity in #{clean_name}* (Last {len(recent)} messages):\n"]
        for m in recent:
            author = m.get("user_name", "User")
            clean_t = re.sub(r"<@[A-Za-z0-9_]+>", "", m.get("text", "")).strip()
            time_str = m.get("time_human", "").split(" ")[1] if " " in m.get("time_human", "") else ""
            lines.append(f"• *{author}* ({time_str}): {clean_t[:140]}")

        return {
            "channel": clean_name,
            "count": len(recent),
            "summary": "\n".join(lines),
            "messages": recent,
        }

    def get_workspace_overview(self) -> str:
        """Produces a high-level briefing of chatter across all channels in the Slack workspace."""
        if not self.channels_activity:
            return "No cross-channel Slack activity recorded yet."

        lines = ["🌐 *Slack Workspace Cross-Channel Activity Overview:*\n"]
        for ch, msgs in sorted(self.channels_activity.items()):
            if not msgs:
                continue
            last_msg = msgs[-1]
            last_author = last_msg.get("user_name", "User")
            last_text = re.sub(r"<@[A-Za-z0-9_]+>", "", last_msg.get("text", "")).strip().replace("\n", " ")[:100]
            lines.append(f"• *#{ch}* ({len(msgs)} recent msgs) — Latest by *{last_author}*: _{last_text}_")

        return "\n".join(lines)

    def get_most_recent_thread_ts(self, channel_id: str, user_id: str) -> Optional[str]:
        """Finds the most recent thread the user participated in within this channel."""
        if channel_id not in self.store["channels"]:
            # Try finding by name instead if channel_id was resolved
            for cname, msgs in self.store["channels"].items():
                if msgs and msgs[0].get("channel_id") == channel_id:
                    channel_id = cname
                    break
        
        msgs = self.store["channels"].get(channel_id, [])
        # Sort by timestamp descending
        sorted_msgs = sorted(msgs, key=lambda x: float(x.get("ts", 0)), reverse=True)
        for m in sorted_msgs:
            # We want a thread_ts that the user participated in, and that is actually a thread
            if m.get("user_id") == user_id and m.get("is_thread") and m.get("thread_ts"):
                return m.get("thread_ts")
        return None
