import { useEffect, useState } from 'preact/hooks';
import { browser } from 'wxt/browser';
import type { Article } from '../../src/contracts/article';
import type { Summary as SummaryData } from '../../src/contracts/pipeline';
import type { StatusResult } from '../../src/contracts/status-check';
import { t, type MessageKey } from '../../src/core/i18n';
import type { Result } from '../../src/core/result';
import { exportSheet } from '../../src/workspace/export';

/** What the summary area may do. Null while unpaired. */
export interface Summarise {
  /** Sends the detected page's visible text for a summary (OP5 → OP5V). Codes: backend, messaging, NOT_THIS_PAGE. */
  run(doi: string): Promise<Result<SummaryData, string>>;
  /** OP3 article (null when OpenAlex has none) and the latest OP12 check (null when it failed), for the export. */
  sources(doi: string): Promise<{ article: Article | null; status: StatusResult | null }>;
  /** OP13-OBS-01: one log entry per export, with the template and the outcome. */
  exported(outcome: 'clipboard' | 'download' | 'NO_STATUS'): void;
}

const SLOTS = ['methodology', 'results', 'conclusions'] as const;

/** VW1 summary area (P0 skeleton): each slot with its status and the verbatim quotes OP5V found in the paper. */
export function Summary({ doi, pageTitle, summarise }: { doi: string; pageTitle: string | null; summarise: Summarise }) {
  const [result, setResult] = useState<Awaited<ReturnType<Summarise['run']>> | 'running' | null>(null);
  const run = () => {
    setResult('running');
    void summarise.run(doi).then(setResult);
  };
  return (
    <section class="card" aria-labelledby="summary-title">
      <h3 id="summary-title">{t('summaryTitle')}</h3>
      <p class="card-intro">{t('summaryIntro')}</p>
      <div class="actions">
        <button class="primary" type="button" onClick={run} disabled={result === 'running'} aria-busy={result === 'running'}>
          {t('summaryRun')}
        </button>
      </div>
      <div role="status" aria-live="polite">
        {result === 'running' ? <p>{t('summaryRunning')}</p> : null}
        {result !== null && result !== 'running' && !result.ok ? (
          <p>{t(result.code === 'NOT_THIS_PAGE' ? 'summaryNotThisPage' : 'summaryUnavailable')}</p>
        ) : null}
      </div>
      {result !== null && result !== 'running' && result.ok && result.value.provider === 'stub' ? (
        <p class="note">
          {t('summaryNoKey')}{' '}
          <button type="button" class="link" onClick={() => void browser.runtime.openOptionsPage()}>
            {t('summaryOpenOptions')}
          </button>
        </p>
      ) : null}
      {result !== null && result !== 'running' && result.ok ? <Topics summary={result.value} /> : null}
      {result !== null && result !== 'running' && result.ok
        ? SLOTS.map((slot) => {
            const s = result.value.sections[slot];
            if (!s) return null;
            return (
              <article class="slot" key={slot} aria-labelledby={`summary-${slot}`}>
                <h4 id={`summary-${slot}`}>{t(`summarySlot_${slot}` as MessageKey)}</h4>
                <p>
                  <span class="badge" data-status={s.status}>
                    {t(`summaryStatus_${s.status}` as MessageKey)}
                  </span>
                </p>
                <p>{s.summaryEs}</p>
                {s.evidence.map((e, i) => (
                  <blockquote key={i}>
                    {e.quote}
                  </blockquote>
                ))}
              </article>
            );
          })
        : null}
      {result !== null && result !== 'running' && result.ok ? <Export doi={doi} pageTitle={pageTitle} summary={result.value} actions={summarise} /> : null}
    </section>
  );
}

/** OP5 call 1: main topic and prerequisites. Prerequisites are background knowledge, labelled so (rule 10). */
function Topics({ summary }: { summary: SummaryData }) {
  if (!summary.mainTopic && !summary.prerequisiteTopics.length) return null;
  return (
    <div class="slot">
      {summary.mainTopic ? (
        <p>
          <strong>{t('summaryTopic')}:</strong> {summary.mainTopic}
        </p>
      ) : null}
      {summary.prerequisiteTopics.length ? (
        <>
          <h4 id="summary-prerequisites">{t('summaryPrerequisites')}</h4>
          <ul aria-labelledby="summary-prerequisites">
            {summary.prerequisiteTopics.map((p) => (
              <li key={p.topic}>{p.topic}</li>
            ))}
          </ul>
        </>
      ) : null}
    </div>
  );
}

/** OP13: the appraisal sheet as Markdown, to the clipboard on the click itself (OP13-SEC-04), else as a download. */
function Export({ doi, pageTitle, summary, actions }: { doi: string; pageTitle: string | null; summary: SummaryData; actions: Summarise }) {
  const [sources, setSources] = useState<Awaited<ReturnType<Summarise['sources']>> | null>(null);
  const [unverified, setUnverified] = useState(false);
  const [said, setSaid] = useState<MessageKey | null>(null);
  useEffect(() => {
    let current = true;
    void actions.sources(doi).then((s) => current && setSources(s)); // ready before the click, so the write keeps the gesture
    return () => {
      current = false;
    };
  }, [doi, actions]);

  const copy = () => {
    const sheet = exportSheet({ doi, pageTitle, article: sources?.article ?? null, status: sources?.status ?? null, summary }, t, { includeUnverified: unverified });
    if (!sheet.ok) {
      actions.exported('NO_STATUS');
      setSaid('exportNoStatus');
      void actions.sources(doi).then(setSources); // OP12 runs again; the next click exports
      return;
    }
    navigator.clipboard.writeText(sheet.value).then(
      () => {
        actions.exported('clipboard');
        setSaid('exportCopied');
      },
      () => {
        const a = document.createElement('a');
        a.href = URL.createObjectURL(new Blob([sheet.value], { type: 'text/markdown;charset=utf-8' }));
        a.download = `biovidgen-${doi.replace(/[^\w.-]+/g, '_')}.md`;
        a.click();
        URL.revokeObjectURL(a.href);
        actions.exported('download');
        setSaid('exportDownloaded');
      },
    );
  };
  return (
    <div class="slot">
      <label>
        <input type="checkbox" checked={unverified} onChange={(e) => setUnverified(e.currentTarget.checked)} />
        {t('exportIncludeUnverified')}
      </label>
      <div class="actions">
        <button type="button" onClick={copy} disabled={sources === null}>
          {t('exportCopy')}
        </button>
      </div>
      <p role="status" aria-live="polite">
        {said ? t(said) : null}
      </p>
    </div>
  );
}
