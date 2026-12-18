/**
 * P0 exit check (dev only, live network, real local backend): one paper per publisher flows from detection to export
 * in the built extension. Needs `npm run build` and `uv run biovidgen` running with this build's extension id allowed
 * (the id comes from the absolute path of `.output/chrome-mv3`). Pairs with the token file; never prints it.
 *
 *   npx tsx scripts/p0-exit.ts <dir outside the repo> [--ai]
 *
 * `--ai` turns on "Resúmenes con IA (experimental)" (ADR-0008): the backend then summarises with its provider and
 * key, if it has one; else the P0 stub answers and the row says so. It also asks one free-form criba question with
 * "Preguntar a la IA" (ADR-0013) and writes the shown answer next to the export.
 *
 * `--shots` also saves a screenshot of the article and of the panel (420 px wide, like the side panel) at each step,
 * draws the Mapa, and runs the first paper only: a walkthrough of how the tool is used.
 *
 * Exports hold quotes from the papers: keep `<dir>` outside the repo.
 */
import { mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { chromium } from '@playwright/test';

const PAPERS = [
  { publisher: 'PLOS ONE', doi: '10.1371/journal.pone.0311771' },
  { publisher: 'Frontiers', doi: '10.3389/fpubh.2024.1383743' },
  { publisher: 'BMC', doi: '10.1186/s12889-024-20729-w' },
];

const FREE_QUESTION = '¿Qué variables ajustaron en el análisis y por qué?';
const dir = process.argv[2];
const ai = process.argv.includes('--ai');
const shots = process.argv.includes('--shots');
if (!dir) throw new Error('usage: npx tsx scripts/p0-exit.ts <dir>');
mkdirSync(dir, { recursive: true });
const extension = fileURLToPath(new URL('../.output/chrome-mv3', import.meta.url));
const dataDir = process.env.BIOVIDGEN_DATA_DIR ?? join(process.env.LOCALAPPDATA ?? '', 'BioVidGen');
const token = readFileSync(join(dataDir, 'token'), 'ascii').trim();

const context = await chromium.launchPersistentContext('', {
  channel: 'chromium',
  headless: !shots, // a walkthrough is shown on screen
  locale: 'es-MX',
  args: [`--disable-extensions-except=${extension}`, `--load-extension=${extension}`, '--lang=es'],
});
const worker = context.serviceWorkers()[0] ?? (await context.waitForEvent('serviceworker'));
const extensionId = new URL(worker.url()).host;
await worker.evaluate(async (t: { token: string; ai: boolean }) => {
  const chrome = (globalThis as unknown as { chrome: { storage: { local: { set(items: object): Promise<void> } } } }).chrome;
  await chrome.storage.local.set({ backendToken: t.token, aiSummaries: t.ai });
}, { token, ai });

console.log(`extension id ${extensionId}`);
const results: Record<string, unknown>[] = [];
for (const p of shots ? PAPERS.slice(0, 1) : PAPERS) {
  const started = Date.now();
  const row: Record<string, unknown> = { ...p };
  const panel = await context.newPage();
  await panel.setViewportSize({ width: 420, height: 900 });
  let step = 0;
  const shot = async (what: string) => {
    if (shots) await panel.screenshot({ path: join(dir, `${++step}-${what}.png`), fullPage: true });
  };
  try {
    await panel.goto(`chrome-extension://${extensionId}/sidepanel.html`);
    await panel.getByText('Conectado a BioVidGen en esta computadora.').waitFor({ timeout: 15_000 });
    const page = await context.newPage();
    await page.goto(`https://doi.org/${p.doi}`, { waitUntil: 'load', timeout: 60_000 });
    row.finalUrl = page.url();
    await page.bringToFront();
    if (shots) await page.screenshot({ path: join(dir, '0-article.png') });

    // detection → header
    await panel.locator('#paper-title').waitFor({ timeout: 20_000 });
    await panel.getByText(p.doi, { exact: true }).first().waitFor({ timeout: 20_000 });
    await panel.locator('.paper dl:not(.ids)').first().waitFor({ timeout: 30_000 });
    row.detected = true;
    row.title = (await panel.locator('#paper-title').textContent())?.trim();
    // status
    await panel.locator('.status-band strong, .status-band p:not([aria-busy])').first().waitFor({ timeout: 30_000 });
    row.status = (await panel.locator('.status-band').innerText()).replace(/\s+/g, ' ').trim();
    await shot('detected');
    // Resumir → sections (OP4 → OP5 stub → OP5V)
    await panel.getByRole('button', { name: 'Resumir' }).click();
    await panel.locator('article.slot').or(panel.getByText(/No se pudo resumir|Solo se resume/)).first().waitFor({ timeout: ai ? 600_000 : 90_000 });
    row.stub = (await panel.getByText(/^Resumen sin IA/).count()) > 0;
    const slots = (await panel.evaluate(
      '[...document.querySelectorAll("article.slot")].map((el) => ({ slot: el.querySelector("h4")?.textContent, status: el.querySelector(".badge")?.textContent, quotes: el.querySelectorAll("blockquote").length }))',
    )) as unknown[];
    row.sections = slots;
    await shot('summary');
    // export
    // Strings, not functions: tsx wraps named functions in a __name helper the page does not have.
    await panel.evaluate('navigator.clipboard.writeText = (text) => { window.copied = text; return Promise.resolve(); }');
    const exportButton = panel.getByRole('button', { name: 'Copiar hoja de lectura' });
    await exportButton.waitFor({ timeout: 30_000 });
    // The panel's CSP forbids waitForFunction (it evals); poll instead.
    await until(async () => (await exportButton.count()) > 0 && (await exportButton.isEnabled()), 30_000);
    await exportButton.click();
    await until(async () => (await panel.evaluate('typeof window.copied')) === 'string', 15_000);
    const sheet = (await panel.evaluate('window.copied')) as string;
    const name = p.doi.replace(/[^\w.-]+/g, '_');
    writeFileSync(join(dir, `${name}.md`), sheet);
    row.export = { bytes: sheet.length, hasStatus: sheet.includes('## Estado de publicación'), quotes: (sheet.match(/^> (?!—)/gm) ?? []).length };
    if (ai) {
      // ADR-0013: one free-form question, end to end (page text → graph → evidence pack → model → check → panel).
      const criba = panel.getByRole('region', { name: 'Criba: preguntas sobre el artículo' });
      await criba.getByLabel('Tu pregunta').fill(FREE_QUESTION);
      const asked = Date.now();
      await criba.getByRole('button', { name: 'Preguntar a la IA' }).click();
      const shown = criba.getByRole('status');
      await until(async () => (await shown.getByText(/^Respuesta de tu modelo de IA|^No se pudo consultar/).count()) > 0, 600_000);
      const sources = await shown.locator('li small').allInnerTexts();
      row.free = {
        seconds: Math.round((Date.now() - asked) / 100) / 10,
        answered: (await shown.getByText(/^No se pudo consultar/).count()) === 0,
        claims: sources.length,
        fromPaper: sources.filter((x) => x.includes('Del artículo')).length,
        background: sources.filter((x) => x.includes('Conocimiento previo')).length,
      };
      writeFileSync(join(dir, `${name}-free.txt`), await shown.innerText());
      await shot('question');
    }
    if (shots) {
      const map = panel.getByRole('region', { name: 'Mapa del artículo' });
      await map.getByRole('button', { name: 'Dibujar el mapa' }).click();
      await map.getByRole('group', { name: /^Mapa: / }).waitFor({ timeout: 60_000 });
      await shot('map');
    }
    row.ok = true;
    if (!shots) await page.close();
  } catch (e) {
    row.ok = false;
    row.error = String(e).split('\n')[0];
    await panel.screenshot({ path: join(dir, `${p.doi.replace(/[^\w.-]+/g, '_')}-fail.png`), fullPage: true }).catch(() => undefined);
  }
  row.seconds = Math.round((Date.now() - started) / 100) / 10;
  results.push(row);
  console.log(JSON.stringify(row));
  if (!shots) await panel.close();
}
if (shots) await new Promise((done) => context.on("close", done)); // the walkthrough stays open until its window is closed
else await context.close();
writeFileSync(join(dir, 'p0-exit.json'), JSON.stringify(results, null, 2));
console.log(`${results.filter((r) => r.ok).length}/${results.length} papers went from detection to export`);

async function until(check: () => Promise<boolean>, ms: number): Promise<void> {
  const end = Date.now() + ms;
  while (!(await check())) {
    if (Date.now() > end) throw new Error(`timed out after ${ms} ms`);
    await new Promise((r) => setTimeout(r, 100));
  }
}
