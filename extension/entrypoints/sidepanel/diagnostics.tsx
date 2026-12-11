import { useState } from 'preact/hooks';
import { diagnostics, filterLogs, type Env } from '../../src/core/diagnostics';
import { t } from '../../src/core/i18n';
import type { LogEntry } from '../../src/core/log';

/** VW5: the last 200 operations on this machine, to debug without remote logs. Read when opened; nothing is sent. */
export function Diagnostics({ logs, env }: { logs: () => Promise<LogEntry[]>; env: () => Env }) {
  const [rows, setRows] = useState<LogEntry[] | null>(null);
  const [op, setOp] = useState('');
  const [outcome, setOutcome] = useState<'' | LogEntry['outcome']>('');
  const [said, setSaid] = useState('');
  const load = () => void logs().then(setRows);
  const shown = rows === null ? [] : filterLogs(rows, outcome ? { op, outcome } : { op });

  const copy = () => {
    navigator.clipboard.writeText(diagnostics(env(), shown)).then(
      () => setSaid(t('diagCopied')),
      () => setSaid(t('diagCopyFailed')),
    );
  };
  return (
    <details class="diagnostics" onToggle={(e) => (e.currentTarget.open ? load() : undefined)}>
      <summary>{t('diagTitle')}</summary>
      <p>{t('diagIntro')}</p>
      <label>
        {t('diagFilterOp')}
        <input type="text" value={op} maxLength={40} spellcheck={false} onInput={(e) => setOp(e.currentTarget.value)} />
      </label>
      <label>
        {t('diagFilterOutcome')}
        <select value={outcome} onChange={(e) => setOutcome(e.currentTarget.value as typeof outcome)}>
          <option value="">{t('diagAll')}</option>
          <option value="ok">ok</option>
          <option value="error">error</option>
          <option value="aborted">aborted</option>
        </select>
      </label>
      <button type="button" onClick={load}>
        {t('diagRefresh')}
      </button>
      <button type="button" onClick={copy} disabled={rows === null}>
        {t('diagCopy')}
      </button>
      <p role="status" aria-live="polite">
        {said}
      </p>
      {rows === null ? <p>{t('diagLoading')}</p> : shown.length === 0 ? <p>{t('diagEmpty')}</p> : (
        <table>
          <caption>{t('diagCaption', String(shown.length))}</caption>
          <thead>
            <tr>
              <th scope="col">{t('diagWhen')}</th>
              <th scope="col">{t('diagOp')}</th>
              <th scope="col">{t('diagOutcome')}</th>
              <th scope="col">ms</th>
              <th scope="col">runId</th>
            </tr>
          </thead>
          <tbody>
            {shown.map((e) => (
              <tr key={`${e.seq ?? 0}-${e.runId}`}>
                <td>{e.at.slice(0, 19).replace('T', ' ')}</td>
                <td>{e.op}</td>
                <td>{e.errorCode ? `${e.outcome} (${e.errorCode})` : e.outcome}</td>
                <td>{Math.round(e.durationMs)}</td>
                <td>{e.runId.slice(0, 8)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </details>
  );
}
