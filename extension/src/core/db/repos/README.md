# core/db/repos

## Overview

One repository function per IndexedDB store. Each one unwraps the opaque `DbHandle` and exposes only the access patterns its owning module needs. This is how the extension enforces "one writer per store" (CLAUDE.md rule 4, SYS-SEC-26): a module may import only its own repository, and the boundary lint (`extension/eslint-rules/boundaries.js`, `RESTRICTED`) rejects every other import.

## Interface

| File | Export | Methods | Owner (only allowed importer, per `RESTRICTED`) |
|---|---|---|---|
| `articles.ts` | `articlesRepo(db)` | `get(doi)`, `bulkGet(dois)`, `put(row: ArticleRow)` | `src/scholarly/**` |
| `status-checks.ts` | `statusChecksRepo(db)` | `put(row: StatusCheckRow)`, `latest(doi)` (newest row by `checkedAt`) | `src/scholarly/**` |
| `texts.ts` | `textsRepo(db)` | `get(doi, contentHash)`, `put(row: TextRow)`, `remove(doi, contentHash)` | `src/text/**` |
| `summaries.ts` | `summariesRepo(db)` | `get(doi, pipelineVersion)`, `put(row: SummaryRow)`, `latestByDoi(doi)`, `listRecent(limit)` (newest `createdAt` first) | `src/summary/validate.ts` only |
| `feedback.ts` | `feedbackRepo(db)` | `add(row: FeedbackRow)`, `bySummaryKey(summaryKey)`, `all()` | `src/workspace/**` |
| `logs.ts` | `logsRepo(db, capacity)` | `append(entry: LogEntry)`, `list()` (ordered by `seq`), `clear()` | `src/core/log*.ts` |

Row types (`ArticleRow`, `StatusCheckRow`, `TextRow`, `SummaryRow`, `FeedbackRow`) come from `../schema.ts` (see the [core/db contract](../README.md)).

## Invariants

- Import a repository only from its owner (table above). Adding a caller elsewhere fails `npm run lint`.
- `logsRepo.append` keeps a ring: it drops the caller's `seq` (Dexie assigns `++seq`), adds the row, then deletes the oldest rows until `count <= capacity`, all inside one `rw` transaction on `logs`.
- `statusChecksRepo.latest` and `summariesRepo.latestByDoi` sort ISO timestamp strings lexically. Timestamps must stay ISO-8601 in UTC for "latest" to be correct.
- Repositories do not validate rows. Callers validate with Zod before `put`; readers re-parse (for example `summary/validate.ts` `getSummary`).
- At the time of writing, only `logsRepo` (from `core/log-sink.ts`) and `summariesRepo` (from `summary/validate.ts`) have a non-test importer. Since ADR-0010, OP3 and OP12 store articles and status checks in the backend's SQLite, not here.

## Side Effects

- IndexedDB reads and writes on database `biovidgen` (stores `articles`, `status_checks`, `texts`, `summaries`, `feedback`, `logs`).
- `logsRepo.append` deletes the oldest log rows beyond `capacity`. `logsRepo.clear` deletes all of them.
- `textsRepo.remove` deletes one stored text.

## Verification

- Run from `extension/`: `npm test` (or `npx vitest run src/core/db`; catalog IDs `SVC0-INT-03`, `SYS-OBS-03`).
- Boundary rule: `npm run lint`. Types: `npm run typecheck`.
- On Windows, run Vitest from PowerShell, not Git Bash (memory.md gotcha 2026-12-05).
