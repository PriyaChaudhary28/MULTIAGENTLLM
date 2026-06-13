"""
tests/test_memory.py
Unit tests for Redis short-term memory and FAISS long-term memory.
All external connections are fully mocked — no real Redis or OpenAI needed.
"""

import asyncio
import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest


# ---------------------------------------------------------------------------
# Redis Memory Tests
# ---------------------------------------------------------------------------


class TestRedisMemory:
    @pytest.fixture(autouse=True)
    def reset_module_state(self):
        """Reset the module-level Redis client and fallback dict between tests."""
        import memory.redis_memory as rm
        rm._redis_client = None
        rm._fallback.clear()
        yield
        rm._redis_client = None
        rm._fallback.clear()

    @pytest.mark.asyncio
    async def test_save_and_retrieve_context(self):
        """Save a value, retrieve it — should return the same value."""
        mock_client = AsyncMock()
        mock_client.ping = AsyncMock(return_value=True)
        mock_client.setex = AsyncMock()
        mock_client.get = AsyncMock(return_value=json.dumps({"answer": 42}))

        with patch("memory.redis_memory._get_client", return_value=mock_client):
            from memory.redis_memory import get_context, save_context

            await save_context("sess1", "data", {"answer": 42}, ttl=300)
            result = await get_context("sess1", "data")

        assert result == {"answer": 42}

    @pytest.mark.asyncio
    async def test_get_context_returns_none_for_missing_key(self):
        mock_client = AsyncMock()
        mock_client.get = AsyncMock(return_value=None)

        with patch("memory.redis_memory._get_client", return_value=mock_client):
            from memory.redis_memory import get_context

            result = await get_context("sess1", "nonexistent")

        assert result is None

    @pytest.mark.asyncio
    async def test_fallback_to_in_memory_when_redis_unavailable(self):
        """When Redis is down, operations fall back to an in-process dict."""
        with patch("memory.redis_memory._get_client", return_value=None):
            from memory.redis_memory import get_context, save_context

            await save_context("sess2", "key", "value")
            result = await get_context("sess2", "key")

        assert result == "value"

    @pytest.mark.asyncio
    async def test_clear_session_removes_all_keys(self):
        """clear_session should wipe all keys for the given session."""
        mock_client = AsyncMock()
        mock_client.keys = AsyncMock(return_value=["session:sess3:a", "session:sess3:b"])
        mock_client.delete = AsyncMock()

        with patch("memory.redis_memory._get_client", return_value=mock_client):
            from memory.redis_memory import clear_session

            await clear_session("sess3")

        mock_client.delete.assert_called_once()

    @pytest.mark.asyncio
    async def test_get_all_context_returns_full_session(self):
        mock_client = AsyncMock()
        mock_client.keys = AsyncMock(return_value=["session:sess4:a", "session:sess4:b"])
        mock_client.get = AsyncMock(side_effect=[json.dumps("val_a"), json.dumps("val_b")])

        with patch("memory.redis_memory._get_client", return_value=mock_client):
            from memory.redis_memory import get_all_context

            result = await get_all_context("sess4")

        assert "a" in result
        assert "b" in result


# ---------------------------------------------------------------------------
# FAISS Memory Tests
# ---------------------------------------------------------------------------


class TestFaissMemory:
    @pytest.fixture(autouse=True)
    def reset_vector_store(self):
        """Reset module-level vector store between tests."""
        import memory.faiss_memory as fm
        fm._vector_store = None
        yield
        fm._vector_store = None

    @patch("memory.faiss_memory.FAISS")
    @patch("memory.faiss_memory._get_embeddings")
    def test_add_memory_creates_new_index(self, mock_embeddings, mock_faiss_cls):
        mock_store = MagicMock()
        mock_faiss_cls.from_texts.return_value = mock_store
        mock_store.save_local = MagicMock()

        from memory.faiss_memory import add_memory

        add_memory("Test memory about sorting algorithms", metadata={"session": "s1"})

        mock_faiss_cls.from_texts.assert_called_once()

    @patch("memory.faiss_memory.FAISS")
    @patch("memory.faiss_memory._get_embeddings")
    def test_add_memory_appends_to_existing_index(self, mock_embeddings, mock_faiss_cls):
        import memory.faiss_memory as fm

        mock_store = MagicMock()
        mock_store.index = MagicMock()
        mock_store.index.ntotal = 1
        mock_store.add_texts = MagicMock()
        mock_store.save_local = MagicMock()
        fm._vector_store = mock_store

        from memory.faiss_memory import add_memory

        add_memory("Another memory", metadata={})

        mock_store.add_texts.assert_called_once()
        mock_faiss_cls.from_texts.assert_not_called()

    def test_search_memory_returns_empty_when_no_index(self):
        import memory.faiss_memory as fm
        fm._vector_store = None

        from memory.faiss_memory import search_memory

        results = search_memory("find something")
        assert results == []

    @patch("memory.faiss_memory._get_embeddings")
    def test_search_memory_returns_results(self, mock_embeddings):
        import memory.faiss_memory as fm
        from langchain_core.documents import Document

        mock_store = MagicMock()
        doc = Document(page_content="Sorting algorithms in Python", metadata={"session": "s1"})
        mock_store.similarity_search_with_score.return_value = [(doc, 0.12)]
        fm._vector_store = mock_store

        from memory.faiss_memory import search_memory

        results = search_memory("Python sort", top_k=3)

        assert len(results) == 1
        assert results[0]["content"] == "Sorting algorithms in Python"
        assert "score" in results[0]

    def test_load_index_creates_fresh_when_not_found(self, tmp_path):
        import memory.faiss_memory as fm
        fm._vector_store = None

        with patch("memory.faiss_memory.get_settings") as mock_cfg:
            settings = MagicMock()
            settings.faiss_index_path = str(tmp_path / "nonexistent_index")
            mock_cfg.return_value = settings

            from memory.faiss_memory import load_index

            load_index()  # Should not raise
            # No index created yet (created lazily on first add_memory)
            assert fm._vector_store is None
