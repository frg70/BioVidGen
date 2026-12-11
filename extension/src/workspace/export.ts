import type { Article } from '../contracts/article';
import type { Summary } from '../contracts/pipeline';
import type { StatusResult } from '../contracts/status-check';
import type { MessageKey } from '../core/i18n';
import { err, ok, type Result } from '../core/result';
import { statusView, type StatusLine, type Translate } from '../scholarly/status-text';

/** What one export reads: the panel's latest Summary, OP3 Article (null when OpenAlex has none) and OP12 check. */
export interface ExportInput {
  doi: string;
  pageTitle: string | null;
  article: Article | null;
  status: StatusResult | null;
  summary: Summary;
}

const SLOTS = ['methodology', 'results', 'conclusions'] as const;
const SHOWN = new Set(['verified', 'abstract_only']);

// Characters that can start Markdown syntax anywhere (links, HTML, code, emphasis, tables, entities), and at a line
// start (headings, lists, rules, quotes). Escaped with a backslash, which CommonMark allows before any punctuation.
const INLINE = /[\\`*_[\]<>&|!~]/g;
const LINE_START = /^(\s*)([#+=>-]|\d+(?=[.)]))/gm;

/** Markdown text that renders as the literal string: no link, HTML, code or heading can come from page or model text. */
export function escapeMarkdown(s: string): string {
  return s.replace(INLINE, '\\$&').replace(LINE_START, '$1\\$2');
}

/** The inverse of escapeMarkdown (OP13-PROP-01). */
export function unescapeMarkdown(s: string): string {
  return s.replace(/\\([\\`*_[\]<>&|!~#+=\-\d])/g, '$1');
}

const line = (l: StatusLine) => escapeMarkdown(l.text) + (l.doi ? ` https://doi.org/${encodeURI(l.doi)}` : '');
const quote = (q: string) => escapeMarkdown(q).split('\n').map((l) => `> ${l}`).join('\n');

/**
 * OP13 P0 default template (D42: a string builder, no template library): Markdown for the student's appraisal sheet.
 * Pure and deterministic. Unverified sections stay out unless asked for; the status line is always there (OP13-SEC-01).
 */
export function exportSheet(input: ExportInput, t: Translate, opts: { includeUnverified?: boolean } = {}): Result<string, 'NO_STATUS'> {
  if (input.status === null) return err('NO_STATUS');
  const { article, summary } = input;
  const title = article?.title ?? input.pageTitle ?? t('exportUntitled');
  const byline = [article?.authors.map((a) => a.name).join(', '), article?.journal, article?.year?.toString()].filter(Boolean).join(' · ');
  const view = statusView(input.status, t);

  const out = [`# ${escapeMarkdown(title)}`, ''];
  if (byline) out.push(escapeMarkdown(byline), '');
  out.push(`DOI: https://doi.org/${encodeURI(input.doi)}`, '', `## ${t('exportStatusHeading')}`, '', line(view.headline));
  if (view.details.length) out.push('', ...view.details.map((d) => `- ${line(d)}`));
  if (summary.mainTopic) out.push('', `${t('exportTopic')}: ${escapeMarkdown(summary.mainTopic)}`);

  const hidden: (typeof SLOTS)[number][] = [];
  for (const slot of SLOTS) {
    const s = summary.sections[slot];
    if (!s) continue;
    out.push('', `## ${t(`summarySlot_${slot}`)}`, '');
    if (SHOWN.has(s.status)) out.push(...body(s, t));
    else {
      out.push(`_${t('exportOmitted')}_`);
      hidden.push(slot);
    }
  }
  if (opts.includeUnverified && hidden.length) {
    out.push('', `## ${t('exportUnverified')}`);
    for (const slot of hidden) {
      const s = summary.sections[slot];
      if (s) out.push('', `### ${t(`summarySlot_${slot}`)}`, '', ...body(s, t));
    }
  }
  if (summary.prerequisiteTopics.length) {
    out.push('', `## ${t('exportPrerequisites')}`, '', ...summary.prerequisiteTopics.map((p) => `- ${escapeMarkdown(p.topic)}`));
  }
  out.push('', '---', '', `_${t('exportFooter')}_`, '');
  return ok(out.join('\n'));
}

function body(s: NonNullable<Summary['sections']['methodology']>, t: Translate): string[] {
  const lines: string[] = [];
  if (s.status === 'abstract_only') lines.push(`_${t('exportAbstractOnly')}_`, '');
  if (s.coverage === 'partial') lines.push(`_${t('exportPartial')}_`, '');
  lines.push(escapeMarkdown(s.summaryEs));
  for (const e of s.evidence) lines.push('', quote(e.quote), `> — ${t(`cribaSection_${e.section}` as MessageKey)}`);
  return lines;
}
