import { createContext } from 'preact';
import { useContext } from 'preact/hooks';

/** The detected paper's language (OP1), or null when unknown or the DOI was typed for another paper. */
export const PaperLang = createContext<string | null>(null);

/** A verbatim quote from the paper, marked with the paper's language so a screen reader reads it in that voice (SYS-A11Y-03). */
export function Quote({ text }: { text: string }) {
  const lang = useContext(PaperLang);
  return <blockquote lang={lang ?? undefined}>{text}</blockquote>;
}
