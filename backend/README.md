# backend

## Overview
The local Python backend (ADR-0010): one FastAPI process with SQLite, bound to `127.0.0.1` only, shared by the Chrome extension and the future local web app. It holds the domain logic and storage: OP3 article metadata, OP12 retraction and preprint status, KG1 paper knowledge graph and criba questions, and the OP5V evidence validator. Python 3.12, managed with uv; package `biovidgen-backend` (MIT).

## Subdirectories & System Boundaries
- [src](./src/README.md): the `biovidgen` package.
  - [biovidgen](./src/biovidgen/README.md): process shell, request guard, settings, migrations, log ring, routes.
  - [scholarly](./src/biovidgen/scholarly/README.md): OP3 and OP12, the only outbound HTTP client (stdlib, allowlist).
  - [summary](./src/biovidgen/summary/README.md): OP5V, verbatim evidence validation.
  - `src/biovidgen/graph/`: KG1 paper graph and criba questions (contract: `docs/runbooks/kg1.md`, ADR-0012).
- [scripts](./scripts/README.md): dev-time CLIs (licence gate, mutation runner, spikes, KG1 practice set). Never imported by `src/`.
- `tests/`: pytest; each test's docstring starts with its catalog ID.

## Global Invariants
- Binds to `127.0.0.1` only; every request passes the Host check, the Origin allowlist and the pairing token (BE0-SEC-01…04). `/health` is the only public path.
- Outbound HTTP only through `scholarly/http.py` (stdlib `urllib`, OS certificate store), only to `api.openalex.org` and `api.crossref.org`, carrying identifiers only (rule 1, rule 8).
- One writer per table (rule 4): `summary/validate.py` → `summaries`; `scholarly/resolve.py` → `articles`; `scholarly/check.py` → `status_checks`; `graph/build.py` → `kg_nodes`, `kg_edges`.
- Migrations in `db.py` are append-only; `PRAGMA user_version` tracks the schema (5 since KG1).
- Runtime dependencies are MIT, BSD, Apache-2.0, ISC or PSF-2.0, checked by `scripts/licence_gate.py`; no httpx, requests or certifi at runtime.
- No LLM is called yet; no endpoint rates a paper (rule 10).

## Global Side Effects
- Creates `<data dir>` with `token` (the pairing secret, rule 2) and `biovidgen.sqlite3` (WAL).
- HTTPS GETs to OpenAlex and Crossref.
- Listens on `127.0.0.1:8765` by default (`BIOVIDGEN_PORT`).

## System Verification
Run from `backend/`:
```sh
uv sync --locked
uv run ruff check .
uv run ruff format --check .
uv run pytest
uv run python scripts/licence_gate.py
uv run python scripts/mutation_run.py --unit kg1   # also op5v, op3, op12; minutes
```
