import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import reviewHandler from '../api/review.js';
import { GeminiApiError, reviewWithGemini } from '../lib/gemini.js';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

function createMockRes() {
  return {
    statusCode: 200,
    headers: {},
    body: '',
    setHeader(name, value) {
      this.headers[name.toLowerCase()] = value;
    },
    end(chunk = '') {
      this.body += chunk;
    }
  };
}

test('POST /api/review returns deterministic mock response when USE_MOCK=true', async () => {
  const prevMock = process.env.USE_MOCK;
  process.env.USE_MOCK = 'true';

  try {
    const req = {
      method: 'POST',
      body: {
        code: "const q = `SELECT * FROM users WHERE email = '${email}'`;",
        language: 'javascript'
      }
    };
    const res = createMockRes();
    await reviewHandler(req, res);

    assert.equal(res.statusCode, 200);
    const parsed = JSON.parse(res.body);
    assert.equal(parsed.mode, 'mock');
    assert.equal(typeof parsed.summary, 'string');
    assert.ok(Array.isArray(parsed.findings));
    assert.ok(parsed.findings.length >= 1);
    assert.equal(parsed.findings[0].severity, 'critical');
    assert.equal(typeof parsed.tests, 'string');
  } finally {
    process.env.USE_MOCK = prevMock;
  }
});

test('GET /api/review returns 405 Method Not Allowed', async () => {
  const req = { method: 'GET' };
  const res = createMockRes();
  await reviewHandler(req, res);

  assert.equal(res.statusCode, 405);
  assert.equal(res.headers.allow, 'POST');
});

test('POST /api/review returns 400 on invalid language or empty code', async () => {
  const req = {
    method: 'POST',
    body: { code: '   ', language: 'unknown' }
  };
  const res = createMockRes();
  await reviewHandler(req, res);

  assert.equal(res.statusCode, 400);
  const parsed = JSON.parse(res.body);
  assert.match(parsed.error, /non-empty/);
});

test('POST /api/review returns 413 when raw body exceeds 32 KB', async () => {
  const oversized = JSON.stringify({ code: 'a'.repeat(40000), language: 'javascript' });
  const req = {
    method: 'POST',
    body: oversized
  };
  const res = createMockRes();
  await reviewHandler(req, res);

  assert.equal(res.statusCode, 413);
});

test('POST /api/review returns 500 without leaking secrets when GEMINI_API_KEY is missing in live mode', async () => {
  const prevMock = process.env.USE_MOCK;
  const prevKey = process.env.GEMINI_API_KEY;
  process.env.USE_MOCK = 'false';
  delete process.env.GEMINI_API_KEY;

  try {
    const req = {
      method: 'POST',
      body: { code: 'const x = 1;', language: 'javascript' }
    };
    const res = createMockRes();
    await reviewHandler(req, res);

    assert.equal(res.statusCode, 500);
    const parsed = JSON.parse(res.body);
    assert.match(parsed.error, /GEMINI_API_KEY/);
  } finally {
    process.env.USE_MOCK = prevMock;
    if (prevKey !== undefined) process.env.GEMINI_API_KEY = prevKey;
  }
});

test('reviewWithGemini parses structured Gemini response and sends key in header only', async () => {
  let capturedUrl = '';
  let capturedHeaders = {};

  const fakeFetch = async (url, init) => {
    capturedUrl = url;
    capturedHeaders = init.headers;
    return {
      ok: true,
      status: 200,
      async json() {
        return {
          candidates: [
            {
              content: {
                parts: [
                  {
                    text: JSON.stringify({
                      summary: 'Clean snippet.',
                      overallRisk: 'low',
                      scoreBreakdown: { security: 95, quality: 90, efficiency: 92 },
                      findings: [],
                      patchedCode: 'const ok = true;',
                      tests: 'test("ok", () => {});'
                    })
                  }
                ]
              }
            }
          ]
        };
      }
    };
  };

  const result = await reviewWithGemini(
    { code: 'const ok = true;', language: 'javascript', testFramework: 'node:test' },
    { fetchImpl: fakeFetch, apiKey: 'test-only-secret', model: 'gemini-2.5-flash' }
  );

  assert.equal(capturedUrl.includes('test-only-secret'), false);
  assert.equal(capturedHeaders['x-goog-api-key'], 'test-only-secret');
  assert.equal(result.summary, 'Clean snippet.');
});

test('reviewWithGemini maps HTTP 429 to GeminiApiError 429', async () => {
  const fakeFetch = async () => ({ ok: false, status: 429 });
  await assert.rejects(
    () =>
      reviewWithGemini(
        { code: 'const a = 1;', language: 'javascript', testFramework: 'auto' },
        { fetchImpl: fakeFetch, apiKey: 'test-key' }
      ),
    (err) => err instanceof GeminiApiError && err.status === 429
  );
});

test('public/app.js never uses innerHTML to prevent XSS', async () => {
  const appSource = await fs.readFile(path.resolve(__dirname, '../public/app.js'), 'utf8');
  const runtimeSection = appSource.split('const state =')[1] ?? appSource;
  assert.equal(/\binnerHTML\b|\bouterHTML\b|\binsertAdjacentHTML\b/.test(runtimeSection), false);
});
