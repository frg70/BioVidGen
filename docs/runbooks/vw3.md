# Runbook: VW3 Options (basic, P0)

Owner: dev lead. Code: `extension/entrypoints/options/main.tsx`, `extension/src/settings/privacy.ts`, `clearDb` in `extension/src/core/db/index.ts`. Plan: `docs/impl-plans/p0-views.md` (VW3). Tests: `src/settings/privacy.test.ts` (SYS-SEC-05), e2e `tests/e2e/options.spec.ts`.

## What it does
- **Qué sale de tu computadora**: one row per host in `core/egress.ts`, the same constant the SYS-SEC-01 egress test enforces, plus a row for the LLM host the student will choose. A host added to the allowlist without an explanation fails to compile.
- **Proveedor de IA**: a note only. Provider cards, probes and keys arrive with OP5 (spikes S1/S5; keys move to the backend keychain, D35).
- **Borrar datos de la extensión**: asks first (focus on "Sí, borrar"), then empties every IndexedDB store and `chrome.storage.local`, which includes the pairing token. The backend's data (summaries, graph, cache, its log) is not reachable from the extension. The page says where it lives (`%LOCALAPPDATA%\BioVidGen`) and how to delete it.

## Open
- Provider section, key section, scholarly key/email, list-site permissions (VW2, P1), export/import of settings.
- A backend "delete my data" endpoint would let this button clear everything; not built (no caller yet besides this page).
