"""Unit tests for all 5 specialist agents and JSON auto-repair."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

from agents.base import AgentOutputError, invoke_structured_agent
from agents.critic import CriticAgent
from agents.executor import ExecutorAgent
from agents.planner import PlannerAgent
from agents.replanner import ReplannerAgent
from agents.writer import WriterAgent
from core.llm import MockLLM
from core.schemas import (
    CriticOutput,
    ExecutorOutput,
    LessonRecord,
    PlannerOutput,
    TaskRecord,
    TaskStatus,
    Verdict,
)
from tools.registry import ToolRegistry


@pytest.mark.asyncio
async def test_json_auto_repair_once_and_failure() -> None:
    bad_then_good = MockLLM(
        responses=[
            '{"reasoning": "broken", "score": "not_a_float"}',
            json.dumps(
                {
                    "reasoning": "Repaired output",
                    "score": 0.88,
                    "issues": [],
                    "verdict": "pass",
                    "contradiction_detected": False,
                }
            ),
        ]
    )
    events: list[str] = []

    async def emit(agent: str, ev_type: str, reason: str, payload: dict) -> None:
        events.append(ev_type)

    out = await invoke_structured_agent(
        bad_then_good,
        "sys",
        "usr",
        CriticOutput,
        "Critic",
        emit=emit,
    )
    assert out.score == 0.88
    assert "json_auto_repair" in events

    always_bad = MockLLM(responses=["not json", "still not json"])
    with pytest.raises(AgentOutputError):
        await invoke_structured_agent(always_bad, "sys", "usr", CriticOutput, "Critic")


@pytest.mark.asyncio
async def test_planner_agent_uses_lessons() -> None:
    llm = MockLLM()
    planner = PlannerAgent(llm)
    lessons = [LessonRecord(id=1, keywords="flask, django", lesson="Check beginner learning curve", created_at="now")]
    plan = await planner.run("Compare Flask and Django", lessons=lessons)
    assert isinstance(plan, PlannerOutput)
    assert len(plan.tasks) >= 2
    assert "Check beginner learning curve" in llm.calls[0]["user_prompt"]


@pytest.mark.asyncio
async def test_executor_agent_runs_tool_and_synthesizes(tmp_path: Path) -> None:
    ws = tmp_path / "workspace"
    ws.mkdir()
    registry = ToolRegistry(workspace_dir=ws, backoff_base_seconds=0.01)
    llm = MockLLM(
        responses=[
            json.dumps({"reasoning": "Compute metric", "tool": "calculator", "args": {"expression": "10 + 5"}}),
            json.dumps(
                {
                    "reasoning": "Calculated sum",
                    "result": "The score is 15.",
                    "sources": ["calculator"],
                    "confidence": 0.99,
                    "tool_calls": [],
                }
            ),
        ]
    )
    executor = ExecutorAgent(llm, registry)
    task = TaskRecord(
        id="t1",
        run_id="r1",
        description="Add 10 and 5",
        tool_hint="calculator",
        success_criteria="Exact sum",
    )
    out = await executor.run(task, {})
    assert out.result == "The score is 15."
    assert out.tool_calls[0].tool == "calculator"
    assert out.tool_calls[0].success is True


@pytest.mark.asyncio
async def test_critic_replanner_writer_agents() -> None:
    critic_llm = MockLLM(
        responses=[
            json.dumps(
                {
                    "reasoning": "Source A and Source B conflict on throughput.",
                    "score": 0.4,
                    "issues": ["Conflicting req/s claims"],
                    "verdict": "replan",
                    "contradiction_detected": True,
                }
            )
        ]
    )
    critic = CriticAgent(critic_llm)
    task = TaskRecord(
        id="t1",
        run_id="r1",
        description="Check throughput",
        success_criteria="Consistent benchmark",
        status=TaskStatus.RUNNING,
    )
    exec_out = ExecutorOutput(
        reasoning="Gathered two sources",
        result="Source A says 25k req/s while Source B says 2.5k req/s.",
        sources=["https://a.test", "https://b.test"],
        confidence=0.6,
    )
    verdict = await critic.run(task, exec_out)
    assert verdict.contradiction_detected is True
    assert verdict.verdict == Verdict.REPLAN

    replanner = ReplannerAgent(MockLLM())
    replan = await replanner.run("Compare", [task], "Contradiction detected")
    assert replan.reason
    assert len(replan.tasks) >= 1

    writer = WriterAgent(MockLLM())
    report = await writer.run("Compare", [task], concise_mode=True, partial=True)
    assert "ORION" in report.report_markdown
    assert len(report.citations) >= 1
