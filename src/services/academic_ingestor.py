import hashlib
import json
import logging
import os
import re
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

    def _load_state(self) -> Dict[str, Any]:
        """Loads persistent indexing state from disk."""
        if self.state_file.exists():
            try:
                return json.loads(self.state_file.read_text(encoding="utf-8"))
            except Exception as e:
                logger.warning(f"Could not load ingest state file {self.state_file}: {e}")
        return {"files": {}}

    def _save_state(self):
        """Persists indexing state to disk."""
        try:
            self.state_file.write_text(json.dumps(self._state, indent=2), encoding="utf-8")
        except Exception as e:
            logger.warning(f"Failed to write ingest state file {self.state_file}: {e}")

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

        files_registry = self._state.setdefault("files", {})

        for root, _, files in os.walk(scan_path):
            root_path = Path(root)
            try:
                rel_parts = root_path.relative_to(scan_path).parts
                top_folder = rel_parts[0] if rel_parts else "General Coursework"
            except Exception:
                top_folder = root_path.name if root_path != scan_path else "General Coursework"
            course_name = self.clean_course_name(top_folder)

            for file in files:
                if file.startswith(".") or not file.endswith((".pdf", ".md", ".markdown", ".txt")):
                    continue

                file_path = root_path / file
                str_path = str(file_path.resolve())
                current_seen_paths.add(str_path)
                total_files += 1

                try:
                    file_hash = self._compute_file_hash(file_path)
                except Exception as h_err:
                    logger.warning(f"Could not hash {file_path}: {h_err}")
                    continue

                # Incremental check: is this file already indexed with identical hash?
                existing_entry = files_registry.get(str_path)
                if not force_reindex and existing_entry and existing_entry.get("sha256") == file_hash:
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
                    old_ids = existing_entry["doc_ids"]
                    self.vector_store.delete_documents(old_ids)
                    deleted_chunks += len(old_ids)

                # Parse and chunk new/updated file
                pages = self.extract_text_from_file(file_path)
                if not pages:
                    continue

                doc_type = self.detect_doc_type(file)
                file_chunk_count = 0
                file_doc_ids = []

                for page_entry in pages:
                    page_label = page_entry["page"]
                    raw_text = page_entry["text"]
                    image_paths = page_entry.get("images", [])
                    chunks = self.chunk_text(raw_text, chunk_size=1200, overlap=200)
                    if not chunks and image_paths:
                        chunks = ["(This page contains visual diagrams or images with no extractable text.)"]

                    for chunk_idx, chunk in enumerate(chunks):
                        chunk_hash = hashlib.md5(f"{file_path.name}_{page_label}_{chunk_idx}_{chunk[:60]}".encode()).hexdigest()[:12]
                        doc_id = f"acad_{re.sub(r'[^a-zA-Z0-9]', '', file_path.stem)}_{chunk_hash}"
                        file_doc_ids.append(doc_id)

                        metadata = {
                            "course": course_name,
                            "filename": file_path.name,
                            "page": page_label,
                            "doc_type": doc_type,
                            "chunk_index": chunk_idx,
                            "file_path": str_path,
                            "image_paths": image_paths,
                        }

                        success = self.vector_store.index_document(
                            doc_id=doc_id,
                            title=f"{course_name} - {file_path.stem} ({page_label})",
                            text=chunk,
                            domain="academic",
                            metadata=metadata,
                        )
                        if success:
                            file_chunk_count += 1
                            new_chunks += 1

                # Update registry for this file
                files_registry[str_path] = {
                    "sha256": file_hash,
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
                    "status": "indexed",
                })

        # Purge entries for files that were deleted from disk
        removed_paths = [p for p in files_registry if p.startswith(str(scan_path.resolve())) and p not in current_seen_paths]
        for rp in removed_paths:
            orphan_ids = files_registry[rp].get("doc_ids", [])
            if orphan_ids:
                self.vector_store.delete_documents(orphan_ids)
                deleted_chunks += len(orphan_ids)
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
            # Also ignore common abbreviations of course words like "gen" for "generative"
            if "generative" in course_stop:
                course_stop.add("gen")
                course_stop.add("genai")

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
            in_fn = (token in fn_lower or stem in fn_lower)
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

    def search_academic(
        self,
        query: str,
        limit: int = 4,
        candidate_pool: int = 16,
        target_filename: Optional[str] = None,
        target_course: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Two-stage hybrid retrieval & reranker pipeline across academic course materials.
        
        Stage 1: Candidate Expansion via dense semantic vector search (top-16 candidates).
                 If target_filename or target_course is specified, explicitly expands candidates.
        Stage 2: Cross-Feature Reranking combining Dense Semantic Score, Lexical/BM25 Overlap,
                 Metadata Alignment, Target Course Matching, and Target Document Matching.
        """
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
                course=target_course,
                limit=fetch_limit * 3,
            )
            if not filtered_fn_cands and target_course:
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

        if target_course:
            # Build a focused topic-only query (strip stopwords & course-title tokens) so dense vector search
            # inside target_course targets the actual topic (e.g. "final presentations") instead of "Welcome to <Course>"
            stop_w = {
                "what", "when", "where", "who", "why", "how", "which", "did", "does", "do",
                "is", "are", "was", "were", "the", "a", "an", "of", "to", "in", "on", "for",
                "with", "about", "from", "by", "at", "my", "our", "your", "this", "that",
                "class", "course", "professor", "prof", "teacher", "instructor", "say", "said",
                "tell", "me", "please", "can", "you", "there", "any", "have", "has",
            }
            c_toks = set(re.findall(r"\b[a-z0-9]{2,}\b", target_course.lower()))
            if "generative" in c_toks:
                c_toks.update({"gen", "genai"})
            topic_tokens = [t for t in re.findall(r"\b[a-zA-Z0-9_\-]{2,}\b", query) if t.lower() not in stop_w and t.lower() not in c_toks]
            topic_query = " ".join(topic_tokens).strip() or query

            filtered_course_cands = self.vector_store.search(
                query=topic_query,
                domain="academic",
                course=target_course,
                limit=max(fetch_limit * 5, 100),
            )
            for cc in filtered_course_cands:
                if cc.get("id") not in seen_ids:
                    candidates.append(cc)
                    seen_ids.add(cc.get("id"))

            if any(w in query.lower() for w in ["announce", "professor", "prof", "say", "said", "presentation", "final", "exam", "deadline", "logistics", "format", "project", "update"]):
                ann_cands = self.vector_store.search(
                    query=f"announcement {topic_query}",
                    domain="academic",
                    course=target_course,
                    limit=max(fetch_limit * 3, 60),
                )
                for ac in ann_cands:
                    if ac.get("id") not in seen_ids:
                        candidates.append(ac)
                        seen_ids.add(ac.get("id"))

            course_candidates = self.vector_store.search(query=f"{target_course} {topic_query}", domain="academic", limit=fetch_limit)
            for cc in course_candidates:
                if cc.get("id") not in seen_ids:
                    candidates.append(cc)
                    seen_ids.add(cc.get("id"))

        if not candidates:
            return []

        # Stage 2: Cross-Feature Reranking
        scored_candidates = []
        clean_target = target_filename.lower().strip() if target_filename else ""
        clean_course = target_course.lower().strip() if target_course else ""

        generic_subfolder_names = {
            "readings", "reading materials", "lectures", "recitations",
            "01 classes", "02 handouts", "03 cases", "04 assignments",
            "class 1", "class 2", "class 3", "class 4", "class 5", "class 6",
            "c1", "c2", "p1", "p2",
        }

        for c in candidates:
            payload = c.get("payload", {})
            dense_score = float(c.get("score", 0.0))
            text = payload.get("text", "")
            page = payload.get("page", "Document")
            course = payload.get("course", "Coursework")
            filename = payload.get("filename", "Doc")
            doc_type = payload.get("doc_type", "notes")
            file_path_str = payload.get("file_path", "")

            # Recover canonical course name from file_path if stored course is a generic subfolder
            if course.lower().strip() in generic_subfolder_names and file_path_str:
                for part in Path(file_path_str).parts:
                    cleaned_part = self.clean_course_name(part)
                    if any(k in cleaned_part.lower() for k in ["financial planning", "corporate innovator", "4701", "4118", "6998", "business analytics", "career management", "4000", "python"]):
                        course = cleaned_part
                        break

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
            if stripped_len < 15 or "contains visual diagrams or images with no extractable text" in t_lower:
                target_bonus -= 0.6
            elif stripped_len < 95 and not re.search(r"\b\d{1,2}/\d{1,2}\b|\b202\d-\d{2}-\d{2}\b", text):
                # Penalize 1-line stub heading sections (e.g. "## Syllabus") so substantive paragraphs win
                target_bonus -= 0.45
            if clean_target:
                if clean_target in fn_lower or fn_lower in clean_target:
                    target_bonus += 1.5
                else:
                    target_tokens = set(re.findall(r"\b[a-zA-Z0-9]{4,}\b", clean_target)) - {"excerpt", "sample", "notes", "handout", "session"}
                    if target_tokens and any(tok in fn_lower for tok in target_tokens):
                        target_bonus += 1.0

            # Schedule / Upcoming Assignment & Exam Bonus
            if "exam" in q_low and "exam" in fn_lower:
                target_bonus += 0.9
                if "final_exam" in fn_lower or "final exam" in t_lower:
                    target_bonus += 0.5
            if any(w in q_low for w in ["next", "upcoming", "due", "deadline", "when"]):
                if "hw release and due dates" in t_lower or ("| conceptual |" in t_lower and "| coding |" in t_lower):
                    target_bonus += 1.4
                if any(curr in fn_lower for curr in ["c3", "p3", "c4", "p4", "c5", "final_exam"]):
                    target_bonus += 0.6
                if not any(past_q in q_low for past_q in ["c1", "p1", "hw0", "hw 1", "homework 1", "assignment 1", "first assignment"]):
                    if any(past_fn in fn_lower for past_fn in ["c1.pdf", "p1.pdf", "hw0_", "solutions.pdf", "homework_1", "homework_2"]):
                        target_bonus -= 0.7

            # Announcement Relevance Boost (professors post exam rules, presentation logistics, deadlines here)
            is_announcement = (doc_type == "announcement") or ("announcement" in fn_lower)
            if is_announcement:
                if any(w in q_low for w in ["announce", "announced", "announcement", "professor say", "prof say", "say about", "said about", "presentation", "logistics", "format", "instruction", "requirement", "exam", "deadline", "update", "recap", "office hour"]):
                    target_bonus += 0.85

            # Target Course Match Bonus / Strict Off-Course Penalty
            if clean_course:
                course_lower = course.lower()
                fp_lower = file_path_str.lower()
                # Normalize punctuation/extra spaces for exact course comparison
                norm_target_c = re.sub(r"[^a-z0-9]+", " ", clean_course).strip()
                norm_cand_c = re.sub(r"[^a-z0-9]+", " ", course_lower).strip()
                norm_fp = re.sub(r"[^a-z0-9]+", " ", fp_lower).strip()

                generic_stop = {"fall", "2026", "2025", "fa2026", "emba", "course", "class", "business", "generative", "modern", "management", "design", "systems", "section", "term", "full", "half"}
                distinct_tokens = [t for t in re.findall(r"\b[a-z0-9]{4,}\b", norm_target_c) if t not in generic_stop]

                if norm_target_c and (norm_target_c == norm_cand_c or norm_target_c in norm_cand_c or norm_target_c in norm_fp):
                    target_bonus += 1.8
                elif distinct_tokens:
                    hits_cnt = sum(1 for t in distinct_tokens if t in norm_cand_c or t in norm_fp)
                    if hits_cnt / len(distinct_tokens) >= 0.5:
                        target_bonus += 1.4
                    else:
                        target_bonus -= 1.8
                else:
                    target_bonus -= 1.8

            rerank_score = (0.50 * dense_score) + (0.35 * lexical_score) + (0.15 * metadata_score) + target_bonus

            citation = f"[{course} | {filename} | {page}]"
            scored_candidates.append({
                "citation": citation,
                "course": course,
                "filename": filename,
                "page": page,
                "doc_type": doc_type,
                "text": text,
                "image_paths": payload.get("image_paths", []),
                "rerank_score": round(rerank_score, 4),
                "dense_score": round(dense_score, 4),
                "lexical_score": round(lexical_score, 4),
                "metadata_score": round(metadata_score, 4),
                "target_bonus": round(target_bonus, 4),
            })

        # Sort descending by rerank score
        scored_candidates.sort(key=lambda x: x["rerank_score"], reverse=True)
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

