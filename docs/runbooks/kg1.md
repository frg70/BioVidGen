# Runbook: KG1 Paper knowledge graph and criba questions

Owner: dev lead. Decision: ADR-0012 (accepted 2026-12-10, option A; free-form questions: ADR-0013, accepted, built after OP5). Code: `backend/src/biovidgen/graph/` (`extract.py` rules, `lexicon.json` cues, `landscape.py` OpenAlex, `build.py` the only writer, `criba.py` questions); panel `extension/entrypoints/sidepanel/criba.tsx`, client `extension/src/backend/client.ts` (`criba`), contract `extension/src/contracts/criba.ts`, strings `cribaQ_*` and `criba*` in `_locales`. Plan: `docs/impl-plans/op/KG1-paper-graph.md` (delta D39). Tests: `backend/tests/test_kg1.py`. Practice: `backend/scripts/practice_kg.py`.

## What it does
`POST /api/v1/graph` takes the paper's text (`ArticleText`, the OP4 contract) and builds its part of one local graph:
- **From the paper, by rules:** study design, sample-size candidates, statistical methods, conflict-of-interest statements, and the authors' own gap, aim, contribution and limitation sentences. Each comes with its sentence and UTF-16 offsets, so it is verbatim by construction.
- **Assumed knowledge:** abbreviations used and never expanded, plus the designs and methods the paper names. Shown as "conocimiento previo, no del artículo".
- **Landscape, from OpenAlex by IDs only:** topic path (domain › field › subfield › topic), cited works, related works, the 10 most cited citing works.

`GET /api/v1/criba?doi=&q=&arg=` answers one of 16 fixed questions (list in the plan §4) from the stored graph. CONNECTIONS joins the paper to every other paper built on this machine through shared cited works, topics, designs, methods and abbreviations.

- **Only the DOI and OpenAlex W ids leave the machine** (rule 1). The text stays in `kg_nodes` (the paper node's body) in the local SQLite file.
- **No LLM** is called. Free-form questions wait for the owner (ADR-0012 option B changes rule 7).
- **The panel asks on demand:** a Criba section under the status chip lists the questions; nothing is sent until the student picks one. A paper asked about for the first time is built from its OpenAlex abstract (OP3; only the DOI goes out), so answers say "Solo con el resumen" until OP4 sends the page text to `POST /api/v1/graph`, which replaces it.

## Answers
| Backend answer | Cause | Client shows |
|---|---|---|
| 200 `{doi, facts, abbreviations, landscape, saved}` | built | — |
| 200 criba `{question, items, notFound, landscape}` | asked | items with their sentence or source; `notFound` → "no se encontró en el texto disponible" (never "no hay") |
| 400 `BAD_DOI` / `BAD_QUESTION` | client bug | — |
| 404 `NOT_FOUND` / 503 / 502 | first question about a paper OpenAlex does not know, or OpenAlex down | the panel shows "No se pudo consultar" |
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
- 41 KG1 tests; backend total 1,938; catalog KG1 26/29 (the 3 open rows are the practice hypotheses, measured: design 9/11, sample size 8/11, gap or aim 9/11).
- Timing: extraction ~100 ms, build p95 under 200 ms on a 60 KB paper with the landscape stubbed; criba p95 under 50 ms with 200 papers. Timing tests fail under heavy CPU load (see `memory.md`).
- Panel: 4 extension tests (contract, egress, failures, e2e with a11y); `extension/fixtures/backend/criba-answers.json` is checked against the backend by KG1-CON-01.
- Mutation: `uv run python scripts/mutation_run.py --unit kg1` (target 80%; `--file x.py` runs one file; qa.py joined 2026-12-10). **94.3%** (692/734; extract 267/303, landscape 88/89, criba 201/205, build 136/137), 2026-12-10.
  - First run 68.9% found real gaps: no test per section route, per cap, at the statement size bounds or per no-split word; the OpenAlex URLs, node kinds, paper body and log sizes were unchecked. Tests added.
  - It also found dead code, now removed: a 200-fact cap the per-kind caps never reach (58 at most), 500-id chunks (SQLite allows 32,766 parameters), the Spanish question texts (the panel uses `_locales`; KG1-PROP-02 now checks those), and two guards in MENTIONS that could never fire. MENTIONS now runs `find_quote` once per sentence: same answers, ~6x faster.
  - 42 survivors. Most are in `long_form` (Schwartz-Hearst index arithmetic: the tests cover the outcome on real abbreviations, not each step). Equivalent: `Literal` strings, `rstrip("sX")`, `range(3)` on a 4-level chain, `quote(safe="/X")`, the ms factor.
  - The runner printed survivors in cp1252 and crashed on the first non-Latin-1 one; stdout now replaces what it cannot encode.

## KGQ: free-form questions (ADR-0013)
Code: `backend/src/biovidgen/graph/qa.py`. Tests: `backend/tests/test_kgq.py`, `test_kgq_llm.py` (`KGQ-*`), e2e `tests/e2e/kgq.spec.ts`.

- Route `POST /api/v1/criba/free?doi=…&ai=1`, body `{"question": "…"}`: 409 `AI_OFF` without `ai=1` or a key (ADR-0008), 400 `BAD_QUESTION`, 502 `UPSTREAM` or `BAD_OUTPUT`. A paper not built yet is built from its OpenAlex abstract; the panel sends the page text first.
- `ask(pack, key)`: one call to the chosen OP5 provider (`BIOVIDGEN_LLM_PROVIDER`), strict `ANSWER_SCHEMA`, no tools, no repair; retries and the fallback model as OP5. Log row `KGQ.ask`: nodes, landscape, dropped, calls, tokens, claims, kept. Never the question.
- Panel: **Preguntar a la IA** beside **Preguntar**, only while Options → Resúmenes con IA is on.
- Live 2026-12-11 (NVIDIA, three P0 exit papers, "¿Qué variables ajustaron en el análisis y por qué?"): 3/3 answered, one call each, 17–23 s, 29–45 nodes, 0 dropped, 11 of 13 claims kept, all from the paper with verbatim quotes.

- `pack(db, doi, question, budget)`: every graph node of the paper that has a sentence, plus the MENTIONS sentences for each question word of 4+ letters. Ranked by question words matched, then kind (mention, design and method, author statements, rest), then paper order. Whole nodes are cut to `budget` characters, then numbered `S1…` in paper order; landscape (topic path, up to 20 cited works) comes last as `L1…`. `NOT_BUILT`, `BAD_QUESTION` (empty or over 500 characters).
- `prompt(pack)`: instructions, then nodes and the question inside `<<PACK-n>>…<<END-n>>` and `<<QUESTION-n>>…<<END-n>>` with a fresh 16-hex nonce; `<<` inside data becomes `‹‹`.
- `check(pack, raw)`: `ANSWER_SCHEMA` (strict, at most 10 claims), else `BAD_OUTPUT`. An `S` claim survives only if its quote (20+ characters, 4+ words, at most 400) is found by OP5V's matcher inside the cited node, and if every number in the claim is in that quote. `L` gives a landscape item, `background` a background item. A claim matching `VERDICT` is dropped.
- Mutation (`--file qa.py`): 96.8% (121/125), 2026-12-10. First run 61.9% found untested prompt format, budget edges, cited-works cap and quote bounds, and a kind-rank table that added nothing (removed: graph nodes before plain mentions is enough). Survivors: `Literal` strings, the first instruction line, `openalexId or ""`. kg1 unit with qa.py: 813/859, 94.6%.
- Spanish questions over English papers: `_terms` adds English words for each question word that starts with a stem in `graph/question_terms.json` (accents ignored; generic research vocabulary, ~170 stems). Kept apart from `lexicon.json` so built graphs keep their lexicon version.
- Selection recall, gold v0 (2026-12-11; 55 answerable questions drafted by Claude over the 11 CC-BY practice papers, kept outside the repo until the QFB lead and physician approve them): every supporting sentence in the pack for 23/55 (41.8%) before the map, 48/55 (87.3%) with it, the same as the questions asked in English. ADR-0013 revisit line is 30% misses: 58.2% before, 12.7% after. The map was written after seeing these questions, so 87.3% is optimistic; the expert questions are the held-out check. All 11 papers are 12–41k characters, under the 60k budget (owner asked whether an LLM should search instead; open).

## Stored text and forgetting (D46, 2026-12-10)
- Disk (`kg_nodes`, `kg_edges`) keeps only the graph's sentences, each with section and offsets. Full section text stays in backend memory for the last 32 papers (`graph/build.TEXTS`), for MENTIONS and the ADR-0013 pack; after a restart those search the stored sentences.
- `POST /api/v1/forget?doi=` (panel: **Olvidar este artículo**) deletes the paper's node and edges, its text in memory and every stored Summary of it. Shared nodes (designs, methods, topics, works) stay: they hold no paper text.
- A paper built more than 90 days ago is deleted at backend start and at each build. Graphs stored before D46 lose their `sections` at start.
- Check by hand: `sqlite3 <data dir>/biovidgen.sqlite3 "select count(*) from kg_nodes where body like '%"sections"%'"` answers 0.

## Claim links (ADR-0015 increment 4, 2026-12-11)
- On an AI Resumir, after `link()`, `graph/links.py` sends the paper's contained sentences (C1…, with section and kind) and topic names (T1…) in one call (prompt `graph/links.v2.txt`; v1 reviewed 2026-12-12 by NVIDIA Nemotron Ultra in place of the QFB lead and physician (owner's call, not a human review), changes applied in v2; OP5-HUM-01). `check` keeps PRODUCES (methodology→results), SUPPORTS (results→conclusions), FILLS (conclusion→gap sentence), CONTRIBUTES_TO (conclusion→topic) between sent items only.
- Stored by `GraphBuilder.store_links` as `ai_proposed` edges; a rebuild keeps them while the structure exists and prunes any whose sentence or topic is gone; a new summary clears them (proposed again). Log `KG1.links`: units, topics, calls, links, stored.
- Internal only (owner): no criba question reads these relations (KG1-SEC-10). Nothing uses them yet: increment 5 (KGQ walks the graph) is next, measured on the gold set.

## Sections (ADR-0015 increment 1, 2026-12-11)
- **The structure requires AI** (owner, ADR-0015 question 3): `_sections` returns nothing unless the paper's latest summary has a model `provider` (not `stub`). With AI off the graph is the KG1 star only and the Mapa's sections block says the AI builds the structure (`mapSectionsNeedAi`). A stub Resumir after an AI one removes the structure: the graph follows the latest summary, as the panel does.
- `GraphBuilder.link(doi, run_id)` rewrites one paper's section part in one transaction: `HAS_SECTION` paper → `section:{doi}:{main_topic|prerequisites|methodology|results|conclusions}`; `CONTAINS` section → sentence (KG1 facts by kind; OP5V quotes as `claim:{doi}:{slot}:{i}`), each edge with its quote; `NEEDS` prerequisites → shared `concept:{folded name}` (label `background_knowledge`); `BY` author, `TAGGED` keyword (OP3 cache), `HAS_STATUS` → `status:{doi}` (latest OP12 check).
- Runs at the end of every build and after every stored summary (`POST /api/v1/summary`; log row `KG1.link`, sizes only). No LLM, no network.
- `forget` deletes the paper's own nodes (paper, sections, status); shared concept, author and keyword nodes stay.
- The KGQ pack takes `CONTAINS` quotes like any graph node (kind `claim` for summary quotes).
- Practice set, no summary, AI off (2026-12-11): methodology 11/11 papers, conclusions 11/11, prerequisites 11/11, main topic 10/11, results 0/11 (no KG1 rule feeds results; Resumir fills it). Prerequisites hold up to 30 sentences with undefined abbreviations each: noisy until OP5 call 1 adds topic concepts.
- Criba question `SECTIONS` lists them; the Mapa shows one collapsible group per section with content (sentences as quotes, prerequisite concepts labelled background).
- `build()` writes the sections in its own transaction (one connection, one commit); `link()` is for after Resumir and reads the facts back. Reading them back cost ~27 ms of a ~110 ms build; link's own connections ~15% more. Now build is within 5% of its time before sections (measured alternating, 2026-12-11, under load).
- Migration 6 widens `kg_edges_dst` to `(dst, rel, paper, src)`: section edges doubled `kg_edges` and CONNECTIONS (a self-join) slowed ~40% from table lookups; covering, it is ~25% faster than before sections. KG1-PERF-03 checks the plan.
- Not yet: prerequisite background sections, claim-to-claim links, the graph walk for KGQ (ADR-0015 questions). `mutation_run.py --unit kg1` has not been rerun on this code (nightly will).


## Idea graph (KG2, ADR-0015 increments 2–3, 2026-12-11)
- **What:** after an AI Resumir has answered, a background task reads each body section as ideas (`graph/ideas.py`, one call per section, prompt `ideas.v2.txt`, model-reviewed 2026-12-12, not a human review; v2 adds the status `restated` for a section repeating the paper's own finding, which is dropped, KG2-UNIT-13) and `GraphBuilder.store_ideas` writes them: `paper USES|ADDS idea` (quote on that edge), `idea PRESENT_IN ref:<doi>` (year: OpenAlex work's if fetched, else the reference list's), `added BUILDS_ON used` within one section.
- **Shared:** one idea node per folded statement + references, so papers meet at an idea only when both match exactly. Ideas and references no edge reaches are deleted (forget, rebuild, a new summary).
- **Lifecycle:** cleared by each new summary (the AI one refills them), kept by a rebuild while the AI structure exists, gone with a stub summary.
- **Logs:** one `KG2.ideas` row per Resumir: sections, calls, failed, ideas, used, added, with_refs, stored. `failed` = sections whose calls all failed; `stored` 0 with `calls` > 0 means the model gave no idea with a verbatim quote.
- **Read:** criba `IDEAS_USED` (background: statement, sentence, earliest reference on this machine) and `IDEAS_ADDED`; Mapa → **Ideas** (two groups, or a note when AI is off); free-form questions see idea sentences as `used_idea` / `added_idea` nodes. An idea's statement is AI-written and shown as such; its sentence is verbatim.
- **Live (2026-12-11, 3 P0 exit papers, NVIDIA):** ideas kept 15 / 10 / 20 (used 11 / 0 / 15); used ideas with a source 0 / – / 9. Two causes found and fixed: PLOS prints no DOI in its references (only a "View Article" link), so the page now sends link DOIs per block (KG2-UNIT-09/10); every links call and most failed idea sections hit the 60 s per-call limit (a links call on 24 sentences takes ~58 s), so calls after the answer now get 180 s and links run in the background too (KG2-RES-01).
- **Live, second run (same papers, after the fixes):** links stored 18 / 14 / 5 in one call each; ideas 60 / 38 / 40, sections failed 0 / 1 / 2; used ideas with a source 21 of 28 (PLOS), 17 of 24, 0 of 18. The 0 was Frontiers: it cites "(1)", not "[1]" (110 markers on the page); round-bracket markers now resolve (KG2-UNIT-11), and a third live run still gave Frontiers 0 of 24: its numbers sit in their own block ("1."), so every entry was numbered one too high. Fixed (KG2-UNIT-12); checked offline on the real pages through the extension's linearise and the backend's segment: Frontiers 49 references (35 with DOI), 12 DOIs cited in the introduction (was 0); PLOS 45 (43), 17. No idea or reference was shared across the three papers (exact-match merging). **Fourth live run, after both fixes:** used ideas with a source 13 of 20 (PLOS), 13 of 25 (Frontiers, was 0), 21 of 38 (BMC); 19 / 15 / 39 distinct cited works; links 4 / 10 / 5. Frontiers did not reach export: its summary took 306 s, past the panel's 300 s limit, so the panel showed an error while the backend finished and read its ideas. The panel now waits 10 min (runbook op5).
- **Practice set (2026-12-11, 11 CC-BY papers from Europe PMC JATS, NVIDIA, sizes only):** the model proposed 910 ideas; 525 (57.7%) kept a verbatim quote and survived the check (179 used, 346 added). 46 sections, 64 calls, 5 failed (2 papers). 106–1,088 s per paper, median 265 s. Used ideas with a source: not measured here (the JATS path carries no reference list); the P0 exit pages above are the measure for that.
- **Cost:** up to 5 more model calls per AI Resumir (one per body section, plus the fallback model on refusal). The student does not wait for them.
