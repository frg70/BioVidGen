# 0008 — Concierge-first: test differentiation with expert-written summaries before building the LLM summariser

Status: **Accepted** 2026-12-10 (owner) · Proposed 2026-11-05 · Type 1-lite (decides what gets built in the most expensive phase)

## Context
Discovery ([discovery-process-map.md](../discovery/discovery-process-map.md), Gate 1) returned **Go with risks** with one amber flag: differentiation. Free general LLMs (ChatGPT, Gemini) already give Spanish summaries, and free extensions (Citicious, Retraction Alert, Zotero + Retraction Watch) already flag retractions. BioVidGen's remaining edge is the combination plus quotes verified to exist in the paper. Hypothesis H-V2 (students prefer the verified summary over a free ChatGPT summary) is untested. The summariser (OP4 full + OP5 + eval) is the most expensive part of the plan, at 9–14 developer-weeks plus 105–135 expert-hours (ASSUMPTION).

## Decision
1. In P1, experts produce 10 evidence summaries by hand (OP11 in concierge mode), using the same schema as the runtime Summary. These are also the first gold-set batch.
2. Run a blind comparison with students: the concierge summary vs a free ChatGPT/Gemini summary of the same paper, plus a planted-error detection task.
3. Gate:
   - **Pass** (≥60% preference and more planted errors detected) → P2/P3 summariser as planned.
   - **Fail** → P3′ "verifier": the student pastes any summary and the extension checks each claim against the paper and shows status flags. Entities, OP4, OP5V and the views stay; OP5 shrinks to claim splitting.
   - **Inconclusive** (n too small, mixed) → run one more batch of 5 papers before deciding.
4. P0 (skeleton) and P1 flags work go ahead regardless. They do not depend on H-V2.
5. **Amended 2026-12-13** (owner: "continue without approval"; the protocol was reviewed by NVIDIA Nemotron Ultra acting as statistician and physician, not by a person). The blind-test protocol v1 is kept outside the repo, in `Documents/BioVidGen/human-track-drafts/adr0008-blind-test-protocol.md`. It sharpens the gate:
   - **Pass** needs both:
     - a preference share of at least 60%;
     - a one-sided 95% lower bound above 50%, from a cluster bootstrap by student.
   - **Size:** 240 judgments (48 students × 5 papers). At that size, 60% gives a lower bound of about 54%. A simulation passes the gate 53% of the time at a true 60%, 80% at 63% and 93% at 65%.
   - **Arm B** is free ChatGPT only.
   - **Inconclusive** means a new batch with new students.
   - **Open:** the ethics committee opinion and who recruits the students.

```mermaid
flowchart LR
  subgraph A["Gate pass: Summariser"]
    direction LR
    tA["ArticleText"] -->|"section text"| gA["OP5 LLM writes Spanish summary"]
    gA -->|"summary + quotes"| vA["OP5V checks quotes"]
    tA -->|"section text"| vA
  end
  subgraph B["Gate fail: Verifier"]
    direction LR
    uB(["student pastes ChatGPT summary"]) -->|"text"| gB["OP5 splits into claims"]
    gB -->|"claims"| vB["OP5V finds quote per claim"]
    tB["ArticleText"] -->|"section text"| vB
  end
  classDef accent stroke:#d9480f,stroke-width:3px
  class uB accent
```
*Figure — What the gate decides: only the source of the Spanish text changes (highlighted). ArticleText, the OP5V quote check and the views are identical in both options, so P0–P2 work is not wasted either way.*

## Alternatives rejected
- **Build the summariser first, test with the real tool**: the test happens at the end of the most expensive phase, so a failure means 2–3 months of misdirected work.
- **Skip the test and rely on protocol evidence**: that evidence shows the pain (reading time, English level). It does not show that this solution beats the free incumbent.

## Consequences
+ Converts the riskiest hypothesis into a 2–3 week human experiment whose output is reused as gold data.
+ The pivot path is defined before sunk cost accumulates.
− Expert time is front-loaded in P1. If it is unavailable, the critical path slips.
− A concierge summary is better than the future LLM output. A pass is necessary but not sufficient, and H-S1 (the LLM reaches ≥80% agreement) is still tested in P3.

## Revisit when
The blind test cannot recruit ≥15 students. Browser-native AI adds verified quotes (that erodes the edge, so re-run the comparison). The team gets paid model access (changes cost assumptions, not this gate).

## Acceptance (2026-12-10)
The owner accepted the gate as written, with one addition: **AI summaries are hidden by default** until the blind test passes. The summariser built for OP5 (D44, D47) stays in the product behind an Options switch, "Resúmenes con IA (experimental)", off by default and kept in `chrome.storage.local`. With the switch off the panel shows the P0 stub (verified quotes, no model text) and nothing is sent to an LLM host. The backend uses the model only when the request asks (`ai=1`) and a key is set (OP5-UNIT-25).

First live run with a real model (NVIDIA API catalog, `nvidia/nemotron-3.5-super-vl-120b-a12b`, 2026-12-10, the three P0 exit papers, AI switch on):
- 3/3 papers went from detection to export; 60–86 s of model time per paper (3 calls, 9–12k completion tokens, most of them reasoning).
- OP5V verified 3 of 9 slots (all three conclusions). The 6 others were held back by OP5V's rules, not by transport: numbers in the summary that no quote carries (methodology 3/3, results 3/3), two quotes over 400 characters and one quote not in the text. A first run the same evening also had three empty slots; the second had none (counts now logged, OP5-OBS-02).
- Every quote shown was verbatim; no slot was shown as verified with an unsupported number.

This is a transport and safety check, not a quality result: it says nothing about H-V2. Prompt changes that might raise the verified share need QFB review (OP5-HUM-01) and the gold set (SVC7).

