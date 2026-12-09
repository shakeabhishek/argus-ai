import hashlib
import os
import threading
import json
import logging
import math
from typing import Any, Dict, List, Optional
import urllib.request
from config import config

logger = logging.getLogger(__name__)


EMBEDDING_MODEL = os.getenv("ARGUS_EMBEDDING_MODEL", "BAAI/bge-small-en-v1.5")  # 384-d
_embedder = None
_embedder_lock = threading.Lock()


def _get_embedder():
    """Lazily load one shared fastembed model (ONNX, CPU). Cached under data/cache so a
    container recreate doesn't re-download it. Raises if the model can't load: we never fall
    back to fake vectors, because mixing vector spaces silently corrupts every search."""
    global _embedder
    if _embedder is None:
        with _embedder_lock:
            if _embedder is None:
                from fastembed import TextEmbedding
                cache_dir = config.DATA_DIR / "cache" / "fastembed"
                cache_dir.mkdir(parents=True, exist_ok=True)
                _embedder = TextEmbedding(model_name=EMBEDDING_MODEL, cache_dir=str(cache_dir))
                logger.info(f"Loaded embedding model {EMBEDDING_MODEL}")
    return _embedder


def embed_passages(texts: List[str]) -> List[List[float]]:
    """Embeddings for stored documents/chunks."""
    if not texts:
        return []
    # Small batches: 64 texts at the 512-token limit need over 2 GB for attention buffers.
    return [v.tolist() for v in _get_embedder().passage_embed(texts, batch_size=16)]


def embed_query(text: str) -> List[float]:
    """Embedding for a search query (BGE adds its retrieval instruction here)."""
    return next(iter(_get_embedder().query_embed([text]))).tolist()


class ArgusVectorStore:
    """Universal vector store interface connecting to Qdrant for semantic search and memory."""

    DEFAULT_DIM = 384

    def __init__(self, host: Optional[str] = None, port: Optional[int] = None, collection_name: Optional[str] = None):
        self.host = host or config.QDRANT_HOST
        self.port = port or config.QDRANT_PORT
        self.collection_name = collection_name or config.QDRANT_COLLECTION
        self.base_url = f"http://{self.host}:{self.port}"
        self._ensure_collection()

    def _http_request(self, method: str, path: str, payload: Optional[Dict[str, Any]] = None, timeout: float = 10) -> Optional[Dict[str, Any]]:
        url = f"{self.base_url}{path}"
        data = json.dumps(payload).encode("utf-8") if payload else None
        headers = {"Content-Type": "application/json"}

        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as response:
                res_body = response.read().decode("utf-8")
                return json.loads(res_body) if res_body else {}
        except Exception as e:
            level = logging.DEBUG if (method == "GET" and "/points/" in path) else logging.WARNING
            logger.log(level, f"Qdrant HTTP error on {method} {path}: {e}")
            return None

    def _ensure_collection(self):
        """Creates the Qdrant collection if it does not already exist."""
        info = self._http_request("GET", f"/collections/{self.collection_name}")
        if not info or info.get("status") != "ok":
            logger.info(f"Creating Qdrant collection '{self.collection_name}'...")
            payload = {
                "vectors": {
                    "size": self.DEFAULT_DIM,
                    "distance": "Cosine",
                },
                "hnsw_config": {
                    "m": 16,
                    "ef_construct": 100,
                },
            }
            res = self._http_request("PUT", f"/collections/{self.collection_name}", payload)
            if res and res.get("status") == "ok":
                logger.info(f"✅ Qdrant collection '{self.collection_name}' created successfully.")
            for field in ("domain", "course", "filename", "user_id", "channel"):
                self._http_request(
                    "PUT",
                    f"/collections/{self.collection_name}/index?wait=true",
                    {"field_name": field, "field_schema": "keyword"},
                )

    @staticmethod
    def _point_id(doc_id: str) -> int:
        return int(hashlib.md5(doc_id.encode("utf-8")).hexdigest()[:15], 16)

    def index_document(
        self,
        doc_id: str,
        text: str,
        domain: str,
        title: str = "",
        metadata: Optional[Dict[str, Any]] = None,
    ) -> bool:
        """Indexes a document or research paper into Qdrant."""
        return self.index_documents([
            {"doc_id": doc_id, "text": text, "domain": domain, "title": title, "metadata": metadata}
        ]) == 1

    def index_documents(self, docs: List[Dict[str, Any]], batch_size: int = 128) -> int:
        """Embeds and upserts many documents; returns how many were written.

        Each doc: {doc_id, text, domain, title?, metadata?}. A batch either lands or doesn't,
        so callers can treat a short count as failure and retry."""
        written = 0
        for start in range(0, len(docs), batch_size):
            batch = docs[start:start + batch_size]
            try:
                vectors = embed_passages([f"{d.get('title') or ''} {d['text']}".strip() for d in batch])
            except Exception as e:
                logger.error(f"Embedding failed; {len(batch)} document(s) not indexed: {e}")
                continue
            points = []
            for d, vec in zip(batch, vectors):
                points.append({
                    "id": self._point_id(d["doc_id"]),
                    "vector": vec,
                    "payload": {
                        "doc_id": d["doc_id"],
                        "title": d.get("title") or "",
                        "text": d["text"],
                        "domain": d["domain"],
                        **(d.get("metadata") or {}),
                    },
                })
            res = self._http_request(
                "PUT", f"/collections/{self.collection_name}/points?wait=true", {"points": points}, timeout=60
            )
            if res and res.get("status") == "ok":
                written += len(points)
            else:
                logger.error(f"Qdrant upsert of {len(points)} point(s) into '{self.collection_name}' failed.")
        return written

    def document_exists(self, doc_id: str) -> bool:
        """Checks if a document with doc_id already exists in the collection."""
        res = self._http_request("GET", f"/collections/{self.collection_name}/points/{self._point_id(doc_id)}")
        return bool(res and res.get("result"))

    def search(
        self,
        query: str,
        domain: Optional[str] = None,
        user_id: Optional[str] = None,
        filename: Optional[str] = None,
        course: Optional[str] = None,
        limit: int = 5,
        course_folders: Optional[List[str]] = None,
    ) -> List[Dict[str, Any]]:
        """Performs semantic cosine similarity search with optional payload domain, user_id, filename, and course filtering."""
        try:
            query_vector = embed_query(query)
        except Exception as e:
            logger.error(f"Query embedding failed; search returns nothing: {e}")
            return []

        search_payload: Dict[str, Any] = {
            "vector": query_vector,
            "limit": limit,
            "with_payload": True,
        }

        filter_must = []
        if domain:
            filter_must.append({"key": "domain", "match": {"value": domain}})
        if user_id:
            filter_must.append({"key": "user_id", "match": {"value": user_id}})
        if filename:
            filter_must.append({"key": "filename", "match": {"value": filename}})
        if course:
            filter_must.append({"key": "course", "match": {"value": course}})
        if course_folders:
            # Exact course identity: the course's top-level folder (see services/course_registry.py)
            filter_must.append({"key": "course_folder", "match": {"any": list(course_folders)}})

        if filter_must:
            search_payload["filter"] = {"must": filter_must}

        res = self._http_request("POST", f"/collections/{self.collection_name}/points/search", search_payload)
        if not res or "result" not in res:
            return []

        results = []
        for point in res["result"]:
            results.append({
                "id": point.get("id") or point.get("payload", {}).get("doc_id"),
                "score": point.get("score", 0.0),
                "payload": point.get("payload", {}),
            })
        return results

    def set_payload(self, doc_ids: List[str], payload: Dict[str, Any]) -> bool:
        """Merge fields into the payload of existing documents."""
        if not doc_ids:
            return True
        res = self._http_request(
            "POST",
            f"/collections/{self.collection_name}/points/payload",
            {"payload": payload, "points": [self._point_id(d) for d in doc_ids]},
            timeout=30,
        )
        return bool(res and res.get("status") == "ok")

    def get_documents(self, doc_ids: List[str]) -> List[Dict[str, Any]]:
        """Payloads of the given documents, in the order given; ids not in the collection are skipped."""
        if not doc_ids:
            return []
        ids = [self._point_id(d) for d in doc_ids]
        res = self._http_request(
            "POST",
            f"/collections/{self.collection_name}/points",
            {"ids": ids, "with_payload": True, "with_vector": False},
            timeout=20,
        )
        by_id = {p.get("id"): (p.get("payload") or {}) for p in ((res or {}).get("result") or [])}
        return [by_id[i] for i in ids if i in by_id]

    def count(self, domain: Optional[str] = None) -> Optional[int]:
        """Exact number of points (optionally for one domain); None if Qdrant is unreachable."""
        body: Dict[str, Any] = {"exact": True}
        if domain:
            body["filter"] = {"must": [{"key": "domain", "match": {"value": domain}}]}
        res = self._http_request("POST", f"/collections/{self.collection_name}/points/count", body)
        if res and "result" in res:
            return int(res["result"].get("count", 0))
        return None

    def get_stats(self) -> Dict[str, Any]:
        """Retrieves collection statistics (point count, vectors, status)."""
        res = self._http_request("GET", f"/collections/{self.collection_name}")
        if res and "result" in res:
            return res["result"]
        return {}

    def delete_document(self, doc_id: str) -> bool:
        """Deletes a single document by its doc_id."""
        return self.delete_documents([doc_id])

    def delete_documents(self, doc_ids: List[str]) -> bool:
        """Deletes multiple documents from Qdrant by their doc_ids."""
        if not doc_ids:
            return True
        point_ids = [self._point_id(d) for d in doc_ids]
        payload = {"points": point_ids}
        res = self._http_request("POST", f"/collections/{self.collection_name}/points/delete?wait=true", payload)
        return bool(res and res.get("status") == "ok")

    def delete_collection(self) -> bool:
        """Deletes the Qdrant collection."""
        res = self._http_request("DELETE", f"/collections/{self.collection_name}")
        return bool(res and res.get("status") == "ok")

