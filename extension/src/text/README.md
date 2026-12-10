# text (SVC3, OP4 Acquire text: DOM)

## Overview

Reads the visible text of the paper's page as plain-text blocks, for the local backend to split into sections (D40). The content script runs it only when the side panel asks, which happens when the student first asks a criba question about the detected paper. Nothing here touches the network.

Under `MODULE_DEPS` this module may import only `core` and `contracts`.

## Interface

- `extract.ts`
  - `readPageText(doc): PageText` returns `{ lang, blocks }`, cut to fit the backend's 1 MB body and 20,000 blocks.
    - A page with two or more headings goes as it is; the backend keeps only text under known headings.
    - On a page without headings, Readability picks the article (at least 500 characters), or the whole visible page goes.
  - `visibleCopy(doc): Document` is an inert copy of the visible part of the body. It keeps only `id` and `class`, for Readability.
  - `linearise(root): PageBlock[]` gives the blocks of an element of an inert copy.
- `messages.ts`: `GetPageText` (`text.getPageText`), from the side panel to the content script of one tab.

## Invariants

- Visible only: the element's own style (display, visibility, opacity, font size ≤ 1 px, text in its background colour, `hidden`, `aria-hidden`), `checkVisibility()`, and for positioned or transformed elements, 1-pixel boxes and off-screen boxes (OP4-SEC-01, OP4-PROP-02).
- Kept even though collapsed: a closed `<details>` and a region named by a visible `aria-expanded="false"` toggle. Their content is still checked for its own hiding (OP4-UNIT-08).
- Open shadow roots and slots are read as rendered; closed roots cannot be (OP4-UNIT-10).
- Never extracted: `script`, `style`, `noscript`, `template`, `iframe`, `object`, `embed`, `svg`, `canvas`, media, form controls, `nav` and `role="navigation"` (OP4-SEC-02).
- Text comes from text nodes only. The module never reads or writes an HTML string (OP4-SEC-03).
- One style read per element. A 60k-node page is read and sent in 1.26–1.40 s (OP4-PERF-01, target 1.5 s).

## Side effects

None. It reads the page's DOM and builds a detached inert document.

## Verification

`npx vitest run src/text` · `npx playwright test tests/e2e/text.spec.ts`
