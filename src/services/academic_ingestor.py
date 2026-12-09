import gc
import hashlib
import json
import logging
import math
import os
import re
from datetime import datetime

from src.services import document_extractors
from pathlib import Path
from typing import Any, Dict, List, Optional
from config import config
from src.memory.vector_store import ArgusVectorStore

logger = logging.getLogger(__name__)

try:
    import pypdf
    PYPDF_AVAILABLE = True
except ImportError:
    PYPDF_AVAILABLE = False


class AcademicIngestor:
    """Parses, chunks, and indexes academic course materials into Qdrant vector memory.
    
    Supports:
    - Multi-format parsing (PDF via pypdf, Markdown, Plain Text)
    - Sliding-window semantic chunker with slide/page number preservation
    - Course metadata tagging and Qdrant domain partitioning (`domain="academic"`)
    - Dense semantic retrieval with verifiable source citations.
    """

    def __init__(
        self,
        vector_store: Optional[ArgusVectorStore] = None,
        docs_dir: Optional[Path] = None,
        state_file: Optional[Path] = None,
    ):
        self.vector_store = vector_store or ArgusVectorStore()
        self.docs_dir = docs_dir or config.ACADEMIC_DOCS_DIR
        self.docs_dir.mkdir(parents=True, exist_ok=True)
        self.state_file = state_file or (config.DATA_DIR / "academic_ingest_state.json")
        self.state_file.parent.mkdir(parents=True, exist_ok=True)
        self._state = self._load_state()

    STATE_VERSION = 2  # v2: registry keyed by docs-relative path; doc ids include that path

    def _fresh_state(self) -> Dict[str, Any]:
        return {
            "version": self.STATE_VERSION,
            "collection": self.vector_store.collection_name,
            "files": {},
            "pending_deletes": [],
        }

    def _load_state(self) -> Dict[str, Any]:
        """Loads persistent indexing state. The registry describes what is in ONE collection:
        if it was written for another collection (or an older layout) it is discarded, so
        switching collections triggers a full, correct re-index instead of 'all unchanged'."""
        if self.state_file.exists():
            try:
                st = json.loads(self.state_file.read_text(encoding="utf-8"))
                if st.get("version") == self.STATE_VERSION and st.get("collection") == self.vector_store.collection_name:
                    st.setdefault("files", {})
                    st.setdefault("pending_deletes", [])
                    return st
                logger.info(
                    f"Ingest state is for collection '{st.get('collection')}' (v{st.get('version', 1)}); "
                    f"starting fresh for '{self.vector_store.collection_name}' (v{self.STATE_VERSION})."
                )
            except Exception as e:
                logger.warning(f"Could not load ingest state file {self.state_file}: {e}")
        return self._fresh_state()

    def _save_state(self):
        """Persists indexing state to disk (atomically)."""
        try:
            tmp = self.state_file.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(self._state, indent=2), encoding="utf-8")
            os.replace(tmp, self.state_file)
        except Exception as e:
            logger.warning(f"Failed to write ingest state file {self.state_file}: {e}")

    def _registry_key(self, file_path: Path) -> str:
        """Path relative to the docs root, so host and container runs share one registry entry."""
        try:
            return file_path.resolve().relative_to(self.docs_dir.resolve()).as_posix()
        except ValueError:
            return str(file_path.resolve())

    def _delete_or_defer(self, doc_ids: List[str]) -> int:
        """Delete chunk ids; if Qdrant refuses, remember them and retry on the next scan
        instead of forgetting them (which would leave orphans forever)."""
        if not doc_ids:
            return 0
        if self.vector_store.delete_documents(doc_ids):
            return len(doc_ids)
        self._state.setdefault("pending_deletes", []).extend(doc_ids)
        logger.warning(f"Deferred deletion of {len(doc_ids)} stale chunk(s); will retry next scan.")
        return 0

    def _compute_file_hash(self, file_path: Path) -> str:
        """Computes SHA-256 hash of a file for incremental change detection."""
        hasher = hashlib.sha256()
        with file_path.open("rb") as f:
            while chunk := f.read(65536):
                hasher.update(chunk)
        return hasher.hexdigest()

    def extract_text_from_file(self, file_path: Path) -> List[Dict[str, Any]]:
        """Extracts text sections and pages from a file.
        
        Returns a list of page/slide entries: [{"page": int_or_str, "text": str}]
        """
        suffix = file_path.suffix.lower()
        pages = []

        if suffix == ".pdf":
            if not PYPDF_AVAILABLE:
                logger.warning(f"pypdf not installed. Skipping PDF extraction for {file_path.name}")
                return []
            try:
                reader = pypdf.PdfReader(str(file_path))
                for i, page in enumerate(reader.pages):
                    text = page.extract_text() or ""
                    
                    image_paths = []
                    try:
                        if hasattr(page, "images"):
                            for img_idx, image_file in enumerate(page.images):
                                from pathlib import Path
                                ext = Path(image_file.name).suffix or ".png"
                                img_name = f"{file_path.stem}_page{i+1}_img{img_idx}{ext}"
                                img_dir = file_path.parent / ".images"
                                img_dir.mkdir(parents=True, exist_ok=True)
                                img_path = img_dir / img_name
                                with open(img_path, "wb") as f:
                                    f.write(image_file.data)
                                image_paths.append(str(img_path))
                    except Exception as img_err:
                        logger.warning(f"Failed to extract image on page {i+1} of {file_path.name}: {img_err}")
                        
                    if text.strip() or image_paths:
                        pages.append({"page": f"Slide {i + 1}", "text": text.strip(), "images": image_paths})
            except Exception as e:
                logger.error(f"Failed to parse PDF {file_path}: {e}")

        elif suffix in [".md", ".markdown"]:
            try:
                content = file_path.read_text(encoding="utf-8").strip()
                if not content:
                    return pages
                # Keep compact markdown documents (like assignment/exam descriptions) intact in one chunk
                if len(content) <= 1600:
                    pages.append({"page": "Overview", "text": content})
                else:
                    sections = re.split(r"(?=^##\s+)", content, flags=re.MULTILINE)
                    for idx, sec in enumerate(sections):
                        sec_clean = sec.strip()
                        if not sec_clean:
                            continue
                        first_line = sec_clean.split("\n")[0]
                        heading_match = re.search(r"^##\s+(.+)$", first_line)
                        page_label = heading_match.group(1).strip() if heading_match else f"Section {idx + 1}"
                        pages.append({"page": page_label, "text": sec_clean})
            except Exception as e:
                logger.error(f"Failed to read markdown file {file_path}: {e}")

        elif suffix in [".txt", ".rst"]:
            try:
                content = file_path.read_text(encoding="utf-8")
                if content.strip():
                    pages.append({"page": "Document", "text": content.strip()})
            except Exception as e:
                logger.error(f"Failed to read text file {file_path}: {e}")

        else:
            # Word, PowerPoint, Excel/CSV, notebooks, HTML/RTF, images (OCR), zip archives...
            try:
                pages = document_extractors.extract(file_path, pdf_extractor=self.extract_text_from_file)
            except Exception as e:
                logger.error(f"Failed to extract {file_path.name}: {e}")
                pages = []

        return pages

    def chunk_text(self, text: str, chunk_size: int = 500, overlap: int = 100) -> List[str]:
        """Sliding-window chunker preserving sentence and paragraph boundaries."""
        text = text.strip()
        if len(text) <= chunk_size:
            return [text]

        chunks = []
        start = 0
        while start < len(text):
            end = min(start + chunk_size, len(text))
            if end < len(text):
                boundary = max(text.rfind("\n", start, end), text.rfind(". ", start, end))
                if boundary > start + (chunk_size // 2):
                    end = boundary + 1

            chunk = text[start:end].strip()
            if chunk:
                chunks.append(chunk)

            if end >= len(text):
                break
            start = end - overlap

        return chunks

    def detect_doc_type(self, filename: str) -> str:
        """Infers document type from filename."""
        fn = filename.lower()
        if "announcement" in fn:
            return "announcement"
        if "slide" in fn or "lecture" in fn:
            return "lecture"
        if "lab" in fn:
            return "lab"
        if "hw" in fn or "assignment" in fn or "homework" in fn:
            return "assignment"
        if "reading" in fn:
            return "reading"
        if "syllabus" in fn:
            return "syllabus"
        if "rubric" in fn:
            return "rubric"
        return "notes"

    def clean_course_name(self, folder_or_name: str) -> str:
        """Converts sanitized folder name like 'CS651_Distributed_Systems' to 'CS 651: Distributed Systems'."""
        cleaned = folder_or_name.replace("_", " ")
        m = re.match(r"^([A-Za-z]+)(\d+)\s+(.+)$", cleaned)
        if m:
            return f"{m.group(1).upper()} {m.group(2)}: {m.group(3)}"
        return cleaned

    def scan_and_ingest(self, target_dir: Optional[Path] = None, force_reindex: bool = False) -> Dict[str, Any]:
        """Recursively scans coursework documents with incremental change detection.
        
        - Skips unchanged files (matched by content SHA-256 hash).
        - Automatically removes stale vector chunks when a file is modified.
        - Deletes orphaned vectors when files are removed from disk.
        """
        scan_path = target_dir or self.docs_dir
        if not scan_path.exists():
            return {"status": "empty", "files_scanned": 0, "files_skipped_unchanged": 0, "new_chunks_indexed": 0}

        total_files = 0
        skipped_files = 0
        updated_files = 0
        new_chunks = 0
        deleted_chunks = 0
        current_seen_paths = set()
        indexed_items: List[Dict[str, Any]] = []

        # Re-read state each scan: another process (scheduler vs. a manual re-index) may have
        # updated it since this instance was created.
        self._state = self._load_state()
        files_registry = self._state.setdefault("files", {})

        # Retry deletions that failed on an earlier scan
        pending = self._state.get("pending_deletes") or []
        if pending:
            self._state["pending_deletes"] = []
            deleted_chunks += self._delete_or_defer(list(dict.fromkeys(pending)))

        for root, dirs, files in os.walk(scan_path):
            # Skip hidden folders (e.g. the '.images' folders PDF ingestion writes slide images into)
            dirs[:] = [d for d in dirs if not d.startswith(".")]
            root_path = Path(root)
            try:
                rel_parts = root_path.relative_to(scan_path).parts
                top_folder = rel_parts[0] if rel_parts else "General Coursework"
            except Exception:
                top_folder = root_path.name if root_path != scan_path else "General Coursework"
            course_name = self.clean_course_name(top_folder)

            for file in files:
                if file.startswith(".") or file.startswith("~$") or Path(file).suffix.lower() not in document_extractors.INGESTIBLE_EXTS:
                    continue

                file_path = root_path / file
                str_path = str(file_path.resolve())
                reg_key = self._registry_key(file_path)
                current_seen_paths.add(reg_key)
                total_files += 1

                try:
                    file_hash = self._compute_file_hash(file_path)
                except Exception as h_err:
                    logger.warning(f"Could not hash {file_path}: {h_err}")
                    continue

                # Incremental check: is this file already indexed with identical hash?
                existing_entry = files_registry.get(reg_key)
                if not force_reindex and existing_entry and existing_entry.get("sha256") == file_hash and existing_entry.get("complete", True):
                    skipped_files += 1
                    indexed_items.append({
                        "course": course_name,
                        "file": file_path.name,
                        "chunks": existing_entry.get("chunk_count", 0),
                        "status": "unchanged",
                    })
                    continue

                # If file previously existed with different content, purge old chunks
                if existing_entry and existing_entry.get("doc_ids"):
                    deleted_chunks += self._delete_or_defer(existing_entry["doc_ids"])

                # Parse and chunk new/updated file
                pages = self.extract_text_from_file(file_path)
                if not pages:
                    # Nothing extractable (scanned page, photo, empty file). Remember it so it
                    # isn't re-parsed / re-OCR'd on every scan; a content change re-checks it.
                    files_registry[reg_key] = {
                        "sha256": file_hash, "complete": True, "doc_ids": [], "chunk_count": 0,
                        "course": course_name, "doc_type": self.detect_doc_type(file), "empty": True,
                    }
                    indexed_items.append({"course": course_name, "file": file_path.name, "chunks": 0, "status": "no_text"})
                    continue

                doc_type = self.detect_doc_type(file)
                file_doc_ids = []
                pending_docs: List[Dict[str, Any]] = []

                for page_entry in pages:
                    page_label = page_entry["page"]
                    raw_text = page_entry["text"]
                    image_paths = page_entry.get("images", [])
                    chunks = self.chunk_text(raw_text, chunk_size=1200, overlap=200)
                    if not chunks and image_paths:
                        chunks = ["(This page contains visual diagrams or images with no extractable text.)"]

                    for chunk_idx, chunk in enumerate(chunks):
                        # The docs-relative path is part of the id: two files with the same name
                        # (or a copy in another course folder) must never overwrite each other's chunks.
                        chunk_hash = hashlib.md5(f"{reg_key}|{page_label}|{chunk_idx}|{chunk[:60]}".encode()).hexdigest()[:16]
                        doc_id = f"acad_{re.sub(r'[^a-zA-Z0-9]', '', file_path.stem)}_{chunk_hash}"
                        file_doc_ids.append(doc_id)

                        metadata = {
                            "course": course_name,
                            "course_folder": reg_key.split("/", 1)[0],
                            "filename": file_path.name,
                            "page": page_label,
                            "doc_type": doc_type,
                            "chunk_index": chunk_idx,
                            "file_path": str_path,
                            "image_paths": image_paths,
                        }

                        pending_docs.append({
                            "doc_id": doc_id,
                            "title": f"{course_name} - {file_path.stem} ({page_label})",
                            "text": chunk,
                            "domain": "academic",
                            "metadata": metadata,
                        })

                file_chunk_count = self.vector_store.index_documents(pending_docs)
                new_chunks += file_chunk_count
                complete = file_chunk_count == len(pending_docs)
                if not complete:
                    logger.warning(
                        f"Indexed only {file_chunk_count}/{len(pending_docs)} chunks of {reg_key}; "
                        f"it will be retried on the next scan."
                    )

                # Update registry for this file. An incomplete file keeps no hash, so the
                # next scan re-indexes it instead of skipping it as 'unchanged'.
                files_registry[reg_key] = {
                    "sha256": file_hash if complete else None,
                    "complete": complete,
                    "mtime": file_path.stat().st_mtime,
                    "size": file_path.stat().st_size,
                    "doc_ids": file_doc_ids,
                    "chunk_count": file_chunk_count,
                    "course": course_name,
                    "doc_type": doc_type,
                }
                updated_files += 1
                indexed_items.append({
                    "course": course_name,
                    "file": file_path.name,
                    "chunks": file_chunk_count,
                    "status": "indexed" if complete else "partial",
                })
                # Checkpoint so a crash (OOM, restart) mid-scan keeps the work done so far.
                if updated_files % 20 == 0:
                    self._save_state()
                    gc.collect()

        # Purge entries for files that were deleted from disk
        scan_prefix = self._registry_key(scan_path)
        scan_prefix = "" if scan_prefix == "." else scan_prefix.rstrip("/") + "/"
        removed_paths = [p for p in files_registry if p.startswith(scan_prefix) and p not in current_seen_paths]
        for rp in removed_paths:
            deleted_chunks += self._delete_or_defer(files_registry[rp].get("doc_ids", []))
            del files_registry[rp]

        self._save_state()

        logger.info(
            f"Academic Ingest Complete: {total_files} files scanned ({skipped_files} unchanged, "
            f"{updated_files} indexed/updated), {new_chunks} new chunks indexed, {deleted_chunks} stale chunks removed."
        )
        return {
            "status": "success",
            "files_scanned": total_files,
            "files_skipped_unchanged": skipped_files,
            "files_indexed": updated_files,
            "new_chunks_indexed": new_chunks,
            "stale_chunks_deleted": deleted_chunks,
            "details": indexed_items,
        }

    def _compute_lexical_overlap(
        self,
        query: str,
        text: str,
        page_label: str,
        filename: str = "",
        exclude_course: str = "",
    ) -> float:
        """Computes stopword-filtered, stem-aware lexical token overlap across text, page, and filename."""
        stop_words = {
            "what", "when", "where", "who", "why", "how", "which", "did", "does", "do",
            "is", "are", "was", "were", "the", "a", "an", "of", "to", "in", "on", "for",
            "with", "about", "from", "by", "at", "my", "our", "your", "this", "that",
            "class", "course", "professor", "prof", "teacher", "instructor", "say", "said",
            "tell", "me", "please", "can", "you", "there", "any", "have", "has",
        }
        course_stop = set()
        if exclude_course:
            course_stop = set(re.findall(r"\b[a-z0-9]{2,}\b", exclude_course.lower()))
            course_stop |= self.registry().course_terms(query, self.registry().folder(exclude_course))

        raw_tokens = re.findall(r"\b[a-zA-Z0-9_\-]{2,}\b", query.lower())
        q_tokens = []
        for tok in raw_tokens:
            if tok in stop_words or tok in course_stop:
                continue
            q_tokens.append(tok)
        if not q_tokens:
            q_tokens = [t for t in raw_tokens if t not in stop_words] or raw_tokens
        if not q_tokens:
            return 0.0

        t_lower = text.lower()
        t_no_hyphen = t_lower.replace("-", "")
        p_lower = page_label.lower()
        fn_lower = filename.lower().replace("_", " ").replace("-", " ")

        slide_bonus = 0.0
        slide_m = re.search(r"slide\s+(\d+)", query.lower())
        if slide_m and f"slide {slide_m.group(1)}" in p_lower:
            slide_bonus += 0.4

        matched_weight = 0.0
        total_weight = 0.0
        for token in set(q_tokens):
            weight = 1.0 if len(token) < 5 else 1.6
            total_weight += weight
            # Simple plural/singular stem (e.g. 'presentations' -> 'presentation', 'exams' -> 'exam')
            stem = token[:-1] if (len(token) >= 5 and token.endswith("s") and not token.endswith("ss")) else token
            in_body = (token in t_lower or stem in t_lower or token in t_no_hyphen or token in p_lower or stem in p_lower)
            in_fn = (token in fn_lower or stem in fn_lower or token.replace("-", " ") in fn_lower)
            if in_body:
                matched_weight += weight
            if in_fn:
                matched_weight += weight * 0.65

        token_score = min(1.0, matched_weight / max(total_weight, 1.0))
        return min(1.0, token_score + slide_bonus)

    def _compute_metadata_match(self, query: str, payload: Dict[str, Any]) -> float:
        """Scores candidate based on course name or document type alignment."""
        q_lower = query.lower()
        course = payload.get("course", "").lower()
        doc_type = payload.get("doc_type", "").lower()

        bonus = 0.0
        # Course tokens (e.g. '4701', '6998', 'ai', 'fpa', 'os', 'ethics')
        course_tokens = set(re.findall(r"\b[a-zA-Z0-9]{2,}\b", course))
        if any(tok in q_lower for tok in course_tokens if len(tok) >= 3):
            bonus += 0.5

        # Document type match
        if doc_type in q_lower:
            bonus += 0.3
        if "rubric" in q_lower and "rubric" in doc_type:
            bonus += 0.2
        if "reading" in q_lower and "reading" in doc_type:
            bonus += 0.2

        return min(1.0, bonus)

    def registry(self):
        """Course registry over the indexed course folders (rebuilt when the set of folders changes)."""
        from src.services.course_registry import CourseRegistry

        folders = frozenset(k.split("/", 1)[0] for k in self._state.get("files", {}) if "/" in k)
        if getattr(self, "_registry_key", None) != folders:
            self._registry = CourseRegistry(folders, clean_name=self.clean_course_name)
            self._registry_key = folders
        return self._registry

    def _filename_candidates(self, query: str, course_folders: Optional[List[str]]) -> List[str]:
        """Files whose names contain a distinctive word of the query (rare across filenames): a lexical
        candidate source next to dense search, for names like "7553BattilanaCasciaroNotes.docx"."""
        files = [k for k in self._state.get("files", {}) if "/" in k and self._state["files"][k].get("doc_ids")]
        if course_folders:
            files = [k for k in files if k.split("/", 1)[0] in course_folders]
        names = {k: Path(k).name.lower() for k in files}
        words = {k: set(re.split(r"[^a-z0-9]+", n)) for k, n in names.items()}
        spaced = {k: " ".join(re.split(r"[^a-z0-9]+", n)) for k, n in names.items()}
        q_low = query.lower()
        out: List[str] = []

        def rare(hits: List[str]) -> bool:  # distinct names, so copies in an "unfiled/" folder don't count twice
            return 0 < len({Path(h).name for h in hits}) <= 8

        for tok in set(re.findall(r"[a-z][a-z0-9]{2,}", q_low)) - self._NAME_QUERY_STOP:
            # Long words match anywhere ("battilana" in "7553BattilanaCasciaroNotes"); short ones as whole words ("era")
            hits = [k for k, n in names.items() if tok in n] if len(tok) >= 5 else [k for k in names if tok in words[k]]
            if rare(hits):
                out += [Path(h).name for h in hits if Path(h).name not in out]
        for compound in re.findall(r"[a-z0-9]+(?:-[a-z0-9]+)+", q_low):  # "pe-vc" vs "PE-VC_Resumes.pdf"
            phrase = compound.replace("-", " ")
            hits = [k for k in names if f" {phrase} " in f" {spaced[k]} "]
            if rare(hits):
                out += [Path(h).name for h in hits if Path(h).name not in out]
        for word, num in self._numbered_refs(query):
            hits = [k for k, n in names.items() if self._number_after(n, word) == {num}]
            if 0 < len(hits) <= 4:
                out += [Path(h).name for h in hits if Path(h).name not in out]
        return out[:10]

    def _name_match(self, query: str, filename: str) -> float:
        """Share of the query's content words found in the file name: high for "Babelton Cloud exercise"."""
        toks = [t for t in re.findall(r"[a-z][a-z0-9]{2,}", query.lower()) if t not in self._NAME_QUERY_STOP]
        if not toks:
            return 0.0
        name = re.sub(r"[^a-z0-9]+", " ", filename.lower())
        squashed = name.replace(" ", "")
        return sum(1 for t in toks if t in name or t in squashed) / len(toks)

    _REF_STOP = {"the", "and", "for", "with", "top", "last", "first", "next", "past", "page", "slide"}
    _NAME_QUERY_STOP = {
        "what", "whats", "when", "where", "which", "who", "why", "how", "the", "and", "for", "with", "about", "from",
        "this", "that", "does", "did", "say", "said", "tell", "explain", "summarize", "tips", "class", "course",
        "lecture", "slides", "notes", "reading", "assignment", "homework", "pdf", "doc", "file", "are", "you", "can",
        "our", "your", "mine", "please", "help", "give", "show", "week", "session", "case", "paper",
    }

    @classmethod
    def _numbered_refs(cls, query: str) -> List[tuple]:
        """("lecture", 18) from "lecture 18", ("hw", 2) from "HW02": numbered references in a request."""
        refs = []
        for w, n in re.findall(r"\b([a-z]{2,})\s*#?\s*0*(\d{1,3})\b", (query or "").lower()):
            if w not in cls._REF_STOP:
                refs.append((w, int(n)))
        return refs

    @staticmethod
    def _number_after(name: str, word: str) -> set:
        """Numbers that directly follow `word` in a filename ("UIUX25 Lecture 18.pdf", "assignment_HW02_")."""
        return {int(n) for n in re.findall(rf"{re.escape(word)}[\s_#\-]*0*(\d{{1,3}})(?!\d)", name.lower())}

    @staticmethod
    def document_date(filename: str):
        """Post date carried in an exported file's name (announcement_2026-12-08_..., discussion_..., page_...)."""
        m = re.search(r"(?:^|_)(\d{4}-\d{2}-\d{2})(?:_|$)", filename or "")
        if not m:
            return None
        try:
            return datetime.strptime(m.group(1), "%Y-%m-%d").date()
        except ValueError:
            return None

    def search_academic(
        self,
        query: str,
        limit: int = 4,
        candidate_pool: int = 16,
        target_filename: Optional[str] = None,
        target_course: Optional[str] = None,
        prefer_recent: bool = False,
        course_folders: Optional[List[str]] = None,
        course_inferred: bool = False,
    ) -> List[Dict[str, Any]]:
        """Two-stage hybrid retrieval & reranker pipeline across academic course materials.

        prefer_recent (date/schedule questions) adds a recency signal for dated material, so a newer post
        ("exam is tomorrow", "room changed") outranks an older one on the same topic in any course.
        
        Stage 1: Candidate Expansion via dense semantic vector search (top-16 candidates).
                 If target_filename or target_course is specified, explicitly expands candidates.
        Stage 2: Cross-Feature Reranking combining Dense Semantic Score, Lexical/BM25 Overlap,
                 Metadata Alignment, Target Course Matching, and Target Document Matching.
        """
        # Course identity is the course folder (exact). target_course may be a folder or a display name.
        reg = self.registry()
        if not course_folders and target_course:
            f = reg.folder(target_course)
            course_folders = [f] if f else None
        course_folders = list(course_folders) if course_folders else None
        # A course the user named restricts results; one only guessed from content just nudges them.
        course_prior: Optional[List[str]] = None
        if course_inferred and course_folders:
            course_prior, course_folders = course_folders, None
        expand_folders = course_folders or course_prior

        # Stage 1: Candidate Expansion
        fetch_limit = max(limit * 4, candidate_pool)
        candidates = self.vector_store.search(query=query, domain="academic", limit=fetch_limit)
        seen_ids = {c.get("id") for c in candidates}

        if target_filename:
            # 1a. Exact filename payload filter search (scoped to target_course if provided)
            filtered_fn_cands = self.vector_store.search(
                query=query,
                domain="academic",
                filename=target_filename,
                course_folders=course_folders,
                limit=fetch_limit * 3,
            )
            if not filtered_fn_cands and course_folders:
                filtered_fn_cands = self.vector_store.search(
                    query=query,
                    domain="academic",
                    filename=target_filename,
                    limit=fetch_limit * 3,
                )
            for tc in filtered_fn_cands:
                if tc.get("id") not in seen_ids:
                    candidates.append(tc)
                    seen_ids.add(tc.get("id"))

            # 1b. Semantic fallback with target_filename in query
            target_candidates = self.vector_store.search(query=f"{target_filename} {query}", domain="academic", limit=fetch_limit)
            for tc in target_candidates:
                if tc.get("id") not in seen_ids:
                    candidates.append(tc)
                    seen_ids.add(tc.get("id"))

        if expand_folders:
            # Topic-only query: drop the words that just name the course, so dense search inside the course
            # looks for the actual topic ("final presentations") rather than the course's welcome page.
            stop_w = {
                "what", "when", "where", "who", "why", "how", "which", "did", "does", "do",
                "is", "are", "was", "were", "the", "a", "an", "of", "to", "in", "on", "for",
                "with", "about", "from", "by", "at", "my", "our", "your", "this", "that",
                "class", "course", "professor", "prof", "teacher", "instructor", "say", "said",
                "tell", "me", "please", "can", "you", "there", "any", "have", "has",
            }
            naming = set()
            for f in expand_folders:
                naming |= reg.course_terms(query, f)
            topic_tokens = [t for t in re.findall(r"\b[a-zA-Z0-9_\-]{2,}\b", query)
                            if t.lower() not in stop_w and t.lower() not in naming]
            topic_query = " ".join(topic_tokens).strip() or query

            for q_variant, lim in ((topic_query, max(fetch_limit * 5, 100)), (f"announcement {topic_query}", max(fetch_limit * 3, 60))):
                for cc in self.vector_store.search(query=q_variant, domain="academic", course_folders=expand_folders, limit=lim):
                    if cc.get("id") not in seen_ids:
                        candidates.append(cc)
                        seen_ids.add(cc.get("id"))

        # Lexical candidate source: files named with a distinctive query word. These always reach the
        # cross-encoder (a one-line caption like "System diagram for ERA" scores low in the first stage).
        must_rerank = set()
        for fn in self._filename_candidates(query, course_folders):
            if target_filename and fn == target_filename:
                continue
            for fc in self.vector_store.search(query=query, domain="academic", filename=fn, course_folders=course_folders, limit=6):
                must_rerank.add(fc.get("id"))
                if fc.get("id") not in seen_ids:
                    candidates.append(fc)
                    seen_ids.add(fc.get("id"))

        if not candidates:
            return []

        # Stage 2: Cross-Feature Reranking
        scored_candidates = []
        # Numbered references, except ones that just name the course ("BA3" is a course, not item 3 of "ba")
        naming_terms = set()
        for f in (course_folders or course_prior or []):
            naming_terms |= reg.course_terms(query, f)
        numbered = [(w, n) for w, n in self._numbered_refs(query) if f"{w}{n}" not in naming_terms and w not in naming_terms]
        clean_target = target_filename.lower().strip() if target_filename else ""
        clean_course = target_course.lower().strip() if target_course else ""

        for c in candidates:
            payload = c.get("payload", {})
            dense_score = float(c.get("score", 0.0))
            text = payload.get("text", "")
            page = payload.get("page", "Document")
            course = payload.get("course", "Coursework")
            filename = payload.get("filename", "Doc")
            doc_type = payload.get("doc_type", "notes")
            file_path_str = payload.get("file_path", "")

            folder = payload.get("course_folder") or ""
            course = reg.name(folder) or course

            lexical_score = self._compute_lexical_overlap(
                query,
                text,
                page,
                filename=filename,
                exclude_course=target_course or "",
            )
            metadata_score = self._compute_metadata_match(query, payload)

            # Target Document Match Bonus: massive boost if chunk belongs to target_filename
            target_bonus = 0.0
            fn_lower = filename.lower()
            t_lower = text.lower()
            q_low = query.lower()
            stripped_len = len(text.strip())
            # Thin chunks (a lone heading, an image with no text) rank lower in the first stage. The cross-encoder
            # stage drops this: it judges a short caption on what it says.
            thin_penalty = 0.0
            if stripped_len < 15 or "contains visual diagrams or images with no extractable text" in t_lower:
                thin_penalty = 0.6
            elif stripped_len < 95 and not re.search(r"\b\d{1,2}/\d{1,2}\b|\b202\d-\d{2}-\d{2}\b", text):
                thin_penalty = 0.45
            if clean_target:
                if clean_target in fn_lower or fn_lower in clean_target:
                    target_bonus += 1.5
                else:
                    target_tokens = set(re.findall(r"\b[a-zA-Z0-9]{4,}\b", clean_target)) - {"excerpt", "sample", "notes", "handout", "session"}
                    if target_tokens and any(tok in fn_lower for tok in target_tokens):
                        target_bonus += 1.0

            # Announcement Relevance Boost (professors post exam rules, presentation logistics, deadlines here)
            is_announcement = (doc_type == "announcement") or ("announcement" in fn_lower)
            if is_announcement:
                if any(w in q_low for w in ["announce", "announced", "announcement", "professor say", "prof say", "say about", "said about", "presentation", "logistics", "format", "instruction", "requirement", "exam", "deadline", "update", "recap", "office hour"]):
                    target_bonus += 0.85

            # Course: exact folder identity when named; a small nudge when only inferred
            if course_folders:
                target_bonus += 1.8 if folder in course_folders else -1.8
            elif course_prior and folder in course_prior:
                target_bonus += 0.3

            # Numbered references: "lecture 18" wants Lecture 18, not Lecture 1
            for word, num in numbered:
                after = self._number_after(filename, word)
                if after:
                    target_bonus += 0.8 if num in after else -0.6

            doc_date = self.document_date(filename)
            recency = 0.0
            if prefer_recent and doc_date:
                age_days = (datetime.now().date() - doc_date).days
                # Newest dated material scores highest; posts 3+ weeks old get almost nothing.
                recency = 0.3 * math.exp(-max(age_days, 0) / 10.0)
            rerank_score = (0.50 * dense_score) + (0.35 * lexical_score) + (0.15 * metadata_score) + target_bonus \
                - thin_penalty + recency

            citation = f"[{course} | {filename} | {page}]"
            scored_candidates.append({
                "citation": citation,
                "course": course,
                "filename": filename,
                "file_path": file_path_str,
                "page": page,
                "doc_type": doc_type,
                "text": text,
                "image_paths": payload.get("image_paths", []),
                "rerank_score": round(rerank_score, 4),
                "dense_score": round(dense_score, 4),
                "lexical_score": round(lexical_score, 4),
                "metadata_score": round(metadata_score, 4),
                "target_bonus": round(target_bonus, 4),
                "doc_date": doc_date.isoformat() if doc_date else "",
                "_recency": recency,
                "_must": c.get("id") in must_rerank,
            })

        # Identical passages (the same PDF saved in two folders) take one slot
        scored_candidates.sort(key=lambda x: x["rerank_score"], reverse=True)
        unique, seen_text = [], set()
        for sc in scored_candidates:
            key = " ".join(sc["text"].split())[:300]
            if key not in seen_text:
                seen_text.add(key)
                unique.append(sc)
        scored_candidates = unique

        # Stage 3: cross-encoder over the top candidates. Its relevance replaces the blurry dense+lexical
        # blend; course, pinned-document, numbered-reference and recency signals are kept on top.
        from src.services import reranker

        head = scored_candidates[:30] + [sc for sc in scored_candidates[30:] if sc.get("_must")][:12]
        tail = [sc for sc in scored_candidates[30:] if not sc.get("_must")]
        ce = reranker.scores(query, [f"{h['filename']} {h['page']}\n{h['text']}" for h in head])
        if ce:
            for h, s in zip(head, ce):
                h["cross_score"] = round(s, 4)
                h["rerank_score"] = round(
                    1.2 * s + 0.2 * h["lexical_score"] + 0.6 * self._name_match(query, h["filename"])
                    + h["target_bonus"] + h["_recency"], 4)
            head.sort(key=lambda x: x["rerank_score"], reverse=True)
            scored_candidates = head + tail
        return scored_candidates[:limit]

    def format_grounded_context(self, results: List[Dict[str, Any]]) -> str:
        """Formats retrieved chunks into clean grounded context for the Socratic LLM."""
        if not results:
            return ""

        context_blocks = []
        for i, res in enumerate(results):
            score = res.get("rerank_score", res.get("score", 0.0))
            context_blocks.append(
                f"--- SOURCE CITATION {i + 1}: {res['citation']} (Rerank Relevance: {score:.2f}) ---\n"
                f"{res['text']}\n"
            )
        return "\n".join(context_blocks)

