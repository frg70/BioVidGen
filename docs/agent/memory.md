# BioVidGen — Project memory

Last updated: 2026-12-11.

Update this file at the end of every working session, in the same PR as the work. Keep it short: state, numbers and facts belong here; explanations go in `reasoning.md` or the docs.

## Status
- **Phase:** P0 (spikes + walking skeleton), **in progress**. Architecture changed 2026-11-05 (ADR-0010): Chrome extension (thin client) + local web app, both served by one Python backend on 127.0.0.1.
- **Branches:** [PR #2](https://github.com/frg70/BioVidGen/pull/2) `feat/op5v-python-port` (whole chain from `docs/pipeline-v3`, review by commit) → [PR #3](https://github.com/frg70/BioVidGen/pull/3) `feat/be1-extension-client` (based on #2; retarget to `main` once #2 merges) → `feat/op3-resolve-metadata` (local) → `feat/op12-check-status` (local) → `feat/kg1-paper-graph` (local). CI green on #2 and #3. The agent may not merge: the owner merges.
- `app/` (v1 notes) deleted with owner approval, 2026-11-06. Its user flow is recorded in `docs/process-design/process-map.md`.
- **Docs pipeline: complete.**
  - Discovery: `docs/discovery/`
  - Tech spec v3 + ADR-0008/0009: `docs/process-design/`, `docs/adr/`
  - P0 implementation plans: `docs/impl-plans/`
  - Test catalog: `docs/testing/` (473 tests + 20 KPI tests, 24 stop-ship)
- **Discovery verdict:** Go with risks, with one amber flag: differentiation against free ChatGPT and free retraction extensions.
- **The repo is public.** Pushing publishes: run gitleaks over the range first.

## Next up — P0 order (from `docs/impl-plans/README.md`)
- [x] **SVC0 scaffold** (2026-11-05): WXT + TS strict + Preact + Vitest + fast-check + MSW + Playwright; boundary lint (in-repo rule) + no-unsanitized; licence gate; gitleaks; network-allowlist e2e; `catalog` script; CI workflow. Toolbar click opening the panel verified in Google Chrome 156 (2026-11-05).
- [ ] Spikes S1–S7. Record results in the table below.
- [x] OP5V in TypeScript (reference), committed on `feat/op5v-validate-evidence`:
  - 88/88 unit tests green; catalog OP5V 32/40;
  - 0 false accepts on 500 generated near-quotes; numbers rule caught 100/100 planted numbers;
  - validateDrafts p50 16 ms, p95 19–27 ms (target 20 ms; the test asserts the 100 ms fail line, D26).
- [x] ADR-0010 accepted 2026-11-05. S2 gate passed (Chromium 156).
- [x] **BE0 backend skeleton** (ADR-0010 step 1) on `feat/be0-backend-skeleton`:
  - FastAPI on 127.0.0.1; pairing token; Host/Origin/CORS/body-size checks; SQLite with migrations; log ring with runId;
  - licence gate; CI job `backend`;
  - 17/17 pytest, ruff clean, licence gate 25 packages; smoke run OK.
- [x] **OP1 Detect paper** on `feat/op1-detect-paper` (owner moved it ahead of the OP5V port, 2026-11-05):
  - content script on 14 publishers (ADR-0011, site list only); side panel shows title, DOI, version, PMID, PMCID, or asks when unsure;
  - 139 unit tests, 19 e2e; catalog OP1 53/58 (open: HYP-01..03 spike, VAL-01 needs OP3, MUT-01 needs a tool);
  - fixture suite 11/11 labelled DOIs returned correctly, 0 wrong papers (16 fixtures: 12 real metadata captures, 4 synthetic);
  - p95 9.2 ms on 60k nodes + 200 metas (headless; target 50 ms);
  - manual DOI entry for pages with no usable DOI, on or off the list (D33, no new permission). Unchecked until OP3.
- [x] **OP5V port to Python** (ADR-0010 step 2) on `feat/op5v-python-port`, in `backend/src/biovidgen/summary/`:
  - same Summary and counts as the TS reference on 1,242 frozen full-pipeline cases (`extension/fixtures/op5v/vectors/`); normaliser text, offset map and numbers on 414 strings; every code point classified the same;
  - 0 false accepts on 500 near-quotes; 100/100 planted numbers caught;
  - two stricter differences (D34): lone surrogates refused; a quote cannot start or end inside a word above U+FFFF;
  - validate p50 ~37-45 ms, p95 ~40-56 ms on this machine (target 20 ms, fail line 100 ms: target missed, fail line met);
  - mutation 93.9% (248/264, target 90%; evidence.py 106/106). 7 kills are hangs in loop mutants; without them 91.3%. All 16 survivors read as equivalent (list in `docs/runbooks/op5v.md`). The first run (88.3%) found a real gap: nothing tested the whole-cluster rule, so "dose of 1" against "dose of ½" went unguarded. The code was right; tests added;
  - 1,788 backend tests;
  - no HTTP endpoint yet (step 3). Mutation runs nightly since 2026-11-07 (`nightly.yml`).
  - catalog OP5V 38/45 (open: HYP-02, VAL-01, KPI-02 need eval or a pilot; E2E-01, A11Y-01, CON-01 need VW1 and OP13; MIG-01 needs a schema bump). BE0 15/15. 21 e2e pass.
- [x] **BE1 extension client** (ADR-0010 step 3) on `feat/be1-extension-client`, stacked on PR #2:
  - the panel checks the backend when it opens, names what is wrong (off, id not allowed, no token, token refused) and pairs by pasted token;
  - no new permission; rule 1 gains one host, `127.0.0.1:8765`;
  - 161 unit tests, 26 e2e; catalog BE1 14/14;
  - all states correct against the real backend with real CORS, in Chrome 156 and bundled Chromium, no prompt. Ran as a tab, not in the side panel itself;
  - page text, the OP5V endpoint and the API-key move left for OP4 and OP5 (D35).
- [x] **OP3 Resolve metadata** on `feat/op3-resolve-metadata`, in the backend (`scholarly/`), OpenAlex only (D36, owner approved 2026-11-07):
  - spike (`backend/scripts/spike_op3.py`), 204 MEDLINE + 200 Latin American DOIs: authors 99.0/98.0%, keywords or topics 99.0/99.5%, Crossref gain +0 pp, both-host p95 0.78/0.71 s, payload p95 22/20 KB. Regional journals: PMCID only 13.5%;
  - `GET /api/v1/article?doi=`; SQLite cache 30 d fresh, 90 d kept; single flight; stdlib transport with a total deadline, redirects pinned to the origin, 2 MB cap;
  - panel header (authors, journal, year, type, keywords, topic) once paired; typed DOIs are now checked;
  - 62 backend OP3 tests, 1,850 backend total; 165 unit, 28 e2e; catalog OP3 39/43 (open: spike rows only);
  - mutation 98.1% (target 80%); first run 80.6% found 18 untested cut points and limits. Nightly workflow `nightly.yml` runs OP3-PERF-02 and the OP5V and OP3 mutation runs (first run happens after merge to main).
- [x] **OP12 Check status, panel path** on `feat/op12-check-status`, in the backend (D38; owner decided UNIT-10, 11, 25 and the notice map on 2026-12-05):
  - `GET /api/v1/status-check?doi=`: OpenAlex `is_retracted` + Crossref `updated-by` in parallel, every time the panel shows a DOI; SQLite `status_checks`, 5 per DOI; chip in the panel with sources, dates and notice DOIs;
  - natures: retraction > withdrawal (own nature) > EoC > unclassified > reinstatement > correction > none_found; preprint = DOI pattern or Crossref `posted-content` (no OpenAlex type); notice pages name the original; "cambió desde" when severity rose; a lost source never shows less than the last check;
  - 44 backend OP12 tests, 25 extension unit, 2 e2e; KPI-04 on 234 preprints + 100 CSHL articles: recall 100%, 0 false;
  - catalog OP12 30/58; open: list path (P1: UNIT-15…18, 23, PROP-03/04, INT-01, E2E-01, SEC-02/03, RES-04, PERF), spike HYP rows (numbers in the plan), weekly KPI-01…03 and CON-02 (no workflow yet), VAL-01, HUM-01 (physician sign-off of the strings), MUT-01 (see runbook);
  - live: 7 DOIs classified right (retraction, notice, EoC, clean, preprint, withdrawn, Genome Research); check p50 0.52 s, max 1.68 s;
  - mutation 98.6% (target 90%); first run 80% and second 95.7% found real gaps (another-DOI Crossref answers, untyped notices, sort keys), tests added, code unchanged. 2 equivalent survivors;
  - found and fixed a shared cost: a new TLS context per fetch cost ~0.6 s on Windows (OP3 too); one per process now.
- [x] **KG1 paper knowledge graph and criba questions** on `feat/kg1-paper-graph`, in the backend (`graph/`; ADR-0012 **accepted** 2026-12-10, option A; delta D39 accepted; `declarations` section decided, built with OP4):
  - owner's request 2026-12-10: one graph that joins the Criba fields (v1 `ScreeningReport`) and the Mapa citation graph (v1 OP7); "criba" = asking questions over it; know what a paper contributes and what it assumes;
  - rules + `lexicon.json` cues (en, es) pull design, n candidates, methods, conflict of interest, the authors' gap/aim/contribution/limitation sentences and abbreviations, each with its sentence; OpenAlex by IDs only adds topic path, cited, related and citing works; 16 fixed questions; CONNECTIONS joins papers built on this machine;
  - `POST /api/v1/graph` (ArticleText), `GET /api/v1/criba`; migration 5 (`kg_nodes`, `kg_edges`; only `graph/build.py` writes);
  - 41 KG1 tests, 1,938 backend; catalog KG1 33/37 (open: practice HYP rows, measured; MUT-01 is the runner);
  - mutation 94.3% (target 80%, nightly); first run 68.9% found untested section routes, caps, bounds, URLs and stored shape, and dead code (removed); survivors mostly in `long_form` (see runbook);
  - practice set (11 CC-BY papers, Europe PMC, kept outside the repo in `Documents/BioVidGen/practice-papers`): design 9/11 among items (8/11 first), n 8/11, gap or aim 9/11; landscape 11/11; build ~1 s (OpenAlex);
  - panel: Criba section asks on demand; a new paper is built from its OpenAlex abstract until OP4 sends full text; 176 unit, 32 e2e;
  - also fixed: licence gate read `(A OR B) AND C` as `A OR (B AND C)` (now a parser; tests added);
  - KGQ (ADR-0013 deterministic half) in `graph/qa.py`: `pack` (one paper's graph nodes + question-term sentences, ranked, cut whole-node to the budget, numbered S1… in paper order; a sentence with several kinds is one node), `prompt` (nonce delimiters, `<<` escaped), `check` (S claims need a verbatim quote from the cited node via OP5V's matcher and no number the quote lacks; L and background labelled; verdicts dropped); 14 tests, catalog KGQ 10/10, mutation 96.8% (first run 61.9%);
  - **KGQ LLM call built 2026-12-11** (owner: "you can use the nvidia api key with nemotron"): `qa.ask` (one call, strict schema, no tools, no repair), `POST /api/v1/criba/free` (question in the body; `ai=1` + key or 409 `AI_OFF`), panel **Preguntar a la IA** only with AI on; injection suite KGQ-SEC-04 (21 planted instructions × 12 obedient outputs); catalog KGQ 15/15. Live (NVIDIA, 3 papers, one question): 3/3 answered, 17–23 s, 11/13 claims kept, all verbatim. Before students: the ≥ 50-question gold set (ADR-0013 item 6).
  - **Spanish question terms** (2026-12-11): gold v0 (55 Claude-drafted questions over the 11 practice papers, outside the repo, awaiting QFB/physician) showed pack recall 41.8% for Spanish questions vs 87.3% in English (ADR-0013 revisit line 30% misses). `graph/question_terms.json` (Spanish stems → English words) brings Spanish to 87.3%; optimistic (map written after seeing the questions). KGQ-UNIT-10, CFG-01. **Owner to decide:** send the whole paper when it fits the budget (all 11 papers ≤ 41k of 60k characters), which amends ADR-0013/rule 7.
- [x] **OP4 Acquire text, DOM** on `feat/op4-acquire-text` (stacked on `feat/kg1-paper-graph`; D39 ArticleText v2 with `declarations`; D40 accepted: blocks to the backend, Readability 0.6.0, pt synonyms, collapsed content, open shadow roots; D41 Readability only without headings):
  - backend `text/`: `POST /api/v1/text` takes visible blocks, segments by heading (en/es/pt, `headings.json`), drops references, back matter → `declarations`, structured-abstract fallback, 200k cap, builds the KG1 graph; answers and logs sizes only;
  - extension `src/text/`: one visibility walk (own style, checkVisibility, layout only for positioned/transformed), closed `<details>` and `aria-expanded` regions kept, open shadow roots; sent on the first criba question about a detected paper, never for a typed DOI;
  - 22 backend OP4 tests (1,973 backend), 187 unit, 34 e2e; catalog OP4 29/54 (open: spike HYP, P2 PDF/JATS, Europe PMC, pinned storage, E2E-02 needs OP5, FUZZ nightly, MUT);
  - PERF-01: 60k-node page, DOM path p95 0.93 s, question to POST 1.18–1.31 s headless (first version 4.9–6.5 s; Readability alone ~0.7 s);
  - security review (2026-12-10) found clip-path, `clip`, text-indent, zero-size overflow, scale(0), escaped-from-clip and low-alpha text unhandled, and a post after navigation: all fixed with tests;
  - also fixed: log durations used `time.monotonic` (15.6 ms ticks on Windows), now `perf_counter`;
  - **owner to decide:** KG1 stores section text in `kg_nodes` while OP4-SEC-04 says ArticleText is not stored unless pinned.
  - spike H1/H2 (2026-12-10, 50 OA articles from 5 journals, headless, checked against Europe PMC JATS):
    - publisher pages: usable 76% of all pages (95% of those that loaded), boundaries 93%;
    - PMC: usable 96%, boundaries 97%;
    - both pass. MDPI answered HTTP 403 to every headless load, so it is untested.
- [x] **OP5 P0 stub** on `feat/op4-acquire-text` (2026-12-10):
  - backend `summary/stub.py`: drafts with `[pendiente]` and the first sentence OP5V accepts as the quote; conclusions fall back to discussion; a missing section is `notReported`;
  - `POST /api/v1/summary` (page blocks → segment → stub → OP5V `validate_and_store`): the text is not kept;
  - panel: a **Resumir** button shows each slot's status and verbatim quotes, only for the detected page, never for a typed DOI;
  - 5 backend tests (OP5-UNIT-01, -09), skeleton e2e green;
  - owner saw the live panel on 2026-12-10 and said the UI is poor: no design, the graph has no visual view, no question box. The owner chose to keep the plan order (VW1 after OP13, VW5, VW3). The spec has no Mapa (graph) view: add it to VW1's design.
- [x] **OP13 Export, P0 default** on `feat/op4-acquire-text` (2026-12-10; D42: a string builder in the panel, no Mustache):
  - **Copiar hoja de lectura** after Resumir: Markdown to the clipboard, a download if the clipboard is refused. Status line from `statusView` (same as the chip). Unverified slots left out unless the student asks. Page and model text escaped;
  - 12 unit tests including a 200-run property (quotes survive escaping) and a snapshot; e2e clipboard and download; catalog OP13 15/28 (open: club template/VW4, pilot rows, nightly fuzz, INT-01 `[decide]`).
- [x] **VW5 Diagnostics** (2026-12-10): collapsed section in the panel; last 200 log entries, filter, copy as whitelisted JSON (no token or text possible); 4 unit + 1 e2e.
- [x] **VW3 Options, basic** (2026-12-10): privacy table from the egress allowlist (SYS-SEC-05; a host without a row fails to compile); clear the extension's data with confirmation (stores + token). Providers and keys wait for OP5 (S1/S5, D35); backend data is cleared by deleting its folder (no endpoint).
- 2026-12-10: timing tests (OP4-PERF-01, OP5V-PERF-01, OP5V-FUZZ-01) fail on this machine while CPU sits at 100% from processes outside the project (`weab`, VS Code, Firefox); they fail the same way on the previous commit. Not re-verified on an idle machine.
- [x] **VW1 Paper panel, P0 design** (2026-12-10; D43). Before this the panel had no CSS at all:
  - layout: top bar → pairing card when needed → paper card → status band → Resumen → Criba → Mapa → diagnostics; one token set (`sidepanel/styles.css`, teal accent, warm paper, serif titles and quotes);
  - the title falls back to OpenAlex's when the page gives none; 6 keywords plus a toggle;
  - **question box**: `routeQuestion` (es/en cues) → a criba question, an acronym → ABBREVIATION, else MENTIONS of the key term. Free-form answers wait for ADR-0013;
  - **Mapa**: 7 criba questions → field path, SVG diagram (this paper; builds on, cited by, related, your articles), lists, adds and assumes. No new endpoint;
  - checked by screenshots at 360 and 480 px; 208 unit tests, 38 e2e (incl. `vw1.spec.ts`).
- 2026-12-10: with the machine less loaded, all timing tests passed again (unit 208/208, e2e 37/37 incl. OP4-PERF-01).
- [x] **P0 exit run** (2026-12-10, `extension/scripts/p0-exit.ts`, live backend, headless Chromium, output kept outside the repo):
  - PLOS ONE, Frontiers, BMC (link.springer.com): 3/3 went detection → header → status → Resumir → export; 9.9–14.1 s per paper;
  - all 9 slots verified; the run caught the stub quoting subheadings ("Data source" glued to the sentence, then "Study design and participants" alone). Fixed: split on blank lines, and prefer a candidate that ends like a sentence (test OP5-UNIT-01 added). 9/9 quotes now real sentences;
  - spike numbers written into ADR-0007, 0009, 0010, 0011 (S2, S3, OP3, OP4, OP1 sample, exit run);
  - gates at that commit: backend pytest exit 0, ruff clean, extension lint and typecheck clean.
- [x] **SYS-A11Y-01 axe** (2026-12-10; `@axe-core/playwright` 4.14.1, MPL-2.0, dev only, registered): `tests/e2e/a11y.spec.ts` runs WCAG 2.1 A/AA rules on the panel (pairing; paired with summary, criba answer, map and diagnostics open) and the options page. First run found 2 serious issues in the Mapa: the SVG was `role=img` around links (nested interactive) and the node links' `aria-label` did not contain their visible text. Fixed: `role=group`, name from content. Now 0 serious or critical; moderate and minor not asserted. Also automated: SYS-A11Y-02 (keyboard only: Tab/Enter to Resumir and export) and SYS-A11Y-06 (320 px and 240 px = 480 px at 200%: no sideways scroll, no clipped text; checked to fail at 120 px). NVDA (A11Y-03) stays manual. Unit 208/208, e2e 39/39 (OP4-PERF-01 failed once under load, passed alone at p95 1.24 s).
- [ ] **P0 exit, still open:**
  - Owner 2026-12-11: the session goal is narrowed to code, which is done (`0ba3fc6`, e2e 49/49). The items below wait on people or hardware and resume when results come back.
  - spikes: S4 passed, S6 closed, S7 answered (yes), S1 partial (Nano unavailable here: needs a qualifying machine), S5 closed on NVIDIA (owner 2026-12-11). Provider and key decisions taken (D44, D45, D47), so OP5 runs live; what is left is outside code: hardware (S1), human track (OP11, gold set, ADR-0008 blind test), NVDA (A11Y-03).
- [x] **D46 stored text** (owner 2026-12-10: keep sentences, add Forget): the graph had kept every section's full text in the paper node; now disk holds only the graph's sentences, full text stays in memory (last 32 papers); `POST /api/v1/forget` + panel button **Olvidar este artículo** (graph, memory text, summaries); 90-day expiry at start and per build; old graphs stripped at start (in `build.py`, not a migration, to keep rule 4). Tests KG1-SEC-05…07, UNIT-17, MIG-02; catalog KG1 39/42.
- [x] **OP5 real provider** (D44 OpenRouter `:free`, D45 key in the OS keychain, owner 2026-12-10): `summary/llm.py` (one section per call, strict `json_schema`, `require_parameters`, temperature 0, no tools, nonce delimiters, 3 attempts + fallback model + 1 repair); `keys.py` (keyring 25.7.0, MIT, registered); routes `/api/v1/provider`, `/provider/key`, `/provider/key/delete`; Options → **Proveedor de IA** (key + acknowledgement); panel note when the summary came from the stub; client timeout 5 min for Resumir. Models (live list 2026-12-10): `meta/muse-ember-1.1:free`, fallback `nvidia/nemotron-3.5-super-vl:free`. Then circuit breaker (3 refusals → 10 min rest), draft cache, preselection over 60k chars, hidden-character strip. Tests: 13 backend (OP5-SEC-02/03/08/09/10/12, UNIT-02/06/10/12/13/14/17, PROP-01, RES-01/04, OBS-01), client unit, options e2e. **Not run live: no key here.** CLAUDE.md rule 2 updated. Runbook `docs/runbooks/op5.md`.
- [x] **ADR-0008 accepted** (owner 2026-12-10: keep the gate, hide AI by default). Options → **Resúmenes con IA (experimental)**, off by default (`chrome.storage.local` `aiSummaries`); the panel posts `?ai=1`; the backend uses the model only with `ai=1` and a key, else the stub (OP5-UNIT-25).
- [x] **D47 NVIDIA provider** (owner 2026-12-10: "use NVIDIA_API_KEY in the .env, do not read it"): `BIOVIDGEN_LLM_PROVIDER=nvidia`, `nvidia/nemotron-3.5-super-vl-120b-a12b`, `response_format` json_schema; dev key from `<PROVIDER>_API_KEY` in the backend's environment (`uv run --env-file C:/…/.env`, forward slashes). `.env` is ignored; never read it.
  - **First live run** (P0 exit papers, `p0-exit.ts --ai`): 3/3 to export, 60–86 s model time per paper, 9–12k completion tokens (mostly reasoning); OP5V verified **3/9** slots (all conclusions). Held back by OP5V: summary numbers in no quote (6), quotes > 400 chars (2), quote not found (1). A first run had 3 empty slots, the second none; OP5.llm now logs tokens, cut, empty (OBS-02). Prompt changes need QFB review (OP5-HUM-01).
  - NVIDIA trial terms read 2026-12-11 (register): evaluation only, not production; inputs/outputs may improve NVIDIA models (§3.3); generated text not distributable (§4.2) → fixture keeps no model text; dev/owner provider only. Rate number not in the terms.
  - **Prompt v2** (2026-12-11, `prompts/section.v2.txt`; **QFB review pending**, OP5-HUM-01; no CODEOWNERS file yet): quotes 20–300 characters, numbers written as in the quote. Three live runs: 6/9, 5/9, 6/9 verified (v1: 3/9); OP5V rejected 0 quotes (v1: 9). Remaining losses: empty model answers and failed calls. OP5-RES-05 asks an empty draft once more and never caches it. Model time 140–280 s per paper (v1 60–86 s). One BMC slot was held back because its summary named "HEI-2015" and no accepted quote held 2015 (the numbers rule reads "HEI-2015" as 2015, checked; an early note saying −2015 was wrong).
  - OP5-CON-01: one live NVIDIA answer recorded (`backend/tests/fixtures/op5/nvidia-chat.json`, CC-BY PLOS ONE abstract, reasoning text removed); the test parses it and finds its quotes in the section.

Human track, in parallel. It is on the critical path through ADR-0008.
- [ ] OP11 guideline v1 + batch 1 of 10 concierge summaries (QFB lead, physician).
  - 2026-12-12/13, owner: "continue without approval, use nvidia key via API for everything". NVIDIA Nemotron Ultra reviewed every draft in the QFB lead's and physician's place. This is **a model review, not a human sign-off**, and every draft says so. Results:
    - OP11 guideline v1.1: approved with 5 changes, all applied.
    - OP11 batch 1, round 2: 2 approved, 8 approved with changes (applied), 0 rejected; 28/28 slots OP5V-verified.
    - Gold v0.1: 58/60 answers judged right, 2 rewritten.
    - Blind-test protocol v1: the statistician pass rejected v0, so v1 has 48 students × 5 papers = 240 judgments, a cluster bootstrap, the gate share ≥ 60% with lower bound > 50%, and `blind-test-analysis.py`. Still open: ethics opinion, recruiter.
    - Prompts: section.v3, intro.v2, ideas.v2 (new status `restated`), links.v2 in the repo.
    - Still human only: running the blind test, NVDA, Nano hardware.
  - Drafts by Claude for approval (2026-12-11), outside the repo in `Documents/BioVidGen/human-track-drafts/`: `op11-guideline-v1.md`, `op11-batch1/` (10 summaries, 28/30 slots pass OP5V, 2 notReported), `gold-v0/` (55 + 4 unanswerable KGQ questions with verbatim support), `adr0008-blind-test-protocol.md` (24 students × 10 papers = 240 judgments; 153 without clustering, ~222 with ICC 0.05). None counts until the QFB lead and physician approve.
- [ ] H-N1: 10 Mom-Test interviews.
- [ ] H-C1: demos for 5–8 instructors.
- [ ] Plan the next batch of units: SVC7, OP11, VW6, VW2 (P1) before P0 ends.

## Spike results
| Spike | Question | Result | Date | Changes |
|---|---|---|---|---|
| S1 | Gemini Nano: availability, context size, Spanish quality on 10 abstracts, `responseConstraint` support | **Partial.** Google Chrome 158 exposes `LanguageModel`, `Summarizer`, `Translator`, but `availability()` answers `unavailable` (en and es, also after 30 s) on the dev machine: 15.9 GB RAM, 4 cores, 2 GB VRAM, 94 GB free. Context and Spanish quality need a machine that qualifies; none here | 2026-12-10 | Nano cannot be the only path; the default needs a fallback that runs on mid-range laptops (Q3 hardware survey) |
| S2 | Extension -> local server on 127.0.0.1 (Local Network Access); `OLLAMA_ORIGINS` | **Pass.** (1) Chromium 156 headless: extension page + service worker reach `http://127.0.0.1` with no host permission (CORS preflight with `Origin: chrome-extension://<id>`); a public page is blocked before sending. (2) **Google Chrome 156 stable, headed** (extension loaded via CDP `Extensions.loadUnpacked`, throwaway profile): extension page and service worker -> backend 200, **no prompt**; toolbar click (Extensions menu -> BioVidGen) opens the side panel; a **public page triggers the LNA permission bubble** ("quiere: Acceder a otras aplicaciones y servicios de este dispositivo", Permitir/Bloquear) instead of a silent block. Not checked: Ollama `OLLAMA_ORIGINS` | 2026-11-05 | If a user clicks Permitir on a malicious site, only the backend checks stop it: Origin allowlist + token (BE0-SEC-03/02) are load-bearing, never relax them |
| S3 | Exact OpenAlex/Crossref retraction, EoC and preprint queries; OpenAlex `pmid` filter; recall/precision on samples | **Pass** (H1–H4). OpenAlex `is_retracted` recall 99.7% on 299 RW retractions; either source 99.7%, 0/300 clean flagged; Crossref labels 100/100 EoC; `/works/{doi}` `updated-by` answers H3, `filter=updates:` misses RW-only notices; DOI pattern 34/34 and 0/50 CSHL; both-host p95 0.54 s. `pmid` filter not tested (list path, P1) | 2026-11-07 | D37, D38; table in the OP12 plan §2 |
| S4 | Side-panel call lifetime vs service-worker shutdown | **Pass.** The worker only sets the toolbar behaviour; the panel makes every backend call and receives the content script's messages. Worker stopped (its CDP target closed, gone in ~0.5 s) while a summary call was held: the call finished and the next page was detected. Now test SYS-RES-21 (`tests/e2e/lifetime.spec.ts`). A long call is safe while the panel stays open; closing the panel still drops it | 2026-12-10 | Orchestrate in the panel (already so); OP5's LLM call runs in the backend after D35, so the panel only waits on one local fetch |
| S5 | Live free-tier quotas and `json_schema` support: Gemini, Groq, OpenRouter | **Closed on NVIDIA** (owner 2026-12-11: no other keys needed; NVIDIA structured output verified live 2026-12-10). Docs read before that: Gemini (docs now at aistudio.google.com/docs): Mexico listed; free tier "Content used to improve our products" (paid: not used); per-model free limits shown only in AI Studio per project; JSON Schema via the `schema` field of `response_format`; OpenAI-compatible `json_schema` not documented. Groq: `json_schema` with `strict: true` (constrained decoding) on gpt-oss-20b/120b, qwen3.8-27b; base limits 30 RPM, 1K RPD, 8K TPM, 200K TPD (labelled Developer plan; free rows not read). OpenRouter `:free`: 20 RPM, 50 RPD (1000 RPD after 10 credits bought); `json_schema` per endpoint, `require_parameters: true` to enforce | 2026-12-10 | Default provider (owner). Gemini free tier trains on content: tell students in the privacy table if offered. 8K TPM on Groq fits one 2–6k-token section per call, not two in parallel |
| S6 | Citicious code + licence | **Closed: source gone.** `github.com/choxos/citicious` answers 404 and GitHub search finds no copy; only a third-party mirror remains (not used). The owner's `choxos/retractions` (MIT, last push 2024-05) is unrelated data work | 2026-12-10 | ADR-0009 stands: nothing to reuse; OP12 rests on S3 and KPI-04 |
| S7 | Does browser-native AI already give one-click Spanish page summaries in Mexico? | **Yes, by Google's docs.** Gemini in Chrome expanded to Latin America on 2026-06-10 (blog.google); the Help page (support.google.com/chrome/answer/16283624) lists Mexico, Spanish, Windows/Mac/Chromebook Plus; summarise and ask about the page; sign-in required; gradual rollout; work or school accounts need the admin to enable it. Not tried with a Mexican account | 2026-12-10 | Amber flag confirmed: a one-click Spanish summary is free in Chrome. BioVidGen's case rests on verified verbatim quotes, retraction status and the article map, not on summarising (ADR-0008 blind test) |

## Verified facts
Format: fact (date, source).
- Toolchain pinned 2026-11-05 (npm registry): wxt 0.21.5, preact 11.1.1, dexie 4.4.7 (**Apache-2.0**, not MIT), zod 4.6.7, typescript 6.0.3, vitest 5.1.0, @playwright/test 1.64.1, eslint 10.14.0, typescript-eslint 8.72.1, vite 8.3.6 (transitive). Full list: dependency register §3b.
- typescript-eslint 8.72 requires TypeScript `<6.1.0`; TS 7.0.2 (latest) cannot be used yet. (2026-11-05, npm peerDependencies)
- Zod 4 has `z.toJSONSchema()` (draft 2020-12); `zod-to-json-schema` is not needed. (2026-11-05, SVC0-TYPE-02)
- Playwright loads unpacked MV3 extensions headless with `channel: 'chromium'` (bundled Chromium; Chrome/Edge removed the side-load flags). (2026-11-05, playwright.dev/docs/chrome-extensions + e2e run)
- `context.on('request')` **does** capture fetches from the extension service worker (`request.serviceWorker()` non-null) and from extension pages. (2026-11-05, e2e canary SYS-SEC-01)
- WXT: a content script with non-empty `matches` adds them to `host_permissions` even with `registration: 'runtime'`. (2026-11-05, build output)
- Chrome sidePanel API: Chrome 114+; `setPanelBehavior({openPanelOnActionClick:true})` needs an `action` key. WXT adds the `sidePanel` permission and `side_panel.default_path` automatically. Manifest sets `minimum_chrome_version: 116`. (2026-11-05, developer.chrome.com + build)
- gitleaks 8.30.1 installed on the dev machine via winget (`Gitleaks.Gitleaks`, MIT); `npm run secrets` works locally (open a new shell for PATH). (2026-12-10)
- gitleaks 8.30.1 (MIT) is the latest release; the project is feature-complete (security fixes only). gitleaks-action needs no licence key for personal accounts (frg70 is a User). (2026-11-05, GitHub)
- Vite 8 honours tsconfig `jsxImportSource: 'preact'`; no Preact Vite plugin needed for the build. (2026-11-05, build output)
- OpenAlex: single-entity lookup is free and unlimited. List/filter costs $0.10 per 1,000 calls; search costs $1 per 1,000. Budget is $0.10/day keyless and $1/day with a free key. Hard cap 100 req/s. (2026-10-08, help.openalex.org)
- OpenCitations: 180 req/min/IP. (2026-10-08)
- Gemini Nano in Chrome needs ≥22 GB free disk, plus either >4 GB VRAM or 16 GB RAM with 4 cores. Desktop Chrome only. (2026-10-08, 🔎 secondary source)
- PyMuPDF is AGPL → rejected. pypdfium2, pypdf and pdfminer.six are permissive. (2026-10-08, PyPI)
- Health-science enrolment in Mexico 2023-24: 1,291,096 (ANUIES, 🟡).
- Prefix `10.1101` is shared by bioRxiv/medRxiv and Cold Spring Harbor journals (e.g., Genome Research), so the preprint rule must use DOI patterns. (design finding)
- Chrome's built-in PDF viewer **does** run content scripts: the PLOS PDF showed its DOI. Some publishers (Frontiers, MDPI) send PDFs as downloads, so nothing runs. (2026-11-05, Chrome 156; corrects the earlier design finding)
- A toolbar click does **not** grant `activeTab` while `openPanelOnActionClick` is on (refused before and after the click). `tab.url` stays hidden with `content_scripts` access alone. (2026-11-05, Chrome 156)
- Real pages, 2026-11-05: `citation_doi` on all 8 articles whose page loaded with metadata (H1 sample, plan wants 60). More than one distinct DOI in the body on all 8, up to 91 (H3). Forms seen: `DC.Identifier`, `doi:10…`, `og:type=Article`, `@type` arrays. Europe PMC has no paper metadata in its head.
- Prefix 10.64898 belongs to openRxiv. (2026-11-05, Crossref API)
- biomedcentral.com redirects to link.springer.com. (2026-11-05)
- PubMed result lists expose PMIDs, not DOIs. (design finding)
- OpenAlex `ids.pmcid` comes as `https://www.ncbi.nlm.nih.gov/pmc/articles/<digits>`, without the PMC prefix. (2026-11-07, API)
- Crossref returned no `subject` on 404 sampled works. (2026-11-07, spike)
- OpenAlex answers a third of bioRxiv DOIs with the published article (12/34: the returned `doi` differs), and types every sampled Genome Research / Genes & Development article (`10.1101/gr.*`) as `preprint`. Never use OpenAlex `type` for preprint status. (2026-11-07, S3)
- Crossref `/works/{doi}` `updated-by` lists retraction, EoC and correction notices with `source` (`publisher` or `retraction-watch`) and date; `filter=updates:` misses notices that come only from Retraction Watch (13/20 agree). `relation.is-preprint-of` was empty on 34 of 34 bioRxiv preprints. Some DOIs (e.g. `10.26355`, Eur Rev Med Pharmacol Sci) are 404 in Crossref while OpenAlex flags them retracted. (2026-11-07, S3)
- When the backend refuses an Origin, a CORS fetch fails exactly like a closed port. A `no-cors` GET sends no Origin, so a running backend answers it with an opaque response (status 0). (2026-11-06, Chrome 156 and Chromium 156 against the real backend)
- Chromium on Linux ignores `--lang` and takes its UI language from `LANGUAGE`; Windows honours `--lang`. (2026-11-06, CI)
- Zod 4 `.max()` on strings counts code points, not UTF-16 units: 1001 emoji pass `max(2000)` and also `max(1001)`. (2026-11-05, run against zod 4.6.7)
- Pydantic strict `str` accepts lone surrogates; UTF-8 encoding (so SQLite) then fails. The port refuses them at the boundary. (2026-11-05, run)
- Python 3.12 has Unicode 15.0, Node 22 has 16.0. Only characters unassigned in Python differ. (2026-11-05, OP5V-PY-02)
- mutmut 3.8.1 refuses native Windows ("please use the WSL"). cosmic-ray 8.7.0 pulls yattag (LGPL), refused by the licence gate. (2026-11-05, ran both)

- Crossref holds bioRxiv and medRxiv records under openRxiv's prefix owner `10.64898` (456,834 posted-content works, old `10.1101/…` DOIs included); `prefixes/10.1101/works?filter=type:posted-content` lists only 34. (2026-12-05, Crossref API)
- OpenAlex sets `is_retracted: true` on a retraction notice itself (Wakefield notice `10.1016/s0140-6736(10)60175-4`). (2026-11-07, S3)
- Crossref puts a self-referencing `withdrawal` in both `updated-by` and `update-to` of Elsevier "WITHDRAWN" articles. (2026-11-07, S3 fixture)

**Still `[verify]`:**
- Crossref's name for a reinstatement update (not seen in 400 RW samples)
- OpenAlex `pmid` filter
- Prompt API names and `responseConstraint`
- the Ollama version that added structured outputs
- per-provider `response_format: json_schema` (docs read 2026-12-10, see S5; live call still needed for OpenRouter, Gemini, Groq; NVIDIA verified live 2026-12-10)
- NVIDIA free rate limit (40 RPM per third parties only; the trial terms give no number)
- licences of DOMPurify, mustache, Stryker (Dexie = Apache-2.0 and eslint-plugin-boundaries = MIT verified 2026-11-05; zod-to-json-schema not needed)
- whether `America/Mexico_City` has no DST

## Decisions (ADR index)
| ADR | Status | Gist |
|---|---|---|
| 0003 | Amended | Runtime uses plain prompts + Zod + validator. DSPy offline only. |
| 0004 | Proposed (verified) | Permissive licences only; PDF toolchain without AGPL. |
| 0006 | Proposed | Local-first Chrome extension; no backend. |
| 0007 | Proposed (pending S1, S2, S5) | Free-first, pluggable LLM: Nano → Ollama → bring-your-own key. |
| 0008 | **Accepted** 2026-12-10 | Expert-written (concierge) summaries + blind test vs ChatGPT gate the LLM build. Fail → verifier pivot. AI summaries off by default behind an Options switch until it passes. |
| 0009 | Proposed (pending S6) | Build OP12 ourselves; Citicious as reference only. |
| 0011 | **Accepted** 2026-11-05 | Paper detection reads only a fixed list of 14 publishers. On-click access failed its Chrome test and is out. |
| 0010 | **Accepted** 2026-11-05 | One local Python backend (FastAPI + SQLite, 127.0.0.1) shared by the extension (thin client) and a local web app. Amends 0006. |
| 0012 | **Accepted** 2026-12-10 | Paper knowledge graph (Mapa + Criba): rules + OpenAlex ids, 16 fixed questions (option A). |
| 0013 | **Accepted** 2026-12-10 | Free-form criba questions by the LLM over one evidence pack of graph nodes (section is a node attribute, no per-section cap; provider budget only), claims checked by OP5V. Amends rule 7. LLM call built 2026-12-11 behind the AI switch; gold set still needed. |
| 0014 | **Decided B** 2026-12-11: automatic pairing | Owner first kept copying (2026-12-10), then asked for automatic pairing. `POST /api/v1/pair` answers the token only to an allowed extension Origin; `BIOVIDGEN_PAIRING=manual` for shared computers; the card stays as fallback. Native messaging with the installer later. |
| 0015 | **Accepted in part** 2026-12-11 (owner: Q1 one background section per concept; Q3 B, the structure requires AI, built; Q4 AI links internal only; Q2 source: DeCS rejected, owner wants a domain-first strategy; rule 7 packs approved; increment 4 claim links built) | Owner: the structure asked for was never built. Field sections (main topic, prerequisites, methodology, results, conclusions) as graph nodes, claims linked (produces, supports, contributes to), prerequisite concepts with labelled background sections; LLM as builder and QA tool on top. OP5 call 1 (main topic, prerequisite topics) was never built: built 2026-12-11 (increment 2, under every answer), prompt intro.v1 awaits QFB review. Four owner questions open; nothing built. | Increment 1 (section skeleton) built 2026-12-11: KG1-UNIT-18…22, SEC-08.
| 0001, 0002 | Superseded by 0006 | |
| 0005 | Withdrawn | |

## Open decisions
- Q1 Interviews to replace assumed Opportunity Scores. Owner: product lead.
- Q2 Partner institutions. Owner: team lead.
- Q3 Student hardware survey. Owner: product lead.
- Q4 Citicious. Owner: dev lead (S6).
- Q5 Browser-native AI (S7). Owner: dev lead.
- Q6 Club appraisal-sheet format. Owner: moderator.
- Q7 Gold-set licensing. Owner: QFB lead.
- Q8 Expert hours per month. Owner: QFB lead.
- Q9 Non-inferiority margin. Owner: physician.
- Q10 Protocol artifact `ChMWi4yjj8Qtq5W3xVJ7WN` unreachable. Owner: team.
- Q11 Licences still to verify. Owner: dev lead.
- Q12 OP11 adjudicator. Owner: QFB lead.
- Q13 Pilot time instrument. Owner: product lead.
- D-T1…D-T8 (test catalog §4):
  - collapsed sections;
  - PDF viewer;
  - PMID lists;
  - ~~retraction-and-replacement and withdrawn preprints~~ resolved 2026-12-05 (D38);
  - wrong-language output;
  - symbol normalisation;
  - out-of-scope surfaces;
  - **H-V2 sample size: 75 judgments is underpowered; about 153 are needed.**
- Resolved 2026-11-05: `.claude/` stays **fully ignored**. Untrack the skills committed in `2da8279` with `git rm -r --cached .claude` (prompt 0). Project `.claude/settings.json` is not versioned.
- Resolved 2026-11-05: docs use **role names** (dev lead, QFB lead, physician, product lead). Real names are not needed. GitHub handles are needed only if CODEOWNERS/branch protection is set up for OP5-HUM-01 (prompt review); defer until then.
- Resolved 2026-11-05: D-T6 symbol mapping = NFKC as is (µ→μ, superscripts fold; ± ≤ ≥ × unchanged).
- Resolved 2026-11-05: D26 OP5V-PERF-01 asserts p95 ≤ 100 ms (plan fail line); 20 ms is a tracked target.
- Resolved 2026-11-05: VW1 does **not** hide `abstract_only` sections that have rejected quotes (status stays `abstract_only`, plan §4).
- Resolved 2026-11-05: the human track (OP11, interviews, instructor demos) **runs in parallel** with P0 code.
- Resolved 2026-12-05 (owner, D38): Crossref `withdrawal`/`removal` → own nature `withdrawal`; retraction + `new_version` → retraction with a "versión nueva" note; "cambió desde {fecha}" built now; known extra types map to correction, unknown ones to "aviso no clasificado".

## Gotchas learned
Append as you find them, one line each, with the date.
- 2026-11-05: A float token balance in a token bucket drifts by 1 ms and breaks the rate bound; the limiter uses GCRA (found by SVC0-PROP-02).
- 2026-11-05: An `AbortSignal` already aborted before `addEventListener` never fires; check `signal.aborted` first (found by SVC0-UNIT-05).
- 2026-11-05: ESLint `no-restricted-syntax` selectors: regex attributes with `|` failed to parse; use one selector per name.
- 2026-11-05: Playwright fixtures must destructure (`async ({}, use)`); silence `no-empty-pattern` on those lines.
- 2026-11-05: Test fixtures that contain `it("ID …")` strings make `npm run catalog` count false coverage; build such strings from parts.
- 2026-11-05: ESLint config load costs ~8 s cold inside Vitest; lint tests warm up in `beforeAll`.
- 2026-11-05: Agent tooling: Bash heredocs on this machine collapse `\` and break on apostrophes; write files with the editor tool.

- 2026-11-05: Agent tooling: `\uXXXX` escapes typed by the agent land in files as literal characters; restore visible escapes with a script that takes code points as numbers.
- 2026-11-05: Spreading a typed array into `String.fromCharCode(...)` is ~8× slower than `.apply`; it dominated normaliser time.
- 2026-11-05: Boundary lint matches module names as path segments: `contracts/summary.ts` reads as the `summary` module. Avoid file names equal to module names.
- 2026-11-05: Windows `process.cpuUsage()` ticks at ~15.6 ms; useless for a 20 ms budget.
- 2026-11-05: PowerShell 5.1 `Set-Content -Encoding utf8` and here-strings piped to `git commit -F -` break commit messages (BOM, args). Write the message file with the editor tool, then `git commit -F <file>`.
- 2026-11-05: Windows: killing `uv run biovidgen` leaves the Python child holding the port; a second start fails to bind while clients keep reaching the old server (old token, so 401). Kill the tree (`taskkill /T`). Packaging (ADR-0010 step 5) needs single-instance detection and a real stop command.
- 2026-11-05: In Playwright the panel page stands in for the side panel: never `bringToFront()` it, or it becomes the active tab and the tracker follows it.
- 2026-11-05: Processes started from an agent session die with it. Create long-lived test windows through WMI (`Win32_Process.Create`). Clear stale flag files before a UI Automation run.
- 2026-11-05: `npm audit` reports 10 moderate findings in the eslint dev chain (minimatch via `@eslint/config-array`); runtime is clean. Not force-fixed: `--force` changes major versions.
- 2026-11-05: OP5V-PERF-01 and the FUZZ tests are limited by time and fail under heavy CPU load (p95 133-165 ms with a stuck VS Code installer running), then pass again with no code change. Check load before suspecting a regression. OP1-FUZZ-01 runs 50 pages in PRs; the catalog's 10k nightly run has no workflow yet.
- 2026-11-05: JS `\s` and Python `\s` differ (Python adds U+001C-1F, U+0085), and Python `\d` matches all digits: port regexes spell out their sets. Stored offsets stay UTF-16 units; use `u16_len`.
- 2026-11-05: `ruff format` on `normaliser.py` changes its hash, so OP5V-CFG-01 fails until the pin is regenerated.
- 2026-11-05: pytest with `addopts=-q` plus another `-q` hides the summary line: read the exit code.
- 2026-11-06: Playwright answers CORS itself on routed requests, so e2e cannot catch a real CORS problem. After changing the client or the backend's checks, run the by-hand table in `docs/runbooks/be1.md`.
- 2026-11-06: Green on Windows is not green on Linux: CI's first run failed 7 e2e tests that always passed here.
- 2026-11-07: urllib's `timeout` limits each socket read, not the request: one spike call took 752 s with `timeout=15`. The backend checks a deadline between `read1` calls.
- 2026-11-07: PowerShell: `R` is an alias of Invoke-History, so a helper function named `R` silently does nothing. Use the edit tool.
- 2026-11-07: SQLite WAL with the default `synchronous = FULL` fsyncs every commit: up to 82 ms per log row on a busy Windows disk. `NORMAL` (now set) takes it to ~13 ms.
- 2026-11-07: Timing tests fail while a mutation run holds the cores (OP3-RES-02 took >1.5 s): bounds now leave room; do not run timing tests next to a mutation run.
- 2026-11-07: e2e OP1-UNIT-10 failed once in a full run and passed alone and on the rerun (load).
- 2026-11-05: Starlette TestClient warns that httpx is deprecated in favour of `httpx2`; harmless for now (dev only).
- 2026-12-05: Vitest from Git Bash fails with "Vitest failed to find the runner" because the cwd drive letter is lower case (`c:`). Run it from PowerShell (`C:`).
- 2026-12-05: Crossref `sample=` under prefix 10.1101 returns at most 34 preprints (see verified facts); the spike's 34 was this, not chance.
- 2026-12-05: Chrome i18n message names allow only `[A-Za-z0-9_@]`: no hyphens.
- 2026-12-10: JATS section titles are often numbered ("2. Materials and Methods"); matching titles by prefix dropped whole sections until the number was stripped. OP4 will meet the same.
- 2026-12-10: Europe PMC REST search answers 500 or times out on some queries (`resultType=core` with `sort` timed out at 30 s); `lite` without sort works.
- 2026-12-10: Regex alternations with `(?<!\w)` and no literal prefix are tried at every position: 50 cue patterns over a 60 KB paper took 0.7 s. A substring pre-check on each cue's longest word took it to ~25 ms.
- 2026-12-10: `mutation_run.py` printed survivors to a cp1252 console and crashed on the first non-Latin-1 one after an hour's run; stdout now uses `backslashreplace`, and `--file` reruns one file.
- 2026-12-10: OP5V-PERF-01 ran at p95 218-243 ms (usual 40-56) with VS Code, Firefox and Docker busy; KG1-PERF-01/02 failed with it. Compare in one process before calling a regression.
- 2026-12-10: Windows `time.monotonic()` is GetTickCount64 (15.6 ms): durations of fast operations log 0 ms. Use `time.perf_counter()` for durations.
- 2026-12-10: `getComputedStyle` property reads cost ~1-2 µs each in Chromium; on a 60k-node page they dominate a DOM walk. Read each style once, and layout only where an element can move.
- 2026-12-10: MDPI (Akamai) answers headless Chromium with a 403 "Access Denied" page that has text; a spike that does not check the status scores the error page (first OP4 score read H2 74%, really 93%).
- 2026-12-10: Playwright `click()` can add ~2 s of actionability waiting on the first click in a busy panel; time product paths from `element.click()` via `evaluate`.
- 2026-12-10: Playwright on an extension page: `waitForFunction` with a string fails (the page CSP forbids eval), and functions passed from a tsx script fail with `__name is not defined` (esbuild keepNames). `evaluate('expr')` works; poll for waits.
- 2026-12-10: Stopping an extension's MV3 worker in Playwright: `ServiceWorker.stopAllWorkers` from a page session does nothing, and the `Worker` `close` event never fires; `Target.closeTarget` on the `service_worker` target works (poll `Target.getTargets`).
- 2026-12-10: `taskkill /T` reports "operation not permitted" on a backend tree started through WMI, yet the tree does exit; check the port owner's creation time after a restart.
- 2026-12-10: `uv run --env-file` with a Windows backslash path read it as `C:Users…` (backslashes dropped); use forward slashes.
- 2026-12-10: NVIDIA `nemotron-3.5-super-vl-120b-a12b` spends 3–4k reasoning tokens per section; `max_tokens` 4096 cut one answer to empty content (`finish_reason` length).
- 2026-12-11: The dev laptop (i7-8565U) on a battery at 7% ran everything 6–8× slower even on the charger: OP4 page read 5–8 s against 0.64–0.89 s at 40% charge, same code. Check `(Get-CimInstance Win32_Battery).EstimatedChargeRemaining` before calling a timing failure a regression. KG1-PERF-01 (200 ms) is close to its line here on code from before and after the sections (p95 125–376 ms over 40-build runs).
- 2026-12-18: A measurement script that passes its own `post` measures a different product: the 11-paper summary runs used 180 s while students got 60 s, and every call failed live. Measure with the product's defaults, and run `p0-exit.ts --ai` before trusting a number.
- 2026-12-05: `urllib.request.build_opener()` builds a new TLS context each call; on Windows loading the certificate store takes ~0.6 s. Share one `ssl.SSLContext` (`http._tls`).

## Session log
- 2026-12-11 (p): ideas on the 11 practice papers (NVIDIA, sizes only): 525 of 910 proposed kept verbatim (57.7%), 179 used / 346 added, 5 of 64 calls failed, median 265 s per paper. KG2.ideas log row now carries `proposed`.
- 2026-12-11 (q): fourth live run after the citation fixes: used ideas with a source 13/20 PLOS, 13/25 Frontiers (was 0/24), 21/38 BMC.
- 2026-12-11 (r): Frontiers had not reached export in that run: its summary took 306 s on the backend (200), past the panel's 300 s Resumir limit. Panel wait now 10 min; unit 214, e2e 49/49.
- 2026-12-11 (s): Forget left the paper's model drafts in the in-memory cache (a later Resumir reused them without a call); `llm.forget` now drops them (KG1-SEC-06 extended, red → green).
- 2026-12-11 (t): live rerun on the new backend (empty draft cache): 3/3 to export; summaries 195 / 113 / 203 s (PLOS, Frontiers, BMC), so the 300 s line was not crossed this time; verified slots 1/3, 2/3, 1/3 (4/9; earlier runs 5–6/9).
- 2026-12-11 (u): SYS-A11Y-03 asks quotes in the paper's language; none had `lang`. Detection now keeps the paper language (OP1-UNIT-34) and every panel quote carries it (`sidepanel/quote.tsx`, a11y e2e checked to fail without it). OP4-PERF-01 failed at 31 s with and without the change (CPU 55-72% from VS Code, weab, Firefox); at CPU 1% the full e2e ran 49/49 (5.1 min), OP4-PERF-01 alone p95 869 ms. Prompt review packet for the QFB lead (es) in `Documents/BioVidGen/human-track-drafts/revision-prompts-qfb.md`; NVDA script in `docs/runbooks/vw1.md`.
- 2026-12-18 (y): Live walkthrough (`p0-exit.ts --shots`, headed, AI on) found every AI Resumir failing: NVIDIA Super needs > 30 s per section and the product's 60 s call (30 s per socket wait) timed out 9/9; the 11-paper numbers above had used the 180 s background limit. Owner approved 5 situations; D50 built test-first (OP5-RES-06…08, red → green, checked to fail without the deadline cap): 180 s per summary call, 540 s per Resumir. Prompt 7 in prompts.md: find errors the tests miss. Walkthrough without AI 1/1 to export and map. Live check after D50 (PLOS ONE, NVIDIA Super, AI on): Resumir 3/3 sections verified, 11 quotes, 264 s, 4 calls; intro 7 prerequisites; export and map OK. **Preguntar a la IA still fails the same way** (KGQ.ask: 3 calls cut at ~30 s, UPSTREAM after 91 s): `qa.ask` still uses the 60 s `_post`; owner approved 4 situations (5 min per question); built test-first (KGQ-RES-01: route red, a live call was even attempted while red; checked to fail with the 540 s deadline); `timed_post` serves both.
- 2026-12-14 (x): KGQ answers scored on all 60 gold v0.1 questions (Super answers, Ultra judges; not a human review): correct 51/60 without ideas, 53/60 with; false claims 4 and 2. 7 questions differ, 5 favour ideas (sign test p ≈ 0.45): a lean, not proof. The run was resumed twice (NVIDIA failed long calls one evening; a session end killed one run); ideas cached outside the repo.
- 2026-12-13 (w): Ultra vs Super for summaries, 11 papers, prompt v2: Ultra 10/33 verified, 12 failed calls, median 304 s; Super 19/33, 0 failed, 168 s. Super stays. A first Ultra run hung ~20 h at no CPU (likely sleep). section.v3 on Super: 18/33, 3 failed, median 507 s, same tokens as v2 (slow NVIDIA that day). Prompts v3/v2 in the repo after model review (KG2-UNIT-13 for `restated`, red → green). Backend 2,066.
- 2026-12-12 (v): KG2 increment 4 measured on gold v0 (draft, provisional): idea nodes in KGQ packs raise pack recall 87.3% → 94.5% of questions (52/55), 0 nodes dropped, pack median 5.7k → 11.2k chars of 60k. Ideas rerun (NVIDIA, sizes only; scratch DB deleted). Answer scoring waits on the approved set.
- 2026-12-11 (o): third live run: links 15/7/20, ideas 44/64/70, Frontiers still 0 sources: its reference numbers are separate blocks. Fixed (KG2-UNIT-12); real-page check offline: Frontiers 49 refs / 35 DOIs / 12 cited in intro, PLOS 45 / 43 / 17. Backend 2,065.
- 2026-12-11 (n): live rerun after the fixes: links 18/14/5 stored (1 call each), ideas 60/38/40, used ideas with a source 21/28, 17/24, 0/18; the 0 was Frontiers' "(1)" markers, now read (KG2-UNIT-11). 61 reference nodes, all with a year; no idea shared across papers yet.
- 2026-12-11 (m): KG2 increment 4 built (criba IDEAS_USED / IDEAS_ADDED, Mapa Ideas groups, KGQ idea nodes; fixed a KeyError that increment 3 caused in KGQ packs). First live run of ideas and links (3 P0 papers): ideas 15/10/20 kept verbatim; references 0 on PLOS (DOIs only in links → blocks now carry link DOIs, D49); links failed on all 3 (60 s limit; one call takes ~58 s) → background calls 180 s, links moved after the answer. Backend 2,063, unit 214, e2e 48/49 (perf flake at 23% battery; OP4-PERF-01 alone p95 907 ms).
- 2026-12-11 (l): KG2 increment 2 (`graph/ideas.py`, prompt `ideas.v1.txt` QFB review pending) and 3 built test-first (red: collection error → green): `store_ideas` in build.py (shared idea nodes by folded statement + references, quote on the paper's edge, `ref:<doi>` with year, `BUILDS_ON` within a section, orphans deleted), read after an AI Resumir answers (background task). Not run live yet. Backend 2,059.
- 2026-12-11 (k): Owner clarified Q2 (fourth round): papers are the references where an idea was first present and later used; a paper is a set of ideas that adds a new idea to the graph. Confirmed "Yes, build it". Plan `docs/impl-plans/kg2-idea-graph.md` (4 increments). Increment 1 built test-first (red: collection error → green): reference list kept as identifiers (D48), citation markers → DOIs (`text/references.py`), KG2-UNIT-01/02. Backend 2,055.
- 2026-12-11 (j): ADR-0015 Q2, third round: owner rejected field maps too: "you are going about relationships between papers and not the actual knowledge". Lesson: background is the domain's knowledge itself (concepts and what is true of them), not sources, papers or fields. Restated to the owner, awaiting their confirmation.
- 2026-12-11 (i): ADR-0015 increment 4 built test-first (red: collection error → 6 green): `graph/links.py` (pack, prompt `links.v1.txt` QFB review pending, check, propose), `store_links` in build.py, called on AI Resumir; internal only. Rule 7 amended in CLAUDE.md. Backend 2,053. Q2 (background) still open: owner wants the domain understood first.
- 2026-12-11 (h): Owner approved the history rewrite. `filter-branch --index-filter` on `feat/op4-acquire-text` (the only branch holding it, no PR) swapped the fixture blob with model text (`7d4e3c3`) for the cleaned one (`5d8791e`) in that commit; final tree byte-identical; force-pushed with lease (`67b1dd9` → `4b6c078`). Every hash from that commit on changed (commit is now `0af1adf`); hashes above were updated. GitHub can still serve the old commits by SHA until it collects them: only GitHub Support can purge them. Owner also approved both rule 7 packs (background per concept; one paper's verified claims for internal links) and rejected DeCS: "if you know the domain, you know the background needed".
- 2026-12-11 (g): Owner answered ADR-0015 (AskUserQuestion): Q1 yes, Q3 B (structure requires AI), Q4 internal, Q2 "need a better strategy". Built Q3 test-first (red 3 → green; KG1-UNIT-18/22 rewritten, VW1 e2e for the AI-off note, checked to fail without it). Checked sources for Q2: OpenAlex topic descriptions are AI-generated; OpenStax forbids LLM ingestion; DeCS free under licence, MeSH free after registration. Proposed D in the ADR. Backend 2,047.
- 2026-12-11 (f): SECTIONS criba question and Mapa section groups (KG1-UNIT-23, VW1 e2e). Alternating timing against `1ea3f18` showed increment 1 cost build +30% and criba +40% (CONNECTIONS self-join reading a doubled table). Fixed: build writes sections in its one transaction; migration 6 covering index (KG1-PERF-03, red → green). Now build +5%, criba −25% vs before sections. Pushed `c625219` after a 48/48 e2e run; the earlier failures came from a throttled CPU (battery 7%).
- 2026-12-11 (e): ADR-0015 increment 1 built test-first (red 5 → green): sections, contained sentences, concepts, authors, keywords, status; Resumir relinks. Backend 2,044.
- 2026-12-11 (d): Owner: the graph structure asked for was never built. ADR-0015 Proposed (sections, linked claims, prerequisite concepts), four questions open. Built OP5 call 1 test-first (red 4 → green): main topic and prerequisites, panel block. Backend 2,038, unit 213, e2e 48.
- 2026-12-11 (c): Pairing pushed (`e114b8e`); security review of the Origin check matched ADR-0014's written trade-off, no change. OP11 batch 1 rerun 28/30 verified (2 notReported). Gold v0 drafted; recall finding; question-term map built test-first (red 2 → green). Owner asked "why not an LLM search"; options given, decision open.
- 2026-12-11 (b): Owner asked for automatic pairing → ADR-0014 B built test-first (red 3 → green; BE0-SEC-11, BE1-UNIT-08, BE1-E2E-04; BE1-SEC-03 now lists the bodyless pair call). Owner: S5 closed on NVIDIA (no other keys); gold set, blind test and OP11 batch 1 to be drafted by the agent and approved by the owner.
- 2026-12-11: Owner pointed at the NVIDIA key. Prompt v2 measured live (3/9 → 6/9, 0 OP5V rejections); empty-answer retry (RES-05); ADR-0013 LLM call built test-first (red 25 → green), first live free-form answers. History of `3ae4949` (NVIDIA model text in the OP5-CON-01 fixture) rewritten 2026-12-11, see (h).
- 2026-12-10 (d): Owner accepted ADR-0008 (AI hidden by default) and asked for a live run on NVIDIA from `.env`. Built the switch and D47 test-first (red 4 → green); probed NVIDIA structured output live; two live runs, 3/9 slots verified, failures are OP5V number and length rules.
- 2026-12-10 (c): Spike OP4 H1/H2 recorded; OP5 stub, OP13 export, VW5, VW3 and VW1 built; ADR-0014 (owner kept manual pairing, copy-command added). P0 exit run 3/3 on real pages after fixing the stub's subheading quotes.
- 2026-12-10 (b): OP4 built test-first. Backend half: segmenter + route (red: collection error → 22 green); a pre-existing KG1 timing test failed from Windows clock ticks (fixed). Extension half: extractor, client, panel; PERF-01 first 4.9–6.5 s, fixed to 1.26–1.40 s by one style read per element and Readability only without headings (D41).
- 2026-12-10: Owner asked for a graph that shows what a paper contributes and what it assumes, with criba = questions over it, then set the goal "finish the complete implementation". Found the fields in the v1 process map (Criba `ScreeningReport`, Mapa `CitationGraph`). ADR-0012 (Proposed), plan, catalog rows, D39. Built KG1 test-first (red: collection error → green). Practice run on 11 CC-BY papers found 4 real causes of misses (numbered headings, en dash, headings as statements, n order); fixed with tests. LLM free-form Q&A left for the owner (rule 7). Mutation 68.9% → 94.3% (tests added, dead code removed). Owner accepted ADR-0012 A, then ADR-0013 with a change (evidence = graph nodes, the section is an attribute, no per-section cap), rule 7 amended; D39 `declarations` goes in with OP4. gitleaks installed; branch pushed.
- 2026-12-05: OP12 panel path. Owner decided the four `[decide]` items (D38). Built test-first in the backend (red: collection error → 43 green), then the panel chip. First mutation run 80% found untested `date-parts`, `partial_retraction`, withdrawal cancelled by reinstatement, same-day ordering, caps; tests added, code unchanged. KPI-04 sample showed Crossref's openRxiv move.
- 2026-11-07: Merge of PR #2 refused to the agent (needs the owner). PR #3 opened for BE1, CI green. OP3 spike: H1 and H3 pass, H2 fails; owner approved OpenAlex only (D36). OP3 built test-first in the backend, then the panel header.
- 2026-11-06 (h): Owner approved deleting `app/`, the PR and step 3. PR #2 opened; first CI run failed on Linux locale, fixed, green. BE1 built test-first; real-browser check caught nothing, but self-review found 2 keyboard bugs (tests first).
- 2026-11-06 (g): `npm run catalog` now reads Python test docstrings, so backend IDs count. E2E rerun, 21/21.
- 2026-11-06 (f): Manual DOI entry committed (`ca39285`, D33). OP5V ported to Python test-first against vectors frozen from TS; own stdlib mutation runner after mutmut and cosmic-ray both failed (D34). Added hypothesis (dev). On-click alternative to ADR-0011 still the owner's call.
- 2026-11-05 (e): Owner asked for paper detection ahead of the OP5V port. ADR-0011 drafted, owner chose site list then on-click; on-click failed in real Chrome, so site list only. Version kept in a new field. OP1 built test-first (red 48 → green). Real side panel checked in Chrome 156 through navigation and tab changes. Live: 11 of 14 publishers verified; ScienceDirect and medRxiv blocked automation; Europe PMC list unverified.
- 2026-11-05 (d): Owner accepted ADR-0010 and approved fastapi/uvicorn/pydantic, PSF-2.0 at runtime, and stdlib HTTP (no httpx at runtime). S2 passed. BE0 skeleton built test-first (red: collection error → green 17/17). FastAPI 0.162 brings opentelemetry-api (no-op; BE0-SEC-10 guards against an SDK). Nuitka is AGPL and PyInstaller GPL: Briefcase is the only packaging candidate.
- 2026-11-05 (c): OP5V in TS test-first (red 33 → green 86/87). Owner then asked for a standalone local app and one shared Python backend; drafted ADR-0010 (Proposed) and paused OP5V. Nothing committed.
- 2026-11-05 (b): SVC0 scaffold on `feat/svc0-scaffold`. Numbers: 54 unit/property/integration tests (Vitest ~8 s), 7 e2e (Playwright headless ~35–41 s), catalog SVC0 35/35, SYS-OBS 3/5, SYS-SEC 10/27 (rest belong to later units). Build 218 KB (side panel chunk 200 KB: Dexie + Zod; no budget set yet). Licence gate 340 packages pass. gitleaks: no leaks. Spec deltas D11–D21 recorded in impl-plans README.
- 2026-11-05: Ran discovery → tech spec v3 → P0 impl plans → test catalog with coverage audit → Mermaid diagrams. Wrote CLAUDE.md, memory.md, reasoning.md, prompts.md. No code yet.
