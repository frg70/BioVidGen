# extension/scripts

## Overview

Dev-time TypeScript command-line tools for the extension, run with `tsx` through npm scripts in
`extension/package.json`. Nothing here is bundled into the extension. The pure logic lives in
`*-lib.ts` files so tests can import it without running the CLI.

| npm script | Entry point | What it does |
|---|---|---|
| `npm run catalog -- <UNIT> [--strict]` | [`catalog.ts`](./catalog.ts) | Lists test-catalog IDs with prefix `<UNIT>-` that no test names |
| `npm run licenses` | [`licenses.ts`](./licenses.ts) | Licence gate over `package-lock.json` (SYS-SEC-30) |
| `npm run schemas` | [`export-json-schema.ts`](./export-json-schema.ts) | Writes the Zod contracts as JSON Schema for `eval/` |
| `npm run vectors` | [`export-op5v-vectors.ts`](./export-op5v-vectors.ts) | Freezes the TypeScript OP5V outputs as vectors for the Python port |

## Interface

### [`catalog-lib.ts`](./catalog-lib.ts)

- `interface CatalogId { id: string; retired: boolean }`.
- `parseCatalogIds(markdown) -> CatalogId[]`: IDs from the first cell of each table row;
  `~~struck~~` IDs are retired; first occurrence wins.
- `collectTestTitles(source) -> string[]`: string-literal first arguments of `it`, `test` and
  `describe` calls (with modifiers such as `.skip` or `.each(...)`).
- `collectPythonTitles(source) -> string[]`: docstrings of `def test_*` functions.
- `findUncovered(ids, titles, unit) -> { covered, uncovered }`: active IDs with prefix `${unit}-`;
  an ID counts when a title contains it, not followed by a digit.

### [`catalog.ts`](./catalog.ts)

- Reads `docs/testing/test-catalog.md`, every `*.test.ts(x)` / `*.spec.ts(x)` under `extension/`
  (skipping `node_modules`, `.output`, `.wxt`, `playwright-report`, `test-results`) and the
  top-level `backend/tests/test_*.py` files.
- Exit 2 without a unit or when the prefix has no IDs; exit 1 with `--strict` when any ID is uncovered.

### [`licenses-lib.ts`](./licenses-lib.ts)

- `interface LockPackage { license?, dev?, devOptional?, link? }`, `interface Violation { pkg, license, scope, reason }`.
- `isAllowed(expression, scope: 'runtime' | 'dev') -> boolean`: SPDX expression parser (ids,
  `AND`, `OR`, `WITH`, parentheses). Runtime: `MIT`, `ISC`, `Apache-2.0`, `BSD-2-Clause`,
  `BSD-3-Clause`, `0BSD`. Dev adds `MPL-2.0`, `BlueOak-1.0.0`, `CC0-1.0`, `CC-BY-3.0`, `CC-BY-4.0`,
  `Python-2.0`, `Unlicense`.
- `checkLockfile(lock) -> Violation[]`: skips the root entry and `link` entries; `dev: true` means dev scope.

### [`licenses.ts`](./licenses.ts)

- Prints package counts by scope and licence, then the violations. Exit 1 on any violation.

### [`export-json-schema.ts`](./export-json-schema.ts)

- Uses `contracts` from `src/contracts/index` and `toJsonSchemas` from `src/contracts/json-schema`.
  Writes `eval/schemas/<Name>.schema.json` (repository root `eval/`).

### [`export-op5v-vectors.ts`](./export-op5v-vectors.ts)

- `referenceHash() -> string`: SHA-256 of `src/summary/normaliser.ts` and `evidence.ts`, CRLF
  folded to LF.
- Writes four files to `fixtures/op5v/vectors/`: `unicode-table.json` (normaliser folding and
  mark / word / space classes of every non-surrogate code point), `normaliser.json` (normaliser
  text, offset maps, `canonNumbers` and `findQuote` cases), `conformance.json` (full
  `validateDrafts` cases tagged with catalog IDs) and `reference.json` (`{ sha256 }`).
- Uses `tests/support/near-quotes.ts` and `fast-check` with fixed seeds.

## Invariants

- **Deterministic vectors.** Every random sample uses a fixed `fast-check` seed, and the case
  timestamp, DOI and provider metadata are constants. The same reference source must produce the
  same files.
- **The TypeScript OP5V is the reference.** After any change to `src/summary/normaliser.ts` or
  `evidence.ts`, run `npm run vectors`, then the Python tests. OP5V-PY-03
  (`src/summary/normaliser.test.ts`) fails until `reference.json` matches `referenceHash()`.
- **Licence policy (CLAUDE.md rule 8).** Unknown, missing or unparsable licence expressions fail
  closed. Adding an id to either set needs a dated dependency-register entry. The backend gate
  (`backend/scripts/licence_gate.py`) has its own lists: it also allows `PSF-2.0` and `Python-2.0`
  at runtime; the npm gate does not.
- **Catalog matching is by text.** A test file that contains a catalog ID inside a string literal
  counts as coverage; build such strings from parts (memory gotcha, 2026-11-05). Backend tests count
  only when the ID is in the test function's docstring.
- These scripts may use Node globals (`eslint.config.js` gives `scripts/**/*.ts` the Node globals)
  and are outside the module-boundary rule, which covers only `src/` and `entrypoints/`.

## Side Effects

- `catalog.ts`, `licenses.ts`: read files, print to stdout / stderr, set the exit code. No writes.
- `export-json-schema.ts`: creates `eval/schemas/` and overwrites `<Name>.schema.json` files there.
- `export-op5v-vectors.ts`: creates `fixtures/op5v/vectors/` and overwrites its four JSON files;
  walks all 1.1 million code points, so it takes a while.
- None of the scripts uses the network.

## Verification

- Run from `extension/`: `npm test`. `tests/scripts/scripts.test.ts` covers `catalog-lib.ts` and
  `licenses-lib.ts`; OP5V-PY-03 in `src/summary/normaliser.test.ts` guards the vectors.
- `npm run licenses` must print `Licence gate passed`.
