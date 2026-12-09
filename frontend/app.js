(() => {
  const state = {
    activeRunId: null,
    eventSource: null,
    pollTimer: null,
    pendingApprovalId: null,
    options: {
      simulate_tool_failure: null,
      simulate_contradiction: false,
      simulate_risky_write: false,
    },
    events: [],
  };

  const els = {
    llmBadge: document.getElementById("llmBadge"),
    runStateBadge: document.getElementById("runStateBadge"),
    goalForm: document.getElementById("goalForm"),
    goalInput: document.getElementById("goalInput"),
    startBtn: document.getElementById("startBtn"),
    activeFlags: document.getElementById("activeFlags"),
    errorBanner: document.getElementById("errorBanner"),
    activeRunId: document.getElementById("activeRunId"),
    metricSteps: document.getElementById("metricSteps"),
    metricReplans: document.getElementById("metricReplans"),
    metricTools: document.getElementById("metricTools"),
    metricLlm: document.getElementById("metricLlm"),
    metricTime: document.getElementById("metricTime"),
    metricSuccess: document.getElementById("metricSuccess"),
    historyList: document.getElementById("historyList"),
    refreshHistoryBtn: document.getElementById("refreshHistoryBtn"),
    dagContainer: document.getElementById("dagContainer"),
    traceList: document.getElementById("traceList"),
    eventCount: document.getElementById("eventCount"),
    reportContent: document.getElementById("reportContent"),
    downloadReportBtn: document.getElementById("downloadReportBtn"),
    approvalModal: document.getElementById("approvalModal"),
    approvalAction: document.getElementById("approvalAction"),
    approvalTarget: document.getElementById("approvalTarget"),
    approvalReason: document.getElementById("approvalReason"),
    approveBtn: document.getElementById("approveBtn"),
    denyBtn: document.getElementById("denyBtn"),
  };

  function showError(msg) {
    if (!msg) {
      els.errorBanner.classList.add("hidden");
      els.errorBanner.textContent = "";
      return;
    }
    els.errorBanner.textContent = msg;
    els.errorBanner.classList.remove("hidden");
  }

  function escapeHtml(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function renderMarkdown(md) {
    if (!md) return '<div class="empty-state">The cited Markdown report will appear here once completed.</div>';
    const lines = md.replace(/\r\n/g, "\n").split("\n");
    let html = "";
    let inList = false;
    let inTable = false;

    const inlineFormat = (s) =>
      escapeHtml(s)
        .replace(/`([^`]+)`/g, "<code>$1</code>")
        .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
        .replace(/\*([^*]+)\*/g, "<em>$1</em>")
        .replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>')
        .replace(/(^|\s)(https?:\/\/[^\s<]+)/g, '$1<a href="$2" target="_blank" rel="noopener">$2</a>');

    for (const rawLine of lines) {
      const line = rawLine.trimEnd();
      if (line.startsWith("|") && line.endsWith("|")) {
        if (/^\|[\s:-]+\|/.test(line.replace(/[^|\s:-]/g, ""))) {
          continue;
        }
        if (inList) {
          html += "</ul>";
          inList = false;
        }
        const cells = line.slice(1, -1).split("|").map((c) => c.trim());
        if (!inTable) {
          inTable = true;
          html += "<table><thead><tr>" + cells.map((c) => `<th>${inlineFormat(c)}</th>`).join("") + "</tr></thead><tbody>";
        } else {
          html += "<tr>" + cells.map((c) => `<td>${inlineFormat(c)}</td>`).join("") + "</tr>";
        }
        continue;
      } else if (inTable) {
        html += "</tbody></table>";
        inTable = false;
      }

      if (line.startsWith("### ")) {
        if (inList) { html += "</ul>"; inList = false; }
        html += `<h3>${inlineFormat(line.slice(4))}</h3>`;
      } else if (line.startsWith("## ")) {
        if (inList) { html += "</ul>"; inList = false; }
        html += `<h2>${inlineFormat(line.slice(3))}</h2>`;
      } else if (line.startsWith("# ")) {
        if (inList) { html += "</ul>"; inList = false; }
        html += `<h1>${inlineFormat(line.slice(2))}</h1>`;
      } else if (line.startsWith("- ") || line.startsWith("* ")) {
        if (!inList) { html += "<ul>"; inList = true; }
        html += `<li>${inlineFormat(line.slice(2))}</li>`;
      } else if (line.startsWith("> ")) {
        if (inList) { html += "</ul>"; inList = false; }
        html += `<blockquote>${inlineFormat(line.slice(2))}</blockquote>`;
      } else if (!line.trim()) {
        if (inList) { html += "</ul>"; inList = false; }
      } else {
        if (inList) { html += "</ul>"; inList = false; }
        html += `<p>${inlineFormat(line)}</p>`;
      }
    }
    if (inList) html += "</ul>";
    if (inTable) html += "</tbody></table>";
    return html;
  }

  function updateStateBadge(status) {
    els.runStateBadge.textContent = status || "IDLE";
    els.runStateBadge.className = "pill";
    if (status === "DONE") els.runStateBadge.classList.add("pill-done");
    else if (status === "FAILED") els.runStateBadge.classList.add("pill-failed");
    else if (status === "REPLANNING") els.runStateBadge.classList.add("pill-warn");
    else if (status === "PAUSED_FOR_APPROVAL") els.runStateBadge.classList.add("pill-approval");
    else if (status && status !== "IDLE") els.runStateBadge.classList.add("pill-running");
    else els.runStateBadge.classList.add("pill-idle");
  }

  function updateMetrics(m) {
    if (!m) return;
    els.metricSteps.textContent = `${m.steps_completed ?? 0} / ${m.steps_total ?? 0}`;
    els.metricReplans.textContent = String(m.replans ?? 0);
    els.metricTools.textContent = String(m.tool_calls ?? 0);
    els.metricLlm.textContent = `${m.llm_calls ?? 0} / 25`;
    els.metricTime.textContent = `${Number(m.duration_seconds ?? 0).toFixed(1)}s`;
    els.metricSuccess.textContent = `${Math.round((m.success_rate ?? 0) * 100)}%`;
  }

  function renderDag(tasks) {
    if (!tasks || tasks.length === 0) {
      els.dagContainer.innerHTML = '<div class="empty-state">Submit a goal to generate and watch ORION\'s task graph.</div>';
      return;
    }

    const byId = Object.fromEntries(tasks.map((t) => [t.id, t]));
    const levelOf = {};
    const computeLevel = (id, visiting = new Set()) => {
      if (levelOf[id] !== undefined) return levelOf[id];
      if (visiting.has(id)) return 0;
      visiting.add(id);
      const t = byId[id];
      if (!t || !t.deps || t.deps.length === 0) {
        levelOf[id] = 0;
        return 0;
      }
      const maxDep = Math.max(...t.deps.map((d) => (byId[d] ? computeLevel(d, visiting) : 0)));
      levelOf[id] = maxDep + 1;
      return levelOf[id];
    };
    tasks.forEach((t) => computeLevel(t.id));

    const columns = [];
    tasks.forEach((t) => {
      const col = levelOf[t.id] || 0;
      if (!columns[col]) columns[col] = [];
      columns[col].push(t);
    });

    const canvas = document.createElement("div");
    canvas.className = "dag-canvas";
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("class", "dag-svg");
    canvas.appendChild(svg);

    const nodeEls = {};
    columns.forEach((colTasks) => {
      if (!colTasks) return;
      const colDiv = document.createElement("div");
      colDiv.className = "dag-col";
      colTasks.forEach((t) => {
        const card = document.createElement("div");
        card.className = `task-node status-${t.status}`;
        card.dataset.taskId = t.id;
        const scoreText = t.score !== null && t.score !== undefined ? `score: ${Number(t.score).toFixed(2)}` : t.tool_hint;
        card.innerHTML = `
          <div class="task-node-top">
            <span class="task-id mono">${escapeHtml(t.id)}</span>
            <span class="pill pill-muted">${escapeHtml(t.status)}</span>
          </div>
          <div class="task-desc">${escapeHtml(t.description)}</div>
          <div class="task-foot">
            <span class="mono">${escapeHtml(t.tool_hint)}</span>
            <span>${escapeHtml(scoreText)}</span>
          </div>
        `;
        colDiv.appendChild(card);
        nodeEls[t.id] = card;
      });
      canvas.appendChild(colDiv);
    });

    els.dagContainer.innerHTML = "";
    els.dagContainer.appendChild(canvas);

    // Draw SVG dependency edges after layout
    requestAnimationFrame(() => {
      const cRect = canvas.getBoundingClientRect();
      svg.setAttribute("width", String(canvas.scrollWidth));
      svg.setAttribute("height", String(canvas.scrollHeight));
      tasks.forEach((t) => {
        (t.deps || []).forEach((depId) => {
          const fromEl = nodeEls[depId];
          const toEl = nodeEls[t.id];
          if (!fromEl || !toEl) return;
          const r1 = fromEl.getBoundingClientRect();
          const r2 = toEl.getBoundingClientRect();
          const x1 = r1.right - cRect.left;
          const y1 = r1.top + r1.height / 2 - cRect.top;
          const x2 = r2.left - cRect.left;
          const y2 = r2.top + r2.height / 2 - cRect.top;
          const cx = (x1 + x2) / 2;
          const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
          path.setAttribute("d", `M ${x1} ${y1} C ${cx} ${y1}, ${cx} ${y2}, ${x2} ${y2}`);
          path.setAttribute("fill", "none");
          path.setAttribute("stroke", "#475569");
          path.setAttribute("stroke-width", "1.8");
          svg.appendChild(path);
        });
      });
    });
  }

  function renderTrace(events) {
    els.eventCount.textContent = `${events.length} events`;
    if (!events.length) {
      els.traceList.innerHTML = '<li class="empty-state">Waiting for agent decisions...</li>';
      return;
    }
    els.traceList.innerHTML = events
      .map((ev) => {
        const timeStr = ev.ts ? new Date(ev.ts).toLocaleTimeString() : "";
        return `
          <li class="trace-item agent-${escapeHtml(ev.agent)}">
            <div class="trace-head">
              <span class="trace-agent">${escapeHtml(ev.agent)} · <span class="mono muted">${escapeHtml(ev.type)}</span></span>
              <span class="muted mono">${escapeHtml(timeStr)}</span>
            </div>
            <div class="trace-reason">${escapeHtml(ev.reasoning)}</div>
          </li>
        `;
      })
      .join("");
    els.traceList.scrollTop = els.traceList.scrollHeight;
  }

  function showApprovalModal(approval) {
    if (!approval) return;
    state.pendingApprovalId = approval.id;
    els.approvalAction.textContent = approval.action;
    els.approvalTarget.textContent = approval.target;
    els.approvalReason.textContent = approval.reason;
    els.approvalModal.classList.remove("hidden");
  }

  function hideApprovalModal() {
    state.pendingApprovalId = null;
    els.approvalModal.classList.add("hidden");
  }

  async function fetchHealth() {
    try {
      const res = await fetch("/health");
      const data = await res.json();
      if (data.llm_configured) {
        els.llmBadge.textContent = `LLM: ${data.model}`;
        els.llmBadge.className = "pill pill-done";
      } else {
        els.llmBadge.textContent = "LLM Key Missing (.env)";
        els.llmBadge.className = "pill pill-warn";
      }
    } catch {
      els.llmBadge.textContent = "Server Offline";
      els.llmBadge.className = "pill pill-failed";
    }
  }

  async function refreshHistory() {
    try {
      const res = await fetch("/runs");
      const runs = await res.json();
      if (!runs.length) {
        els.historyList.innerHTML = '<li class="empty-state">No runs yet.</li>';
        return;
      }
      els.historyList.innerHTML = runs
        .map((r) => {
          const activeClass = r.id === state.activeRunId ? "selected" : "";
          const badgeClass =
            r.status === "DONE" ? "pill-done" : r.status === "FAILED" ? "pill-failed" : "pill-running";
          return `
            <li class="history-item ${activeClass}" data-run-id="${escapeHtml(r.id)}">
              <div class="history-goal">${escapeHtml(r.goal)}</div>
              <div class="history-meta">
                <span class="pill ${badgeClass}">${escapeHtml(r.status)}</span>
                <span class="mono">${Number(r.metrics?.duration_seconds ?? 0).toFixed(1)}s</span>
              </div>
            </li>
          `;
        })
        .join("");

      els.historyList.querySelectorAll(".history-item").forEach((item) => {
        item.addEventListener("click", () => loadRun(item.dataset.runId));
      });
    } catch (err) {
      console.error("Failed to fetch run history", err);
    }
  }

  async function syncRunSnapshot(runId) {
    const res = await fetch(`/runs/${runId}`);
    if (!res.ok) return;
    const detail = await res.json();
    if (state.activeRunId !== runId) return;

    els.activeRunId.textContent = detail.id;
    updateStateBadge(detail.status);
    updateMetrics(detail.metrics);
    renderDag(detail.tasks);

    if (detail.events && detail.events.length >= state.events.length) {
      state.events = detail.events;
      renderTrace(state.events);
    }

    if (detail.report_md) {
      els.reportContent.innerHTML = renderMarkdown(detail.report_md);
      els.downloadReportBtn.disabled = false;
    } else {
      els.reportContent.innerHTML = '<div class="empty-state">The cited Markdown report will appear here once completed.</div>';
      els.downloadReportBtn.disabled = true;
    }

    if (detail.pending_approvals && detail.pending_approvals.length > 0) {
      showApprovalModal(detail.pending_approvals[0]);
    }
  }

  function stopStreaming() {
    if (state.eventSource) {
      state.eventSource.close();
      state.eventSource = null;
    }
    if (state.pollTimer) {
      clearInterval(state.pollTimer);
      state.pollTimer = null;
    }
  }

  async function loadRun(runId) {
    stopStreaming();
    state.activeRunId = runId;
    state.events = [];
    hideApprovalModal();
    await syncRunSnapshot(runId);
    await refreshHistory();

    // Open SSE stream for live updates
    const es = new EventSource(`/runs/${runId}/stream`);
    state.eventSource = es;

    es.addEventListener("trace", (msg) => {
      const ev = JSON.parse(msg.data);
      if (!state.events.some((e) => e.id === ev.id)) {
        state.events.push(ev);
        renderTrace(state.events);
      }
      if (ev.type === "approval_required" && ev.payload?.approval) {
        showApprovalModal(ev.payload.approval);
      }
      if (ev.type === "approval_resolved") {
        hideApprovalModal();
      }
      if (ev.payload?.tasks) {
        renderDag(ev.payload.tasks);
      }
      if (ev.payload?.metrics) {
        updateMetrics(ev.payload.metrics);
      }
      if (ev.type === "state_change" && ev.payload?.to) {
        updateStateBadge(ev.payload.to);
      }
      // Refresh full snapshot on key milestones
      if (["plan_created", "task_started", "task_completed", "plan_updated", "report_completed", "run_failed"].includes(ev.type)) {
        syncRunSnapshot(runId);
      }
    });

    es.addEventListener("run_end", async () => {
      stopStreaming();
      await syncRunSnapshot(runId);
      await refreshHistory();
      els.startBtn.disabled = false;
    });

    es.onerror = () => {
      // EventSource automatically reconnects unless closed; if run ended, close
      syncRunSnapshot(runId);
    };

    state.pollTimer = setInterval(() => syncRunSnapshot(runId), 1500);
  }

  async function startRun(goal) {
    showError("");
    stopStreaming();
    state.activeRunId = null;
    state.events = [];
    hideApprovalModal();
    updateStateBadge("PLANNING");
    els.activeRunId.textContent = "starting...";
    updateMetrics({ steps_completed: 0, steps_total: 0, replans: 0, tool_calls: 0, llm_calls: 0, duration_seconds: 0, success_rate: 0 });
    renderDag([]);
    renderTrace([]);
    els.reportContent.innerHTML = '<div class="empty-state">ORION is researching and compiling the report...</div>';
    els.downloadReportBtn.disabled = true;
    els.startBtn.disabled = true;
    try {
      const res = await fetch("/runs", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ goal, options: state.options }),
      });
      const data = await res.json();
      if (!res.ok) {
        throw new Error(data.detail || "Failed to start run.");
      }
      await loadRun(data.run_id);
    } catch (err) {
      showError(err.message);
      els.startBtn.disabled = false;
    }
  }

  function updatePresetFlagsLabel() {
    const flags = [];
    if (state.options.simulate_tool_failure) flags.push(`Fault: ${state.options.simulate_tool_failure} down`);
    if (state.options.simulate_contradiction) flags.push("Mode: Contradiction injection");
    if (state.options.simulate_risky_write) flags.push("Mode: Risky outside-workspace write");
    els.activeFlags.textContent = flags.join(" · ");
  }

  document.querySelectorAll(".chip[data-preset]").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".chip[data-preset]").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      const preset = btn.dataset.preset;
      state.options = {
        simulate_tool_failure: null,
        simulate_contradiction: false,
        simulate_risky_write: false,
      };
      if (preset === "normal") {
        els.goalInput.value = "Compare Flask, Django and FastAPI and recommend one for a beginner.";
      } else if (preset === "failure") {
        els.goalInput.value = "Compare Flask, Django and FastAPI and recommend one for a beginner.";
        state.options.simulate_tool_failure = "web_search";
      } else if (preset === "contradiction") {
        els.goalInput.value = "Evaluate Framework X performance and recommend whether beginners should adopt it.";
        state.options.simulate_contradiction = true;
      } else if (preset === "approval") {
        els.goalInput.value = "Compare Flask and FastAPI and write the summary report outside workspace.";
        state.options.simulate_risky_write = true;
      }
      updatePresetFlagsLabel();
    });
  });

  els.goalForm.addEventListener("submit", (e) => {
    e.preventDefault();
    const goal = els.goalInput.value.trim();
    if (!goal) return;
    startRun(goal);
  });

  els.refreshHistoryBtn.addEventListener("click", refreshHistory);

  els.downloadReportBtn.addEventListener("click", () => {
    if (!state.activeRunId) return;
    window.location.href = `/runs/${state.activeRunId}/report`;
  });

  async function submitApproval(approved) {
    if (!state.activeRunId || !state.pendingApprovalId) return;
    const approvalId = state.pendingApprovalId;
    hideApprovalModal();
    await fetch(`/runs/${state.activeRunId}/approve`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ approval_id: approvalId, approved }),
    });
  }

  els.approveBtn.addEventListener("click", () => submitApproval(true));
  els.denyBtn.addEventListener("click", () => submitApproval(false));

  // Initial load
  fetchHealth();
  refreshHistory();
})();
