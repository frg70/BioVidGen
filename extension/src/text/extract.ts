import { Readability } from '@mozilla/readability';
import { BLOCK_MAX, BLOCK_TAGS, MAX_BLOCKS, MAX_DOIS, type PageBlock, type PageText } from '../contracts/page-text';

/**
 * OP4 DOM reader (D40). Copies only what the student can see into an inert document (no scripts run, nothing
 * loads, only `id` and `class` are kept for Readability's scoring), and reads it out as plain-text blocks. Never reads or writes HTML strings (rule 3): text comes from `textContent`.
 *
 * Visible means: rendered (checkVisibility), not a 1-pixel screen-reader box, not parked off-screen. Two kinds of
 * hidden content are kept, because a click away the student can read them (D40, OP4-UNIT-08): a closed
 * `<details>` whose summary is visible, and a region named by a visible `aria-expanded="false"` toggle.
 * Open shadow roots are read in place of the light DOM they render (OP4-UNIT-10); closed ones cannot be.
 */

const SKIP = new Set(['script', 'style', 'noscript', 'template', 'iframe', 'object', 'embed', 'svg', 'canvas', 'video', 'audio', 'select', 'textarea', 'input', 'button', 'nav']);
const BLOCKS = new Set<string>(BLOCK_TAGS);
const INLINE = new Set(['a', 'abbr', 'b', 'bdi', 'bdo', 'cite', 'code', 'data', 'dfn', 'em', 'i', 'kbd', 'mark', 'q', 's', 'samp', 'small', 'span', 'strong', 'sub', 'sup', 'time', 'u', 'var', 'wbr', 'math', 'font', 'label']);
const MAX_DEPTH = 400; // ponytail: deeper subtrees are dropped; real articles nest < 100
const MAX_NODES = 300_000; // hostile pages (OP4-FUZZ-01): stop copying after this many nodes
const BODY_BUDGET = 900_000; // bytes of text plus ~48 per block, under the backend's 1 MB body limit
const MIN_ARTICLE = 500; // characters: below this Readability's pick is ignored and the whole visible page is read

type Rgb = [number, number, number];
const NAMED: Record<string, Rgb> = { white: [255, 255, 255], black: [0, 0, 0] };

/** `rgb()`/`rgba()`, `#rgb`, `#rrggbb`, white or black; null for transparent or anything else. */
function colour(value: string): Rgb | null {
  const v = value.trim().toLowerCase();
  if (v in NAMED) return NAMED[v] ?? null;
  const rgb = /^rgba?\(\s*(\d+)[\s,]+(\d+)[\s,]+(\d+)(?:\s*[,/]\s*([\d.]+%?))?\s*\)$/.exec(v);
  if (rgb) return rgb[4] !== undefined && parseFloat(rgb[4]) === 0 ? null : [Number(rgb[1]), Number(rgb[2]), Number(rgb[3])];
  const hex = /^#([0-9a-f]{3}|[0-9a-f]{6})$/.exec(v)?.[1];
  if (!hex) return null;
  const full = hex.length === 3 ? [...hex].map((c) => c + c).join('') : hex;
  return [0, 2, 4].map((i) => parseInt(full.slice(i, i + 2), 16)) as Rgb;
}

const WHITE: Rgb = [255, 255, 255];
const FAINT = 0.1; // below this opacity or colour alpha, text counts as unreadable

/**
 * The alpha of a computed colour: 0 for `transparent`, the alpha part of any colour function (`rgba(… , a)`,
 * `oklch(… / a)`, `color(srgb … / a)`), else 1. ponytail: contrast is compared for rgb colours only; text in
 * another colour space is checked for alpha but not against its background.
 */
function alpha(value: string): number {
  const v = value.trim().toLowerCase();
  if (v === 'transparent') return 0;
  // Fails closed: an alpha part that is `none` or not a finite number counts as 0.
  const part = /\/\s*([^\s)]+)\s*\)$/.exec(v)?.[1] ?? /^rgba\([^,]+,[^,]+,[^,]+,\s*([^\s)]+)\s*\)$/.exec(v)?.[1];
  if (part === undefined) return 1;
  const n = /^([+-]?(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?)(%?)$/.exec(part);
  if (!n) return 0;
  const a = parseFloat(n[1] ?? '0') / (n[2] ? 100 : 1);
  return Number.isFinite(a) ? a : 0;
}

/** The computed properties the checks use, each read once: a read costs ~1.4 µs in Chromium (OP4-PERF-01). */
type Look = {
  display: string;
  visibility: string;
  opacity: number;
  fontSize: number;
  textIndent: number;
  clipPath: string;
  color: string;
  background: string;
  overflow: string;
  position: string;
  transform: string;
};
function look(s: CSSStyleDeclaration): Look {
  const display = s.display;
  // text-indent, overflow and transform do not apply to inline boxes (CSS 2.1 §16.1, §11.1; CSS Transforms 1 §3).
  const inline = display === 'inline';
  return {
    display,
    visibility: s.visibility,
    opacity: parseFloat(s.opacity),
    fontSize: parseFloat(s.fontSize),
    textIndent: inline ? 0 : parseFloat(s.textIndent),
    clipPath: s.clipPath,
    color: s.color,
    background: s.backgroundColor,
    overflow: inline ? 'visible' : s.overflow,
    position: s.position,
    transform: inline ? 'none' : s.transform,
  };
}

/**
 * Hidden by its own style or attributes: what a page can use to hide injected text (OP4-SEC-01). Fails closed:
 * any clip-path counts as hidden. `paper` is the background behind the element, `fade` the ancestors' opacity. ponytail: background images are
 * not seen; text drawn on one in the page's background colour is dropped.
 */
function hiddenBy(el: Element, l: Look | undefined, paper: Rgb, fade: number, ignoreDisplay: boolean, parse: (v: string) => Rgb | null): boolean {
  if (el.getAttribute('aria-hidden') === 'true') return true;
  if (!ignoreDisplay && el.hasAttribute('hidden')) return true;
  if (!l) return false;
  if (!ignoreDisplay && l.display === 'none') return true;
  // Opacity multiplies down the tree: 0.3 inside 0.3 is 0.09. `fade` is the ancestors' product.
  if (l.visibility === 'hidden' || l.visibility === 'collapse' || fade * l.opacity < FAINT) return true;
  if (l.fontSize <= 1 || l.textIndent < -500) return true;
  if (l.clipPath && l.clipPath !== 'none') return true;
  if (fade * l.opacity * alpha(l.color) < FAINT) return true;
  const ink = parse(l.color);
  const fill = parse(l.background) ?? paper;
  return ink !== null && ink.every((c, i) => Math.abs(c - (fill[i] ?? 0)) <= 8);
}

const TINY = 4; // px: a clipping box narrower or shorter than this shows no readable text
const SHRUNK = 0.2; // a transform that draws a box at less than this share of its layout width hides its text

/** A transformed box drawn far smaller than its layout size on either axis, or under TINY px (`scale(1, 0.01)`). */
function scaledAway(el: Element, r: DOMRect): boolean {
  if (r.width < TINY || r.height < TINY) return true;
  const { offsetWidth: w, offsetHeight: h } = el as HTMLElement;
  return (typeof w === 'number' && w > 0 && r.width / w < SHRUNK) || (typeof h === 'number' && h > 0 && r.height / h < SHRUNK);
}

/** Opacity of the ancestors multiplied, through shadow hosts (for the toggles checked before the walk). */
function fadeOf(el: Element | null): number {
  let fade = 1;
  for (let at = el; at; at = at.parentElement ?? ((at.parentNode as ShadowRoot | null)?.host ?? null)) {
    fade *= parseFloat(at.ownerDocument.defaultView?.getComputedStyle(at).opacity ?? '1') || 0;
  }
  return fade;
}

type Box = { left: number; top: number; right: number; bottom: number };
const meet = (a: Box | null, b: Box): Box =>
  a ? { left: Math.max(a.left, b.left), top: Math.max(a.top, b.top), right: Math.min(a.right, b.right), bottom: Math.min(a.bottom, b.bottom) } : b;

/**
 * Rendered (checkVisibility: no box under a closed <details>, content-visibility), and where it can be seen. Layout
 * is read only for elements that can move (positioned, transformed) or clip (overflow): a 1-pixel box, a box
 * parked off-screen, a zero-area clipping or scaled-to-nothing box, or a moved box outside the nearest clipping
 * ancestor (`clip`) hides its text. Returns the clip box for the element's children, or false when hidden.
 * ponytail: static text pushed out of a clipping ancestor by negative margins is not caught.
 */
function placed(el: Element, l: Look | undefined, clip: Box | null): Box | null | false {
  if (l?.display === 'contents') return clip; // no box of its own, but its children render
  if (typeof el.checkVisibility === 'function' && !el.checkVisibility()) return false;
  if (!l) return clip;
  const clips = l.overflow !== 'visible';
  const transformed = l.transform !== 'none';
  const moves = l.position !== 'static' || transformed;
  if (!clips && !moves) return clip;
  if (l.position === 'absolute') {
    const cut = el.ownerDocument.defaultView?.getComputedStyle(el).clip;
    if (cut && cut !== 'auto') return false; // the clip: rect() idiom
  }
  const view = el.ownerDocument.defaultView;
  const r = el.getBoundingClientRect();
  const empty = r.width === 0 || r.height === 0;
  if (moves) {
    if ((r.width > 0 || r.height > 0) && r.width <= 1 && r.height <= 1) return false;
    if (r.right + (view?.scrollX ?? 0) <= 0 || r.bottom + (view?.scrollY ?? 0) <= 0) return false;
    if (transformed && (empty || scaledAway(el, r))) return false;
    if (clip && (r.right <= clip.left || r.left >= clip.right || r.bottom <= clip.top || r.top >= clip.bottom)) return false;
  }
  if (clips && (r.width < TINY || r.height < TINY)) return false; // a clipping box too small to show a line of text
  return clips ? meet(clip, r) : clip;
}

function createParser() {
  const colours = new Map<string, Rgb | null>();
  return (value: string): Rgb | null => {
    if (!colours.has(value)) colours.set(value, colour(value));
    return colours.get(value) ?? null;
  };
}

/** The background behind `el`, walking up (used for the few toggles checked before the walk). */
function backgroundOf(el: Element | null, parse: (v: string) => Rgb | null): Rgb {
  for (let at = el; at; at = at.parentElement ?? ((at.parentNode as ShadowRoot | null)?.host ?? null)) {
    const fill = parse(at.ownerDocument.defaultView?.getComputedStyle(at).backgroundColor ?? '');
    if (fill) return fill;
  }
  return WHITE;
}

/** The nodes an element renders, last first (the walk pops them back into order). Open shadow roots and slots. */
function pushChildren(n: Node, push: (child: Node) => void): void {
  if (n.nodeType === 1) {
    const el = n as Element;
    if (el.shadowRoot) {
      for (let c = el.shadowRoot.lastChild; c; c = c.previousSibling) push(c);
      return;
    }
    if (el.localName === 'slot') {
      const assigned = (el as HTMLSlotElement).assignedNodes({ flatten: true });
      if (assigned.length > 0) {
        for (let i = assigned.length - 1; i >= 0; i--) push(assigned[i] as Node);
        return;
      }
    }
  }
  for (let c = n.lastChild; c; c = c.previousSibling) push(c);
}

/**
 * Where an element sits: `page` (all checks), `root` (a collapsed region or a closed <details>' content: its own
 * display is the collapse, so only its other styles count) or `inside` (below a root: its own styles count,
 * layout does not exist while collapsed).
 */
type Place = 'page' | 'root' | 'inside';

interface Visitor<H> {
  enter(el: Element, parent: H): H;
  text(data: string, parent: H): void;
  exit(handle: H): void;
}
type Item<H> = { node: Node; parent: H; where: Place; depth: number; paper: Rgb; fade: number; clip: Box | null } | { done: H };

/**
 * Visits what is visible below `top`, in document order. With `checks` off (an inert copy, which has no styles or
 * layout) every element is visited. One style read per element (OP4-PERF-01).
 */
function walk<H>(top: Node, root: H, visitor: Visitor<H>, checks: boolean): void {
  const doc = top.ownerDocument ?? (top as Document);
  const view = doc.defaultView;
  const parse = createParser();
  const regions = new Set<string>();
  if (checks) {
    for (const toggle of doc.querySelectorAll('[aria-expanded="false"][aria-controls]')) {
      const style = view?.getComputedStyle(toggle);
      const l = style ? look(style) : undefined;
      // The walk has not reached the toggle yet, so its ancestors are checked here: their opacity, visibility and display.
      const ancestorsShow = typeof toggle.checkVisibility !== 'function' || toggle.checkVisibility({ opacityProperty: true, visibilityProperty: true });
      const shown =
        ancestorsShow && !hiddenBy(toggle, l, backgroundOf(toggle.parentElement, parse), fadeOf(toggle.parentElement), false, parse) && placed(toggle, l, null) !== false;
      if (shown) for (const id of (toggle.getAttribute('aria-controls') ?? '').split(/\s+/)) if (id) regions.add(id);
    }
  }
  const stack: Item<H>[] = [];
  const base = checks && top.nodeType === 1 ? backgroundOf(top as Element, parse) : WHITE;
  pushChildren(top, (node) => stack.push({ node, parent: root, where: 'page', depth: 0, paper: base, fade: 1, clip: null }));
  let count = 0;
  for (let item = stack.pop(); item && count < MAX_NODES; item = stack.pop()) {
    if ('done' in item) {
      visitor.exit(item.done);
      continue;
    }
    const { node, parent, where, depth, paper, fade, clip } = item;
    count++;
    if (node.nodeType === 3) {
      visitor.text((node as Text).data, parent);
      continue;
    }
    if (node.nodeType !== 1 || depth > MAX_DEPTH) continue;
    const el = node as Element;
    if (SKIP.has(el.localName) || el.getAttribute('role') === 'navigation') continue;
    const place: Place = where === 'page' && el.id && regions.has(el.id) ? 'root' : where;
    const style = checks ? view?.getComputedStyle(el) : undefined;
    const l = style ? look(style) : undefined;
    if (checks && hiddenBy(el, l, paper, fade, place === 'root', parse)) continue;
    // Inside a collapsed region there is no layout to read: only its own styles count.
    const inner = checks && place === 'page' ? placed(el, l, clip) : clip;
    if (inner === false) continue;
    const handle = visitor.enter(el, parent);
    stack.push({ done: handle });
    const fill = (l && parse(l.background)) ?? paper;
    const closedDetails = el.localName === 'details' && !(el as HTMLDetailsElement).open;
    pushChildren(el, (child) => {
      // A closed <details> hides everything but its summary; that summary is the visible toggle.
      const toggle = child.nodeType === 1 && (child as Element).localName === 'summary';
      const next: Place = place !== 'page' ? 'inside' : closedDetails && !toggle ? 'root' : 'page';
      stack.push({ node: child, parent: handle, where: next, depth: depth + 1, paper: fill, fade: fade * (l?.opacity ?? 1), clip: inner });
    });
  }
}

/** Copies the visible part of `doc.body` into a new inert document (for Readability). */
export function visibleCopy(doc: Document): Document {
  const inert = doc.implementation.createHTMLDocument('');
  walk<Element>(doc.body ?? doc.documentElement, inert.body, {
    enter(el, parent) {
      const copy = inert.createElement(el.localName);
      if (el.id) copy.id = el.id;
      const cls = el.getAttribute('class');
      if (cls) copy.setAttribute('class', cls);
      const href = el.localName === 'a' ? el.getAttribute('href') : null;
      if (href && doiOf(href)) copy.setAttribute('href', href); // KG2: a reference's DOI link survives Readability
      return parent.appendChild(copy);
    },
    text: (data, parent) => void parent.appendChild(inert.createTextNode(data)),
    exit: () => undefined,
  }, true);
  return inert;
}

const DOI_HOSTS = new Set(['doi.org', 'dx.doi.org', 'www.doi.org']);

/** The DOI a doi.org link points to, or null. */
function doiOf(href: string): string | null {
  try {
    const u = new URL(href);
    if (!DOI_HOSTS.has(u.hostname)) return null;
    const doi = decodeURIComponent(u.pathname.slice(1)).toLowerCase();
    return doi.length <= 256 && /^10\.\d{4,9}\/\S+$/.test(doi) ? doi : null;
  } catch {
    return null;
  }
}

/**
 * Plain-text blocks in document order. Every element that is not inline starts and ends a block; a block takes its
 * element's tag when that is a block tag (`li`, `td`, `h2`…) and `p` otherwise.
 */
function blocksOf(top: Node, checks: boolean): PageBlock[] {
  const out: PageBlock[] = [];
  let run = '';
  let tag = 'p';
  let dois: string[] = [];
  const flush = () => {
    if (run.trim()) {
      const name = tag as PageBlock['tag'];
      const block: PageBlock = { tag: name, level: /^h[1-6]$/.test(name) ? Number(name[1]) : null, text: run.slice(0, BLOCK_MAX) };
      out.push(dois.length ? { ...block, dois } : block);
    }
    run = '';
    dois = [];
  };
  type Handle = { tag: string; block: boolean };
  walk<Handle>(top, { tag: 'p', block: true }, {
    enter(el, parent) {
      const name = el.localName;
      if (name === 'br') {
        run += '\n';
        return { tag: parent.tag, block: false };
      }
      if (name === 'a') {
        const doi = doiOf(el.getAttribute('href') ?? '');
        if (doi && !dois.includes(doi) && dois.length < MAX_DOIS) dois.push(doi);
      }
      if (INLINE.has(name)) return { tag: parent.tag, block: false };
      flush();
      return { tag: BLOCKS.has(name) ? name : 'p', block: true };
    },
    text(data, parent) {
      if (!run) tag = parent.tag;
      run += data;
    },
    exit: (h) => h.block && flush(),
  }, checks);
  flush();
  return out;
}

/** The blocks of an element of an inert copy (Readability's pick). */
export const linearise = (root: Element): PageBlock[] => blocksOf(root, false);

/** Keeps blocks in order until the request would pass the backend's body limit or block count. */
function fit(blocks: PageBlock[]): PageBlock[] {
  const encoder = new TextEncoder();
  let size = 0;
  const kept: PageBlock[] = [];
  for (const b of blocks) {
    size += encoder.encode(b.text).length + 48;
    if (size > BODY_BUDGET || kept.length >= MAX_BLOCKS) break;
    kept.push(b);
  }
  return kept;
}

/**
 * OP4: the page's visible text, read when the student asks for it. A page with section headings goes as it is:
 * the backend keeps only text under known headings. Readability picks the article only on pages without headings,
 * where everything would otherwise become the abstract; on a 60k-node page it costs ~0.7 s (OP4-PERF-01).
 */
export function readPageText(doc: Document): PageText {
  const lang = doc.documentElement.getAttribute('lang');
  const page = (blocks: PageBlock[]): PageText => ({ lang: lang ? lang.slice(0, 35) : null, blocks: fit(blocks) });
  const top = doc.body ?? doc.documentElement;
  const direct = blocksOf(top, true);
  if (direct.filter((b) => b.level !== null).length >= 2) return page(direct);
  try {
    const inert = visibleCopy(doc);
    const content = new Readability<Node>(inert, { serializer: (n) => n, charThreshold: MIN_ARTICLE }).parse()?.content;
    if (content && content.nodeType === 1 && (content.textContent ?? '').trim().length >= MIN_ARTICLE) return page(linearise(content as Element));
  } catch {
    // Readability failed on this page: the whole visible page goes instead.
  }
  return page(direct);
}
