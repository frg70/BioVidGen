"""KG2 (ADR-0015 idea graph): the paper's reference list as identifiers, and the references a sentence cites.

The owner (2026-12-11): papers are the references where an idea was first present and later used. A sentence that
states an idea with a citation marker names the reference it came from; this module finds which. Rules only: numeric
markers ("[4]", "[3, 5]", "[4-6]", also in round brackets) and author-year ("(Smith et al., 2020)",
"Smith et al. (2020)"). Superscript markers are lost in page text and are not read.
"""

import re
import unicodedata

from ..summary.contracts import Reference

MAX_REFS = 500
MAX_RANGE = 50  # "[1-400]" is not a citation
_NUMBER = re.compile(r"^\s*(?:\[(\d{1,4})\]|(\d{1,4})[.)])\s*")
_DOI = re.compile(r"10\.\d{4,9}/[^\s\"<>]+", re.I)
_YEAR = re.compile(r"\b(19\d{2}|20\d{2})[a-z]?\b")
_NAME = re.compile(r"[^\W\d_][\w'\u2019-]*")
# "[4]" or "(4)" (Frontiers, Vancouver). Only numbers in the list count, so "(2015)" or "(99)" give nothing.
_RANGE = r"\s*\d{1,4}\s*(?:[-\u2013]\s*\d{1,4}\s*)?"
_BRACKET = re.compile(rf"[\[(]({_RANGE}(?:,{_RANGE})*)[\])]")
_PAREN = re.compile(r"\(([^()]*\b(?:19|20)\d{2}[a-z]?\b[^()]*)\)")
_NARRATIVE = re.compile(
    r"([^\W\d_][\w'\u2019-]*)(?: et al\.?| (?:and|y|e|&) [^\W\d_][\w'\u2019-]*)? \(((?:19|20)\d{2})[a-z]?\)"
)


def _fold(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c)).casefold()


def _doi(text: str) -> tuple[str | None, int]:
    m = _DOI.search(text)
    if m is None:
        return None, len(text)
    doi = m[0].rstrip(".,;:")
    for close, open_ in ((")", "("), ("]", "[")):
        if doi.endswith(close) and doi.count(close) > doi.count(open_):
            doi = doi[:-1].rstrip(".,;:")
    return doi.lower(), m.start()


def parse(entries: list[str], links: list[list[str]] | None = None) -> list[Reference]:
    """Each entry: its number ("1." or "[1]", else its place in the list), DOI (printed, else its links'), first
    author's surname and year (the first year before the DOI, so digits inside a DOI never count). An entry with no
    number and no year is a link block ("View Article", "Google Scholar"), not a reference: its DOI goes to the
    reference before it, if that one has none. A block that is only a number ("1.") labels the entry after it."""
    out: list[Reference] = []
    label: int | None = None
    for entry, dois in zip(entries, links or [[] for _ in entries], strict=True):
        m = _NUMBER.match(entry)
        rest = entry[m.end() :] if m else entry
        if m and not rest.strip():
            label = int(m[1] or m[2])
            continue
        doi, at = _doi(rest)
        doi = doi or (dois[0].lower() if dois else None)
        year = _YEAR.search(rest[:at])
        if not m and not year:
            if out and out[-1].doi is None and doi:
                out[-1] = out[-1].model_copy(update={"doi": doi})
            continue
        if len(out) == MAX_REFS:
            break
        name = _NAME.search(rest)
        n = int(m[1] or m[2]) if m else label or len(out) + 1
        label = None
        author = _fold(name[0]) if name else None
        out.append(Reference(n=n, doi=doi, author=author, year=int(year[1]) if year else None))
    return out


def cited(sentence: str, refs: list[Reference]) -> list[str]:
    """DOIs of the references the sentence's markers point to, in the order they appear, once each."""
    by_n = {r.n: r for r in refs}
    found: list[tuple[int, Reference]] = []
    for m in _BRACKET.finditer(sentence):
        for part in m[1].split(","):
            a, _, b = part.replace("\u2013", "-").partition("-")
            lo, hi = int(a), int(b) if b.strip() else int(a)
            if 0 <= hi - lo <= MAX_RANGE:
                found += [(m.start(), by_n[k]) for k in range(lo, hi + 1) if k in by_n]
    for m in _PAREN.finditer(sentence):
        for part in m[1].split(";"):
            name, year = _NAME.search(part), _YEAR.search(part)
            if name and year:
                found += [(m.start(), r) for r in _match(refs, name[0], int(year[1]))]
    for m in _NARRATIVE.finditer(sentence):
        found += [(m.start(), r) for r in _match(refs, m[1], int(m[2]))]
    out: list[str] = []
    for _, r in sorted(found, key=lambda x: x[0]):
        if r.doi and r.doi not in out:
            out.append(r.doi)
    return out


def _match(refs: list[Reference], name: str, year: int) -> list[Reference]:
    folded = _fold(name)
    return [r for r in refs if r.author == folded and r.year == year]
