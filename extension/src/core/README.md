# core (SVC0)

## Overview

Shared infrastructure for every extension module: the outbound host allowlist, the only HTTP client, a per-host rate limiter, typed and validated `chrome.runtime` messaging, a log whose schema allows no free text, run ids, feature flags, i18n and the `Result` type. `core` imports no other app module (`MODULE_DEPS.core = []` in `extension/eslint-rules/boundaries.js`). Persistence lives in [`./db`](./db/README.md).

## Interface

- `result.ts`: `Ok<T>`, `Err<C>` (`{ ok: false, code, status? }`), `Result<T, C>`, `ok(value)`, `err(code, status?)`. Errors are values with a documented string code.
- `egress.ts`: `SCHOLARLY_HOSTS` (`api.openalex.org`, `api.crossref.org`, `www.ebi.ac.uk`, `api.unpaywall.org`), `LOCAL_LLM_HOSTS` (`localhost:11434`), `BACKEND_HOST` (`127.0.0.1:8765`), `STATIC_ALLOWED_HOSTS`, `isAllowedUrl(url, userLlmHosts = [])`.
- `http.ts`: `createHttp(deps: HttpDeps): Http` with `get(url, opts)` and `post(url, body, opts)` returning `HttpResult = Ok<Response> | Err<HttpCode>`. Also `createDefaultHttp(userLlmHosts?)`, `DEFAULT_RETRY` (`attempts 3, baseMs 500, capMs 8000, maxRetryAfterMs 30000`), `RETRYABLE_STATUS` (429, 502, 503, 504), `backoffDelay`, `parseRetryAfter`, and the types `RequestOptions` (`timeoutMs`, `retry?: Partial<RetryPolicy> | false`, `signal?`, `headers?`, `mode?`), `RetryPolicy`, `HttpDeps`.
  - `HttpCode`: `HOST_NOT_ALLOWED`, `TIMEOUT`, `ABORTED`, `NETWORK`, `RATE_LIMITED`, `UPSTREAM_ERROR` (5xx, status set), `HTTP_ERROR` (other non-2xx, status set).
- `limiter.ts`: `reserve(state, nowMs, ratePerSec, capacity)` (pure GCRA step), `createTokenBucket`, `createLimiterRegistry(rates, defaultRate, deps)`, `HOST_RATES` (OpenAlex 10/s, Crossref 5/s, Europe PMC 5/s), `DEFAULT_RATE = 5`, `sleep(ms, signal?)`. Types `BucketState`, `TokenBucket`, `LimiterDeps`, `LimiterRegistry`.
- `messaging.ts`: `defineMessage(name, reqSchema, resSchema)`, `createMessaging(runtime, { onReject?, tabs? }): Messaging` with `handle(def, handler, { allow? })`, `send(def, payload)` and `sendToTab(def, tabId, payload)`. Types `MessageDef`, `SenderLike`, `RuntimeLike`, `Listener`, `SenderRole` (`extension`, `content`, `any`), `RejectCode`.
  - `MessagingCode`: `BAD_MESSAGE`, `BAD_RESPONSE`, `FORBIDDEN_SENDER`, `NO_RECEIVER`, `HANDLER_ERROR`.
- `log.ts`: `LogEntrySchema` (strict whitelist: `seq`, `at`, `runId`, `op`, `durationMs`, `outcome`, `errorCode`, `provider`, `calls`, `sizes`), `LogEntry`, `LogMeta`, `LOG_CAPACITY = 200`, `LogSink`, `createMemorySink(capacity)`, `createLogger(sink, now)`. The `Logger` has `op(runId, op, fn, meta?)` and `event(entry)`.
- `log-sink.ts`: `createDbLogSink(db, capacity)`, a `LogSink` over the IndexedDB `logs` store (delta D4).
- `runid.ts`: `RunId` (branded string), `RUN_ID_PATTERN` (`run_<uuid>`), `newRunId()`, `isRunId(value)`.
- `flags.ts`: `FLAG_DEFAULTS` (`summary.enabled: false`, `providers.allowed: ['nano', 'ollama', 'openai-compatible']`, `lists.sites: []`), `Flags`, `FlagName`, `createFlags(overrides)`. Its `get` throws on an unknown flag name.
- `i18n.ts`: `MessageKey` (keys of `public/_locales/es/messages.json`), `GetMessage`, `createT(getMessage)`, `t` (backed by `browser.i18n.getMessage`).
- Child: [db](./db/README.md): IndexedDB schema, `openDb`, and the single-owner repositories.

## Invariants

- **Allowlist first (rule 1).** `http` checks `isAllowedUrl` before any I/O, and again after a redirect (`response.redirected`). Plain `http:` is allowed only to `localhost:11434` and `127.0.0.1:8765`. `https:` is allowed only to the scholarly hosts and the user's chosen LLM hosts. URLs carrying credentials are refused.
- **Only `core/http` touches the network.** ESLint bans the `fetch`, `XMLHttpRequest`, `WebSocket` and `EventSource` globals everywhere in `src/` and `entrypoints/` except `src/core/http.ts`. Importing `core/http` is allowed only from `src/core/**`, `src/backend/client.ts`, `src/scholarly/clients/**`, `src/summary/providers/**`, `src/text/clients/**` and `src/settings/probes.ts`.
- Every request is sent with `credentials: 'omit'` and `referrerPolicy: 'no-referrer'`.
- Retries happen only on network errors and on 429, 502, 503 and 504: at most `attempts` tries, full-jitter backoff, `Retry-After` honoured. A `Retry-After` above `maxRetryAfterMs` fails fast. A per-attempt timeout gives `TIMEOUT` and is not retried. A caller abort gives `ABORTED`. A limiter token for the host is taken before every attempt.
- The limiter is GCRA, a single timestamp rather than a float token balance, so it never grants more than `capacity + rate·T` in any window of T ms (SVC0-PROP-02).
- **Messaging.** Every message is Zod-validated both ways. Messages from another extension or a web page get no reply (SYS-SEC-23). Handlers default to `allow: 'extension'`, so a content script gets `FORBIDDEN_SENDER`. The receiver takes a sender's role from Chrome's `sender.id` and `sender.url`, never from the payload. The envelope is `{ v: 1, name, payload }`.
- **Logs contain no free text.** `LogEntrySchema` is strict, and `op`, `errorCode`, `provider` and `sizes` keys are regex-limited. An invalid entry is replaced by an `op: 'log'`, `BAD_LOG_ENTRY` entry. A failing sink never breaks the observed operation. `op` rethrows what `fn` throws and logs it as `UNCAUGHT`, or as `aborted` for an `AbortError`. Both sinks keep at most 200 entries.
- Every log entry carries a `runId` matching `RUN_ID_PATTERN`. One user action shares one run id (SYS-OBS-01).
- `t(key)` returns the key itself when a message is missing, never an empty string. es and en locales must have the same keys (SYS-I18N-01).
- No app source may reference `chrome.storage.sync` (SYS-SEC-12, checked by a test and an ESLint selector).

## Side Effects

- `http`: network requests through `globalThis.fetch`, only to allowlisted hosts. On a non-2xx answer it cancels the response body.
- `limiter.sleep`: `setTimeout` timers.
- `messaging.handle`: adds a `chrome.runtime.onMessage` listener and returns a function that removes it. `send` and `sendToTab` call `runtime.sendMessage` and `tabs.sendMessage`.
- `log-sink`: writes to the IndexedDB `logs` store (from extension pages only). `createMemorySink` keeps entries in memory.
- `runid`: `crypto.randomUUID()`. `i18n.t`: `browser.i18n.getMessage`.

## Verification

- Run from `extension/`: `npm test`, or one area with `npx vitest run src/core`. Catalog prefixes here: `SVC0-*`, `SYS-OBS-01..03`, `SYS-SEC-12`, `SYS-SEC-23`, `SYS-SEC-24`, `SYS-I18N-01`, `OP1-INT-01` (one test: `npx vitest run -t "SVC0-UNIT-05"`).
- `npm run lint` (network globals, boundaries, HTML sinks, `storage.sync`) and `npm run typecheck`.
- On Windows, run Vitest from PowerShell, not Git Bash (memory.md gotcha 2026-12-05).
