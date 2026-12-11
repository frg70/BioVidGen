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

interface Actions {
  onEnterDoi: (raw: string) => boolean;
  onClearDoi: () => void;
  lookup?: Lookup | null;
  check?: Check | null;
  ask?: Ask | null;
  summarise?: Summarise | null;
}

const AUTHORS_SHOWN = 10;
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
function ArticleMeta({ doi, lookup, showTitle }: { doi: string; lookup: Lookup; showTitle: boolean }) {
  const [result, setResult] = useState<Result<Resolved, ArticleCode> | null>(null);
  useEffect(() => {
    let current = true; // a slow answer for a DOI the student has left is dropped
    setResult(null);
    void lookup(doi).then((r) => {
      if (current) setResult(r);
    });
    return () => {
      current = false;
    };
  }, [doi, lookup]);

  let body;
  if (result === null) body = <p>{t('articleLoading')}</p>;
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
          {showTitle && a.title ? <Field label={t('articleTitle')} value={a.title} /> : null}
          <Field label={t('articleAuthors')} value={a.authors.length > 0 ? authorsLine(a.authors) : t('articleNoAuthors')} />
          {a.journal ? <Field label={t('articleJournal')} value={a.journal} /> : null}
          {a.year !== null ? <Field label={t('articleYear')} value={String(a.year)} /> : null}
          {type ? <Field label={t('articleType')} value={type} /> : null}
          {a.keywords.length > 0 ? <Field label={t('articleKeywords')} value={a.keywords.map((k) => k.term).join(', ')} /> : null}
          {a.primaryTopic ? <Field label={t('articleTopic')} value={a.primaryTopic.name} /> : null}
        </dl>
        {stale ? <p>{t('articleStale', a.fetchedAt.slice(0, 10))}</p> : null}
        <p>{t('articleSource')}</p>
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
  if (result === null) body = <p>{t('statusChecking')}</p>;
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
    <section aria-labelledby="status-heading">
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

function ArticlePage({ page, onEnterDoi, onClearDoi, lookup, check, ask, summarise, focusForm }: { page: PageContext; focusForm: boolean } & Actions) {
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
  return (
    <section>
      <h2 ref={heading} tabIndex={-1}>
        {page.title ?? t(manual ? 'panelManualTitle' : 'panelUntitled')}
      </h2>
      <dl>
        {doi ? <Field label={t('panelDoi')} value={doi} /> : null}
        {page.version ? <Field label={t('panelVersion')} value={String(page.version)} /> : null}
        {page.pmid ? <Field label={t('panelPmid')} value={page.pmid} /> : null}
        {page.pmcid ? <Field label={t('panelPmcid')} value={page.pmcid} /> : null}
      </dl>
      {doi && check ? <StatusChip doi={doi} check={check} /> : null}
      {doi && lookup ? <ArticleMeta doi={doi} lookup={lookup} showTitle={!page.title} /> : null}
      {doi && summarise && !manual ? <Summary key={doi} doi={doi} pageTitle={page.title ?? null} summarise={summarise} /> : null}
      {doi && ask ? <Criba key={doi} doi={doi} ask={ask} /> : null}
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
  );
}

/** Everything in here is local to one page: PaperView remounts it when the student navigates. */
function PageBody({ state, onEnterDoi, onClearDoi, lookup, check, ask, summarise }: { state: PanelState } & Actions) {
  const { page } = state;
  const [cleared, setCleared] = useState(false);
  const clear = () => {
    setCleared(true); // focus goes back to the field
    onClearDoi();
  };
  if (page?.kind === 'article') return <ArticlePage key={page.url} page={page} onEnterDoi={onEnterDoi} onClearDoi={clear} lookup={lookup ?? null} check={check ?? null} ask={ask ?? null} summarise={summarise ?? null} focusForm={cleared} />;
  if (page?.kind === 'result_list') return <p>{t('panelList', String(page.resultIds.length))}</p>;
  return (
    <>
      <p>{t('panelEmpty')}</p>
      {state.tabId !== null ? <ManualDoi onEnterDoi={onEnterDoi} focusOnMount={cleared} /> : null}
    </>
  );
}

export function PaperView({ state, onEnterDoi, onClearDoi, lookup, check, ask, summarise, children }: { state: PanelState; children?: ComponentChildren } & Actions) {
  return (
    <main>
      <h1>{t('panelTitle')}</h1>
      <PageBody key={state.navigation} state={state} onEnterDoi={onEnterDoi} onClearDoi={onClearDoi} lookup={lookup ?? null} check={check ?? null} ask={ask ?? null} summarise={summarise ?? null} />
      {children}
    </main>
  );
}
