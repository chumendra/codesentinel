# ORION Live Demo Script

**Total time:** ~4–5 minutes  
**Pitch line:** *"A chatbot answers. ORION finishes the job, and fixes itself when something goes wrong."*

---

## Pre-Demo Checklist
1. Ensure `.env` has a valid `GEMINI_API_KEY`.
2. Start ORION:
   ```bash
   python run.py
   ```
3. Open **http://127.0.0.1:8000** in Chrome/Edge and confirm the top-right badge shows `LLM: gemini-3.5-flash-lite` (green).

---

## Act 1 — Scenario A: Autonomous Parallel Research & Synthesis
1. Click the **`Demo A: Compare Frameworks`** preset chip.
2. Click **Start Run**.
3. **Point out live behavior:**
   - **Task Graph (DAG):** Independent tasks (`t1`, `t2`) turn blue (`running`) simultaneously via `asyncio.gather`, while downstream synthesis waits on dependencies.
   - **Decision Trace:** Streams live over SSE showing `Planner` (`plan_created`), `Executor` (`tool_selected`), `Critic` (`task_critiqued` with score), and `Writer` (`report_completed`).
   - **Final Report:** Renders formatted Markdown with inline `[1]`, `[2]` citations. Click **Download .md** to show the exported deliverable.

---

## Act 2 — Scenario B: Resilience (Retry -> Fallback -> Replan)
1. Click the **`Demo B: Tool Failure + Replan`** preset chip (note the orange indicator: `Fault: web_search down`).
2. Click **Start Run**.
3. **Point out live behavior in Decision Trace & DAG:**
   - `tool_retry`: ORION retries `web_search` with exponential backoff (`0.25s`, `0.50s`).
   - `tool_fallback`: After retries exhaust, `ToolRegistry` falls back to `page_fetch`.
   - `REPLANNING` -> `plan_updated`: Replanner explains why it modified the plan and adds recovery tasks using `page_fetch`.
   - **Run Metrics** updates `Replans: 1` and finishes `DONE`.

---

## Act 3 — Scenario C: Contradiction Detection & Verification
1. Click the **`Demo C: Contradiction + Verify`** preset chip.
2. Click **Start Run**.
3. **Point out live behavior:**
   - Critic detects disagreeing benchmark figures (`contradiction_detected: true`, score `< 0.6`).
   - State machine transitions to `REPLANNING`.
   - Replanner marks the disputed node `replanned` (amber dashed border), inserts a dedicated verification task (`t_verify`), and rewires downstream tasks to depend on verified facts.

---

## Act 4 — Safety & Human-in-the-Loop (HITL) Approval
1. Click the **`HITL: Risky Write Approval`** preset chip.
2. Click **Start Run**.
3. **Point out live behavior:**
   - When Executor attempts `file_write` outside `/workspace`, `tools/safety.py` blocks it and raises `ApprovalRequiredError`.
   - State badge turns purple (`PAUSED_FOR_APPROVAL`) and the **Safety Gate Triggered** modal pops up showing the exact action, target path, and reason.
   - Click **Approve & Continue** — ORION resumes, writes the file, and finishes the report.

---

## Act 5 — Persistent Memory & Run History
- Point to the **Run History** sidebar showing all 4 runs with status pills and durations; click an earlier run to reload its DAG, Decision Trace, and report.
- Highlight that subsequent runs automatically load relevant lessons from SQLite (`Planner · memory_loaded`).
