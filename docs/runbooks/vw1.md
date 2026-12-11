# Runbook: VW1 Paper panel (P0)

Owner: dev lead. Code: `extension/entrypoints/sidepanel/` (`paper.tsx` header, status, layout; `summary.tsx` Resumen and export; `criba.tsx` questions; `map.tsx` Mapa; `backend.tsx` connection and pairing; `diagnostics.tsx`; `styles.css` design tokens). Router: `extension/src/summary/route-question.ts`. Plan: `docs/impl-plans/p0-views.md` (VW1); D43.

## Layout, top to bottom
1. **Top bar**: product name and the connection line (connected / looking / not connected).
2. **Pairing or backend-off card**, only when the program is not reachable or not paired: three steps with the token path.
3. **Paper card**: title (the page's, else OpenAlex's), authors, journal, year, type, up to 6 keywords (+N toggle), topic, DOI link and other IDs. Manual DOI and DOI choice live here too.
4. **Status band**: retraction, notices and preprint, worded by `statusView` (rule 6). Tinted red with a ⚠ icon and text when severe.
5. **Resumen**: Resumir → three sections, each with a status badge and its verbatim quotes; then the export (OP13).
6. **Criba**: a question box first. Typed questions are routed locally (`routeQuestion`, Spanish and English cues) to one of the graph's questions. An acronym goes to ABBREVIATION, anything else to MENTIONS of its key term. Below it: chips for the 9 paper questions, and the term field.
7. **Mapa**: on click, 7 graph questions in parallel → field path, a diagram (this paper at the centre; builds on, cited by, related, your articles, with counts), and lists below. Each node opens its list. Plus what the paper adds and what it assumes.
8. Diagnostics (collapsed) and the disclaimer.

## Design rules
One accent (teal `#0d6b66`), warm paper background, white cards, serif for the title and quotes. Status never by colour alone (icon + text + tint). Text tokens meet 4.5:1 on their backgrounds. Buttons at least 32–36 px high. Every string from pages, OpenAlex or the model is rendered as text (rule 3), SVG labels included.

## Not yet
- Free-form answers (ADR-0013, after OP5 with a real provider). The question box says so.
- The plan's state machine with progress per section (P3, with real providers); "Mostrar de todos modos" for unverified text; provider badge; Revisar estado button.
- Keyboard pass done by hand only (SYS-A11Y-02). axe (SYS-A11Y-01) runs in e2e: `tests/e2e/a11y.spec.ts`; the map SVG is `role=group` so its links stay reachable, and node links take their name from their visible text.

## NVDA check (SYS-A11Y-03, by hand, before a release)
What the catalog asks: NVDA in Spanish reads the chips, the statuses, the progress messages (`aria-live`) and the quotes in the paper's language. Automated parts already pass: axe (A11Y-01), keyboard (A11Y-02), every quote carries `lang` (OP1-UNIT-34, a11y e2e). What only a person can judge is what NVDA actually says.

Setup: Windows, NVDA (free, nvaccess.org) with the Spanish voice and, in Voice settings, **Automatic language switching** on. Chrome with the extension unpacked, backend running and paired. Paper: the PLOS ONE exit paper (`10.1371/journal.pone.0311771`, English). Open the side panel, then move into it with F6.

| Step | Do | NVDA should say (es) | Pass if |
|---|---|---|---|
| 1 | Open the panel | "Conectado a BioVidGen en esta computadora." | announced without moving focus |
| 2 | Tab to the status band | the status sentence, e.g. "No se encontró retractación en OpenAlex y Crossref al {fecha}" | the whole sentence, with sources and date, not just an icon |
| 3 | Tab to **Resumir**, Enter | "Resumiendo una sección a la vez…" | announced once while it runs (live region), not repeated |
| 4 | Wait for the summary | each slot's heading and badge, e.g. "Conclusiones, Citas verificadas en el texto" | badge text read, not colour |
| 5 | Arrow down into a quote | the quote with the **English** voice | voice switches for the quote and back to Spanish after it |
| 6 | **Copiar hoja de lectura** | "Hoja de lectura copiada al portapapeles." | announced |
| 7 | Criba: type a question, **Preguntar** | the answer heading, then items; quotes in English | answer announced (polite), quotes switch voice |
| 8 | Mapa: **Dibujar el mapa**, open a group | group name and count, e.g. "Lo que aporta (según los autores) (4)" | links read by their visible text |
| 9 | **Olvidar este artículo** | "Listo: se borró lo guardado de este artículo." | announced |

Record the result in `docs/agent/memory.md` (date, NVDA and Chrome versions, steps that failed and what NVDA said instead). A failure becomes a test where it can be one, and a fix.
