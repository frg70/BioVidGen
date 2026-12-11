import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { expect, test } from './fixtures';

const read = (p: string) => JSON.parse(readFileSync(fileURLToPath(new URL(p, import.meta.url)), 'utf8'));
const CRIBA = read('../../fixtures/backend/criba-answers.json') as Record<string, Record<string, unknown>>;
const DOI = '10.1371/journal.pone.0230548';
const URL_ = `https://journals.plos.org/plosone/article?id=${DOI}`;
const TOKEN = 'b'.repeat(64);
const HOSTILE = '<img src=x onerror=alert(1)>Insect ecology';

test('VW1 question box and Mapa: typed words reach the right graph question; the map draws counts and opens each list as text', async ({
  context,
  extensionId,
  serviceWorker,
  sites,
  backend,
  egress,
}) => {
  sites.set(URL_, `<!doctype html><html lang="en"><head><meta name="citation_doi" content="${DOI}"><meta name="citation_title" content="Adherence trial"></head><body><p>x</p></body></html>`);
  backend.state = 'on';
  backend.token = TOKEN;
  const answer = (q: string, items: unknown[] = (CRIBA.BUILDS_ON as { items: unknown[] }).items) => ({ ...CRIBA.BUILDS_ON, question: q, doi: DOI, items });
  backend.cribas.set(`${DOI}|SAMPLE`, { ...CRIBA.DESIGN, question: 'SAMPLE', doi: DOI });
  backend.cribas.set(`${DOI}|FIELD`, answer('FIELD', ['Life Sciences', HOSTILE].map((text) => ({ text, provenance: 'landscape', key: null, quote: null, source: null }))));
  for (const q of ['BUILDS_ON', 'CITED_BY']) backend.cribas.set(`${DOI}|${q}`, answer(q));
  for (const q of ['RELATED', 'CONNECTIONS']) backend.cribas.set(`${DOI}|${q}`, answer(q, []));
  backend.cribas.set(`${DOI}|CONTRIBUTION`, { ...CRIBA.GAP, question: 'CONTRIBUTION', doi: DOI });
  backend.cribas.set(`${DOI}|ASSUMED`, { ...CRIBA.ASSUMED, doi: DOI });
  const sentence = 'We conducted a randomised controlled trial.';
  backend.cribas.set(`${DOI}|SECTIONS`, answer('SECTIONS', [
    { text: sentence, provenance: 'paper', key: 'methodology', quote: { section: 'methods', start: 0, end: sentence.length, text: sentence }, source: null },
    { text: HOSTILE, provenance: 'background', key: 'prerequisites', quote: null, source: null },
  ]));
  const used = 'Few studies have tested reminders.';
  backend.cribas.set(`${DOI}|IDEAS_USED`, answer('IDEAS_USED', [
    { text: HOSTILE, provenance: 'background', key: 'idea:1', quote: { section: 'introduction', start: 0, end: used.length, text: used }, source: { openalexId: null, doi: '10.1000/two', year: 2015 } },
  ]));
  backend.cribas.set(`${DOI}|IDEAS_ADDED`, answer('IDEAS_ADDED', [
    { text: 'Los SMS mejoran la adherencia.', provenance: 'paper', key: 'idea:2', quote: { section: 'methods', start: 0, end: sentence.length, text: sentence }, source: null },
  ]));

  await serviceWorker.evaluate(async (token) => {
    const chrome = (globalThis as unknown as { chrome: { storage: { local: { set(items: object): Promise<void> } } } }).chrome;
    await chrome.storage.local.set({ backendToken: token });
  }, TOKEN);
  const panel = await context.newPage();
  await panel.goto(`chrome-extension://${extensionId}/sidepanel.html`);
  await expect(panel.getByRole('status')).toHaveText('Conectado a BioVidGen en esta computadora.');
  const paper = await context.newPage();
  await paper.goto(URL_);
  await paper.bringToFront();

  const criba = panel.getByRole('region', { name: 'Criba: preguntas sobre el artículo' });
  await criba.getByLabel('Tu pregunta').fill('¿Cuántos pacientes participaron?');
  await criba.getByRole('button', { name: 'Preguntar' }).click();
  await expect(criba.getByRole('status').getByRole('heading')).toHaveText('¿Con cuántos participantes?');

  const map = panel.getByRole('region', { name: 'Mapa del artículo' });
  await map.getByRole('button', { name: 'Dibujar el mapa' }).click();
  await expect(map.getByRole('group', { name: /^Mapa: / })).toBeVisible();
  await expect(map.getByRole('link', { name: 'Se apoya en 2' })).toBeVisible();
  await expect(map.getByRole('link', { name: 'Relacionados 0' })).toBeVisible();
  await expect(map.getByText(`Life Sciences › ${HOSTILE}`)).toBeVisible(); // text, not markup (SYS-SEC-20)
  await expect(map.locator('img')).toHaveCount(0);

  await map.getByRole('link', { name: 'Lo citan 2' }).click();
  const cited = map.locator('#map-CITED_BY');
  await expect(cited).toHaveAttribute('open', '');
  await expect(cited.getByRole('link', { name: '10.5555/w1' })).toBeVisible();

  // ADR-0015 sections: one group per section that has content, sentences as quotes, prerequisites labelled background.
  const methods = map.locator('#map-section-methodology');
  await methods.getByText('Metodología (1)').click();
  await expect(methods.locator('blockquote')).toHaveText(sentence);
  const prereq = map.locator('#map-section-prerequisites');
  await prereq.getByText('Conocimiento previo (1)').click();
  await expect(prereq).toContainText(HOSTILE); // text, not markup
  await expect(prereq).toContainText('Conocimiento previo, no del artículo');
  await expect(map.locator('#map-section-results')).toHaveCount(0);
  await expect(map.locator('#map-sections-ai')).toHaveCount(0);

  // KG2: background = the earlier ideas it uses, each with its sentence and earliest source; contribution = ideas it adds.
  const usedGroup = map.locator('#map-ideas-used');
  await usedGroup.getByText('Ideas previas que usa (1)').click();
  await expect(usedGroup).toContainText(HOSTILE); // text, not markup
  await expect(usedGroup.locator('blockquote')).toHaveText(used);
  await expect(usedGroup.getByRole('link', { name: '10.1000/two' })).toBeVisible();
  await expect(usedGroup).toContainText('(2015)');
  await expect(usedGroup).toContainText('Conocimiento previo, no del artículo');
  const addedGroup = map.locator('#map-ideas-added');
  await addedGroup.getByText('Ideas que aporta (1)').click();
  await expect(addedGroup).toContainText('Los SMS mejoran la adherencia.');
  await expect(addedGroup.locator('blockquote')).toHaveText(sentence);
  await expect(map.locator('#map-ideas-ai')).toHaveCount(0);
  await expect(map.locator('img')).toHaveCount(0);

  const criba_ = egress.filter((r) => new URL(r.url).pathname === '/api/v1/criba').map((r) => new URL(r.url).searchParams.get('q'));
  expect(criba_.slice(1).sort()).toEqual(['ASSUMED', 'BUILDS_ON', 'CITED_BY', 'CONNECTIONS', 'CONTRIBUTION', 'FIELD', 'IDEAS_ADDED', 'IDEAS_USED', 'RELATED', 'SECTIONS']);
});

test('VW1 Mapa without AI: no section or idea groups, and notes say the AI builds them (ADR-0015 question 3)', async ({
  context,
  extensionId,
  serviceWorker,
  sites,
  backend,
}) => {
  sites.set(URL_, `<!doctype html><html lang="en"><head><meta name="citation_doi" content="${DOI}"><meta name="citation_title" content="Adherence trial"></head><body><p>x</p></body></html>`);
  backend.state = 'on';
  backend.token = TOKEN;
  for (const q of ['FIELD', 'BUILDS_ON', 'CITED_BY', 'RELATED', 'CONNECTIONS', 'CONTRIBUTION', 'ASSUMED', 'SECTIONS', 'IDEAS_USED', 'IDEAS_ADDED']) {
    backend.cribas.set(`${DOI}|${q}`, { ...CRIBA.BUILDS_ON, question: q, doi: DOI, items: [] });
  }
  await serviceWorker.evaluate(async (token) => {
    const chrome = (globalThis as unknown as { chrome: { storage: { local: { set(items: object): Promise<void> } } } }).chrome;
    await chrome.storage.local.set({ backendToken: token });
  }, TOKEN);
  const panel = await context.newPage();
  await panel.goto(`chrome-extension://${extensionId}/sidepanel.html`);
  await expect(panel.getByRole('status')).toHaveText('Conectado a BioVidGen en esta computadora.');
  const paper = await context.newPage();
  await paper.goto(URL_);
  await paper.bringToFront();

  const map = panel.getByRole('region', { name: 'Mapa del artículo' });
  await map.getByRole('button', { name: 'Dibujar el mapa' }).click();
  await expect(map.locator('#map-sections-ai')).toHaveText(/la arma la IA/);
  await expect(map.locator('[id^="map-section-"]')).toHaveCount(0);
  await expect(map.locator('#map-ideas-ai')).toHaveText(/las lee la IA/);
  await expect(map.locator('#map-ideas-used')).toHaveCount(0);
});
