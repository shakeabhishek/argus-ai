"""Human-readable citation labels for course material.

A retrieved chunk carries a raw filename ("announcement_2026-12-01_1713568_Final_Projects_-_Format-_Nex.md"),
a course folder ("Generative_AI_for_Business__Jeremy_Korst__Malek_Ben_Sliman__FA2026") and a locator
("Slide 12", "Overview"). This turns that into: title, optional link, and a short detail line:

    Final Projects Presentation - Format - Next Week  ·  Announcement, Dec 1  ·  Generative AI for Business

Markdown exports from CourseWorks (announcements, pages, assignments) start with a header holding the
real title, post date and URL; those are read from the file (cached by mtime).
"""
import os
import re
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from config import config

# Locators that say nothing useful to a reader.
_GENERIC_LOCATORS = {"document", "overview", "page", "table", "notebook", "image text (ocr)"}
_TERM_RE = re.compile(r"\b(FA|SP|SU)\d{4}\b|\bFall[ _]\d{4}\b|\bSpring[ _]\d{4}\b", re.IGNORECASE)
_CODE_FOLDER_RE = re.compile(r"^([A-Z]{4,6})(\d{4})_\d{3}_\d{4}_\d")


def _clean(s: str) -> str:
    """Single-line text safe inside Slack mrkdwn and Markdown (no stray emphasis or link syntax)."""
    s = re.sub(r"[*_~`]+", " ", s or "")
    s = s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return " ".join(s.split())


def short_course(course: str = "", file_path: str = "") -> str:
    """Short course name, preferably from the course's top-level folder."""
    folder = ""
    if file_path:
        try:
            rel = Path(file_path).relative_to(Path(config.ACADEMIC_DOCS_DIR))
            folder = rel.parts[0] if rel.parts else ""
        except ValueError:
            folder = ""
    if folder:
        m = _CODE_FOLDER_RE.match(folder)
        if m:
            return f"{m.group(1)} {m.group(2)}"
        name = folder.replace("___", " & ").split("__")[0]
        name = re.sub(r"(?<=[a-z])_s_", "'s ", name)
        name = _TERM_RE.sub("", name.replace("_", " "))
        name = " ".join(name.split()).strip(" -")
        if name:
            return name
    course = " ".join(str(course or "").split())
    m = re.match(r"^([A-Z]{2,6}\s?[A-Z]?\d{4}[A-Z]?)\b", course)
    if m:
        return m.group(1).replace("  ", " ")
    course = _TERM_RE.sub("", course.split("(")[0]).strip()
    return course if len(course) <= 48 else course[:48].rsplit(" ", 1)[0] + "…"


@lru_cache(maxsize=1024)
def _md_header(path: str, mtime: float) -> Tuple[str, str, str, str]:
    """(kind, title, date, url) from a CourseWorks markdown export's header lines."""
    kind = title = date = url = ""
    try:
        with open(path, encoding="utf-8", errors="ignore") as f:
            head = [next(f, "") for _ in range(10)]
    except OSError:
        return kind, title, date, url
    for line in head:
        line = line.strip()
        if not title and line.startswith("# "):
            t = line[2:].strip()
            m = re.match(r"^(Announcement|Assignment|Page|Discussion|Quiz|Syllabus)\s*:\s*(.+)$", t, re.IGNORECASE)
            kind, title = (m.group(1).title(), m.group(2)) if m else ("", t)
        elif line.lower().startswith(("posted:", "due:", "date:")) and not date:
            m = re.search(r"(\d{4}-\d{2}-\d{2})", line)
            if m:
                d = datetime.strptime(m.group(1), "%Y-%m-%d")
                date = f"{d:%b} {d.day}"
        elif line.lower().startswith("url:") and not url:
            url = line.split(":", 1)[1].strip()
    return kind, title, date, url


def _title_from_filename(filename: str) -> Tuple[str, str, str]:
    """(kind, title, date) from a raw filename."""
    stem = Path(filename or "Document").stem
    kind = date = ""
    m = re.match(r"^(announcement|assignment|page|discussion)_(?:(\d{4}-\d{2}-\d{2})_)?(?:\d+_)?(.+)$", stem, re.IGNORECASE)
    if m:
        kind = m.group(1).title()
        if m.group(2):
            d = datetime.strptime(m.group(2), "%Y-%m-%d")
            date = f"{d:%b} {d.day}"
        stem = m.group(3)
    title = re.sub(r"\s*_-_\s*|\s*-_\s*|\s*_-\s*", " - ", stem)
    title = re.sub(r"(?<=[A-Za-z])_s_", "'s ", title).replace("_", " ")
    return kind, " ".join(title.split()), date


def describe(result: Dict[str, Any]) -> Dict[str, str]:
    """Citation parts for one retrieved course chunk: title, url, detail, label."""
    filename = str(result.get("filename") or "")
    file_path = str(result.get("file_path") or "")
    kind = title = date = url = ""
    if filename.lower().endswith((".md", ".markdown")) and file_path and os.path.exists(file_path):
        kind, title, date, url = _md_header(file_path, os.path.getmtime(file_path))
    if not title:
        k2, title, d2 = _title_from_filename(filename)
        kind, date = kind or k2, date or d2

    locator = " ".join(str(result.get("page") or "").split())
    is_md = filename.lower().endswith((".md", ".markdown"))
    if locator.lower() in _GENERIC_LOCATORS or (is_md and not locator.startswith("§")):
        locator = ""

    what = ", ".join(x for x in (kind, date) if x)
    detail = " · ".join(_clean(x) for x in (what, locator, short_course(result.get("course"), file_path)) if x)
    title = _clean(title) or "Document"
    return {
        "title": title,
        "url": url if url.startswith("https://") else "",
        "detail": detail,
        "label": f"{title} · {detail}" if detail else title,
    }
