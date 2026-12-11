# OP5 Summarise section: runbook

## What it does
`POST /api/v1/summary` turns the page's visible blocks into an ArticleText, then makes drafts for three slots (methodology ← methods; results ← results; conclusions ← conclusions or discussion) and hands them to OP5V, which keeps only verbatim quotes and stores the Summary.
- **With an OpenRouter key** (D44, D45): `summary/llm.py`, one section per call, in order.
  - Request: `response_format: json_schema` (strict), `provider.require_parameters: true`, temperature 0, no tools; the section inside `<<SECTION-nonce>>…<<END-nonce>>` with `<<` in the text turned into `‹‹`.
  - Up to 3 attempts per model (429, 5xx, timeouts; Retry-After honoured up to 10 s), then the fallback model once. Output that breaks the schema gets one repair call.
  - A slot that still fails is shown as "No disponible".
- **Without a key**: the P0 stub (`summary/stub.py`): "[pendiente]" and the first sentence OP5V accepts. The panel says no key is set and links to Options.

## Key
- Options → **Proveedor de IA**: paste the key, tick the acknowledgement, **Guardar clave**. The backend keeps it in the OS keychain (service `BioVidGen`, user `openrouter`); on Windows: Credential Manager → Windows Credentials.
- `GET /api/v1/provider` says whether a key is set, never the key. **Quitar clave** deletes it.
- A key a free account can use: https://openrouter.ai/keys. OpenRouter's privacy settings must allow free endpoints, or every call is refused.

## Limits and costs
- `:free` models: 20 requests a minute, 50 a day per account (1000 after buying 10 credits). One summary = 3 calls, plus retries.
- Free endpoints may keep or train on the text; the student acknowledges this before saving a key.
- Models: `MODELS` in `summary/llm.py` (live list, 2026-12-10). Recheck with `GET https://openrouter.ai/api/v1/models` (no key): `:free` ids whose `supported_parameters` include `structured_outputs`.

## Diagnose
- Log rows `OP5.llm` (sizes: calls, sections_ok, sections_failed) or `OP5.stub`, then `OP5V`. No text, quote or key is logged.
- All slots "No disponible" with calls = 18: every call refused (quota, privacy setting, retired model). Check the key at openrouter.ai and the model list.
- Slow: each call has a 60 s deadline; the panel waits up to 5 minutes.

## Not done
- Live run against OpenRouter: needs a key (none in the repo, rule 9). Recorded-fixture contract test (OP5-CON-01), circuit breaker (UNIT-13), draft cache (UNIT-14), preselection for long sections (UNIT-10: sections over 60,000 characters are cut at a paragraph and marked partial), unicode smuggling strip (SEC-03), the gold-set evaluation (VAL-*, ADR-0008).
