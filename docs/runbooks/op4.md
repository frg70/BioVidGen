# Runbook: OP4 Acquire text (DOM)

Owner: dev lead. Decisions: D39 (ArticleText v2, `declarations`), D40 (blocks to the backend, Readability, pt synonyms, collapsed content, open shadow roots). Code: `backend/src/biovidgen/text/` (`contracts.py` the block contract, `segment.py` the segmenter, `headings.json` the synonyms). Plan: `docs/impl-plans/op/OP4-acquire-segment-text.md`. Tests: `backend/tests/test_op4.py`.

## What it does
`POST /api/v1/text` takes the page's visible text as blocks in document order (`{doi, lang, blocks: [{tag, level, text}]}`) and:
1. cleans each block: NFC, soft hyphens removed, whitespace runs collapsed (a tab run on one line, a table row, stays a tab);
2. splits it into sections by heading (`headings.json`, en/es/pt; accents, case, numbering and a trailing colon ignored). A deeper heading stays inside its section. References and supplementary lists are dropped. Back matter (conflicts, funding, ethics, data availability, acknowledgements) goes to `declarations`;
3. with no known heading, makes one abstract, split when it is a structured abstract (`BACKGROUND: … METHODS: …`); source `abstract_only`;
4. caps all sections together at 200,000 characters, whole blocks, in paper order (`truncated`);
5. builds the paper graph (KG1) from it, replacing an abstract-only build.

It answers sizes only: `{doi, source, usable, truncated, sections: {name: characters}, missing, graph}`. Never text.

- `usable`: methods and results each hold at least 300 characters.
- `missing`: the IMRaD sections not found; `declarations` is never missing.
- `contentHash`: sha256 of the section texts only, so heading wording, level and whitespace do not change it.

## Answers
| Backend answer | Cause | Client shows |
|---|---|---|
| 200 summary | segmented and built | the criba answers now say "texto completo" |
| 400 `BAD_DOI` | client bug | — |
| 413 `BODY_TOO_LARGE` | page over 1 MB of blocks | criba stays on the abstract |
| 422 `BAD_BODY` | unknown tag, bad level, over 20,000 blocks | — |

Log: one `OP4.text` row per call with `blocks`, `usable`, `truncated` and characters per section. Never text.

## Change the synonyms
Edit `headings.json`, bump `version`, run `uv run pytest tests/test_op4.py`. OP4-CFG-01 fails if two synonyms fold to the same key (e.g. es "Conclusión" and en "Conclusion").

## Open
- Extension half (content script, Readability, the POST): next increment.
- OP4-SEC-04 says ArticleText is not stored unless pinned; KG1 stores section text in `kg_nodes` (the paper node body). Owner to decide.
- Spike H1/H2 on open-access publishers: not run yet.
