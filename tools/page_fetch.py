"""HTTP page fetch and text extraction tool (httpx + trafilatura)."""

from __future__ import annotations

import re
from typing import Any

import httpx
import trafilatura

from tools.safety import sanitize_untrusted_web_content


class PageFetchError(RuntimeError):
    """Raised when fetching or extracting a web page fails."""


def _strip_html_fallback(html: str) -> str:
    no_script = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", html, flags=re.I | re.S)
    text = re.sub(r"<[^>]+>", " ", no_script)
    return re.sub(r"\s+", " ", text).strip()


async def page_fetch(url: str, max_chars: int = 5000) -> dict[str, Any]:
    """Fetch a web page via httpx, extract readable text via trafilatura, and sanitize."""
    cleaned_url = url.strip()
    if not (cleaned_url.startswith("http://") or cleaned_url.startswith("https://")):
        raise ValueError("URL must start with http:// or https://")

    headers = {
        "User-Agent": "ORION-Research-Agent/1.0 (+https://localhost/orion)"
    }
    try:
        async with httpx.AsyncClient(timeout=12.0, follow_redirects=True, headers=headers) as client:
            resp = await client.get(cleaned_url)
            resp.raise_for_status()
            html = resp.text
            final_url = str(resp.url)
    except Exception as exc:
        raise PageFetchError(f"Failed to fetch '{cleaned_url}': {exc}") from exc

    extracted = trafilatura.extract(html, include_links=False, include_comments=False) or ""
    if not extracted.strip():
        extracted = _strip_html_fallback(html)

    if not extracted.strip():
        raise PageFetchError(f"No readable text extracted from '{final_url}'.")

    wrapped_text, warnings = sanitize_untrusted_web_content(
        extracted,
        source=final_url,
        max_chars=max_chars,
    )
    return {
        "url": final_url,
        "content": wrapped_text,
        "char_count": len(extracted),
        "warnings": warnings,
    }
