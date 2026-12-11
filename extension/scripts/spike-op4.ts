/**
 * OP4 spike H1/H2 (dev only, live network). Opens each paper of `<dir>/sample.json` (written by
 * `backend/scripts/spike_op4.py pick`) in headless Chromium, through doi.org and on PMC, and runs the extension's own
 * reader (`src/text/extract.ts`) on the loaded page. Writes `<dir>/dom/<key>.json`; `spike_op4.py score` scores them.
 *
 *   npx tsx scripts/spike-op4.ts <dir outside the repo>
 *
 * Pages hold full text: keep `<dir>` outside the repo (fixtures rule).
 */
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { chromium } from '@playwright/test';
import { build } from 'esbuild';

type Paper = { doi: string; pmcid: string; publisher: string };

const dir = process.argv[2];
if (!dir) throw new Error('usage: npx tsx scripts/spike-op4.ts <dir>');
const sample = JSON.parse(readFileSync(join(dir, 'sample.json'), 'utf8')) as Paper[];
mkdirSync(join(dir, 'dom'), { recursive: true });

const entry = fileURLToPath(new URL('../src/text/extract.ts', import.meta.url));
const bundle = await build({ entryPoints: [entry], bundle: true, format: 'iife', globalName: 'BVG', write: false, logLevel: 'warning' });
const script = bundle.outputFiles[0]?.text ?? '';

const browser = await chromium.launch({ channel: 'chromium' });
const context = await browser.newContext({ locale: 'es-MX' });
const routes = (p: Paper) => [
  { key: `${p.pmcid}-publisher`, route: 'publisher', url: `https://doi.org/${p.doi}` },
  { key: `${p.pmcid}-pmc`, route: 'pmc', url: `https://pmc.ncbi.nlm.nih.gov/articles/${p.pmcid}/` },
];
for (const paper of sample) {
  for (const { key, route, url } of routes(paper)) {
    if (existsSync(join(dir, 'dom', `${key}.json`))) continue; // resume
    const page = await context.newPage();
    const out: Record<string, unknown> = { ...paper, route, url };
    try {
      const response = await page.goto(url, { waitUntil: 'load', timeout: 60_000 });
      await page.waitForTimeout(2_000); // late scripts that build the article
      out.status = response?.status() ?? null;
      out.finalUrl = page.url();
      out.title = await page.title();
      await page.addScriptTag({ content: script });
      const got = await page.evaluate(() => {
        const started = performance.now();
        const text = (globalThis as unknown as { BVG: { readPageText(d: Document): unknown } }).BVG.readPageText(document);
        return { ms: performance.now() - started, nodes: document.getElementsByTagName('*').length, text };
      });
      Object.assign(out, got);
    } catch (e) {
      out.error = String(e).slice(0, 300);
    }
    writeFileSync(join(dir, 'dom', `${key}.json`), JSON.stringify(out));
    console.log(key, out.error ? `error ${String(out.error).slice(0, 80)}` : `${String(out.status)} ${Math.round(Number(out.ms))} ms`);
    await page.close();
  }
}
await browser.close();
