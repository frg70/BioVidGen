# sidepanel (VW1 paper panel)

## Overview

WXT side-panel entrypoint and the extension's composition root. It wires these together:

- the local IndexedDB log;
- the client for the local backend (BE1);
- tab tracking for paper detection (OP1);
- the paper view: the OP3 metadata header and the OP12 status chip.

The panel is a thin client (ADR-0010). Metadata and status come from the Python backend at
`127.0.0.1:8765` through [`src/backend/client`](../../src/backend/client.ts). Detection and
manual DOI entry work while the backend is off or unpaired.

## Interface

- `index.html`: mounts `#app` and loads `./main.tsx`. `lang="es"`.
- `main.tsx`: the composition root. It exports nothing and keeps module-level state:
  `panel: PanelState`, `backendView: BackendView` and the action closures. On every state
  change it calls `draw()`. `boot()` runs these steps:
  1. `openDb()`, then `requestPersistence()` if the database opened.
  2. `createLogger(...)`: a DB log sink, or a memory sink if IndexedDB fails (SVC0 plan §7).
  3. `backend.check` on open, and `backend.pair(token)` from the pairing form.
  4. Sets `lookupArticle` to `backend.article` (`OP3.lookup`) and `checkStatus` to
     `backend.statusCheck` (`OP12.check`). Each call gets a fresh `newRunId()` and is
     wrapped in `log.op`.
  5. `createPanelTracker({ tabs, windowId, request, log, onChange })`, with
     `request = sendToTab(GetPageContext)`.
  6. Handles `PaperDetected` with `{ allow: 'content' }`, then calls `tracker.start()`.
- `backend.tsx`:
  - `type BackendView = 'checking' | 'paired' | BackendCode`;
  - `BackendStatus({ view, extensionId, moveFocus, onRetry, onPair })`. It shows the
    checking or paired status, a Retry button for `BACKEND_OFF` and `WRONG_ORIGIN`, and
    otherwise a `PairForm`. `BAD_TOKEN_FORMAT` and `TOKEN_REJECTED` show an error with
    `role="alert"`.
- `paper.tsx`:
  - `type Lookup = (doi) => Promise<Result<Resolved, ArticleCode>>` (OP3);
  - `type Check = (doi) => Promise<Result<StatusResult, StatusCode>>` (OP12);
  - `PaperView({ state, onEnterDoi, onClearDoi, lookup, check, children })`.
  - Internal components:
    - `PageBody`: `key={state.navigation}`, so it remounts on navigation;
    - `ArticlePage`: DOI, version, PMID and PMCID; a candidate picker; manual entry;
    - `ArticleMeta` (OP3);
    - `StatusChip` (OP12, through `statusView` in
      [`src/scholarly/status-text`](../../src/scholarly/status-text.ts));
    - `DoiLink`, `ManualDoi`, `Field`.

## Invariants

- **Rule 2 (secrets).** The pairing token is stored under the key `backendToken`, in
  `browser.storage.local` only. `PairForm` clears its input after submit, and the input is
  `type="password"`.
- **Rule 3 (rendering).** Page, API and backend strings render as JSX text, never as HTML.
  Lint bans `dangerouslySetInnerHTML` and other HTML sinks here (SYS-SEC-20).
- `DoiLink` builds only the path of `https://doi.org/…` from the DOI. It applies
  `encodeURI` and also encodes `?` and `#`. The scheme and host are fixed.
- `PaperDetected` is accepted only from content scripts (`allow: 'content'`) whose sender
  has a `tab.id`. Otherwise it returns `FORBIDDEN_SENDER`. Detections from tabs that are not
  active are ignored, not treated as errors (OP1-SEC-04).
- `lookup` and `check` are passed only while `backendView === 'paired'`. Otherwise
  `null` is passed and the backend is not asked. Each one is a single function for the
  panel's life, so a DOI is asked once per display.
- `ArticleMeta` and `StatusChip` drop answers for a DOI the student has left (the `current`
  flag in their `useEffect` cleanup).
- A DOI found only by regex (`doiSource === 'regex'`) is never auto-selected. The student
  picks it (OP1 plan §9).
- OpenAlex `type === 'preprint'` is never shown. Preprint status comes only from OP12
  (finding from spike S3).
- The status chip states severity with text and an icon (`⚠`/`ℹ`, `aria-hidden`), never
  with colour alone.
- Focus moves only after a student action (`moveFocus`, `focusOnMount`, `returnFocus`).
  Opening the panel never moves focus.
- Every `t()` key must exist in both locales (SYS-I18N-01).
- No direct network calls. Lint bans `fetch` and similar globals. Backend traffic goes
  through `src/backend/client`.
- The boundary lint forbids importing store repositories it does not own (for example
  `core/db/repos/summaries`; SYS-SEC-26).

## Side Effects

- IndexedDB: opens the extension database and asks for persistent storage. Log rows go
  through `createDbLogSink`, and each one carries a `runId`.
- `chrome.storage.local`: reads and writes `backendToken`.
- HTTP to the local backend `127.0.0.1:8765`, through `createDefaultBackendClient`:
  - a health or pairing check;
  - `article` (OP3);
  - `statusCheck` (OP12).
- `chrome.tabs` / `chrome.windows`: queries the active tab and the current window, and
  listens to `onActivated` and `onUpdated`. It sends `GetPageContext` to the content script
  of the active tab.
- `chrome.runtime`: listens for `PaperDetected`.
- `DoiLink` opens `doi.org` in a new tab when the student clicks it
  (`target="_blank"`, `rel="noreferrer"`).

## Verification

Run from `extension/`:

- E2E: `npm run test:e2e`. The relevant specs are `tests/e2e/extension.spec.ts`
  (SVC0-E2E-01), `detect.spec.ts`, `backend.spec.ts` and `article.spec.ts`.
- `npm test`, `npm run lint` (SYS-SEC-20, SYS-SEC-26) and `npm run typecheck`.
- After a change to the backend client or to CORS handling, also run the by-hand table in
  `docs/runbooks/be1.md`. Playwright answers CORS itself, so e2e cannot catch a real CORS
  problem.
