# Runbook: KG1 Paper knowledge graph and criba questions

Owner: dev lead. Decision: ADR-0012 (Proposed; option A built). Code: `backend/src/biovidgen/graph/` (`extract.py` rules, `lexicon.json` cues, `landscape.py` OpenAlex, `build.py` the only writer, `criba.py` questions). Plan: `docs/impl-plans/op/KG1-paper-graph.md` (delta D39). Tests: `backend/tests/test_kg1.py`. Practice: `backend/scripts/practice_kg.py`.

## What it does
`POST /api/v1/graph` takes the paper's text (`ArticleText`, the OP4 contract) and builds its part of one local graph:
- **From the paper, by rules:** study design, sample-size candidates, statistical methods, conflict-of-interest statements, and the authors' own gap, aim, contribution and limitation sentences. Each comes with its sentence and UTF-16 offsets, so it is verbatim by construction.
- **Assumed knowledge:** abbreviations used and never expanded, plus the designs and methods the paper names. Shown as "conocimiento previo, no del artículo".
- **Landscape, from OpenAlex by IDs only:** topic path (domain › field › subfield › topic), cited works, related works, the 10 most cited citing works.

`GET /api/v1/criba?doi=&q=&arg=` answers one of 16 fixed questions (list in the plan §4) from the stored graph. CONNECTIONS joins the paper to every other paper built on this machine through shared cited works, topics, designs, methods and abbreviations.

- **Only the DOI and OpenAlex W ids leave the machine** (rule 1). The text stays in `kg_nodes` (the paper node's body) in the local SQLite file.
- **No LLM** is called. Free-form questions wait for the owner (ADR-0012 option B changes rule 7).
- **The panel does not call it yet:** it needs page text, which arrives with OP4.

## Answers
| Backend answer | Cause | Client shows |
|---|---|---|
| 200 `{doi, facts, abbreviations, landscape, saved}` | built | — |
| 200 criba `{question, items, notFound, landscape}` | asked | items with their sentence or source; `notFound` → "no se encontró en el texto disponible" (never "no hay") |
| 400 `BAD_DOI` / `BAD_QUESTION` | client bug | — |
| 404 `NOT_BUILT` | the paper was never built | build first |
| 422 `BAD_BODY` | the body is not an `ArticleText` | — |

`landscape: "unavailable"`: OpenAlex failed or answered with another work (D37). Paper facts are stored anyway; rebuild later to add the landscape.

## Cost
Per build: 1 free single-record call plus up to 3 list calls (works in chunks of 100, citing works). List calls cost $0.10 per 1,000; the keyless budget of $0.10/day covers about 300 builds a day.

## Failures and responses
| Failure | Detection | Response |
|---|---|---|
| A question is often "no encontrado" | practice report, student reports | read the paper's sentence that should have matched; add the cue to `lexicon.json` with a test; bump `version` |
| A wrong sentence under a question | student report | the sentence is real but the cue is too loose: tighten it in `lexicon.json` with a test |
| Landscape always unavailable | log `KG1.build` with `sizes.landscape_ok` 0 | check status.openalex.org; compare `https://api.openalex.org/works/doi:<doi>?select=id,doi,topics` |
| Builds slow | log `duration_ms` | almost all time is OpenAlex (about 1 s for 4 calls); extraction is ~100 ms on a 60 KB paper |

## Logs
One row per build, `op = KG1.build`: run id, duration, `sizes = {facts, defined, assumed, landscape_ok, edges, calls}`. Never the DOI or any text. Criba reads are not logged.

## Practice set
`uv run python scripts/practice_kg.py fetch <dir outside the repo>` downloads 12 CC-BY articles (one per study type) from Europe PMC as JATS XML, checking each article's own licence. `… run <dir>` builds them with live OpenAlex and writes `report.json` and `report.md`. The script refuses a directory inside the repo. The texts stay out of the repo until Q7 (gold-set licensing) is decided. Last run: 2026-12-10, results in the plan §2.

Gotchas:
- Europe PMC search answers 500 or times out on some queries; the script skips the topic and resumes from the files already downloaded.
- JATS headings are often numbered ("2. Materials and Methods"); the script strips the numbers. OP4 will need the same.
- `ArticleText` has no back-matter section; the script appends declarations to `conclusions` (D39 proposes a `declarations` section).

## Acceptance (2026-12-10)
- 27 KG1 tests; backend total 1,923; catalog KG1 26/29 (the 3 open rows are the practice hypotheses, measured: design 9/11, sample size 8/11, gap or aim 9/11).
- Timing: extraction ~100 ms, build p95 under 200 ms on a 60 KB paper with the landscape stubbed; criba p95 under 50 ms with 200 papers. Timing tests fail under heavy CPU load (see `memory.md`).
- Not done: mutation run for `graph/` (add a `kg1` unit to `scripts/mutation_run.py`), the panel view (after OP4), the extension's Zod mirror of `CribaAnswer` (with the view).
