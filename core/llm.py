"""LLM abstraction layer supporting Gemini (google-genai) and MockLLM."""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from abc import ABC, abstractmethod
from collections.abc import Callable
from typing import Any

from pydantic import BaseModel

logger = logging.getLogger("orion.llm")


class LLMCallBudgetExceeded(RuntimeError):
    """Raised when a run exceeds the hard LLM call limit."""


class LLMError(RuntimeError):
    """Raised when the underlying LLM provider fails."""


class BaseLLM(ABC):
    """Abstract interface for language model providers."""

    @abstractmethod
    async def generate(
        self,
        system_prompt: str,
        user_prompt: str,
        response_schema: type[BaseModel] | None = None,
    ) -> str:
        """Generate text (or JSON string when response_schema is given)."""


class GeminiLLM(BaseLLM):
    """Gemini API adapter powered by the official google-genai SDK."""

    def __init__(self, api_key: str, model_name: str = "gemini-3.5-flash-lite") -> None:
        if not api_key:
            raise ValueError("GEMINI_API_KEY is required to initialize GeminiLLM.")
        from google import genai  # local import so MockLLM tests work without network

        self._client = genai.Client(api_key=api_key)
        self.model_name = model_name

    async def generate(
        self,
        system_prompt: str,
        user_prompt: str,
        response_schema: type[BaseModel] | None = None,
    ) -> str:
        from google.genai import types

        def _call() -> str:
            config_kwargs: dict[str, Any] = {
                "system_instruction": system_prompt,
                "temperature": 0.2,
            }
            if response_schema is not None:
                config_kwargs["response_mime_type"] = "application/json"
            config = types.GenerateContentConfig(**config_kwargs)
            response = self._client.models.generate_content(
                model=self.model_name,
                contents=user_prompt,
                config=config,
            )
            text = getattr(response, "text", None)
            if not text:
                raise LLMError("Gemini returned an empty response.")
            return text

        max_rate_retries = 3
        for attempt in range(max_rate_retries + 1):
            try:
                return await asyncio.to_thread(_call)
            except Exception as exc:
                if isinstance(exc, LLMError):
                    raise
                msg = str(exc)
                is_transient = (
                    "429" in msg
                    or "RESOURCE_EXHAUSTED" in msg
                    or "503" in msg
                    or "UNAVAILABLE" in msg
                )
                if is_transient and attempt < max_rate_retries:
                    match = re.search(r"retry in (\d+(?:\.\d+)?)s", msg, flags=re.I)
                    wait_s = float(match.group(1)) + 1.0 if match else 5.0 * (2**attempt)
                    wait_s = min(max(wait_s, 3.0), 35.0)
                    logger.warning(
                        "Gemini rate-limited (429); sleeping %.1fs before retry %d/%d",
                        wait_s,
                        attempt + 1,
                        max_rate_retries,
                    )
                    await asyncio.sleep(wait_s)
                    continue
                raise LLMError(f"Gemini API error: {exc}") from exc
        raise LLMError("Gemini API error: exhausted rate-limit retries.")


class MockLLM(BaseLLM):
    """Deterministic mock LLM for testing and offline simulation."""

    def __init__(
        self,
        responses: list[str] | None = None,
        handler: Callable[[str, str, type[BaseModel] | None], str] | None = None,
    ) -> None:
        self._responses = list(responses or [])
        self._handler = handler
        self.calls: list[dict[str, Any]] = []

    async def generate(
        self,
        system_prompt: str,
        user_prompt: str,
        response_schema: type[BaseModel] | None = None,
    ) -> str:
        self.calls.append(
            {
                "system_prompt": system_prompt,
                "user_prompt": user_prompt,
                "response_schema": response_schema.__name__ if response_schema else None,
            }
        )
        if self._handler is not None:
            return self._handler(system_prompt, user_prompt, response_schema)
        if self._responses:
            return self._responses.pop(0)
        return self._default_response(system_prompt, user_prompt, response_schema)

    def _default_response(
        self,
        system_prompt: str,
        user_prompt: str,
        response_schema: type[BaseModel] | None,
    ) -> str:
        name = response_schema.__name__ if response_schema else ""
        if name == "PlannerOutput":
            return json.dumps(
                {
                    "reasoning": "Split research goal into gathering and synthesis steps.",
                    "tasks": [
                        {
                            "id": "t1",
                            "description": "Search for authoritative overview and features.",
                            "depends_on": [],
                            "tool_hint": "web_search",
                            "success_criteria": "Contains concrete factual findings with sources.",
                        },
                        {
                            "id": "t2",
                            "description": "Compare options and summarize trade-offs.",
                            "depends_on": ["t1"],
                            "tool_hint": "calculator",
                            "success_criteria": "Produces structured comparison using prior task output.",
                        },
                    ],
                }
            )
        if name == "ExecutorPlanStep":
            return json.dumps(
                {
                    "reasoning": "Use web_search to collect current information.",
                    "tool": "web_search",
                    "args": {"query": user_prompt[:80]},
                }
            )
        if name == "ExecutorOutput":
            return json.dumps(
                {
                    "reasoning": "Synthesized evidence from tool outputs.",
                    "result": "Collected verified details with clear trade-offs and beginner guidance.",
                    "sources": ["https://example.org/docs"],
                    "confidence": 0.9,
                    "tool_calls": [],
                }
            )
        if name == "CriticOutput":
            return json.dumps(
                {
                    "reasoning": "Result satisfies success criteria with supporting evidence.",
                    "score": 0.9,
                    "issues": [],
                    "verdict": "pass",
                    "contradiction_detected": False,
                }
            )
        if name == "ReplannerOutput":
            return json.dumps(
                {
                    "reason": "Added a targeted verification task to resolve earlier issue.",
                    "remove_task_ids": [],
                    "tasks": [
                        {
                            "id": "t_verify",
                            "description": "Verify disputed claim via authoritative source.",
                            "depends_on": [],
                            "tool_hint": "web_search",
                            "success_criteria": "Resolves contradiction with cited source.",
                        }
                    ],
                }
            )
        if name == "WriterOutput":
            return json.dumps(
                {
                    "reasoning": "Compiled verified task results into a structured Markdown report.",
                    "title": "ORION Research Report",
                    "report_markdown": "# ORION Research Report\n\n## Summary\nVerified findings [1].\n\n## Sources\n- [1] https://example.org/docs",
                    "citations": ["https://example.org/docs"],
                }
            )
        return json.dumps({"ok": True})


class BudgetedLLM(BaseLLM):
    """Wraps any BaseLLM to enforce the per-run hard LLM call budget."""

    def __init__(self, inner: BaseLLM, max_calls: int = 25) -> None:
        self.inner = inner
        self.max_calls = max_calls
        self.call_count = 0
        self.total_latency_ms = 0
        self._lock = asyncio.Lock()

    @property
    def remaining(self) -> int:
        return max(0, self.max_calls - self.call_count)

    async def generate(
        self,
        system_prompt: str,
        user_prompt: str,
        response_schema: type[BaseModel] | None = None,
    ) -> str:
        async with self._lock:
            if self.call_count >= self.max_calls:
                raise LLMCallBudgetExceeded(
                    f"Hard limit of {self.max_calls} LLM calls per run reached."
                )
            self.call_count += 1
        start = time.perf_counter()
        try:
            return await self.inner.generate(system_prompt, user_prompt, response_schema)
        finally:
            self.total_latency_ms += int((time.perf_counter() - start) * 1000)
