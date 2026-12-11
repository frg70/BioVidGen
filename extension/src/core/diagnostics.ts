import { LOG_CAPACITY, LogEntrySchema, type LogEntry } from './log';

/** What the diagnostics copy says about this install. No keys, no tokens, no page text. */
export interface Env {
  extension: string;
  browser: string;
  backend: string;
}

export interface LogFilter {
  op?: string;
  outcome?: LogEntry['outcome'];
}

/** VW5: newest first, at most 200 rows, filtered in memory (200 rows need no index). */
export function filterLogs(logs: LogEntry[], filter: LogFilter): LogEntry[] {
  const op = filter.op?.trim().toLowerCase();
  return logs
    .filter((e) => (!op || e.op.toLowerCase().startsWith(op)) && (!filter.outcome || e.outcome === filter.outcome))
    .sort((a, b) => (b.seq ?? 0) - (a.seq ?? 0))
    .slice(0, LOG_CAPACITY);
}

const FIELDS = Object.keys(LogEntrySchema.shape) as (keyof LogEntry)[];

/** The text "Copiar diagnóstico" puts on the clipboard: env + whitelisted log fields only, whatever the store holds. */
export function diagnostics(env: Env, logs: LogEntry[]): string {
  const clean = logs.map((e) => Object.fromEntries(FIELDS.filter((k) => e[k] !== undefined).map((k) => [k, e[k]])));
  return JSON.stringify({ env, logs: clean }, null, 2);
}
