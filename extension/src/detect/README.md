# detect (SVC1, OP1 Detect paper)

## Overview

Finds which paper a publisher page is about, and keeps the side panel in step with the active tab. Three parts:

- `detect.ts` is the pure detector. The content script runs it on the 14 listed publishers (ADR-0011).
- `watch.ts` re-runs the detector when the page changes.
- `panel-tracker.ts` is the side panel's view of the active tab, including a DOI the student types.

Under `MODULE_DEPS` this module may import only `core` and `contracts`.

## Interface

- `detect.ts`
  - `detectPaper(doc, url, rules = DEFAULT_RULES): DetectedPage` runs the DOI cascade, in this order:
    1. `citation_doi` meta;
    2. `dc.identifier` meta;
    3. `prism.doi` meta;
    4. JSON-LD `ScholarlyArticle` or `MedicalScholarlyArticle` `identifier` or `sameAs`;
    5. the URL.

    If none of these gives a DOI, it checks a site's result-list rule, then looks for exactly one DOI in the header and abstract text (excluding reference lists). Failing that, it returns `candidates`.
  - `safeDetect(doc, url, rules)`: same, but a thrown error becomes an empty page with note `DETECT_ERROR` (OP1-RES-01).
  - `normalizeDoi(raw)`: strips the `doi.org` or `doi:` prefix, percent-decodes, lowercases, trims trailing punctuation, and validates against `DOI_PATTERN` and `DOI_MAX`. Returns `null` when the input is not a DOI.
  - `doiFromUrl(url)`: a DOI from the path or from the `doi`, `DOI` or `id` query parameter, with publisher view suffixes such as `/full` or `.pdf` removed (delta D28).
  - `parseManualDoi(raw)`: a DOI, a doi.org link or a publisher link typed by the student.
  - `emptyPage(url, rulesVersion)`.
  - `DEFAULT_RULES` (from `sites.json`), and the types `SiteRule` and `SiteRules`.
- `sites.json`: version `1.0.0`. Fourteen entries: pubmed, pmc, europepmc, biorxiv, medrxiv, sciencedirect, springer, bmc, wiley, mdpi, frontiers, plos, scielo, redalyc. Each has `matches`. Some also have `host`, `urlPmid`, `urlPmcid`, `listPattern`, `listIdSelector`, `listIdFrom`, `listIdPattern` or `ignoreKeywords`.
- `messages.ts`
  - `DetectionSchema` is `{ page: DetectedPage, durationMs, seq }`, with type `Detection`.
  - `PaperDetected` (`detect.paperDetected`): content script to side panel.
  - `GetPageContext` (`detect.getPageContext`): side panel to the content script of one tab.
- `watch.ts`
  - `createDetectionLoop({ run, emit, isAlive, onStop })` returns `{ trigger, runNow, stop, latest }`.
  - `RERUN_MS = 500`.
- `panel-tracker.ts`
  - `createPanelTracker({ tabs, windowId, request, log, onChange })` returns a `PanelTracker` with `start`, `stop`, `accept(raw, tabId)`, `enterDoi(raw)` and `clearManual()`.
  - Types `PanelState` (`{ tabId, page, navigation }`), `TabsLike`, `PanelTrackerOptions`.

## Invariants

- **Pure and offline.** The detector reads only the document and URL it is given. It makes no network calls and never guesses. An ambiguous page gives `doi: null` and up to 5 `candidates`, because showing a cited paper as the page's paper is the failure this module exists to prevent.
- A DOI longer than `DOI_MAX` is rejected and the page is marked `truncated`. It is never cut, because a shortened DOI names a different paper (delta D29).
- `<` and `>` are accepted only in SICI DOIs, where `<` is followed by a digit (delta D27).
- A preprint version suffix (`vN`) is split off only for bioRxiv and medRxiv (`10.1101/…`, `10.64898/…`) and arXiv (`10.48550/arxiv…`) DOI shapes (delta D6). A version taken from the URL counts only when the URL names the same DOI.
- More than one distinct `citation_doi` adds the note `META_CONFLICT`. A URL DOI that differs from the chosen DOI adds `URL_MISMATCH`.
- `og:type=article` plus a title is not enough to call a page an article. It also needs a DOI in the header text, a PMID, a PMCID, JSON-LD or `citation_title` (delta D30).
- Input caps keep huge pages cheap: 5 JSON-LD scripts of at most 200,000 chars each, 20,000 chars of header text. Output caps come from `contracts/page-context.ts`.
- **Tracker.** The tab id always comes from Chrome (`sender.tab.id`, `tabs.onActivated`), never from a message. Results from other tabs, or with a lower `seq`, are dropped. When a tab starts loading, the state is cleared at once, so the previous paper is never shown for a new page. Replies from before the latest navigation are discarded. A detection without a DOI does not replace a DOI the student typed. The page's own DOI does replace it.
- **Loop.** It runs at most once per `RERUN_MS`, emits only when the JSON of the result changes, and stops for good once `isAlive()` is false (an orphaned content script, OP1-RES-02).
- Adding a site to `sites.json` widens the content-script host list, which is a new permission (Type 1, CLAUDE.md "Stop and ask"; ADR-0011).

## Side Effects

- `detectPaper`: reads the DOM (`querySelectorAll`, `TreeWalker`). No writes.
- `watch`: `setTimeout` timers. It calls `emit`, which in the content script sends `PaperDetected`.
- `panel-tracker`: adds and removes `tabs.onActivated` and `tabs.onUpdated` listeners. It calls `request(tabId)`, which sends `GetPageContext`. It writes one `OP1` log event per published detection, through `Logger.event`, with a fresh run id, the note as `errorCode`, and `sizes` keyed `doiSource.<source>`.

## Verification

- Run from `extension/`: `npm test`, or `npx vitest run src/detect` (catalog prefix `OP1-*`; one test: `npx vitest run -t "OP1-UNIT-10"`).
- E2E: `npm run test:e2e`. Also `npm run lint` and `npm run typecheck`.
