"""Planner agent: decomposes a user goal + past lessons into a task DAG."""

from __future__ import annotations

from agents.base import EmitFn, invoke_structured_agent
from core.llm import BaseLLM
from core.schemas import LessonRecord, PlannerOutput

PLANNER_SYSTEM_PROMPT = """You are ORION's Planner Agent.
Your job is to decompose the user's goal into an actionable Directed Acyclic Graph (DAG) of 2 to 6 concise tasks.

Available tool hints:
- web_search: search DuckDuckGo for current facts, comparisons, documentation
- page_fetch: fetch and read a specific http/https URL
- calculator: perform exact arithmetic or quantitative comparisons
- file_read / file_write: read or write files inside /workspace

Rules:
1. Independent research tasks MUST have empty `depends_on: []` so ORION can execute them in parallel.
2. Synthesis or comparison tasks MUST list the task IDs they depend on in `depends_on`.
3. Each task needs specific, verifiable `success_criteria`.
4. Incorporate relevant past lessons if provided.
5. Output ONLY valid JSON matching:
{
  "reasoning": "Why this task breakdown and dependency structure was chosen",
  "tasks": [
    {
      "id": "t1",
      "description": "...",
      "depends_on": [],
      "tool_hint": "web_search",
      "success_criteria": "..."
    }
  ]
}"""


class PlannerAgent:
    """Decomposes a high-level goal into a dependency-aware task DAG."""

    def __init__(self, llm: BaseLLM) -> None:
        self.llm = llm

    async def run(
        self,
        goal: str,
        lessons: list[LessonRecord] | None = None,
        emit: EmitFn | None = None,
    ) -> PlannerOutput:
        lessons_block = "None"
        if lessons:
            lessons_block = "\n".join(
                f"- [{l.keywords}] {l.lesson}" for l in lessons
            )
        user_prompt = (
            f"Goal:\n{goal}\n\n"
            f"Relevant lessons from past runs:\n{lessons_block}\n\n"
            "Create the task DAG JSON now."
        )
        return await invoke_structured_agent(
            llm=self.llm,
            system_prompt=PLANNER_SYSTEM_PROMPT,
            user_prompt=user_prompt,
            schema=PlannerOutput,
            agent_name="Planner",
            emit=emit,
        )
