# OP5 Summarise section: runbook

## What it does
`POST /api/v1/summary` turns the page's visible blocks into an ArticleText, then makes drafts for three slots (methodology ← methods; results ← results; conclusions ← conclusions or discussion) and hands them to OP5V, which keeps only verbatim quotes and stores the Summary.
- **With an OpenRouter key** (D44, D45): `summary/llm.py`, one section per call, in order.
  - Request: `response_format: json_schema` (strict), `provider.require_parameters: true`, temperature 0, no tools; the section inside `<<SECTION-nonce>>…<<END-nonce>>` with `<<` in the text turned into `‹‹`.
  - Up to 3 attempts per model (429, 5xx, timeouts; Retry-After honoured up to 10 s), then the fallback model once. Output that breaks the schema gets one repair call.
  - A slot that still fails is shown as "No disponible".
  - **Call 1** (`llm.intro`, prompt `prompts/intro.v2.txt`; v1 added 2026-12-11, v2 2026-12-12 after a model review by NVIDIA Nemotron Ultra in place of the QFB lead and physician (owner's call, not a human review; OP5-HUM-01): prerequisites inferred from the terms the text uses, with named categories such as design, mechanisms, effect measures and tests): one more call on the abstract only (else the introduction; rule 7) for `mainTopic` and `prerequisiteTopics`. Strict schema, no repair; at most 10 topics, each ≤ 100 characters; a topic or main topic that rates the paper is dropped (`llm.VERDICT`, shared with KGQ). Cached like the slots. Its own log row `OP5.intro` (calls, topics, main; never the text). The panel shows them above the slots, prerequisites under "Conocimiento previo (no proviene del artículo)". Until this call existed, nothing produced these two ADR-0006 fields.
- **Only when the student asks** (ADR-0008, accepted 2026-12-10): Options → **Resúmenes con IA (experimental)**, off by default, kept in `chrome.storage.local` (`aiSummaries`). The panel then posts `?ai=1`. Without it the backend answers with the stub even when a key is saved, and no section leaves for an LLM host (OP5-UNIT-25).
- **Without a key or with the switch off**: the P0 stub (`summary/stub.py`): "[pendiente]" and the first sentence OP5V accepts. The panel says no key is set and links to Options.

## Key
- Options → **Proveedor de IA**: paste the key, tick the acknowledgement, **Guardar clave**. The backend keeps it in the OS keychain (service `BioVidGen`, user `openrouter`); on Windows: Credential Manager → Windows Credentials.
- `GET /api/v1/provider` says whether a key is set, never the key. **Quitar clave** deletes it.
- A key a free account can use: https://openrouter.ai/keys. OpenRouter's privacy settings must allow free endpoints, or every call is refused.

## Limits and costs
- `:free` models: 20 requests a minute, 50 a day per account (1000 after buying 10 credits). One summary = 3 calls, plus retries.
- Free endpoints may keep or train on the text; the student acknowledges this before saving a key.
- Models: `MODELS` in `summary/llm.py` (live list, 2026-12-10). Recheck with `GET https://openrouter.ai/api/v1/models` (no key): `:free` ids whose `supported_parameters` include `structured_outputs`.

## Provider (D47)
- `BIOVIDGEN_LLM_PROVIDER`: `openrouter` (default) or `nvidia` (`integrate.api.nvidia.com`, `nvidia/nemotron-3.5-super-vl-120b-a12b`, no fallback model). An unknown name stops the backend at start (OP5-CFG-02).
- Dev run with a key from a file, never read into the repo or a log: `uv run --env-file C:/path/to/.env biovidgen` where the file holds `NVIDIA_API_KEY=…` (or `OPENROUTER_API_KEY=…`). Use forward slashes: uv read a Windows path with backslashes as `C:Users…`. The keychain still wins when both are set (OP5-SEC-13).
- Live check: `cd extension && npx tsx scripts/p0-exit.ts <dir outside the repo> --ai`.
- NVIDIA trial terms (read 2026-12-11): evaluation only, not production; NVIDIA may use inputs and outputs to improve its models; generated text may not be distributed. Use it for owner test runs on open-access papers only, and never commit or share what it writes.
- NVIDIA model is a reasoning model: 3–4k reasoning tokens per section; do not set `max_tokens` near 4096 or the answer is cut before any JSON (probe 2026-12-10: `finish_reason` "length", empty content).

## Diagnose
- Log rows `OP5.llm` (sizes: calls, sections_ok, sections_failed, tokens, cut, empty) or `OP5.stub`, then `OP5V`. No text, quote or key is logged.
- All slots "No disponible" with calls = 18: every call refused (quota, privacy setting, retired model). Check the key at openrouter.ai and the model list.
- Slow: each call has a 60 s deadline; the panel waits up to 10 minutes (5 until 2026-12-11, when a 306 s Frontiers summary finished after the panel had given up).

## Live runs
- 2026-12-10, NVIDIA, three P0 exit papers, switch on: 3/3 to export; 60–86 s of model time each; OP5V verified 3/9 slots (all conclusions). Held back: summary numbers no quote carries (6 slots), quotes over 400 characters (2), one quote not in the text. The first run that evening had 3 empty slots; the second none. Raising the share is a prompt change (OP5-HUM-01, QFB review) measured on the gold set, not a looser OP5V (rule 5).

- 2026-12-11, NVIDIA, prompt `section.v2.txt` (quotes 20–300 characters, numbers written as in the quote; QFB review pending, OP5-HUM-01): three runs, verified 6/9, 5/9, 6/9. OP5V rejected no quote in any of them (v1: 9 rejections). Slots now fail because the model answers empty (1–2 per paper) or a call fails; OP5-RES-05 asks an empty draft once more. Run 3 also had one summary number (2015, from the "HEI-2015" index name) held back because none of the slot's accepted quotes contained it. The numbers rule reads "HEI-2015" as 2015 (checked 2026-12-11), so this is the model choosing quotes, not OP5V.
- 2026-12-12/13, NVIDIA, 11 practice papers (33 slots; model output kept only outside the repo, sizes printed). Prompt v2 on Nemotron Super: 19/33 verified, 0 failed calls, median 168 s per paper, 223k completion tokens. Prompt v2 on Nemotron Ultra (`nvidia/nemotron-3-ultra-550b-a55b`): 10/33, 12 failed calls (most past the 60 s call limit), median 304 s: Ultra stays a review model, not the product model. A first Ultra run hung for ~20 h with no CPU use (likely the laptop sleeping; `fetch_once` bounds each read at half the deadline, so not filed as a bug).
- `section.v3.txt` (2026-12-12, after the model review that stood in for the QFB lead and physician, owner's call, not a human review): 3–5 sentences for methodology and results, n and the main effect with CI and p when reported. Super: 18/33 verified, 3 failed calls, median 507 s, 236k tokens. Same verified share as v2 within run-to-run noise and about the same tokens; the slower median came from slower NVIDIA answers that day (Ultra was slow the same day).
- **Correction 2026-12-18:** the 11-paper runs above (Super v2 19/33, Ultra 10/33, Super v3 18/33) called with the 180 s background limit, not the product's 60 s. In the product every Super call timed out (a live walkthrough failed 9 of 9 calls; a probe on one paper: 3 calls cut at 30–35 s, product 1/3 sections vs 2/3 at 180 s). Fixed by D50: 180 s per summary call, 540 s per Resumir (OP5-RES-06…08). Measure with the product's own `post` from now on. Live after the fix (2026-12-17, one PLOS ONE paper): 3/3 verified, 11 quotes, 264 s, 4 calls.
- Model time grew with v2: 140–280 s per paper (v1: 60–86 s).

## Not done
- Live run against OpenRouter: needs an OpenRouter key (none in the repo, rule 9); then record its answer next to the NVIDIA one for OP5-CON-01. The gold-set evaluation (VAL-*, ADR-0008) needs the human track.

## Built-in protections (per backend process; a restart clears them)
- Draft cache: the same paper, slot, section text and pipeline make no second call (OP5-UNIT-14), up to 256 drafts.
- Circuit breaker: 3 refusals in a row (quota, network, 5xx after retries) and no call is made for 10 minutes (OP5-UNIT-13); those slots show "No disponible".
- Long sections: over 60,000 characters, paragraphs in order up to 70%, then paragraphs with numbers, % or p-values; coverage "partial" (OP5-UNIT-10, PROP-01).
- Tag, zero-width and bidi control characters are removed from the section before the prompt (OP5-SEC-03). A quote that spans one of them fails OP5V, which is the safe side.
