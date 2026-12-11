import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import AxeBuilder from '@axe-core/playwright';
import type { BrowserContext, Page, Worker } from '@playwright/test';
import { expect, test } from './fixtures';

const read = (p: string) => JSON.parse(readFileSync(fileURLToPath(new URL(p, import.meta.url)), 'utf8'));
const CRIBA = read('../../fixtures/backend/criba-answers.json') as Record<string, Record<string, unknown>>;
const RESOLVED = read('../../fixtures/backend/resolved-plos.json') as { article: Record<string, unknown> };
const CHECKS = read('../../fixtures/backend/status-checks.json') as Record<string, { check: Record<string, unknown> }>;
const DOI = '10.1371/journal.pone.0230548';
const URL_ = `https://journals.plos.org/plosone/article?id=${DOI}`;
const TOKEN = 'a'.repeat(64);
const QUOTE = 'Patients received text reminders for twelve weeks and adherence was measured monthly.';

type Backend = {
  state: string;
  token: string;
  summary?: unknown;
  articles: Map<string, unknown>;
  statuses: Map<string, unknown>;
  cribas: Map<string, unknown>;
  forgotten: string[];
};

/** One paper page, and a backend that answers every panel call for it. */
function seed(sites: Map<string, string>, backend: Backend): void {
  sites.set(
    URL_,
    `<!doctype html><html lang="en"><head><meta name="citation_doi" content="${DOI}"><meta name="citation_title" content="Adherence trial"></head><body><article><h2>Methods</h2><p>${QUOTE}</p></article></body></html>`,
  );
  backend.state = 'on';
  backend.token = TOKEN;
  const section = (status: string, quote: string | null) => ({
    summaryEs: '[pendiente]',
    status,
    evidence: quote ? [{ quote, section: 'methods', start: 0, end: quote.length }] : [],
    rejected: [],
    numbersUnsupported: [],
    coverage: 'full',
  });
  backend.summary = {
    doi: DOI,
    pipelineVersion: 'stub-test',
    mainTopic: 'Recordatorios por SMS',
    prerequisiteTopics: [{ topic: 'Adherencia terapéutica', label: 'background_knowledge' }],
    sections: { methodology: section('verified', QUOTE), results: section('verified', QUOTE), conclusions: section('failed', null) },
    provider: 'stub',
    modelId: 'stub-1',
    promptHash: 'none',
    normaliserVersion: '1',
    createdAt: '2026-12-10T12:00:00Z',
    schemaVersion: 1,
  };
  backend.articles.set(DOI, { ...RESOLVED, article: { ...RESOLVED.article, doi: DOI, title: 'Adherence trial' } });
  backend.statuses.set(DOI, { ...CHECKS.none_found, check: { ...CHECKS.none_found?.check, doi: DOI } });
  const answer = (q: string, base = CRIBA.BUILDS_ON) => ({ ...base, question: q, doi: DOI });
  for (const q of ['FIELD', 'BUILDS_ON', 'CITED_BY', 'RELATED', 'CONNECTIONS']) backend.cribas.set(`${DOI}|${q}`, answer(q));
  backend.cribas.set(`${DOI}|SAMPLE`, answer('SAMPLE', CRIBA.DESIGN));
  backend.cribas.set(`${DOI}|CONTRIBUTION`, answer('CONTRIBUTION', CRIBA.GAP));
  backend.cribas.set(`${DOI}|ASSUMED`, answer('ASSUMED', CRIBA.ASSUMED));
  backend.cribas.set(`${DOI}|SECTIONS`, answer('SECTIONS', { ...CRIBA.BUILDS_ON, items: [
    { text: QUOTE, provenance: 'paper', key: 'methodology', quote: { section: 'methods', start: 0, end: QUOTE.length, text: QUOTE }, source: null },
    { text: 'Adherencia terapéutica', provenance: 'background', key: 'prerequisites', quote: null, source: null },
  ] }));
}

/** Pairs the extension, (re)loads the panel and opens the paper in another tab. */
async function openPaired(context: BrowserContext, serviceWorker: Worker, panel: Page, extensionId: string): Promise<void> {
  await serviceWorker.evaluate(async (token) => {
    const chrome = (globalThis as unknown as { chrome: { storage: { local: { set(items: object): Promise<void> } } } }).chrome;
    await chrome.storage.local.set({ backendToken: token });
  }, TOKEN);
  await panel.goto(`chrome-extension://${extensionId}/sidepanel.html`);
  await expect(panel.getByRole('status').first()).toHaveText('Conectado a BioVidGen en esta computadora.');
  const paper = await context.newPage();
  await paper.goto(URL_);
  await paper.bringToFront();
  await expect(panel.locator('#paper-title')).toHaveText('Adherence trial');
}

/** Uses every section of the panel once. */
async function useEverything(panel: Page): Promise<void> {
  await panel.getByRole('button', { name: 'Resumir' }).click();
  await expect(panel.getByRole('article', { name: 'Metodología' }).locator('blockquote')).toHaveText(QUOTE);
  // SYS-A11Y-03: quotes stay in the paper's language, so a screen reader switches voice for them.
  await expect(panel.getByRole('article', { name: 'Metodología' }).locator('blockquote')).toHaveAttribute('lang', 'en');
  const criba = panel.getByRole('region', { name: 'Criba: preguntas sobre el artículo' });
  await criba.getByLabel('Tu pregunta').fill('¿Cuántos pacientes participaron?');
  await criba.getByRole('button', { name: 'Preguntar' }).click();
  await expect(criba.getByRole('status').getByRole('heading')).toBeVisible();
  const map = panel.getByRole('region', { name: 'Mapa del artículo' });
  await map.getByRole('button', { name: 'Dibujar el mapa' }).click();
  await expect(map.getByRole('group', { name: /^Mapa: / })).toBeVisible();
  await map.locator('#map-section-methodology > summary').click(); // ADR-0015 section groups are checked open
  await map.locator('#map-section-prerequisites > summary').click();
  const quotes = await panel.locator('blockquote').all();
  expect(quotes.length).toBeGreaterThan(1); // the summary's, and the map's or criba's
  for (const q of quotes) await expect(q).toHaveAttribute('lang', 'en');
  await panel.getByRole('button', { name: 'Olvidar este artículo' }).click();
  await expect(panel.getByRole('region', { name: 'Olvidar este artículo' }).getByRole('status')).toHaveText('Listo: se borró lo guardado de este artículo.');
  await panel.locator('details.diagnostics > summary').click();
}

/** WCAG 2.1 A/AA rules; the catalog's bar is no serious or critical violation. */
async function axe(page: Page, label: string): Promise<void> {
  const { violations } = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa']).analyze();
  const blocking = violations.filter((v) => v.impact === 'serious' || v.impact === 'critical');
  const summary = violations.map((v) => `${v.impact} ${v.id}: ${v.nodes.map((n) => n.target.join(' ')).join(', ')}`);
  expect(blocking, `${label}\n${summary.join('\n')}`).toEqual([]);
}

test('SYS-A11Y-01 axe: the panel (pairing, and fully used) and the options page have no serious or critical WCAG 2.1 AA violation', async ({
  context,
  extensionId,
  serviceWorker,
  sites,
  backend,
}) => {
  // Two full axe scans plus every panel section: ~25 s on an idle machine, 50 s under load (2026-12-11). Time only.
  test.setTimeout(90_000);
  seed(sites, backend);

  const panel = await context.newPage();
  await panel.goto(`chrome-extension://${extensionId}/sidepanel.html`);
  await expect(panel.getByRole('button', { name: 'Copiar comando' })).toBeVisible();
  await axe(panel, 'panel, pairing');

  await openPaired(context, serviceWorker, panel, extensionId);
  await useEverything(panel);
  expect(backend.forgotten).toEqual([DOI]); // D46: the panel's Forget reaches the backend with this DOI only
  await axe(panel, 'panel, used');

  const options = await context.newPage();
  await options.goto(`chrome-extension://${extensionId}/options.html`);
  await expect(options.getByRole('table')).toBeVisible();
  await axe(options, 'options');
});

test('SYS-A11Y-02 keyboard only: status → summarise → quotes → export with Tab and Enter, no mouse', async ({
  context,
  extensionId,
  serviceWorker,
  sites,
  backend,
}) => {
  seed(sites, backend);
  const panel = await context.newPage();
  await openPaired(context, serviceWorker, panel, extensionId);
  await expect(panel.locator('.status-band')).toContainText('No se encontró retractación');

  /** Presses Tab until `target` has focus; fails if it is not reachable within `max` presses. */
  const tabTo = async (name: string, max = 80) => {
    const target = panel.getByRole('button', { name, exact: true });
    for (let i = 0; i < max; i++) {
      if (await target.evaluate((el) => el === document.activeElement)) return;
      await panel.keyboard.press('Tab');
    }
    throw new Error(`"${name}" not reachable by Tab`);
  };
  await panel.evaluate(() => (document.activeElement as HTMLElement | null)?.blur());
  await tabTo('Resumir');
  await panel.keyboard.press('Enter');
  const methods = panel.getByRole('article', { name: 'Metodología' });
  await expect(methods.locator('blockquote')).toHaveText(QUOTE);

  await panel.evaluate(() => {
    const w = window as unknown as { copied: string | null };
    w.copied = null;
    navigator.clipboard.writeText = async (text: string) => {
      w.copied = text;
    };
  });
  await expect(panel.getByRole('button', { name: 'Copiar hoja de lectura' })).toBeEnabled();
  await tabTo('Copiar hoja de lectura');
  await panel.keyboard.press('Enter');
  await expect.poll(() => panel.evaluate(() => (window as unknown as { copied: string | null }).copied)).toContain(QUOTE);
});

for (const width of [320, 240]) {
  test(`SYS-A11Y-06 ${width} px wide (${width === 320 ? 'narrowest panel' : '480 px panel at 200% zoom'}): no horizontal scroll and no clipped text`, async ({
    context,
    extensionId,
    serviceWorker,
    sites,
    backend,
  }) => {
    seed(sites, backend);
    const panel = await context.newPage();
    await panel.setViewportSize({ width, height: 900 });
    await openPaired(context, serviceWorker, panel, extensionId);
    await useEverything(panel);
    const problems = await panel.evaluate(() => {
      const out: string[] = [];
      const root = document.documentElement;
      if (root.scrollWidth > root.clientWidth + 1) out.push(`page scrolls sideways: ${root.scrollWidth} > ${root.clientWidth}`);
      for (const el of Array.from(document.querySelectorAll<HTMLElement>('body *'))) {
        const style = getComputedStyle(el);
        const clips = ['hidden', 'clip'].includes(style.overflowX) || style.textOverflow === 'ellipsis';
        if (clips && el.scrollWidth > el.clientWidth + 1 && el.textContent?.trim()) out.push(`${el.tagName.toLowerCase()}.${el.className}: text clipped`);
        const box = el.getBoundingClientRect();
        if (box.width > 0 && box.right > root.clientWidth + 1 && style.position !== 'fixed') out.push(`${el.tagName.toLowerCase()}.${el.className}: ends at ${Math.round(box.right)} px`);
      }
      return out;
    });
    expect(problems).toEqual([]);
  });
}
