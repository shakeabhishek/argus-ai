"""Text extraction for every course document type Argus ingests.

Each extractor returns a list of sections: {"page": <citation locator>, "text": str, "images": [paths]}.
The locator is what appears in citations ("Slide 4", "Sheet Budget", "§ Problem 2", ...).

Formats needing system tools (installed in the Docker image) degrade gracefully when the
tool is missing: they log once and return no sections, never fake text.
  .doc  -> antiword      images -> tesseract (pytesseract)
PDF stays in AcademicIngestor (it also extracts slide images for vision answers).
"""
import csv
import io
import json
import logging
import re
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path
from typing import Any, Dict, List

logger = logging.getLogger(__name__)

Section = Dict[str, Any]

TEXT_EXTS = {".md", ".markdown", ".txt", ".py", ".r", ".sql", ".tex", ".json", ".yaml", ".yml"}
OFFICE_EXTS = {".docx", ".doc", ".pptx", ".xlsx", ".xlsm", ".xls", ".csv", ".tsv"}
WEB_EXTS = {".html", ".htm", ".rtf", ".ipynb"}
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".heic", ".heif", ".gif", ".webp", ".tif", ".tiff", ".bmp"}
ARCHIVE_EXTS = {".zip"}
# Everything the ingestor will try to index (PDF handled by the ingestor itself).
INGESTIBLE_EXTS = {".pdf"} | TEXT_EXTS | OFFICE_EXTS | WEB_EXTS | IMAGE_EXTS | ARCHIVE_EXTS

_MAX_SHEET_ROWS = 3000
_MAX_TABLE_CHARS = 60_000      # ~50 chunks: plenty for a model/worksheet, stops datasets flooding the index
_MAX_FILE_CHARS = 400_000      # hard cap per non-PDF file
_DATA_PREVIEW_ROWS = 25
_MAX_ZIP_MEMBER_BYTES = 50 * 1024 * 1024
_warned: set = set()


def _warn_once(key: str, msg: str) -> None:
    if key not in _warned:
        _warned.add(key)
        logger.warning(msg)


def _clean(text: str) -> str:
    return re.sub(r"[ \t]+", " ", re.sub(r"\n{3,}", "\n\n", text or "")).strip()


def _rows_to_text(rows) -> str:
    lines = []
    for row in rows:
        cells = ["" if c is None else " ".join(str(c).split()) for c in row]
        while cells and not cells[-1]:
            cells.pop()
        if any(cells):
            lines.append(" | ".join(cells))
    return "\n".join(lines)


def _is_number(v) -> bool:
    if isinstance(v, (int, float)):
        return True
    try:
        float(str(v).replace(",", "").replace("%", "").replace("$", ""))
        return True
    except ValueError:
        return False


def _table_text(rows: List[list], label: str) -> str:
    """Text for a sheet/CSV. A numbers-dominated table (a dataset: pixels, prices, logs) is
    summarised as its header + a few preview rows instead of thousands of numeric rows."""
    rows = [list(r) for r in rows if any(c not in (None, "") for c in r)]
    if not rows:
        return ""
    body = rows[1:] or rows
    cells = [c for r in body[:200] for c in r if c not in (None, "")]
    numeric_share = (sum(_is_number(c) for c in cells) / len(cells)) if cells else 0
    if len(rows) > _DATA_PREVIEW_ROWS * 2 and numeric_share > 0.8:
        header = _rows_to_text(rows[:1])
        preview = _rows_to_text(rows[1:_DATA_PREVIEW_ROWS + 1])
        return (f"Data table ({label}): {len(rows) - 1} rows x {max(len(r) for r in rows)} columns.\n"
                f"Columns: {header[:2000]}\nFirst rows:\n{preview[:4000]}")
    text = _rows_to_text(rows)
    if len(text) > _MAX_TABLE_CHARS:
        text = text[:_MAX_TABLE_CHARS] + f"\n... (truncated; {len(rows)} rows total)"
    return text


def _cap(sections: List[Section]) -> List[Section]:
    total, out = 0, []
    for sec in sections:
        if total >= _MAX_FILE_CHARS:
            break
        sec["text"] = sec["text"][: _MAX_FILE_CHARS - total]
        total += len(sec["text"])
        out.append(sec)
    return out


# ----------------------------------------------------------------------------- formats

def extract_text_file(path: Path) -> List[Section]:
    text = path.read_text(encoding="utf-8", errors="ignore")
    return [{"page": "Document", "text": text, "images": []}] if text.strip() else []


def extract_docx(path: Path) -> List[Section]:
    import docx  # python-docx
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    d = docx.Document(str(path))
    sections: List[Section] = []
    label, buf = "Document", []

    def flush():
        if any(x.strip() for x in buf):
            sections.append({"page": label, "text": _clean("\n".join(buf)), "images": []})

    for child in d.element.body.iterchildren():
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "p":
            p = Paragraph(child, d)
            txt = p.text.strip()
            style = (p.style.name or "").lower() if p.style is not None else ""
            if txt and (style.startswith("heading") or style == "title"):
                flush()
                label, buf = f"§ {txt[:70]}", [txt]
            elif txt:
                buf.append(txt)
        elif tag == "tbl":
            t = Table(child, d)
            buf.append(_rows_to_text([[c.text for c in r.cells] for r in t.rows]))
    flush()
    return sections


def extract_doc(path: Path) -> List[Section]:
    tool = shutil.which("antiword")
    if not tool:
        _warn_once("antiword", "antiword not installed; legacy .doc files are skipped (rebuild the image).")
        return []
    out = subprocess.run([tool, "-w", "0", str(path)], capture_output=True, timeout=60)
    text = out.stdout.decode("utf-8", errors="ignore")
    return [{"page": "Document", "text": _clean(text), "images": []}] if text.strip() else []


def extract_pptx(path: Path) -> List[Section]:
    from pptx import Presentation

    prs = Presentation(str(path))
    sections: List[Section] = []
    for i, slide in enumerate(prs.slides, 1):
        parts = []
        for shape in slide.shapes:
            if getattr(shape, "has_text_frame", False) and shape.text_frame.text.strip():
                parts.append(shape.text_frame.text)
            if getattr(shape, "has_table", False):
                parts.append(_rows_to_text([[c.text for c in r.cells] for r in shape.table.rows]))
        if slide.has_notes_slide and slide.notes_slide.notes_text_frame is not None:
            notes = slide.notes_slide.notes_text_frame.text.strip()
            if notes:
                parts.append(f"Speaker notes: {notes}")
        text = _clean("\n".join(parts))
        if text:
            sections.append({"page": f"Slide {i}", "text": text, "images": []})
    return sections


def extract_xlsx(path: Path) -> List[Section]:
    import openpyxl

    wb = openpyxl.load_workbook(str(path), read_only=True, data_only=True)
    sections: List[Section] = []
    try:
        for ws in wb.worksheets:
            rows = []
            for n, row in enumerate(ws.iter_rows(values_only=True)):
                if n >= _MAX_SHEET_ROWS:
                    rows.append([f"... truncated after {_MAX_SHEET_ROWS} rows"])
                    break
                rows.append(row)
            text = _table_text(rows, f"sheet {ws.title}")
            if text:
                sections.append({"page": f"Sheet {ws.title}", "text": text, "images": []})
    finally:
        wb.close()
    return sections


def extract_xls(path: Path) -> List[Section]:
    import pandas as pd

    try:
        sheets = pd.read_excel(str(path), sheet_name=None, header=None, nrows=_MAX_SHEET_ROWS)
    except ImportError:
        _warn_once("xlrd", "xlrd not installed; legacy .xls files are skipped.")
        return []
    return [
        {"page": f"Sheet {name}", "text": _table_text([list(r) for r in df.itertuples(index=False)], f"sheet {name}"), "images": []}
        for name, df in sheets.items()
        if not df.empty
    ]


def extract_csv(path: Path) -> List[Section]:
    delim = "\t" if path.suffix.lower() == ".tsv" else ","
    with path.open(encoding="utf-8", errors="ignore", newline="") as f:
        rows = []
        for n, row in enumerate(csv.reader(f, delimiter=delim)):
            if n >= _MAX_SHEET_ROWS:
                break
            rows.append(row)
    text = _table_text(rows, path.name)
    return [{"page": "Table", "text": text, "images": []}] if text else []


def extract_ipynb(path: Path) -> List[Section]:
    nb = json.loads(path.read_text(encoding="utf-8", errors="ignore"))
    parts = []
    for i, cell in enumerate(nb.get("cells", []), 1):
        src = "".join(cell.get("source", []))
        if not src.strip():
            continue
        if cell.get("cell_type") == "code":
            parts.append(f"[Cell {i} code]\n{src}")
            for out in cell.get("outputs", []):
                txt = "".join(out.get("text", []) or out.get("data", {}).get("text/plain", []))
                if txt.strip():
                    parts.append(f"[Cell {i} output]\n{txt[:2000]}")
        else:
            parts.append(src)
    text = _clean("\n\n".join(parts))
    return [{"page": "Notebook", "text": text, "images": []}] if text else []


def extract_html(path: Path) -> List[Section]:
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(path.read_text(encoding="utf-8", errors="ignore"), "html.parser")
    for t in soup(["script", "style", "nav", "footer"]):
        t.decompose()
    text = _clean(soup.get_text("\n"))
    return [{"page": "Page", "text": text, "images": []}] if text else []


def extract_rtf(path: Path) -> List[Section]:
    try:
        from striprtf.striprtf import rtf_to_text
    except ImportError:
        _warn_once("striprtf", "striprtf not installed; .rtf files are skipped.")
        return []
    text = _clean(rtf_to_text(path.read_text(encoding="utf-8", errors="ignore")))
    return [{"page": "Document", "text": text, "images": []}] if text else []


def extract_image(path: Path) -> List[Section]:
    """OCR the image locally (no LLM quota). Images with no readable text are not indexed
    as text, but the path is kept so vision-capable answers can still look at them."""
    try:
        import pytesseract
        from PIL import Image
    except ImportError:
        _warn_once("pytesseract", "pytesseract not installed; images are skipped (rebuild the image).")
        return []
    if not shutil.which("tesseract"):
        _warn_once("tesseract", "tesseract binary not installed; images are skipped (rebuild the image).")
        return []
    if path.suffix.lower() in {".heic", ".heif"}:
        try:
            from pillow_heif import register_heif_opener
            register_heif_opener()
        except ImportError:
            _warn_once("heif", "pillow-heif not installed; HEIC images are skipped.")
            return []
    with Image.open(str(path)) as img:
        img = img.convert("RGB")
        if max(img.size) > 3000:
            img.thumbnail((3000, 3000))
        text = _clean(pytesseract.image_to_string(img))
    if len(re.sub(r"\W", "", text)) < 20:  # OCR noise from photos/diagrams
        return []
    return [{"page": "Image text (OCR)", "text": text, "images": [str(path)]}]


def extract_zip(path: Path, pdf_extractor=None) -> List[Section]:
    sections: List[Section] = []
    with zipfile.ZipFile(str(path)) as zf, tempfile.TemporaryDirectory() as tmp:
        for info in zf.infolist():
            name = info.filename
            ext = Path(name).suffix.lower()
            if (info.is_dir() or "__MACOSX" in name or Path(name).name.startswith(".")
                    or ext not in INGESTIBLE_EXTS or ext in ARCHIVE_EXTS
                    or info.file_size > _MAX_ZIP_MEMBER_BYTES):
                continue
            target = Path(tmp) / f"member{len(sections)}{ext}"
            target.write_bytes(zf.read(info))
            try:
                inner = extract(target, pdf_extractor=pdf_extractor, keep_images=False)
            except Exception as e:
                logger.warning(f"Could not extract {name} inside {path.name}: {e}")
                continue
            for sec in inner:
                sections.append({"page": f"{name} · {sec['page']}", "text": sec["text"], "images": []})
    return sections


# ----------------------------------------------------------------------------- dispatch

_DISPATCH = {
    ".docx": extract_docx,
    ".doc": extract_doc,
    ".pptx": extract_pptx,
    ".xlsx": extract_xlsx,
    ".xlsm": extract_xlsx,
    ".xls": extract_xls,
    ".csv": extract_csv,
    ".tsv": extract_csv,
    ".ipynb": extract_ipynb,
    ".html": extract_html,
    ".htm": extract_html,
    ".rtf": extract_rtf,
}


def extract(path: Path, pdf_extractor=None, keep_images: bool = True) -> List[Section]:
    """Sections for any supported file. `pdf_extractor` handles .pdf (the ingestor's own)."""
    ext = path.suffix.lower()
    if ext == ".pdf":
        return pdf_extractor(path) if pdf_extractor else []
    if ext in TEXT_EXTS:
        return _cap(extract_text_file(path))
    if ext in IMAGE_EXTS:
        secs = extract_image(path)
        if not keep_images:
            for s in secs:
                s["images"] = []
        return secs
    if ext in ARCHIVE_EXTS:
        return _cap(extract_zip(path, pdf_extractor=pdf_extractor))
    fn = _DISPATCH.get(ext)
    return _cap(fn(path)) if fn else []
