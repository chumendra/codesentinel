const MAX_CODE_CHARS = 8000;
const STORAGE_KEYS = {
  history: 'codesentinel_history_v1',
  rubric: 'codesentinel_rubric_v1',
  gate: 'codesentinel_gate_v1',
  liveUrl: 'codesentinel_live_url_v1'
};

const PRESETS = {
  sql: {
    language: 'javascript',
    framework: 'node:test',
    code: `export async function getUserByEmail(db, req) {
  const email = req.query.email;
  const query = \`SELECT id, name, role FROM users WHERE email = '\${email}'\`;
  const rows = await db.execute(query);
  return rows[0];
}`
  },
  xss: {
    language: 'javascript',
    framework: 'node:test',
    code: `export function renderProfileBio(container, user) {
  const target = document.querySelector(container);
  target.innerHTML = \`<div class="bio"><h3>\${user.name}</h3><p>\${user.bio}</p></div>\`;
}`
  },
  secret: {
    language: 'python',
    framework: 'pytest',
    code: `import urllib.request

API_SECRET_TOKEN = "demo-hardcoded-secret-token-replace-with-env"

def fetch_report(user_id):
    url = f"https://internal.example.local/reports?user={user_id}&token={API_SECRET_TOKEN}"
    return urllib.request.urlopen(url).read().decode("utf-8")`
  },
  cmd: {
    language: 'python',
    framework: 'pytest',
    code: `import subprocess

def ping_host(hostname):
    cmd = f"ping -c 1 {hostname}"
    return subprocess.check_output(cmd, shell=True, text=True)`
  }
};

const RUBRIC_ITEMS = [
  { id: 'quality', label: 'Code Quality — Modular pure validation, clean error handling, zero unused code' },
  { id: 'security', label: 'Security — GEMINI_API_KEY strictly on server, input capped at 8,000 chars, zero innerHTML' },
  { id: 'efficiency', label: 'Efficiency — Zero external npm dependencies, fast cold start, strict JSON schema output' },
  { id: 'testing', label: 'Testing — 10+ automated node:test unit & API handler tests passing via npm test' },
  { id: 'accessibility', label: 'Accessibility — Skip link, semantic landmarks, labelled controls, ARIA live region, high contrast' },
  { id: 'alignment', label: 'Problem Alignment — Solves Challenge 4 Developer Tools & AI Engineering end-to-end' }
];

const GATE_ITEMS = [
  { id: 'email', label: 'Submission email matches registration (chumendra.patel@rungta.org) with zero blank fields' },
  { id: 'public_repo', label: 'GitHub repository is Public (verified in incognito browser)' },
  { id: 'one_branch', label: 'GitHub repository has exactly 1 branch (main only)' },
  { id: 'repo_size', label: 'Repository size is well under 10 MB (no node_modules or build bloat committed)' },
  { id: 'git_suffix', label: 'Submitted GitHub URL ends with .git' },
  { id: 'live_url', label: 'Deployed Vercel URL loads cleanly in incognito and on mobile data' },
  { id: 'no_secrets', label: 'Secret scan verified: zero API keys in code, logs, or git history' },
  { id: 'linkedin', label: 'Public LinkedIn post published naming Challenge 4 + how CodeSentinel fits + live URL' }
];

const PHASE_PROMPTS = [
  {
    title: 'Phase 1 · Repo & Schema Contract',
    body: 'Initialize single-branch main repo with .gitignore (.env, node_modules), strict JSON contract, and pure validation in /lib/validate.js.'
  },
  {
    title: 'Phase 2 · Accessible Light UI & Mock Server',
    body: 'Build /public HTML/CSS/JS with skip link, ARIA live region, textContent-only rendering, presets, and dev-server.js supporting npm run mock.'
  },
  {
    title: 'Phase 3 · Server-Side Gemini Integration',
    body: 'Wire /api/review.js to Gemini structured JSON output using process.env.GEMINI_API_KEY, strict timeouts, and sanitized HTTP error responses.'
  },
  {
    title: 'Phase 4 · node:test Suite & Security Audit',
    body: 'Verify 10+ tests via npm test, run git grep secret checks, confirm single branch main, and deploy Attempt 1 before 4:45 PM.'
  }
];

const PRD_MARKDOWN = `# CodeSentinel — PromptWars Challenge 4 PRD

## Theme
Challenge 4: Developer Tools & AI Engineering

## Problem & Solution
Engineers often paste code snippets into generic chat tools that return unstructured prose, leak secrets if called client-side, or skip unit tests. CodeSentinel provides a structured, server-guarded security & code quality workbench returning severity-ranked findings, hardened code fixes, and runnable unit tests.

## Architecture
- Frontend: Semantic plain HTML/CSS/JS in /public (textContent-only DOM updates, skip link, ARIA live region)
- Serverless API: /api/review.js (Vercel Node.js, zero npm dependencies)
- Validation: /lib/validate.js (pure functions: non-empty check, 8,000 char cap, language & framework allowlists)
- AI Service: /lib/gemini.js (server-side process.env.GEMINI_API_KEY, structured JSON output)
- Offline Mock: /lib/mock.js + dev-server.js (USE_MOCK=true / npm run mock)
- Automated Tests: /tests/*.test.js via node --test (npm test)

## Judging Alignment
1. Code Quality: Modular separation across /lib, /api, /public, /tests.
2. Security: Server-only API key, input bounds, nosniff/DENY headers, zero innerHTML.
3. Efficiency: Zero npm dependencies, instant cold start, structured JSON schema.
4. Testing: Automated node:test unit & API handler coverage.
5. Accessibility: Keyboard-navigable tabs, labelled fields, high-contrast light theme, ARIA live announcements.
6. Problem Alignment: Directly augments developer security review & test authoring.`;

const state = {
  currentResult: null,
  severityFilter: 'all',
  outputTab: 'findings',
  isLoading: false
};

const els = {
  announcer: document.getElementById('live-announcer'),
  serverModeLabel: document.getElementById('server-mode-label'),
  navTabs: Array.from(document.querySelectorAll('.nav-tab')),
  views: Array.from(document.querySelectorAll('.workspace-view')),
  exportPackBtn: document.getElementById('export-pack-btn'),
  form: document.getElementById('review-form'),
  languageSelect: document.getElementById('language-select'),
  frameworkSelect: document.getElementById('framework-select'),
  codeInput: document.getElementById('code-input'),
  charCounter: document.getElementById('char-counter'),
  formError: document.getElementById('form-error'),
  formErrorText: document.getElementById('form-error-text'),
  retryBtn: document.getElementById('retry-btn'),
  analyzeBtn: document.getElementById('analyze-btn'),
  clearBtn: document.getElementById('clear-btn'),
  presetButtons: Array.from(document.querySelectorAll('[data-preset]')),
  historyList: document.getElementById('history-list'),
  resultsEmpty: document.getElementById('results-empty'),
  resultsSkeleton: document.getElementById('results-skeleton'),
  resultsContent: document.getElementById('results-content'),
  copyTestsBtn: document.getElementById('copy-tests-btn'),
  copyPatchBtn: document.getElementById('copy-patch-btn'),
  riskBadge: document.getElementById('risk-badge'),
  auditModeMeta: document.getElementById('audit-mode-meta'),
  summaryText: document.getElementById('summary-text'),
  scoreSecurity: document.getElementById('score-security'),
  scoreQuality: document.getElementById('score-quality'),
  scoreEfficiency: document.getElementById('score-efficiency'),
  findingsCount: document.getElementById('findings-count'),
  outputTabs: Array.from(document.querySelectorAll('[data-output-tab]')),
  severityButtons: Array.from(document.querySelectorAll('[data-severity]')),
  outputFindings: document.getElementById('output-findings'),
  outputPatch: document.getElementById('output-patch'),
  outputTests: document.getElementById('output-tests'),
  findingsList: document.getElementById('findings-list'),
  patchedCodeBlock: document.getElementById('patched-code-block'),
  testsCodeBlock: document.getElementById('tests-code-block'),
  rubricList: document.getElementById('rubric-list'),
  rubricScoreLabel: document.getElementById('rubric-score-label'),
  copyPrdBtn: document.getElementById('copy-prd-btn'),
  downloadPrdBtn: document.getElementById('download-prd-btn'),
  gateChecklist: document.getElementById('gate-checklist'),
  gateCountLabel: document.getElementById('gate-count-label'),
  liveUrlInput: document.getElementById('live-url-input'),
  linkedinOutput: document.getElementById('linkedin-output'),
  copyLinkedinBtn: document.getElementById('copy-linkedin-btn'),
  phasePromptsList: document.getElementById('phase-prompts-list')
};

function announce(message) {
  els.announcer.textContent = '';
  requestAnimationFrame(() => {
    els.announcer.textContent = message;
  });
}

function readStorage(key, fallback) {
  try {
    const raw = localStorage.getItem(key);
    return raw ? JSON.parse(raw) : fallback;
  } catch {
    return fallback;
  }
}

function writeStorage(key, value) {
  try {
    localStorage.setItem(key, JSON.stringify(value));
  } catch {
    // Ignore storage quota errors
  }
}

function updateCharCounter() {
  const len = els.codeInput.value.length;
  els.charCounter.textContent = `${len.toLocaleString()} / ${MAX_CODE_CHARS.toLocaleString()}`;
}

function showFormError(message) {
  els.formErrorText.textContent = message;
  els.formError.hidden = false;
  announce(`Error: ${message}`);
}

function clearFormError() {
  els.formError.hidden = true;
  els.formErrorText.textContent = '';
}

function switchPrimaryView(viewName) {
  for (const tab of els.navTabs) {
    const active = tab.dataset.view === viewName;
    tab.setAttribute('aria-selected', String(active));
    tab.tabIndex = active ? 0 : -1;
  }
  for (const panel of els.views) {
    panel.hidden = panel.id !== `view-${viewName}`;
  }
}

function setupKeyboardTabs() {
  els.navTabs.forEach((tab, index) => {
    tab.addEventListener('click', () => switchPrimaryView(tab.dataset.view));
    tab.addEventListener('keydown', (event) => {
      let nextIdx = null;
      if (event.key === 'ArrowRight') nextIdx = (index + 1) % els.navTabs.length;
      if (event.key === 'ArrowLeft') nextIdx = (index - 1 + els.navTabs.length) % els.navTabs.length;
      if (event.key === 'Home') nextIdx = 0;
      if (event.key === 'End') nextIdx = els.navTabs.length - 1;
      if (nextIdx !== null) {
        event.preventDefault();
        const target = els.navTabs[nextIdx];
        switchPrimaryView(target.dataset.view);
        target.focus();
      }
    });
  });
}

function setLoadingState(loading) {
  state.isLoading = loading;
  els.analyzeBtn.disabled = loading;
  els.analyzeBtn.textContent = loading ? 'Auditing Code…' : 'Run Security Audit';
  els.resultsSkeleton.hidden = !loading;
  if (loading) {
    els.resultsEmpty.hidden = true;
    els.resultsContent.hidden = true;
    announce('Running security audit and generating unit tests.');
  }
}

function setSeverityBadge(el, severity) {
  const normalized = ['critical', 'high', 'medium', 'low'].includes(severity) ? severity : 'medium';
  el.className = `severity-badge sev-${normalized}`;
  el.textContent = normalized.toUpperCase();
}

function renderFindingsList() {
  const result = state.currentResult;
  if (!result) return;

  const filtered =
    state.severityFilter === 'all'
      ? result.findings
      : result.findings.filter((item) => item.severity === state.severityFilter);

  if (filtered.length === 0) {
    const emptyItem = document.createElement('li');
    emptyItem.className = 'muted-empty';
    emptyItem.textContent = `No findings match the "${state.severityFilter}" severity filter.`;
    els.findingsList.replaceChildren(emptyItem);
    return;
  }

  const fragment = document.createDocumentFragment();
  for (const finding of filtered) {
    const card = document.createElement('li');
    card.className = 'finding-card';

    const head = document.createElement('div');
    head.className = 'finding-head';

    const titleGroup = document.createElement('div');
    titleGroup.className = 'finding-title-group';

    const badge = document.createElement('span');
    setSeverityBadge(badge, finding.severity);

    const title = document.createElement('span');
    title.className = 'finding-title';
    title.textContent = finding.title || finding.category || 'Finding';

    titleGroup.append(badge, title);

    const meta = document.createElement('span');
    meta.className = 'mono-meta';
    const lineText = finding.line ? `Line ${finding.line}` : 'General';
    meta.textContent = `${finding.id || 'CS'} · ${finding.category || 'Security'} · ${lineText}`;

    head.append(titleGroup, meta);

    const issueP = document.createElement('p');
    issueP.className = 'finding-detail';
    issueP.textContent = finding.issue;

    const fixP = document.createElement('p');
    fixP.className = 'finding-fix';
    const fixLabel = document.createElement('strong');
    fixLabel.textContent = 'Recommended Fix: ';
    fixP.append(fixLabel, document.createTextNode(finding.fix));

    card.append(head, issueP, fixP);
    fragment.appendChild(card);
  }

  els.findingsList.replaceChildren(fragment);
}

function switchOutputTab(tabName) {
  state.outputTab = tabName;
  for (const btn of els.outputTabs) {
    const active = btn.dataset.outputTab === tabName;
    btn.classList.toggle('active', active);
    btn.setAttribute('aria-selected', String(active));
  }
  els.outputFindings.hidden = tabName !== 'findings';
  els.outputPatch.hidden = tabName !== 'patch';
  els.outputTests.hidden = tabName !== 'tests';
}

function renderAuditResult(result) {
  state.currentResult = result;
  els.resultsEmpty.hidden = true;
  els.resultsSkeleton.hidden = true;
  els.resultsContent.hidden = false;

  setSeverityBadge(els.riskBadge, result.overallRisk);
  els.auditModeMeta.textContent = `Mode: ${(result.mode || 'live').toUpperCase()} · Findings: ${result.findings.length}`;
  els.summaryText.textContent = result.summary;

  const scores = result.scoreBreakdown || {};
  els.scoreSecurity.textContent = typeof scores.security === 'number' ? `${scores.security}/100` : '--';
  els.scoreQuality.textContent = typeof scores.quality === 'number' ? `${scores.quality}/100` : '--';
  els.scoreEfficiency.textContent = typeof scores.efficiency === 'number' ? `${scores.efficiency}/100` : '--';

  els.findingsCount.textContent = String(result.findings.length);
  els.patchedCodeBlock.textContent = result.patchedCode || '// No patch returned for this snippet.';
  els.testsCodeBlock.textContent = result.tests || '// No unit tests returned.';

  els.copyTestsBtn.disabled = !result.tests;
  els.copyPatchBtn.disabled = !result.patchedCode;

  renderFindingsList();
  switchOutputTab(state.outputTab);
  announce(`Audit complete. ${result.findings.length} findings returned. Overall risk: ${result.overallRisk}.`);
}

function saveAuditHistory(entry) {
  const existing = readStorage(STORAGE_KEYS.history, []);
  const next = [entry, ...existing].slice(0, 5);
  writeStorage(STORAGE_KEYS.history, next);
  renderHistory();
}

function renderHistory() {
  const items = readStorage(STORAGE_KEYS.history, []);
  if (!Array.isArray(items) || items.length === 0) {
    const li = document.createElement('li');
    li.className = 'muted-empty';
    li.textContent = 'No saved audits yet.';
    els.historyList.replaceChildren(li);
    return;
  }

  const fragment = document.createDocumentFragment();
  for (const item of items) {
    const li = document.createElement('li');
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'history-btn';

    const left = document.createElement('span');
    left.textContent = `${item.language.toUpperCase()} · ${item.preview}`;

    const right = document.createElement('span');
    right.className = 'mono-meta';
    right.textContent = `${item.result.findings.length} findings`;

    btn.append(left, right);
    btn.addEventListener('click', () => {
      els.languageSelect.value = item.language;
      els.frameworkSelect.value = item.testFramework || 'auto';
      els.codeInput.value = item.code;
      updateCharCounter();
      clearFormError();
      renderAuditResult(item.result);
    });
    li.appendChild(btn);
    fragment.appendChild(li);
  }
  els.historyList.replaceChildren(fragment);
}

async function runAudit() {
  clearFormError();
  const code = els.codeInput.value;
  const language = els.languageSelect.value;
  const testFramework = els.frameworkSelect.value;

  if (!code || code.trim().length === 0) {
    showFormError('Please paste code or choose a preset before running an audit.');
    els.codeInput.focus();
    return;
  }
  if (code.length > MAX_CODE_CHARS) {
    showFormError(`Code exceeds ${MAX_CODE_CHARS.toLocaleString()} characters. Please shorten the snippet.`);
    els.codeInput.focus();
    return;
  }

  setLoadingState(true);
  try {
    const response = await fetch('/api/review', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ code, language, testFramework })
    });
    const data = await response.json();
    if (!response.ok) {
      throw new Error(data?.error || `Request failed with status ${response.status}.`);
    }

    renderAuditResult(data);
    const previewLine = code.trim().split('\n')[0].slice(0, 42);
    saveAuditHistory({
      language,
      testFramework,
      code,
      preview: previewLine,
      result: data
    });
  } catch (err) {
    els.resultsEmpty.hidden = !state.currentResult;
    els.resultsContent.hidden = !state.currentResult;
    showFormError(err?.message || 'Unable to complete code review.');
  } finally {
    setLoadingState(false);
  }
}

function renderChecklist(items, storageKey, listEl, countEl, suffix) {
  const saved = readStorage(storageKey, {});
  const fragment = document.createDocumentFragment();

  const updateCount = () => {
    const checkedCount = items.filter((item) => Boolean(saved[item.id])).length;
    countEl.textContent = `${checkedCount} / ${items.length} ${suffix}`;
  };

  for (const item of items) {
    const li = document.createElement('li');
    li.className = 'check-item';

    const checkbox = document.createElement('input');
    checkbox.type = 'checkbox';
    checkbox.id = `${storageKey}-${item.id}`;
    checkbox.checked = Boolean(saved[item.id]);

    const label = document.createElement('label');
    label.htmlFor = checkbox.id;
    label.textContent = item.label;

    checkbox.addEventListener('change', () => {
      saved[item.id] = checkbox.checked;
      writeStorage(storageKey, saved);
      updateCount();
    });

    li.append(checkbox, label);
    fragment.appendChild(li);
  }

  listEl.replaceChildren(fragment);
  updateCount();
}

function updateLinkedinPost() {
  const liveUrl = (els.liveUrlInput.value || '').trim() || 'https://your-codesentinel-app.vercel.app';
  writeStorage(STORAGE_KEYS.liveUrl, liveUrl);

  els.linkedinOutput.value = [
    'Built CodeSentinel for PromptWars Challenge 4: Developer Tools & AI Engineering.',
    '',
    'What it does: Paste any code snippet, pick a language, and get severity-ranked security findings, a hardened code fix, and runnable unit tests in seconds.',
    '',
    'How it fits the developer workflow: Integrates server-side Gemini structured JSON auditing, strict input/output validation, automated node:test coverage, and an accessible zero-framework UI.',
    '',
    'Built with: Google Antigravity, Google Gemini API, Node.js, and Vercel.',
    `Try it live: ${liveUrl}`,
    '',
    '#DeveloperTools #AIEngineering #PromptWars #AppSec #BuildInPublic'
  ].join('\n');
}

function renderPhasePrompts() {
  const fragment = document.createDocumentFragment();
  for (const prompt of PHASE_PROMPTS) {
    const card = document.createElement('article');
    card.className = 'prompt-card';

    const head = document.createElement('div');
    head.className = 'prompt-card-head';

    const title = document.createElement('strong');
    title.textContent = prompt.title;

    const copyBtn = document.createElement('button');
    copyBtn.type = 'button';
    copyBtn.className = 'btn btn-secondary btn-sm';
    copyBtn.textContent = 'Copy';
    copyBtn.addEventListener('click', () => copyText(prompt.body, `${prompt.title} prompt copied.`));

    head.append(title, copyBtn);

    const body = document.createElement('p');
    body.className = 'prompt-card-body';
    body.textContent = prompt.body;

    card.append(head, body);
    fragment.appendChild(card);
  }
  els.phasePromptsList.replaceChildren(fragment);
}

async function copyText(text, successMessage) {
  if (!text) return;
  try {
    await navigator.clipboard.writeText(text);
    announce(successMessage);
  } catch {
    announce('Clipboard permission unavailable. Select and copy manually.');
  }
}

function downloadMarkdown(filename, content) {
  const blob = new Blob([content], { type: 'text/markdown;charset=utf-8' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
  announce(`Downloaded ${filename}.`);
}

async function checkServerHealth() {
  try {
    const res = await fetch('/api/health');
    if (!res.ok) throw new Error('Health check unavailable');
    const data = await res.json();
    els.serverModeLabel.textContent = `Mode: ${data.mode === 'mock' ? 'Mock (Local)' : 'Live Gemini'}`;
  } catch {
    els.serverModeLabel.textContent = 'Mode: Ready';
  }
}

function init() {
  setupKeyboardTabs();

  els.presetButtons.forEach((btn) => {
    btn.addEventListener('click', () => {
      const preset = PRESETS[btn.dataset.preset];
      if (!preset) return;
      els.languageSelect.value = preset.language;
      els.frameworkSelect.value = preset.framework;
      els.codeInput.value = preset.code;
      updateCharCounter();
      clearFormError();
      announce(`Loaded ${btn.textContent} sample snippet.`);
    });
  });

  els.codeInput.addEventListener('input', updateCharCounter);
  els.form.addEventListener('submit', (event) => {
    event.preventDefault();
    runAudit();
  });
  els.retryBtn.addEventListener('click', runAudit);

  els.clearBtn.addEventListener('click', () => {
    els.codeInput.value = '';
    updateCharCounter();
    clearFormError();
    state.currentResult = null;
    els.resultsContent.hidden = true;
    els.resultsEmpty.hidden = false;
    els.copyTestsBtn.disabled = true;
    els.copyPatchBtn.disabled = true;
    announce('Editor cleared.');
  });

  els.outputTabs.forEach((btn) => {
    btn.addEventListener('click', () => switchOutputTab(btn.dataset.outputTab));
  });

  els.severityButtons.forEach((btn) => {
    btn.addEventListener('click', () => {
      state.severityFilter = btn.dataset.severity;
      els.severityButtons.forEach((b) => b.classList.toggle('active', b === btn));
      renderFindingsList();
    });
  });

  els.copyTestsBtn.addEventListener('click', () => {
    copyText(state.currentResult?.tests || '', 'Unit tests copied to clipboard.');
  });
  els.copyPatchBtn.addEventListener('click', () => {
    copyText(state.currentResult?.patchedCode || '', 'Patched code copied to clipboard.');
  });

  els.copyPrdBtn.addEventListener('click', () => copyText(PRD_MARKDOWN, 'PRD Markdown copied to clipboard.'));
  els.downloadPrdBtn.addEventListener('click', () => downloadMarkdown('CodeSentinel_PRD.md', PRD_MARKDOWN));
  els.exportPackBtn.addEventListener('click', () => {
    const pack = `${PRD_MARKDOWN}\n\n## LinkedIn Post Draft\n${els.linkedinOutput.value}\n`;
    downloadMarkdown('CodeSentinel_Submission_Pack.md', pack);
  });

  const savedUrl = readStorage(STORAGE_KEYS.liveUrl, '');
  if (typeof savedUrl === 'string' && savedUrl.startsWith('http')) {
    els.liveUrlInput.value = savedUrl;
  }
  els.liveUrlInput.addEventListener('input', updateLinkedinPost);
  els.copyLinkedinBtn.addEventListener('click', () => {
    copyText(els.linkedinOutput.value, 'LinkedIn post copied to clipboard.');
  });

  // Load initial SQL preset so first-time users see a ready-to-run demo immediately
  els.languageSelect.value = PRESETS.sql.language;
  els.frameworkSelect.value = PRESETS.sql.framework;
  els.codeInput.value = PRESETS.sql.code;
  updateCharCounter();

  renderHistory();
  renderChecklist(RUBRIC_ITEMS, STORAGE_KEYS.rubric, els.rubricList, els.rubricScoreLabel, 'verified');
  renderChecklist(GATE_ITEMS, STORAGE_KEYS.gate, els.gateChecklist, els.gateCountLabel, 'clear');
  renderPhasePrompts();
  updateLinkedinPost();
  checkServerHealth();
}

init();
