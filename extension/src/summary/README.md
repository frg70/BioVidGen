# summary (SVC4, OP5V TypeScript reference)

## Overview

OP5V is the evidence validator. It decides which quotes in a model's draft summary appear verbatim in the paper, and whether every number the draft claims is supported by a verified quote. This TypeScript copy is the reference implementation: it is the source of the test vectors (`npm run vectors` writes `extension/fixtures/op5v/vectors/`) that the Python port in `backend/src/biovidgen/summary/` must match (ADR-0010 step 2).

Under `MODULE_DEPS`, `summary` may import `core`, `contracts`, `text`, `scholarly` and `settings`. The folders `providers/` and `prompts/` (OP5) do not exist yet.

## Interface

- `normaliser.ts`
  - `NORMALISER_VERSION = '1'`.
  - `normalizeWithMap(s): Normalised` returns `{ text, start: Int32Array, end: Int32Array }`. For each normalised char, `start` and `end` give the original `[start, end)` range in UTF-16 units.
  - `normalize(s)`.
  - `findQuote(hay: Normalised, needle): number` returns the first index of the match, or -1.
- `normaliser.versions.json`: maps each normaliser version to the pinned hash of `normaliser.ts` (`"1": "7e7bf0…"`).
- `evidence.ts` (pure)
  - `validateDrafts(doi, drafts: Drafts, text: ArticleText, meta: ProviderMeta, createdAt): Validated`, where `Validated` is `{ summary, counts, allFailed }`.
  - `canonNumbers(s): string[]`.
  - Types `Drafts` (`{ intro?: unknown; sections: unknown[] }`) and `Validated`.
- `validate.ts`
  - `validateAndStore(deps: ValidateDeps, runId, doi, drafts, text, meta): Promise<Result<Summary, ValidateCode>>`.
  - `getSummary(db, doi, pipelineVersion)` and `getLatestSummary(db, doi)`. Both Zod-parse the stored row and return `undefined` if it does not parse.
  - `ValidateDeps` (`{ db, log, now? }`).
  - `ValidateCode`: `ALL_SECTIONS_FAILED`, `STORE_FAILED`.

## Invariants

- **Verified means verbatim (rule 5).** Matching is exact after a fixed normalisation, and never fuzzy. The normalisation, applied per grapheme cluster (a code point plus its combining marks), is:
  - NFKC;
  - lowercase;
  - remove soft hyphens, zero-width characters and the BOM;
  - fold U+2010–2014 and U+2212 to `-`, and curly quotes to straight quotes;
  - collapse whitespace runs to one space, and trim.
- Any change to `normaliser.ts` requires bumping `NORMALISER_VERSION` and appending the new hash to `normaliser.versions.json` (OP5V-CFG-01). The pin is the SHA-256 of the file with CRLF converted to LF, so reformatting the file also breaks it. Never edit an existing entry. The version is part of `pipelineVersion`.
- `findQuote` accepts a match only if it covers whole original clusters and does not start or end inside a word (delta D23).
- **Quote rules.** A normalised quote shorter than 20 chars or 4 words is `QUOTE_TOO_SHORT`. One longer than 400 chars is `QUOTE_TOO_LONG`. A quote is searched for in the declared section first, then in the other sections in paper order. A match in another section counts as `section_mismatch`. A quote found nowhere is `NOT_FOUND`.
- **Numbers rule.** Every number in `summaryEs`, `n` and `statistics` must appear among the canonical numbers of this section's verified quotes. Canonical numbers use a decimal point instead of a comma, and write `95 %` as `95%`. A sign counts only at the start of a token (delta D24). Unsupported numbers go to `numbersUnsupported`.
- **Section status.**
  - `abstract_only` whenever `text.source` is `abstract_only`.
  - Otherwise `verified` only when nothing was rejected, there is at least one quote of evidence, and no number is unsupported.
  - Otherwise `no_verificado`.
  - A draft that fails `SectionDraftSchema` but names a valid slot becomes `failed`.
- Drafts are untrusted model output and are re-parsed with `SectionDraftSchema` and `IntroDraftSchema` (rule 7). `counts` hold numbers only, never text (OP5V-OBS-01).
- **One writer (rule 4).** `validate.ts` is the only file allowed to import `core/db/repos/summaries` (lint `RESTRICTED`), so it is the extension's only writer of `Summary`. If every section failed, the result is `ALL_SECTIONS_FAILED` and nothing is stored.
- At the time of writing, `validateAndStore` has no caller outside tests. Since ADR-0010 the backend's `validate.py` is the runtime path, and this module is the reference.

## Side Effects

- `normaliser.ts` and `evidence.ts`: none (pure).
- `validateAndStore`:
  - writes one `Summary` to the IndexedDB `summaries` store (one `put`, retried once, `STORE_FAILED` after that);
  - appends one `OP5V` log event with `provider`, `durationMs` and the counts as `sizes`.

## Verification

- Run from `extension/`: `npm test`, or `npx vitest run src/summary` (catalog prefix `OP5V-*`; one test: `npx vitest run -t "OP5V-PROP-03"`).
- `npm run vectors` regenerates the vectors the Python port is checked against. Run it when backend test OP5V-PY-03 fails.
- `npm run lint` and `npm run typecheck`. OP5V-PERF-01 and the FUZZ tests depend on timing and fail under heavy CPU load.
