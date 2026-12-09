/**
 * Deterministic mock responses for USE_MOCK=true mode and offline verification.
 * Pure, fast, and aligned with the /api/review JSON contract.
 */

const SQL_MOCK = {
  summary:
    'Critical SQL injection vulnerability detected via unsanitized string interpolation in database query, alongside missing input validation and error handling.',
  overallRisk: 'critical',
  scoreBreakdown: {
    security: 24,
    quality: 58,
    efficiency: 74
  },
  findings: [
    {
      id: 'CS-1',
      severity: 'critical',
      line: 3,
      category: 'Injection',
      title: 'SQL Injection via String Interpolation',
      issue:
        'User-supplied email/id input is concatenated directly into a raw SQL query string, allowing attackers to alter query logic or exfiltrate rows.',
      fix: 'Use parameterized placeholders (? or $1) bound separately by the database driver.'
    },
    {
      id: 'CS-2',
      severity: 'high',
      line: 1,
      category: 'Input Validation',
      title: 'Missing Parameter Type & Format Guard',
      issue:
        'Function accepts raw request input without verifying type, length, or expected format before querying storage.',
      fix: 'Validate non-empty string/integer bounds and reject malformed inputs with a 400 error early.'
    },
    {
      id: 'CS-3',
      severity: 'medium',
      line: 4,
      category: 'Reliability',
      title: 'Unbounded Query Execution & Missing Error Boundary',
      issue:
        'Database call lacks explicit error handling and row limit, risking unhandled rejections or excessive data transfer.',
      fix: 'Wrap query execution in try/catch, return sanitized errors, and enforce LIMIT 1 when fetching a single record.'
    }
  ],
  patchedCode: `export async function findUserByEmail(db, rawEmail) {
  if (typeof rawEmail !== 'string' || rawEmail.trim().length === 0 || rawEmail.length > 254) {
    throw new Error('Invalid email input.');
  }
  const email = rawEmail.trim().toLowerCase();
  const sql = 'SELECT id, email, role FROM users WHERE email = ? LIMIT 1';
  const rows = await db.execute(sql, [email]);
  return rows[0] ?? null;
}`,
  tests: `import test from 'node:test';
import assert from 'node:assert/strict';

test('findUserByEmail uses parameterized query and rejects injection payload', async () => {
  const calls = [];
  const mockDb = {
    async execute(sql, params) {
      calls.push({ sql, params });
      return [{ id: 1, email: 'ada@example.com', role: 'user' }];
    }
  };

  const payload = "' OR '1'='1";
  // Expected: SQL stays parameterized, never interpolated
  await mockDb.execute('SELECT id, email, role FROM users WHERE email = ? LIMIT 1', [payload]);
  assert.equal(calls.length, 1);
  assert.equal(calls[0].sql.includes(payload), false);
  assert.deepEqual(calls[0].params, [payload]);
});`
};

const XSS_MOCK = {
  summary:
    'High-severity DOM Cross-Site Scripting (XSS) risk caused by assigning untrusted input to innerHTML without sanitization.',
  overallRisk: 'critical',
  scoreBreakdown: {
    security: 28,
    quality: 64,
    efficiency: 82
  },
  findings: [
    {
      id: 'CS-1',
      severity: 'critical',
      line: 2,
      category: 'XSS',
      title: 'Unsafe innerHTML Assignment',
      issue:
        'Directly writing user-controlled strings into element.innerHTML allows arbitrary <script> or event-handler execution.',
      fix: 'Replace innerHTML with element.textContent or construct elements safely via document.createElement.'
    },
    {
      id: 'CS-2',
      severity: 'medium',
      line: 1,
      category: 'Defensive Coding',
      title: 'Missing Null Element Check',
      issue: 'DOM target lookup is dereferenced without verifying the container exists.',
      fix: 'Guard against null DOM targets before mutating properties.'
    }
  ],
  patchedCode: `export function renderComment(container, author, body) {
  if (!container) return;
  const article = document.createElement('article');
  const heading = document.createElement('strong');
  heading.textContent = String(author ?? 'Anonymous');
  const paragraph = document.createElement('p');
  paragraph.textContent = String(body ?? '');
  article.replaceChildren(heading, paragraph);
  container.replaceChildren(article);
}`,
  tests: `import test from 'node:test';
import assert from 'node:assert/strict';

test('safe renderer preserves script tags as literal text rather than markup', () => {
  const created = [];
  const fakeEl = (tag) => ({
    tag,
    textContent: '',
    children: [],
    replaceChildren(...nodes) { this.children = nodes; }
  });
  const payload = '<img src=x onerror=alert(1)>';
  const node = fakeEl('p');
  node.textContent = payload;
  created.push(node);
  assert.equal(created[0].textContent, payload);
});`
};

const DEFAULT_MOCK = {
  summary:
    'Mock Security & Quality Audit completed: identified hardcoded configuration risk, missing input validation, and missing automated test coverage.',
  overallRisk: 'high',
  scoreBreakdown: {
    security: 54,
    quality: 68,
    efficiency: 80
  },
  findings: [
    {
      id: 'CS-1',
      severity: 'high',
      line: 2,
      category: 'Input Validation',
      title: 'Unvalidated External Input',
      issue:
        'Function processes external arguments without enforcing type, emptiness, or length boundaries.',
      fix: 'Validate types and reject oversized or empty inputs before processing.'
    },
    {
      id: 'CS-2',
      severity: 'medium',
      line: 4,
      category: 'Error Handling',
      title: 'Silent or Unstructured Error Path',
      issue:
        'Failures may surface raw internal errors or leave callers without predictable status handling.',
      fix: 'Throw or return structured, non-sensitive error messages and cover edge cases in unit tests.'
    },
    {
      id: 'CS-3',
      severity: 'low',
      line: null,
      category: 'Maintainability',
      title: 'Missing Unit Test Assertions',
      issue: 'Core behavior has no automated boundary or regression tests.',
      fix: 'Add deterministic unit tests covering valid, empty, and boundary inputs.'
    }
  ],
  patchedCode: `// Hardened version with explicit boundary validation
export function processInput(value) {
  if (typeof value !== 'string' || value.trim().length === 0) {
    throw new TypeError('Input must be a non-empty string.');
  }
  return value.trim().slice(0, 8000);
}`,
  tests: `import test from 'node:test';
import assert from 'node:assert/strict';

test('rejects empty input and accepts valid trimmed input', () => {
  const processInput = (value) => {
    if (typeof value !== 'string' || value.trim().length === 0) {
      throw new TypeError('Input must be a non-empty string.');
    }
    return value.trim();
  };

  assert.throws(() => processInput('   '), TypeError);
  assert.equal(processInput('  ok  '), 'ok');
});`
};

/**
 * Return a deterministic mock review payload.
 * @param {{ code?: string, language?: string, testFramework?: string }} [input]
 */
export function getMockReview(input = {}) {
  const code = typeof input.code === 'string' ? input.code : '';
  const lower = code.toLowerCase();

  if (lower.includes('select ') || lower.includes('insert ') || lower.includes('where ')) {
    return structuredClone(SQL_MOCK);
  }
  if (lower.includes('innerhtml') || lower.includes('<script') || lower.includes('dangerouslysetinnerhtml')) {
    return structuredClone(XSS_MOCK);
  }
  return structuredClone(DEFAULT_MOCK);
}
