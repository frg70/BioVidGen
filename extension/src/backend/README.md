# backend (BE1, extension client for the local backend)

## Overview

The extension's only way to reach the local BioVidGen backend (ADR-0010 step 3, `docs/impl-plans/be1-extension-client.md`). The backend is FastAPI on `http://127.0.0.1:8765`. This client checks whether the backend is reachable and paired, pairs it with a token the user pastes, and fetches article metadata (OP3) and retraction or preprint status (OP12) by DOI. Under `MODULE_DEPS` it may import only `core` and `contracts`.

## Interface

`client.ts`:

- `createBackendClient(http: Http, tokens: TokenStore): BackendClient` returns an object with:
  - `check(runId): Promise<BackendResult>`: reachability, then stored token, then `GET /api/v1/status`. Called when the panel opens and on retry.
  - `pair(raw, runId): Promise<BackendResult>`: trims the input, checks the token format, asks the backend, and stores the token only if the backend accepts it.
  - `article(doi, runId): Promise<Result<Resolved, ArticleCode>>`: `GET /api/v1/article?doi=` (OP3), parsed with `ResolvedSchema`.
  - `statusCheck(doi, runId): Promise<Result<StatusResult, StatusCode>>`: `GET /api/v1/status-check?doi=` (OP12), parsed with `StatusResultSchema`. A 404 maps to `UPSTREAM_INVALID`.
- `createDefaultBackendClient(tokens)`: wires `createDefaultHttp()`.
- `interface TokenStore { get(): Promise<unknown>; set(token: string): Promise<void> }`. The side panel backs it with `chrome.storage.local`.
- Types and codes:
  - `BackendCode`: `BACKEND_OFF`, `WRONG_ORIGIN`, `UNPAIRED`, `TOKEN_REJECTED`, `BAD_TOKEN_FORMAT`. `BackendResult = Result<null, BackendCode>`.
  - `ArticleCode`: `BACKEND_OFF`, `UNPAIRED`, `TOKEN_REJECTED`, `NOT_FOUND`, `UPSTREAM_DOWN`, `UPSTREAM_INVALID`.
  - `StatusCode = Exclude<ArticleCode, 'NOT_FOUND'>`.
  - `BackendClient`.

## Invariants

- Requests go only to `http://${BACKEND_HOST}` (`127.0.0.1:8765`) through `core/http`, so the egress allowlist applies (BE1-SEC-02).
- **Token secrecy (rule 2).** A token must match `/^[0-9a-f]{64}$/`. It is sent only in the `X-BVG-Token` header and is never returned or logged. A token is stored only after the backend has accepted it, so a typo never replaces a working token.
- Lookups send only the DOI, as `?doi=`, plus the `X-BVG-Token` and `X-BVG-Run-Id` headers (BE1-SEC-03, OP3-SEC-01).
- Health and status calls make one attempt with a 2 s timeout (`retry: false`). DOI lookups make one attempt with a 30 s timeout, because the backend retries upstream itself.
- Telling `WRONG_ORIGIN` from `BACKEND_OFF`: when a CORS `GET /health` fails with `NETWORK`, a `no-cors` probe follows. Any answer to the probe (opaque, or `HTTP_ERROR`) means the backend is running but refused this extension's Origin.
- HTTP status mapping: 401 gives `TOKEN_REJECTED`, 404 gives `NOT_FOUND`, 503 gives `UPSTREAM_DOWN`, any other HTTP error or a body that fails the schema gives `UPSTREAM_INVALID`, and a transport failure gives `BACKEND_OFF`.
- Every response body is Zod-parsed (`HealthSchema`, `StatusSchema`, `ResolvedSchema`, `StatusResultSchema`) before it is used.

## Side Effects

- HTTP GETs to `127.0.0.1:8765`: `/health`, `/api/v1/status`, `/api/v1/article`, `/api/v1/status-check`.
- Reads the stored token through `TokenStore.get`. Writes it through `TokenStore.set`, only after a successful `pair`.

## Verification

- Run from `extension/`: `npm test`, or `npx vitest run src/backend` (catalog prefixes `BE1-UNIT`, `BE1-SEC`, `OP3-UNIT`, `OP3-CON`, `OP12-RES`, `OP12-SEC`).
- `npm run lint` and `npm run typecheck`. E2E: `npm run test:e2e`.
- Playwright answers CORS itself, so e2e cannot catch a real CORS problem. After changing this client or the backend's checks, run the by-hand table in `docs/runbooks/be1.md`.
