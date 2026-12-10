# extension/eslint-rules

## Overview

An in-repo ESLint plugin with one rule, `boundaries` (delta D13). It enforces the module
dependency rules of tech-spec-v3 §2 and the single-writer stores (CLAUDE.md rule 4, SYS-SEC-26).
`eslint.config.js` loads it as plugin `local` and turns `local/boundaries` on as `error` for
`src/**/*.{ts,tsx}` and `entrypoints/**/*.{ts,tsx}`.

## Interface

[`boundaries.js`](./boundaries.js) (ES module, `@ts-check`):

- `default export { rules: { boundaries } }`: the plugin object.
- `MODULE_DEPS`: each module under `src/` and the other modules it may import (besides itself).

  | Module | May import |
  |---|---|
  | `core`, `contracts` | nothing else |
  | `detect`, `backend`, `text`, `settings` | `core`, `contracts` |
  | `scholarly` | `core`, `contracts`, `settings` |
  | `summary` | `core`, `contracts`, `text`, `scholarly`, `settings` |
  | `workspace` | `core`, `contracts`, `summary`, `scholarly` |

- `RESTRICTED`: `{ re, allow, why }` entries. An import whose specifier matches `re` is allowed only
  from files matching one of the `allow` globs; otherwise `why` is the lint message.

  | Specifier ends in | Allowed from |
  |---|---|
  | `core/db/schema` | `src/core/db/**` |
  | `repos/articles`, `repos/status-checks` | `src/scholarly/**` |
  | `repos/texts` | `src/text/**` |
  | `repos/summaries` | `src/summary/validate.ts` only |
  | `repos/feedback` | `src/workspace/**` |
  | `repos/logs` | `src/core/log*.ts` |
  | `core/http` | `src/core/**`, `src/backend/client.ts`, `src/scholarly/clients/**`, `src/summary/providers/**`, `src/text/clients/**`, `src/settings/probes.ts` |
  | `settings/keys` | `src/settings/**`, `src/summary/providers/**` |

- `globToRegExp(glob) -> RegExp`: minimal glob, `**` and `*` only.
- `checkImport(file, spec) -> string | null`: violation message for importing `spec` from `file`
  (posix path relative to the extension root), or `null`.

## Invariants

- **Specifiers are matched as strings.** Relative paths (`../scholarly/x`) and the WXT alias
  (`@/src/scholarly/x`) are both caught. A module name matches as any path segment, so a file
  named after another module (for example `contracts/summary.ts`) reads as that module: avoid such
  names (memory gotcha, 2026-11-05).
- The rule checks `import`, `export ... from`, `export * from` and dynamic `import()` with a string
  literal. A dynamic import with a non-literal argument is not checked.
- Files outside the ESLint working directory and files ending in `.test.ts` / `.test.tsx` are
  skipped. Run ESLint from `extension/`, or every path is relative to the wrong root.
- `RESTRICTED` is the lint half of the single-writer rule: `summaries` is written only by OP5V
  (`summary/validate.ts`) and network access stays in client and provider folders. Widening an
  `allow` list or `MODULE_DEPS` changes the architecture: it needs a spec delta, not just an edit.
- No options (`schema: []`), no autofix.

## Side Effects

- None. The rule reads `context.cwd` and `context.filename` and reports problems. It does no I/O.

## Verification

- Run from `extension/`: `npm run lint` and `npm test`.
- Rule tests: `extension/tests/lint/boundaries.test.ts`.
