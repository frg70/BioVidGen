import { useState } from 'preact/hooks';
import type { Summary as SummaryData } from '../../src/contracts/pipeline';
import { t, type MessageKey } from '../../src/core/i18n';
import type { Result } from '../../src/core/result';

/** Sends the detected page's visible text for a summary (OP5 → OP5V). Null while unpaired. */
export type Summarise = (doi: string) => Promise<Result<SummaryData, string>>; // codes: backend, messaging, NOT_THIS_PAGE

const SLOTS = ['methodology', 'results', 'conclusions'] as const;

/** VW1 summary area (P0 skeleton): each slot with its status and the verbatim quotes OP5V found in the paper. */
export function Summary({ doi, summarise }: { doi: string; summarise: Summarise }) {
  const [result, setResult] = useState<Awaited<ReturnType<Summarise>> | 'running' | null>(null);
  const run = () => {
    setResult('running');
    void summarise(doi).then(setResult);
  };
  return (
    <section aria-labelledby="summary-title">
      <h3 id="summary-title">{t('summaryTitle')}</h3>
      <button type="button" onClick={run} disabled={result === 'running'}>
        {t('summaryRun')}
      </button>
      <div role="status" aria-live="polite">
        {result === 'running' ? <p>{t('summaryRunning')}</p> : null}
        {result !== null && result !== 'running' && !result.ok ? (
          <p>{t(result.code === 'NOT_THIS_PAGE' ? 'summaryNotThisPage' : 'summaryUnavailable')}</p>
        ) : null}
      </div>
      {result !== null && result !== 'running' && result.ok
        ? SLOTS.map((slot) => {
            const s = result.value.sections[slot];
            if (!s) return null;
            return (
              <article key={slot} aria-labelledby={`summary-${slot}`}>
                <h4 id={`summary-${slot}`}>{t(`summarySlot_${slot}` as MessageKey)}</h4>
                <p>
                  <small>{t(`summaryStatus_${s.status}` as MessageKey)}</small>
                </p>
                <p>{s.summaryEs}</p>
                {s.evidence.map((e, i) => (
                  <blockquote key={i}>{e.quote}</blockquote>
                ))}
              </article>
            );
          })
        : null}
    </section>
  );
}
