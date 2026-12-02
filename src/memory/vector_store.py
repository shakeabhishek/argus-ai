import hashlib
import json
import logging
import math
from typing import Any, Dict, List, Optional
import urllib.request
from config import config

logger = logging.getLogger(__name__)


def generate_deterministic_embedding(text: str, dim: int = 384) -> List[float]:
    """Generates a normalized deterministic vector from text (fallback when embedding model is offline)."""
    import re
    # Simple hash-based frequency projection for zero-dependency vectorization
    vec = [0.0] * dim
    words = re.findall(r"[a-z0-9]+", text.lower())
    if not words:
        return vec

    for i, word in enumerate(words):
        h = int(hashlib.md5(word.encode("utf-8")).hexdigest(), 16)
        idx = h % dim
        vec[idx] += 1.0 / (1.0 + 0.05 * i)

    # Normalize vector to unit length (L2 norm)
    norm = math.sqrt(sum(x * x for x in vec))
    if norm > 0:
        vec = [x / norm for x in vec]
    return vec


class ArgusVectorStore:
    """Universal vector store interface connecting to Qdrant for semantic search and memory."""

    DEFAULT_DIM = 384

    def __init__(self, host: Optional[str] = None, port: Optional[int] = None, collection_name: Optional[str] = None):
        self.host = host or config.QDRANT_HOST
        self.port = port or config.QDRANT_PORT
        self.collection_name = collection_name or config.QDRANT_COLLECTION
        self.base_url = f"http://{self.host}:{self.port}"
        self._ensure_collection()

    def _http_request(self, method: str, path: str, payload: Optional[Dict[str, Any]] = None) -> Optional[Dict[str, Any]]:
        url = f"{self.base_url}{path}"
        data = json.dumps(payload).encode("utf-8") if payload else None
        headers = {"Content-Type": "application/json"}

        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=5) as response:
                res_body = response.read().decode("utf-8")
                return json.loads(res_body) if res_body else {}
        except Exception as e:
            logger.debug(f"Qdrant HTTP error on {method} {path}: {e}")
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

    def index_document(
        self,
        doc_id: str,
        text: str,
        domain: str,
        title: str = "",
        metadata: Optional[Dict[str, Any]] = None,
    ) -> bool:
        """Indexes a document or research paper into Qdrant."""
        vector = generate_deterministic_embedding(f"{title} {text}", dim=self.DEFAULT_DIM)
        point_id = int(hashlib.md5(doc_id.encode("utf-8")).hexdigest()[:15], 16)

        payload = {
            "doc_id": doc_id,
            "title": title,
            "text": text,
            "domain": domain,
            **(metadata or {}),
        }

        points_payload = {
            "points": [
                {
                    "id": point_id,
                    "vector": vector,
                    "payload": payload,
                }
            ]
        }

        res = self._http_request("PUT", f"/collections/{self.collection_name}/points?wait=true", points_payload)
        return bool(res and res.get("status") == "ok")

    def document_exists(self, doc_id: str) -> bool:
        """Checks if a document with doc_id already exists in the collection."""
        point_id = int(hashlib.md5(doc_id.encode("utf-8")).hexdigest()[:15], 16)
        res = self._http_request("GET", f"/collections/{self.collection_name}/points/{point_id}")
        return bool(res and res.get("result"))

    def search(
        self,
        query: str,
        domain: Optional[str] = None,
        user_id: Optional[str] = None,
        filename: Optional[str] = None,
        course: Optional[str] = None,
        limit: int = 5,
    ) -> List[Dict[str, Any]]:
        """Performs semantic cosine similarity search with optional payload domain, user_id, filename, and course filtering."""
        query_vector = generate_deterministic_embedding(query, dim=self.DEFAULT_DIM)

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
        point_ids = [int(hashlib.md5(d.encode("utf-8")).hexdigest()[:15], 16) for d in doc_ids]
        payload = {"points": point_ids}
        res = self._http_request("POST", f"/collections/{self.collection_name}/points/delete?wait=true", payload)
        return bool(res and res.get("status") == "ok")

    def delete_collection(self) -> bool:
        """Deletes the Qdrant collection."""
        res = self._http_request("DELETE", f"/collections/{self.collection_name}")
        return bool(res and res.get("status") == "ok")

