"""
memory/redis_memory.py
Short-term session memory backed by Redis.
Falls back to an in-memory dict when Redis is unavailable so the system
can still run end-to-end during development / testing.
"""

import json
import logging
from typing import Any, Optional

import redis.asyncio as aioredis

from config.config import get_settings
from monitoring.metrics import memory_ops

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# In-memory fallback store (used when Redis is unreachable)
# ---------------------------------------------------------------------------
_fallback: dict[str, dict[str, Any]] = {}


def _fallback_key(session_id: str, key: str) -> str:
    return f"{session_id}::{key}"


# ---------------------------------------------------------------------------
# Redis client (lazy-initialised, one per process)
# ---------------------------------------------------------------------------
_redis_client: Optional[aioredis.Redis] = None


async def _get_client() -> Optional[aioredis.Redis]:
    """Return a connected Redis client, or None if Redis is unreachable."""
    global _redis_client
    if _redis_client is not None:
        try:
            await _redis_client.ping()
            return _redis_client
        except Exception:
            _redis_client = None

    settings = get_settings()
    try:
        client = aioredis.from_url(
            settings.redis_url,
            encoding="utf-8",
            decode_responses=True,
            socket_connect_timeout=2,
            socket_timeout=2,
        )
        await client.ping()
        _redis_client = client
        return _redis_client
    except Exception as exc:
        logger.warning("Redis unavailable, using in-memory fallback: %s", exc)
        return None


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


async def save_context(
    session_id: str,
    key: str,
    value: Any,
    ttl: int = 3600,
) -> None:
    """
    Persist a value under (session_id, key) with a TTL (seconds).
    Serialises to JSON so complex objects are stored correctly.
    """
    serialised = json.dumps(value)
    redis_key = f"session:{session_id}:{key}"

    client = await _get_client()
    if client:
        try:
            await client.setex(redis_key, ttl, serialised)
            memory_ops.labels(type="write", store="redis").inc()
            return
        except Exception as exc:
            logger.warning("Redis write failed, falling back: %s", exc)

    # Fallback path
    _fallback[_fallback_key(session_id, key)] = value
    memory_ops.labels(type="write", store="redis").inc()


async def get_context(session_id: str, key: str) -> Optional[Any]:
    """
    Retrieve a value stored under (session_id, key).
    Returns None if key does not exist.
    """
    redis_key = f"session:{session_id}:{key}"

    client = await _get_client()
    if client:
        try:
            raw = await client.get(redis_key)
            memory_ops.labels(type="read", store="redis").inc()
            return json.loads(raw) if raw is not None else None
        except Exception as exc:
            logger.warning("Redis read failed, falling back: %s", exc)

    # Fallback path
    memory_ops.labels(type="read", store="redis").inc()
    return _fallback.get(_fallback_key(session_id, key))


async def get_all_context(session_id: str) -> dict[str, Any]:
    """
    Return all key/value pairs stored for a session.
    """
    prefix = f"session:{session_id}:"

    client = await _get_client()
    if client:
        try:
            keys = await client.keys(f"{prefix}*")
            result: dict[str, Any] = {}
            for full_key in keys:
                raw = await client.get(full_key)
                short_key = full_key[len(prefix):]
                result[short_key] = json.loads(raw) if raw is not None else None
            memory_ops.labels(type="read", store="redis").inc()
            return result
        except Exception as exc:
            logger.warning("Redis scan failed, falling back: %s", exc)

    # Fallback path
    prefix_fb = f"{session_id}::"
    memory_ops.labels(type="read", store="redis").inc()
    return {
        k[len(prefix_fb):]: v
        for k, v in _fallback.items()
        if k.startswith(prefix_fb)
    }


async def clear_session(session_id: str) -> None:
    """Delete all data associated with a session."""
    prefix = f"session:{session_id}:"

    client = await _get_client()
    if client:
        try:
            keys = await client.keys(f"{prefix}*")
            if keys:
                await client.delete(*keys)
            return
        except Exception as exc:
            logger.warning("Redis delete failed, falling back: %s", exc)

    # Fallback path
    prefix_fb = f"{session_id}::"
    for k in list(_fallback.keys()):
        if k.startswith(prefix_fb):
            del _fallback[k]
