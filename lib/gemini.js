/**
 * Server-side Google Gemini API integration with strict structured JSON output.
 * Reads GEMINI_API_KEY strictly from process.env and never logs or exposes it.
 */

const DEFAULT_MODEL = 'gemini-2.5-flash';
const REQUEST_TIMEOUT_MS = 22000;

const RESPONSE_SCHEMA = {
  type: 'OBJECT',
  required: ['summary', 'overallRisk', 'scoreBreakdown', 'findings', 'patchedCode', 'tests'],
  properties: {
    summary: { type: 'STRING' },
    overallRisk: { type: 'STRING', enum: ['critical', 'high', 'medium', 'low'] },
    scoreBreakdown: {
      type: 'OBJECT',
      required: ['security', 'quality', 'efficiency'],
      properties: {
        security: { type: 'INTEGER' },
        quality: { type: 'INTEGER' },
        efficiency: { type: 'INTEGER' }
      }
    },
    findings: {
      type: 'ARRAY',
      items: {
        type: 'OBJECT',
        required: ['id', 'severity', 'line', 'category', 'title', 'issue', 'fix'],
        properties: {
          id: { type: 'STRING' },
          severity: { type: 'STRING', enum: ['critical', 'high', 'medium', 'low'] },
          line: { type: 'INTEGER', nullable: true },
          category: { type: 'STRING' },
          title: { type: 'STRING' },
          issue: { type: 'STRING' },
          fix: { type: 'STRING' }
        }
      }
    },
    patchedCode: { type: 'STRING' },
    tests: { type: 'STRING' }
  }
};

export class GeminiApiError extends Error {
  /**
   * @param {string} message
   * @param {number} status
   */
  constructor(message, status = 502) {
    super(message);
    this.name = 'GeminiApiError';
    this.status = status;
  }
}

/**
 * Call the Gemini API to review code and generate unit tests.
 * @param {{ code: string, language: string, testFramework: string }} input
 * @param {{ fetchImpl?: typeof fetch, apiKey?: string, model?: string }} [options]
 */
export async function reviewWithGemini(input, options = {}) {
  const apiKey = (options.apiKey ?? process.env.GEMINI_API_KEY ?? '').trim();
  if (!apiKey) {
    throw new GeminiApiError('Server misconfigured: GEMINI_API_KEY is not set.', 500);
  }

  const model = (options.model ?? process.env.GEMINI_MODEL ?? DEFAULT_MODEL).trim() || DEFAULT_MODEL;
  const fetchImpl = options.fetchImpl ?? fetch;

  const numberedCode = input.code
    .split('\n')
    .map((line, index) => `${index + 1}: ${line}`)
    .join('\n');

  const frameworkHint =
    input.testFramework === 'auto'
      ? `the standard testing framework for ${input.language}`
      : input.testFramework;

  const systemInstruction = [
    'You are CodeSentinel, a senior application security and code quality reviewer.',
    'Analyze the provided source code for security vulnerabilities, reliability bugs, and efficiency issues.',
    'Return ONLY valid JSON matching the requested schema.',
    'Keep findings accurate to the exact line numbers shown, provide a clean patchedCode rewrite, and generate runnable unit tests.'
  ].join(' ');

  const userPrompt = [
    `Language: ${input.language}`,
    `Preferred unit test framework: ${frameworkHint}`,
    'Analyze this numbered source snippet and return security/quality findings, patchedCode, and runnable unit tests:',
    '```',
    numberedCode,
    '```'
  ].join('\n');

  const endpoint = `https://generativelanguage.googleapis.com/v1beta/models/${encodeURIComponent(model)}:generateContent`;

  let response;
  try {
    response = await fetchImpl(endpoint, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'x-goog-api-key': apiKey
      },
      signal: AbortSignal.timeout(REQUEST_TIMEOUT_MS),
      body: JSON.stringify({
        systemInstruction: {
          parts: [{ text: systemInstruction }]
        },
        contents: [
          {
            role: 'user',
            parts: [{ text: userPrompt }]
          }
        ],
        generationConfig: {
          temperature: 0.2,
          responseMimeType: 'application/json',
          responseSchema: RESPONSE_SCHEMA
        }
      })
    });
  } catch (err) {
    if (err?.name === 'TimeoutError' || err?.name === 'AbortError') {
      throw new GeminiApiError('Gemini API request timed out. Please retry.', 504);
    }
    throw new GeminiApiError('Unable to reach Gemini API.', 502);
  }

  if (response.status === 429) {
    throw new GeminiApiError('Gemini API rate limit reached. Please wait a moment and retry.', 429);
  }

  if (response.status === 401 || response.status === 403) {
    throw new GeminiApiError('Gemini API authentication failed. Check server GEMINI_API_KEY.', 502);
  }

  if (!response.ok) {
    throw new GeminiApiError(`Gemini API returned status ${response.status}.`, 502);
  }

  let data;
  try {
    data = await response.json();
  } catch {
    throw new GeminiApiError('Gemini API returned invalid JSON.', 502);
  }

  const rawText = data?.candidates?.[0]?.content?.parts?.[0]?.text;
  if (typeof rawText !== 'string' || rawText.trim().length === 0) {
    throw new GeminiApiError('Gemini API returned an empty review response.', 502);
  }

  try {
    return JSON.parse(rawText);
  } catch {
    throw new GeminiApiError('Gemini API returned malformed structured JSON.', 502);
  }
}
