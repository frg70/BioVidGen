# extension

## Overview
The Chrome MV3 extension, a thin client since ADR-0010. On the 14 publishers in ADR-0011 it detects the paper (OP1), and its side panel shows the backend's answers: metadata (OP3), retraction and preprint status (OP12) and the criba questions over the paper graph (KG1). Domain logic and storage live in the local backend (`../backend/`); the extension reaches it only at `127.0.0.1:8765`. Built with WXT, TypeScript (strict), Preact and Zod.

## Interface
- Build configuration: `wxt.config.ts` (manifest: `permissions: ['storage']`, `minimum_chrome_version: '116'`, `default_locale: 'es'`; WXT adds `sidePanel` and the content-script hosts from `src/detect/sites.json`).
- npm scripts (`package.json`): `dev`, `build`, `zip`, `lint`, `typecheck`, `test`, `test:e2e`, `licenses`, `catalog`, `schemas`, `vectors`, `secrets`.
- Runtime dependencies: `dexie` 4.4.7 (Apache-2.0), `preact` 11.1.1, `zod` 4.6.7.
- UI strings: `public/_locales/es` (default) and `public/_locales/en`.
- Child contracts:
  - [entrypoints](./entrypoints/README.md): background, content script, side panel, options page.
  - [src](./src/README.md): app modules (core, contracts, detect, backend, scholarly, summary).
  - [eslint-rules](./eslint-rules/README.md): the in-repo boundary rule (delta D13).
  - [scripts](./scripts/README.md): catalog coverage, licence gate, JSON Schema export, OP5V vectors.
- Tests: unit tests beside the source (`src/**/*.test.ts`), `tests/{support,lint,scripts}`, e2e in `tests/e2e/` (Playwright, bundled Chromium, unpacked extension); fixtures in `fixtures/`.

## Invariants
- Permissions are a Type 1 decision: any change updates the SYS-SEC-22 snapshot in `tests/e2e/extension.spec.ts` and needs an ADR (`wxt.config.ts` comment).
- `eslint.config.js` enforces, on `src/` and `entrypoints/`:
  - no `innerHTML`, `outerHTML`, `insertAdjacentHTML`, `document.write`, `setHTMLUnsafe`, `createContextualFragment` or `dangerouslySetInnerHTML` (rule 3, SYS-SEC-20);
  - no `chrome.storage.sync` (SYS-SEC-12);
  - `local/boundaries`: module dependencies and one writer per store (rule 4, SYS-SEC-26);
  - no `fetch`, `XMLHttpRequest`, `WebSocket` or `EventSource` outside `src/core/http.ts` and tests (SYS-SEC-01, SYS-SEC-26).
- Every boundary (messages, backend answers, storage) is parsed with Zod; backend contracts mirror the backend's Pydantic models and change with them.
- The pairing token lives only in `chrome.storage.local` (rule 2).

## Side Effects
- Content scripts read the DOM of listed publisher pages; they make no network calls.
- The side panel calls the backend at `http://127.0.0.1:8765` (health, status, article, status-check, criba), sending only DOIs, criba questions and their argument.
- IndexedDB `biovidgen` (logs and legacy stores) and `chrome.storage.local` (token).

## Verification
Run from `extension/`:
```sh
npm ci
npm run lint
npm run typecheck
npm test            # from PowerShell on Windows: Vitest fails from Git Bash (lower-case drive letter)
npm run test:e2e    # builds first
npm run licenses
npm run catalog -- KG1
```
