# CodeSentinel — Challenge 4: Developer Tools & AI Engineering

Built for **PromptWars x Rungta University (Challenge 4: Developer Tools & AI Engineering)**.

CodeSentinel is a zero-dependency, security-first AI code review and unit-test generation workbench. Developers paste source code (or load a vulnerable preset), select a language and test framework, and receive severity-ranked security/quality findings, a hardened code patch, and runnable unit tests — paired with an interactive PromptWars PRD & Rubric tracker and Antigravity Submission Checklist.

## Architecture

- `/public` — Plain semantic HTML5, high-contrast CSS (`#FFFFFF` / `#F8FAFC` / `#0F172A` / `#1D4ED8`), and vanilla ES module JS (`app.js`) using `textContent` exclusively (never `innerHTML`).
- `/api/review.js` — Vercel Node.js serverless function (`POST /api/review`) with size limits, validation, mock mode, and Gemini structured JSON output.
- `/lib/validate.js` — Pure validation & response normalization functions (non-empty check, 8,000-character cap, language & framework allowlists, severity sorting).
- `/lib/gemini.js` — Server-side Gemini REST API client reading `GEMINI_API_KEY` from `process.env` via `x-goog-api-key` header.
- `/lib/mock.js` — Deterministic mock responses when `USE_MOCK=true`.
- `dev-server.js` — Zero-dependency local HTTP server (`http://localhost:3000`) serving `/public` and `/api/review`.
- `/tests` — Automated `node:test` unit and integration suite.

## Setup & Local Run

Requires **Node.js 20+** (zero `npm install` dependencies needed).

1. Run locally in mock mode (no API key required):
   ```bash
   npm run mock
   ```
   Then open `http://localhost:3000`.

2. Run locally with live Gemini API:
   Copy `.env.example` to `.env`, set `GEMINI_API_KEY`, set `USE_MOCK=false`, and run:
   ```bash
   npm start
   ```

## Environment Variables

| Variable | Required | Default | Description |
| --- | --- | --- | --- |
| `GEMINI_API_KEY` | Yes (live mode) | — | Google Gemini API key read strictly on the server |
| `USE_MOCK` | No | `false` | Set to `true` to return deterministic mock audit results |
| `GEMINI_MODEL` | No | `gemini-2.5-flash` | Gemini model ID for structured JSON generation |
| `PORT` | No | `3000` | Local `dev-server.js` port |

## Testing

Run the automated test suite with Node's built-in test runner:

```bash
npm test
```

## Security & Accessibility Highlights

- **Security:** `GEMINI_API_KEY` is read strictly from `process.env` on the server, never hardcoded or logged. Input payloads are capped at 32 KB / 8,000 characters, validated with strict allowlists, and rendered exclusively via `textContent`.
- **Accessibility:** Skip-to-content link, semantic landmarks (`header`, `nav`, `main`, `section`), explicit `<label>` associations, `aria-live="polite"` announcements, arrow-key tab navigation, and WCAG-compliant contrast.
