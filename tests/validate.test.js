import test from 'node:test';
import assert from 'node:assert/strict';
import {
  MAX_CODE_CHARS,
  normalizeReviewResponse,
  validateReviewRequest
} from '../lib/validate.js';

test('validateReviewRequest rejects non-object payloads', () => {
  assert.equal(validateReviewRequest(null).ok, false);
  assert.equal(validateReviewRequest([]).ok, false);
  assert.equal(validateReviewRequest('hello').ok, false);
});

test('validateReviewRequest rejects empty or whitespace-only code', () => {
  const emptyRes = validateReviewRequest({ code: '', language: 'javascript' });
  assert.equal(emptyRes.ok, false);
  assert.equal(emptyRes.status, 400);

  const wsRes = validateReviewRequest({ code: '   \n\t  ', language: 'python' });
  assert.equal(wsRes.ok, false);
  assert.equal(wsRes.status, 400);
});

test('validateReviewRequest rejects code exceeding 8000 characters', () => {
  const oversized = 'a'.repeat(MAX_CODE_CHARS + 1);
  const res = validateReviewRequest({ code: oversized, language: 'javascript' });
  assert.equal(res.ok, false);
  assert.equal(res.status, 400);
  assert.match(res.error, /8000/);
});

test('validateReviewRequest accepts code at exact 8000 character boundary', () => {
  const exact = 'x'.repeat(MAX_CODE_CHARS);
  const res = validateReviewRequest({ code: exact, language: 'javascript' });
  assert.equal(res.ok, true);
  assert.equal(res.value.code.length, MAX_CODE_CHARS);
});

test('validateReviewRequest rejects unknown languages and unknown frameworks', () => {
  const badLang = validateReviewRequest({ code: 'print(1)', language: 'brainfuck' });
  assert.equal(badLang.ok, false);
  assert.equal(badLang.status, 400);

  const badFramework = validateReviewRequest({
    code: 'print(1)',
    language: 'python',
    testFramework: 'unknown-runner'
  });
  assert.equal(badFramework.ok, false);
  assert.equal(badFramework.status, 400);
});

test('validateReviewRequest normalizes language and framework case and defaults framework to auto', () => {
  const res = validateReviewRequest({ code: 'print(1)', language: '  PyThOn ' });
  assert.equal(res.ok, true);
  assert.equal(res.value.language, 'python');
  assert.equal(res.value.testFramework, 'auto');
});

test('normalizeReviewResponse sorts findings by severity and clamps scores', () => {
  const normalized = normalizeReviewResponse({
    summary: 'Found issues.',
    overallRisk: 'high',
    scoreBreakdown: { security: 150, quality: -10, efficiency: 82.6 },
    findings: [
      { severity: 'low', line: 10, issue: 'Minor style', fix: 'Format' },
      { severity: 'critical', line: 2, issue: 'SQLi', fix: 'Parameterize' },
      { severity: 'medium', line: 0, issue: 'Missing guard', fix: 'Add check' }
    ],
    patchedCode: 'fixed()',
    tests: 'test("ok", () => {});'
  });

  assert.equal(normalized.findings[0].severity, 'critical');
  assert.equal(normalized.findings[1].severity, 'medium');
  assert.equal(normalized.findings[1].line, null);
  assert.equal(normalized.findings[2].severity, 'low');
  assert.deepEqual(normalized.scoreBreakdown, { security: 100, quality: 0, efficiency: 83 });
});

test('normalizeReviewResponse throws when required summary or findings are missing', () => {
  assert.throws(() => normalizeReviewResponse({ findings: [], tests: '' }), /summary/);
  assert.throws(() => normalizeReviewResponse({ summary: 'ok', findings: 'bad', tests: '' }), /findings/);
});
