"""SQLite persistence layer for ORION."""

from __future__ import annotations

import json
import re
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from core.schemas import (
    ApprovalRecord,
    EventRecord,
    LessonRecord,
    RunDetailResponse,
    RunMetrics,
    RunStatus,
    RunSummary,
    TaskRecord,
    TaskStatus,
)

_STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "from", "into", "about",
    "compare", "report", "using", "what", "which", "best", "one", "how",
}


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat()


class Database:
    """Thread-safe SQLite storage for runs, tasks, events, lessons, and approvals."""

    def __init__(self, db_path: Path | str) -> None:
        self.db_path = str(db_path)
        if self.db_path != ":memory:":
            Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL;")
            self._conn.execute("PRAGMA foreign_keys=ON;")
            self._create_tables()

    def _create_tables(self) -> None:
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS runs (
                id TEXT PRIMARY KEY,
                goal TEXT NOT NULL,
                status TEXT NOT NULL,
                started_at TEXT NOT NULL,
                ended_at TEXT,
                metrics_json TEXT NOT NULL,
                report_md TEXT,
                error TEXT,
                options_json TEXT NOT NULL DEFAULT '{}'
            );

            CREATE TABLE IF NOT EXISTS tasks (
                id TEXT NOT NULL,
                run_id TEXT NOT NULL,
                description TEXT NOT NULL,
                deps TEXT NOT NULL,
                tool_hint TEXT NOT NULL DEFAULT 'web_search',
                success_criteria TEXT NOT NULL,
                status TEXT NOT NULL,
                result TEXT,
                sources_json TEXT NOT NULL DEFAULT '[]',
                score REAL,
                retries INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (run_id, id),
                FOREIGN KEY (run_id) REFERENCES runs(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                run_id TEXT NOT NULL,
                ts TEXT NOT NULL,
                agent TEXT NOT NULL,
                type TEXT NOT NULL,
                reasoning TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                FOREIGN KEY (run_id) REFERENCES runs(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS lessons (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                keywords TEXT NOT NULL,
                lesson TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS approvals (
                id TEXT PRIMARY KEY,
                run_id TEXT NOT NULL,
                task_id TEXT NOT NULL,
                action TEXT NOT NULL,
                target TEXT NOT NULL,
                reason TEXT NOT NULL,
                status TEXT NOT NULL,
                created_at TEXT NOT NULL,
                resolved_at TEXT,
                FOREIGN KEY (run_id) REFERENCES runs(id) ON DELETE CASCADE
            );
            """
        )
        self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    # --- Runs ---

    def create_run(self, run_id: str, goal: str, options: dict[str, Any] | None = None) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO runs (id, goal, status, started_at, metrics_json, options_json)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    run_id,
                    goal,
                    RunStatus.IDLE.value,
                    utc_now_iso(),
                    RunMetrics().model_dump_json(),
                    json.dumps(options or {}),
                ),
            )
            self._conn.commit()

    def update_run_status(
        self,
        run_id: str,
        status: RunStatus,
        metrics: RunMetrics | None = None,
        report_md: str | None = None,
        error: str | None = None,
        ended: bool = False,
    ) -> None:
        with self._lock:
            fields = ["status = ?"]
            params: list[Any] = [status.value]
            if metrics is not None:
                fields.append("metrics_json = ?")
                params.append(metrics.model_dump_json())
            if report_md is not None:
                fields.append("report_md = ?")
                params.append(report_md)
            if error is not None:
                fields.append("error = ?")
                params.append(error)
            if ended:
                fields.append("ended_at = ?")
                params.append(utc_now_iso())
            params.append(run_id)
            self._conn.execute(
                f"UPDATE runs SET {', '.join(fields)} WHERE id = ?",
                tuple(params),
            )
            self._conn.commit()

    def list_runs(self, limit: int = 50) -> list[RunSummary]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, goal, status, started_at, ended_at, metrics_json FROM runs ORDER BY started_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [
            RunSummary(
                id=r["id"],
                goal=r["goal"],
                status=RunStatus(r["status"]),
                started_at=r["started_at"],
                ended_at=r["ended_at"],
                metrics=RunMetrics.model_validate_json(r["metrics_json"]),
            )
            for r in rows
        ]

    def get_run(self, run_id: str) -> RunDetailResponse | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
            if row is None:
                return None
            task_rows = self._conn.execute(
                "SELECT * FROM tasks WHERE run_id = ? ORDER BY rowid ASC",
                (run_id,),
            ).fetchall()
            event_rows = self._conn.execute(
                "SELECT * FROM events WHERE run_id = ? ORDER BY id ASC",
                (run_id,),
            ).fetchall()
            approval_rows = self._conn.execute(
                "SELECT * FROM approvals WHERE run_id = ? AND status = 'pending' ORDER BY created_at ASC",
                (run_id,),
            ).fetchall()

        tasks = [
            TaskRecord(
                id=t["id"],
                run_id=t["run_id"],
                description=t["description"],
                deps=json.loads(t["deps"]),
                tool_hint=t["tool_hint"],
                success_criteria=t["success_criteria"],
                status=TaskStatus(t["status"]),
                result=t["result"],
                sources=json.loads(t["sources_json"]),
                score=t["score"],
                retries=t["retries"],
            )
            for t in task_rows
        ]
        events = [
            EventRecord(
                id=e["id"],
                run_id=e["run_id"],
                ts=e["ts"],
                agent=e["agent"],
                type=e["type"],
                reasoning=e["reasoning"],
                payload=json.loads(e["payload_json"]),
            )
            for e in event_rows
        ]
        approvals = [
            ApprovalRecord(
                id=a["id"],
                run_id=a["run_id"],
                task_id=a["task_id"],
                action=a["action"],
                target=a["target"],
                reason=a["reason"],
                status=a["status"],
                created_at=a["created_at"],
                resolved_at=a["resolved_at"],
            )
            for a in approval_rows
        ]
        return RunDetailResponse(
            id=row["id"],
            goal=row["goal"],
            status=RunStatus(row["status"]),
            started_at=row["started_at"],
            ended_at=row["ended_at"],
            metrics=RunMetrics.model_validate_json(row["metrics_json"]),
            report_md=row["report_md"],
            error=row["error"],
            tasks=tasks,
            events=events,
            pending_approvals=approvals,
        )

    # --- Tasks ---

    def upsert_tasks(self, tasks: list[TaskRecord]) -> None:
        with self._lock:
            for t in tasks:
                self._conn.execute(
                    """
                    INSERT INTO tasks (
                        id, run_id, description, deps, tool_hint, success_criteria,
                        status, result, sources_json, score, retries
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(run_id, id) DO UPDATE SET
                        description = excluded.description,
                        deps = excluded.deps,
                        tool_hint = excluded.tool_hint,
                        success_criteria = excluded.success_criteria,
                        status = excluded.status,
                        result = excluded.result,
                        sources_json = excluded.sources_json,
                        score = excluded.score,
                        retries = excluded.retries
                    """,
                    (
                        t.id,
                        t.run_id,
                        t.description,
                        json.dumps(t.deps),
                        t.tool_hint,
                        t.success_criteria,
                        t.status.value,
                        t.result,
                        json.dumps(t.sources),
                        t.score,
                        t.retries,
                    ),
                )
            self._conn.commit()

    def get_tasks(self, run_id: str) -> list[TaskRecord]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM tasks WHERE run_id = ? ORDER BY rowid ASC",
                (run_id,),
            ).fetchall()
        return [
            TaskRecord(
                id=t["id"],
                run_id=t["run_id"],
                description=t["description"],
                deps=json.loads(t["deps"]),
                tool_hint=t["tool_hint"],
                success_criteria=t["success_criteria"],
                status=TaskStatus(t["status"]),
                result=t["result"],
                sources=json.loads(t["sources_json"]),
                score=t["score"],
                retries=t["retries"],
            )
            for t in rows
        ]

    # --- Events ---

    def add_event(
        self,
        run_id: str,
        agent: str,
        event_type: str,
        reasoning: str,
        payload: dict[str, Any] | None = None,
    ) -> EventRecord:
        ts = utc_now_iso()
        payload_dict = payload or {}
        with self._lock:
            cur = self._conn.execute(
                """
                INSERT INTO events (run_id, ts, agent, type, reasoning, payload_json)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (run_id, ts, agent, event_type, reasoning, json.dumps(payload_dict)),
            )
            event_id = cur.lastrowid
            self._conn.commit()
        return EventRecord(
            id=event_id,
            run_id=run_id,
            ts=ts,
            agent=agent,
            type=event_type,
            reasoning=reasoning,
            payload=payload_dict,
        )

    def get_events(self, run_id: str) -> list[EventRecord]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM events WHERE run_id = ? ORDER BY id ASC",
                (run_id,),
            ).fetchall()
        return [
            EventRecord(
                id=e["id"],
                run_id=e["run_id"],
                ts=e["ts"],
                agent=e["agent"],
                type=e["type"],
                reasoning=e["reasoning"],
                payload=json.loads(e["payload_json"]),
            )
            for e in rows
        ]

    # --- Lessons ---

    def add_lesson(self, keywords: str, lesson: str) -> LessonRecord:
        ts = utc_now_iso()
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO lessons (keywords, lesson, created_at) VALUES (?, ?, ?)",
                (keywords, lesson, ts),
            )
            lesson_id = cur.lastrowid
            self._conn.commit()
        return LessonRecord(id=lesson_id, keywords=keywords, lesson=lesson, created_at=ts)

    def find_relevant_lessons(self, goal: str, limit: int = 5) -> list[LessonRecord]:
        goal_tokens = {
            w for w in re.findall(r"[a-z0-9]+", goal.lower())
            if len(w) >= 3 and w not in _STOPWORDS
        }
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM lessons ORDER BY id DESC LIMIT 100"
            ).fetchall()

        scored: list[tuple[int, sqlite3.Row]] = []
        for r in rows:
            kw_tokens = set(re.findall(r"[a-z0-9]+", (r["keywords"] + " " + r["lesson"]).lower()))
            overlap = len(goal_tokens & kw_tokens)
            if overlap > 0 or not goal_tokens:
                scored.append((overlap, r))
        scored.sort(key=lambda item: (item[0], item[1]["id"]), reverse=True)
        return [
            LessonRecord(
                id=r["id"],
                keywords=r["keywords"],
                lesson=r["lesson"],
                created_at=r["created_at"],
            )
            for _, r in scored[:limit]
        ]

    # --- Approvals ---

    def create_approval(self, approval: ApprovalRecord) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO approvals (id, run_id, task_id, action, target, reason, status, created_at, resolved_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    approval.id,
                    approval.run_id,
                    approval.task_id,
                    approval.action,
                    approval.target,
                    approval.reason,
                    approval.status,
                    approval.created_at,
                    approval.resolved_at,
                ),
            )
            self._conn.commit()

    def resolve_approval(self, approval_id: str, approved: bool) -> ApprovalRecord | None:
        status = "approved" if approved else "denied"
        resolved_at = utc_now_iso()
        with self._lock:
            self._conn.execute(
                "UPDATE approvals SET status = ?, resolved_at = ? WHERE id = ?",
                (status, resolved_at, approval_id),
            )
            self._conn.commit()
            row = self._conn.execute(
                "SELECT * FROM approvals WHERE id = ?", (approval_id,)
            ).fetchone()
        if row is None:
            return None
        return ApprovalRecord(
            id=row["id"],
            run_id=row["run_id"],
            task_id=row["task_id"],
            action=row["action"],
            target=row["target"],
            reason=row["reason"],
            status=row["status"],
            created_at=row["created_at"],
            resolved_at=row["resolved_at"],
        )
