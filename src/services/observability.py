import base64
import json
import logging
import os
import threading
import time
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from config import config

logger = logging.getLogger(__name__)


class ArgusTelemetry:
    """Lightweight Langfuse + local JSONL observability & user-feedback store.

    - Always records structured generation traces to `data/traces.jsonl` and
      Slack 👍/👎 scores to `data/feedback.jsonl` so Mission Control displays
      live latency, fallback rates, and retrieval quality with zero setup.
    - When LANGFUSE_PUBLIC_KEY & LANGFUSE_SECRET_KEY are set in `.env`,
      also ships traces and scores asynchronously to the local Langfuse stack
      via its HTTP Ingestion API (no extra SDK dependency required).
    """

    _instance: Optional["ArgusTelemetry"] = None
    _lock = threading.Lock()

    def __new__(cls):
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = super().__new__(cls)
                    cls._instance._initialized = False
        return cls._instance

    def __init__(self):
        if self._initialized:
            return
        self.traces_path: Path = config.DATA_DIR / "traces.jsonl"
        self.feedback_path: Path = config.DATA_DIR / "feedback.jsonl"
        self.traces_path.parent.mkdir(parents=True, exist_ok=True)
        self.langfuse_host: str = (os.getenv("LANGFUSE_HOST") or "http://host.docker.internal:3100").rstrip("/")
        self.langfuse_pk: str = os.getenv("LANGFUSE_PUBLIC_KEY", "")
        self.langfuse_sk: str = os.getenv("LANGFUSE_SECRET_KEY", "")
        self._write_lock = threading.Lock()
        self._initialized = True

    @property
    def langfuse_enabled(self) -> bool:
        return bool(self.langfuse_pk and self.langfuse_sk and self.langfuse_host)

    def _post_langfuse_async(self, path: str, payload: Dict[str, Any]) -> None:
        if not self.langfuse_enabled:
            return

        def _worker():
            try:
                auth_raw = f"{self.langfuse_pk}:{self.langfuse_sk}".encode("utf-8")
                auth_b64 = base64.b64encode(auth_raw).decode("utf-8")
                req = urllib.request.Request(
                    f"{self.langfuse_host}{path}",
                    data=json.dumps(payload).encode("utf-8"),
                    headers={
                        "Content-Type": "application/json",
                        "Authorization": f"Basic {auth_b64}",
                    },
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=4):
                    pass
            except Exception as e:
                logger.debug(f"[Telemetry] Langfuse post skipped ({path}): {e}")

        threading.Thread(target=_worker, daemon=True).start()

    def record_generation(
        self,
        agent: str,
        model: str,
        latency_ms: float,
        prompt_preview: str,
        response_preview: str,
        status: str = "ok",
        fallback_used: bool = False,
        channel: str = "",
        user_name: str = "",
        citations_count: int = 0,
        error: str = "",
        trace_id: Optional[str] = None,
    ) -> str:
        """Records an LLM generation trace locally and ships to Langfuse if configured."""
        tid = trace_id or str(uuid.uuid4())
        now_iso = datetime.now(timezone.utc).isoformat()
        entry = {
            "trace_id": tid,
            "timestamp": now_iso,
            "agent": agent,
            "model": model,
            "latency_ms": round(latency_ms, 1),
            "status": status,
            "fallback_used": fallback_used,
            "channel": channel,
            "user_name": user_name,
            "citations_count": citations_count,
            "prompt_preview": (prompt_preview or "")[:240],
            "response_preview": (response_preview or "")[:240],
            "error": (error or "")[:200],
        }
        try:
            with self._write_lock:
                with self.traces_path.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(entry) + "\n")
        except Exception as e:
            logger.debug(f"[Telemetry] Failed to write trace: {e}")

        if self.langfuse_enabled:
            gen_id = str(uuid.uuid4())
            batch = {
                "batch": [
                    {
                        "id": str(uuid.uuid4()),
                        "type": "trace-create",
                        "timestamp": now_iso,
                        "body": {
                            "id": tid,
                            "name": f"{agent}:{channel or 'direct'}",
                            "userId": user_name or "owner",
                            "input": entry["prompt_preview"],
                            "output": entry["response_preview"],
                            "metadata": {
                                "agent": agent,
                                "channel": channel,
                                "fallback_used": fallback_used,
                                "citations_count": citations_count,
                            },
                        },
                    },
                    {
                        "id": str(uuid.uuid4()),
                        "type": "generation-create",
                        "timestamp": now_iso,
                        "body": {
                            "id": gen_id,
                            "traceId": tid,
                            "name": f"{agent}.generate_response",
                            "model": model,
                            "input": entry["prompt_preview"],
                            "output": entry["response_preview"],
                            "level": "DEFAULT" if status == "ok" else "ERROR",
                            "statusMessage": error or "ok",
                            "metadata": {"latency_ms": entry["latency_ms"], "fallback_used": fallback_used},
                        },
                    },
                ]
            }
            self._post_langfuse_async("/api/public/ingestion", batch)

        return tid

    def record_feedback(
        self,
        trace_id: str,
        score: float,
        user_id: str = "",
        channel: str = "",
        comment: str = "",
    ) -> Dict[str, Any]:
        """Logs a Slack 👍 (1.0) / 👎 (0.0) score locally and to Langfuse."""
        now_iso = datetime.now(timezone.utc).isoformat()
        entry = {
            "trace_id": trace_id,
            "score": float(score),
            "label": "positive" if score >= 0.5 else "negative",
            "user_id": user_id,
            "channel": channel,
            "comment": comment,
            "timestamp": now_iso,
        }
        try:
            with self._write_lock:
                with self.feedback_path.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(entry) + "\n")
        except Exception as e:
            logger.debug(f"[Telemetry] Failed to write feedback: {e}")

        if self.langfuse_enabled:
            self._post_langfuse_async(
                "/api/public/scores",
                {
                    "id": str(uuid.uuid4()),
                    "traceId": trace_id,
                    "name": "slack_user_feedback",
                    "value": float(score),
                    "comment": comment or f"Slack feedback ({entry['label']}) in {channel}",
                },
            )
        return entry

    def _read_jsonl(self, path: Path, limit: int = 100) -> List[Dict[str, Any]]:
        if not path.exists():
            return []
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
            items = []
            for line in lines[-limit:]:
                line = line.strip()
                if not line:
                    continue
                try:
                    items.append(json.loads(line))
                except Exception:
                    continue
            return list(reversed(items))
        except Exception:
            return []

    def get_summary(self, limit: int = 50) -> Dict[str, Any]:
        """Returns aggregate telemetry metrics and recent traces for Mission Control & Slack."""
        traces = self._read_jsonl(self.traces_path, limit=limit)
        feedbacks = self._read_jsonl(self.feedback_path, limit=limit)
        total = len(traces)
        ok_count = sum(1 for t in traces if t.get("status") == "ok")
        fallback_count = sum(1 for t in traces if t.get("fallback_used"))
        avg_latency = round(sum(float(t.get("latency_ms", 0)) for t in traces) / total, 1) if total else 0.0

        models_breakdown: Dict[str, int] = {}
        for t in traces:
            m = t.get("model", "unknown")
            models_breakdown[m] = models_breakdown.get(m, 0) + 1

        pos_fb = sum(1 for f in feedbacks if float(f.get("score", 0)) >= 0.5)
        neg_fb = sum(1 for f in feedbacks if float(f.get("score", 0)) < 0.5)
        fb_total = pos_fb + neg_fb
        satisfaction_pct = round((pos_fb / fb_total) * 100, 1) if fb_total else None

        return {
            "total_traces": total,
            "success_rate_pct": round((ok_count / total) * 100, 1) if total else 100.0,
            "fallback_rate_pct": round((fallback_count / total) * 100, 1) if total else 0.0,
            "avg_latency_ms": avg_latency,
            "models_breakdown": models_breakdown,
            "feedback": {
                "positive": pos_fb,
                "negative": neg_fb,
                "satisfaction_pct": satisfaction_pct,
                "recent": feedbacks[:10],
            },
            "langfuse_connected": self.langfuse_enabled,
            "langfuse_host": self.langfuse_host,
            "recent_traces": traces[:20],
        }


telemetry = ArgusTelemetry()
