"""Critic agent: evaluates task outputs against success criteria and flags contradictions."""

from __future__ import annotations

import json

from agents.base import EmitFn, invoke_structured_agent
from core.llm import BaseLLM
from core.schemas import CriticOutput, ExecutorOutput, TaskRecord

CRITIC_SYSTEM_PROMPT = """You are ORION's Critic Agent.
Evaluate an Executor's result against the task's success criteria.

Scoring rubric:
- 0.8 - 1.0: Accurate, complete, cited, directly satisfies success criteria -> verdict: "pass"
- 0.6 - 0.79: Acceptable with minor gaps -> verdict: "pass"
- 0.35 - 0.59: Incomplete, missing sources, or weak -> verdict: "retry"
- 0.0 - 0.34 or TOOL_FAILURE: Failed or fundamentally flawed -> verdict: "replan"

Contradiction rule:
If the result mentions two sources that directly disagree on key facts/numbers/recommendations,
set `contradiction_detected: true`, include the contradiction in `issues`, set `score` < 0.6, and set `verdict: "replan"`.

Output ONLY valid JSON matching:
{
  "reasoning": "Specific assessment against success criteria",
  "score": 0.85,
  "issues": [],
  "verdict": "pass | retry | replan",
  "contradiction_detected": false
}"""


class CriticAgent:
    """Verifies each task output against success criteria and detects contradictions."""

    def __init__(self, llm: BaseLLM) -> None:
        self.llm = llm

    async def run(
        self,
        task: TaskRecord,
        execution: ExecutorOutput,
        emit: EmitFn | None = None,
    ) -> CriticOutput:
        user_prompt = (
            f"Task ID: {task.id}\n"
            f"Task Description: {task.description}\n"
            f"Success Criteria: {task.success_criteria}\n\n"
            f"Executor Result:\n{execution.result}\n\n"
            f"Sources: {json.dumps(execution.sources)}\n"
            f"Executor Confidence: {execution.confidence}\n"
            f"Tool Calls: {json.dumps([tc.model_dump() for tc in execution.tool_calls])}\n\n"
            "Evaluate and output CriticOutput JSON."
        )
        return await invoke_structured_agent(
            llm=self.llm,
            system_prompt=CRITIC_SYSTEM_PROMPT,
            user_prompt=user_prompt,
            schema=CriticOutput,
            agent_name="Critic",
            emit=emit,
        )
