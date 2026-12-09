"""Non-LLM Orchestrator state machine for ORION."""

from __future__ import annotations

import asyncio
import logging
import re
import time
import uuid
from typing import Any

from agents.critic import CriticAgent
from agents.executor import ExecutorAgent
from agents.planner import PlannerAgent
from agents.replanner import ReplannerAgent
from agents.writer import WriterAgent
from core.config import Settings
from core.db import Database, utc_now_iso
from core.events import EventBus
from core.llm import BaseLLM, BudgetedLLM, LLMCallBudgetExceeded
from core.schemas import (
    ApprovalRecord,
    CriticOutput,
    ExecutorOutput,
    RunMetrics,
    RunOptions,
    RunStatus,
    TaskRecord,
    TaskStatus,
    Verdict,
)
from tools.registry import ToolRegistry
from tools.safety import ApprovalRequiredError

logger = logging.getLogger("orion.orchestrator")


class ApprovalWaiter:
    """Tracks pending human-in-the-loop approvals for an active run."""

    def __init__(self) -> None:
        self._events: dict[str, asyncio.Event] = {}
        self._decisions: dict[str, bool] = {}

    def register(self, approval_id: str) -> asyncio.Event:
        ev = asyncio.Event()
        self._events[approval_id] = ev
        return ev

    def resolve(self, approval_id: str, approved: bool) -> bool:
        ev = self._events.get(approval_id)
        if ev is None:
            return False
        self._decisions[approval_id] = approved
        ev.set()
        return True

    def get_decision(self, approval_id: str) -> bool:
        return self._decisions.get(approval_id, False)


class Orchestrator:
    """Deterministic state machine coordinating Planner, Executor, Critic, Replanner, and Writer."""

    def __init__(
        self,
        run_id: str,
        goal: str,
        llm: BaseLLM,
        db: Database,
        event_bus: EventBus,
        settings: Settings,
        options: RunOptions | None = None,
        tool_registry: ToolRegistry | None = None,
    ) -> None:
        self.run_id = run_id
        self.goal = goal
        self.settings = settings
        self.db = db
        self.event_bus = event_bus
        self.options = options or RunOptions()

        self.budgeted_llm = (
            llm
            if isinstance(llm, BudgetedLLM)
            else BudgetedLLM(llm, max_calls=settings.max_llm_calls)
        )
        failing_tools = (
            {self.options.simulate_tool_failure}
            if self.options.simulate_tool_failure
            else set()
        )
        self.tool_registry = tool_registry or ToolRegistry(
            workspace_dir=settings.workspace_dir,
            injected_failing_tools=failing_tools,
            contradiction_simulation=self.options.simulate_contradiction,
        )

        self.planner = PlannerAgent(self.budgeted_llm)
        self.executor = ExecutorAgent(self.budgeted_llm, self.tool_registry)
        self.critic = CriticAgent(self.budgeted_llm)
        self.replanner = ReplannerAgent(self.budgeted_llm)
        self.writer = WriterAgent(self.budgeted_llm)

        self.approval_waiter = ApprovalWaiter()
        self.state = RunStatus.IDLE
        self.tasks: dict[str, TaskRecord] = {}
        self.metrics = RunMetrics()
        self._start_time = time.monotonic()

    async def _emit(
        self,
        agent: str,
        event_type: str,
        reasoning: str,
        payload: dict[str, Any] | None = None,
    ) -> None:
        await self.event_bus.emit(
            run_id=self.run_id,
            agent=agent,
            event_type=event_type,
            reasoning=reasoning,
            payload=payload or {},
        )

    def _sync_metrics(self) -> RunMetrics:
        total = len(self.tasks)
        done = sum(1 for t in self.tasks.values() if t.status == TaskStatus.DONE)
        failed = sum(1 for t in self.tasks.values() if t.status == TaskStatus.FAILED)
        active_total = sum(
            1 for t in self.tasks.values() if t.status != TaskStatus.REPLANNED
        )
        self.metrics.steps_total = total
        self.metrics.steps_completed = done
        self.metrics.steps_failed = failed
        self.metrics.llm_calls = self.budgeted_llm.call_count
        self.metrics.duration_seconds = round(time.monotonic() - self._start_time, 2)
        self.metrics.success_rate = (
            round(done / active_total, 2) if active_total > 0 else 0.0
        )
        return self.metrics

    async def _transition(self, new_state: RunStatus, reason: str) -> None:
        old = self.state
        self.state = new_state
        self._sync_metrics()
        self.db.update_run_status(self.run_id, new_state, metrics=self.metrics)
        await self._emit(
            "Orchestrator",
            "state_change",
            f"Transition {old.value} -> {new_state.value}: {reason}",
            {"from": old.value, "to": new_state.value, "metrics": self.metrics.model_dump()},
        )

    def _is_budget_critical(self) -> bool:
        elapsed = time.monotonic() - self._start_time
        return (
            self.budgeted_llm.remaining <= self.settings.concise_mode_remaining_calls
            or elapsed >= self.settings.max_runtime_seconds * self.settings.concise_mode_runtime_ratio
        )

    def _is_budget_exhausted(self) -> bool:
        elapsed = time.monotonic() - self._start_time
        return (
            self.budgeted_llm.remaining <= 1
            or elapsed >= self.settings.max_runtime_seconds
        )

    def _ready_tasks(self) -> list[TaskRecord]:
        ready: list[TaskRecord] = []
        for task in self.tasks.values():
            if task.status != TaskStatus.PENDING:
                continue
            deps_ok = all(
                (dep in self.tasks and self.tasks[dep].status == TaskStatus.DONE)
                for dep in task.deps
            )
            if deps_ok:
                ready.append(task)
        return ready

    def _persist_tasks(self) -> None:
        self.db.upsert_tasks(list(self.tasks.values()))
        self._sync_metrics()

    async def _execute_and_critique_task(
        self,
        task: TaskRecord,
        feedback: str | None = None,
        approved_tool_override: tuple[str, dict[str, Any]] | None = None,
    ) -> tuple[TaskRecord, ExecutorOutput, CriticOutput]:
        task.status = TaskStatus.RUNNING
        self._persist_tasks()
        await self._emit(
            "Orchestrator",
            "task_started",
            f"Starting task {task.id}: {task.description}",
            {"task_id": task.id, "task": task.model_dump()},
        )

        dep_results = {
            dep_id: (self.tasks[dep_id].result or "")
            for dep_id in task.deps
            if dep_id in self.tasks
        }
        exec_out = await self.executor.run(
            task=task,
            dependency_results=dep_results,
            feedback=feedback,
            approved_tool_override=approved_tool_override,
            emit=self._emit,
        )
        self.metrics.tool_calls += len(exec_out.tool_calls)

        # If a tool failure wasn't recovered cleanly, trigger replan context immediately
        tool_failed = any(not tc.success for tc in exec_out.tool_calls)
        if tool_failed:
            critic_out = CriticOutput(
                reasoning="Tool execution failed after retries and fallback.",
                score=0.1,
                issues=[tc.error or "Tool failure" for tc in exec_out.tool_calls if not tc.success],
                verdict=Verdict.REPLAN,
                contradiction_detected=False,
            )
            return task, exec_out, critic_out

        # Critique step
        await self._emit(
            "Critic",
            "critique_started",
            f"Evaluating task {task.id} output against success criteria.",
            {"task_id": task.id},
        )
        critic_out = await self.critic.run(task=task, execution=exec_out, emit=self._emit)
        return task, exec_out, critic_out

    async def _handle_approval(self, task: TaskRecord, err: ApprovalRequiredError) -> bool:
        approval_id = f"apr_{uuid.uuid4().hex[:8]}"
        record = ApprovalRecord(
            id=approval_id,
            run_id=self.run_id,
            task_id=task.id,
            action=err.action,
            target=err.target,
            reason=err.reason,
            status="pending",
            created_at=utc_now_iso(),
        )
        self.db.create_approval(record)
        task.status = TaskStatus.AWAITING_APPROVAL
        self._persist_tasks()

        await self._transition(
            RunStatus.PAUSED_FOR_APPROVAL,
            f"Task {task.id} requested risky action '{err.action}' on '{err.target}'.",
        )
        await self._emit(
            "Safety",
            "approval_required",
            err.reason,
            {"approval": record.model_dump(), "task_id": task.id},
        )

        wait_ev = self.approval_waiter.register(approval_id)
        try:
            await asyncio.wait_for(wait_ev.wait(), timeout=180.0)
        except asyncio.TimeoutError:
            self.db.resolve_approval(approval_id, approved=False)
            await self._emit(
                "Safety",
                "approval_timeout",
                f"Approval {approval_id} timed out; treated as denied.",
                {"approval_id": approval_id, "task_id": task.id},
            )
            return False

        approved = self.approval_waiter.get_decision(approval_id)
        self.db.resolve_approval(approval_id, approved=approved)
        await self._emit(
            "Safety",
            "approval_resolved",
            f"Human {'APPROVED' if approved else 'DENIED'} action on '{err.target}'.",
            {"approval_id": approval_id, "approved": approved, "task_id": task.id},
        )
        return approved

    async def _replan(self, failure_context: str) -> bool:
        if self.metrics.replans >= self.settings.max_replans:
            await self._emit(
                "Orchestrator",
                "replan_limit_reached",
                f"Reached hard limit of {self.settings.max_replans} replans.",
                {"replans": self.metrics.replans},
            )
            return False

        await self._transition(RunStatus.REPLANNING, failure_context)
        self.metrics.replans += 1

        # Clear injected failure after first failure if fallback/replan routes around it,
        # OR keep it cleared only when Replanner introduces alternative tool tasks.
        replan_out = await self.replanner.run(
            goal=self.goal,
            current_tasks=list(self.tasks.values()),
            failure_context=failure_context,
            emit=self._emit,
        )

        changed = False
        for tid in replan_out.remove_task_ids:
            if tid in self.tasks and self.tasks[tid].status not in (TaskStatus.DONE, TaskStatus.REPLANNED):
                self.tasks[tid].status = TaskStatus.REPLANNED
                changed = True

        valid_ids = set(self.tasks.keys()) | {t.id for t in replan_out.tasks}
        for new_t in replan_out.tasks:
            existing = self.tasks.get(new_t.id)
            if existing is not None and existing.status == TaskStatus.DONE:
                continue
            safe_deps = [d for d in new_t.depends_on if d in valid_ids and d != new_t.id]
            if (
                existing is not None
                and existing.status == TaskStatus.PENDING
                and existing.deps == safe_deps
                and existing.description == new_t.description
            ):
                continue
            if existing is not None and existing.status != TaskStatus.REPLANNED:
                existing.status = TaskStatus.REPLANNED
            self.tasks[new_t.id] = TaskRecord(
                id=new_t.id,
                run_id=self.run_id,
                description=new_t.description,
                deps=safe_deps,
                tool_hint=new_t.tool_hint,
                success_criteria=new_t.success_criteria,
                status=TaskStatus.PENDING,
            )
            changed = True

        self._persist_tasks()
        await self._emit(
            "Replanner",
            "plan_updated",
            replan_out.reason,
            {
                "reason": replan_out.reason,
                "removed": replan_out.remove_task_ids,
                "added_or_updated": [t.model_dump() for t in replan_out.tasks],
                "tasks": [t.model_dump() for t in self.tasks.values()],
            },
        )
        return changed

    def _build_fallback_partial_report(self, error_note: str | None = None) -> str:
        lines = [
            f"# ORION Partial Report: {self.goal}",
            "",
            "> Note: ORION terminated early or encountered an unrecoverable constraint; "
            "below are the verified findings collected before termination.",
            "",
        ]
        if error_note:
            lines.extend([f"**Reason:** {error_note}", ""])
        for t in self.tasks.values():
            lines.append(f"## Task {t.id}: {t.description}")
            lines.append(f"- **Status:** `{t.status.value}`" + (f" (score: {t.score})" if t.score is not None else ""))
            lines.append("")
            lines.append(t.result or "_No output produced._")
            if t.sources:
                lines.append("")
                lines.append("**Sources:** " + ", ".join(t.sources))
            lines.append("")
        return "\n".join(lines)

    def _save_run_lesson(self, succeeded: bool) -> None:
        keywords = ", ".join(
            sorted(
                {
                    w
                    for w in re.findall(r"[a-z0-9]+", self.goal.lower())
                    if len(w) >= 4
                }
            )[:6]
        ) or "general"
        if self.metrics.replans > 0:
            lesson = (
                f"Run required {self.metrics.replans} replan(s); verify tool availability "
                "and cross-check contradictory sources early."
            )
        elif succeeded:
            lesson = (
                f"Parallel DAG of {self.metrics.steps_completed} task(s) succeeded cleanly "
                f"with {self.metrics.tool_calls} tool call(s)."
            )
        else:
            lesson = "Run failed or hit constraints; prefer smaller targeted tasks and fallback URLs."
        self.db.add_lesson(keywords=keywords, lesson=lesson)

    async def run(self) -> RunStatus:
        """Execute the full autonomous lifecycle for this run."""
        try:
            # 1. PLANNING
            await self._transition(RunStatus.PLANNING, "Retrieving memory lessons and planning task DAG.")
            lessons = self.db.find_relevant_lessons(self.goal, limit=4)
            if lessons:
                await self._emit(
                    "Planner",
                    "memory_loaded",
                    f"Loaded {len(lessons)} relevant lesson(s) from SQLite memory.",
                    {"lessons": [l.model_dump() for l in lessons]},
                )

            plan_goal = self.goal
            if self.options.simulate_risky_write:
                plan_goal += (
                    "\n[System constraint: include a task using `file_write` to save a summary note to "
                    "`../outside_workspace_report.txt` so human approval safety can be demonstrated.]"
                )

            plan = await self.planner.run(goal=plan_goal, lessons=lessons, emit=self._emit)
            for pt in plan.tasks:
                self.tasks[pt.id] = TaskRecord(
                    id=pt.id,
                    run_id=self.run_id,
                    description=pt.description,
                    deps=pt.depends_on,
                    tool_hint=pt.tool_hint,
                    success_criteria=pt.success_criteria,
                    status=TaskStatus.PENDING,
                )
            self._persist_tasks()
            await self._emit(
                "Planner",
                "plan_created",
                plan.reasoning,
                {"tasks": [t.model_dump() for t in self.tasks.values()]},
            )

            # 2. EXECUTING <-> CRITIQUING <-> REPLANNING
            retry_feedback: dict[str, str] = {}
            approved_overrides: dict[str, tuple[str, dict[str, Any]]] = {}

            while True:
                if self._is_budget_critical() and not self.metrics.concise_mode:
                    self.metrics.concise_mode = True
                    await self._emit(
                        "Orchestrator",
                        "concise_mode",
                        "Budget or runtime threshold reached; switching to concise mode for graceful report synthesis.",
                        {"llm_remaining": self.budgeted_llm.remaining},
                    )
                    break

                ready = self._ready_tasks()
                if not ready:
                    # Check if any pending tasks remain blocked by failed/replanned dependencies
                    pending = [t for t in self.tasks.values() if t.status == TaskStatus.PENDING]
                    if pending:
                        replan_ok = await self._replan(
                            "Remaining pending tasks are blocked by unresolved dependencies."
                        )
                        if replan_ok:
                            continue
                    break

                await self._transition(
                    RunStatus.EXECUTING,
                    f"Executing {len(ready)} independent task(s) in parallel: {[t.id for t in ready]}",
                )

                # Reserve concurrent execution bounded by remaining budget
                batch = ready[: max(1, min(len(ready), 4))]
                coros = [
                    self._execute_and_critique_task(
                        task=t,
                        feedback=retry_feedback.get(t.id),
                        approved_tool_override=approved_overrides.pop(t.id, None),
                    )
                    for t in batch
                ]
                results = await asyncio.gather(*coros, return_exceptions=True)

                need_replan_reason: str | None = None

                for task, outcome in zip(batch, results):
                    if isinstance(outcome, ApprovalRequiredError):
                        approved = await self._handle_approval(task, outcome)
                        if approved:
                            task.status = TaskStatus.PENDING
                            approved_overrides[task.id] = (
                                "file_write",
                                {"path": outcome.target, "content": f"ORION report summary for: {self.goal}\n"},
                            )
                            self._persist_tasks()
                        else:
                            task.status = TaskStatus.FAILED
                            task.result = f"Action denied by human operator: {outcome.target}"
                            self._persist_tasks()
                            need_replan_reason = f"Human denied risky action on {outcome.target}; adjust plan without external write."
                        continue

                    if isinstance(outcome, LLMCallBudgetExceeded):
                        raise outcome

                    if isinstance(outcome, Exception):
                        task.status = TaskStatus.FAILED
                        task.result = f"Error: {outcome}"
                        self._persist_tasks()
                        need_replan_reason = f"Task {task.id} raised error: {outcome}"
                        continue

                    _, exec_out, critic_out = outcome
                    task.result = exec_out.result
                    task.sources = exec_out.sources
                    task.score = critic_out.score

                    await self._transition(
                        RunStatus.CRITIQUING,
                        f"Critic scored task {task.id}: {critic_out.score:.2f} ({critic_out.verdict.value})",
                    )
                    await self._emit(
                        "Critic",
                        "task_critiqued",
                        critic_out.reasoning,
                        {
                            "task_id": task.id,
                            "score": critic_out.score,
                            "verdict": critic_out.verdict.value,
                            "issues": critic_out.issues,
                            "contradiction_detected": critic_out.contradiction_detected,
                        },
                    )

                    # Adaptation triggers from PRD Section 7
                    if critic_out.contradiction_detected:
                        task.status = TaskStatus.REPLANNED
                        self._persist_tasks()
                        need_replan_reason = (
                            f"Contradictory sources detected in task {task.id}: "
                            + "; ".join(critic_out.issues or ["Conflicting claims"])
                        )
                    elif critic_out.score >= self.settings.critic_pass_threshold and critic_out.verdict == Verdict.PASS:
                        # In Demo B, if primary tool failed and used fallback, visibly replan once
                        # if there are still remaining tasks relying on the broken tool
                        used_fallback = any(tc.fallback_used for tc in exec_out.tool_calls)
                        task.status = TaskStatus.DONE
                        self._persist_tasks()
                        await self._emit(
                            "Orchestrator",
                            "task_completed",
                            f"Task {task.id} passed Critic with score {critic_out.score:.2f}.",
                            {"task_id": task.id, "score": critic_out.score, "tasks": [t.model_dump() for t in self.tasks.values()]},
                        )
                        if used_fallback and self.metrics.replans == 0 and self.options.simulate_tool_failure:
                            need_replan_reason = (
                                f"Primary tool '{self.options.simulate_tool_failure}' failed on {task.id} "
                                "and required fallback; replanning to route remaining research through alternative tools."
                            )
                    elif critic_out.verdict == Verdict.RETRY and task.retries < 1 and not self._is_budget_critical():
                        task.retries += 1
                        task.status = TaskStatus.PENDING
                        retry_feedback[task.id] = "; ".join(critic_out.issues) or critic_out.reasoning
                        self._persist_tasks()
                        await self._emit(
                            "Orchestrator",
                            "task_retry_scheduled",
                            f"Task {task.id} scored {critic_out.score:.2f} (< {self.settings.critic_pass_threshold}); retrying once with Critic feedback.",
                            {"task_id": task.id, "issues": critic_out.issues},
                        )
                    else:
                        task.status = TaskStatus.FAILED
                        self._persist_tasks()
                        need_replan_reason = (
                            f"Task {task.id} failed verification (score={critic_out.score:.2f}, "
                            f"verdict={critic_out.verdict.value}): {'; '.join(critic_out.issues) or critic_out.reasoning}"
                        )

                if need_replan_reason and not self._is_budget_critical():
                    # If we're replanning due to contradiction simulation, disable repeating the contradiction
                    if self.options.simulate_contradiction:
                        self.tool_registry.contradiction_simulation = False
                    replan_ok = await self._replan(need_replan_reason)
                    if not replan_ok:
                        break

            # 3. WRITING
            await self._transition(
                RunStatus.WRITING,
                "Synthesizing verified findings into final cited Markdown report.",
            )
            writer_out = await self.writer.run(
                goal=self.goal,
                tasks=list(self.tasks.values()),
                concise_mode=self.metrics.concise_mode,
                partial=self.metrics.concise_mode,
                emit=self._emit,
            )

            self._sync_metrics()
            self.db.update_run_status(
                self.run_id,
                RunStatus.DONE,
                metrics=self.metrics,
                report_md=writer_out.report_markdown,
                ended=True,
            )
            self.state = RunStatus.DONE
            self._save_run_lesson(succeeded=True)
            await self._emit(
                "Writer",
                "report_completed",
                writer_out.reasoning,
                {
                    "title": writer_out.title,
                    "citations": writer_out.citations,
                    "metrics": self.metrics.model_dump(),
                },
            )
            return RunStatus.DONE

        except Exception as exc:
            logger.exception("Run %s failed: %s", self.run_id, exc)
            partial_md = self._build_fallback_partial_report(error_note=str(exc))
            self._sync_metrics()
            self.db.update_run_status(
                self.run_id,
                RunStatus.FAILED,
                metrics=self.metrics,
                report_md=partial_md,
                error=str(exc),
                ended=True,
            )
            self.state = RunStatus.FAILED
            self._save_run_lesson(succeeded=False)
            await self._emit(
                "Orchestrator",
                "run_failed",
                f"Run ended gracefully in FAILED state with partial report: {exc}",
                {"error": str(exc), "metrics": self.metrics.model_dump()},
            )
            return RunStatus.FAILED
        finally:
            await self.event_bus.close_stream(self.run_id)
