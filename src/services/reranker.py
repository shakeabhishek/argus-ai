"""Cross-encoder reranking: score (question, passage) pairs jointly.

A bi-encoder (the embedding search) compares two independently made vectors, which is fast but blurry:
dozens of passages from the right course land within a few hundredths of each other. A cross-encoder
reads the question and the passage together and is the standard second stage for ordering a few dozen
candidates. Loaded lazily, once per process; if it can't load, callers keep their first-stage order.
"""
import logging
import math
import os
import threading
from typing import List, Optional

logger = logging.getLogger(__name__)

_lock = threading.Lock()
_model = None
_failed = False


def model_name() -> str:
    return os.getenv("ACADEMIC_RERANKER", "").strip() or "Xenova/ms-marco-MiniLM-L-6-v2"


def _get():
    global _model, _failed
    if _model is not None or _failed:
        return _model
    with _lock:
        if _model is None and not _failed:
            try:
                from fastembed.rerank.cross_encoder import TextCrossEncoder

                from config import config

                cache_dir = config.DATA_DIR / "cache" / "fastembed"  # survives restarts, unlike /tmp
                cache_dir.mkdir(parents=True, exist_ok=True)
                _model = TextCrossEncoder(model_name=model_name(), cache_dir=str(cache_dir))
                logger.info(f"Reranker loaded: {model_name()}")
            except Exception as e:
                _failed = True
                logger.warning(f"Reranker unavailable ({model_name()}): {e}; keeping first-stage order")
    return _model


def scores(query: str, passages: List[str]) -> Optional[List[float]]:
    """Relevance in 0..1 for each passage (sigmoid of the cross-encoder logit), or None if unavailable."""
    if not passages:
        return []
    m = _get()
    if m is None:
        return None
    try:
        raw = list(m.rerank(query, [p[:2000] for p in passages], batch_size=16))
        return [1.0 / (1.0 + math.exp(-float(x))) for x in raw]
    except Exception as e:
        logger.warning(f"Rerank failed: {e}")
        return None
