# scholarly (SVC2, extension side)

## Overview

The panel's wording for OP12 status (retraction, withdrawal, expression of concern, preprint). The backend does the checking and returns a `StatusResult` (see [`../backend`](../backend/README.md)). This module only turns that result into lines of text for the panel (OP12 plan §4, delta D38). Under `MODULE_DEPS` it may import `core`, `contracts` and `settings`. The boundary lint also makes it the only allowed importer of the `articles` and `status_checks` repositories, and lets `src/scholarly/clients/**` import `core/http`. Neither folder exists yet.

## Interface

`status-text.ts`:

- `statusView(result: StatusResult, t: Translate): StatusView`.
- `type Translate = (key: MessageKey, subs?) => string`.
- `interface StatusLine { text: string; doi?: string }`. `doi` is shown after the text as a link to doi.org.
- `interface StatusView { severity: 'alert' | 'info'; headline: StatusLine; details: StatusLine[] }`.

Its only caller is `extension/entrypoints/sidepanel/paper.tsx`.

## Invariants

- **Rule 6 (OP12-PROP-01).** Never "no retractado" or "not retracted". When nothing is found, the headline is `statusNoneFound`, with the names of the sources that answered (`ok: true`) and the check date.
- Headline precedence:
  1. If the page is itself a notice (`noticeOf`), the headline says so and links the original paper's DOI.
  2. Otherwise, if `retractionNature` is `none_found`, the headline is `statusNoneFound`.
  3. Otherwise, the headline is the nature's message (`HEADLINE` map).
- `severity` is `alert` for `retraction`, `withdrawal`, `expression_of_concern` and `unclassified`, and `info` for everything else.
- Detail order:
  1. one line per notice, with nature, date (or `statusNoDate`), source and, when present, the notice DOI; an `unclassified` notice also shows its Crossref type;
  2. preprint;
  3. published version;
  4. new version;
  5. `changedSince` ("cambió desde");
  6. "checked in" (only when something was found or the page is a notice);
  7. the partial-source warning naming the source that did not answer;
  8. stale.
- Dates are shown as the first 10 characters of an ISO timestamp (`YYYY-MM-DD`).
- All output is plain text, rendered with `textContent` (rule 3). Every message key comes from `public/_locales`. The physician reviews the strings before release (OP12-HUM-01).

## Side Effects

- None. A pure function of its inputs.

## Verification

- Run from `extension/`: `npm test`, or `npx vitest run src/scholarly` (catalog prefixes `OP12-UNIT`, `OP12-PROP`, `OP12-CON`, `OP12-TYPE`; the snapshots are in `__snapshots__/status-text.test.ts.snap`).
- `npm run lint` and `npm run typecheck`.
