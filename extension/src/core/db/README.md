# core/db

## Overview

The extension's IndexedDB database `biovidgen`, schema v1 (SVC0 plan §2), built on Dexie. It owns the store layout and how the database is opened. Module code never sees the tables: the composition root passes an opaque `DbHandle`, and each module reaches its store only through its repository in [`./repos`](./repos/README.md).

## Interface

- `index.ts`
  - `type DbHandle`: opaque branded handle. Its type exposes no tables.
  - `openDb({ name?, dexie? }): Promise<Result<DbHandle, DbCode>>`: opens the database. On any failure (private profile, quota, blocked upgrade) it returns `err('DB_OPEN_FAIL')` instead of throwing, so the caller can fall back to memory-only mode.
  - `type DbCode = 'DB_OPEN_FAIL'`.
  - `unwrap(db): BioVidGenDb`: documented as "for core/db/repos only".
  - `requestPersistence(storage = navigator.storage): Promise<boolean>`: calls `storage.persist()`. Returns `false` when storage is missing, denied or throws.
- `schema.ts` (private to `core/db`)
  - `DB_NAME = 'biovidgen'`, `DB_VERSION = 1`.
  - `STORES_V1`: `articles: 'doi, fetchedAt'`, `status_checks: '[doi+checkedAt], doi'`, `texts: '[doi+contentHash], doi'`, `summaries: '[doi+pipelineVersion], doi, createdAt'`, `feedback: '++id, summaryKey'`, `logs: '++seq, runId, at'`.
  - Row types: `ArticleRow`, `StatusCheckRow`, `TextRow`, `SummaryRow`, `FeedbackRow` (open records with their key fields typed), `LogRow = LogEntry`.
  - `class BioVidGenDb extends Dexie` with one `Table` per store. `type DexieOptions`.
- Child: [repos](./repos/README.md): one repository per store, each with a single owner.

## Invariants

- Only files under `src/core/db/**` may import `core/db/schema`. The boundary lint enforces this (`extension/eslint-rules/boundaries.js`, `RESTRICTED`).
- Lint does not stop other code from importing `unwrap` from `core/db/index`. "Only repos unwrap" holds by convention and review, plus the opaque type (SVC0-TYPE-01). Do not call `unwrap` outside `repos/`.
- Changing `STORES_V1` changes the schema. That needs a `DB_VERSION` bump and a Dexie upgrade path. SVC0-INT-01 asserts the exact stores, keys and indexes.
- Row types stay open (`Record<string, unknown>`) until each entity's contract lands in `src/contracts`. Validate rows with Zod at the module boundary.

## Side Effects

- `openDb` creates or opens the IndexedDB database (default name `biovidgen`).
- `requestPersistence` asks the browser for persistent storage, so Chrome does not evict the data.

## Verification

- Run from `extension/`: `npm test` (or `npx vitest run src/core/db`; catalog IDs `SVC0-INT-01`, `SVC0-INT-02`, `SVC0-INT-03`, `SVC0-UNIT-17`, `SVC0-TYPE-01`, `SYS-OBS-03`).
- `npm run lint` (schema import boundary) and `npm run typecheck`.
