import { useContext, useEffect, useRef, useState } from 'preact/hooks';
import { browser } from 'wxt/browser';
import { AI_SUMMARIES_KEY } from '../../src/backend/client';
import type { ArticleCode } from '../../src/backend/client';
import type { CribaAnswer, CribaItem, CribaQuestion } from '../../src/contracts/criba';
import { t, type MessageKey } from '../../src/core/i18n';
import type { Result } from '../../src/core/result';
import { routeQuestion } from '../../src/summary/route-question';
import { PaperLang, Quote } from './quote';

/** Asks one criba question about a DOI through the backend (KG1); FREE sends `arg`, the typed question, to the
 * student's model (ADR-0013). Null while the backend is not paired. */
export type Ask = (doi: string, question: CribaQuestion | 'FREE', arg?: string) => Promise<Result<CribaAnswer, ArticleCode>>;

/** Questions with no argument, in the order a journal club reads a paper. Asked only when the student clicks. */
const ASKED: CribaQuestion[] = ['DESIGN', 'SAMPLE', 'STATISTICS', 'AIM', 'GAP', 'CONTRIBUTION', 'LIMITATIONS', 'COI', 'ASSUMED'];
// The relation questions (FIELD, BUILDS_ON, CITED_BY, RELATED, CONNECTIONS) are drawn in the Mapa card; typed
// questions still reach them through routeQuestion.
const LANDSCAPE: CribaQuestion[] = ['FIELD', 'BUILDS_ON', 'CITED_BY', 'RELATED', 'CONNECTIONS'];
export const question = (q: CribaQuestion) => t(`cribaQ_${q}` as MessageKey);
const section = (s: string) => t(`cribaSection_${s}` as MessageKey);

function Source({ item }: { item: CribaItem }) {
  if (item.provenance === 'background') return <>{t('cribaBackground')}</>;
  if (item.provenance === 'landscape') {
    const parts = [item.source?.year ? String(item.source.year) : null, item.source?.doi ?? null].filter(Boolean);
    return <>{[t('cribaLandscape'), ...parts].join(' · ')}</>;
  }
  return <>{item.quote ? t('cribaFromPaper', section(item.quote.section)) : t('cribaFromPaper', '')}</>;
}

export function Answer({ answer }: { answer: CribaAnswer }) {
  const lang = useContext(PaperLang) ?? undefined;
  const notDefined = answer.question === 'ABBREVIATION' && answer.notFound && answer.items.length > 0;
  return (
    <>
      {answer.textSource === 'abstract_only' ? <p>{t('cribaAbstractOnly')}</p> : null}
      {answer.landscape === 'unavailable' && (LANDSCAPE as readonly string[]).includes(answer.question) ? <p>{t('cribaLandscapeDown')}</p> : null}
      {notDefined ? <p>{t('cribaNotDefined')}</p> : answer.notFound ? <p>{t('cribaNotFound')}</p> : null}
      <ul>
        {answer.items.map((item, i) => (
          <li key={i}>
            <span lang={item.quote?.text === item.text ? lang : undefined}>{item.text}</span>
            {item.quote && item.quote.text !== item.text ? <Quote text={item.quote.text} /> : null}
            <small>
              {' — '}
              <Source item={item} />
            </small>
          </li>
        ))}
      </ul>
    </>
  );
}

/** KG1 criba: questions over the paper graph. Every answer says where it comes from; none rates the paper. */
export function Criba({ doi, ask }: { doi: string; ask: Ask }) {
  const [asked, setAsked] = useState<CribaQuestion | 'FREE' | null>(null);
  const [result, setResult] = useState<Result<CribaAnswer, ArticleCode> | 'asking' | null>(null);
  const [term, setTerm] = useState('');
  const [typed, setTyped] = useState('');
  const [unrouted, setUnrouted] = useState(false);
  const [asArg, setAsArg] = useState<string | null>(null);
  const [aiOn, setAiOn] = useState(false);
  const latest = useRef(0);
  useEffect(() => {
    // ADR-0008: the AI button exists only while the student has AI turned on in Options.
    void browser.storage.local.get(AI_SUMMARIES_KEY).then((got) => setAiOn(got[AI_SUMMARIES_KEY] === true));
  }, []);

  const run = (q: CribaQuestion | 'FREE', arg?: string) => {
    const mine = ++latest.current; // only the last question asked is shown
    setAsked(q);
    setAsArg(arg ?? null);
    setUnrouted(false);
    setResult('asking');
    void ask(doi, q, arg).then((r) => {
      if (latest.current === mine) setResult(r);
    });
  };
  const withTerm = (q: CribaQuestion) => {
    const value = term.trim();
    if (value) run(q, value.slice(0, 100));
  };

  return (
    <section class="card" aria-labelledby="criba-title">
      <h3 id="criba-title">{t('cribaTitle')}</h3>
      <p class="card-intro">{t('cribaIntro')}</p>
      <form
        class="ask"
        onSubmit={(e) => {
          e.preventDefault();
          const routed = routeQuestion(typed);
          if (routed) run(routed.question, routed.arg);
          else setUnrouted(true);
        }}
      >
        <label for="criba-ask">{t('cribaAskLabel')}</label>
        <input id="criba-ask" type="text" value={typed} maxLength={300} placeholder={t('cribaAskPlaceholder')} onInput={(e) => setTyped(e.currentTarget.value)} />
        <button class="primary" type="submit">
          {t('cribaAskSubmit')}
        </button>
        {aiOn ? (
          <button
            type="button"
            onClick={() => {
              const value = typed.trim();
              if (value) run('FREE', value.slice(0, 500));
            }}
          >
            {t('cribaAskAi')}
          </button>
        ) : null}
      </form>
      {unrouted ? <p role="alert">{t('cribaAskUnrouted')}</p> : null}
      <p class="note">{t(aiOn ? 'cribaAskNoteAi' : 'cribaAskNote')}</p>
      <ul class="chips">
        {ASKED.map((q) => (
          <li key={q}>
            <button type="button" aria-pressed={asked === q} onClick={() => run(q)}>
              {question(q)}
            </button>
          </li>
        ))}
      </ul>
      <form
        class="ask"
        onSubmit={(e) => {
          e.preventDefault();
          withTerm('MENTIONS');
        }}
      >
        <label>
          {t('cribaTerm')}
          <input type="text" value={term} maxLength={100} spellcheck={false} onInput={(e) => setTerm(e.currentTarget.value)} />
        </label>
        <button type="button" onClick={() => withTerm('ABBREVIATION')}>
          {question('ABBREVIATION')}
        </button>
        <button type="submit">{question('MENTIONS')}</button>
      </form>
      <div class="answer" role="status" aria-live="polite">
        {asked && result !== null ? <h4>{asked === 'FREE' ? `«${asArg ?? ''}»` : asArg ? `${question(asked)} «${asArg}»` : question(asked)}</h4> : null}
        {result === 'asking' ? <p>{t('cribaAsking')}</p> : null}
        {result !== null && result !== 'asking' && !result.ok ? <p>{t('cribaUnavailable')}</p> : null}
        {result !== null && result !== 'asking' && result.ok && asked === 'FREE' ? <p class="note">{t('cribaAiNote')}</p> : null}
        {result !== null && result !== 'asking' && result.ok ? <Answer answer={result.value} /> : null}
      </div>
    </section>
  );
}
