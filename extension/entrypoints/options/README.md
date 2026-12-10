# options (VW3 options page)

## Overview

WXT options-page entrypoint. It is a skeleton for now: `main.tsx` renders a title and an
"empty" message. Provider setup, API keys and the privacy table arrive with SVC6/VW3
(comment in `main.tsx`). The page has no state, no messaging and no storage access.

## Interface

- `index.html`: mounts `#app` and loads `./main.tsx`. It carries
  `<meta name="manifest.open_in_tab" content="true" />`, so WXT sets the manifest's
  `options_ui.open_in_tab`. `lang="es"`.
- `main.tsx`: private `App()` component, rendered into `#app` with Preact `render`. Strings
  come from `t('optionsTitle')` and `t('optionsEmpty')`
  ([`src/core/i18n`](../../src/core/i18n.ts)). Nothing is exported.

## Invariants

- Every visible string goes through `t()`. Keys must exist in both
  `public/_locales/es` and `public/_locales/en` (SYS-I18N-01 scans `entrypoints/`).
- The repo-wide lint rules apply here: the `local/boundaries` rule, no network globals
  (`fetch`, `XMLHttpRequest`, `WebSocket`, `EventSource`), no HTML sinks, and no
  `storage.sync` (`eslint.config.js`).
- When keys land here (VW3), rule 2 applies: they go only in `chrome.storage.local`. Rule 2
  is in `CLAUDE.md`.

## Side Effects

- None beyond rendering into `#app`.

## Verification

Run from `extension/`:

- `npx playwright test tests/e2e/extension.spec.ts -g "SVC0-E2E-02"` (run `npm run build` first). Checks that the options page renders.
- `npx vitest run -t "SYS-I18N-01"`
- Full suite: `npm test`, `npm run test:e2e`, `npm run lint`, `npm run typecheck`.
