"""Writer agent: synthesizes verified task outputs into a cited Markdown report."""

from __future__ import annotations

import json

from agents.base import EmitFn, invoke_structured_agent
from core.llm import BaseLLM
from core.schemas import TaskRecord, WriterOutput

WRITER_SYSTEM_PROMPT = """You are ORION's Writer Agent.
Synthesize all verified task findings into a clear, executive-ready Markdown report with inline citations like [1], [2] and a `## Sources` section at the end.

Rules:
1. Base claims strictly on the provided task findings and sources.
2. Include a clear recommendation when the goal asks for one.
3. If `partial` is true or `concise_mode` is true, state clearly that it is a concise/partial report due to budget/time guardrails and summarize the verified findings cleanly.
4. Output ONLY valid JSON matching:
{
  "reasoning": "How the report was structured and verified",
  "title": "Report title",
  "report_markdown": "# Title\\n\\n...",
  "citations": ["https://..."]
}"""


class WriterAgent:
    """Produces the final cited Markdown deliverable."""

    def __init__(self, llm: BaseLLM) -> None:
        self.llm = llm

    async def run(
        self,
        goal: str,
        tasks: list[TaskRecord],
        concise_mode: bool = False,
        partial: bool = False,
        emit: EmitFn | None = None,
    ) -> WriterOutput:
        findings = [
            {
                "id": t.id,
                "description": t.description,
                "status": t.status.value,
                "score": t.score,
                "result": t.result or "No result available.",
                "sources": t.sources,
            }
            for t in tasks
        ]
        user_prompt = (
            f"Goal:\n{goal}\n\n"
            f"Concise Mode: {concise_mode}\n"
            f"Partial Report: {partial}\n\n"
            f"Task Findings:\n{json.dumps(findings, indent=2)}\n\n"
            "Generate the final WriterOutput JSON."
        )
        return await invoke_structured_agent(
            llm=self.llm,
            system_prompt=WRITER_SYSTEM_PROMPT,
            user_prompt=user_prompt,
            schema=WriterOutput,
            agent_name="Writer",
            emit=emit,
        )
