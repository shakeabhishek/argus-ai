"""Write an answer (Slack mrkdwn or Markdown) to a Word .docx file.

Handles what answers actually contain: headings, *bold* / **bold** runs, bullets and numbered
items, pipe tables and code blocks (both ``` fenced and the aligned tables format_for_slack makes).
"""
import re
from pathlib import Path
from typing import List, Optional

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Pt, RGBColor

_SEP_ROW = re.compile(r"^\s*\|?[\s:\-|+]+\|?\s*$")
_LINK = re.compile(r"<(https?://[^|>]+)\|([^>]+)>|\[([^\]]+)\]\((https?://[^)]+)\)")


def _plain(s: str) -> str:
    s = _LINK.sub(lambda m: m.group(2) or m.group(3), s)
    return s.replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">")


def _add_runs(par, text: str) -> None:
    """Add text to a paragraph, turning *x* / **x** into bold and `x` into monospace."""
    for part in re.split(r"(\*\*[^*\n]+\*\*|\*[^*\n]+\*|`[^`\n]+`)", _plain(text)):
        if not part:
            continue
        if part.startswith("**") and part.endswith("**") and len(part) > 4:
            par.add_run(part[2:-2]).bold = True
        elif part.startswith("*") and part.endswith("*") and len(part) > 2:
            par.add_run(part[1:-1]).bold = True
        elif part.startswith("`") and part.endswith("`") and len(part) > 2:
            run = par.add_run(part[1:-1])
            run.font.name = "Menlo"
            run.font.size = Pt(9.5)
        else:
            par.add_run(part)


def _cells(line: str, sep: str) -> List[str]:
    return [c.strip() for c in line.strip().strip(sep).split(sep)]


def _add_table(doc, rows: List[List[str]]) -> None:
    width = max(len(r) for r in rows)
    table = doc.add_table(rows=len(rows), cols=width)
    table.style = "Light Grid Accent 1"
    for i, row in enumerate(rows):
        for j in range(width):
            cell = table.cell(i, j)
            cell.text = ""
            _add_runs(cell.paragraphs[0], row[j] if j < len(row) else "")
            if i == 0:
                for run in cell.paragraphs[0].runs:
                    run.bold = True
    doc.add_paragraph()


def _delatex(body: str) -> str:
    """LaTeX math (```latex blocks, \\[ \\], \\( \\)) as readable Unicode text; Word can't render LaTeX."""
    from src.utils.slack_formatter import SlackFormatter

    def clean(expr: str) -> str:
        return SlackFormatter._clean_inline_latex(" ".join(expr.split())).strip("`").strip()

    body = re.sub(r"```(?:latex|tex|math)\s*\n(.*?)\n?```", lambda m: clean(m.group(1)), body, flags=re.S)
    body = re.sub(r"\\\[(.*?)\\\]", lambda m: clean(m.group(1)), body, flags=re.S)
    body = re.sub(r"\\\((.*?)\\\)", lambda m: clean(m.group(1)), body)
    return body


def write_docx(path: Path, title: str, body: str, subtitle: Optional[str] = None) -> Path:
    doc = Document()
    style = doc.styles["Normal"]
    style.font.name = "Calibri"
    style.font.size = Pt(11)

    doc.add_heading(_plain(title), level=0)
    if subtitle:
        p = doc.add_paragraph()
        run = p.add_run(_plain(subtitle))
        run.italic = True
        run.font.color.rgb = RGBColor(0x55, 0x5E, 0x6B)

    lines = _delatex((body or "").replace("\r\n", "\n")).split("\n")
    i = 0
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()

        if stripped.startswith("```"):
            block: List[str] = []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith("```"):
                block.append(lines[i])
                i += 1
            i += 1
            # An aligned table from format_for_slack ("a | b" rows over a "---+---" rule) becomes a real table.
            if len(block) >= 3 and "|" in block[0] and re.match(r"^[-+\s]+$", block[1].strip() or "x"):
                _add_table(doc, [_cells(r, "|") for r in [block[0]] + block[2:] if r.strip()])
            else:
                p = doc.add_paragraph()
                run = p.add_run("\n".join(block))
                run.font.name = "Menlo"
                run.font.size = Pt(9.5)
            continue

        if "|" in stripped and i + 1 < len(lines) and _SEP_ROW.match(lines[i + 1]) and "-" in lines[i + 1]:
            rows = [_cells(stripped, "|")]
            i += 2
            while i < len(lines) and "|" in lines[i] and lines[i].strip():
                if not (_SEP_ROW.match(lines[i]) and "-" in lines[i]):
                    rows.append(_cells(lines[i], "|"))
                i += 1
            _add_table(doc, rows)
            continue

        if not stripped:
            i += 1
            continue

        m = re.match(r"^(#{1,4})\s+(.*)$", stripped)
        if m:
            doc.add_heading(_plain(m.group(2).strip("*")), level=min(len(m.group(1)), 3))
        elif re.match(r"^\*{1,2}[^*]{2,100}\*{1,2}:?\s*(?:\[\d+\])*$", stripped):
            # A line that is only bold text (maybe with citations) is a section heading in Slack-formatted answers.
            heading = re.sub(r"(?:\[\d+\])+$", "", stripped).strip().strip("*: ")
            doc.add_heading(_plain(heading), level=1 if re.match(r"(?i)question\s+\d", heading) else 2)
        elif re.match(r"^\s*[•◦\-*+]\s+", line):
            level = 2 if re.match(r"^\s{2,}|^\s*◦", line) else 1
            p = doc.add_paragraph(style="List Bullet" if level == 1 else "List Bullet 2")
            _add_runs(p, re.sub(r"^\s*[•◦\-*+]\s+", "", line))
        elif re.match(r"^\s*\d+[.)]\s+", line):
            p = doc.add_paragraph(style="List Number")
            _add_runs(p, re.sub(r"^\s*\d+[.)]\s+", "", line))
        elif stripped.startswith(">"):
            p = doc.add_paragraph(style="Intense Quote")
            _add_runs(p, stripped.lstrip("> "))
        else:
            p = doc.add_paragraph()
            _add_runs(p, stripped)
            p.alignment = WD_ALIGN_PARAGRAPH.LEFT
        i += 1

    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(path))
    return path
