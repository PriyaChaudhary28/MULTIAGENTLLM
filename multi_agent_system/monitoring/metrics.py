"""
monitoring/metrics.py
Prometheus metrics definitions for the entire Multi-Agent system.
Exposes a /metrics HTTP endpoint on METRICS_PORT via a background thread.
"""

import threading

from prometheus_client import Counter, Gauge, Histogram, start_http_server

from config.config import get_settings

# ---------------------------------------------------------------------------
# Metric definitions
# ---------------------------------------------------------------------------

# How long each agent takes to execute (seconds)
agent_latency = Histogram(
    "agent_latency_seconds",
    "Time spent executing each agent",
    labelnames=["agent"],
    buckets=(0.1, 0.5, 1.0, 2.5, 5.0, 10.0, 30.0, 60.0, 120.0),
)

# Total tokens consumed per agent (cumulative counter)
agent_tokens = Counter(
    "agent_tokens_used_total",
    "Total LLM tokens consumed per agent",
    labelnames=["agent"],
)

# Total pipeline runs, labelled by final status (approved / failed)
pipeline_runs = Counter(
    "pipeline_runs_total",
    "Total number of pipeline executions",
    labelnames=["status"],
)

# Number of currently open WebSocket connections
active_websockets = Gauge(
    "active_websocket_connections",
    "Number of active WebSocket connections",
)

# Self-correction iterations per pipeline run
correction_loops = Histogram(
    "self_correction_loops",
    "Number of self-correction iterations needed",
    labelnames=["agent"],
    buckets=(0, 1, 2, 3, 4, 5),
)

# Redis and FAISS memory operations (read / write)
memory_ops = Counter(
    "memory_operations_total",
    "Total memory read/write operations",
    labelnames=["type", "store"],  # type: read|write, store: redis|faiss
)

# ---------------------------------------------------------------------------
# Server startup
# ---------------------------------------------------------------------------

_metrics_server_started = False
_lock = threading.Lock()


def start_metrics_server() -> None:
    """
    Start the Prometheus metrics HTTP server on METRICS_PORT.
    Safe to call multiple times — only starts once.
    """
    global _metrics_server_started
    with _lock:
        if _metrics_server_started:
            return
        settings = get_settings()
        start_http_server(settings.metrics_port)
        _metrics_server_started = True
