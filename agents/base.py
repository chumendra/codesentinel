"""Shared structured agent invocation with Pydantic validation and 1-shot JSON auto-repair."""

from __future__ import annotations

import logging
import re
from collections.abc import Awaitable, Callable
from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError

from core.llm import BaseLLM

logger = logging.getLogger("orion.agents")

T = TypeVar("T", bound=BaseModel)

EmitFn = Callable[[str, str, str, dict[str, Any]], Awaitable[Any]]


class AgentOutputError(RuntimeError):
    """Raised when an agent output remains invalid even after one JSON auto-repair."""


def extract_json_text(raw: str) -> str:
    """Strip markdown fences or surrounding prose to isolate a JSON object."""
    text = raw.strip()
    fence_match = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, flags=re.S)
    if fence_match:
        return fence_match.group(1).strip()
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end != -1 and end > start:
        return text[start : end + 1]
    return text


async def invoke_structured_agent(
    llm: BaseLLM,
    system_prompt: str,
    user_prompt: str,
    schema: type[T],
    agent_name: str,
    emit: EmitFn | None = None,
) -> T:
    """Call LLM, validate JSON with Pydantic, and auto-repair once on invalid JSON."""
    raw = await llm.generate(system_prompt, user_prompt, response_schema=schema)
    candidate = extract_json_text(raw)
    try:
        return schema.model_validate_json(candidate)
    except (ValidationError, ValueError) as first_err:
        logger.warning("%s produced invalid JSON; attempting 1-shot repair: %s", agent_name, first_err)
        if emit is not None:
            await emit(
                agent_name,
                "json_auto_repair",
                f"{agent_name} output failed Pydantic validation; attempting single auto-repair.",
                {"error": str(first_err)[:400]},
            )
        repair_system = (
            "You are a JSON repair assistant. Fix the malformed output so it strictly conforms "
            f"to the {schema.__name__} JSON schema. Return ONLY valid JSON."
        )
        repair_user = (
            f"Validation error:\n{first_err}\n\n"
            f"Schema fields:\n{schema.model_json_schema()}\n\n"
            f"Invalid output:\n{raw}"
        )
        repaired_raw = await llm.generate(repair_system, repair_user, response_schema=schema)
        repaired_candidate = extract_json_text(repaired_raw)
        try:
            return schema.model_validate_json(repaired_candidate)
        except (ValidationError, ValueError) as second_err:
            raise AgentOutputError(
                f"{agent_name} failed schema validation after auto-repair: {second_err}"
            ) from second_err
