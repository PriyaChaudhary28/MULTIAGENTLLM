"""
tools/web_search_tool.py
DuckDuckGo-based web search — no API key required.
Exposed as a LangChain @tool so agents can call it directly.
"""

import logging
from typing import Any

from langchain_core.tools import tool

logger = logging.getLogger(__name__)


@tool
def web_search(query: str, max_results: int = 5) -> list[dict[str, str]]:
    """
    Search the web using DuckDuckGo and return structured results.

    Args:
        query:       The search query string.
        max_results: Maximum number of results to return (default 5).

    Returns:
        List of dicts, each with keys: ``title``, ``url``, ``snippet``.
        Returns an empty list on error rather than raising.
    """
    try:
        from duckduckgo_search import DDGS  # type: ignore[import-untyped]
    except ImportError:
        logger.error("duckduckgo-search is not installed. Run: pip install duckduckgo-search")
        return []

    results: list[dict[str, str]] = []
    try:
        with DDGS() as ddgs:
            for item in ddgs.text(query, max_results=max_results):
                results.append(
                    {
                        "title": item.get("title", ""),
                        "url": item.get("href", ""),
                        "snippet": item.get("body", ""),
                    }
                )
    except Exception as exc:
        # DuckDuckGo may rate-limit; return what we have rather than failing
        logger.warning("DuckDuckGo search error for query '%s': %s", query, exc)

    return results


def format_search_results(results: list[dict[str, Any]]) -> str:
    """
    Convert a list of search result dicts into a human-readable string
    suitable for injection into an LLM prompt.
    """
    if not results:
        return "No search results found."

    lines: list[str] = []
    for i, r in enumerate(results, start=1):
        lines.append(f"[{i}] {r.get('title', 'No title')}")
        lines.append(f"    URL: {r.get('url', '')}")
        lines.append(f"    {r.get('snippet', '')}")
        lines.append("")
    return "\n".join(lines)
