import type { Nature, Notice, NoticeNature, StatusResult } from '../contracts/status-check';
import type { MessageKey } from '../core/i18n';

/**
 * OP12 wording (plan §4, delta D38): what the panel says about a StatusResult. Rule 6: never "no retractado" or
 * "not retracted"; when nothing is found, the sentence names the sources that answered and the date (OP12-PROP-01).
 * Strings are reviewed by the physician before release (OP12-HUM-01).
 */
export type Translate = (key: MessageKey, subs?: string | string[]) => string;

/** One line. `doi`, when present, is shown after the text as a link to doi.org. Everything renders as text (rule 3). */
export interface StatusLine {
  text: string;
  doi?: string;
}
export interface StatusView {
  severity: 'alert' | 'info';
  headline: StatusLine;
  details: StatusLine[];
}

const HEADLINE: Record<Exclude<Nature, 'none_found'>, MessageKey> = {
  retraction: 'statusRetraction',
  withdrawal: 'statusWithdrawal',
  expression_of_concern: 'statusConcern',
  unclassified: 'statusUnclassified',
  reinstatement: 'statusReinstatement',
  correction: 'statusCorrection',
};
const NOUN: Record<NoticeNature, MessageKey> = {
  retraction: 'notice_retraction',
  withdrawal: 'notice_withdrawal',
  expression_of_concern: 'notice_expression_of_concern',
  unclassified: 'notice_unclassified',
  reinstatement: 'notice_reinstatement',
  correction: 'notice_correction',
};
const SOURCE: Record<Notice['source'], MessageKey> = {
  publisher: 'noticeSource_publisher',
  'retraction-watch': 'noticeSource_retraction_watch',
  crossref: 'noticeSource_crossref',
  openalex: 'noticeSource_openalex',
};
const NAMES = { openalex: 'OpenAlex', crossref: 'Crossref' } as const;
const ALERT: ReadonlySet<Nature> = new Set(['retraction', 'withdrawal', 'expression_of_concern', 'unclassified']);

const day = (iso: string) => iso.slice(0, 10);
const capital = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);

function noticeLine(n: Notice, t: Translate): StatusLine {
  const kind = capital(t(NOUN[n.nature])) + (n.nature === 'unclassified' && n.crossrefType ? ` (${n.crossrefType})` : '');
  const text = t('statusNotice', [kind, n.date ?? t('statusNoDate'), t(SOURCE[n.source])]);
  return n.noticeDoi ? { text, doi: n.noticeDoi } : { text };
}

export function statusView(result: StatusResult, t: Translate): StatusView {
  const { check: c, stale, changedSince } = result;
  const answered = c.sources.filter((s) => s.ok).map((s) => NAMES[s.name]);
  const sources = answered.length === 2 ? t('statusBothSources') : answered.join(''); // the contract guarantees one
  const checked = day(c.checkedAt);

  let headline: StatusLine;
  if (c.noticeOf) headline = { text: t('statusIsNotice', t(NOUN[c.noticeOf.nature])), doi: c.noticeOf.doi };
  else if (c.retractionNature === 'none_found') headline = { text: t('statusNoneFound', [sources, checked]) };
  else headline = { text: t(HEADLINE[c.retractionNature]) };

  const details = c.notices.map((n) => noticeLine(n, t));
  if (c.isPreprint) details.push({ text: t('statusPreprint') });
  if (c.publishedVersionDoi) details.push({ text: t('statusPublishedVersion'), doi: c.publishedVersionDoi });
  if (c.newVersionDoi) details.push({ text: t('statusNewVersion'), doi: c.newVersionDoi });
  if (changedSince) details.push({ text: t('statusChangedSince', day(changedSince)) });
  if (c.retractionNature !== 'none_found' || c.noticeOf) details.push({ text: t('statusCheckedIn', [sources, checked]) });
  const silent = c.sources.find((s) => !s.ok);
  if (silent) details.push({ text: t('statusPartial', NAMES[silent.name]) });
  if (stale) details.push({ text: t('statusStale', checked) });
  return { severity: ALERT.has(c.retractionNature) ? 'alert' : 'info', headline, details };
}
