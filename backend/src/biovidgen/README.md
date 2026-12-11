# biovidgen

## Overview

This is the BioVidGen local backend (ADR-0010). It is one FastAPI process, bound to `127.0.0.1` only, that serves the Chrome extension (a thin client) and, later, the local web app.

This directory holds the process shell:

- settings;
- the request boundary (Host check, Origin allowlist, CORS, body size, pairing token);
- the SQLite schema and its migrations;
- the structured log ring.

The domain logic is in the two subpackages.

## Interface

- `__main__.py`: `main()` starts the server. The `biovidgen` script in `pyproject.toml` (`uv run biovidgen`) and `python -m biovidgen` both call it. It runs uvicorn with:
  - `server_header=False`;
  - `proxy_headers=False`;
  - `access_log=False`.
- `__init__.py` holds `__version__`.
- `app.py`: `create_app(settings, fetch=http.fetch) -> FastAPI` serves these routes.

  | Route | Token | Returns | Errors |
  |---|---|---|---|
  | `GET /health` | not needed | `{"ok": true, "version": …}` | none |
  | `GET /api/v1/status` | needed | `{"paired": true}` | none |
  | `GET /api/v1/article?doi=` | needed | `scholarly.Resolved` | `400 BAD_DOI`, `404 NOT_FOUND`, `502 UPSTREAM_INVALID`, `503 UPSTREAM_DOWN` |
  | `GET /api/v1/status-check?doi=` | needed | `scholarly.StatusResult` | `400 BAD_DOI`, `503 UPSTREAM_DOWN` |
  | `POST /api/v1/graph` (body `ArticleText`) | needed | `graph.BuildSummary` | `400 BAD_DOI`, `422 BAD_BODY` |
  | `GET /api/v1/criba?doi=&q=&arg=` | needed | `graph.CribaAnswer` (builds from the OpenAlex abstract when the paper is new) | `400 BAD_DOI`, `400 BAD_QUESTION`, `404 NOT_FOUND`, `502`, `503` |
  | `POST /api/v1/text` (body `text.TextBlocks`) | needed | `text.TextSummary`: sizes only, never text (OP4, D40) | `400 BAD_DOI`, `413 BODY_TOO_LARGE`, `422 BAD_BODY` |
  | `POST /api/v1/summary` (body `text.TextBlocks`) | needed | `summary.Summary`, validated and stored by OP5V (D44: OpenRouter `:free` model, one section per call, when a key is saved; else the P0 stub: `[pendiente]` + first sentence as quote) | `400 BAD_DOI`, `413 BODY_TOO_LARGE`, `422 BAD_BODY` or `ALL_SECTIONS_FAILED` |
  | `GET /api/v1/provider` | needed | `{provider, models, keySet}`; never the key (D45) | — |
  | `POST /api/v1/provider/key` (body `{key, acknowledged: true}`) | needed | `{keySet: true}`; the key goes to the OS keychain | `422 BAD_KEY` or `NOT_ACKNOWLEDGED`, `503 KEYCHAIN_UNAVAILABLE` |
  | `POST /api/v1/provider/key/delete` | needed | `{keySet: false}` | — |
  | `POST /api/v1/forget?doi=` | needed | `{doi, forgotten: true}`: the paper's graph, its text in memory and its stored summaries (D46) | `400 BAD_DOI` |

  `DOI` is the regular expression that accepts a normalised DOI.
- `config.py`
  - `Settings(data_dir, port=8765, host="127.0.0.1", extension_ids=(), max_body_bytes=1_000_000)`, with `.db_path`.
  - `Settings.from_env()` reads `BIOVIDGEN_DATA_DIR`, `BIOVIDGEN_PORT` and `BIOVIDGEN_EXTENSION_IDS`.
  - `default_data_dir()`, plus the constants `LOOPBACK`, `DEFAULT_PORT` and `EXTENSION_ID`.
- `security.py`
  - `load_or_create_token(data_dir)` and `token_matches(given, expected)`.
  - `allowed_hosts(settings)` and `allowed_origins(settings)`.
  - The constants `CORS_HEADERS`, `PUBLIC_PATHS` (`/health`), `TOKEN_FILE` and `TOKEN_RE`.
- `db.py`
  - `connect(path)` is a context manager that makes one transaction.
  - `migrate(path)`, the `MIGRATIONS` list and `SCHEMA_VERSION` (6: logs, summaries, articles, status_checks, kg_nodes, kg_edges; 6 widens the kg_edges_dst index).
  - Tables: `logs`, `summaries`, `articles` and `status_checks`.
- `log.py`
  - `LogEntry`, `append(db, entry)` and `recent(db, limit)`.
  - `new_run_id()` and `is_run_id(value)`.
  - The constants `LOG_CAPACITY` (200) and `RUN_ID_PATTERN`.
- Subpackages:
  - `text/`: OP4 segmenter: visible text blocks from the content script → ArticleText v2 by heading (`headings.json`, en/es/pt), then the paper graph (runbook `docs/runbooks/op4.md`).
  - `graph/`: KG1 paper knowledge graph and criba questions; `build.py` is the only writer of `kg_nodes` and `kg_edges`; `qa.py` builds the ADR-0013 evidence pack and checks model answers, with no LLM call until OP5 (runbook `docs/runbooks/kg1.md`).
  - [scholarly](./scholarly/README.md): OP3 resolves article metadata from OpenAlex, and OP12 checks retraction and preprint status from OpenAlex and Crossref.
  - [summary](./summary/README.md): OP5V validates evidence verbatim, and is the only writer of `summaries`.

## Invariants

- **Loopback only.** `Settings.__post_init__` refuses any host other than `127.0.0.1`. It also refuses extension ids that do not match `[a-p]{32}`.
- **Every request passes the boundary.** The `boundary` middleware runs `guard`, whose checks run in a fixed order:
  1. Host must be in `127.0.0.1:<port>` or `localhost:<port>`. Otherwise `403 FORBIDDEN_HOST`.
  2. If an Origin is present, it must be on the allowlist: the backend's own origins plus `chrome-extension://<id>` for the configured ids. Otherwise `403 FORBIDDEN_ORIGIN`.
  3. An `OPTIONS` preflight passes without a token.
  4. A POST, PUT or PATCH must send `Content-Length`. A missing one gives `411`, a malformed one `400`, and one above `max_body_bytes` gives `413 BODY_TOO_LARGE`.
  5. `X-BVG-Token` must match the pairing token, compared with `hmac.compare_digest`, on every path except `/health`. Otherwise `401 UNAUTHORIZED`.
- **Never relax these checks.** The Origin allowlist and the token are what stop a malicious page after a user allows Local Network Access (spike S2).
- **CORS.** Headers go only to allowlisted origins, with `Vary: Origin`.
- **The pairing token** has 256 bits and is created once with `O_EXCL` and mode `0600`. A corrupt token file raises at start. The token is a secret (rule 2).
- **No API docs (BE0-SEC-09).** OpenAPI, Swagger and ReDoc are disabled, so nothing loads from a CDN.
- **Validated DOIs.** The DOI must match `app.DOI` before any upstream call. Only the DOI leaves the machine.
- **Migrations are append-only.** Never edit a shipped entry in `MIGRATIONS`. `PRAGMA user_version` tracks the schema version.
- **No free text in the log.** `LogEntry` is strict, and its keys are whitelisted.
  - `op` and `error_code` are constrained patterns.
  - `sizes` holds non-negative counts only.
  - The middleware logs the route name, never the raw path or query.
- **Run ids.** A run id from `X-BVG-Run-Id` is used only when it matches `RUN_ID_PATTERN`. Otherwise a new one is generated.
- **Logging never breaks a request.** The middleware suppresses `sqlite3.Error` from `append`.

## Side Effects

- **Data directory.** `create_app` creates the data directory and the token file `<data_dir>/token`.
- **Database.** `create_app` creates and migrates `<data_dir>/biovidgen.sqlite3`, with `journal_mode = WAL`, `synchronous = NORMAL` and `foreign_keys = ON`. It then deletes articles not refreshed for 90 days (`scholarly.resolve.forget_old`).
- **Request log.** Each request appends one `logs` row. The ring keeps the newest 200 rows.
- **Run id header.** Each response carries `X-BVG-Run-Id`.
- **Network listener.** The server listens on `127.0.0.1:<port>`, 8765 by default.
- **Outbound calls.** Outbound HTTPS goes only through `scholarly.http`, to OpenAlex and Crossref.

## Verification

Run these from `backend/`:

- `uv run pytest`
- one test: `uv run pytest -k be0_sec_04`
- `uv run ruff check .`
- `uv run ruff format --check .`
- `uv run python scripts/licence_gate.py`
