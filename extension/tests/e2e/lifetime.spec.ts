import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { BACKEND_HOST } from '../../src/core/egress';
import { expect, test } from './fixtures';

const read = (p: string) => JSON.parse(readFileSync(fileURLToPath(new URL(p, import.meta.url)), 'utf8'));
const RESOLVED = read('../../fixtures/backend/resolved-plos.json') as { article: Record<string, unknown> };
const CHECKS = read('../../fixtures/backend/status-checks.json') as Record<string, { check: Record<string, unknown> }>;
const TOKEN = 'c'.repeat(64);
const QUOTE = 'Patients received text reminders for twelve weeks and adherence was measured monthly.';
const page = (doi: string, title: string) =>
  `<!doctype html><html lang="en"><head><meta name="citation_doi" content="${doi}"><meta name="citation_title" content="${title}"></head><body><article><h2>Methods</h2><p>${QUOTE}</p></article></body></html>`;

/**
 * Spike S4 as a regression test. Chrome stops an idle MV3 service worker after ~30 s. The panel,
 * not the worker, holds every backend call and receives the content script's messages, so a
 * stopped worker must change nothing: the call in flight finishes and the next page is detected.
 */
test('SYS-RES-21 a summary call in flight survives the service worker being stopped; detection keeps working after', async ({
  context,
  extensionId,
  serviceWorker,
  sites,
  backend,
}) => {
  const [a, b] = ['10.1371/journal.pone.0230548', '10.1371/journal.pone.0311771'];
  const urlA = `https://journals.plos.org/plosone/article?id=${a}`;
  const urlB = `https://journals.plos.org/plosone/article?id=${b}`;
  sites.set(urlA, page(a, 'Adherence trial'));
  sites.set(urlB, page(b, 'Second paper'));
  backend.state = 'on';
  backend.token = TOKEN;
  for (const doi of [a, b]) {
    backend.articles.set(doi, { ...RESOLVED, article: { ...RESOLVED.article, doi, title: null } });
    backend.statuses.set(doi, { ...CHECKS.none_found, check: { ...CHECKS.none_found?.check, doi } });
  }
  const verified = { summaryEs: '[pendiente]', status: 'verified', evidence: [{ quote: QUOTE, section: 'methods', start: 0, end: QUOTE.length }], rejected: [], numbersUnsupported: [], coverage: 'full' };
  backend.summary = {
    doi: a,
    pipelineVersion: 'stub-test',
    mainTopic: null,
    prerequisiteTopics: [],
    sections: { methodology: verified, results: verified, conclusions: verified },
    provider: 'stub',
    modelId: 'stub-1',
    promptHash: 'none',
    normaliserVersion: '1',
    createdAt: '2026-12-10T12:00:00Z',
    schemaVersion: 1,
  };
  // Hold the summary answer until the worker is gone; the fixture's handler answers afterwards.
  let release = () => {};
  const held = new Promise<void>((r) => (release = r));
  let arrived = () => {};
  const inFlight = new Promise<void>((r) => (arrived = r));
  await context.route(`http://${BACKEND_HOST}/api/v1/summary`, async (route) => {
    arrived();
    await held;
    await route.fallback();
  });

  await serviceWorker.evaluate(async (token) => {
    const chrome = (globalThis as unknown as { chrome: { storage: { local: { set(items: object): Promise<void> } } } }).chrome;
    await chrome.storage.local.set({ backendToken: token });
  }, TOKEN);
  const panel = await context.newPage();
  await panel.goto(`chrome-extension://${extensionId}/sidepanel.html`);
  const tab = await context.newPage();
  await tab.goto(urlA);
  await tab.bringToFront();
  await expect(panel.locator('#paper-title')).toHaveText('Adherence trial');

  await panel.getByRole('button', { name: 'Resumir' }).click();
  await inFlight;
  // Playwright's Worker 'close' event does not fire here, and ServiceWorker.stopAllWorkers does not reach
  // an extension worker; closing its CDP target does. Wait until the target is gone.
  const cdp = await context.newCDPSession(panel);
  const workers = async () => (await cdp.send('Target.getTargets')).targetInfos.filter((t) => t.type === 'service_worker' && t.url.includes(extensionId));
  const [sw] = await workers();
  expect(sw).toBeDefined();
  await cdp.send('Target.closeTarget', { targetId: sw?.targetId ?? '' });
  await expect.poll(async () => (await workers()).length).toBe(0);
  release();
  await expect(panel.getByRole('article', { name: 'Metodología' }).locator('blockquote')).toHaveText(QUOTE);

  await tab.goto(urlB);
  await expect(panel.locator('#paper-title')).toHaveText('Second paper');
});
