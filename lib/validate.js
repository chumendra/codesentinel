export const MAX_CODE_CHARS = 8000;
export const MAX_BODY_BYTES = 32768;

export const ALLOWED_LANGUAGES = Object.freeze([
  'javascript',
  'typescript',
  'python',
  'java',
  'go',
  'sql',
  'html'
]);

export const ALLOWED_FRAMEWORKS = Object.freeze([
  'auto',
  'node:test',
  'jest',
  'vitest',
  'pytest',
  'junit',
  'go-test'
]);

const SEVERITY_ORDER = Object.freeze({
  critical: 0,
  high: 1,
  medium: 2,
  low: 3
});

const VALID_SEVERITIES = new Set(Object.keys(SEVERITY_ORDER));

/**
 * Validate and normalize an incoming /api/review request payload.
 * Pure function with zero side effects.
 * @param {unknown} payload
 * @returns {{ ok: boolean, status?: number, error?: string, value?: { code: string, language: string, testFramework: string } }}
 */
export function validateReviewRequest(payload) {
  if (!payload || typeof payload !== 'object' || Array.isArray(payload)) {
    return { ok: false, status: 400, error: 'Request body must be a JSON object.' };
  }

  const { code, language, testFramework = 'auto' } = payload;

  if (typeof code !== 'string' || code.trim().length === 0) {
    return { ok: false, status: 400, error: 'Code input must be a non-empty string.' };
  }

  if (code.length > MAX_CODE_CHARS) {
    return {
      ok: false,
      status: 400,
      error: `Code input exceeds maximum length of ${MAX_CODE_CHARS} characters.`
    };
  }

  if (typeof language !== 'string' || language.trim().length === 0) {
    return { ok: false, status: 400, error: 'Language must be a non-empty string.' };
  }

  const normalizedLanguage = language.trim().toLowerCase();
  if (!ALLOWED_LANGUAGES.includes(normalizedLanguage)) {
    return {
      ok: false,
      status: 400,
      error: `Unsupported language "${language}". Allowed: ${ALLOWED_LANGUAGES.join(', ')}.`
    };
  }

  if (typeof testFramework !== 'string' || testFramework.trim().length === 0) {
    return { ok: false, status: 400, error: 'Test framework must be a non-empty string.' };
  }

  const normalizedFramework = testFramework.trim().toLowerCase();
  if (!ALLOWED_FRAMEWORKS.includes(normalizedFramework)) {
    return {
      ok: false,
      status: 400,
      error: `Unsupported test framework "${testFramework}". Allowed: ${ALLOWED_FRAMEWORKS.join(', ')}.`
    };
  }

  return {
    ok: true,
    value: {
      code,
      language: normalizedLanguage,
      testFramework: normalizedFramework
    }
  };
}

function clampScore(value, fallback = 75) {
  if (typeof value !== 'number' || Number.isNaN(value)) {
    return fallback;
  }
  return Math.max(0, Math.min(100, Math.round(value)));
}

function normalizeFinding(item, index) {
  const rawSeverity = typeof item?.severity === 'string' ? item.severity.trim().toLowerCase() : 'medium';
  const severity = VALID_SEVERITIES.has(rawSeverity) ? rawSeverity : 'medium';
  const line = Number.isInteger(item?.line) && item.line > 0 ? item.line : null;

  return {
    id: typeof item?.id === 'string' && item.id.trim() ? item.id.trim() : `CS-${index + 1}`,
    severity,
    line,
    category: typeof item?.category === 'string' && item.category.trim() ? item.category.trim() : 'Security',
    title: typeof item?.title === 'string' && item.title.trim() ? item.title.trim() : 'Code Finding',
    issue: typeof item?.issue === 'string' && item.issue.trim() ? item.issue.trim() : 'Potential issue detected.',
    fix: typeof item?.fix === 'string' && item.fix.trim() ? item.fix.trim() : 'Review and apply secure coding practices.'
  };
}

/**
 * Validate and normalize an AI or mock review response into the strict contract.
 * @param {unknown} raw
 * @returns {{ summary: string, overallRisk: string, scoreBreakdown: { security: number, quality: number, efficiency: number }, findings: Array<object>, patchedCode: string, tests: string }}
 */
export function normalizeReviewResponse(raw) {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) {
    throw new Error('Review response must be an object.');
  }

  if (typeof raw.summary !== 'string' || raw.summary.trim().length === 0) {
    throw new Error('Review response is missing a valid summary.');
  }

  if (!Array.isArray(raw.findings)) {
    throw new Error('Review response is missing a findings array.');
  }

  if (typeof raw.tests !== 'string') {
    throw new Error('Review response is missing generated tests.');
  }

  const findings = raw.findings
    .map((item, idx) => normalizeFinding(item, idx))
    .sort((a, b) => SEVERITY_ORDER[a.severity] - SEVERITY_ORDER[b.severity]);

  const rawRisk = typeof raw.overallRisk === 'string' ? raw.overallRisk.trim().toLowerCase() : '';
  const topSeverity = findings[0]?.severity || 'low';
  const overallRisk = VALID_SEVERITIES.has(rawRisk) ? rawRisk : topSeverity;

  const scores = raw.scoreBreakdown && typeof raw.scoreBreakdown === 'object' ? raw.scoreBreakdown : {};

  return {
    summary: raw.summary.trim(),
    overallRisk,
    scoreBreakdown: {
      security: clampScore(scores.security, findings.some((f) => f.severity === 'critical') ? 35 : 75),
      quality: clampScore(scores.quality, 72),
      efficiency: clampScore(scores.efficiency, 80)
    },
    findings,
    patchedCode: typeof raw.patchedCode === 'string' ? raw.patchedCode : '',
    tests: raw.tests
  };
}
