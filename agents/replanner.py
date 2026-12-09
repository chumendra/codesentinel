"""Replanner agent: modifies the DAG upon tool errors, low critic scores, or contradictions."""

from __future__ import annotations

import json

from agents.base import EmitFn, invoke_structured_agent
from core.llm import BaseLLM
from core.schemas import ReplannerOutput, TaskRecord

REPLANNER_SYSTEM_PROMPT = """You are ORION's Replanner Agent.
You are triggered when a task fails, receives a Critic score < 0.6, or encounters contradictory sources.

Rules:
1. Write a clear `reason` explaining why the plan is changing.
2. If contradictory sources were detected, add a dedicated verification task (e.g., id `t_verify_...`) using `web_search` or `page_fetch` on an authoritative source to resolve the dispute.
3. If a tool failed, replace or adjust the failing task with an alternative approach (e.g., `page_fetch` on official documentation or `calculator`) and list obsolete pending task IDs in `remove_task_ids` if needed.
4. If any downstream pending task depends on a failed or replanned task, include an updated definition for that downstream task (with updated `depends_on` pointing to the new verification/recovery task) or list it in `remove_task_ids` so no pending task remains permanently blocked.
5. Ensure new task IDs are unique and `depends_on` references only valid existing or new task IDs.
5. Output ONLY valid JSON matching:
{
  "reason": "Clear explanation of the replan decision",
  "remove_task_ids": [],
  "tasks": [
    {
      "id": "t_recovery",
      "description": "...",
      "depends_on": [],
      "tool_hint": "page_fetch",
      "success_criteria": "..."
    }
  ]
}"""


class ReplannerAgent:
    """Adapts the task DAG dynamically in response to failures or contradictions."""

    def __init__(self, llm: BaseLLM) -> None:
        self.llm = llm

    async def run(
        self,
        goal: str,
        current_tasks: list[TaskRecord],
        failure_context: str,
        emit: EmitFn | None = None,
    ) -> ReplannerOutput:
        tasks_summary = [
            {
                "id": t.id,
                "description": t.description,
                "deps": t.deps,
                "status": t.status.value,
                "score": t.score,
            }
            for t in current_tasks
        ]
        user_prompt = (
            f"Goal:\n{goal}\n\n"
            f"Current Tasks:\n{json.dumps(tasks_summary, indent=2)}\n\n"
            f"Trigger / Failure Context:\n{failure_context}\n\n"
            "Produce the ReplannerOutput JSON."
        )
        return await invoke_structured_agent(
            llm=self.llm,
            system_prompt=REPLANNER_SYSTEM_PROMPT,
            user_prompt=user_prompt,
            schema=ReplannerOutput,
            agent_name="Replanner",
            emit=emit,
        )
