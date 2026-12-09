"""FastAPI application and SSE endpoints for ORION."""

from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

from core.config import Settings, configure_logging, get_settings
from core.db import Database
from core.events import EventBus
from core.llm import BaseLLM, GeminiLLM
from core.orchestrator import Orchestrator
from core.schemas import (
    ApprovalDecisionRequest,
    CreateRunRequest,
    RunDetailResponse,
    RunStatus,
    RunSummary,
)

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"


def _format_sse(event_name: str, data: dict[str, Any], event_id: int | None = None) -> str:
    lines: list[str] = []
    if event_id is not None:
        lines.append(f"id: {event_id}")
    lines.append(f"event: {event_name}")
    lines.append(f"data: {json.dumps(data)}")
    lines.append("")
    return "\n".join(lines) + "\n"


def create_app(
    settings: Settings | None = None,
    llm_factory: Callable[[CreateRunRequest], BaseLLM] | None = None,
) -> FastAPI:
    """Create and configure the ORION FastAPI application."""
    cfg = settings or get_settings()
    configure_logging(cfg.log_level)

    db = Database(cfg.db_path)
    event_bus = EventBus(db)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        try:
            yield
        finally:
            for task in list(_app.state.run_tasks.values()):
                if not task.done():
                    task.cancel()
            db.close()

    app = FastAPI(
        title="ORION Autonomous Multi-Agent System",
        version="1.0.0",
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.state.settings = cfg
    app.state.db = db
    app.state.event_bus = event_bus
    app.state.active_runs = {}
    app.state.run_tasks = {}
    app.state.llm_factory = llm_factory

    if FRONTEND_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")

    @app.get("/", include_in_schema=False)
    async def index() -> FileResponse:
        index_file = FRONTEND_DIR / "index.html"
        if not index_file.exists():
            raise HTTPException(status_code=404, detail="Frontend not found.")
        return FileResponse(str(index_file))

    @app.get("/health")
    async def health() -> dict[str, Any]:
        has_key = bool(
            cfg.gemini_api_key and cfg.gemini_api_key != "your_gemini_api_key_here"
        )
        return {
            "status": "ok",
            "llm_configured": has_key or (app.state.llm_factory is not None),
            "model": cfg.model_name,
        }

    @app.post("/runs", status_code=201)
    async def create_run(req: CreateRunRequest) -> dict[str, Any]:
        if app.state.llm_factory is not None:
            llm = app.state.llm_factory(req)
        else:
            if not cfg.gemini_api_key or cfg.gemini_api_key == "your_gemini_api_key_here":
                raise HTTPException(
                    status_code=503,
                    detail="GEMINI_API_KEY is not configured. Copy .env.example to .env and set your key.",
                )
            llm = GeminiLLM(api_key=cfg.gemini_api_key, model_name=cfg.model_name)

        run_id = f"run_{uuid.uuid4().hex[:10]}"
        db.create_run(run_id=run_id, goal=req.goal, options=req.options.model_dump())

        orchestrator = Orchestrator(
            run_id=run_id,
            goal=req.goal,
            llm=llm,
            db=db,
            event_bus=event_bus,
            settings=cfg,
            options=req.options,
        )
        app.state.active_runs[run_id] = orchestrator

        async def _runner() -> None:
            try:
                await orchestrator.run()
            finally:
                app.state.active_runs.pop(run_id, None)

        task = asyncio.create_task(_runner(), name=f"orion-{run_id}")
        app.state.run_tasks[run_id] = task
        return {
            "run_id": run_id,
            "status": RunStatus.IDLE.value,
            "stream_url": f"/runs/{run_id}/stream",
        }

    @app.get("/runs", response_model=list[RunSummary])
    async def list_runs(limit: int = 50) -> list[RunSummary]:
        return db.list_runs(limit=limit)

    @app.get("/runs/{run_id}", response_model=RunDetailResponse)
    async def get_run(run_id: str) -> RunDetailResponse:
        detail = db.get_run(run_id)
        if detail is None:
            raise HTTPException(status_code=404, detail=f"Run '{run_id}' not found.")
        return detail

    @app.get("/runs/{run_id}/stream")
    async def stream_run(run_id: str, request: Request) -> StreamingResponse:
        detail = db.get_run(run_id)
        if detail is None:
            raise HTTPException(status_code=404, detail=f"Run '{run_id}' not found.")

        async def event_generator() -> AsyncIterator[str]:
            last_sent_id = 0
            # Replay any already-persisted events first
            for ev in db.get_events(run_id):
                last_sent_id = ev.id or last_sent_id
                yield _format_sse("trace", ev.model_dump(), event_id=ev.id)

            current = db.get_run(run_id)
            if current and current.status in (RunStatus.DONE, RunStatus.FAILED):
                yield _format_sse(
                    "run_end",
                    {"run_id": run_id, "status": current.status.value},
                )
                return

            async with event_bus.subscribe(run_id) as queue:
                # Flush any events added right between replay and subscription
                for ev in db.get_events(run_id):
                    if (ev.id or 0) > last_sent_id:
                        last_sent_id = ev.id or last_sent_id
                        yield _format_sse("trace", ev.model_dump(), event_id=ev.id)

                while True:
                    if await request.is_disconnected():
                        break
                    try:
                        item = await asyncio.wait_for(queue.get(), timeout=15.0)
                    except asyncio.TimeoutError:
                        yield ": keepalive\n\n"
                        continue

                    if item is None:
                        latest = db.get_run(run_id)
                        yield _format_sse(
                            "run_end",
                            {
                                "run_id": run_id,
                                "status": latest.status.value if latest else RunStatus.DONE.value,
                            },
                        )
                        break

                    if (item.id or 0) > last_sent_id:
                        last_sent_id = item.id or last_sent_id
                        yield _format_sse("trace", item.model_dump(), event_id=item.id)

        return StreamingResponse(
            event_generator(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    @app.post("/runs/{run_id}/approve")
    async def approve_action(run_id: str, body: ApprovalDecisionRequest) -> dict[str, Any]:
        orchestrator: Orchestrator | None = app.state.active_runs.get(run_id)
        if orchestrator is None:
            raise HTTPException(
                status_code=404,
                detail=f"No active run '{run_id}' awaiting approval.",
            )
        resolved = orchestrator.approval_waiter.resolve(body.approval_id, body.approved)
        if not resolved:
            raise HTTPException(
                status_code=404,
                detail=f"Approval '{body.approval_id}' is not pending for run '{run_id}'.",
            )
        return {
            "ok": True,
            "run_id": run_id,
            "approval_id": body.approval_id,
            "approved": body.approved,
        }

    @app.get("/runs/{run_id}/report")
    async def download_report(run_id: str) -> Response:
        detail = db.get_run(run_id)
        if detail is None:
            raise HTTPException(status_code=404, detail=f"Run '{run_id}' not found.")
        if not detail.report_md:
            raise HTTPException(status_code=409, detail="Report is not ready yet.")
        return Response(
            content=detail.report_md,
            media_type="text/markdown; charset=utf-8",
            headers={
                "Content-Disposition": f'attachment; filename="orion-report-{run_id}.md"'
            },
        )

    return app


app = create_app()
