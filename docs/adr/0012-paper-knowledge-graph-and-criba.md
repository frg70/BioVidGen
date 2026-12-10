# ADR-0012: A paper knowledge graph (Mapa + Criba) in the local backend

Status: **Accepted** (2026-12-10, owner), option A. A is built on `feat/kg1-paper-graph`. B moved to ADR-0013 (accepted 2026-12-10: free-form questions over graph nodes, rule 7 amended). C rejected.

## Context
The owner wants students to understand a paper, not only read its summary: what the paper adds to its field, what knowledge it assumes, and answers to questions about it that draw on both the paper and its field. "Criba" is now the act of asking questions over that combined knowledge. The fields come from the v1 process map: Criba's `ScreeningReport` (study design, sample size, statistics reported, conflicts of interest, each with a verbatim sentence) and Mapa's `CitationGraph` (OP7, deterministic, OpenAlex citations).

What already exists:
- OP3 resolves the paper's OpenAlex record (topics, keywords). OP12 checks its status.
- OP5V guarantees that every claim shown comes with a quote found verbatim in the paper (rule 5).
- `Summary.prerequisiteTopics` is a flat list labelled "background knowledge, not from the paper" (rule 10).
- OP4 (page text) is not built, so the backend has no paper text yet.

Drivers:
- **Rule 1:** scholarly APIs receive identifiers only. Searching OpenAlex by the paper's words is out.
- **Rule 5 and rule 10:** every statement about the paper needs a verbatim quote; nothing rates the paper; background knowledge is labelled as such.
- **Rule 7:** the LLM gets one section per call, no tools, schema-only output.
- **Rule 9:** $0. OpenAlex single-record lookups are free; list calls cost $0.10 per 1,000 (budget $0.10/day keyless).
- **Local scale:** one student, tens to hundreds of papers, a laptop.

## Options
| Option | How it works | Upside | Cost | What gets hard |
|---|---|---|---|---|
| A. Deterministic graph + question templates (chosen for now) | Rules and fixed lexicons pull the Criba fields, the author's own gap, aim, contribution and limitation sentences, abbreviations and named methods from the text, each with its sentence and offsets. OpenAlex, followed by IDs only, adds topic path, references, related and citing works. Questions are a fixed set, each a query over SQLite tables | No LLM, no new dependency, no rule change. Every paper statement is a verbatim sentence by construction. Works offline except the landscape | Recall of cue rules is limited; misses paraphrased gaps; English and Spanish cues only | Open questions ("why Cox and not logistic?") cannot be answered |
| B. A + free-form Q&A by the LLM over the graph | The question, the matching graph items and their sentences go to the user's LLM; output schema-constrained; every paper claim must cite a sentence OP5V finds verbatim; landscape items cite OpenAlex IDs; background is labelled | Answers open questions with the same guarantee as the summary | Changes rule 7 (several sections and other papers' titles per call). Token cost on free tiers (S5 still open) | Prompt injection surface grows with more text per call; evaluation needs a gold set of questions |
| C. GraphRAG-style (LLM builds the graph, embeddings for retrieval) | An LLM extracts entities and relations from every chunk; a local embedding model indexes them | Richer graph, semantic search | Many LLM calls per paper; a new runtime dependency (embedding model, licence check, RAM); relations the LLM invents cannot be quoted | Every edge is an unverified claim, against rule 5 and rule 10 |

## Decision
Build **A** now as unit KG1, in `backend/src/biovidgen/graph/`. **B** continues as ADR-0013 (accepted 2026-12-10). Reject **C**.

- The graph lives in two SQLite tables, `kg_nodes` and `kg_edges` (migration 5). `graph/build.py` is their only writer (rule 4). A paper's edges are replaced in one transaction when it is rebuilt.
- Concept nodes (designs, statistical methods, abbreviations, topics, cited works) are shared across papers, so one store holds the student's whole reading and the CONNECTIONS question can join papers.
- Each answer item carries its provenance: `paper` (sentence with section and UTF-16 offsets), `landscape` (OpenAlex ID and DOI) or `background` (named only, "conocimiento previo, no del artículo"). No item judges the paper.
- Input is `ArticleText` (the OP4 contract), sent by `POST /api/v1/graph`. Until OP4 exists, only the practice script and tests feed it.

## Consequences
Good:
- No rule changes, no new dependency, no paid call. Landscape costs about 3 OpenAlex list calls per paper.
- The same guarantee as the summary: nothing about the paper is shown without its sentence.
- One knowledge place: every built paper joins the same graph.

Bad:
- Cue rules miss what authors say in other words; "not found in the text" will be common and must never read as "absent".
- ArticleText has no back-matter section, so conflict-of-interest statements are found only when they sit inside a known section (D39: the owner decided on 2026-12-10 to add a `declarations` section with OP4, a breaking contract change).
- No open questions until B.

## Revisit when
- The practice set or the gold set shows field recall below 70% for design or sample size: add the LLM path for those fields through OP5/OP5V (no rule change: one section per call).
- ADR-0013 is accepted and rule 7 amended: write the `KGQ-*` tests (injection, pack bounds, provenance, no-verdict) before code, once OP5 exists.
- A student library passes ~5,000 papers or queries pass 100 ms: add indexes or move to a graph store.
