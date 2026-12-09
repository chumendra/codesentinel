"""Pydantic schemas for ORION agents, state machine, persistence, and API."""

from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel, Field, model_validator


class RunStatus(str, Enum):
    """Orchestrator state machine states."""

    IDLE = "IDLE"
    PLANNING = "PLANNING"
    EXECUTING = "EXECUTING"
    CRITIQUING = "CRITIQUING"
    REPLANNING = "REPLANNING"
    PAUSED_FOR_APPROVAL = "PAUSED_FOR_APPROVAL"
    WRITING = "WRITING"
    DONE = "DONE"
    FAILED = "FAILED"


class TaskStatus(str, Enum):
    """Lifecycle status of an individual DAG task."""

    PENDING = "pending"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"
    REPLANNED = "replanned"
    AWAITING_APPROVAL = "awaiting_approval"


class Verdict(str, Enum):
    """Critic evaluation verdict."""

    PASS = "pass"
    RETRY = "retry"
    REPLAN = "replan"


class ToolCallRecord(BaseModel):
    """Record of a single tool invocation during task execution."""

    tool: str
    args: dict[str, Any] = Field(default_factory=dict)
    success: bool = True
    output_preview: str = ""
    error: str | None = None
    fallback_used: str | None = None
    duration_ms: int = 0


class PlannedTask(BaseModel):
    """Single task node produced by Planner or Replanner."""

    id: str = Field(..., min_length=1, max_length=32)
    description: str = Field(..., min_length=3)
    depends_on: list[str] = Field(default_factory=list)
    tool_hint: str = Field(default="web_search")
    success_criteria: str = Field(..., min_length=3)


class PlannerOutput(BaseModel):
    """Validated JSON output from the Planner agent."""

    reasoning: str = Field(default="Decomposed goal into dependency-ordered tasks.")
    tasks: list[PlannedTask] = Field(..., min_length=1, max_length=12)

    @model_validator(mode="after")
    def validate_dag(self) -> "PlannerOutput":
        ids = [t.id for t in self.tasks]
        if len(ids) != len(set(ids)):
            raise ValueError("Task IDs must be unique.")
        id_set = set(ids)
        for task in self.tasks:
            if task.id in task.depends_on:
                raise ValueError(f"Task {task.id} cannot depend on itself.")
            for dep in task.depends_on:
                if dep not in id_set:
                    raise ValueError(f"Task {task.id} depends on unknown task '{dep}'.")
        # Cycle check via Kahn's algorithm
        in_degree = {t.id: len(t.depends_on) for t in self.tasks}
        adj: dict[str, list[str]] = {t.id: [] for t in self.tasks}
        for t in self.tasks:
            for dep in t.depends_on:
                adj[dep].append(t.id)
        queue = [tid for tid, deg in in_degree.items() if deg == 0]
        visited = 0
        while queue:
            curr = queue.pop(0)
            visited += 1
            for nxt in adj[curr]:
                in_degree[nxt] -= 1
                if in_degree[nxt] == 0:
                    queue.append(nxt)
        if visited != len(self.tasks):
            raise ValueError("Task graph contains a cycle.")
        return self


class ExecutorPlanStep(BaseModel):
    """Structured tool-selection decision made by Executor before synthesis."""

    reasoning: str = Field(default="")
    tool: str
    args: dict[str, Any] = Field(default_factory=dict)


class ExecutorOutput(BaseModel):
    """Validated JSON output from the Executor agent."""

    reasoning: str = Field(default="")
    result: str = Field(..., min_length=1)
    sources: list[str] = Field(default_factory=list)
    confidence: float = Field(default=0.8, ge=0.0, le=1.0)
    tool_calls: list[ToolCallRecord] = Field(default_factory=list)


class CriticOutput(BaseModel):
    """Validated JSON output from the Critic agent."""

    reasoning: str = Field(default="")
    score: float = Field(..., ge=0.0, le=1.0)
    issues: list[str] = Field(default_factory=list)
    verdict: Verdict
    contradiction_detected: bool = False


class ReplannerOutput(BaseModel):
    """Validated JSON output from the Replanner agent."""

    reason: str = Field(..., min_length=3)
    remove_task_ids: list[str] = Field(default_factory=list)
    tasks: list[PlannedTask] = Field(default_factory=list)


class WriterOutput(BaseModel):
    """Validated JSON output from the Writer agent."""

    reasoning: str = Field(default="Synthesized verified research into final report.")
    title: str = Field(default="ORION Research Report")
    report_markdown: str = Field(..., min_length=10)
    citations: list[str] = Field(default_factory=list)


class RunMetrics(BaseModel):
    """Aggregated telemetry and success metrics for a run."""

    steps_total: int = 0
    steps_completed: int = 0
    steps_failed: int = 0
    replans: int = 0
    tool_calls: int = 0
    llm_calls: int = 0
    duration_seconds: float = 0.0
    success_rate: float = 0.0
    concise_mode: bool = False


class TaskRecord(BaseModel):
    """Persisted task representation."""

    id: str
    run_id: str
    description: str
    deps: list[str] = Field(default_factory=list)
    tool_hint: str = "web_search"
    success_criteria: str
    status: TaskStatus = TaskStatus.PENDING
    result: str | None = None
    sources: list[str] = Field(default_factory=list)
    score: float | None = None
    retries: int = 0


class EventRecord(BaseModel):
    """Structured decision trace event."""

    id: int | None = None
    run_id: str
    ts: str
    agent: str
    type: str
    reasoning: str
    payload: dict[str, Any] = Field(default_factory=dict)


class ApprovalRecord(BaseModel):
    """Human-in-the-loop approval request."""

    id: str
    run_id: str
    task_id: str
    action: str
    target: str
    reason: str
    status: str = "pending"
    created_at: str
    resolved_at: str | None = None


class LessonRecord(BaseModel):
    """Learned heuristic persisted across runs."""

    id: int | None = None
    keywords: str
    lesson: str
    created_at: str


class RunSummary(BaseModel):
    """Summary item for run history sidebar."""

    id: str
    goal: str
    status: RunStatus
    started_at: str
    ended_at: str | None = None
    metrics: RunMetrics = Field(default_factory=RunMetrics)


class RunDetailResponse(BaseModel):
    """Full run details returned by GET /runs/{id}."""

    id: str
    goal: str
    status: RunStatus
    started_at: str
    ended_at: str | None = None
    metrics: RunMetrics = Field(default_factory=RunMetrics)
    report_md: str | None = None
    error: str | None = None
    tasks: list[TaskRecord] = Field(default_factory=list)
    events: list[EventRecord] = Field(default_factory=list)
    pending_approvals: list[ApprovalRecord] = Field(default_factory=list)


class RunOptions(BaseModel):
    """Optional fault-injection or demo flags for a run."""

    simulate_tool_failure: str | None = None
    simulate_contradiction: bool = False
    simulate_risky_write: bool = False


class CreateRunRequest(BaseModel):
    """Request body for POST /runs."""

    goal: str = Field(..., min_length=3, max_length=1000)
    options: RunOptions = Field(default_factory=RunOptions)


class ApprovalDecisionRequest(BaseModel):
    """Request body for POST /runs/{id}/approve."""

    approval_id: str
    approved: bool
    note: str | None = None
