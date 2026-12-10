# src

## Overview

This directory is the source root of the backend's `uv_build` package. `pyproject.toml` sets `module-name = "biovidgen"`. Its only child is the `biovidgen` package: the local FastAPI and SQLite backend, bound to `127.0.0.1` (ADR-0010).

## Subdirectories & Boundaries

- biovidgen: [./biovidgen/README.md](./biovidgen/README.md). This is the process shell: settings, the request boundary (Host, Origin, CORS, body size, pairing token), SQLite migrations and the structured log ring. It serves `/health`, `/api/v1/status`, `/api/v1/article` and `/api/v1/status-check`. It has two subpackages:
  - [scholarly](./biovidgen/scholarly/README.md) holds OP3 and OP12, and is the only code that makes outbound HTTPS calls (to OpenAlex and Crossref).
  - [summary](./biovidgen/summary/README.md) holds OP5V, the verbatim evidence validator.
