import { useState } from 'preact/hooks';
import type { CribaAnswer, CribaItem, CribaQuestion } from '../../src/contracts/criba';
import { t, type MessageKey } from '../../src/core/i18n';
import type { Ask } from './criba';
import { Quote } from './quote';

type Loaded = Partial<Record<CribaQuestion, CribaAnswer>>;
const ASKED: CribaQuestion[] = ['FIELD', 'BUILDS_ON', 'CITED_BY', 'RELATED', 'CONNECTIONS', 'CONTRIBUTION', 'ASSUMED', 'SECTIONS', 'IDEAS_USED', 'IDEAS_ADDED'];
// ADR-0015: the paper's own sections, in reading order.
const SECTION_NAMES = ['main_topic', 'prerequisites', 'methodology', 'results', 'conclusions'] as const;

// Satellite nodes around "this paper", in reading order (left: what it stands on, right: who builds on it).
const NODES: { q: CribaQuestion; x: number; y: number; label: MessageKey }[] = [
  { q: 'BUILDS_ON', x: 58, y: 110, label: 'mapBuildsOn' },
  { q: 'CITED_BY', x: 262, y: 110, label: 'mapCitedBy' },
  { q: 'RELATED', x: 160, y: 196, label: 'mapRelated' },
  { q: 'CONNECTIONS', x: 160, y: 24, label: 'mapConnections' },
];
const W = 104;
const H = 36;

function Work({ item }: { item: CribaItem }) {
  const doi = item.source?.doi;
  return (
    <li>
      {item.text}
      {item.source?.year ? ` (${item.source.year})` : ''}
      {doi ? (
        <>
          {' '}
          <a href={`https://doi.org/${encodeURI(doi).replace(/[?#]/g, encodeURIComponent)}`} target="_blank" rel="noreferrer">
            {doi}
          </a>
        </>
      ) : null}
    </li>
  );
}

function Group({ id, title, answer, quotes }: { id: string; title: string; answer: CribaAnswer | undefined; quotes?: boolean }) {
  const items = answer?.items ?? [];
  return (
    <details class="group" id={id}>
      <summary>{`${title} (${items.length})`}</summary>
      {items.length === 0 ? <p class="note">{t(answer?.landscape === 'unavailable' ? 'cribaLandscapeDown' : 'mapNone')}</p> : null}
      <ul>
        {items.map((item, i) =>
          quotes ? (
            <li key={i}>
              {item.quote ? <Quote text={item.quote.text} /> : item.text}
              {item.provenance === 'background' ? <small class="note">{t('cribaBackground')}</small> : null}
            </li>
          ) : (
            <Work key={i} item={item} />
          ),
        )}
      </ul>
    </details>
  );
}

/** KG2: one idea per item, as the AI wrote it, then the paper's sentence and, for earlier ideas, the oldest source. */
function Ideas({ id, title, answer }: { id: string; title: string; answer: CribaAnswer | undefined }) {
  const items = answer?.items ?? [];
  return items.length ? (
    <details class="group" id={id}>
      <summary>{`${title} (${items.length})`}</summary>
      <ul>
        {items.map((item, i) => (
          <li key={i}>
            <p>{item.text}</p>
            {item.quote ? <Quote text={item.quote.text} /> : null}
            {item.source?.doi ? (
              <small>
                {t('mapIdeaFirst')}{' '}
                <a href={`https://doi.org/${encodeURI(item.source.doi).replace(/[?#]/g, encodeURIComponent)}`} target="_blank" rel="noreferrer">
                  {item.source.doi}
                </a>
                {item.source.year ? ` (${item.source.year})` : ''}
              </small>
            ) : null}
            {item.provenance === 'background' ? <small class="note">{t('cribaBackground')}</small> : null}
          </li>
        ))}
      </ul>
    </details>
  ) : null;
}

/** A node opens its list below and moves focus there, instead of only scrolling to a closed <details>. */
function openGroup(e: Event, id: string) {
  const group = document.getElementById(id);
  if (!(group instanceof HTMLDetailsElement)) return;
  e.preventDefault();
  group.open = true;
  group.querySelector('summary')?.focus();
  group.scrollIntoView({ block: 'nearest' });
}

/**
 * VW1 Mapa: the paper graph (KG1) drawn around this paper: its field, the works it builds on, the works that cite it,
 * related works, other papers built on this machine, and what it adds and assumes. Asked only on click.
 */
export function PaperMap({ doi, ask }: { doi: string; ask: Ask }) {
  const [state, setState] = useState<'idle' | 'loading' | 'failed' | Loaded>('idle');
  const load = () => {
    setState('loading');
    void Promise.all(ASKED.map((q) => ask(doi, q))).then((answers) => {
      const loaded: Loaded = {};
      answers.forEach((a, i) => {
        const q = ASKED[i];
        if (a.ok && q) loaded[q] = a.value;
      });
      setState(Object.keys(loaded).length === 0 ? 'failed' : loaded);
    });
  };
  const data = typeof state === 'object' ? state : null;
  const count = (q: CribaQuestion) => data?.[q]?.items.length ?? 0;
  const path = data?.FIELD?.items.map((i) => i.text) ?? [];

  return (
    <section class="card map" aria-labelledby="map-title" aria-busy={state === 'loading'}>
      <h3 id="map-title">{t('mapTitle')}</h3>
      <p class="card-intro">{t('mapIntro')}</p>
      {data === null ? (
        <div class="actions">
          <button class="primary" type="button" onClick={load} disabled={state === 'loading'}>
            {t(state === 'loading' ? 'mapLoading' : 'mapLoad')}
          </button>
        </div>
      ) : null}
      {state === 'failed' ? <p role="alert">{t('cribaUnavailable')}</p> : null}
      {data ? (
        <>
          {path.length ? (
            <p class="path">
              <strong>{t('mapField')}</strong> {path.join(' › ')}
            </p>
          ) : null}
          {data.BUILDS_ON?.textSource === 'abstract_only' ? <p class="note">{t('cribaAbstractOnly')}</p> : null}
          <svg viewBox="0 0 320 220" role="group" aria-labelledby="map-svg-title">
            <title id="map-svg-title">{t('mapSvgTitle', NODES.map((n) => `${t(n.label)} ${count(n.q)}`).join(', '))}</title>
            {NODES.map((n) => (
              <line key={n.q} class="edge" x1={160} y1={110} x2={n.x} y2={n.y} />
            ))}
            <g class="node center">
              <rect x={160 - W / 2} y={110 - H / 2} width={W} height={H} rx={6} />
              <text x={160} y={114} text-anchor="middle">
                {t('mapThis')}
              </text>
            </g>
            {NODES.map((n) => (
              <a key={n.q} class="node" href={`#map-${n.q}`} onClick={(e) => openGroup(e, `map-${n.q}`)}>
                <rect x={n.x - W / 2} y={n.y - H / 2} width={W} height={H} rx={6} />
                <text x={n.x} y={n.y - 2} text-anchor="middle">
                  {t(n.label)}
                </text>
                <text class="count" x={n.x} y={n.y + 12} text-anchor="middle">
                  {String(count(n.q))}
                </text>
              </a>
            ))}
          </svg>
          {NODES.map((n) => (
            <Group key={n.q} id={`map-${n.q}`} title={t(n.label)} answer={data[n.q]} />
          ))}
          <Group id="map-CONTRIBUTION" title={t('mapContributes')} answer={data.CONTRIBUTION} quotes />
          <Group id="map-ASSUMED" title={t('mapAssumes')} answer={data.ASSUMED} quotes />
          {data.SECTIONS ? (
            <>
              <h4>{t('mapSections')}</h4>
              {data.SECTIONS.items.length === 0 ? (
                <p class="note" id="map-sections-ai">
                  {t('mapSectionsNeedAi')}
                </p>
              ) : null}
              {SECTION_NAMES.map((name) => {
                const sections = data.SECTIONS as CribaAnswer;
                const answer = { ...sections, items: sections.items.filter((i) => i.key === name) };
                return answer.items.length ? (
                  <Group key={name} id={`map-section-${name}`} title={t(`mapSection_${name}` as MessageKey)} answer={answer} quotes />
                ) : null;
              })}
            </>
          ) : null}
          {data.IDEAS_USED || data.IDEAS_ADDED ? (
            <>
              <h4>{t('mapIdeas')}</h4>
              {count('IDEAS_USED') + count('IDEAS_ADDED') === 0 ? (
                <p class="note" id="map-ideas-ai">
                  {t('mapIdeasNeedAi')}
                </p>
              ) : (
                <p class="note">{t('mapIdeasAiWritten')}</p>
              )}
              <Ideas id="map-ideas-used" title={t('mapIdeasUsed')} answer={data.IDEAS_USED} />
              <Ideas id="map-ideas-added" title={t('mapIdeasAdded')} answer={data.IDEAS_ADDED} />
            </>
          ) : null}
          <p class="note">{t('cribaLandscape')}</p>
        </>
      ) : null}
    </section>
  );
}
