import json
import logging
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List

from config import config

logger = logging.getLogger(__name__)


class HackerNewsScanner:
    """Fetches recent high-signal AI stories from Hacker News via the free Algolia API."""

    API = "https://hn.algolia.com/api/v1/search"
    QUERIES = ["LLM", "AI model", "OpenAI", "Anthropic", "Gemini", "inference", "GPU", "open weights"]

    def fetch_ai_stories(self, hours: int = 72, min_points: int = 80, limit: int = 15) -> List[Dict[str, Any]]:
        since = int(time.time()) - hours * 3600
        seen, stories = set(), []
        for q in self.QUERIES:
            params = urllib.parse.urlencode({
                "query": q,
                "tags": "story",
                "numericFilters": f"created_at_i>{since},points>{min_points}",
                "hitsPerPage": 10,
            })
            try:
                with urllib.request.urlopen(f"{self.API}?{params}", timeout=8) as resp:
                    hits = json.loads(resp.read().decode("utf-8")).get("hits", [])
            except Exception as e:
                logger.warning(f"HN query '{q}' failed: {e}")
                continue
            for h in hits:
                oid = h.get("objectID")
                if not oid or oid in seen:
                    continue
                seen.add(oid)
                stories.append({
                    "source": "Hacker News",
                    "title": h.get("title", ""),
                    "url": h.get("url") or f"https://news.ycombinator.com/item?id={oid}",
                    "discussion": f"https://news.ycombinator.com/item?id={oid}",
                    "points": h.get("points", 0),
                })
        stories.sort(key=lambda s: s["points"], reverse=True)
        return stories[:limit]


class RadarSeenStore:
    """Persists URLs/keys already delivered so the radar never repeats an item."""

    TTL_DAYS = 21

    def __init__(self, path: Path = None):
        self.path = path or (config.DATA_DIR / "ai_radar_seen.json")
        self._seen: Dict[str, float] = {}
        if self.path.exists():
            try:
                self._seen = json.loads(self.path.read_text(encoding="utf-8"))
            except Exception:
                self._seen = {}
        cutoff = time.time() - self.TTL_DAYS * 86400
        self._seen = {k: v for k, v in self._seen.items() if v > cutoff}

    def is_seen(self, key: str) -> bool:
        return key in self._seen

    def mark(self, keys: List[str]):
        now = time.time()
        for k in keys:
            self._seen[k] = now
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self._seen), encoding="utf-8")
        except Exception as e:
            logger.warning(f"Failed to persist radar seen-store: {e}")
