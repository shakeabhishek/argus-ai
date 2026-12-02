import json
import logging
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional

from config import config

logger = logging.getLogger(__name__)


class PendingActionsStore:
    """Thread-safe JSON store for interactive Slack Block Kit button payloads
    (Gmail draft approvals, email snooze/archive, proposed study timeblocks)."""

    def __init__(self, path: Optional[Path] = None):
        self.path = path or (config.DATA_DIR / "pending_actions.json")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def _load(self) -> Dict[str, Any]:
        if not self.path.exists():
            return {}
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except Exception:
            return {}

    def _save(self, data: Dict[str, Any]) -> None:
        # Keep the 250 most recent actions so file never grows unbounded
        if len(data) > 250:
            items = sorted(data.items(), key=lambda kv: kv[1].get("created_at", ""))[-250:]
            data = dict(items)
        self.path.write_text(json.dumps(data, indent=2), encoding="utf-8")

    def put(self, kind: str, payload: Dict[str, Any]) -> str:
        action_key = f"{kind}_{uuid.uuid4().hex[:10]}"
        with self._lock:
            data = self._load()
            data[action_key] = {
                "id": action_key,
                "kind": kind,
                "status": "pending",
                "created_at": datetime.now(timezone.utc).isoformat(),
                "payload": payload,
            }
            self._save(data)
        return action_key

    def get(self, action_key: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            return self._load().get(action_key)

    def mark_status(self, action_key: str, status: str) -> None:
        with self._lock:
            data = self._load()
            if action_key in data:
                data[action_key]["status"] = status
                data[action_key]["updated_at"] = datetime.now(timezone.utc).isoformat()
                self._save(data)


pending_actions = PendingActionsStore()
