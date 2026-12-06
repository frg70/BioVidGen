import fc from 'fast-check';
import { describe, expect, it } from 'vitest';
import CHECKS from '../../fixtures/backend/status-checks.json';
import en from '../../public/_locales/en/messages.json';
import es from '../../public/_locales/es/messages.json';
import { NATURES, StatusResultSchema, type StatusResult } from '../contracts/status-check';
import { z } from 'zod';
import { createT } from '../core/i18n';
import { statusView, type Translate } from './status-text';

type Messages = Record<string, { message: string; placeholders?: Record<string, { content: string }> }>;

/** chrome.i18n.getMessage, enough for tests: $NAME$ → its placeholder → $n → the nth substitution. */
function translator(messages: Messages): Translate {
  return createT((key, subs) => {
    const entry = messages[key];
    if (!entry) return '';
    const list = subs === undefined ? [] : Array.isArray(subs) ? subs : [subs];
    return entry.message.replace(/\$([A-Za-z_]+)\$/g, (_, name: string) =>
      (entry.placeholders?.[name]?.content ?? '').replace(/\$(\d)/g, (__, i: string) => list[Number(i) - 1] ?? ''),
    );
  });
}
const LANGS = { es: translator(es as Messages), en: translator(en as Messages) };
const FORBIDDEN = /no\s+(est[aá]\s+|fue\s+|ha\s+sido\s+)?retractad|not\s+(been\s+)?retracted|sin\s+retractaci/i;
const texts = (r: StatusResult, t: Translate) => {
  const v = statusView(r, t);
  return [v.headline, ...v.details].map((l) => l.text);
};

const day = fc.integer({ min: 0, max: 20_000 }).map((n) => new Date(Date.UTC(1990, 0, 1) + n * 86_400_000).toISOString());
const doi = fc.constantFrom('10.1234/a', '10.1016/s0140-6736(97)11096-0', '10.1101/2024.01.22.576596');
const notice = fc.record({
  nature: fc.constantFrom(...NATURES.filter((n) => n !== 'none_found')),
  crossrefType: fc.option(fc.constantFrom('retraction', 'err', 'erratum', 'withdrawal'), { nil: null }),
  date: fc.option(day.map((d) => d.slice(0, 10)), { nil: null }),
  source: fc.constantFrom('publisher', 'retraction-watch', 'crossref', 'openalex'),
  noticeDoi: fc.option(doi, { nil: null }),
});
const result = fc
  .record({
    nature: fc.constantFrom(...NATURES),
    answered: fc.constantFrom([true, true], [true, false], [false, true]),
    notices: fc.array(notice, { maxLength: 4 }),
    isPreprint: fc.boolean(),
    published: fc.option(doi, { nil: null }),
    newVersion: fc.option(doi, { nil: null }),
    noticeOf: fc.option(fc.record({ doi, nature: fc.constantFrom(...NATURES.filter((n) => n !== 'none_found')) }), { nil: null }),
    checkedAt: day,
    stale: fc.boolean(),
    changedSince: fc.option(day, { nil: null }),
  })
  .map((x) =>
    StatusResultSchema.parse({
      check: {
        doi: '10.1234/a',
        checkedAt: x.checkedAt,
        retractionNature: x.nature,
        notices: x.notices,
        isPreprint: x.isPreprint,
        publishedVersionDoi: x.published,
        newVersionDoi: x.newVersion,
        noticeOf: x.noticeOf,
        sources: [
          { name: 'openalex', ok: x.answered[0] },
          { name: 'crossref', ok: x.answered[1] },
        ],
        completeness: x.answered[0] && x.answered[1] ? 'both_sources' : x.answered[0] ? 'openalex_only' : 'crossref_only',
        schemaVersion: 1,
      },
      stale: x.stale,
      saved: true,
      changedSince: x.changedSince,
    }),
  );

describe('OP12 wording', () => {
  it('OP12-PROP-01 no rendering says "not retracted"; none_found names every source that answered, and the date', () => {
    fc.assert(
      fc.property(result, (r) => {
        for (const t of Object.values(LANGS)) {
          for (const line of texts(r, t)) expect(line).not.toMatch(FORBIDDEN);
          const headline = statusView(r, t).headline.text;
          if (r.check.retractionNature === 'none_found' && !r.check.noticeOf) {
            for (const s of r.check.sources) expect(headline.includes(s.name === 'openalex' ? 'OpenAlex' : 'Crossref')).toBe(s.ok);
            expect(headline).toContain(r.check.checkedAt.slice(0, 10));
          }
        }
      }),
      { numRuns: 500 },
    );
    for (const [lang, messages] of Object.entries({ es, en })) {
      for (const [key, value] of Object.entries(messages)) expect(value.message, `${lang}.${key}`).not.toMatch(FORBIDDEN);
    }
  });

  it('OP12-CON-01 every backend example parses and renders; one snapshot per nature', () => {
    for (const [name, body] of Object.entries(CHECKS)) {
      const parsed = StatusResultSchema.safeParse(body);
      expect(parsed.success, name).toBe(true);
      if (parsed.success) expect(statusView(parsed.data, LANGS.es), name).toMatchSnapshot(name);
    }
    expect(new Set(Object.values(CHECKS).map((c) => c.check.retractionNature))).toEqual(new Set(NATURES));
  });

  it('OP12-TYPE-01 the contract has no not_retracted value and always lists both sources', () => {
    const schema = JSON.stringify(z.toJSONSchema(StatusResultSchema));
    expect(schema).not.toContain('not_retracted');
    expect([...NATURES]).toEqual(['none_found', 'retraction', 'withdrawal', 'expression_of_concern', 'unclassified', 'reinstatement', 'correction']);
    const one = StatusResultSchema.parse(CHECKS.none_found);
    expect(StatusResultSchema.safeParse({ ...one, check: { ...one.check, sources: [one.check.sources[0]] } }).success).toBe(false);
  });

  it('OP12-UNIT-12 a notice page says what it is a notice of, with the original DOI', () => {
    const v = statusView(StatusResultSchema.parse(CHECKS.notice), LANGS.es);
    expect(v.headline).toEqual({ text: 'Esta es una nota de retractación sobre otro artículo:', doi: '10.1016/s0140-6736(97)11096-0' });
    expect(v.severity).toBe('info');
  });

  it('OP12-UNIT-11 OP12-UNIT-10 OP12-UNIT-13 withdrawal, replacement and preprint lines', () => {
    expect(statusView(StatusResultSchema.parse(CHECKS.withdrawal), LANGS.es).headline.text).toBe('Este artículo fue retirado.');
    const replaced = statusView(StatusResultSchema.parse(CHECKS.replaced), LANGS.es);
    expect(replaced.details).toContainEqual({ text: 'Existe una versión nueva:', doi: '10.9/new' });
    const preprint = statusView(StatusResultSchema.parse(CHECKS.preprint), LANGS.es);
    expect(preprint.details.map((l) => l.text)).toContain('Es un preprint: una versión difundida antes de la revisión por pares.');
    expect(preprint.details).toContainEqual({ text: 'Versión publicada relacionada:', doi: '10.1007/s12035-026-06127-w' });
    expect(preprint.details.map((l) => l.text)).toContain('OpenAlex no respondió sobre este DOI: el resultado viene solo de la otra fuente.');
  });

  it('OP12-UNIT-25 OP12-UNIT-26 "changed since" and unclassified notices are said, never hidden', () => {
    const changed = statusView(StatusResultSchema.parse(CHECKS.changed), LANGS.es);
    expect(changed.details.map((l) => l.text)).toContain('Cambió desde tu consulta del 2026-11-01.');
    const unknown = statusView(StatusResultSchema.parse(CHECKS.unclassified), LANGS.es);
    expect(unknown.severity).toBe('alert');
    expect(unknown.details[0]?.text).toBe('Aviso no clasificado (err) · 2020-01-01 · la editorial, vía Crossref');
  });
});
