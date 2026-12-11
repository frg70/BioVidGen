import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import AxeBuilder from '@axe-core/playwright';
import type { Page } from '@playwright/test';
import { expect, test } from './fixtures';

const read = (p: string) => JSON.parse(readFileSync(fileURLToPath(new URL(p, import.meta.url)), 'utf8'));
const CRIBA = read('../../fixtures/backend/criba-answers.json') as Record<string, Record<string, unknown>>;
const RESOLVED = read('../../fixtures/backend/resolved-plos.json') as { article: Record<string, unknown> };
const CHECKS = read('../../fixtures/backend/status-checks.json') as Record<string, { check: Record<string, unknown> }>;
const DOI = '10.1371/journal.pone.0230548';
const URL_ = `https://journals.plos.org/plosone/article?id=${DOI}`;
const TOKEN = 'a'.repeat(64);
const QUOTE = 'Patients received text reminders for twelve weeks and adherence was measured monthly.';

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
  sites.set(
    URL_,
    `<!doctype html><html lang="en"><head><meta name="citation_doi" content="${DOI}"><meta name="citation_title" content="Adherence trial"></head><body><article><h2>Methods</h2><p>${QUOTE}</p></article></body></html>`,
  );
  backend.state = 'on';
  backend.token = TOKEN;

  // 1. Not paired yet: the pairing card.
  const panel = await context.newPage();
  await panel.goto(`chrome-extension://${extensionId}/sidepanel.html`);
  await expect(panel.getByRole('button', { name: 'Copiar comando' })).toBeVisible();
  await axe(panel, 'panel, pairing');

  // 2. Paired, with every section used once.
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
    mainTopic: null,
    prerequisiteTopics: [],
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
  await serviceWorker.evaluate(async (token) => {
    const chrome = (globalThis as unknown as { chrome: { storage: { local: { set(items: object): Promise<void> } } } }).chrome;
    await chrome.storage.local.set({ backendToken: token });
  }, TOKEN);
  await panel.reload();
  await expect(panel.getByRole('status').first()).toHaveText('Conectado a BioVidGen en esta computadora.');
  const paper = await context.newPage();
  await paper.goto(URL_);
  await paper.bringToFront();

  await panel.getByRole('button', { name: 'Resumir' }).click();
  await expect(panel.getByRole('article', { name: 'Metodología' }).locator('blockquote')).toHaveText(QUOTE);
  const criba = panel.getByRole('region', { name: 'Criba: preguntas sobre el artículo' });
  await criba.getByLabel('Tu pregunta').fill('¿Cuántos pacientes participaron?');
  await criba.getByRole('button', { name: 'Preguntar' }).click();
  await expect(criba.getByRole('status').getByRole('heading')).toBeVisible();
  const map = panel.getByRole('region', { name: 'Mapa del artículo' });
  await map.getByRole('button', { name: 'Dibujar el mapa' }).click();
  await expect(map.getByRole('group', { name: /^Mapa: / })).toBeVisible();
  await panel.locator('details.diagnostics > summary').click();
  await axe(panel, 'panel, used');

  // 3. Options page.
  const options = await context.newPage();
  await options.goto(`chrome-extension://${extensionId}/options.html`);
  await expect(options.getByRole('table')).toBeVisible();
  await axe(options, 'options');
});
