# BioVidGen

## System Overview
BioVidGen is an open-source (MIT), local-first tool for health-science students in Mexico. On an article page it shows authors, keywords and preprint, retraction and expression-of-concern status, and answers questions about the paper (criba) from a graph that joins the paper's own statements, what it assumes the reader knows and where it sits in its field. A structured Spanish summary in which every claim links to a verbatim quote is planned (OP5, validated by OP5V).

There is no hosted server, no accounts and no telemetry, and it costs $0 per month to run. Two surfaces share one local backend (ADR-0010): a Chrome MV3 extension (thin client) and, later, a local web app.

```mermaid
flowchart LR
  page[Article page] -->|DOM, listed publishers| ext[Chrome extension]
  ext -->|DOI, criba question| be[Local backend 127.0.0.1:8765]
  be -->|DOI and OpenAlex ids only| oa[OpenAlex]
  be -->|DOI only| cr[Crossref]
  be --- db[(SQLite)]
```

## Subdirectories & System Boundaries
- [extension](./extension/README.md): Chrome MV3 thin client (WXT, TypeScript, Preact, Zod). Detects the paper and renders the backend's answers.
- [backend](./backend/README.md): local Python backend (FastAPI, SQLite) on `127.0.0.1`. OP3 metadata, OP12 status, KG1 graph and criba, OP5V validator.
- `docs/`: discovery, tech spec, ADRs, implementation plans, test catalog, runbooks and the agent's memory. Start at `CLAUDE.md` and `docs/agent/memory.md`.
- `eval/`: dev-time evaluation tool (SVC7); not created yet beyond exported schemas.
- `.github/workflows/`: CI (extension, backend, e2e, gitleaks) and the nightly mutation runs.

## Global Invariants
The non-negotiable rules in `CLAUDE.md`, each guarded by stop-ship tests in `docs/testing/test-catalog.md`:
1. Network calls only to the allowlist; scholarly APIs receive identifiers only; no telemetry.
2. Secrets (API keys, the pairing token) never in `storage.sync`, logs, exports, prompts, fixtures or commits.
3. Strings from pages, APIs or models render as text, never as HTML.
4. One writer per store.
5. Verified means verbatim: no fuzzy matching in OP5V.
6. Never "no retractado" or "not retracted".
7. The LLM is called without tools, on one section per call, with schema-constrained output.
8. Permissive licences only; backend HTTP uses the standard library.
9. $0: no paid services.
10. No verdicts on a paper; prerequisite knowledge is labelled as background.

## Global Side Effects
- The backend writes `<data dir>/token` and `<data dir>/biovidgen.sqlite3` on the user's machine.
- The backend calls OpenAlex and Crossref over HTTPS; the extension calls only the local backend.
- Nothing leaves the machine except identifiers sent to those two APIs.

## System Verification
```sh
cd extension && npm ci && npm run lint && npm run typecheck && npm test && npm run test:e2e
cd backend && uv sync --locked && uv run ruff check . && uv run pytest && uv run python scripts/licence_gate.py
```
