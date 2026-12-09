"""OpenAI as Argus's primary model, with a hard spending cap.

Every call is priced from the API's own token counts and added to data/openai_spend.json.
Once today's spend reaches OPENAI_DAILY_BUDGET_USD, or the running total reaches
OPENAI_TOTAL_BUDGET_USD, `available()` turns False and callers go straight to Gemini.
Errors also bench OpenAI for a while (Retry-After when given), so a failing key or an
outage costs one fast failure, not one per message.

Settings (all optional except the key):
  OPENAI_API_KEY            enables the provider
  OPENAI_MODEL              default gpt-4o-mini (small and cheap)
  OPENAI_PRICE_IN_PER_M     USD per 1M input tokens  (default 0.15, gpt-4o-mini)
  OPENAI_PRICE_OUT_PER_M    USD per 1M output tokens (default 0.60, gpt-4o-mini)
  OPENAI_DAILY_BUDGET_USD   default 0.30
  OPENAI_TOTAL_BUDGET_USD   default 9.00 (stop before a $10 balance runs out)
"""
import base64
import io
import json
import logging
import os
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from config import config

logger = logging.getLogger(__name__)

API_URL = "https://api.openai.com/v1/chat/completions"
_lock = threading.Lock()
_bench_until = 0.0
_bench_reason = ""


def _f(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, "") or default)
    except ValueError:
        return default


def model() -> str:
    return os.getenv("OPENAI_MODEL", "").strip() or "gpt-4o-mini"


# Tiers, each with its own prices so the spend cap stays accurate:
#   default - routing, rule checks, JSON parsing: fast and cheap
#   answer  - the answers people read: a reasoning model at low effort (reads dates and sources correctly)
#   solve   - full assignment solutions: the same model at medium effort
_TIERS = {
    "default": ("OPENAI_MODEL", "gpt-4o-mini", "OPENAI_PRICE_IN_PER_M", 0.15, "OPENAI_PRICE_OUT_PER_M", 0.60,
                "", ""),
    "answer": ("OPENAI_ANSWER_MODEL", "gpt-5-mini", "OPENAI_ANSWER_PRICE_IN_PER_M", 0.25, "OPENAI_ANSWER_PRICE_OUT_PER_M", 2.00,
               "OPENAI_ANSWER_REASONING", "low"),
    "solve": ("OPENAI_SOLVE_MODEL", "gpt-5-mini", "OPENAI_SOLVE_PRICE_IN_PER_M", 0.25, "OPENAI_SOLVE_PRICE_OUT_PER_M", 2.00,
              "OPENAI_SOLVE_REASONING", "medium"),
}
_REASONING_PREFIXES = ("gpt-5", "o3", "o4")


def _tier(name: str):
    """(model, price in, price out, reasoning effort) for a tier."""
    m_env, m_def, i_env, i_def, o_env, o_def, r_env, r_def = _TIERS.get(name, _TIERS["default"])
    effort = (os.getenv(r_env, "").strip() if r_env else "") or r_def or "low"
    return os.getenv(m_env, "").strip() or m_def, _f(i_env, i_def), _f(o_env, o_def), effort


def _key() -> str:
    return os.getenv("OPENAI_API_KEY", "").strip()


def _spend_path() -> Path:
    return Path(config.DATA_DIR) / "openai_spend.json"


def _load_spend() -> Dict[str, Any]:
    try:
        return json.loads(_spend_path().read_text())
    except Exception:
        return {"total_usd": 0.0, "days": {}}


def _save_spend(d: Dict[str, Any]) -> None:
    p = _spend_path()
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, indent=2))
    os.replace(tmp, p)


def _today() -> str:
    return datetime.now().strftime("%Y-%m-%d")


def spend_summary() -> Dict[str, Any]:
    d = _load_spend()
    return {
        "model": model(),
        "today_usd": round(d.get("days", {}).get(_today(), {}).get("usd", 0.0), 4),
        "total_usd": round(d.get("total_usd", 0.0), 4),
        "daily_budget_usd": _f("OPENAI_DAILY_BUDGET_USD", 0.30),
        "total_budget_usd": _f("OPENAI_TOTAL_BUDGET_USD", 9.00),
        "benched_for_s": max(0, int(_bench_until - time.time())),
        "benched_reason": _bench_reason if _bench_until > time.time() else "",
    }


def available() -> bool:
    if not _key() or time.time() < _bench_until:
        return False
    s = spend_summary()
    if s["today_usd"] >= s["daily_budget_usd"] or s["total_usd"] >= s["total_budget_usd"]:
        return False
    return True


def _bench(seconds: float, reason: str) -> None:
    global _bench_until, _bench_reason
    _bench_until = max(_bench_until, time.time() + seconds)
    _bench_reason = reason
    logger.warning(f"OpenAI benched for {int(seconds)}s: {reason}")


def _record(usage: Dict[str, Any], price_in: float, price_out: float) -> float:
    # completion_tokens includes a reasoning model's hidden reasoning tokens, which are billed.
    cost = (usage.get("prompt_tokens", 0) * price_in + usage.get("completion_tokens", 0) * price_out) / 1_000_000
    with _lock:
        d = _load_spend()
        day = d.setdefault("days", {}).setdefault(_today(), {"usd": 0.0, "calls": 0})
        day["usd"] += cost
        day["calls"] += 1
        d["total_usd"] = d.get("total_usd", 0.0) + cost
        _save_spend(d)
    return cost


def _image_part(img, detail: str = "low") -> Optional[Dict[str, Any]]:
    try:
        im = img.copy()
        im.thumbnail((1600, 1600))
        buf = io.BytesIO()
        im.convert("RGB").save(buf, format="JPEG", quality=85)
        b64 = base64.b64encode(buf.getvalue()).decode()
        return {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}", "detail": detail}}
    except Exception as e:
        logger.warning(f"Could not attach image for OpenAI: {e}")
        return None


def generate(prompt: str, images: Optional[List[Any]] = None, max_tokens: int = 2500,
             json_mode: bool = False, timeout: int = 60, image_detail: str = "low", tier: str = "default") -> str:
    """One chat completion. Raises on any failure (callers then fall back to Gemini)."""
    use_model, price_in, price_out, effort = _tier(tier)
    if not available():
        raise RuntimeError("OpenAI unavailable (no key, benched, or budget reached)")
    content: Any = prompt
    if images:
        parts = [{"type": "text", "text": prompt}] + [p for p in (_image_part(i, image_detail) for i in images) if p]
        content = parts
    body: Dict[str, Any] = {
        "model": use_model,
        "messages": [{"role": "user", "content": content}],
        "max_completion_tokens": max_tokens,
    }
    if use_model.startswith(_REASONING_PREFIXES):
        body["reasoning_effort"] = effort
        # Hidden reasoning tokens count against max_completion_tokens; leave room so the answer isn't cut to nothing.
        body["max_completion_tokens"] = max_tokens + {"minimal": 1000, "low": 4000, "medium": 10000}.get(effort, 16000)
    if json_mode:
        body["response_format"] = {"type": "json_object"}
    req = urllib.request.Request(
        API_URL, data=json.dumps(body).encode(), method="POST",
        headers={"Authorization": f"Bearer {_key()}", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.load(resp)
    except urllib.error.HTTPError as e:
        detail = ""
        try:
            detail = json.load(e).get("error", {}).get("code") or ""
        except Exception:
            pass
        if e.code in (401, 403) or detail in ("insufficient_quota", "billing_hard_limit_reached"):
            _bench(6 * 3600, f"HTTP {e.code} {detail}".strip())
        elif e.code == 429 or e.code >= 500:
            retry = e.headers.get("Retry-After") if e.headers else None
            _bench(float(retry) if retry and retry.replace(".", "").isdigit() else 60, f"HTTP {e.code} {detail}".strip())
        raise RuntimeError(f"OpenAI HTTP {e.code} {detail}".strip()) from e
    except Exception as e:
        _bench(30, f"{type(e).__name__}")
        raise
    cost = _record(data.get("usage") or {}, price_in, price_out)
    text = ((data.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
    if not text.strip():
        raise RuntimeError("OpenAI returned an empty answer")
    logger.info(f"OpenAI {use_model} answered (${cost:.5f})")
    return text
