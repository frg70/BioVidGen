import { describe, expect, it } from 'vitest';
import { diagnostics, filterLogs, type Env } from './diagnostics';
import { LOG_CAPACITY, type LogEntry } from './log';
import { newRunId } from './runid';

const ENV: Env = { extension: '0.0.1', browser: 'Chromium 156', backend: 'paired' };
const entry = (seq: number, op = 'OP3.lookup', outcome: LogEntry['outcome'] = 'ok'): LogEntry => ({
  seq,
  at: '2026-12-10T12:00:00.000Z',
  runId: newRunId(),
  op,
  durationMs: seq,
  outcome,
  ...(outcome === 'error' ? { errorCode: 'UPSTREAM_DOWN' } : {}),
});

describe('VW5 diagnostics (pure)', () => {
  it('VW5 newest first, capped at 200 rows', () => {
    const rows = filterLogs(Array.from({ length: 250 }, (_, i) => entry(i + 1)), {});
    expect(rows).toHaveLength(LOG_CAPACITY);
    expect(rows[0]?.seq).toBe(250);
  });

  it('VW5 filters by op prefix and outcome', () => {
    const logs = [entry(1, 'OP3.lookup'), entry(2, 'OP4.text', 'error'), entry(3, 'OP4.text')];
    expect(filterLogs(logs, { op: 'op4' }).map((e) => e.seq)).toEqual([3, 2]);
    expect(filterLogs(logs, { outcome: 'error' }).map((e) => e.seq)).toEqual([2]);
  });

  it('VW5 redaction: the copy holds only the env and whitelisted log fields, never a token or page text', () => {
    const tainted = { ...entry(1), token: 'f'.repeat(64), text: 'We used logistic regression.' } as unknown as LogEntry;
    const copy = diagnostics(ENV, [tainted]);
    expect(copy).not.toContain('f'.repeat(64));
    expect(copy).not.toContain('logistic regression');
    const parsed = JSON.parse(copy) as { env: Env; logs: Record<string, unknown>[] };
    expect(parsed.env).toEqual(ENV);
    expect(Object.keys(parsed.logs[0] ?? {}).sort()).toEqual(['at', 'durationMs', 'op', 'outcome', 'runId', 'seq']);
  });

  it('VW5 empty state: no logs → an empty list, still valid JSON', () => {
    expect(JSON.parse(diagnostics(ENV, []))).toEqual({ env: ENV, logs: [] });
  });
});
