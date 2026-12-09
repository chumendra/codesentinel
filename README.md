# ORION — Autonomous Research & Action Operator

> *"A chatbot answers. ORION finishes the job, and fixes itself when something goes wrong."*

**ORION** is an autonomous multi-agent system built with Python, FastAPI, Pydantic, SQLite, Gemini (`google-genai`), and a real-time Server-Sent Events (SSE) dark-theme dashboard. Give ORION one high-level goal and it plans a dependency-aware DAG, executes independent tasks in parallel using sandboxed tools, critiques its own outputs, automatically retries/falls back/replans on failures or contradictions, enforces human approval for risky actions, persists cross-run lessons in SQLite, and produces a cited Markdown report with a complete Decision Trace.

---

## Architecture

```mermaid
flowchart TD
    User["User Goal (UI / POST /runs)"] --> API["FastAPI + SSE (/runs/{id}/stream)"]
    API --> Orch["Orchestrator State Machine (Non-LLM)"]
    SQLite[("SQLite DB: runs, tasks, events, lessons, approvals")] <--> Orch

    Orch -->|"1. Retrieve lessons + plan"| Planner["Planner Agent"]
    Planner -->|"DAG JSON"| Orch

    Orch -->|"2. Parallel batch (asyncio.gather)"| Executor["Executor Agent"]
    Executor <-->|"Allowlisted Tools + Retry/Fallback"| Tools["Tools: web_search, page_fetch, calculator, file_io"]
    Tools -->|"Outside /workspace"| HITL["PAUSED_FOR_APPROVAL (UI Modal)"]
    HITL -->|"POST /runs/{id}/approve"| Orch

    Executor -->|"Result + Sources + Confidence"| Critic["Critic Agent"]
    Critic -->|"Score >= 0.6 & Pass"| Orch
    Critic -->|"Score < 0.6 / Tool Failure / Contradiction"| Replanner["Replanner Agent"]
    Replanner -->|"Modified DAG + Reason"| Orch

    Orch -->|"All tasks done or Concise Mode"| Writer["Writer Agent"]
    Writer -->|"Cited Markdown Report"| API
```

---

## Quick Start (< 5 Minutes)

### Prerequisites
- Python **3.11+**
- A Google Gemini API key (`GEMINI_API_KEY`)

### 1. Create virtual environment & install dependencies
```bash
python -m venv .venv
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
# macOS / Linux:
# source .venv/bin/activate

pip install -r requirements.txt
```

### 2. Configure environment
```bash
# Windows PowerShell:
Copy-Item .env.example .env
# macOS / Linux:
# cp .env.example .env
```
Open `.env` and set your Gemini API key:
```ini
GEMINI_API_KEY=your_actual_gemini_api_key
ORION_MODEL=gemini-3.5-flash-lite
ORION_PORT=8000
```

### 3. Run ORION (single command)
```bash
python run.py
# or: make run
```
Open **http://127.0.0.1:8000** in your browser.

---

## Project Structure

```text
├── agents/          # Specialist agents (Planner, Executor, Critic, Replanner, Writer) + 1-shot JSON repair
├── api/             # FastAPI endpoints & SSE streaming (/runs, /runs/{id}/stream, /approve, /report)
├── core/            # Config, Pydantic schemas, SQLite DB, EventBus, LLM abstraction, Orchestrator
├── frontend/        # Vanilla HTML + CSS + JS dark-theme single-page dashboard
├── tests/           # Pytest unit, integration, failure-injection, safety & API tests
├── tools/           # web_search (DuckDuckGo), page_fetch (httpx+trafilatura), calculator, file_io, safety
├── workspace/       # Sandboxed directory for file read/write operations
├── run.py           # Single-command server launcher
└── Makefile         # install, run, test targets
```

---

## Demo Scenarios

Click any preset chip in the dashboard (or submit your own goal):

1. **Demo A (Normal Run):** `"Compare Flask, Django and FastAPI and recommend one for a beginner."`
   - Planner decomposes into parallel research tasks + quantitative synthesis.
   - Executor runs `web_search` / `calculator`; Critic scores outputs; Writer delivers a cited report downloadable as `.md`.
2. **Demo B (Tool Failure Recovery):** Click **Demo B: Tool Failure + Replan** (`simulate_tool_failure: "web_search"`).
   - `web_search` fails -> retries with exponential backoff -> falls back to `page_fetch` -> Replanner visibly updates the DAG and logs its reasoning.
3. **Demo C (Contradiction Resolution):** Click **Demo C: Contradiction + Verify** (`simulate_contradiction: true`).
   - Critic flags conflicting claims (`contradiction_detected: true`, score `< 0.6`) -> Replanner adds a verification task (`t_verify`) against authoritative docs and rewires dependent tasks.
4. **Safety / HITL Approval:** Click **HITL: Risky Write Approval** (`simulate_risky_write: true`).
   - Attempting to write outside `/workspace` pauses the orchestrator (`PAUSED_FOR_APPROVAL`) and opens an Approve / Deny popup in the UI.

---

## Running Tests

```bash
pytest -v --cov=core --cov=agents --cov=tools --cov=api
# or: make test
```

All tests use `MockLLM` (`core/llm.py`) and mocked network fixtures so the suite runs deterministically offline.

---

## Guardrails & Safety
- **Hard run limits:** max **25** LLM calls, max **3** replans, max **5 minutes** runtime (switches to concise mode when budget is nearly exhausted).
- **Prompt-injection guard:** all fetched web content is scanned for injection patterns and wrapped in `<untrusted_web_data>` delimiters.
- **Tool allowlist & workspace sandbox:** only `web_search`, `page_fetch`, `calculator`, `file_read`, and `file_write` are allowed; file access outside `/workspace` requires human approval.
- **API key isolation:** `GEMINI_API_KEY` stays strictly on the backend and is never sent to the browser.
