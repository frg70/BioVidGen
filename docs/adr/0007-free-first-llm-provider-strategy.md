# 0007 — Free-first, pluggable LLM provider strategy

Status: Amended 2026-12-10 by D44 (owner: default provider OpenRouter `:free`; S2 passed 2026-11-05, S1 partial, S5 from docs) · Date: 2026-10-08 · Type 1-lite (affects prompt/output contract, not data)

## Context
Verified 2026-10-08 (see `docs/process-design/dependency-register.md`): Chrome's on-device Gemini Nano is $0 but needs ≥22 GB disk and >4 GB VRAM or 16 GB RAM + 4 cores; Ollama runtime is MIT but each model has its own licence; free API tiers (Gemini Flash/Flash-Lite, Groq, OpenRouter `:free`) have limits that vary by source (≈100–1,500 requests/day) and change without notice; free Gemini inputs may be used to improve Google products. Laya (Apache-2.0, 2026-09-18) is a decision/classification model with 512–1024 token context, zero-shot below majority baseline, so it is not a summarizer.

## Decision
- Define a `Summarizer` port. Adapters: (1) Chrome built-in AI, (2) Ollama at localhost, (3) OpenAI-compatible endpoint with a user-supplied key. Selection order: Nano if available → Ollama if reachable → ask for a free key. No key is ever shipped in the repo.
- Map-reduce per section (≈4 short calls per paper) to fit small contexts; JSON schema output; verbatim-quote validator; Spanish output.
- Never send user-provided unpublished text to a free-tier provider; disclose provider data terms in the options page.
- Runtime prompts are plain text files; DSPy (MIT) is used offline in `eval/` only (ADR-0003 option C).
- Laya is **not** adopted in v1; reconsider only for narrow classification once labelled data exists.

## Alternatives rejected
- Single hard-wired vendor: breaks when free tiers change.
- Paid API as default: violates the $0 goal.
- Runtime LiteLLM/DSPy in the extension: Python libraries, not browser-native, and add dependency churn.

## Consequences
+ No vendor lock-in; $0 default; privacy options (on-device).
− Quality varies by provider; must be measured on the gold set per provider; support burden of three paths.

## Revisit when
Spikes show no provider reaches the agreement gate on student hardware; a free tier disappears; model licences change.

## Spike results (P0, 2026-12-10)
- **S2 passed** (2026-11-05). Chromium 156 headless and Google Chrome 156 headed: the extension page and service worker reach `http://127.0.0.1` with no host permission and no prompt. A public page gets Chrome's local-network permission bubble. `OLLAMA_ORIGINS` was not tested.
- **S1 partial (2026-12-10):** Chrome 158 has the built-in AI APIs, but `LanguageModel.availability()` is `unavailable` on the dev machine (15.9 GB RAM, 4 cores, 2 GB VRAM). Nano cannot be the only path.
- **S5 from docs (2026-12-10; live calls need a key):** Gemini free tier lists Mexico but uses content to improve Google products; Groq offers strict `json_schema` on gpt-oss models (base 30 RPM, 1K RPD, 8K TPM); OpenRouter `:free` allows 50 requests a day (1000 after 10 credits). Numbers in memory.md.
- **S1 Spanish quality and S5 live quotas are not run.** Until they are, the default provider stays undecided, and OP5 runs as the P0 stub: deterministic drafts, no model call, quotes verified by OP5V. A live run on 3 publishers verified 9 of 9 stub quotes.

## Amendment, 2026-12-10 (D44, D45)
The owner chose **OpenRouter `:free` models** as the default, with the student's own free key, after S1 found Nano unavailable on the dev machine. The backend makes the call (D45: the key lives in the OS keychain), one section per call, `response_format: json_schema` with `strict: true` and `provider.require_parameters: true`, temperature 0, no tools. Models (live list, 2026-12-10): `meta/muse-ember-1.1:free`, fallback `nvidia/nemotron-3.5-super-vl:free`. Without a key the summary falls back to the P0 stub (quotes only).

Costs and risks of this choice:
- 50 requests a day per account on `:free` models without credits: about 16 three-section summaries.
- Free endpoints may keep or train on the text: the student must acknowledge this before saving a key (OP5-SEC-10), and the privacy table says so.
- Free models change often; the model ids are a constant in `summary/llm.py` and must be rechecked against the model list.
- ADR-0008 (concierge gate before the LLM build) is still Proposed; the adapter exists so the blind test has model output to compare, not as a verdict on the gate.

Nano and Ollama stay as later options.

