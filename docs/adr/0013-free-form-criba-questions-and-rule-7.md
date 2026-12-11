# ADR-0013: Free-form criba questions answered by the LLM (amends rule 7)

Status: **Accepted** (2026-12-10, owner), as option C with the owner's change: the unit sent to the LLM is the set of graph nodes that answer the question, not a section. A node's section is one of its attributes. The deterministic half (`backend/src/biovidgen/graph/qa.py`: evidence pack, prompt wrapper, answer checker; catalog `KGQ-*`) is built. The LLM call (`qa.ask`, `POST /api/v1/criba/free`, panel button **Preguntar a la IA**) was built on 2026-12-11 on OP5's providers, after the owner pointed at the NVIDIA key. It sits behind the ADR-0008 switch (off by default). The pack budget is OP5's section budget (60,000 characters) until S1 and S5 give per-provider numbers. Still open before students get it: the gold set of ≥ 50 questions (item 6 below). First live run (NVIDIA, 3 papers, one question): 3/3 answered in 17–23 s, 11 of 13 claims kept.

## Context
ADR-0012 (accepted 2026-12-10, option A) answers 16 fixed questions from a deterministic paper graph. Students also ask open questions such as "¿por qué usaron Cox y no regresión logística?" or "¿qué variables ajustaron?". Rules cannot answer these; the user's LLM could.

Rule 7 today: call the model without tools, wrap page text as data in nonce delimiters, constrain the output to a schema, treat the output as untrusted until OP5V validates it, and send **one section of text per call**. Most open questions need text from more than one section; the methods say what was done, the discussion says why. The last clause is the one an LLM answer would break.

What the clause protects:
- **Prompt-injection surface.** Less untrusted text per call means fewer places for an instruction to hide.
- **Context budget.** Gemini Nano and small Ollama models have small windows. OP5 already trims a section to `contextBudgetTokens()`.
- **Traceability.** Each claim maps back to one known span of text.

It is not a privacy limit. Rule 1 already lets the whole paper reach the user's chosen LLM host, one section at a time.

Drivers:
- Rule 5: every statement about the paper needs a verbatim quote, and no fuzzy matching.
- Rule 10: no verdict on the paper; background knowledge is labelled.
- Rule 9: $0. Free tiers have tight request quotas (S5 not run yet).
- Rule 1: only the paper's own text and OpenAlex titles and IDs may be sent; the LLM host is on the allowlist.

## Options
| Option | How it works | Upside | Cost | What gets hard |
|---|---|---|---|---|
| A. No free-form questions (status quo) | Only the 16 fixed questions | No change, no new failure modes | Open questions stay unanswered; students paste the paper into a chatbot instead, with no verbatim check | The differentiation flag (discovery) stays amber |
| B. Per-section map, deterministic merge (rule 7 unchanged) | One call per section with the question and that section's text; each call returns claims that cite sentence ids; the backend merges them without a second LLM call | Rule 7 as written; each call is an OP5-shaped call | About 6 calls per question, against free-tier quotas; no call sees the methods and the discussion together, so "why" questions get partial answers | Merged claims can contradict each other, with no step to reconcile them |
| C. One bounded evidence pack per question (amends rule 7) | The backend selects sentences deterministically: graph items for the question's terms, MENTIONS hits, and the sentences around them. It numbers them (`S1…Sn`, each with section and offsets) and adds landscape items as `L1…Lm` (OpenAlex title and ID only). The pack is capped at the same budget as one section. One call; the schema output is a list of claims, each citing `S`, `L` or `background`. OP5V checks every `S` quote verbatim against its section. A claim that fails or cites nothing is dropped, or shown labelled as background | One call per question; cross-section answers; the same text budget per call as today; the same verbatim guarantee | A rule 7 amendment; a new selection step to test; a gold set of questions is needed to measure answers | Selection recall: a sentence not selected cannot be cited. The answer is only as good as the pack |

## Recommendation (draft; the owner's decision below changes the bound)
**C**, with the amendment kept as narrow as the clause's purpose.

> Rule 7 (amended): "…send one section of text per call, **or one criba evidence pack: sentences selected deterministically from one paper, each numbered and wrapped in the call's nonce delimiters, no larger than the provider's section budget, plus OpenAlex titles and IDs**."

Why C wins on the drivers:
- **Injection surface:** the text per call stays within the section budget, so no more untrusted text goes in than an OP5 call sends today. Selected sentences are paper text already shown elsewhere; no other paper's text goes in, only titles.
- **Rule 5:** unchanged. A claim stands only if OP5V finds its quote verbatim. The model cannot widen what counts as evidence.
- **Rule 9:** one call per question, against B's six. That matters most on free tiers.

B stays as the fallback if S5 shows the free tiers cannot take one pack per question, or if C fails its injection suite.

What would change this: if the evidence pack's selection misses the needed sentence in more than 30% of gold questions, C's answers are mostly "not found". Then B (more calls, full sections) is the better trade.

## Decision (owner, 2026-12-10)
Free-form questions: **yes**. The sections limit: **no**. The owner's words: "the section is part of the node in the graph-structure".

- **The evidence pack is a set of graph nodes from one paper.** It holds the fact, method, design and abbreviation nodes that match the question, the MENTIONS sentences for its terms, and the neighbouring sentences. Each node goes in as its sentence plus its attributes: section, offsets and kind. Landscape nodes go in as OpenAlex title and ID only.
- **No per-section cap.** A pack may draw from every section. Its only bound is the provider's context budget (`contextBudgetTokens()` minus the prompt and the output reserve). When a pack is over budget, the backend drops the lowest-ranked nodes, never part of a sentence.
- Everything else in rule 7 stands: no tools, page text and the student's question wrapped as data in nonce delimiters, schema output, output untrusted until OP5V checks each `S` quote verbatim against its section.
- Option B (one call per section) is rejected: it cuts the graph along section lines the owner does not want.

Rule 7 now reads (CLAUDE.md): "Send the model either one section of text (OP5 summaries) or, for a criba question, one evidence pack: graph nodes from one paper, each node's sentence with its section and offsets, within the provider's context budget (ADR-0013)."

## Consequences
Good:
- Open questions get answers in which every paper claim carries a quote checked verbatim.
- Reuses OP5's provider adapters, nonce delimiters and schema constraint, and OP5V's validator. No new dependency.

Bad:
- Rule 7 grows a second form. Every reviewer must check that a pack stays within budget and holds one paper only.
- A new LLM-facing surface (questions typed by the student). Typed text is sent inside the delimiters as data, like page text.
- Answers vary between models. There is no gold set of questions yet (Q7 also blocks a public one).

## Before any code (tests first, catalog rows `KGQ-*`)
1. Injection suite: at least 20 fixtures. Selected sentences and the typed question carry injected instructions. The output stays inside the schema, claims without valid citations are dropped, no URL fields.
2. Pack bounds: one paper only. Size never above the provider's budget, and only whole nodes are dropped when it is over. Every node's offsets slice its section exactly, and nodes from all sections may sit in one pack.
3. Provenance: an `S` claim whose quote OP5V rejects never shows as `paper`. `L` ids exist in the graph. `background` claims are labelled "conocimiento previo, no del artículo".
4. No verdict: the KG1-PROP-02 patterns hold on every non-quote string.
5. Request snapshot: no tools or function parameters. API key only in the provider's auth header.
6. Eval: a gold set of at least 50 questions over CC-BY papers (SVC7). Measure selection recall and supported-claim rate before the feature ships behind a flag.

## Revisit when
- S5 shows the free tiers allow fewer than about 20 pack calls a day: B, or fixed questions only.
- OP5V's false-accept rate on packs is above 0 on the adversarial set: stop and fix before shipping.
- Students rarely ask free-form questions in the pilot: drop C and keep ADR-0012 A.
