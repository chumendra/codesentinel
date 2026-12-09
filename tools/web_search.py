"""DuckDuckGo web search tool."""

from __future__ import annotations

import asyncio
from typing import Any

from tools.safety import sanitize_untrusted_web_content


class WebSearchError(RuntimeError):
    """Raised when web search fails."""


def _ddg_search_sync(query: str, max_results: int) -> list[dict[str, str]]:
    try:
        from ddgs import DDGS
    except ImportError:
        from duckduckgo_search import DDGS

    results: list[dict[str, str]] = []
    with DDGS() as ddgs:
        for item in ddgs.text(query, max_results=max_results):
            results.append(
                {
                    "title": str(item.get("title", "")),
                    "url": str(item.get("href", item.get("link", ""))),
                    "snippet": str(item.get("body", item.get("snippet", ""))),
                }
            )
    return results


async def web_search(query: str, max_results: int = 5) -> dict[str, Any]:
    """Search the web using DuckDuckGo and sanitize returned snippets."""
    cleaned_query = query.strip()
    if not cleaned_query:
        raise ValueError("Search query cannot be empty.")
    bounded_max = max(1, min(int(max_results), 10))

    try:
        raw_results = await asyncio.wait_for(
            asyncio.to_thread(_ddg_search_sync, cleaned_query, bounded_max),
            timeout=12.0,
        )
    except asyncio.TimeoutError as exc:
        raise WebSearchError(f"DuckDuckGo search timed out after 12s for '{cleaned_query}'.") from exc
    except Exception as exc:
        raise WebSearchError(f"DuckDuckGo search failed: {exc}") from exc

    if not raw_results:
        raise WebSearchError(f"DuckDuckGo returned no results for '{cleaned_query}'.")

    sanitized_results: list[dict[str, str]] = []
    all_warnings: list[str] = []
    for item in raw_results:
        url = str(item.get("url") or item.get("href") or "")
        raw_snippet = str(item.get("snippet") or item.get("body") or "")
        wrapped_snippet, warnings = sanitize_untrusted_web_content(
            raw_snippet,
            source=url or "duckduckgo",
            max_chars=1200,
        )
        all_warnings.extend(warnings)
        sanitized_results.append(
            {
                "title": str(item.get("title", "")),
                "url": url,
                "snippet": wrapped_snippet,
            }
        )

    return {
        "query": cleaned_query,
        "results": sanitized_results,
        "warnings": sorted(set(all_warnings)),
    }
