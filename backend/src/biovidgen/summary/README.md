# summary

## Overview

This is the Python port of OP5V, "validate evidence" (ADR-0010 step 2). The TypeScript OP5V in `extension/src/summary/` is the reference. `tests/test_op5v_vectors.py` holds this port to it on frozen vectors in `extension/fixtures/op5v/vectors/`.

OP5V takes the untrusted per-section drafts from an LLM and keeps only the evidence quotes it can find verbatim in the paper, after a fixed normalisation. It records character offsets for every quote it keeps, and checks that every number the summary claims appears in a verified quote.

This package has no HTTP endpoint yet.

## Interface

- `contracts.py`. These are the Pydantic mirrors of `extension/src/contracts/pipeline.ts`. Field names stay camelCase.
  - Models: `ArticleText`, `ArticleSection`, `SectionDraft`, `DraftQuote`, `IntroDraft`, `Evidence`, `Rejected`, `SummarySection`, `PrerequisiteTopic`, `Summary`, `ProviderMeta`.
  - Literals: `SectionName`, `SummaryKey`, `Status`, `RejectReason`, `Coverage`.
  - Constants: `SECTION_NAMES` and `SUMMARY_KEYS`.
  - `u16_len(s)` counts the way JavaScript's `.length` does.
- `normaliser.py`
  - `NORMALISER_VERSION = "1"`.
  - `normalize(s)` and `normalize_with_map(s) -> Normalised(text, start, end)`.
  - `find_quote(hay, needle) -> int`.
  - `is_mark`, `is_word` and `is_space`.
- `normaliser.versions.json` maps each `NORMALISER_VERSION` to the SHA-256 of `normaliser.py` (OP5V-CFG-01).
- `evidence.py`. Nothing here touches storage.
  - `validate_drafts(doi, drafts, text, meta, created_at) -> Validated(summary, counts, all_failed)`.
  - `canon_numbers(s)`.
  - The quote limits `MIN_CHARS = 20`, `MIN_WORDS = 4` and `MAX_CHARS = 400`.
- `validate.py`
  - `validate_and_store(db, run_id, doi, drafts, text, meta, now=time.time) -> Summary | ValidateCode`, where `ValidateCode` is `"ALL_SECTIONS_FAILED" | "STORE_FAILED"`.
  - `get_summary(db, doi, pipeline_version)` and `get_latest_summary(db, doi)`.

## Invariants

- **Verbatim only (rule 5).** Matching is exact after a fixed normalisation; never add fuzzy matching. The normalisation is:
  - NFKC on each cluster, then lowercase;
  - dashes and curly quotes folded;
  - soft hyphen, zero-width characters and the BOM removed;
  - each run of JavaScript `\s` whitespace collapsed to one space, and the result trimmed.
- **Version pin (OP5V-CFG-01).** Any change to `normaliser.py`, including `ruff format`, changes its hash. A change of behaviour needs a `NORMALISER_VERSION` bump and a new entry in `normaliser.versions.json`.
- **Same answers as the TypeScript reference.** Regexes spell out their character sets (`[0-9]`, an explicit whitespace set), because Python's `\d` and `\s` differ from JavaScript's.
- **Whole clusters and whole words (D23).** `find_quote` accepts a match only when it covers whole original clusters. It must not start or end inside a word, or inside one expanded character.
- **Quote limits.** A quote is rejected:
  - as `QUOTE_TOO_SHORT` when it has fewer than 20 UTF-16 units or fewer than 4 words after normalisation;
  - as `QUOTE_TOO_LONG` when it has more than 400 units;
  - as `NOT_FOUND` when it is not in any section. The declared section is searched first, then the others in paper order.
- **Offsets.** `Evidence.start` and `Evidence.end` are UTF-16 units into the original section text.
- **Numbers rule.** Every number in `summaryEs`, `n` and `statistics` must appear in a verified quote of the same section. Otherwise it is listed in `numbersUnsupported`, and the section becomes `no_verificado`.
- **Section status.** It is `verified` only with no rejected quotes, at least one evidence quote and no unsupported numbers. When `text.source == "abstract_only"`, it is `abstract_only`.
- **Untrusted drafts.** Drafts are parsed here again.
  - An invalid section draft becomes a `failed` slot and is counted in `drafts_invalid`.
  - An invalid intro is counted in `drafts_invalid` and dropped.
- **Lone surrogates (D34).** The `Text` validator refuses them.
- **Limits count code points.** String length limits count code points, as Zod 4 does.
- **One writer (rule 4, OP5V-SEC-01).** Only `validate.py` writes the `summaries` table.
- **Nothing stored on total failure.** When every section is `failed`, nothing is stored and the call returns `ALL_SECTIONS_FAILED`.
- **Log counts only.** Log sizes hold counts, never text (OP5V-OBS-01).

## Side Effects

- `evidence.py` and `normaliser.py` have no side effects. `normaliser._fold` keeps a process-local `lru_cache` of 8,192 entries.
- `validate.py` writes SQLite `summaries` with `INSERT OR REPLACE` on `(doi, pipeline_version)`. Each write is one transaction, and a failed write is retried once (OP5V-RES-01).
- `validate.py` appends one `LogEntry(op="OP5V")` to `logs` with the validation counts, through `biovidgen.log.append`.

## Verification

Run these from `backend/`:

- `uv run pytest tests/test_op5v_properties.py tests/test_op5v_store.py tests/test_op5v_vectors.py`
- `uv run ruff check .`
- `uv run python scripts/mutation_run.py --unit op5v`

After a change to the TypeScript reference, regenerate the vectors with `npm run vectors`, run from `extension/`.
