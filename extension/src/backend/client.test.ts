import { describe, expect, it, vi } from 'vitest';
import PLOS from '../../fixtures/backend/resolved-plos.json';
import SPM from '../../fixtures/backend/resolved-spm.json';
import CHECKS from '../../fixtures/backend/status-checks.json';
import CRIBA from '../../fixtures/backend/criba-answers.json';
import { CribaAnswerSchema } from '../contracts/criba';
import { ResolvedSchema } from '../contracts/article';
import { createHttp } from '../core/http';
import { createLimiterRegistry, sleep } from '../core/limiter';
import { createLogger, createMemorySink } from '../core/log';
import type { Result } from '../core/result';
import { newRunId } from '../core/runid';
import { createBackendClient, type TokenStore } from './client';

const TOKEN = 'a'.repeat(64);
const OTHER = 'b'.repeat(64);
const HEALTH = 'http://127.0.0.1:8765/health';
const STATUS = 'http://127.0.0.1:8765/api/v1/status';
const ARTICLE = 'http://127.0.0.1:8765/api/v1/article?doi=';
const CHECK = 'http://127.0.0.1:8765/api/v1/status-check?doi=';
const CRIBA_URL = 'http://127.0.0.1:8765/api/v1/criba?';
const TEXT_URL = 'http://127.0.0.1:8765/api/v1/text';
const SUMMARY = {
  doi: '10.1234/op4.a1',
  source: 'dom',
  usable: true,
  truncated: false,
  sections: { methods: 812, results: 640, declarations: 44 },
  missing: ['introduction'],
  graph: { doi: '10.1234/op4.a1', facts: 9, abbreviations: ['OR'], landscape: 'ok', saved: true },
};
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });

type Call = { url: string; init: RequestInit };

/** Answers like the real backend: refuses a CORS fetch when `origin` is off, and checks the token. */
function setup(
  opts: { off?: boolean; originRefused?: boolean; stored?: unknown; validToken?: string; healthBody?: () => Response; articleBody?: () => Response; checkBody?: () => Response; cribaBody?: () => Response; textBody?: () => Response; keyBody?: () => Response; pairBody?: () => Response; hangSummary?: boolean } = {},
) {
  const calls: Call[] = [];
  const fetch = (async (input: RequestInfo | URL, init: RequestInit = {}) => {
    const url = String(input);
    calls.push({ url, init });
    if (opts.off) throw new TypeError('Failed to fetch');
    // An opaque response: the server answered and the browser hides everything about it.
    if (init.mode === 'no-cors') return Response.error();
    if (opts.originRefused) throw new TypeError('Failed to fetch');
    if (url === HEALTH) return opts.healthBody?.() ?? json({ ok: true, version: '0.1.0' });
    if (opts.hangSummary && url.startsWith('http://127.0.0.1:8765/api/v1/summary')) {
      // A summary the backend is still writing: answers only when the client gives up.
      return new Promise<Response>((_, reject) => init.signal?.addEventListener('abort', () => reject(new DOMException('aborted', 'AbortError'))));
    }
    if (url === 'http://127.0.0.1:8765/api/v1/pair') return opts.pairBody?.() ?? json({ error: 'PAIRING_MANUAL' }, 403);
    const token = new Headers(init.headers).get('X-BVG-Token');
    if (token !== (opts.validToken ?? TOKEN)) return json({ error: 'UNAUTHORIZED' }, 401);
    if (url.startsWith(ARTICLE)) return opts.articleBody?.() ?? json(PLOS);
    if (url.startsWith(CHECK)) return opts.checkBody?.() ?? json(CHECKS.retraction);
    if (url.startsWith(CRIBA_URL)) return opts.cribaBody?.() ?? json(CRIBA.DESIGN);
    if (url.startsWith('http://127.0.0.1:8765/api/v1/criba/free?')) return json({ ...CRIBA.DESIGN, question: 'FREE' });
    if (url === TEXT_URL) return opts.textBody?.() ?? json(SUMMARY);
    if (url === 'http://127.0.0.1:8765/api/v1/provider/key') return opts.keyBody?.() ?? json({ keySet: true });
    if (url === 'http://127.0.0.1:8765/api/v1/provider/key/delete') return json({ keySet: false });
    if (url === 'http://127.0.0.1:8765/api/v1/provider') return json({ provider: 'openrouter', models: ['m:free'], keySet: false });
    if (url.startsWith('http://127.0.0.1:8765/api/v1/forget?')) return json({ doi: new URL(url).searchParams.get('doi'), forgotten: true });
    return json({ paired: true });
  }) as typeof globalThis.fetch;
  const http = createHttp({
    fetch,
    random: () => 0,
    sleep: async () => undefined,
    now: Date.now,
    limiter: createLimiterRegistry({}, 1000, { now: Date.now, sleep }),
  });
  let stored = opts.stored;
  const tokens: TokenStore = {
    get: async () => stored,
    set: async (token) => {
      stored = token;
    },
  };
  return { client: createBackendClient(http, tokens), calls, stored: () => stored };
}

const code = <T,>(r: Result<T, string>) => (r.ok ? 'ok' : r.code);

describe('backend client: states', () => {
  it('BE1-UNIT-01 nothing listening is BACKEND_OFF, and no token is read or sent', async () => {
    const { client, calls } = setup({ off: true, stored: TOKEN });
    expect(code(await client.check(newRunId()))).toBe('BACKEND_OFF');
    expect(calls.map((c) => c.url)).toEqual([HEALTH, HEALTH]);
    expect(calls.some((c) => new Headers(c.init.headers).has('X-BVG-Token'))).toBe(false);
  });

  it('BE1-UNIT-02 a running backend that refuses this extension is WRONG_ORIGIN, not BACKEND_OFF', async () => {
    const { client, calls } = setup({ originRefused: true, stored: TOKEN });
    expect(code(await client.check(newRunId()))).toBe('WRONG_ORIGIN');
    expect(calls.map((c) => c.init.mode)).toEqual([undefined, 'no-cors']);
    expect(calls.some((c) => new Headers(c.init.headers).has('X-BVG-Token'))).toBe(false);
  });

  it('BE1-UNIT-03 no stored token is UNPAIRED, without calling the API', async () => {
    const { client, calls } = setup();
    expect(code(await client.check(newRunId()))).toBe('UNPAIRED');
    expect(calls.map((c) => c.url)).toEqual([HEALTH]);
  });

  it('BE1-UNIT-03 a stored value that is not a token is UNPAIRED and is never sent', async () => {
    for (const stored of [42, 'not-a-token', `${TOKEN}\nX-Evil: 1`, null]) {
      const { client, calls } = setup({ stored });
      expect(code(await client.check(newRunId())), String(stored)).toBe('UNPAIRED');
      expect(calls.map((c) => c.url)).toEqual([HEALTH]);
    }
  });

  it('BE1-UNIT-08 autoPair() asks the backend for the token (ADR-0014 B) and stores it only once it is accepted', async () => {
    const { client, calls, stored } = setup({ pairBody: () => json({ token: TOKEN }) });
    expect(code(await client.autoPair(newRunId()))).toBe('ok');
    expect(stored()).toBe(TOKEN);
    expect(calls.map((c) => [c.url, c.init.method ?? 'GET'])).toEqual([['http://127.0.0.1:8765/api/v1/pair', 'POST'], [STATUS, 'GET']]);
    expect(new Headers(calls[0]?.init.headers).get('X-BVG-Token')).toBeNull();
    // refused (manual pairing), malformed, or a token the backend then rejects: nothing stored, the card stays
    for (const pairBody of [() => json({ error: 'PAIRING_MANUAL' }, 403), () => json({ token: 'short' }), () => json({ token: OTHER })]) {
      const s = setup({ pairBody });
      expect(code(await s.client.autoPair(newRunId()))).not.toBe('ok');
      expect(s.stored()).toBeUndefined();
    }
    expect(code(await setup({ off: true }).client.autoPair(newRunId()))).toBe('BACKEND_OFF');
  });

  it('BE1-UNIT-04 a stored good token is paired; the token goes to the API, not to the public health check', async () => {
    const { client, calls } = setup({ stored: TOKEN });
    const run = newRunId();
    expect(code(await client.check(run))).toBe('ok');
    expect(calls.map((c) => c.url)).toEqual([HEALTH, STATUS]);
    expect(new Headers(calls[0]?.init.headers).has('X-BVG-Token')).toBe(false);
    const api = new Headers(calls[1]?.init.headers);
    expect(api.get('X-BVG-Token')).toBe(TOKEN);
    expect(api.get('X-BVG-Run-Id')).toBe(run);
    expect(calls.every((c) => c.init.method === 'GET' && c.init.body === undefined)).toBe(true);
  });

  it('BE1-UNIT-05 a stored token the backend refuses is TOKEN_REJECTED', async () => {
    const { client } = setup({ stored: OTHER });
    expect(code(await client.check(newRunId()))).toBe('TOKEN_REJECTED');
  });

  it('BE1-UNIT-07 another program on the port is BACKEND_OFF, and it never receives the token', async () => {
    for (const healthBody of [() => new Response('<html>hello</html>'), () => json({ ok: false, version: '1' }), () => json({ ok: true }), () => json({}, 404)]) {
      const { client, calls } = setup({ stored: TOKEN, healthBody });
      expect(code(await client.check(newRunId()))).toBe('BACKEND_OFF');
      expect(calls.map((c) => c.url)).toEqual([HEALTH]);
    }
  });
});

describe('backend client: pairing', () => {
  it('BE1-UNIT-06 a good token is stored only after the backend accepts it; pasted whitespace is dropped', async () => {
    const { client, stored, calls } = setup();
    expect(code(await client.pair(`  ${TOKEN}\r\n`, newRunId()))).toBe('ok');
    expect(stored()).toBe(TOKEN);
    expect(new Headers(calls.at(-1)?.init.headers).get('X-BVG-Token')).toBe(TOKEN);
  });

  it('BE1-UNIT-06 malformed input is BAD_TOKEN_FORMAT: nothing stored, nothing sent', async () => {
    for (const raw of ['', 'abc', 'A'.repeat(64), 'a'.repeat(63), 'a'.repeat(65), `${TOKEN} ${TOKEN}`]) {
      const { client, stored, calls } = setup();
      expect(code(await client.pair(raw, newRunId())), raw).toBe('BAD_TOKEN_FORMAT');
      expect(stored()).toBeUndefined();
      expect(calls).toEqual([]);
    }
  });

  it('BE1-UNIT-06 a token the backend refuses is TOKEN_REJECTED and does not replace the stored one', async () => {
    const { client, stored } = setup({ stored: TOKEN });
    expect(code(await client.pair(OTHER, newRunId()))).toBe('TOKEN_REJECTED');
    expect(stored()).toBe(TOKEN);
  });

  it('BE1-UNIT-06 the backend stopping during pairing is BACKEND_OFF, nothing stored', async () => {
    const { client, stored } = setup({ off: true });
    expect(code(await client.pair(TOKEN, newRunId()))).toBe('BACKEND_OFF');
    expect(stored()).toBeUndefined();
  });
});

describe('backend client: article (OP3)', () => {
  it('OP3-CON-02 the recorded backend answers parse, with the fields OP12 and OP4 read', () => {
    for (const body of [PLOS, SPM]) expect(ResolvedSchema.safeParse(body).success).toBe(true);
    const plos = ResolvedSchema.parse(PLOS).article;
    expect([plos.type, plos.pmcid, plos.abstract?.slice(0, 25)]).toEqual(['article', 'PMC5646769', 'Global declines in insect']);
  });

  it('OP3-UNIT-01 article() asks the backend for one DOI, encoded, with the token and run id, and returns the article', async () => {
    const { client, calls } = setup({ stored: TOKEN });
    const run = newRunId();
    const doi = '10.1002/(sici)1096-8644(199601)99:1<1::aid-ajpa1>3.0.co;2-1';
    const result = await client.article(doi, run);
    expect(result.ok && result.value.article.pmid).toBe('29045418');
    expect(calls).toHaveLength(1);
    const url = new URL(calls[0]?.url ?? '');
    expect([url.host, url.pathname, [...url.searchParams.keys()], url.searchParams.get('doi')]).toEqual(['127.0.0.1:8765', '/api/v1/article', ['doi'], doi]);
    const headers = new Headers(calls[0]?.init.headers);
    expect([headers.get('X-BVG-Token'), headers.get('X-BVG-Run-Id')]).toEqual([TOKEN, run]);
  });

  it('OP3-UNIT-12 backend answers map to codes the panel can explain', async () => {
    const cases: Array<[() => Response, string]> = [
      [() => json({ error: 'NOT_FOUND' }, 404), 'NOT_FOUND'],
      [() => json({ error: 'UPSTREAM_DOWN' }, 503), 'UPSTREAM_DOWN'],
      [() => json({ error: 'UPSTREAM_INVALID' }, 502), 'UPSTREAM_INVALID'],
      [() => json({ article: { title: 'missing fields' }, stale: false, saved: true }), 'UPSTREAM_INVALID'],
      [() => new Response('{'), 'UPSTREAM_INVALID'],
      [() => json({ error: 'BAD_DOI' }, 400), 'UPSTREAM_INVALID'],
    ];
    for (const [articleBody, expected] of cases) {
      const { client } = setup({ stored: TOKEN, articleBody });
      expect(code(await client.article('10.1/x', newRunId())), expected).toBe(expected);
    }
    expect(code(await setup({ stored: OTHER }).client.article('10.1/x', newRunId()))).toBe('TOKEN_REJECTED');
    expect(code(await setup({ stored: TOKEN, off: true }).client.article('10.1/x', newRunId()))).toBe('BACKEND_OFF');
  });

  it('OP3-UNIT-12 without a usable stored token nothing is sent', async () => {
    const { client, calls } = setup({ stored: 'nope' });
    expect(code(await client.article('10.1/x', newRunId()))).toBe('UNPAIRED');
    expect(calls).toEqual([]);
  });
});

describe('backend client: status check (OP12)', () => {
  it('OP12-SEC-01 statusCheck() sends the backend one DOI, with the token and run id, and nothing else', async () => {
    const { client, calls } = setup({ stored: TOKEN });
    const run = newRunId();
    const doi = '10.1016/s0140-6736(97)11096-0';
    const result = await client.statusCheck(doi, run);
    expect(result.ok && result.value.check.retractionNature).toBe('retraction');
    expect(calls).toHaveLength(1);
    const url = new URL(calls[0]?.url ?? '');
    expect([url.host, url.pathname, [...url.searchParams.keys()], url.searchParams.get('doi')]).toEqual(['127.0.0.1:8765', '/api/v1/status-check', ['doi'], doi]);
    expect(calls[0]?.init.body).toBeUndefined();
    const headers = new Headers(calls[0]?.init.headers);
    expect([headers.get('X-BVG-Token'), headers.get('X-BVG-Run-Id')]).toEqual([TOKEN, run]);
  });

  it('OP12-RES-03 OP12-SEC-04 failures map to codes the panel shows as "no se pudo comprobar", never as a result', async () => {
    const cases: Array<[() => Response, string]> = [
      [() => json({ error: 'UPSTREAM_DOWN' }, 503), 'UPSTREAM_DOWN'],
      [() => json({ ...CHECKS.retraction, check: { ...CHECKS.retraction.check, retractionNature: 'not_retracted' } }), 'UPSTREAM_INVALID'],
      [() => new Response('{'), 'UPSTREAM_INVALID'],
      [() => json({ error: 'NOT_FOUND' }, 404), 'UPSTREAM_INVALID'],
      [() => json({ error: 'BAD_DOI' }, 400), 'UPSTREAM_INVALID'],
    ];
    for (const [checkBody, expected] of cases) {
      const { client } = setup({ stored: TOKEN, checkBody });
      expect(code(await client.statusCheck('10.1/x', newRunId())), expected).toBe(expected);
    }
    expect(code(await setup({ stored: TOKEN, off: true }).client.statusCheck('10.1/x', newRunId()))).toBe('BACKEND_OFF');
    expect(code(await setup({ stored: 'nope' }).client.statusCheck('10.1/x', newRunId()))).toBe('UNPAIRED');
  });
});

describe('backend client: criba (KG1)', () => {
  it('KG1-CON-02 every recorded backend answer parses, with its provenance', () => {
    for (const [name, body] of Object.entries(CRIBA)) expect(CribaAnswerSchema.safeParse(body).success, name).toBe(true);
  });

  it('KG1-SEC-04 criba() sends the backend the DOI, the question and its argument, with the token and run id, nothing else', async () => {
    const { client, calls } = setup({ stored: TOKEN, cribaBody: () => json(CRIBA.ABBREVIATION) });
    const run = newRunId();
    const doi = '10.1234/kg.a1';
    const result = await client.criba(doi, 'ABBREVIATION', run, 'HbA1c');
    expect(result.ok && result.value.items[0]?.provenance).toBe('background');
    expect(calls).toHaveLength(1);
    const url = new URL(calls[0]?.url ?? '');
    expect([url.host, url.pathname, [...url.searchParams.entries()]]).toEqual(['127.0.0.1:8765', '/api/v1/criba', [['doi', doi], ['q', 'ABBREVIATION'], ['arg', 'HbA1c']]]);
    expect(calls[0]?.init.body).toBeUndefined();
    const headers = new Headers(calls[0]?.init.headers);
    expect([headers.get('X-BVG-Token'), headers.get('X-BVG-Run-Id')]).toEqual([TOKEN, run]);
    const plain = setup({ stored: TOKEN });
    await plain.client.criba(doi, 'DESIGN', run);
    expect([...new URL(plain.calls[0]?.url ?? '').searchParams.keys()]).toEqual(['doi', 'q']);
  });

  it('OP5-SEC-12 the key goes once, in the body, to the local backend only; codes for a bad key and a locked keychain', async () => {
    const key = `sk-or-v1-${'b'.repeat(64)}`;
    const { client, calls } = setup({ stored: TOKEN });
    const run = newRunId();
    expect(await client.provider(run)).toEqual({ ok: true, value: { provider: 'openrouter', models: ['m:free'], keySet: false } });
    expect(await client.saveKey(key, true, run)).toEqual({ ok: true, value: true });
    const sent = calls[1];
    expect([new URL(sent?.url ?? '').host, sent?.init.method, JSON.parse(String(sent?.init.body))]).toEqual(['127.0.0.1:8765', 'POST', { key, acknowledged: true }]);
    expect(sent?.url).not.toContain(key);
    expect(new Headers(sent?.init.headers).get('Authorization')).toBeNull();
    expect(await client.deleteKey(run)).toEqual({ ok: true, value: false });
    const bad = setup({ stored: TOKEN, keyBody: () => json({ error: 'BAD_KEY' }, 422) });
    expect(await bad.client.saveKey('x', true, run)).toEqual({ ok: false, code: 'BAD_KEY' });
    const locked = setup({ stored: TOKEN, keyBody: () => json({ error: 'KEYCHAIN_UNAVAILABLE' }, 503) });
    expect(await locked.client.saveKey(key, true, run)).toEqual({ ok: false, code: 'KEYCHAIN_UNAVAILABLE' });
    expect(await setup({}).client.saveKey(key, true, run)).toEqual({ ok: false, code: 'UNPAIRED' });
  });

  it('OP5-UNIT-25 summary() asks the backend for the AI path only when the student turned it on (ADR-0008)', async () => {
    const { client, calls } = setup({ stored: TOKEN });
    const page = { blocks: [{ text: 'Methods', heading: 1 }], lang: 'en', url: 'https://journals.plos.org/x' } as unknown as Parameters<typeof client.summary>[1];
    await client.summary('10.1/a', page, newRunId());
    await client.summary('10.1/a', page, newRunId(), true);
    expect(calls.map((c) => c.url)).toEqual(['http://127.0.0.1:8765/api/v1/summary', 'http://127.0.0.1:8765/api/v1/summary?ai=1']);
  });

  it('OP5-UNIT-30 summary() waits past 300 s for a slow AI summary and gives up at 600 s', async () => {
    vi.useFakeTimers();
    try {
      const { client } = setup({ stored: TOKEN, hangSummary: true });
      const page = { blocks: [{ text: 'Methods', heading: 1 }], lang: 'en', url: 'https://www.frontiersin.org/x' } as unknown as Parameters<typeof client.summary>[1];
      let done: unknown;
      void client.summary('10.1/a', page, newRunId(), true).then((r) => (done = r));
      await vi.advanceTimersByTimeAsync(306_000); // the live Frontiers summary, 2026-12-11
      expect(done).toBeUndefined();
      await vi.advanceTimersByTimeAsync(294_001);
      expect(done).toMatchObject({ ok: false });
    } finally {
      vi.useRealTimers();
    }
  });

  it('KGQ-UNIT-08 askFree() posts the typed question in the body, never in the URL, with ai=1 (ADR-0013, ADR-0008)', async () => {
    const { client, calls } = setup({ stored: TOKEN });
    const asked = '¿Por qué usaron regresión logística?';
    const got = await client.askFree('10.1234/kg.a1', asked, newRunId());
    expect(got.ok && got.value.question).toBe('FREE');
    const url = new URL(calls[0]?.url ?? '');
    expect([url.host, url.pathname, [...url.searchParams.entries()], calls[0]?.init.method]).toEqual(['127.0.0.1:8765', '/api/v1/criba/free', [['doi', '10.1234/kg.a1'], ['ai', '1']], 'POST']);
    expect(JSON.parse(String(calls[0]?.init.body))).toEqual({ question: asked });
    expect(calls[0]?.url).not.toContain('regres');
    expect(new Headers(calls[0]?.init.headers).get('X-BVG-Token')).toBe(TOKEN);
    expect(code(await setup({}).client.askFree('10.1/a', asked, newRunId()))).toBe('UNPAIRED');
  });

  it('KG1-SEC-06 forget() posts only the DOI, with the token and run id, to the local backend', async () => {
    const { client, calls } = setup({ stored: TOKEN });
    const run = newRunId();
    expect(await client.forget('10.1234/kg.a1', run)).toEqual({ ok: true, value: null });
    const url = new URL(calls[0]?.url ?? '');
    expect([url.host, url.pathname, [...url.searchParams.entries()], calls[0]?.init.method, calls[0]?.init.body]).toEqual(['127.0.0.1:8765', '/api/v1/forget', [['doi', '10.1234/kg.a1']], 'POST', '']);
    expect(new Headers(calls[0]?.init.headers).get('X-BVG-Token')).toBe(TOKEN);
    expect((await setup({ stored: TOKEN, validToken: 'x' }).client.forget('10.1/a', run)).ok).toBe(false);
  });

  it('KG1-RES-01 failures and answers that break the contract are codes, never an answer', async () => {
    const cases: Array<[() => Response, string]> = [
      [() => json({ error: 'UPSTREAM_DOWN' }, 503), 'UPSTREAM_DOWN'],
      [() => json({ error: 'NOT_FOUND' }, 404), 'NOT_FOUND'],
      [() => json({ error: 'BAD_QUESTION' }, 400), 'UPSTREAM_INVALID'],
      [() => json({ ...CRIBA.DESIGN, items: [{ ...CRIBA.DESIGN.items[0], provenance: 'verdict' }] }), 'UPSTREAM_INVALID'],
      [() => new Response('{'), 'UPSTREAM_INVALID'],
    ];
    for (const [cribaBody, expected] of cases) {
      const { client } = setup({ stored: TOKEN, cribaBody });
      expect(code(await client.criba('10.1/x', 'DESIGN', newRunId())), expected).toBe(expected);
    }
    expect(code(await setup({ stored: 'nope' }).client.criba('10.1/x', 'DESIGN', newRunId()))).toBe('UNPAIRED');
  });
});

describe('backend client: page text (OP4)', () => {
  it('OP4 D40 text() posts the visible blocks to the backend only, with the token and run id, and reads sizes back', async () => {
    const { client, calls } = setup({ stored: TOKEN });
    const run = newRunId();
    const page = { lang: 'en', blocks: [{ tag: 'h2' as const, level: 2, text: 'Methods' }, { tag: 'p' as const, level: null, text: 'We used regression.' }] };
    const result = await client.text('10.1234/op4.a1', page, run);
    expect(result.ok && result.value.sections.methods).toBe(812);
    expect(calls).toHaveLength(1);
    expect([calls[0]?.url, calls[0]?.init.method, calls[0]?.init.credentials]).toEqual([TEXT_URL, 'POST', 'omit']);
    expect(JSON.parse(String(calls[0]?.init.body))).toEqual({ doi: '10.1234/op4.a1', ...page });
    const headers = new Headers(calls[0]?.init.headers);
    expect([headers.get('X-BVG-Token'), headers.get('X-BVG-Run-Id'), headers.get('Content-Type')]).toEqual([TOKEN, run, 'application/json']);
  });

  it('OP4 D40 failures and answers that carry text or break the contract are codes', async () => {
    const page = { lang: null, blocks: [] };
    const cases: Array<[() => Response, string]> = [
      [() => json({ error: 'BODY_TOO_LARGE' }, 413), 'UPSTREAM_INVALID'],
      [() => json({ error: 'UNAUTHORIZED' }, 401), 'TOKEN_REJECTED'],
      [() => json({ ...SUMMARY, text: 'We used regression.' }), 'UPSTREAM_INVALID'],
      [() => new Response('{'), 'UPSTREAM_INVALID'],
    ];
    for (const [textBody, expected] of cases) {
      const { client } = setup({ stored: TOKEN, textBody });
      expect(code(await client.text('10.1/x', page, newRunId())), expected).toBe(expected);
    }
    expect(code(await setup({ stored: null }).client.text('10.1/x', page, newRunId()))).toBe('UNPAIRED');
    expect(code(await setup({ stored: TOKEN, off: true }).client.text('10.1/x', page, newRunId()))).toBe('BACKEND_OFF');
  });
});

describe('backend client: secrets', () => {
  it('BE1-SEC-01 the token never reaches a log entry or a result', async () => {
    const sink = createMemorySink();
    const log = createLogger(sink);
    const { client } = setup({ stored: TOKEN });
    const results = [
      await log.op(newRunId(), 'backend.check', () => client.check(newRunId())),
      await log.op(newRunId(), 'backend.pair', () => client.pair(TOKEN, newRunId())),
      await log.op(newRunId(), 'backend.pair', () => client.pair(OTHER, newRunId())),
      await log.op(newRunId(), 'backend.pair', () => client.pair(`${TOKEN}x`, newRunId())),
    ];
    const everything = JSON.stringify([results, await sink.list()]);
    expect(everything).not.toContain(TOKEN);
    expect(everything).not.toContain(OTHER);
    expect(await sink.list()).toHaveLength(4);
  });

  it('BE1-SEC-02 every request goes to the backend host and carries no credentials or body', async () => {
    const { client, calls } = setup({ stored: TOKEN });
    await client.check(newRunId());
    await client.pair(TOKEN, newRunId());
    for (const c of calls) {
      expect(new URL(c.url).host).toBe('127.0.0.1:8765');
      expect(c.init.credentials).toBe('omit');
      expect(c.init.body).toBeUndefined();
    }
  });
});
