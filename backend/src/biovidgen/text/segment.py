"""OP4 segmenter (D40): the page's visible text blocks, in document order, → ArticleText v2.

Headings start sections; a deeper heading stays inside the section it falls in. References and supplementary lists
are dropped from the text; the reference entries are kept as identifiers (KG2, `references.py`). With no known
heading the text is one abstract, split when it is a structured abstract (LABEL: text).
"""

import hashlib
import json
import re
import unicodedata
from pathlib import Path

from ..summary.contracts import SECTION_NAMES, ArticleSection, ArticleText, SectionName
from . import references as rf
from .contracts import HEADINGS, MAX_BLOCKS, TextBlocks

__all__ = ["HEADINGS_VERSION", "MAX_BLOCKS", "MAX_CHARS", "key", "match_heading", "segment"]

MAX_CHARS = 200_000  # all section texts together, separators included
USABLE_MIN = 300  # characters of methods and of results
BODY = ("introduction", "methods", "results", "discussion", "conclusions")
IMRAD = tuple(n for n in SECTION_NAMES if n != "declarations")  # declarations is optional: never "missing"

_NUMBER = re.compile(r"^(?:(?:\d+(?:\.\d+)*|[ivxlcdm]+)[.)]\s*|\d+(?:\.\d+)*\s+)")
_LABEL = re.compile(r"(?:^|(?<=[.!?]\s)|(?<=\n))([^\W\d_]+(?: [^\W\d_&]+| &){0,4}) ?: ")


def key(heading: str) -> str:
    """Accents, case, a leading section number and a trailing colon or full stop do not matter."""
    s = "".join(c for c in unicodedata.normalize("NFKD", heading) if not unicodedata.combining(c)).casefold()
    s = " ".join(s.split())
    return _NUMBER.sub("", s, count=1).rstrip(":. ")


def _load() -> tuple[str, dict[str, tuple[SectionName, SectionName | None]], frozenset[str], frozenset[str]]:
    raw = json.loads((Path(__file__).parent / "headings.json").read_text("utf-8"))
    table: dict[str, tuple[SectionName, SectionName | None]] = {}
    for name, langs in raw["sections"].items():
        for words in langs.values():
            table.update({key(w): (name, None) for w in words})
    table.update({key(w): (a, b) for w, (a, b) in raw["merged"].items()})
    refs = frozenset(key(w) for w in raw["references"])
    return raw["version"], table, frozenset(key(w) for w in raw["skip"]) | refs, refs


HEADINGS_VERSION, _TABLE, _SKIP, _REFS = _load()


def match_heading(heading: str) -> tuple[SectionName, SectionName | None] | None:
    return _TABLE.get(key(heading))


def _clean(text: str) -> str:
    """NFC, no soft hyphens, whitespace runs collapsed; a tab run on one line (a table row) stays a tab."""
    text = unicodedata.normalize("NFC", text.replace("­", ""))
    return re.sub(r"\s+", lambda m: "\t" if "\t" in m[0] and "\n" not in m[0] else " ", text).strip()


class _Sections:
    """Section texts in paper order, cut whole-block at MAX_CHARS."""

    def __init__(self) -> None:
        self.parts: dict[SectionName, list[str]] = {}
        self.heading: dict[SectionName, str | None] = {}
        self.merged: dict[SectionName, SectionName | None] = {}
        self.size = 0
        self.truncated = False

    def add(self, name: SectionName, heading: str | None, merged: SectionName | None, text: str) -> None:
        cost = len(text) + (2 if name in self.parts else 0)
        if self.truncated or self.size + cost > MAX_CHARS:
            self.truncated = True
            return
        self.size += cost
        if name not in self.parts:
            self.parts[name], self.heading[name], self.merged[name] = [], heading, merged
        self.parts[name].append(text)


def _walk(
    items: list[tuple[int | None, str, list[str]]],
) -> tuple[_Sections, list[str], list[str], list[list[str]]]:
    """Returns the sections found under known headings, the text blocks outside references and similar lists, and the
    blocks under a references heading (one entry each) with their links' DOIs."""
    out = _Sections()
    loose: list[str] = []
    entries: list[str] = []
    links: list[list[str]] = []
    in_refs = False
    state: str = "none"  # none | section | skip | unknown
    current: tuple[SectionName, str, SectionName | None] | None = None
    depth = 0
    for level, text, dois in items:
        if level is None:
            if state == "skip" and in_refs:
                entries.append(text)
                links.append(dois)
            if state != "skip":
                loose.append(text)
            if state == "section" and current:
                out.add(current[0], current[1], current[2], text)
            continue
        match = match_heading(text)
        inside = state in ("section", "skip") and level > depth
        if inside:
            if state == "section" and current and key(text) not in _SKIP:
                out.add(current[0], current[1], current[2], text)  # a sub-heading is part of its section's text
                continue
            if state == "skip":
                continue
        if key(text) in _SKIP:
            state, depth, in_refs = "skip", level, key(text) in _REFS
        elif match:
            state, depth, current = "section", level, (match[0], text, match[1])
        else:
            state, depth = "unknown", level
    return out, loose, entries, links


def _structured(text: str) -> dict[SectionName, list[str]] | None:
    """BACKGROUND: … METHODS: … → sections, when the text starts with a known label and has at least two."""
    labels = [m for m in _LABEL.finditer(text) if match_heading(m[1])]
    if len(labels) < 2 or labels[0].start() != 0:
        return None
    got: dict[SectionName, list[str]] = {}
    for m, nxt in zip(labels, [*labels[1:], None], strict=True):
        piece = text[m.end() : nxt.start() if nxt else len(text)].strip()
        if piece:
            got.setdefault(match_heading(m[1])[0], []).append(piece)  # type: ignore[index]
    return got


def segment(page: TextBlocks) -> ArticleText:
    items = [(int(b.tag[1]) if b.tag in HEADINGS else None, _clean(b.text), b.dois) for b in page.blocks]
    found, loose, entries, links = _walk([x for x in items if x[1]])
    if found.parts:
        sections = {n: (found.heading[n], found.merged[n], found.parts[n]) for n in found.parts}
        truncated = found.truncated
    else:
        whole = "\n\n".join(loose)
        split = _structured(whole)
        fallback = _Sections()
        for name, parts in (split or ({"abstract": loose} if loose else {})).items():
            for part in parts:
                fallback.add(name, None, None, part)
        sections = {n: (None, None, fallback.parts[n]) for n in fallback.parts}
        truncated = fallback.truncated
    texts = {n: "\n\n".join(parts) for n, (_, _, parts) in sections.items()}
    source = "dom" if any(n in BODY for n in texts) and found.parts else "abstract_only"
    covered = set(texts) | {m for _, m, _ in sections.values() if m}
    canonical = json.dumps(texts, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    lang = (page.lang or "").split("-")[0].lower()
    return ArticleText(
        doi_norm=page.doi.strip().lower(),
        contentHash=hashlib.sha256(canonical.encode()).hexdigest(),
        source=source,
        sections={n: ArticleSection(text=texts[n], headingSeen=h, mergedWith=m) for n, (h, m, _) in sections.items()},
        missing=[n for n in IMRAD if n not in covered],
        language=lang if re.fullmatch(r"[a-z]{2,3}", lang) else None,
        usable=source == "dom" and all(len(texts.get(n, "")) >= USABLE_MIN for n in ("methods", "results")),
        truncated=truncated,
        headingsVersion=HEADINGS_VERSION,
        schemaVersion=2,
        references=rf.parse(entries, links),
    )
