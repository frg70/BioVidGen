import en from '../../public/_locales/en/messages.json';
import es from '../../public/_locales/es/messages.json';
import { createT, type MessageKey } from './i18n';

export type Translate = (key: MessageKey, subs?: string | string[]) => string;
type Messages = Record<string, { message: string; placeholders?: Record<string, { content: string }> }>;

/** chrome.i18n.getMessage, enough for tests: $NAME$ → its placeholder → $n → the nth substitution. */
export function translator(messages: Messages): Translate {
  return createT((key, subs) => {
    const entry = messages[key];
    if (!entry) return '';
    const list = subs === undefined ? [] : Array.isArray(subs) ? subs : [subs];
    return entry.message.replace(/\$([A-Za-z_]+)\$/g, (_, name: string) =>
      (entry.placeholders?.[name]?.content ?? '').replace(/\$(\d)/g, (__, i: string) => list[Number(i) - 1] ?? ''),
    );
  });
}

export const LANGS = { es: translator(es as Messages), en: translator(en as Messages) };
