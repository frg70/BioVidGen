import { z } from 'zod';
import { ResolvedSchema, type Resolved } from '../contracts/article';
import { StatusResultSchema, type StatusResult } from '../contracts/status-check';
import { CribaAnswerSchema, type CribaAnswer, type CribaQuestion } from '../contracts/criba';
import { TextSummarySchema, type PageText, type TextSummary } from '../contracts/page-text';
import { SummarySchema, type Summary } from '../contracts/pipeline';
import { BACKEND_HOST } from '../core/egress';
import type { Http, HttpResult } from '../core/http';
import { createDefaultHttp } from '../core/http';
import { err, ok, type Result } from '../core/result';
import type { RunId } from '../core/runid';

/**
 * The extension's way to the local backend (ADR-0010 step 3, docs/impl-plans/be1-extension-client.md).
 *
 * Codes: BACKEND_OFF (nothing, or something else, answers on the port) · WRONG_ORIGIN (the backend runs but does not
 * allow this extension's id) · UNPAIRED (no token stored) · TOKEN_REJECTED (401) · BAD_TOKEN_FORMAT (typed input is
 * not a token).
 *
 * The token is a secret (rule 2): it lives in chrome.storage.local, goes only into the X-BVG-Token header of API
 * calls, and is never returned or logged.
 */
export type BackendCode = 'BACKEND_OFF' | 'WRONG_ORIGIN' | 'UNPAIRED' | 'TOKEN_REJECTED' | 'BAD_TOKEN_FORMAT';
export type BackendResult = Result<null, BackendCode>;
/** NOT_FOUND: OpenAlex has no such DOI · UPSTREAM_DOWN: OpenAlex unreachable and nothing saved · UPSTREAM_INVALID: a bad answer. */
export type ArticleCode = 'BACKEND_OFF' | 'UNPAIRED' | 'TOKEN_REJECTED' | 'NOT_FOUND' | 'UPSTREAM_DOWN' | 'UPSTREAM_INVALID';
/** UPSTREAM_DOWN: neither OpenAlex nor Crossref answered and nothing is saved · UPSTREAM_INVALID: a bad answer. */
export type StatusCode = Exclude<ArticleCode, 'NOT_FOUND'>;

export interface TokenStore {
  get(): Promise<unknown>;
  set(token: string): Promise<void>;
}

const BASE = `http://${BACKEND_HOST}`;
const TIMEOUT_MS = 2_000; // a local process: anything slower is not going to answer
const TOKEN = /^[0-9a-f]{64}$/;
const HealthSchema = z.object({ ok: z.literal(true), version: z.string() });
const StatusSchema = z.object({ paired: z.literal(true) });

const ProviderSchema = z.object({ provider: z.string(), models: z.array(z.string()), keySet: z.boolean() });
const KeySetSchema = z.object({ keySet: z.boolean() });
export type ProviderInfo = z.infer<typeof ProviderSchema>;
export type KeyCode = ArticleCode | 'BAD_KEY' | 'KEYCHAIN_UNAVAILABLE';

/** D44: three sections, one model call each, with retries and one fallback model, can take minutes on free tiers.
 * Measured 140–306 s with prompt v2 on NVIDIA (2026-12-11); at 300 s the panel gave up on a summary the backend then finished. */
const SUMMARY_TIMEOUT_MS = 600_000;
/** ADR-0008: the student's "AI summaries (experimental)" switch, in chrome.storage.local; absent means off. */
export const AI_SUMMARIES_KEY = 'aiSummaries';

const ForgottenSchema = z.object({ doi: z.string(), forgotten: z.literal(true) });

const parses = async (schema: z.ZodType, response: Response) => {
  try {
    return schema.safeParse(await response.json()).success;
  } catch {
    return false;
  }
};

export function createBackendClient(http: Http, tokens: TokenStore) {
  const once = { timeoutMs: TIMEOUT_MS, retry: false } as const;

  async function reachable(): Promise<BackendResult> {
    const health = await http.get(`${BASE}/health`, once);
    if (health.ok) return (await parses(HealthSchema, health.value)) ? ok(null) : err('BACKEND_OFF');
    if (health.code !== 'NETWORK') return err('BACKEND_OFF');
    // A refused Origin and a closed port look the same to a CORS fetch. A no-cors request sends no Origin on a GET,
    // so a running backend answers it. The answer is opaque (status 0): only the fact of it is used.
    const probe = await http.get(`${BASE}/health`, { ...once, mode: 'no-cors' });
    return err(probe.ok || probe.code === 'HTTP_ERROR' ? 'WRONG_ORIGIN' : 'BACKEND_OFF');
  }

  async function authorise(token: string, runId: RunId): Promise<BackendResult> {
    const status = await http.get(`${BASE}/api/v1/status`, { ...once, headers: { 'X-BVG-Token': token, 'X-BVG-Run-Id': runId } });
    if (status.ok) return (await parses(StatusSchema, status.value)) ? ok(null) : err('BACKEND_OFF');
    return err(status.code === 'HTTP_ERROR' && status.status === 401 ? 'TOKEN_REJECTED' : 'BACKEND_OFF');
  }

  async function storedToken(): Promise<string | null> {
    const token = await tokens.get();
    return typeof token === 'string' && TOKEN.test(token) ? token : null;
  }

  /** A DOI lookup on the backend. Only the DOI is sent. */
  async function byDoi<T>(path: string, doi: string, runId: RunId, schema: z.ZodType<T>, extra: Record<string, string> = {}): Promise<Result<T, ArticleCode>> {
    const token = await storedToken();
    if (token === null) return err('UNPAIRED');
    const params = new URLSearchParams({ doi, ...extra });
    const url = `${BASE}${path}?${params.toString()}`;
    // The backend retries upstream itself (up to 3 attempts of about 7.5 s each), so this client does not.
    return answer(await http.get(url, { timeoutMs: 30_000, retry: false, headers: { 'X-BVG-Token': token, 'X-BVG-Run-Id': runId } }), schema);
  }

  /** The page's visible text, to the backend only (OP4, D40). */
  async function postPage<T>(path: string, doi: string, page: PageText, runId: RunId, schema: z.ZodType<T>, timeoutMs = 30_000): Promise<Result<T, ArticleCode>> {
    const token = await storedToken();
    if (token === null) return err('UNPAIRED');
    const headers = { 'X-BVG-Token': token, 'X-BVG-Run-Id': runId, 'Content-Type': 'application/json' };
    return answer(await http.post(`${BASE}${path}`, JSON.stringify({ doi, ...page }), { timeoutMs, retry: false, headers }), schema);
  }

  async function answer<T>(got: HttpResult, schema: z.ZodType<T>): Promise<Result<T, ArticleCode>> {
    if (got.ok) {
      try {
        const parsed = schema.safeParse(await got.value.json());
        return parsed.success ? ok(parsed.data) : err('UPSTREAM_INVALID');
      } catch {
        return err('UPSTREAM_INVALID');
      }
    }
    const byStatus: Record<number, ArticleCode> = { 401: 'TOKEN_REJECTED', 404: 'NOT_FOUND', 503: 'UPSTREAM_DOWN' };
    if (got.code === 'HTTP_ERROR' || got.code === 'UPSTREAM_ERROR') return err(byStatus[got.status ?? 0] ?? 'UPSTREAM_INVALID');
    return err('BACKEND_OFF');
  }

  /** D46: deletes the paper's graph, its text in the backend's memory and its stored summaries. */
  async function forget(doi: string, runId: RunId): Promise<Result<null, ArticleCode>> {
    const token = await storedToken();
    if (token === null) return err('UNPAIRED');
    const url = `${BASE}/api/v1/forget?${new URLSearchParams({ doi }).toString()}`;
    const got = await answer(await http.post(url, '', { timeoutMs: 10_000, retry: false, headers: { 'X-BVG-Token': token, 'X-BVG-Run-Id': runId } }), ForgottenSchema);
    return got.ok ? ok(null) : got;
  }

  /** D45: the key goes once to the backend, which keeps it in the OS keychain; the extension never stores it. */
  async function saveKey(key: string, acknowledged: boolean, runId: RunId): Promise<Result<boolean, KeyCode>> {
    const token = await storedToken();
    if (token === null) return err('UNPAIRED');
    const headers = { 'X-BVG-Token': token, 'X-BVG-Run-Id': runId, 'Content-Type': 'application/json' };
    const got = await http.post(`${BASE}/api/v1/provider/key`, JSON.stringify({ key, acknowledged }), { timeoutMs: 10_000, retry: false, headers });
    if (!got.ok && got.status === 422) return err('BAD_KEY');
    if (!got.ok && got.status === 503) return err('KEYCHAIN_UNAVAILABLE');
    const parsed = await answer(got, KeySetSchema);
    return parsed.ok ? ok(parsed.value.keySet) : parsed;
  }

  async function deleteKey(runId: RunId): Promise<Result<boolean, ArticleCode>> {
    const token = await storedToken();
    if (token === null) return err('UNPAIRED');
    const got = await http.post(`${BASE}/api/v1/provider/key/delete`, '', { timeoutMs: 10_000, retry: false, headers: { 'X-BVG-Token': token, 'X-BVG-Run-Id': runId } });
    const parsed = await answer(got, KeySetSchema);
    return parsed.ok ? ok(parsed.value.keySet) : parsed;
  }

  return {
    forget,
    saveKey,
    deleteKey,
    /** D44/D45: the provider the backend summarises with and whether a key is saved (never the key). */
    provider: async (runId: RunId): Promise<Result<ProviderInfo, ArticleCode>> => {
      const token = await storedToken();
      if (token === null) return err('UNPAIRED');
      return answer(await http.get(`${BASE}/api/v1/provider`, { timeoutMs: 10_000, retry: false, headers: { 'X-BVG-Token': token, 'X-BVG-Run-Id': runId } }), ProviderSchema);
    },
    /** OP3: the article's metadata, which the backend gets from OpenAlex. */
    article: (doi: string, runId: RunId): Promise<Result<Resolved, ArticleCode>> => byDoi('/api/v1/article', doi, runId, ResolvedSchema),
    /** OP12: retraction, expression-of-concern and preprint status, which the backend checks in OpenAlex and Crossref. */
    async statusCheck(doi: string, runId: RunId): Promise<Result<StatusResult, StatusCode>> {
      const got = await byDoi('/api/v1/status-check', doi, runId, StatusResultSchema);
      return got.ok || got.code !== 'NOT_FOUND' ? (got as Result<StatusResult, StatusCode>) : err('UPSTREAM_INVALID');
    },
    /**
     * KG1: one criba question about the paper. The backend answers from its graph, built from the OpenAlex abstract
     * the first time (only the DOI leaves the machine). `arg` is the abbreviation or term for ABBREVIATION and MENTIONS.
     */
    criba: (doi: string, question: CribaQuestion, runId: RunId, arg?: string): Promise<Result<CribaAnswer, ArticleCode>> =>
      byDoi('/api/v1/criba', doi, runId, CribaAnswerSchema, arg === undefined ? { q: question } : { q: question, arg }),
    /**
     * ADR-0013: a free-form question, answered by the student's model from this paper's graph; only claims the
     * backend checked come back. The question goes in the body, never in a URL. Only while AI is on (ADR-0008).
     */
    async askFree(doi: string, question: string, runId: RunId): Promise<Result<CribaAnswer, ArticleCode>> {
      const token = await storedToken();
      if (token === null) return err('UNPAIRED');
      const url = `${BASE}/api/v1/criba/free?${new URLSearchParams({ doi, ai: '1' }).toString()}`;
      const headers = { 'X-BVG-Token': token, 'X-BVG-Run-Id': runId, 'Content-Type': 'application/json' };
      return answer(await http.post(url, JSON.stringify({ question }), { timeoutMs: SUMMARY_TIMEOUT_MS, retry: false, headers }), CribaAnswerSchema);
    },
    /**
     * OP4 (D40): the page's visible text, to the backend only. It segments it and builds the paper graph from it;
     * the answer carries sizes, never text.
     */
    text: (doi: string, page: PageText, runId: RunId): Promise<Result<TextSummary, ArticleCode>> =>
      postPage('/api/v1/text', doi, page, runId, TextSummarySchema),
    /**
     * OP5 → OP5V: the same visible text, to the backend only; it answers the validated, stored Summary. The model
     * is used only with `ai` (the student's experimental switch, ADR-0008) and a saved key; else the P0 stub.
     */
    summary: (doi: string, page: PageText, runId: RunId, ai = false): Promise<Result<Summary, ArticleCode>> =>
      postPage(ai ? '/api/v1/summary?ai=1' : '/api/v1/summary', doi, page, runId, SummarySchema, SUMMARY_TIMEOUT_MS),
    /** Where things stand now. Called when the panel opens and when the student asks to retry. */
    async check(runId: RunId): Promise<BackendResult> {
      const up = await reachable();
      if (!up.ok) return up;
      const token = await storedToken();
      return token === null ? err('UNPAIRED') : authorise(token, runId);
    },
    /**
     * ADR-0014 B: asks the backend for its token. It answers only this extension's Origin (and not at all with
     * BIOVIDGEN_PAIRING=manual). The token is stored only once the backend accepts it, like a pasted one.
     */
    async autoPair(runId: RunId): Promise<BackendResult> {
      const got = await http.post(`${BASE}/api/v1/pair`, '', { ...once, headers: { 'X-BVG-Run-Id': runId } });
      if (!got.ok) return err(got.code === 'NETWORK' ? 'BACKEND_OFF' : 'UNPAIRED');
      let answer: unknown;
      try {
        answer = await got.value.json();
      } catch {
        return err('UNPAIRED');
      }
      const token = (answer as { token?: unknown } | null)?.token;
      if (typeof token !== 'string' || !TOKEN.test(token)) return err('UNPAIRED');
      const accepted = await authorise(token, runId);
      if (accepted.ok) await tokens.set(token);
      return accepted;
    },
    /** Stores the token only once the backend has accepted it, so a typo never replaces a working one. */
    async pair(raw: string, runId: RunId): Promise<BackendResult> {
      const token = raw.trim();
      if (!TOKEN.test(token)) return err('BAD_TOKEN_FORMAT');
      const accepted = await authorise(token, runId);
      if (accepted.ok) await tokens.set(token);
      return accepted;
    },
  };
}

export type BackendClient = ReturnType<typeof createBackendClient>;

export const createDefaultBackendClient = (tokens: TokenStore): BackendClient => createBackendClient(createDefaultHttp(), tokens);
