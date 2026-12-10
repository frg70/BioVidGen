# backend/scripts

## Overview

Dev-time command-line tools for the Python backend. None of them is imported by
the running server (`src/biovidgen/`). Run them from `backend/` with
`uv run python scripts/<name>.py`.

| Script | Purpose | Network | Used by |
|---|---|---|---|
| [`licence_gate.py`](./licence_gate.py) | Licence gate over installed distributions (CLAUDE.md rule 8) | none (runs `uv export`) | CI job `backend` (`.github/workflows/ci.yml`), `tests/test_supply_chain.py` |
| [`mutation_run.py`](./mutation_run.py) | Standard-library mutation tester for OP5V, OP3, OP12 and KG1 (delta D34) | none | `.github/workflows/nightly.yml` (matrix `op5v`, `op3`, `op12`, `kg1`), `tests/test_mutation_run.py` |
| [`practice_kg.py`](./practice_kg.py) | KG1 practice set: CC-BY JATS articles from Europe PMC, built into the graph with live OpenAlex, every criba question answered | **live** (Europe PMC, OpenAlex) | by hand; numbers in `docs/impl-plans/op/KG1-paper-graph.md` §2 |
| [`spike_op3.py`](./spike_op3.py) | Spike for OP3: field coverage and latency on sampled DOIs | **live** (Europe PMC, OpenAlex, Crossref) | by hand; numbers in `docs/impl-plans/op/OP3-resolve-metadata.md` |
| [`spike_op12.py`](./spike_op12.py) | Spike S3 for OP12: retraction, EoC and preprint signals | **live** (OpenAlex, Crossref) | by hand; numbers in `docs/impl-plans/op/OP12-check-status.md` |

## Interface

### `licence_gate.py`

- `RUNTIME_OK = {MIT, ISC, Apache-2.0, BSD-2-Clause, BSD-3-Clause, 0BSD, PSF-2.0, Python-2.0}`;
  `DEV_EXTRA = {MPL-2.0, Unlicense, CC0-1.0, BlueOak-1.0.0}` (allowed for dev-only packages).
- `CLASSIFIERS`: Trove licence classifier name to SPDX id.
- `Dist(name, expression, license, classifiers)` and `Violation(name, scope, licence)`: frozen dataclasses.
- `norm(name) -> str`: PEP 503 name normalisation.
- `is_allowed(expr, scope) -> bool`: `scope` is `"runtime"` or `"dev"`.
- `licence_of(d: Dist) -> str | None`: PEP 639 `License-Expression`, else an SPDX-like `License`
  field, else the `License ::` classifiers joined with `OR`.
- `check(dists, runtime) -> list[Violation]`: a distribution is `runtime` when its normalised
  name is in `runtime`, otherwise `dev`.
- `installed() -> list[Dist]`: every distribution in the current environment.
- `runtime_names() -> set[str]`: runtime closure from
  `uv export --no-dev --no-hashes --no-emit-project --format requirements-txt`.
- CLI: `uv run python scripts/licence_gate.py`. Prints each violation, then a summary. Exit 1 on any violation.

### `mutation_run.py`

- CLI: `uv run python scripts/mutation_run.py --unit op5v|op3|op12|kg1 [--workers 4] [--target <float>] [--file <name.py> ...]`.
  `--file` (repeatable) mutates only those files of the unit. Survivors print with `backslashreplace`, so a cp1252
  console cannot crash the report.
  Exit 0 when the score meets the target, 1 when below, 2 when the baseline tests fail on the unmodified copy.
- `UNITS: dict[str, Unit]`, `Unit(folder, targets, tests, deselect, target)`:

  | Unit | Files mutated (under `src/biovidgen/`) | Tests | `-k` deselect | Target |
  |---|---|---|---|---|
  | `op5v` | `summary/normaliser.py`, `evidence.py`, `validate.py` | `test_op5v_vectors.py`, `test_op5v_store.py`, `test_op5v_properties.py` | `not version_guard and not performance` | 90.0 |
  | `op3` | `scholarly/openalex.py` | `test_op3.py` | `not res_02 and not perf_01` | 80.0 |
  | `op12` | `scholarly/status.py` | `test_op12.py` | `not unit_21` | 90.0 |
  | `kg1` | `graph/extract.py`, `landscape.py`, `criba.py`, `build.py` | `test_kg1.py` | `not perf` | 80.0 |

- `Mutant(file, line, what, source)` and `mutants_of(file, source) -> Iterator[Mutant]`: one mutant per
  operator site. Operators: comparison swap (`_COMPARE`), `and`/`or` swap, `+`/`-` and `*`/`//` swap
  (`_BINARY`, also on augmented assignment), `not` removed, `if`/`while`/conditional-expression test
  negated, `continue` to `break`, booleans flipped, integers `+1`, non-empty strings suffixed with `X`.
- `TIMEOUT_S = 300`: per-mutant pytest timeout.

### `practice_kg.py`

- CLI: `uv run python scripts/practice_kg.py fetch|run <dir outside the repo> [--per-topic 1]`. Refuses a directory
  inside the repository.
- `fetch(out, per_topic)`: Europe PMC `lite` search per study type in `TOPICS`, keeps an article only when its own
  JATS licence is CC-BY (`licence`); resumes from files already downloaded.
- `to_article_text(xml, doi)`: JATS to an `ArticleText` dict. Strips numbered headings, matches them to `HEADINGS`,
  appends back-matter declarations (`BACK`) to `conclusions` (D39).
- `run(out)`: builds each article with `GraphBuilder` and live OpenAlex, asks every question in `criba.QUESTIONS`,
  writes `report.json` and `report.md` (`markdown`).

### `spike_op3.py`

- CLI: `uv run python scripts/spike_op3.py <out dir outside the repo> [--per-year 17] [--seed 3] [--regional]`.
- `get(url) -> (status, body, seconds)`: stdlib GET with a 15 s socket timeout; status 0 on `OSError`.
  Also imported by `spike_op12.py`.
- `sample(per_year, seed)`: MEDLINE DOIs from Europe PMC, one random day per draw, 2015 to 2026.
  Also imported by `spike_op12.py`.
- `sample_regional(per_journal)`: DOIs from the 8 Latin American ISSNs in `REGIONAL_ISSNS`, through Crossref.
- `fetch`, `report`, `pct`, `p95`, `main`.

### `spike_op12.py`

- CLI: `uv run python scripts/spike_op12.py <retraction_watch.csv> <out dir outside the repo> [--seed 7]`.
- `PREPRINT_PATTERN`: the OP12 plan §4 DOI pattern for bioRxiv/medRxiv preprints.
- `RETRACTING = {retraction, withdrawal, removal, partial_retraction}`: Crossref `updated-by` types counted as retracting.
- `rw_samples`, `crossref_sample`, `check`, `run`, `pct`, `wilson_low`, `report`, `main`.

## Invariants

- **No runtime import.** Nothing under `src/biovidgen/` imports these scripts. Tests load
  `licence_gate.py` through `sys.path` and `mutation_run.py` through `importlib`; keep their
  public names stable (`Dist`, `check`, `is_allowed`, `runtime_names`, `installed`, `UNITS`,
  `mutants_of`, `Unit.target`).
- **Standard library only.** `mutation_run.py` exists because mutmut refuses native Windows and
  cosmic-ray pulls in an LGPL package (D34). Do not add a third-party dependency to these scripts.
- **Licence policy matches CLAUDE.md rule 8.** GPL family, SSPL, proprietary, unknown and missing
  licences fail in both scopes. Adding a licence to `RUNTIME_OK` or `DEV_EXTRA` needs a dated
  dependency-register entry and owner approval. `is_allowed` parses the SPDX expression: `AND` binds
  tighter than `OR`, parentheses group, and anything it cannot parse (a `WITH` term included) fails closed.
- **Mutants never touch the source tree.** `mutation_run.py` copies `src/`, `tests/`,
  `pyproject.toml`, `extension/fixtures/{op5v,backend}` and `extension/public/_locales` (KG1-PROP-02) into a `bvg-mut-` temporary directory per
  worker and mutates only the copies. The baseline must pass before any mutant runs.
- **A timeout counts as killed** (`code == -1`) and is listed as `TIMEOUT`. Do not run timing tests
  or other CPU-heavy jobs next to a mutation run (memory gotcha, 2026-11-07).
- **Live network only in the spikes, never in PR tests.** The spike outputs hold raw API answers,
  including abstracts that may not be redistributable, and `spike_op12.py` reads the Retraction
  Watch CSV, which states no licence. Write their output outside the repository and commit only
  the numbers.
- The spikes sleep 0.25 s between DOIs to stay under the Crossref public pool's 5 requests per
  second. Keep the delay when changing them.

## Side Effects

- `licence_gate.py`: spawns `uv export` (fixed argv, no shell) in `backend/`; reads installed
  package metadata; prints to stdout; exit status.
- `mutation_run.py`: creates and deletes a temporary directory; writes mutated copies of the target
  files there; spawns `python -m pytest` subprocesses with `PYTHONPATH` and
  `HYPOTHESIS_STORAGE_DIRECTORY` pointing into the copy; uses `--workers` threads. Runs take minutes.
- `practice_kg.py`: HTTPS GETs to `www.ebi.ac.uk` (Europe PMC) and, through `GraphBuilder`, `api.openalex.org`
  (identifiers only); writes `<pmcid>.xml`, `manifest.json`, `report.json` and `report.md` into the output directory, and
  the graph into a SQLite file in a new temporary directory.
- `spike_op3.py`: HTTPS GETs to `www.ebi.ac.uk` (Europe PMC), `api.openalex.org` and
  `api.crossref.org` with User-Agent `BioVidGen-spike/0.1`; writes `dois.json`, `rows.json` and
  `NNN.oa.json` / `NNN.cr.json` into the output directory. A present `rows.json` skips the network
  and only reprints the report.
- `spike_op12.py`: reads the Retraction Watch CSV; HTTPS GETs to `api.openalex.org`,
  `api.crossref.org` and (through `sample`) Europe PMC; writes `rows.json` into the output directory,
  which also acts as a cache.

## Verification

- Run from `backend/`: `uv run pytest` (covers `licence_gate.py` in `tests/test_supply_chain.py`
  and `mutation_run.py` in `tests/test_mutation_run.py`) and `uv run ruff check .`.
- `uv run python scripts/licence_gate.py` must print `Licence gate passed`.
- The spike scripts have no tests; they are reproducible from their seeds against the live APIs.
