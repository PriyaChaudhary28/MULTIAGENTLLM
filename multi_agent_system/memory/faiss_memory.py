"""
memory/faiss_memory.py
Long-term vector memory backed by a FAISS index.
Documents are embedded with OpenAI embeddings (text-embedding-ada-002)
and stored locally on disk so they persist across restarts.
"""

import logging
import os
from typing import Any, Optional

from langchain_community.vectorstores import FAISS
from langchain_openai import OpenAIEmbeddings

from config.config import get_settings
from monitoring.metrics import memory_ops

logger = logging.getLogger(__name__)

# Module-level vector store instance — lazy-initialised
_vector_store: Optional[FAISS] = None


def _get_embeddings() -> OpenAIEmbeddings:
    """Return an OpenAIEmbeddings instance configured from settings."""
    settings = get_settings()
    return OpenAIEmbeddings(
        openai_api_key=settings.openai_api_key,
        model="text-embedding-ada-002",
    )


# ---------------------------------------------------------------------------
# Index lifecycle
# ---------------------------------------------------------------------------


def load_index() -> None:
    """
    Load an existing FAISS index from disk.
    Creates a fresh (empty) index if the saved index is not found.
    Called once at application startup.
    """
    global _vector_store
    settings = get_settings()
    index_path = settings.faiss_index_path

    if os.path.exists(index_path):
        try:
            _vector_store = FAISS.load_local(
                index_path,
                _get_embeddings(),
                allow_dangerous_deserialization=True,
            )
            logger.info("Loaded FAISS index from %s", index_path)
        except Exception as exc:
            logger.warning(
                "Failed to load FAISS index from %s: %s — starting fresh.", index_path, exc
            )
            _vector_store = None
    else:
        logger.info("No existing FAISS index at %s — will create on first write.", index_path)
        _vector_store = None


def save_index() -> None:
    """
    Persist the current FAISS index to disk.
    Called at application shutdown and after each `add_memory` call.
    """
    global _vector_store
    if _vector_store is None:
        return
    settings = get_settings()
    index_path = settings.faiss_index_path
    os.makedirs(os.path.dirname(os.path.abspath(index_path)), exist_ok=True)
    try:
        _vector_store.save_local(index_path)
        logger.debug("FAISS index saved to %s", index_path)
    except Exception as exc:
        logger.error("Failed to save FAISS index: %s", exc)


def index_size() -> int:
    """Return the number of documents currently stored in the index."""
    if _vector_store is None:
        return 0
    try:
        return _vector_store.index.ntotal  # type: ignore[attr-defined]
    except Exception:
        return 0


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def add_memory(text: str, metadata: Optional[dict[str, Any]] = None) -> None:
    """
    Embed `text` and add it to the FAISS index together with `metadata`.
    Persists the index to disk after insertion.

    Args:
        text:     The text content to embed and store.
        metadata: Arbitrary key/value pairs attached to this memory
                  (e.g. session_id, agent, timestamp).
    """
    global _vector_store
    if not text.strip():
        return

    meta = metadata or {}
    embeddings = _get_embeddings()

    try:
        if _vector_store is None:
            _vector_store = FAISS.from_texts([text], embeddings, metadatas=[meta])
        else:
            _vector_store.add_texts([text], metadatas=[meta])

        save_index()
        memory_ops.labels(type="write", store="faiss").inc()
        logger.debug("Added memory to FAISS index. Total: %d", index_size())
    except Exception as exc:
        logger.error("Failed to add memory to FAISS: %s", exc)


def search_memory(query: str, top_k: int = 5) -> list[dict[str, Any]]:
    """
    Find the `top_k` most semantically similar memories to `query`.

    Returns:
        List of dicts with keys: ``content``, ``metadata``, ``score``.
        Empty list if the index is empty or the search fails.
    """
    if _vector_store is None:
        memory_ops.labels(type="read", store="faiss").inc()
        return []

    try:
        results = _vector_store.similarity_search_with_score(query, k=top_k)
        memory_ops.labels(type="read", store="faiss").inc()
        return [
            {
                "content": doc.page_content,
                "metadata": doc.metadata,
                "score": float(score),
            }
            for doc, score in results
        ]
    except Exception as exc:
        logger.error("FAISS search failed: %s", exc)
        memory_ops.labels(type="read", store="faiss").inc()
        return []
