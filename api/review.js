import { MAX_BODY_BYTES, normalizeReviewResponse, validateReviewRequest } from '../lib/validate.js';
import { getMockReview } from '../lib/mock.js';
import { GeminiApiError, reviewWithGemini } from '../lib/gemini.js';

function sendJson(res, status, payload) {
  res.statusCode = status;
  res.setHeader('Content-Type', 'application/json; charset=utf-8');
  res.setHeader('Cache-Control', 'no-store');
  res.end(JSON.stringify(payload));
}

async function readJsonBody(req) {
  if (req.body !== undefined) {
    if (typeof req.body === 'string') {
      if (Buffer.byteLength(req.body, 'utf8') > MAX_BODY_BYTES) {
        const err = new Error('Request payload exceeds maximum byte limit.');
        err.status = 413;
        throw err;
      }
      return JSON.parse(req.body);
    }
    return req.body;
  }

  const chunks = [];
  let totalBytes = 0;

  for await (const chunk of req) {
    const buf = Buffer.isBuffer(chunk) ? chunk : Buffer.from(chunk);
    totalBytes += buf.length;
    if (totalBytes > MAX_BODY_BYTES) {
      const err = new Error('Request payload exceeds maximum byte limit.');
      err.status = 413;
      throw err;
    }
    chunks.push(buf);
  }

  const raw = Buffer.concat(chunks).toString('utf8').trim();
  if (!raw) {
    return null;
  }
  return JSON.parse(raw);
}

/**
 * Vercel serverless handler for POST /api/review.
 * @param {import('node:http').IncomingMessage & { body?: unknown }} req
 * @param {import('node:http').ServerResponse} res
 */
export default async function handler(req, res) {
  if (req.method !== 'POST') {
    res.setHeader('Allow', 'POST');
    return sendJson(res, 405, { error: 'Method not allowed. Use POST /api/review.' });
  }

  let body;
  try {
    body = await readJsonBody(req);
  } catch (err) {
    if (err?.status === 413) {
      return sendJson(res, 413, { error: err.message });
    }
    return sendJson(res, 400, { error: 'Invalid JSON request body.' });
  }

  const validation = validateReviewRequest(body);
  if (!validation.ok) {
    return sendJson(res, validation.status, { error: validation.error });
  }

  const useMock = process.env.USE_MOCK === 'true';

  try {
    const rawResult = useMock
      ? getMockReview(validation.value)
      : await reviewWithGemini(validation.value);

    const normalized = normalizeReviewResponse(rawResult);
    return sendJson(res, 200, {
      ...normalized,
      mode: useMock ? 'mock' : 'live'
    });
  } catch (err) {
    if (err instanceof GeminiApiError) {
      return sendJson(res, err.status, { error: err.message });
    }
    return sendJson(res, 500, { error: 'Unexpected server error during code review.' });
  }
}
