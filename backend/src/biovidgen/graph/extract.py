"""KG1 extraction: pure functions from ArticleText to facts, each with the sentence it came from.

Every quote is a slice of the section text, so it is verbatim by construction (rule 5). Nothing here guesses a value
the text does not state; sample sizes are candidates for the student to choose from (FMEA "n screened vs analysed").
"""

import bisect
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from ..summary.contracts import ArticleText, u16_len
from .contracts import Quote

LEXICON = json.loads((Path(__file__).parent / "lexicon.json").read_text("utf-8"))
LEXICON_VERSION: str = LEXICON["version"]

ORDER = ("abstract", "introduction", "methods", "results", "discussion", "conclusions", "declarations")
SECTIONS_FOR = {
    "sample_size": ("abstract", "methods", "results"),
    "gap": ("introduction", "abstract"),
    "aim": ("introduction", "abstract", "methods"),
    "contribution": ("discussion", "conclusions", "abstract"),
    "limitation": ("discussion", "conclusions"),
    "coi": tuple(reversed(ORDER)),  # declarations first: where OP4 puts the back matter (D39)
}
# The caps bound a paper to 3 + 5 + len(methods) + 23 facts (58 with lexicon v2); no separate total cap.
CAP = {"design": 3, "sample_size": 5, "gap": 5, "aim": 5, "contribution": 5, "limitation": 5, "coi": 3}
MIN_CHARS, MIN_WORDS = 20, 4  # as OP5V quotes: shorter is a heading, not a statement
MAX_ASSUMED = 30

NO_SPLIT_AFTER = {
    "al",
    "e.g",
    "i.e",
    "eg",
    "ie",
    "fig",
    "figs",
    "vs",
    "approx",
    "no",
    "p",
    "dr",
    "mr",
    "mrs",
    "ref",
    "refs",
    "eq",
    "ca",
    "cf",
    "et",
    "st",
    "vol",
    "pp",
}
_BOUNDARY = re.compile(r"[.!?][\"\u201d\u2019)\]]*\s+(?=[A-ZÁÉÍÓÚÑ(\[¿¡\"\u201c])")
_WORD_BEFORE = re.compile(r"([A-Za-z.]+)$")


DASHES = "-\u2010\u2011\u2012\u2013\u2014\u2212"


def _flex(cue: str) -> str:
    """A cue as a regex: any run of spaces matches \\s+, any dash matches any dash or a space ("case-control")."""
    out = []
    for ch in cue:
        if ch == " ":
            out.append(r"\s+")
        elif ch in DASHES:
            out.append(f"[{DASHES}\\s]")
        else:
            out.append(re.escape(ch))
    return "".join(out)


class _Phrases:
    """Whole-word, case-insensitive phrase match. `first` holds each phrase's longest word, lower case: a section
    without any of them skips the regex (an alternation with no literal prefix is tried at every position)."""

    def __init__(self, cues: list[str]) -> None:
        parts = sorted({_flex(c) for c in cues}, key=len, reverse=True)
        self.pattern = re.compile(rf"(?<!\w)(?:{'|'.join(parts)})(?!\w)", re.IGNORECASE)
        self.first = {max(re.split(f"[{DASHES}\\s]+", c.lower()), key=len) for c in cues}


def _phrases(cues: list[str]) -> _Phrases:
    return _Phrases(cues)


DESIGNS = [(d["key"], d["name"], _phrases(d["cues"])) for d in LEXICON["designs"]]
METHODS = [(m["key"], m["name"], _phrases(m["cues"])) for m in LEXICON["methods"]]
CUES = {k: _phrases(v) for k, v in LEXICON["cues"].items()}
_NOUNS = "|".join(sorted((re.escape(n) for n in LEXICON["sample_nouns"]), key=len, reverse=True))
_NUM = r"\d{1,3}(?:,\d{3})+|\d+"
N_EQUALS = re.compile(rf"(?<!\w)[nN]\s*=\s*({_NUM})(?![\d.,]?\d)")
N_NOUN = re.compile(
    rf"(?<![\w.,])({_NUM})\s+(?:(?!million|thousand|percent|per|years?|months?|weeks?|days?|años|meses)[a-záéíóúñ-]+\s+)?"
    rf"(?:{_NOUNS})(?!\w)",
    re.IGNORECASE,
)
# Two capitals at least (T2DM, HbA1c, mRNA, COVID-19): plain words never match, so the scan stays cheap.
_TOKEN = re.compile(r"(?<![\w-])[a-z0-9]*[A-Z][A-Za-z0-9]*[A-Z][A-Za-z0-9]*(?:-[A-Za-z0-9]+)*(?![\w-])")
_PAREN = re.compile(r"\(([A-Za-z0-9][A-Za-z0-9-]{1,11})\)")
STOP = set(LEXICON["abbreviation_stop"])


@dataclass(frozen=True)
class Fact:
    kind: str
    label: str
    key: str | None
    quote: Quote


@dataclass
class Extracted:
    facts: list[Fact] = field(default_factory=list)
    defined: dict[str, tuple[str, Quote]] = field(default_factory=dict)  # short form -> (long form, sentence)
    assumed_abbreviations: dict[str, Quote] = field(default_factory=dict)  # used, never expanded -> first use


def sentences(text: str) -> list[tuple[int, int]]:
    """[start, end) of each sentence, trimmed. Splits on newlines and on .!? followed by space and a capital."""
    out: list[tuple[int, int]] = []
    pos = 0
    for line in text.split("\n"):
        cut = 0
        for m in _BOUNDARY.finditer(line):
            before = _WORD_BEFORE.search(line, max(0, m.start() - 12), m.start())
            if before and before.group(1).lower().strip(".") in NO_SPLIT_AFTER:
                continue
            _add(out, line, pos, cut, m.start() + len(m.group(0).rstrip()))
            cut = m.end()
        _add(out, line, pos, cut, len(line))
        pos += len(line) + 1
    return out


def _add(out: list[tuple[int, int]], line: str, pos: int, a: int, b: int) -> None:
    seg = line[a:b]
    stripped = seg.strip()
    if stripped:
        lead = len(seg) - len(seg.lstrip())
        out.append((pos + a + lead, pos + a + lead + len(stripped)))


class _Section:
    def __init__(self, name: str, text: str) -> None:
        self.name = name
        self.text = text
        self.spans = sentences(text)
        self.starts = [a for a, _ in self.spans]
        self.low = text.lower()  # for the cheap pre-check only; offsets always come from `text`

    def at(self, index: int) -> int | None:
        """The sentence holding character `index`, or None if it falls between sentences."""
        j = bisect.bisect_right(self.starts, index) - 1
        return j if j >= 0 and index < self.spans[j][1] else None

    def quote(self, j: int) -> Quote:
        a, b = self.spans[j]
        start = u16_len(self.text[:a])
        return Quote(section=self.name, start=start, end=start + u16_len(self.text[a:b]), text=self.text[a:b])

    def hits(self, phrases: _Phrases) -> list[int]:
        """Sentence numbers with a match, in order, once each."""
        if not any(w in self.low for w in phrases.first):
            return []
        found = {j for m in phrases.pattern.finditer(self.text) if (j := self.at(m.start())) is not None}
        return sorted(found)


def extract(article: ArticleText) -> Extracted:
    secs = {n: _Section(n, article.sections[n].text) for n in ORDER if n in article.sections}  # type: ignore[index]
    out = Extracted()
    out.facts += _designs(secs)
    out.facts += _sample_sizes(secs)
    out.facts += _methods(secs)
    for kind in ("gap", "aim", "contribution", "limitation", "coi"):
        out.facts += _cue_sentences(secs, kind)
    _abbreviations(secs, out)
    return out


def _designs(secs: dict[str, _Section]) -> list[Fact]:
    """Abstract and methods first; the rest only when those name no design. Per sentence the first lexicon entry
    wins, so a meta-analysis of cohort studies is a meta-analysis."""
    for group in (("abstract", "methods"), ("introduction", "results", "discussion", "conclusions")):
        facts: list[Fact] = []
        seen: set[str] = set()
        for name in group:
            if name not in secs:
                continue
            s = secs[name]
            best: dict[int, int] = {}
            for rank, (_, _, pattern) in enumerate(DESIGNS):
                for j in s.hits(pattern):
                    best.setdefault(j, rank)
            for j in sorted(best):
                key, label, _ = DESIGNS[best[j]]
                if key not in seen and len(facts) < CAP["design"]:
                    seen.add(key)
                    facts.append(Fact("design", label, key, s.quote(j)))
        if facts:
            return facts
    return []


def _sample_sizes(secs: dict[str, _Section]) -> list[Fact]:
    """Abstract, then methods, then results; inside a section in text order, so a total stated first comes first.
    Candidates only: the student picks (FMEA "n screened vs analysed")."""
    facts: list[Fact] = []
    seen: set[str] = set()
    for name in SECTIONS_FOR["sample_size"]:
        if name not in secs:
            continue
        s = secs[name]
        found = [(m.start(), m, False) for m in N_EQUALS.finditer(s.text)]
        found += [(m.start(), m, True) for m in N_NOUN.finditer(s.text)]
        for _, m, noun in sorted(found, key=lambda x: x[0]):
            written = m.group(1)
            value = written.replace(",", "")
            if noun and 1900 <= int(value) <= 2100:
                continue  # a year before a noun ("in 2021 adults")
            j = s.at(m.start())
            if j is None or value in seen or int(value) == 0:
                continue
            seen.add(value)
            facts.append(Fact("sample_size", written, value, s.quote(j)))
    return facts[: CAP["sample_size"]]


def _methods(secs: dict[str, _Section]) -> list[Fact]:
    facts = []
    for key, label, pattern in METHODS:
        for name in ORDER:
            if name in secs and (hits := secs[name].hits(pattern)):
                facts.append(Fact("statistic", label, key, secs[name].quote(hits[0])))
                break
    return facts


def _cue_sentences(secs: dict[str, _Section], kind: str) -> list[Fact]:
    facts: list[Fact] = []
    seen: set[str] = set()
    for name in SECTIONS_FOR[kind]:
        if name not in secs:
            continue
        for j in secs[name].hits(CUES[kind]):
            q = secs[name].quote(j)
            if len(q.text) < MIN_CHARS or len(q.text.split()) < MIN_WORDS:
                continue  # a heading ("Conflicts of Interest", "Limitations"), not a statement
            if q.text not in seen and len(facts) < CAP[kind]:
                seen.add(q.text)
                facts.append(Fact(kind, q.text, None, q))
    return facts


def long_form(short: str, before: str) -> str | None:
    """Schwartz & Hearst (2003): match the short form's characters right to left in the words before it; the first
    character must start a word."""
    s, i = len(short) - 1, len(before) - 1
    while s >= 0:
        c = short[s].lower()
        if not c.isalnum():
            s -= 1
            continue
        while i >= 0 and (before[i].lower() != c or (s == 0 and i > 0 and before[i - 1].isalnum())):
            i -= 1
        if i < 0:
            return None
        i -= 1
        s -= 1
    start = before.rfind(" ", 0, i + 1) + 1
    found = before[start:].strip()
    return found if len(found) > len(short) and short.lower() not in found.lower() else None


def _is_abbreviation(token: str) -> bool:
    letters = sum(c.isupper() for c in token)
    if token in STOP or letters < 2 or len(token) > 12 or token.isdigit():
        return False
    return not (token.isalpha() and token.isupper() and len(token) >= 7)  # BACKGROUND, CONCLUSIONS


def _abbreviations(secs: dict[str, _Section], out: Extracted) -> None:
    for name in ORDER:
        if name not in secs:
            continue
        s = secs[name]
        for m in _PAREN.finditer(s.text):
            short = m.group(1)
            j = s.at(m.start())
            if j is None or short in out.defined or not _is_abbreviation(short):
                continue
            a = s.spans[j][0]
            words = s.text[a : m.start()].split()
            window = " ".join(words[-min(len(short) + 5, 2 * len(short)) :])
            found = long_form(short, window)
            if found:
                out.defined[short] = (found, s.quote(j))
    for name in ORDER:
        if name not in secs:
            continue
        s = secs[name]
        for m in _TOKEN.finditer(s.text):
            t = m.group(0)
            if not _is_abbreviation(t) or t in out.defined or t.rstrip("s") in out.defined:
                continue
            if t in out.assumed_abbreviations or len(out.assumed_abbreviations) >= MAX_ASSUMED:
                continue
            j = s.at(m.start())
            if j is not None:
                out.assumed_abbreviations[t] = s.quote(j)
