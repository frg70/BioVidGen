# Runbook: VW5 Diagnostics

Owner: dev lead. Code: `extension/src/core/diagnostics.ts` (filter and copy), `extension/entrypoints/sidepanel/diagnostics.tsx`. Plan: `docs/impl-plans/p0-views.md` (VW5). Tests: `src/core/diagnostics.test.ts`, e2e `tests/e2e/diagnostics.spec.ts`.

## What it does
A collapsed **Diagnóstico** section at the bottom of the side panel. Opening it reads the extension's log ring (last 200 entries; IndexedDB, or memory when IndexedDB failed). It shows when, operation, outcome (with error code), duration and the first 8 characters of the runId, newest first. It filters by operation prefix and outcome.

**Copiar diagnóstico** puts JSON on the clipboard: `{env: {extension, browser, backend}, logs: [...]}`. It copies only the rows currently shown, and only the log schema's whitelisted fields, so a token or page text can never be in it even if the store were tainted. Nothing is sent anywhere.

## Asking a student for a report
Ask them to open the panel → Diagnóstico → Copiar diagnóstico, and paste the result into the issue. To see the backend's own log, use its `logs` table in `<data dir>/biovidgen.db`; the panel does not show it yet.
