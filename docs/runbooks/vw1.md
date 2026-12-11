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
