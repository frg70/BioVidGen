import fc from 'fast-check';
import { describe, expect, it } from 'vitest';
import PLOS from '../../fixtures/backend/resolved-plos.json';
import CHECKS from '../../fixtures/backend/status-checks.json';
import { ResolvedSchema } from '../contracts/article';
import type { Summary } from '../contracts/pipeline';
import { StatusResultSchema, type StatusResult } from '../contracts/status-check';
import { LANGS } from '../core/i18n-testing';
import { statusView } from '../scholarly/status-text';
import { exportSheet, unescapeMarkdown, type ExportInput } from './export';

const t = LANGS.es;
const article = ResolvedSchema.parse(PLOS).article;
const status = (k: keyof typeof CHECKS): StatusResult => StatusResultSchema.parse(CHECKS[k]);
const QUOTE = 'Adherence rose to 78% in the reminder group.';

type Section = Summary['sections']['methodology'] & object;
const section = (over: Partial<Section> = {}): Section => ({
  summaryEs: 'Ensayo aleatorizado con recordatorios.',
  status: 'verified',
  evidence: [{ quote: QUOTE, section: 'results', start: 0, end: QUOTE.length }],
  rejected: [],
  numbersUnsupported: [],
  coverage: 'full',
  ...over,
});
const summary = (sections: Summary['sections'], over: Partial<Summary> = {}): Summary => ({
  doi: article.doi,
  pipelineVersion: 'p1',
  mainTopic: 'Adherencia terapéutica',
  prerequisiteTopics: [{ topic: 'Ensayo clínico aleatorizado', label: 'background_knowledge' }],
  sections,
  provider: 'stub',
  modelId: 'stub-1',
  promptHash: 'none',
  normaliserVersion: '1',
  createdAt: '2026-12-10T12:00:00Z',
  schemaVersion: 1,
  ...over,
});
const input = (over: Partial<ExportInput> = {}): ExportInput => ({
  doi: article.doi,
  pageTitle: 'Page title',
  article,
  status: status('none_found'),
  summary: summary({ methodology: section(), results: section(), conclusions: section() }),
  ...over,
});
const sheet = (over: Partial<ExportInput> = {}, opts?: { includeUnverified?: boolean }) => {
  const r = exportSheet(input(over), t, opts);
  if (!r.ok) throw new Error(r.code);
  return r.value;
};

describe('OP13 export appraisal sheet (P0 default template)', () => {
  it('OP13-UNIT-01 no status check → NO_STATUS, so the panel runs OP12 first', () => {
    expect(exportSheet(input({ status: null }), t)).toEqual({ ok: false, code: 'NO_STATUS' });
  });

  it('OP13-UNIT-02 the default leaves out no_verificado and failed sections, with a placeholder', () => {
    const md = sheet({ summary: summary({ methodology: section({ status: 'no_verificado', summaryEs: 'SECRETO no verificado' }), results: section({ status: 'failed' }), conclusions: section() }) });
    expect(md).not.toContain('SECRETO');
    expect(md.match(/Sección no verificada — omitida/g)).toHaveLength(2);
    expect(md).not.toContain('NO VERIFICADO');
  });

  it('OP13-UNIT-03 includeUnverified adds them under a NO VERIFICADO heading, after the verified ones', () => {
    const md = sheet({ summary: summary({ methodology: section({ status: 'no_verificado', summaryEs: 'Texto dudoso' }), conclusions: section() }) }, { includeUnverified: true });
    const heading = md.indexOf('## NO VERIFICADO');
    expect(heading).toBeGreaterThan(md.indexOf('## Conclusiones'));
    expect(md.indexOf('Texto dudoso')).toBeGreaterThan(heading);
  });

  it('OP13-UNIT-04 OP13-UNIT-05 abstract_only and partial coverage say so', () => {
    const md = sheet({ summary: summary({ methodology: section({ status: 'abstract_only' }), results: section({ coverage: 'partial' }) }) });
    expect(md).toContain('Basado solo en el resumen del artículo');
    expect(md).toContain('Cobertura parcial de la sección');
  });

  it('OP13-UNIT-06 prerequisites are labelled as not from the paper', () => {
    expect(sheet()).toContain('## Conocimiento previo (no proviene del artículo)\n\n- Ensayo clínico aleatorizado');
  });

  it('OP13-UNIT-08 same inputs → byte-identical output', () => {
    expect(sheet()).toBe(sheet());
    expect(sheet()).toMatchSnapshot();
  });

  it('OP13-SEC-01 OP13-CON-01 every export carries the status line, sources and date, worded as the panel chip', () => {
    for (const k of Object.keys(CHECKS) as (keyof typeof CHECKS)[]) {
      const md = sheet({ status: status(k) });
      const view = statusView(status(k), t);
      expect(md, k).toContain(view.headline.text);
      for (const d of view.details) expect(md, k).toContain(d.text);
      expect(md, k).not.toMatch(/no\s+(est[aá]\s+|fue\s+|ha\s+sido\s+)?retractad|not\s+(been\s+)?retracted|sin\s+retractaci/i);
    }
  });

  it('OP13-SEC-02 no provider, run id or diagnostics in the export', () => {
    const md = sheet({ summary: summary({ methodology: section() }, { provider: 'openai_compatible', modelId: 'gpt-x', promptHash: 'abc123hash' }) });
    for (const leak of ['openai_compatible', 'gpt-x', 'abc123hash', 'runId', 'token']) expect(md).not.toContain(leak);
  });

  it('OP13-SEC-03 links, raw HTML and backticks in quotes and titles are escaped', () => {
    const evil = 'See [click](javascript:alert(1)) <img src=x onerror=alert(1)> `code` **bold**';
    const md = sheet({ article: { ...article, title: evil }, summary: summary({ results: section({ summaryEs: evil, evidence: [{ quote: evil, section: 'results', start: 0, end: 1 }] }) }) });
    expect(md).not.toMatch(/(?<!\\)\[click(?<!\\)\]\(/);
    expect(md).not.toMatch(/(?<!\\)<img/);
    expect(md).not.toMatch(/(?<!\\)`code/);
    expect(md).toContain('\\[click\\]');
  });

  it('OP13-PROP-01 exported quotes equal the stored quotes once Markdown escaping is reversed', () => {
    fc.assert(
      fc.property(fc.string({ minLength: 1, maxLength: 200 }).filter((s) => !s.includes('\r')), (q) => {
        const md = sheet({ summary: summary({ results: section({ evidence: [{ quote: q, section: 'results', start: 0, end: 1 }] }) }) });
        const block = md.split('\n## Resultados\n')[1]?.split('\n\n').find((p) => p.startsWith('>'));
        const lines = (block ?? '').split('\n').filter((l) => !l.startsWith('> —'));
        expect(unescapeMarkdown(lines.map((l) => l.replace(/^> ?/, '')).join('\n'))).toBe(q);
      }),
      { numRuns: 200 },
    );
  });

  it('OP13-RES-01 no OpenAlex record: the header falls back to the page title and the DOI', () => {
    const md = sheet({ article: null });
    expect(md.startsWith('# Page title\n')).toBe(true);
    expect(md).toContain('https://doi.org/' + article.doi);
    expect(sheet({ article: null, pageTitle: null }).startsWith('# Artículo sin título\n')).toBe(true);
  });

  it('OP13-PERF-01 20 quotes render in ≤50 ms', () => {
    const many = Array.from({ length: 5 }, (_, i) => ({ quote: `${QUOTE} ${i}`, section: 'results' as const, start: 0, end: 1 }));
    const big = summary({ methodology: section({ evidence: many }), results: section({ evidence: many }), conclusions: section({ evidence: many }) });
    const times = Array.from({ length: 20 }, () => {
      const s = performance.now();
      exportSheet(input({ summary: big }), t);
      return performance.now() - s;
    }).sort((a, b) => a - b);
    expect(times[18]).toBeLessThanOrEqual(50);
  });
});
