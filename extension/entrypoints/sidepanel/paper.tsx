import type { ComponentChildren } from 'preact';
import { useEffect, useRef, useState } from 'preact/hooks';
import type { ArticleCode, StatusCode } from '../../src/backend/client';
import type { Article, Resolved } from '../../src/contracts/article';
import type { StatusResult } from '../../src/contracts/status-check';
import type { PageContext } from '../../src/contracts/page-context';
import { t, type MessageKey } from '../../src/core/i18n';
import type { Result } from '../../src/core/result';
import type { PanelState } from '../../src/detect/panel-tracker';
import { statusView, type StatusLine } from '../../src/scholarly/status-text';
import { Criba, type Ask } from './criba';
import { PaperMap } from './map';
import { PaperLang } from './quote';
import { Summary, type Summarise } from './summary';

/** VW1 header. Page strings render as text, never as HTML (rule 3). */
function Field({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <dt>{label}</dt>
      <dd>{value}</dd>
    </div>
  );
}

/** Looks a DOI up through the backend (OP3). Null while the backend is not paired: then nothing is asked. */
export type Lookup = (doi: string) => Promise<Result<Resolved, ArticleCode>>;

/** Checks a DOI's retraction and notice status through the backend (OP12), on every display. */
export type Check = (doi: string) => Promise<Result<StatusResult, StatusCode>>;

/** D46: forgets what the backend keeps about one paper (graph sentences, summaries). */
export type Forget = (doi: string) => Promise<Result<null, ArticleCode>>;

interface Actions {
  onEnterDoi: (raw: string) => boolean;
  onClearDoi: () => void;
  forget?: Forget | null;
  lookup?: Lookup | null;
  check?: Check | null;
  ask?: Ask | null;
  summarise?: Summarise | null;
}

const AUTHORS_SHOWN = 10;
const KEYWORDS_SHOWN = 6;
const TYPES: Record<string, MessageKey> = {
  article: 'articleType_article',
  review: 'articleType_review',
  letter: 'articleType_letter',
  editorial: 'articleType_editorial',
};

function authorsLine(authors: Article['authors']): string {
  const names = authors.slice(0, AUTHORS_SHOWN).map((a) => a.name).join('; ');
  return authors.length > AUTHORS_SHOWN ? `${names}; ${t('articleMoreAuthors', String(authors.length - AUTHORS_SHOWN))}` : names;
}

/** OP3 header: what OpenAlex knows about the DOI. Every value is rendered as text (rule 3, OP3-SEC-02). */
function ArticleMeta({ doi, lookup, onTitle }: { doi: string; lookup: Lookup; onTitle: (title: string) => void }) {
  const [result, setResult] = useState<Result<Resolved, ArticleCode> | null>(null);
  const [allKeywords, setAllKeywords] = useState(false);
  useEffect(() => {
    let current = true; // a slow answer for a DOI the student has left is dropped
    setResult(null);
    void lookup(doi).then((r) => {
      if (!current) return;
      setResult(r);
      if (r.ok && r.value.article.title) onTitle(r.value.article.title); // the header shows it when the page gave none
    });
    return () => {
      current = false;
    };
  }, [doi, lookup, onTitle]);

  let body;
  if (result === null) body = <p class="note" aria-busy="true">{t('articleLoading')}</p>;
  else if (!result.ok) body = <p>{t(result.code === 'NOT_FOUND' ? 'articleNotFound' : 'articleUnavailable')}</p>;
  else {
    const { article: a, stale } = result.value;
    // OpenAlex's "preprint" type is wrong too often to show (all 50 Genome Research / Genes & Dev articles sampled in
    // S3): preprint status comes from OP12, from Crossref and the DOI pattern.
    const type = a.type && a.type !== 'preprint' ? (TYPES[a.type] ? t(TYPES[a.type] as MessageKey) : a.type) : null;
    body = (
      <>
        {a.matchedDoi ? <p>{t('articleMatched', a.matchedDoi)}</p> : null}
        <dl>
          <Field label={t('articleAuthors')} value={a.authors.length > 0 ? authorsLine(a.authors) : t('articleNoAuthors')} />
          {a.journal ? <Field label={t('articleJournal')} value={a.journal} /> : null}
          {a.year !== null ? <Field label={t('articleYear')} value={String(a.year)} /> : null}
          {type ? <Field label={t('articleType')} value={type} /> : null}
          {a.keywords.length > 0 ? (
            <div>
              <dt>{t('articleKeywords')}</dt>
              <dd class="tags">
                {(allKeywords ? a.keywords : a.keywords.slice(0, KEYWORDS_SHOWN)).map((k) => (
                  <span class="tag" key={k.term}>
                    {k.term}
                  </span>
                ))}
                {a.keywords.length > KEYWORDS_SHOWN ? (
                  <button type="button" class="more" aria-expanded={allKeywords} onClick={() => setAllKeywords(!allKeywords)}>
                    {allKeywords ? t('articleFewerKeywords') : t('articleMoreKeywords', String(a.keywords.length - KEYWORDS_SHOWN))}
                  </button>
                ) : null}
              </dd>
            </div>
          ) : null}
          {a.primaryTopic ? <Field label={t('articleTopic')} value={a.primaryTopic.name} /> : null}
        </dl>
        {stale ? <p class="note">{t('articleStale', a.fetchedAt.slice(0, 10))}</p> : null}
        <p class="note">{t('articleSource')}</p>
      </>
    );
  }
  return <div aria-live="polite">{body}</div>;
}

/** A DOI as a link to doi.org. The DOI is text from the backend: only the path is built from it, never the scheme. */
function DoiLink({ doi }: { doi: string }) {
  return (
    <a href={`https://doi.org/${encodeURI(doi).replace(/[?#]/g, encodeURIComponent)}`} target="_blank" rel="noreferrer">
      {doi}
    </a>
  );
}

function Line({ line }: { line: StatusLine }) {
  return (
    <>
      {line.text}
      {line.doi ? (
        <>
          {' '}
          <DoiLink doi={line.doi} />
        </>
      ) : null}
    </>
  );
}

/** OP12 status: retraction, notices and preprint, checked every time it is shown. Text and an icon, never colour alone. */
function StatusChip({ doi, check }: { doi: string; check: Check }) {
  const [result, setResult] = useState<Result<StatusResult, StatusCode> | null>(null);
  useEffect(() => {
    let current = true; // a slow answer for a DOI the student has left is dropped
    setResult(null);
    void check(doi).then((r) => {
      if (current) setResult(r);
    });
    return () => {
      current = false;
    };
  }, [doi, check]);

  let body;
  if (result === null) body = <p aria-busy="true">{t('statusChecking')}</p>;
  else if (!result.ok) body = <p>{t('statusUnavailable')}</p>;
  else {
    const view = statusView(result.value, t);
    body = (
      <>
        <p data-severity={view.severity}>
          <span aria-hidden="true">{view.severity === 'alert' ? '⚠ ' : 'ℹ '}</span>
          <strong>
            <Line line={view.headline} />
          </strong>
        </p>
        <ul>
          {view.details.map((line, i) => (
            <li key={i}>
              <Line line={line} />
            </li>
          ))}
        </ul>
      </>
    );
  }
  return (
    <section class="status-band" aria-labelledby="status-heading">
      <h3 id="status-heading">{t('statusHeading')}</h3>
      <div aria-live="polite">{body}</div>
    </section>
  );
}

/** For journals the extension cannot read (ADR-0011) and pages that give no usable DOI. */
function ManualDoi({ onEnterDoi, focusOnMount }: { onEnterDoi: Actions['onEnterDoi']; focusOnMount: boolean }) {
  const [value, setValue] = useState('');
  const [invalid, setInvalid] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (focusOnMount) input.current?.focus();
  }, [focusOnMount]);
  return (
    <form
      noValidate
      onSubmit={(event) => {
        event.preventDefault();
        if (onEnterDoi(value)) return;
        setInvalid(true);
        input.current?.focus();
      }}
    >
      <label for="manual-doi">{t('panelManualLabel')}</label>{' '}
      <input
        ref={input}
        id="manual-doi"
        type="text"
        autocomplete="off"
        spellcheck={false}
        value={value}
        aria-invalid={invalid}
        aria-describedby={invalid ? 'manual-doi-error' : undefined}
        onInput={(event) => {
          setValue(event.currentTarget.value);
          setInvalid(false);
        }}
      />{' '}
      <button type="submit">{t('panelManualSubmit')}</button>
      {invalid ? (
        <p id="manual-doi-error" role="alert">
          {t('panelManualInvalid')}
        </p>
      ) : null}
    </form>
  );
}

function ArticlePage({ page, onEnterDoi, onClearDoi, lookup, check, ask, summarise, forget, focusForm }: { page: PageContext; focusForm: boolean } & Actions) {
  // A DOI found only in page text is not certain: the student confirms it, the tool does not guess (OP1 plan §9).
  const options = page.doiSource === 'regex' && page.doi ? [page.doi] : page.candidates;
  const [picked, setPicked] = useState<string | null>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const [returnFocus, setReturnFocus] = useState(false);
  const manual = page.doiSource === 'manual';
  useEffect(() => {
    if (returnFocus || manual) heading.current?.focus();
    setReturnFocus(false);
  }, [returnFocus, manual]);

  const doi = page.doiSource === 'regex' ? picked : (page.doi ?? picked);
  const hasId = Boolean(doi || page.pmid || page.pmcid);
  const [lookedUpTitle, setLookedUpTitle] = useState<string | null>(null);
  return (
    <>
    <section class="card paper" aria-labelledby="paper-title">
      <h2 id="paper-title" ref={heading} tabIndex={-1}>
        {page.title ?? lookedUpTitle ?? t(manual ? 'panelManualTitle' : 'panelUntitled')}
      </h2>
      {doi && lookup ? <ArticleMeta doi={doi} lookup={lookup} onTitle={setLookedUpTitle} /> : null}
      <dl class="ids">
        {doi ? (
          <div>
            <dt>{t('panelDoi')}</dt>
            <dd>
              <DoiLink doi={doi} />
            </dd>
          </div>
        ) : null}
        {page.version ? <Field label={t('panelVersion')} value={String(page.version)} /> : null}
        {page.pmid ? <Field label={t('panelPmid')} value={page.pmid} /> : null}
        {page.pmcid ? <Field label={t('panelPmcid')} value={page.pmcid} /> : null}
      </dl>
      {manual ? (
        <p>
          {lookup ? null : <>{t('panelManualNote')} </>}
          <button type="button" onClick={onClearDoi}>
            {t('panelManualChange')}
          </button>
        </p>
      ) : null}
      {!doi && options.length > 0 ? (
        <div role="group" aria-labelledby="pick-label">
          <p id="pick-label">{t('panelPick')}</p>
          <ul>
            {options.map((option) => (
              <li key={option}>
                <button
                  type="button"
                  onClick={() => {
                    setPicked(option);
                    setReturnFocus(true);
                  }}
                >
                  {option}
                </button>
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      {!hasId && options.length === 0 ? <p>{t('panelNoId')}</p> : null}
      {!hasId ? <ManualDoi onEnterDoi={onEnterDoi} focusOnMount={focusForm} /> : null}
    </section>
    {doi && check ? <StatusChip doi={doi} check={check} /> : null}
    <PaperLang.Provider value={manual ? null : (page.lang ?? null)}>
      {doi && summarise && !manual ? <Summary key={doi} doi={doi} pageTitle={page.title ?? lookedUpTitle} summarise={summarise} /> : null}
      {doi && ask ? <Criba key={doi} doi={doi} ask={ask} /> : null}
      {doi && ask ? <PaperMap key={doi} doi={doi} ask={ask} /> : null}
    </PaperLang.Provider>
    {doi && forget ? <ForgetPaper key={doi} doi={doi} forget={forget} /> : null}
    </>
  );
}

function ForgetPaper({ doi, forget }: { doi: string; forget: Forget }) {
  const [state, setState] = useState<'idle' | 'busy' | 'done' | 'failed'>('idle');
  const run = async () => {
    setState('busy');
    setState((await forget(doi)).ok ? 'done' : 'failed');
  };
  return (
    <section class="forget" aria-label={t('forgetTitle')}>
      <p class="note">{t('forgetNote')}</p>
      <button type="button" onClick={run} disabled={state === 'busy'}>
        {t('forgetButton')}
      </button>
      <p role="status">{state === 'done' ? t('forgetDone') : state === 'failed' ? t('forgetFailed') : ''}</p>
    </section>
  );
}

/** Everything in here is local to one page: PaperView remounts it when the student navigates. */
function PageBody({ state, onEnterDoi, onClearDoi, lookup, check, ask, summarise, forget }: { state: PanelState } & Actions) {
  const { page } = state;
  const [cleared, setCleared] = useState(false);
  const clear = () => {
    setCleared(true); // focus goes back to the field
    onClearDoi();
  };
  if (page?.kind === 'article') return <ArticlePage key={page.url} page={page} onEnterDoi={onEnterDoi} onClearDoi={clear} lookup={lookup ?? null} check={check ?? null} ask={ask ?? null} summarise={summarise ?? null} forget={forget ?? null} focusForm={cleared} />;
  if (page?.kind === 'result_list') return <p class="card">{t('panelList', String(page.resultIds.length))}</p>;
  return (
    <section class="card">
      <p>{t('panelEmpty')}</p>
      {state.tabId !== null ? <ManualDoi onEnterDoi={onEnterDoi} focusOnMount={cleared} /> : null}
    </section>
  );
}

export function PaperView({ state, onEnterDoi, onClearDoi, lookup, check, ask, summarise, forget, connection, notice, children }: { state: PanelState; connection?: ComponentChildren; notice?: ComponentChildren; children?: ComponentChildren } & Actions) {
  return (
    <main>
      <header class="topbar">
        <h1>{t('panelTitle')}</h1>
        {connection}
      </header>
      {notice}
      <PageBody key={state.navigation} state={state} onEnterDoi={onEnterDoi} onClearDoi={onClearDoi} lookup={lookup ?? null} check={check ?? null} ask={ask ?? null} summarise={summarise ?? null} forget={forget ?? null} />
      {children}
      <p class="disclaimer">{t('panelDisclaimer')}</p>
    </main>
  );
}
