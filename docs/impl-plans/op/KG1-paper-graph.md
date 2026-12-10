# KG1 · Paper knowledge graph and criba questions (DETERMINISTIC, backend)

ADR-0012 option A. Unit owner: dev lead. Catalog rows: `KG1-*` in `docs/testing/test-catalog.md`.

## 1. Objective and metrics
Give the student, for one paper and across everything they have built: what kind of study it is and on how many people, which methods it uses, what the authors say they add and what they admit they did not do, what knowledge the paper assumes, where it sits in its field, what it builds on and what came after.

| Metric | Target | Measured by |
|---|---|---|
| Paper statements with a verbatim sentence | 100% | KG1-PROP-01 (offsets slice the section text exactly) |
| Study design found and right, practice set | ≥ 9 of 12 | practice report, read by hand |
| Sample size: the right n among the candidates | ≥ 8 of 12 | same |
| Build time without landscape, p95 | ≤ 200 ms on a 60 KB paper | KG1-PERF-01 |
| Criba answer, p95 | ≤ 50 ms with 200 papers stored | KG1-PERF-02 |
| OpenAlex calls per build | 1 single record + ≤ 3 list calls | KG1-UNIT-12 |

## 2. Hypotheses (practice set, `scripts/practice_kg.py`)
- H1: cue rules find the design in ≥ 75% of 12 CC-BY papers of 12 study types. Adapt: fewer than 9 → route design through OP5 with OP5V (one section per call, no rule change).
- H2: the right n appears among ≤ 5 candidates in ≥ 66%. Adapt: same as H1.
- H3: at least one gap or aim sentence is found in ≥ 75%. Adapt: widen cues from the misses, then LLM.

**Results (2026-12-10, 11 papers; Europe PMC failed on the survival topic):** read by hand against each paper.

| Hypothesis | Result | Verdict |
|---|---|---|
| H1 design | right design among the items 9/11 (82%); as the first item 8/11 (73%). Misses: a correlates analysis inside an RCT reads as RCT; an environmental prevalence survey names no design; a qualitative study is listed after a "cross-sectional" mention | pass (among items), first item just under |
| H2 sample size | the right total among ≤ 5 candidates 8/11 (73%). Misses: an RCT whose results section the script did not map, an immunology sub-study, an animal study with per-group n only | pass |
| H3 gap or aim | a right sentence 9/11 (82%). Misses: a paper whose introduction the script did not map, a sentence that only mentions "aims" | pass |

The first run scored lower; four causes were fixed with tests: numbered JATS headings ("2. Materials and Methods") dropped whole sections in the practice script; an en dash in "case–control" did not match; bare headings ("Conflicts of Interest") were returned as statements; `n =` was ranked before the total stated in the abstract. Seen and not fixed: CONTRIBUTION often returns comparison sentences ("consistent with previous reports"); a heading and its first sentence can arrive glued ("Competing interestsThe authors") when the text joins them; 2 of 11 designs carry a second, wrong design from a passing mention.

## 3. Security and rule tests first
- Rule 1: OpenAlex URLs carry only the DOI or `W` IDs; no text from the paper (KG1-SEC-01).
- Rule 3/7: nothing here calls an LLM; text from the paper is stored and returned as data, never as markup.
- Rule 4: only `graph/build.py` writes `kg_nodes` and `kg_edges` (KG1-SEC-02).
- Rule 6/10: no answer contains a verdict word list (`bueno`, `malo`, `confiable`, `de baja calidad`, `good`, `bad`, `reliable`, `low quality`, `not retracted`, `no retractado`) outside quoted paper sentences (KG1-PROP-02).
- Input limits: `ArticleText` passes the strict contract; the 1 MB body cap applies; the per-kind caps bound a paper to 58 facts with lexicon v2 (3 designs, 5 sizes, 27 methods, 5 each of gap, aim, contribution and limitation, 3 conflict-of-interest).

## 4. Spec
### Graph
Node ids are typed strings:

| Node | Id | Label |
|---|---|---|
| paper | `paper:<doi>` | DOI |
| design | `design:<key>` | design name from the lexicon |
| method | `method:<key>` | statistical method from the lexicon |
| abbreviation | `abbr:<ABBR>` | the abbreviation |
| topic, subfield, field, domain | `topic:<T…>` etc. | OpenAlex display name |
| work | `work:<W…>` | title from OpenAlex |

| Edge (`rel`) | From → to | Body |
|---|---|---|
| `FACT` | paper → `fact:<kind>:<n>` (no node) | `{kind, label, key, quote}` |
| `HAS_DESIGN` | paper → design | `{quote}` |
| `USES_METHOD` | paper → method | `{quote}` |
| `DEFINES` | paper → abbr | `{expansion, quote}` |
| `ASSUMES` | paper → abbr | `{quote}` of first use. The ASSUMED question also lists the `HAS_DESIGN` and `USES_METHOD` targets as background |
| `IN_TOPIC` | paper → topic | `{score}` |
| `PART_OF` | topic → subfield → field → domain | `{}` |
| `CITES` | paper → work | `{doi, year}` |
| `CITED_BY` | paper → work | `{doi, year}` |
| `RELATED` | paper → work | `{doi, year}` |

`quote = {section, start, end, text}`; offsets are UTF-16 units into `ArticleText.sections[section].text`, like OP5V evidence.

Fact kinds: `design`, `sample_size`, `statistic`, `coi`, `gap`, `aim`, `contribution`, `limitation`.

### Extraction (`graph/extract.py`, pure)
- Sentences: split on newlines and on `. ! ?` followed by space and an upper-case letter or a bracket, except after `et al`, `e.g`, `i.e`, `Fig`, `vs`, `approx`, `no`, `p`.
- Lexicon `graph/lexicon.json` (versioned, like `preprint-patterns.json`): designs ordered from specific to general (a meta-analysis is not also called a cohort), methods, and cue phrases for gap, aim, contribution, limitation and conflict of interest, in English and Spanish. Matching is whole-word and case-insensitive on the sentence.
- Sections searched per kind: design → abstract, methods, then the rest; sample size → abstract, methods, results; gap → introduction, abstract; aim → introduction, abstract, methods; contribution → discussion, conclusions, abstract; limitation → discussion, conclusions; coi → every section, last first.
- Sample size: `n = 123` and `123 [one adjective] patients|participants|…` (English and Spanish nouns), abstract then methods then results, in text order inside each section, up to 5 candidates with their sentences. No pick: the student decides (FMEA "n screened vs analysed"). Years before a noun are skipped.
- A cue sentence shorter than 20 characters or 4 words is a heading, not a statement, and is skipped. Any dash in a cue matches any dash or a space.
- Abbreviations: Schwartz–Hearst (2003) on `long form (SF)`; a short form used without any definition is `ASSUMES`. Stop list: roman numerals, `USA`, `UK`, `EU`, `WHO` is kept (it is knowledge).
- Methods and designs named in the paper are `ASSUMES` as well: the paper uses them, the reader must know them.

### Landscape (`graph/landscape.py`, pure URL builders and parsers)
1. `GET /works/doi:<doi>?select=id,doi,topics,referenced_works,related_works,cited_by_count` (free).
2. `GET /works?filter=openalex:W1|…|W100&select=id,doi,display_name,publication_year&per-page=100` for references and related works, in chunks of 100 (list call).
3. `GET /works?filter=cites:<W>&sort=cited_by_count:desc&select=…&per-page=10` (list call).
A failure leaves `landscape = "unavailable"`; the paper facts are stored anyway.

### Criba questions (`graph/criba.py`)
| Id | Pregunta | Answer |
|---|---|---|
| DESIGN | ¿Qué tipo de estudio es? | design facts |
| SAMPLE | ¿Con cuántos participantes? | n candidates |
| STATISTICS | ¿Qué métodos estadísticos usaron? | method facts |
| COI | ¿Declaran conflictos de interés? | coi sentences |
| GAP | ¿Qué hueco de conocimiento dicen atender? | gap sentences |
| AIM | ¿Qué se propusieron? | aim sentences |
| CONTRIBUTION | ¿Qué dicen los autores que aporta? | contribution sentences |
| LIMITATIONS | ¿Qué limitaciones reconocen? | limitation sentences |
| ASSUMED | ¿Qué conocimientos previos asume? | `ASSUMES` targets (background) + topic path (landscape) |
| ABBREVIATION | ¿Qué significa {sigla}? | expansion with quote, or "no se define en el artículo" |
| MENTIONS | ¿Dónde menciona {término}? | sentences containing the term after the OP5V normaliser (exact, rule 5) |
| FIELD | ¿Dónde se ubica en su campo? | domain › field › subfield › topic |
| BUILDS_ON | ¿Sobre qué trabajos se apoya? | `CITES` |
| CITED_BY | ¿Qué trabajos lo citan? | `CITED_BY` |
| RELATED | ¿Qué trabajos se relacionan? | `RELATED` |
| CONNECTIONS | ¿Qué otros artículos que leí se conectan con este? | other stored papers sharing a cited work, a topic, a design, a method or an abbreviation, with what they share |

Answer: `{question, doi, items[{text, provenance, quote?, source?}], notFound, landscape}`. `notFound` means "no se encontró en el texto disponible", never "does not exist".

### API
- `POST /api/v1/graph` body `ArticleText` → 200 `{doi, facts, abbreviations, landscape, saved}`; 400 `BAD_DOI`; 422 bad body.
- `GET /api/v1/criba?doi=&q=&arg=` → 200 answer; 400 `BAD_DOI` / `BAD_QUESTION`; 404 `NOT_BUILT`.
Both behind the BE0 guard (Host, Origin, token).

## 5. Bottlenecks and trade-offs
- Cue rules over sentences: O(sentences × cues), ~1,000 × ~150 on a long paper; precompiled alternations keep it to a few ms.
- Shared nodes are upserted (`INSERT OR IGNORE`); edges per paper are deleted and inserted in one transaction, so a rebuild is idempotent.
- Recall vs. precision: cues are tight; a missed sentence shows "no se encontró", a wrong one would show a real sentence under the wrong question. The student always sees the sentence, so a wrong one is visible.

## 6. Not in this unit
- Full text in the panel: needs OP4. Until then `GET /api/v1/criba` builds a new paper from its OpenAlex abstract (added 2026-12-10, KG1-API-02) and the panel's Criba section asks on demand.
- LLM free-form questions (ADR-0013, accepted 2026-12-10; built after OP5), embeddings (C), MeSH (licence `[verify]`).
- Retiring `Summary.prerequisiteTopics`: kept; ASSUMED complements it with items that carry a sentence.

## 7. Tasks
1. Catalog rows, delta D39 (proposal), ADR-0012.
2. Tests red: extract, landscape, build, criba, API, security.
3. `lexicon.json`, `extract.py`, `landscape.py`, `contracts.py`, `build.py`, `criba.py`, migration 5, routes.
4. Practice run, numbers into this plan §2 and `memory.md`; runbook `docs/runbooks/kg1.md`.
