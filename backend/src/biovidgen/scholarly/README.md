# scholarly

## Overview

SVC2 in the backend (ADR-0010). Two operations sit here:

- **OP3 Resolve metadata.** It turns a DOI into an `Article` from OpenAlex only (delta D36), and caches the result in SQLite.
- **OP12 Check status, panel path.** It reads OpenAlex `is_retracted` and Crossref `updated-by` / `update-to` in parallel, then decides retraction, withdrawal, expression-of-concern and preprint status (delta D38). It keeps a short history per DOI.

`app.py` serves them as `GET /api/v1/article` and `GET /api/v1/status-check`.

The pure functions (`openalex.py`, `status.py`) are kept apart from the stateful orchestrators (`resolve.py`, `check.py`). The orchestrators do the storage, single flight and logging.

## Interface

- `contracts.py`. These models mirror the extension's `src/contracts/article.ts` and `src/contracts/status-check.ts`.
  - OP3: `Article`, `Author`, `Keyword`, `Topic`, `Coverage`, `Resolved` (`article`, `stale`, `saved`), `ARTICLE_SCHEMA_VERSION = 2`.
  - OP12: `StatusCheck`, `Notice`, `NoticeOf`, `SourceState`, `StatusResult` (`check`, `stale`, `saved`, `changedSince`), `STATUS_SCHEMA_VERSION = 1`, and the `Nature` / `NoticeNature` literals.
- `resolve.py`
  - `Resolver(db, fetch=http.fetch, now=time.time).resolve(doi, run_id) -> Resolved | ResolveCode`, where `ResolveCode` is `"NOT_FOUND" | "UPSTREAM_DOWN" | "UPSTREAM_INVALID"`.
  - `forget_old(db, now) -> int`.
  - The `Fetch` type alias, plus `FRESH_S` (30 d) and `KEEP_S` (90 d).
- `check.py`
  - `StatusChecker(db, fetch, now, sleep, clock).check(doi, run_id) -> StatusResult | "UPSTREAM_DOWN"`.
  - `latest(db, doi) -> StatusCheck | None`.
  - `HISTORY = 5` and `CROSSREF_GAP_S = 0.2`.
- `status.py`. These functions are pure.
  - `decide(doi, oa, cr, checked_at) -> Decision | None`.
  - `parse_openalex`, `parse_crossref`, `precedence(notices)` and `is_preprint_doi(doi)`.
  - `openalex_url(doi)` and `crossref_url(doi)`.
  - The `RANK` and `CROSSREF_TYPES` tables, and the `OaView`, `CrView`, `CrUpdate` and `Decision` dataclasses.
- `openalex.py`. These functions are pure: `work_url(doi)`, `parse_work(answer)`, `to_article(work, doi, fetched_at, current_year)` and `reconstruct(inverted_index)`. It also holds the `OpenAlexWork` upstream model and the `OPENALEX` origin.
- `http.py`
  - `fetch(url, *, once, sleep, rand) -> (Answer | Failure, attempts)` retries.
  - `fetch_once(url, *, allowed, timeout_s, max_bytes)` makes one attempt.
  - `Answer(status, content_type, body, retry_after)` is a successful answer, and `Failure` is `"TIMEOUT" | "NETWORK" | "TOO_LARGE"`.
  - `ALLOWED` lists the allowed origins.
- `flight.py`: `SingleFlight[T].run(key, work)`. Concurrent callers with the same key share one execution.
- `preprint-patterns.json`. These are the DOI-shape preprint rules, loaded by `status.py` through `importlib.resources`. Each pattern carries positive and negative examples.

## Invariants

- **Allowlist (rule 1).** `http.ALLOWED` is only `https://api.openalex.org` and `https://api.crossref.org`.
  - `fetch_once` raises `ValueError` for any other origin.
  - `_StayOnOrigin` refuses redirects that leave the allowlist.
- **What leaves the machine (OP3-SEC-01, OP12-SEC-01).** Outbound URLs carry only the percent-encoded DOI and a field list (`work_url`, `openalex_url`, `crossref_url`).
- **Stdlib transport (rule 8, BE0-SEC-10).** Outbound HTTP uses `urllib.request` with `ssl.create_default_context()`. Never use httpx, requests or certifi here.
- **Transport limits.**
  - Each attempt has a total deadline of `TIMEOUT_S` (5 s), checked between `read1` calls.
  - A response body is capped at `MAX_BYTES` (2 MB).
  - A call makes at most `ATTEMPTS` (3) tries. Retries use full-jitter backoff, only on 429, 5xx, `TIMEOUT` or `NETWORK`.
  - A `Retry-After` above `RETRY_AFTER_MAX_S` (10 s) stops retrying.
- **Single writers (rule 4).**
  - `resolve.py` is the only writer of `articles`.
  - `check.py` is the only writer of `status_checks`.
- **Schema guard on reads (OP3-MIG-01, OP12-MIG-01).** A stored row that fails to parse as the current schema counts as a miss (`_get`) or is skipped (`latest`). It never raises.
- **Rule 6.** `Nature` has no "not retracted" member. `none_found` means only that the named sources found nothing. All wording lives in the extension.
- **Severity order.**
  - `RANK` orders the natures: retraction > withdrawal > expression_of_concern > unclassified > reinstatement > correction > none_found.
  - An unknown Crossref type maps to `unclassified`, never to nothing (OP12-UNIT-26).
  - A reinstatement cancels the retraction-class notices dated before it. An undated notice counts as before.
- **When a source counts.**
  - A source is `ok` only when it answered about this exact DOI (`oa.doi == doi`, `cr.doi == doi`).
  - `decide` returns `None` when neither source counts.
  - The OpenAlex flag is ignored when the work is itself a notice (`noticeOf`).
  - The OpenAlex flag adds a retraction only when Crossref lists no expression of concern or correction to explain it.
- **Preprints.** Preprint status comes only from a DOI pattern or from Crossref type `posted-content`. OpenAlex `type` is never used for it.
- **Never show less than before (OP12-RES-05).** A check that has fewer than both sources and lower severity than the previous check returns the previous check with `stale=True`. `changedSince` is set only when severity rose.
- **OP3 cache.**
  - An `Article` is fresh for 30 days.
  - A stale `Article` is refreshed inside the request. If OpenAlex then fails, the cached copy is returned with `stale=True`.
  - A storage failure still returns the article, with `saved=False`.
- **Pacing.** Every Crossref call is spaced at least `CROSSREF_GAP_S` apart by one process-wide lock.
- **Upstream parsing.** Every upstream field is parsed defensively (`extra="ignore"`, type checks), and only `id` is required for OpenAlex. Text is NFC-normalised, and lone surrogates are replaced, so SQLite can store it.

## Side Effects

- **Network.** HTTPS GETs go to `api.openalex.org` (OP3, OP12) and `api.crossref.org` (OP12). The user agent is `BioVidGen/<version> (+https://github.com/frg70/BioVidGen)`.
- **SQLite `articles`.**
  - `INSERT OR REPLACE` by DOI.
  - `forget_old` deletes rows not refreshed for 90 days. `app.create_app` runs it at start.
- **SQLite `status_checks`.**
  - Each check appends a row.
  - In the same transaction, the history for that DOI is trimmed to the newest `HISTORY` (5) rows.
- **SQLite `logs`.** Each call writes one `LogEntry`, through `biovidgen.log.append`.
  - OP3 writes `op="OP3.openalex"`, with sizes `attempts`, `cached` and `stale`.
  - OP12 writes `op="OP12.check"`, with sizes `openalex_ok`, `crossref_ok`, `notices`, `source_conflict`, `stale` and `saved`.
- **Threads and locks.**
  - Each status check runs a two-thread `ThreadPoolExecutor`.
  - `SingleFlight` holds a process-wide lock and a futures map.
  - `StatusChecker` holds a pacing lock.
- **Sleeping.** Retry backoff and Crossref pacing block the calling thread through `time.sleep`.
- **Process-wide TLS context.** `http._tls` creates one `ssl.SSLContext` per process. Certificates added to the OS store afterwards need a restart.

## Verification

Run these from `backend/`:

- `uv run pytest tests/test_op3.py tests/test_op12.py`
- `uv run ruff check .`
- `uv run python scripts/mutation_run.py --unit op3`
