"""Source citations for grounded answers.

Agents put what they retrieved into ``context["_sources"]`` as dicts:
    {"label": "COMSW 4701 · lecture3.pdf · Slide 12", "text": "...", "url": "", "kind": "course"}

BaseAgent.generate_response then
  1. shows the model a numbered SOURCES block and asks it to cite claims inline as [n];
  2. appends a Sources footer built by code (not by the model) listing exactly the
     numbers the answer cited, so every citation shown is a real retrieved item.

``kind`` controls the no-citation case: retrieved course material ("course") that the
answer didn't cite is still listed as "Retrieved, not cited" so the reader can tell the
answer wasn't grounded; ambient context (Slack, papers) is only listed when cited.
"""
import re
from typing import Any, Dict, List, Optional

# Set once at startup from Slack auth.test (e.g. "https://myteam.slack.com/") for permalinks.
SLACK_WORKSPACE_URL: str = ""

_MAX_SOURCE_CHARS = 1500
_CITE_RE = re.compile(r"\[(\d+(?:\s*[,–-]\s*\d+)*)\]")


def slack_permalink(channel_id: str, ts: str) -> str:
    if not (SLACK_WORKSPACE_URL and channel_id and ts):
        return ""
    return f"{SLACK_WORKSPACE_URL.rstrip('/')}/archives/{channel_id}/p{str(ts).replace('.', '')}"


def prompt_block(sources: List[Dict[str, Any]]) -> str:
    """Numbered sources + citation rules, for the prompt."""
    if not sources:
        return ""
    lines = ["[SOURCES] (cite these by number)"]
    for i, s in enumerate(sources, 1):
        lines.append(f"[{i}] {s.get('label', 'Source')}")
        text = (s.get("text") or "").strip()
        if text:
            lines.append(text[:_MAX_SOURCE_CHARS])
        lines.append("")
    lines.append(
        "[CITATION RULES]\n"
        "- Cite every claim that comes from a source with its number in square brackets, e.g. [1] or [2][3], "
        "right after the sentence it supports.\n"
        "- Cite only sources you actually used. Never invent a number that is not listed above.\n"
        "- Do NOT write your own 'Sources' or 'References' list; it is added automatically.\n"
        "- If the sources do not contain the answer, say so plainly instead of guessing."
    )
    return "\n".join(lines)


def cited_numbers(text: str, n_sources: int) -> List[int]:
    """Source numbers cited in the answer, in first-cited order (ranges like [2-4] expand)."""
    seen: List[int] = []
    for m in _CITE_RE.finditer(text or ""):
        for part in re.split(r"\s*,\s*", m.group(1)):
            bounds = re.split(r"\s*[–-]\s*", part)
            try:
                lo, hi = int(bounds[0]), int(bounds[-1])
            except ValueError:
                continue
            for k in range(lo, min(hi, lo + 20) + 1):
                if 1 <= k <= n_sources and k not in seen:
                    seen.append(k)
    return seen


def _render(i: int, s: Dict[str, Any]) -> str:
    """`[i] Title · detail`, with only the title linked when there is a URL."""
    url = s.get("url") or ""
    if s.get("title"):
        title = f"<{url}|{s['title']}>" if url else s["title"]
        return f"[{i}] {title}" + (f" · {s['detail']}" if s.get("detail") else "")
    label = s.get("label", "Source")
    return f"[{i}] <{url}|{label}>" if url else f"[{i}] {label}"


def strip_model_reference_list(text: str) -> str:
    """Drop a trailing 'Sources:'/'References:' list the model wrote despite instructions."""
    return re.sub(
        r"\n+\s*(?:#+\s*)?(?:\*{1,2}|_)?(?:Sources|References|Citations)\s*:?\s*(?:\*{1,2}|_)?\s*:?\s*\n(?:\s*(?:[-•*◦]|\[\d+\]|\d+\.).*(?:\n|$))+\s*$",
        "\n",
        text or "",
        flags=re.IGNORECASE,
    ).rstrip()


def footer(text: str, sources: List[Dict[str, Any]]) -> str:
    """Code-built Sources footer for an answer (empty string when nothing applies)."""
    if not sources:
        return ""
    used = cited_numbers(text, len(sources))
    lines: List[str] = []
    if used:
        lines.append("*Sources*")
        # In number order; numbers that point at the same source share one line ("[4][5] …").
        groups: Dict[str, List[int]] = {}
        for i in sorted(used):
            s = sources[i - 1]
            groups.setdefault(f"{s.get('label')}|{s.get('url') or ''}", []).append(i)
        for nums in groups.values():
            line = _render(nums[0], sources[nums[0] - 1])
            lines.append("".join(f"[{n}]" for n in nums) + line[line.index("]") + 1:])
    else:
        retrieved = [(i, s) for i, s in enumerate(sources, 1) if s.get("kind") == "course"][:3]
        if retrieved:
            lines.append("*Retrieved, not cited in the answer*")
            lines += [_render(i, s) for i, s in retrieved]
    return "\n".join(lines)


def attach(text: str, sources: Optional[List[Dict[str, Any]]]) -> str:
    """Answer text with the model's own reference list removed and the real footer added."""
    if not sources:
        return text
    body = strip_model_reference_list(text)
    foot = footer(body, sources)
    return f"{body}\n\n{foot}" if foot else body
