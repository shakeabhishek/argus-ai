import json
import logging
import os
from pathlib import Path
from typing import Any, Dict, Optional
from config import config

logger = logging.getLogger(__name__)


class ChannelRegistry:
    """Manages channel IDs, names, roles, and auto-discovered Slack channel topologies."""

    DEFAULT_MAP_PATH = config.DATA_DIR / "channel_map.json"

    DEFAULT_CHANNELS = {
        "ai-radar": {
            "name": config.SLACK_CHANNEL_AI_RADAR,
            "agent": "AIRadarAgent",
            "title": "AI Knowledge Radar",
            "description": "Scouts cutting-edge arXiv systems papers (cs.DC, cs.AI), open-source GitHub releases (vLLM, SGLang, Triton), and runtime breakthroughs.",
            "keywords": ["paper", "arxiv", "radar", "weights", "vllm", "sglang", "triton", "kernel", "cuda", "repo"],
        },
        "career-outreach": {
            "name": config.SLACK_CHANNEL_CAREER,
            "agent": "CareerOutreachAgent",
            "title": "Career Outreach & Recruiting Pipeline",
            "description": "Discovers engineering leaders via Apollo.io, crafts concise high-signal cold outreach drafts, and maintains your Excel job application tracker.",
            "keywords": ["job", "career", "outreach", "apollo", "lead", "recruiter", "tracker", "cold email", "hiring"],
        },
        "academic-copilot": {
            "name": config.SLACK_CHANNEL_ACADEMIC,
            "agent": "AcademicAgent",
            "title": "Columbia University Academic Co-Pilot",
            "description": "Grounds homework and coursework in Columbia CourseWorks (Canvas) lecture slides, explains complex systems concepts, and alerts you to upcoming deadlines.",
            "keywords": ["homework", "exam", "course", "coursework", "courseworks", "canvas", "slide", "syllabus", "deadline", "assignment"],
        },
        "calendar-inbox": {
            "name": config.SLACK_CHANNEL_CALENDAR,
            "agent": "CommsCalendarAgent",
            "title": "Executive Calendar & Inbox Triage",
            "description": "Tracks your Google Calendar agenda, flags dangerous turnaround gaps under 15 minutes, and filters high-priority recruiter/academic emails from newsletters.",
            "keywords": ["calendar", "meeting", "agenda", "schedule", "email", "inbox", "gmail", "turnaround"],
        },
        "linkedin-content": {
            "name": config.SLACK_CHANNEL_LINKEDIN,
            "agent": "LinkedInContentAgent",
            "title": "Technical Systems Content Strategist",
            "description": "Turns your daily research, Triton kernel optimizations, and engineering projects into high-signal LinkedIn thought leadership posts.",
            "keywords": ["linkedin", "post", "post idea", "content", "thought leadership"],
        },
    }

    def __init__(self, map_path: Optional[Path] = None):
        self.map_path = map_path or self.DEFAULT_MAP_PATH
        self.id_to_name: Dict[str, str] = {}
        self._load_mappings()

    def _load_mappings(self):
        """Loads learned channel ID mappings from disk."""
        if self.map_path.exists():
            try:
                with open(self.map_path, "r", encoding="utf-8") as f:
                    self.id_to_name = json.load(f)
                logger.info(f"Loaded {len(self.id_to_name)} channel mappings from {self.map_path.name}")
                return
            except Exception as e:
                logger.warning(f"Failed to read channel map: {e}")

        # Seed environment variable mappings if present
        env_mappings = {
            os.getenv("SLACK_CHANNEL_ID_AI_RADAR", ""): config.SLACK_CHANNEL_AI_RADAR,
            os.getenv("SLACK_CHANNEL_ID_CAREER", ""): config.SLACK_CHANNEL_CAREER,
            os.getenv("SLACK_CHANNEL_ID_ACADEMIC", ""): config.SLACK_CHANNEL_ACADEMIC,
            os.getenv("SLACK_CHANNEL_ID_CALENDAR", ""): config.SLACK_CHANNEL_CALENDAR,
            os.getenv("SLACK_CHANNEL_ID_LINKEDIN", ""): config.SLACK_CHANNEL_LINKEDIN,
        }
        for cid, cname in env_mappings.items():
            if cid:
                self.id_to_name[cid] = cname.strip("#").lower()
        self._save_mappings()

    def _save_mappings(self):
        try:
            self.map_path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.map_path, "w", encoding="utf-8") as f:
                json.dump(self.id_to_name, f, indent=2)
        except Exception as e:
            logger.error(f"Failed to save channel mappings: {e}")

    def register_channel_id(self, channel_id: str, channel_name: str) -> None:
        """Associates a Slack channel ID with a logical swarm channel name."""
        if not channel_id or not channel_name:
            return
        clean_name = channel_name.strip("#").lower()
        if self.id_to_name.get(channel_id) != clean_name:
            self.id_to_name[channel_id] = clean_name
            self._save_mappings()
            logger.info(f"📍 [ChannelRegistry] Mapped channel ID '{channel_id}' -> '#{clean_name}'")

    def resolve_channel_name(self, channel_id: str, default: str = "general") -> str:
        """Returns the canonical channel name for a given channel ID."""
        return self.id_to_name.get(channel_id, default)

    def resolve_channel_id(self, channel_name: str) -> Optional[str]:
        """Resolves a channel name (e.g. 'ai-radar' or '#ai-radar') or alias to its Slack channel ID."""
        if not channel_name:
            return None
        clean = channel_name.strip("#").lower()
        # 1. Direct lookup in id_to_name (checking both mapped name and if channel_name is already an ID)
        for cid, name in self.id_to_name.items():
            if name == clean or cid == channel_name:
                return cid
        # 2. Check DEFAULT_CHANNELS mappings
        for key, info in self.DEFAULT_CHANNELS.items():
            if key == clean or info["name"].strip("#").lower() == clean:
                for cid, name in self.id_to_name.items():
                    if name == key or name == info["name"].strip("#").lower():
                        return cid
        return None

    def get_channel_info(self, channel_name: str) -> Optional[Dict[str, Any]]:
        clean_name = channel_name.strip("#").lower()
        for key, info in self.DEFAULT_CHANNELS.items():
            if clean_name == key or clean_name == info["name"].strip("#").lower():
                return info
        return None

    def auto_detect_channel_from_query(self, query: str) -> Optional[str]:
        """Infers likely channel domain based on semantic keywords in a user statement."""
        q_lower = query.lower()
        for key, info in self.DEFAULT_CHANNELS.items():
            if any(k in q_lower for k in info["keywords"]):
                return key
        return None

    def describe_all_channels_for_slack(self, current_channel_id: str = "") -> str:
        current_name = self.resolve_channel_name(current_channel_id, default="")
        lines = [
            "📍 *Argus Swarm Channel Directory & Operating Model:*\n",
            "Each channel in your workspace is staffed by a specialized AI agent:\n",
        ]
        for key, info in self.DEFAULT_CHANNELS.items():
            marker = " *(YOU ARE HERE)*" if current_name == key else ""
            lines.append(f"• *#{info['name']}*{marker} – *{info['title']}*")
            lines.append(f"  _{info['description']}_\n")

        lines.append("💡 *Tip:* You can ask any specialist agent questions directly in its channel, or talk to me in DMs!")
        return "\n".join(lines)
