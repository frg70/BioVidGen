# entrypoints (WXT extension entrypoints)

## Overview

WXT builds the Chrome MV3 manifest and bundles from this folder. The background service
worker and the content script live here as files. The two extension pages are
subdirectories. Domain logic lives in `extension/src/`. These files only wire it to
browser APIs.

## Interface

- `background.ts`: `defineBackground` calls
  `browser.sidePanel.setPanelBehavior({ openPanelOnActionClick: true })`, so a toolbar click
  opens the side panel. A failure is logged with `console.error`. It holds no other logic.
- `content.ts`: `defineContentScript`:
  - `matches` is `DEFAULT_RULES.entries.flatMap(site => site.matches)`, the 14-publisher
    list from ADR-0011.
  - `main(ctx)` runs `safeDetect(document, URL, DEFAULT_RULES)` in a `createDetectionLoop`.
    The loop is triggered by a `MutationObserver` on `documentElement` and by the
    `popstate` and `wxt:locationchange` events.
  - It emits `PaperDetected` with `{ page, durationMs, seq }` and answers `GetPageContext`
    with the latest `Detection`, or detects again if there is none yet.
  - It stops when `ctx` is invalidated.
- [options/README.md](./options/README.md): the VW3 options page (skeleton).
- [sidepanel/README.md](./sidepanel/README.md): the VW1 side panel and the composition root
  (backend client, panel tracker, paper view).

## Invariants

- **The content script stays unprivileged** (ADR-0011, OP1-SEC-01):
  - it holds no settings or keys and makes no network calls;
  - it adds no `window` message listener, so a page cannot talk to it;
  - it only reads the DOM and messages the extension.
- **The content-script match patterns are a Type 1 decision.** They are derived from
  `DEFAULT_RULES` (`src/detect/sites.json`), which ADR-0011 governs. SYS-SEC-22 in
  `tests/e2e/extension.spec.ts` snapshots them.
- `seq` grows within a tab across full page loads (`Math.max(seq + 1, Date.now())`), so the
  panel can drop stale detections. A `NO_RECEIVER` result from `send` means the panel is
  closed. It is not an error.
- These rules apply to all of `entrypoints/**`:
  - the `local/boundaries` lint rule (module boundaries, one writer per store);
  - no network globals;
  - no HTML sinks (SYS-SEC-20);
  - no `storage.sync` (SYS-SEC-12, also a source scan in `src/core/misc.test.ts`);
  - runtime imports only from `package.json` dependencies or `wxt` (SVC0-SEC-04).

## Side Effects

- `background.ts`: sets the side-panel behaviour once, when the service worker starts.
- `content.ts`:
  - observes DOM mutations on every page that matches;
  - sends `PaperDetected` over `chrome.runtime` and handles `GetPageContext`;
  - disconnects the observer when it stops.
- See the child READMEs for the side effects of the two pages.

## Verification

Run from `extension/`:

- `npm test`
- `npm run test:e2e` (builds first). It covers SYS-SEC-22 (manifest and match snapshot) and
  SVC0-E2E-01/02.
- `npm run lint`
- `npm run typecheck`
