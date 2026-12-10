# extension/src

## Overview

The application modules of the Chrome MV3 extension (WXT, TypeScript strict, Preact). Since ADR-0010 the extension is a thin client. It detects the paper on the page, asks the local backend at `127.0.0.1:8765` for metadata and status, and renders the results. The entry points that wire these modules together (content script, side panel, options, background) live in `extension/entrypoints/`, outside this folder.

`extension/eslint-rules/boundaries.js` (`MODULE_DEPS`, `RESTRICTED`) enforces the module boundaries and the one-writer-per-store rule. `npm run lint` fails on any violation.

| Module | May import (besides itself) |
|---|---|
| `core`, `contracts` | nothing |
| `detect`, `backend`, `text`, `settings` | `core`, `contracts` |
| `scholarly` | `core`, `contracts`, `settings` |
| `summary` | `core`, `contracts`, `text`, `scholarly`, `settings` |
| `workspace` | `core`, `contracts`, `summary`, `scholarly` |

The `text`, `workspace` and `settings` modules are planned (OP4, OP13 and OP14, SVC6) and do not exist yet.

## Subdirectories & Boundaries

- core: [./core/README.md](./core/README.md). SVC0 infrastructure:
  - the egress allowlist, and `http`, the only network client (retry, timeout, per-host GCRA limiter);
  - Zod-validated `chrome.runtime` messaging with sender-role checks;
  - a whitelisted log of at most 200 entries, keyed by `runId`;
  - flags, i18n and `Result`.

  Its [db](./core/db/README.md) child holds the IndexedDB schema v1 and the single-owner [repositories](./core/db/repos/README.md).
- contracts: [./contracts/README.md](./contracts/README.md). The single source of Zod schemas: PageContext v1, ArticleText, SectionDraft, IntroDraft and Summary v1, Article v2 and StatusCheck v1 (mirroring the backend's Pydantic models). They are exported to JSON Schema for `eval/`.
- detect: [./detect/README.md](./detect/README.md). OP1:
  - the pure DOI and PMID detector over the 14 publishers in `sites.json`;
  - the content-script re-run loop;
  - the side panel's tab tracker, which also handles a DOI the student types.

  The detector never guesses: an ambiguous page returns candidates.
- backend: [./backend/README.md](./backend/README.md). BE1: the client for the local backend. It reports the connection state, pairs by token, and runs the OP3 article and OP12 status-check lookups. It sends only the DOI, and the token only in a header.
- scholarly: [./scholarly/README.md](./scholarly/README.md). OP12 panel wording (`statusView`). It never says "not retracted" (rule 6).
- summary: [./summary/README.md](./summary/README.md). The OP5V reference validator: verbatim quote matching after a versioned normaliser, the numbers rule, and the only writer of `Summary`. It is the source of the vectors for the Python port.

## Verification

- Run from `extension/`: `npm test` (Vitest; one test: `npx vitest run -t "<CATALOG-ID>"`), `npm run lint`, `npm run typecheck`. E2E: `npm run test:e2e`. Catalog coverage per unit: `npm run catalog -- <PREFIX>`.
