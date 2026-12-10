import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import type { BrowserContext, Page, Worker } from '@playwright/test';
import { BACKEND_HOST } from '../../src/core/egress';
import { FIXTURE_HOST, expect, syntheticArticles, test } from './fixtures';

/** OP3 in the panel: the backend's answer (recorded from the real backend, extension/fixtures/backend) as a header. */
const TOKEN = 'e'.repeat(64);
const PAGES = fileURLToPath(new URL('../../fixtures/pages/', import.meta.url));
const LABELS = JSON.parse(readFileSync(`${PAGES}labels.json`, 'utf8')) as Record<string, { url: string; expected: { doi: string } }>;
const RESOLVED = JSON.parse(readFileSync(fileURLToPath(new URL('../../fixtures/backend/resolved-plos.json', import.meta.url)), 'utf8')) as {
  article: Record<string, unknown>;
};

const answerFor = (doi: string, changes: Record<string, unknown> = {}) => ({ ...RESOLVED, article: { ...RESOLVED.article, doi, ...changes } });

async function paired(serviceWorker: Worker): Promise<void> {
  await serviceWorker.evaluate(async (token) => {
    const chrome = (globalThis as unknown as { chrome: { storage: { local: { set(items: object): Promise<void> } } } }).chrome;
    await chrome.storage.local.set({ backendToken: token });
  }, TOKEN);
}

async function openPanel(context: BrowserContext, extensionId: string): Promise<Page> {
  const panel = await context.newPage();
  await panel.goto(`chrome-extension://${extensionId}/sidepanel.html`);
  await expect(panel.getByRole('status')).toHaveText('Conectado a BioVidGen en esta computadora.');
  return panel;
}

async function openPaper(context: BrowserContext, url: string): Promise<Page> {
  const paper = await context.newPage();
  await paper.goto(url);
  await paper.bringToFront(); // the panel page stands in for the side panel: the paper's tab must be active
  return paper;
}

test('OP3-E2E-01 OP3-SEC-01 a detected paper gets its OpenAlex header; the backend is sent the DOI and nothing else', async ({
  context,
  extensionId,
  serviceWorker,
  sites,
  backend,
  egress,
}) => {
  const { url } = LABELS.plos as { url: string };
  const doi = LABELS.plos?.expected.doi as string;
  sites.set(url, readFileSync(`${PAGES}plos.html`, 'utf8'));
  backend.state = 'on';
  backend.token = TOKEN;
  backend.articles.set(doi, answerFor(doi));
  await paired(serviceWorker);
  const panel = await openPanel(context, extensionId);
  await openPaper(context, url);

  const value = (label: string) => panel.locator(`dt:text-is("${label}") + dd`);
  await expect(value('Autores')).toContainText('Caspar A. Hallmann; Martin Sorg');
  await expect(value('Revista')).toHaveText('PLoS ONE');
  await expect(value('Año')).toHaveText('2017');
  await expect(value('Tipo')).toHaveText('Artículo');
  await expect(value('Palabras clave')).toContainText('flying insects');
  await expect(panel.getByText('Datos de OpenAlex.')).toBeVisible();

  const toBackend = egress.filter((r) => new URL(r.url).host === BACKEND_HOST).map((r) => `${r.method} ${new URL(r.url).pathname}${new URL(r.url).search}`);
  expect([...new Set(toBackend)].sort()).toEqual([
    `GET /api/v1/article?doi=${encodeURIComponent(doi)}`,
    'GET /api/v1/status',
    `GET /api/v1/status-check?doi=${encodeURIComponent(doi)}`,
    'GET /health',
  ]);
  expect(egress.filter((r) => new URL(r.url).host === BACKEND_HOST).every((r) => !r.postData)).toBe(true);
});

test('OP3-UNIT-06 a preprint OpenAlex answers with its journal article: the panel says whose details these are, and shows no type', async ({
  context,
  extensionId,
  serviceWorker,
  pages,
  backend,
}) => {
  const [article] = syntheticArticles(1);
  if (!article) throw new Error('no fixture');
  pages.set(article.path, article.html);
  backend.state = 'on';
  backend.token = TOKEN;
  backend.articles.set('10.1101/2024.01.22.576596', answerFor('10.1101/2024.01.22.576596', { matchedDoi: '10.1007/s12035-026-06127-w', type: 'preprint' }));
  await paired(serviceWorker);
  const panel = await openPanel(context, extensionId);
  await openPaper(context, `https://${FIXTURE_HOST}${article.path}`);
  const field = panel.getByLabel('¿Conoces el DOI? Escríbelo o pégalo aquí');
  await field.fill('10.1101/2024.01.22.576596');
  await field.press('Enter');
  await expect(panel.getByText(/OpenAlex identifica este DOI con otro registro, 10\.1007\/s12035-026-06127-w/)).toBeVisible();
  await expect(panel.locator('dt:text-is("Tipo")')).toHaveCount(0);
});

test('OP3-SEC-02 OP3-UNIT-12 a typed DOI: hostile OpenAlex text stays text, and an unknown DOI is explained', async ({ context, extensionId, serviceWorker, pages, backend }) => {
  const [article] = syntheticArticles(1);
  if (!article) throw new Error('no fixture');
  pages.set(article.path, article.html);
  backend.state = 'on';
  backend.token = TOKEN;
  backend.articles.set('10.1234/hostile', answerFor('10.1234/hostile', { title: '<img src=x onerror="document.title=1">Título real' }));
  await paired(serviceWorker);
  const panel = await openPanel(context, extensionId);
  await openPaper(context, `https://${FIXTURE_HOST}${article.path}`);

  const field = panel.getByLabel('¿Conoces el DOI? Escríbelo o pégalo aquí');
  await field.fill('10.1234/hostile');
  await field.press('Enter');
  await expect(panel.getByText('<img src=x onerror="document.title=1">Título real', { exact: true })).toBeVisible();
  await expect(panel.locator('img')).toHaveCount(0);
  await expect(panel.getByText('todavía no se ha comprobado')).toHaveCount(0); // the lookup is the check now

  await panel.getByRole('button', { name: 'Cambiar DOI' }).click();
  await field.fill('10.1234/unknown');
  await field.press('Enter');
  await expect(panel.getByText('OpenAlex no tiene este DOI. Revisa que esté bien escrito.')).toBeVisible();
});

const CHECKS = JSON.parse(readFileSync(fileURLToPath(new URL('../../fixtures/backend/status-checks.json', import.meta.url)), 'utf8')) as Record<
  string,
  { check: Record<string, unknown> }
>;
const checkFor = (name: string, doi: string) => ({ ...CHECKS[name], check: { ...CHECKS[name]?.check, doi } });

test('OP12-E2E-02 OP12-A11Y-01 a retracted paper: the panel says so in text with an icon, with sources and dates; a notice page links the original', async ({
  context,
  extensionId,
  serviceWorker,
  pages,
  backend,
  egress,
}) => {
  const [article] = syntheticArticles(1);
  if (!article) throw new Error('no fixture');
  pages.set(article.path, article.html);
  backend.state = 'on';
  backend.token = TOKEN;
  const retracted = '10.1016/s0140-6736(97)11096-0';
  backend.statuses.set(retracted, checkFor('retraction', retracted));
  backend.statuses.set('10.1016/s0140-6736(10)60175-4', checkFor('notice', '10.1016/s0140-6736(10)60175-4'));
  await paired(serviceWorker);
  const panel = await openPanel(context, extensionId);
  await openPaper(context, `https://${FIXTURE_HOST}${article.path}`);
  const field = panel.getByLabel('¿Conoces el DOI? Escríbelo o pégalo aquí');
  await field.fill(retracted);
  await field.press('Enter');

  const status = panel.getByRole('region', { name: 'Estado del artículo' });
  await expect(status.locator('strong')).toHaveText('Este artículo fue retractado.');
  await expect(status.locator('[aria-hidden="true"]')).toHaveText('⚠');
  await expect(status.getByText('Retractación · 2010-02-06 · Retraction Watch, vía Crossref')).toBeVisible();
  await expect(status.getByText(/Comprobado en OpenAlex y Crossref el \d{4}-\d{2}-\d{2}\./)).toBeVisible();
  await expect(status.locator('script, img, iframe')).toHaveCount(0);
  // Keyboard: the notice links are reachable and nothing in the chip traps focus.
  await status.getByRole('link').first().focus();
  await panel.keyboard.press('Tab');
  await expect(status.getByRole('link').nth(1)).toBeFocused();

  await panel.getByRole('button', { name: 'Cambiar DOI' }).click();
  await field.fill('10.1016/s0140-6736(10)60175-4');
  await field.press('Enter');
  await expect(status.locator('strong')).toContainText('Esta es una nota de retractación sobre otro artículo:');
  await expect(status.getByRole('link', { name: retracted })).toHaveAttribute('href', `https://doi.org/${retracted}`);

  const sent = egress.filter((r) => new URL(r.url).pathname === '/api/v1/status-check').map((r) => new URL(r.url).searchParams.get('doi'));
  expect([...new Set(sent)]).toEqual([retracted, '10.1016/s0140-6736(10)60175-4']);
});

test('OP12-RES-03 when nothing could be checked the panel says so, never a clean-looking line', async ({ context, extensionId, serviceWorker, pages, backend }) => {
  const [article] = syntheticArticles(1);
  if (!article) throw new Error('no fixture');
  pages.set(article.path, article.html);
  backend.state = 'on';
  backend.token = TOKEN;
  await paired(serviceWorker);
  const panel = await openPanel(context, extensionId);
  await openPaper(context, `https://${FIXTURE_HOST}${article.path}`);
  const field = panel.getByLabel('¿Conoces el DOI? Escríbelo o pégalo aquí');
  await field.fill('10.1234/down');
  await field.press('Enter');
  const status = panel.getByRole('region', { name: 'Estado del artículo' });
  await expect(status.getByText('No se pudo comprobar si hay retractaciones o avisos. Inténtalo más tarde.')).toBeVisible();
  await expect(status.getByText(/No se encontró retractación/)).toHaveCount(0);
});

const CRIBA = JSON.parse(readFileSync(fileURLToPath(new URL('../../fixtures/backend/criba-answers.json', import.meta.url)), 'utf8')) as Record<
  string,
  Record<string, unknown>
>;

test('KG1-E2E-01 KG1-A11Y-01 criba: nothing is asked until the student picks a question; each answer says where it comes from', async ({
  context,
  extensionId,
  serviceWorker,
  pages,
  backend,
  egress,
}) => {
  const [article] = syntheticArticles(1);
  if (!article) throw new Error('no fixture');
  pages.set(article.path, article.html);
  backend.state = 'on';
  backend.token = TOKEN;
  const doi = '10.1234/kg.a1';
  for (const q of ['DESIGN', 'ASSUMED', 'COI']) backend.cribas.set(`${doi}|${q}`, { ...CRIBA[q === 'COI' ? 'COI_NOT_FOUND' : q], doi });
  backend.cribas.set(`${doi}|ABBREVIATION`, { ...CRIBA.ABBREVIATION, doi });
  await paired(serviceWorker);
  const panel = await openPanel(context, extensionId);
  await openPaper(context, `https://${FIXTURE_HOST}${article.path}`);
  const field = panel.getByLabel('¿Conoces el DOI? Escríbelo o pégalo aquí');
  await field.fill(doi);
  await field.press('Enter');

  const criba = panel.getByRole('region', { name: 'Criba: preguntas sobre el artículo' });
  await expect(criba).toBeVisible();
  const asked = () => egress.filter((r) => new URL(r.url).pathname === '/api/v1/criba').map((r) => new URL(r.url).searchParams.get('q'));
  expect(asked()).toEqual([]);

  const answer = criba.getByRole('status');
  await criba.getByRole('button', { name: '¿Qué tipo de estudio es?' }).click();
  await expect(answer.getByRole('heading')).toHaveText('¿Qué tipo de estudio es?');
  await expect(answer.getByText('randomized controlled trial')).toBeVisible();
  await expect(answer.getByText('Del artículo, resumen')).toBeVisible();
  await expect(answer.locator('blockquote')).toContainText('We conducted a randomised controlled trial');

  await criba.getByRole('button', { name: '¿Qué conocimientos previos asume?' }).click();
  await expect(answer.getByText('Conocimiento previo, no del artículo').first()).toBeVisible();
  await expect(answer.getByText(/Panorama \(OpenAlex\)/).first()).toBeVisible();

  await criba.getByRole('button', { name: '¿Declaran conflictos de interés?' }).focus();
  await panel.keyboard.press('Enter');
  await expect(answer.getByText('No se encontró en el texto disponible.')).toBeVisible();

  await criba.getByLabel('Sigla o término').fill('HbA1c');
  await criba.getByRole('button', { name: '¿Qué significa?' }).click();
  await expect(answer.getByText('No se define en el artículo.')).toBeVisible();

  await expect(criba.locator('script, img, iframe')).toHaveCount(0);
  expect(asked()).toEqual(['DESIGN', 'ASSUMED', 'COI', 'ABBREVIATION']);
  const sent = egress.filter((r) => new URL(r.url).pathname === '/api/v1/criba');
  expect(sent.every((r) => !r.postData && new URL(r.url).searchParams.get('doi') === doi)).toBe(true);
});
