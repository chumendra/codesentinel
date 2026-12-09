# ORION — Complete Project Documentation

## 1. What ORION Does
**ORION** (Autonomous Research & Action Operator) is an autonomous multi-agent system. Unlike a standard single-turn chatbot, ORION takes a single high-level goal from the user and autonomously:

1. **Plans:** Decomposes the goal into a dependency-aware Directed Acyclic Graph (DAG) of tasks with explicit success criteria, incorporating lessons learned from previous runs stored in SQLite.
2. **Executes in Parallel:** Runs independent tasks concurrently via `asyncio.gather` using allowlisted tools (`web_search`, `page_fetch`, `calculator`, `file_read`, `file_write`).
3. **Verifies Quality (Critic):** Scores every task output from `0.0` to `1.0` against its success criteria and detects contradictions across sources.
4. **Adapts & Replans:** Automatically retries failing tools with exponential backoff, switches to fallback tools, and triggers the **Replanner** when a score is `< 0.6`, a tool fails, or sources disagree.
5. **Enforces Safety & Human Approval:** Wraps all external web text against prompt-injection attacks and pauses execution (`PAUSED_FOR_APPROVAL`) to ask the user in the browser before reading/writing outside `/workspace`.
6. **Delivers a Cited Report:** Synthesizes verified findings into a structured Markdown report with inline citations, downloadable as `.md`, alongside a live **Decision Trace** streamed over Server-Sent Events (SSE).

---

## 2. System Architecture

```mermaid
flowchart LR
    UI["Dark-Theme Dashboard (HTML/CSS/JS + SSE)"] <-->|REST + SSE| API["FastAPI Server (api/app.py)"]
    API --> Orch["Orchestrator State Machine (core/orchestrator.py)"]
    Orch <--> DB[("SQLite: runs, tasks, events, lessons, approvals")]
    Orch --> Planner["1. Planner Agent"]
    Orch --> Executor["2. Executor Agent"]
    Orch --> Critic["3. Critic Agent"]
    Orch --> Replanner["4. Replanner Agent"]
    Orch --> Writer["5. Writer Agent"]
    Executor <--> Tools["ToolRegistry (Retry + Fallback + Safety)"]
```

### Orchestrator State Machine
`IDLE -> PLANNING -> EXECUTING <-> CRITIQUING -> (REPLANNING | PAUSED_FOR_APPROVAL | WRITING) -> DONE | FAILED`

### Hard Guardrails
- **Max 25 LLM calls** per run (`BudgetedLLM`)
- **Max 3 replans** per run
- **Max 5 minutes** runtime per run (switches to **concise mode** at `<= 4` calls remaining or `>= 80%` elapsed time to finish gracefully with a partial report)
- **1-shot JSON auto-repair** on every agent output (`agents/base.py`)

---

## 3. Module-by-Module Reference

| Folder / File | Responsibility |
|---|---|
| [`run.py`](run.py) | Single-command Uvicorn server launcher (`http://127.0.0.1:8000`) |
| [`core/config.py`](core/config.py) | Loads `.env` (`GEMINI_API_KEY`, `ORION_MODEL`, limits, paths) |
| [`core/schemas.py`](core/schemas.py) | Pydantic models + DAG cycle/dependency validation |
| [`core/llm.py`](core/llm.py) | `BaseLLM` interface, `GeminiLLM` (`google-genai`), `MockLLM`, `BudgetedLLM` |
| [`core/db.py`](core/db.py) | SQLite WAL persistence (`runs`, `tasks`, `events`, `lessons`, `approvals`) |
| [`core/events.py`](core/events.py) | Decision trace persistence + live SSE queue broadcasting |
| [`core/orchestrator.py`](core/orchestrator.py) | Non-LLM state machine, parallel batching, retry/replan/HITL logic |
| [`agents/base.py`](agents/base.py) | Structured Pydantic validation + single-attempt JSON repair |
| [`agents/planner.py`](agents/planner.py) | Goal + past SQLite lessons -> Task DAG |
| [`agents/executor.py`](agents/executor.py) | Tool selection -> `ToolRegistry` call -> cited synthesis |
| [`agents/critic.py`](agents/critic.py) | Result scoring (`0–1`), verdict (`pass/retry/replan`), contradiction detection |
| [`agents/replanner.py`](agents/replanner.py) | Plan repair, recovery tasks, verification tasks, dependency rewiring |
| [`agents/writer.py`](agents/writer.py) | Executive Markdown report with inline `[n]` citations |
| [`tools/safety.py`](tools/safety.py) | Tool allowlist, `/workspace` sandbox, prompt-injection delimiter guard |
| [`tools/registry.py`](tools/registry.py) | Retries with exponential backoff, fallback routing, fault injection |
| [`tools/web_search.py`](tools/web_search.py) | DuckDuckGo search with 12s timeout + untrusted data sanitization |
| [`tools/page_fetch.py`](tools/page_fetch.py) | `httpx` + `trafilatura` extraction + untrusted data sanitization |
| [`tools/calculator.py`](tools/calculator.py) | Safe AST-based math evaluator (no arbitrary `eval`/`exec`) |
| [`tools/file_io.py`](tools/file_io.py) | Sandboxed file read/write inside `workspace/` |
| [`api/app.py`](api/app.py) | FastAPI REST + SSE endpoints (`/runs`, `/stream`, `/approve`, `/report`) |
| [`frontend/`](frontend/) | Dark-theme single-page dashboard (DAG graph, trace, report, HITL modal) |
| [`tests/`](tests/) | Unit, integration, failure-injection, safety, and API tests (`pytest`) |

---

## 4. API Endpoints

| Method & Path | Purpose |
|---|---|
| `GET /` | Serves the single-page ORION dashboard |
| `GET /health` | Server & LLM configuration health check |
| `POST /runs` | Starts an autonomous run (`goal`, optional fault-injection `options`) |
| `GET /runs/{id}/stream` | Live Server-Sent Events (SSE) decision trace stream |
| `POST /runs/{id}/approve` | Approves or denies a paused human-in-the-loop action |
| `GET /runs` | Lists historical runs and metrics |
| `GET /runs/{id}` | Full run state, DAG tasks, events, pending approvals, and report |
| `GET /runs/{id}/report` | Downloads the final Markdown report (`.md`) |

---

## 5. How to Run & Verify

### Start the App
```powershell
.\.venv\Scripts\python.exe run.py
```
Then open **http://127.0.0.1:8000** in your browser.

### Run Automated Tests
```powershell
.\.venv\Scripts\python.exe -m pytest -v --cov=core --cov=agents --cov=tools --cov=api
```

### Demo Scenarios Built Into the Dashboard
1. **Demo A (Normal):** *"Compare Flask, Django and FastAPI and recommend one for a beginner."*
2. **Demo B (Failure Recovery):** Forces `web_search` to fail -> retries -> falls back to `page_fetch` -> Replanner adapts the DAG.
3. **Demo C (Contradiction):** Injects disagreeing sources -> Critic flags contradiction -> Replanner adds `t_verify` verification task.
4. **HITL Safety Gate:** Triggers an outside-workspace write -> UI pauses (`PAUSED_FOR_APPROVAL`) and opens the Approve/Deny modal.
