import { BACKEND_HOST, type LOCAL_LLM_HOSTS, type SCHOLARLY_HOSTS } from '../core/egress';
import type { MessageKey } from '../core/i18n';

type Host = (typeof SCHOLARLY_HOSTS)[number] | (typeof LOCAL_LLM_HOSTS)[number] | typeof BACKEND_HOST;

// One explanation per allowlisted host: a host added to egress.ts without a row here fails to compile (SYS-SEC-05).
const SENDS: Record<Host, MessageKey> = {
  'api.openalex.org': 'privacyIdsOnly',
  'api.crossref.org': 'privacyIdsOnly',
  'www.ebi.ac.uk': 'privacyIdsOnly',
  'api.unpaywall.org': 'privacyIdsOnly',
  'localhost:11434': 'privacyOllama',
  [BACKEND_HOST]: 'privacyBackend',
};

/** VW3 "qué sale de tu computadora": every host the extension may reach, and what it sends there. */
export const PRIVACY_ROWS: { host: string; sends: MessageKey }[] = Object.entries(SENDS).map(([host, sends]) => ({ host, sends }));
