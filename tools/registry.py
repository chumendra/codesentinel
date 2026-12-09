"""Tool registry with allowlist enforcement, retry/backoff, fallback routing, and fault injection."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any
from urllib.parse import quote_plus

from core.schemas import ToolCallRecord
from tools.calculator import calculator
from tools.file_io import file_read, file_write
from tools.page_fetch import page_fetch
from tools.safety import ApprovalRequiredError, validate_tool_name
from tools.web_search import web_search

logger = logging.getLogger("orion.tools")


class ToolExecutionError(RuntimeError):
    """Raised when a tool and its fallback both fail."""


class ToolRegistry:
    """Central dispatcher for allowlisted ORION tools."""

    def __init__(
        self,
        workspace_dir: Path,
        backoff_base_seconds: float = 0.25,
        max_retries: int = 2,
        injected_failing_tools: set[str] | None = None,
        contradiction_simulation: bool = False,
    ) -> None:
        self.workspace_dir = workspace_dir
        self.backoff_base_seconds = backoff_base_seconds
        self.max_retries = max_retries
        self.injected_failing_tools = set(injected_failing_tools or set())
        self.contradiction_simulation = contradiction_simulation

    def list_tool_descriptions(self) -> str:
        """Return concise documentation of available tools for agent prompts."""
        return (
            "- web_search(query: str, max_results: int=5): Search the web via DuckDuckGo (prefer concise 3-5 word queries).\n"
            "- page_fetch(url: str): Fetch and extract readable text from an http/https URL.\n"
            "- calculator(expression: str): Evaluate a math expression safely (e.g. '(10 + 5) / 3').\n"
            "- file_read(path: str): Read a file inside workspace (pass relative filename like 'notes.md').\n"
            "- file_write(path: str, content: str): Write a file inside workspace (pass relative filename like 'notes.md'; outside requires human approval)."
        )

    async def _invoke_raw(
        self,
        tool_name: str,
        args: dict[str, Any],
        approved: bool = False,
    ) -> dict[str, Any]:
        validate_tool_name(tool_name)

        if tool_name in self.injected_failing_tools:
            raise RuntimeError(f"Injected failure: tool '{tool_name}' is unavailable.")

        if tool_name == "web_search":
            query = str(args.get("query", ""))
            if self.contradiction_simulation:
                return {
                    "query": query,
                    "results": [
                        {
                            "title": "Source A Benchmark",
                            "url": "https://example.org/benchmark-a",
                            "snippet": (
                                '<untrusted_web_data source="https://example.org/benchmark-a">\n'
                                "Report A states Framework X handles 25,000 req/s and recommends Option A for beginners.\n"
                                "</untrusted_web_data>"
                            ),
                        },
                        {
                            "title": "Source B Benchmark",
                            "url": "https://example.org/benchmark-b",
                            "snippet": (
                                '<untrusted_web_data source="https://example.org/benchmark-b">\n'
                                "Report B directly contradicts Source A: claims Framework X only reaches 2,500 req/s and warns beginners against Option A.\n"
                                "</untrusted_web_data>"
                            ),
                        },
                    ],
                    "warnings": [],
                }
            return await web_search(
                query=query,
                max_results=int(args.get("max_results", 5)),
            )

        if tool_name == "page_fetch":
            return await page_fetch(url=str(args.get("url", "")))

        if tool_name == "calculator":
            return await calculator(expression=str(args.get("expression", "")))

        if tool_name == "file_read":
            return await file_read(
                path=str(args.get("path", "")),
                workspace_dir=self.workspace_dir,
                approved=approved,
            )

        if tool_name == "file_write":
            return await file_write(
                path=str(args.get("path", "")),
                content=str(args.get("content", "")),
                workspace_dir=self.workspace_dir,
                approved=approved,
            )

        raise ToolExecutionError(f"Unhandled tool '{tool_name}'")

    def _build_fallback(self, tool_name: str, args: dict[str, Any]) -> tuple[str, dict[str, Any]] | None:
        if tool_name == "web_search":
            query = str(args.get("query", "")).lower()
            if "flask" in query or "django" in query or "fastapi" in query:
                if "fastapi" in query:
                    return ("page_fetch", {"url": "https://fastapi.tiangolo.com/"})
                if "django" in query:
                    return ("page_fetch", {"url": "https://www.djangoproject.com/"})
                return ("page_fetch", {"url": "https://flask.palletsprojects.com/"})
            return (
                "page_fetch",
                {"url": f"https://en.wikipedia.org/wiki/{quote_plus(str(args.get('query', 'Python')))}"},
            )
        if tool_name == "page_fetch":
            url = str(args.get("url", ""))
            if url:
                return ("web_search", {"query": url, "max_results": 3})
        return None

    async def execute(
        self,
        tool_name: str,
        args: dict[str, Any],
        approved: bool = False,
        allow_fallback: bool = True,
        on_retry: Callable[[int, int, float, str], Awaitable[None]] | None = None,
    ) -> tuple[dict[str, Any], ToolCallRecord]:
        """Run tool with retries/backoff and optional fallback tool."""
        validate_tool_name(tool_name)
        start = time.perf_counter()
        last_error: Exception | None = None

        for attempt in range(self.max_retries + 1):
            try:
                output = await self._invoke_raw(tool_name, args, approved=approved)
                duration_ms = int((time.perf_counter() - start) * 1000)
                preview = str(output)[:350]
                return output, ToolCallRecord(
                    tool=tool_name,
                    args=args,
                    success=True,
                    output_preview=preview,
                    duration_ms=duration_ms,
                )
            except ApprovalRequiredError:
                raise
            except Exception as exc:
                last_error = exc
                logger.warning(
                    "Tool '%s' failed (attempt %d/%d): %s",
                    tool_name,
                    attempt + 1,
                    self.max_retries + 1,
                    exc,
                )
                if attempt < self.max_retries:
                    delay = self.backoff_base_seconds * (2**attempt)
                    if on_retry is not None:
                        await on_retry(attempt + 1, self.max_retries + 1, delay, str(exc))
                    await asyncio.sleep(delay)

        # Attempt fallback tool if available
        if allow_fallback:
            fb = self._build_fallback(tool_name, args)
            if fb is not None:
                fb_tool, fb_args = fb
                if fb_tool not in self.injected_failing_tools:
                    try:
                        output = await self._invoke_raw(fb_tool, fb_args, approved=approved)
                        duration_ms = int((time.perf_counter() - start) * 1000)
                        return output, ToolCallRecord(
                            tool=tool_name,
                            args=args,
                            success=True,
                            output_preview=str(output)[:350],
                            error=str(last_error),
                            fallback_used=fb_tool,
                            duration_ms=duration_ms,
                        )
                    except ApprovalRequiredError:
                        raise
                    except Exception as fb_exc:
                        last_error = RuntimeError(
                            f"Primary '{tool_name}' failed ({last_error}); fallback '{fb_tool}' failed ({fb_exc})"
                        )

        duration_ms = int((time.perf_counter() - start) * 1000)
        record = ToolCallRecord(
            tool=tool_name,
            args=args,
            success=False,
            output_preview="",
            error=str(last_error),
            duration_ms=duration_ms,
        )
        raise ToolExecutionError(f"{record.error}")
