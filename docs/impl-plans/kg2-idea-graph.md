# KG2: the idea graph (ADR-0015, owner-confirmed 2026-12-11)

The owner: "The papers are references where the concept was first present and later used, so when you are scanning to paper you are basically scanning through a set of ideas, which add a new idea to the whole graph." Confirmed as the structure on 2026-12-11 ("Yes, build it").

## Model

- **Idea**: one statement of knowledge, shared across papers. It keeps the verbatim sentence it was read from (OP5V checks it).
- **Paper `USES` idea**: the paper relies on an idea present before. **Paper `ADDS` idea**: what the paper contributes.
- **Idea `PRESENT_IN` reference** (a work, by DOI), with that work's year. The earliest is where the idea was first present.
- **Added idea `BUILDS_ON` used idea.**
- **Background** of a paper = the ideas it uses, then what those build on, each with its references. **Contribution** = the ideas it adds.

## Increments (each ships on its own and can be reverted)

| # | What ships | How it is verified | Rollback |
|---|---|---|---|
| 1 (built 2026-12-11) | OP4 keeps the reference list as identifiers (`ArticleText.references`: number, DOI, first author, year); `text/references.cited(sentence, refs)` resolves "[4]", "[3, 5]", "[4–6]", "(Smith et al., 2020)", "Smith et al. (2020)" to DOIs. No AI | KG2-UNIT-01, -02 | Drop the field (optional, default empty) |
| 2 (built 2026-12-11, `graph/ideas.py`, KG2-UNIT-03, KG2-SEC-02; prompt `ideas.v2.txt` since 2026-12-12: v1 model-reviewed by NVIDIA Nemotron Ultra in place of the QFB lead (owner's call, not a human review), v2 adds `restated`, dropped, KG2-UNIT-13) | Ideas per section: one AI call per section (rule 7 as it stands), each idea with its verbatim sentence (OP5V), marked `used` or `added`; a used idea's references come from its sentence's markers (increment 1), not from the model | Tests first with a fake provider; practice set: share of ideas with a verbatim quote, share of used ideas with a resolved reference. Measured 2026-12-11: 525 of 910 proposed (57.7%) kept on 11 practice papers, 5 of 64 calls failed; used ideas with a source 21/28 and 17/24 on two P0 exit pages (runbook kg1) | Behind the AI switch; stop calling |
| 3 (built 2026-12-11, `GraphBuilder.store_ideas`, KG2-UNIT-04…06; called after an AI Resumir answers, in the background; `BUILDS_ON` = every used idea of the added idea's section, AI pairs later) | Store the idea graph (only `graph/build.py` writes): idea nodes, `USES`, `ADDS`, `PRESENT_IN` (with year from OpenAlex, by ID), `BUILDS_ON`. One idea across papers: same reference and same folded statement first; AI matching later, measured | Tests first; two papers citing one reference meet at one idea | Delete idea edges; KG1 untouched |
| 4 (built 2026-12-11 except the gold-set measure: criba IDEAS_USED / IDEAS_ADDED, Mapa "Ideas" groups with a no-AI note, KGQ nodes marked used_idea / added_idea; KG2-UNIT-07, -08, VW1 e2e) | Background and contribution read from the graph; Mapa view; KGQ walks ideas | Gold set (after QFB/physician approval) against today's 87.3% recall. **Provisional, gold v0 draft (2026-12-12):** pack recall 48/55 → 52/55 questions (87.3% → 94.5%), supports 51/58 → 55/58; 0 nodes dropped; pack median 5.7k → 11.2k characters (max 17.7k, budget 60k). Ideas rerun for it: 547 kept, 3 of 63 calls failed. Still missed: G15, G31 (results), G48 (discussion). Answers (2026-12-14, all 60 questions of gold v0.1; Super answers, Ultra judges against the model-checked key; a model review, not a human one): correct 51/60 (85.0%) without ideas and 53/60 (88.3%) with; wrong 4 and 1; answers with a false claim 4 and 2. The arms differ on 7 questions, ideas better on 5 and worse on 2 (sign test p ≈ 0.45): a lean toward ideas, not proof. Ideas for the run: 11 papers, 14 calls failed (2 papers came out thin, 9 and 8 ideas) | Panel falls back to sections |

## Limits known now

- Superscript citation markers are lost in page text (OP4 reads text, not `<sup>`). Pages that cite only by superscript give no references until OP4 keeps the marker.
- `PRESENT_IN` the earliest cited work is "first present" as far as this student's papers know, not the history of science.
- Ideas are statements, not verdicts (rule 10). AI-split ideas need QFB review of the prompt (OP5-HUM-01).
