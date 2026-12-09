import json
import os
import logging
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from config import config

logger = logging.getLogger(__name__)


class PendingActionsStore:
    """Thread-safe JSON store for interactive Slack Block Kit button payloads
    (Gmail draft approvals, email snooze/archive, proposed study timeblocks)."""

    def __init__(self, path: Optional[Path] = None):
        self.path = path or (config.DATA_DIR / "pending_actions.json")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    MAX_ENTRIES = 250

    def _load(self) -> Dict[str, Any]:
        if not self.path.exists():
            return {}
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except Exception as e:
            # Never silently treat a corrupt file as empty: the next save would wipe every
            # pending button. Set the bad file aside so it can be inspected/recovered.
            bad = self.path.with_suffix(f".corrupt-{datetime.now().strftime('%Y%m%d%H%M%S')}.json")
            try:
                os.replace(self.path, bad)
            except Exception:
                pass
            logger.error(f"pending_actions.json unreadable ({e}); moved to {bad.name} and starting fresh.")
            return {}

    def _save(self, data: Dict[str, Any]) -> None:
        # Bound the file, but evict resolved actions first so live buttons keep working.
        if len(data) > self.MAX_ENTRIES:
            by_age = sorted(data.items(), key=lambda kv: kv[1].get("created_at", ""))
            resolved = [k for k, v in by_age if v.get("status") != "pending"]
            pending = [k for k, v in by_age if v.get("status") == "pending"]
            for k in (resolved + pending)[: len(data) - self.MAX_ENTRIES]:
                data.pop(k, None)
        tmp = self.path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        os.replace(tmp, self.path)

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

    def claim(self, action_key: str, to_status: str, from_statuses=("pending",)) -> Tuple[Optional[Dict[str, Any]], str]:
        """Atomically move an action from one of `from_statuses` to `to_status`.

        Returns (record, previous_status) on success, or (None, current_status) when the
        action is missing ('missing') or already resolved, so a button acts at most once.
        """
        with self._lock:
            data = self._load()
            rec = data.get(action_key)
            if not rec:
                return None, "missing"
            current = rec.get("status", "pending")
            if current not in from_statuses:
                return None, current
            rec["status"] = to_status
            rec["updated_at"] = datetime.now(timezone.utc).isoformat()
            self._save(data)
            return rec, current

    def mark_status(self, action_key: str, status: str) -> None:
        with self._lock:
            data = self._load()
            if action_key in data:
                data[action_key]["status"] = status
                data[action_key]["updated_at"] = datetime.now(timezone.utc).isoformat()
                self._save(data)


pending_actions = PendingActionsStore()
