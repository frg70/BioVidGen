import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { expect, test } from './fixtures';

const read = (p: string) => JSON.parse(readFileSync(fileURLToPath(new URL(p, import.meta.url)), 'utf8'));
const CRIBA = read('../../fixtures/backend/criba-answers.json') as Record<string, Record<string, unknown>>;
const DOI = '10.1371/journal.pone.0230548';
const URL_ = `https://journals.plos.org/plosone/article?id=${DOI}`;
const TOKEN = 'c'.repeat(64);
const ASKED = '¿Por qué usaron un ensayo aleatorizado?';
const HOSTILE = '<img src=x onerror=alert(1)>Es conocimiento previo.';

for (const ai of [false, true]) {
  test(`KGQ-UNIT-09 free-form question box ${ai ? 'with' : 'without'} AI: the AI button shows only when the student turned AI on; the question goes in the body after the page text`, async ({
    context,
    extensionId,
    serviceWorker,
    sites,
    backend,
    egress,
  }) => {
    sites.set(URL_, `<!doctype html><html lang="en"><head><meta name="citation_doi" content="${DOI}"><meta name="citation_title" content="Adherence trial"></head><body><h2>Methods</h2><p>We conducted a randomised controlled trial in 342 patients.</p></body></html>`);
    backend.state = 'on';
    backend.token = TOKEN;
    const background = { text: HOSTILE, provenance: 'background', key: null, quote: null, source: null };
    backend.free = { ...CRIBA.DESIGN, question: 'FREE', doi: DOI, items: [...(CRIBA.DESIGN as { items: unknown[] }).items, background] };
    await serviceWorker.evaluate(
      async ([token, on]) => {
        const chrome = (globalThis as unknown as { chrome: { storage: { local: { set(items: object): Promise<void> } } } }).chrome;
        await chrome.storage.local.set({ backendToken: token, aiSummaries: on });
      },
      [TOKEN, ai] as const,
    );
    const panel = await context.newPage();
    await panel.goto(`chrome-extension://${extensionId}/sidepanel.html`);
    await expect(panel.getByRole('status').first()).toHaveText('Conectado a BioVidGen en esta computadora.');
    const paper = await context.newPage();
    await paper.goto(URL_);
    await paper.bringToFront();

    const criba = panel.getByRole('region', { name: 'Criba: preguntas sobre el artículo' });
    await expect(criba.getByLabel('Tu pregunta')).toBeVisible();
    const button = criba.getByRole('button', { name: 'Preguntar a la IA' });
    if (!ai) {
      await expect(button).toHaveCount(0);
      expect(backend.freeAsked).toEqual([]);
      return;
    }
    await criba.getByLabel('Tu pregunta').fill(ASKED);
    await button.click();
    const answer = criba.getByRole('status');
    await expect(answer.getByRole('heading')).toHaveText(`«${ASKED}»`);
    await expect(answer.getByText('randomized controlled trial')).toBeVisible();
    await expect(answer.getByText(HOSTILE)).toBeVisible(); // text, not markup (SYS-SEC-20)
    await expect(answer.locator('img')).toHaveCount(0);
    await expect(answer.getByText('Respuesta de tu modelo de IA', { exact: false })).toBeVisible();

    expect(backend.texts).toHaveLength(1); // the page text went first, so the graph is built from the full text
    expect(backend.freeAsked).toHaveLength(1);
    const sent = backend.freeAsked[0] as { url: string; body: unknown };
    expect(sent.body).toEqual({ question: ASKED });
    const url = new URL(sent.url);
    expect([url.host, url.searchParams.get('doi'), url.searchParams.get('ai')]).toEqual(['127.0.0.1:8765', DOI, '1']);
    expect(egress.every((r) => !decodeURIComponent(r.url).includes(ASKED))).toBe(true); // never in a URL
  });
}
