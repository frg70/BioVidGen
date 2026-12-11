"""KG1 criba: fixed questions answered from the paper graph. Reads only. Each item says where it comes from: the
paper (a verbatim sentence), the landscape (OpenAlex ids) or background (knowledge the paper assumes, not from it).
No answer rates the paper (rule 10)."""

import bisect
import json
from pathlib import Path
from typing import Literal

from ..db import connect
from ..summary.normaliser import Normalised, find_quote, normalize, normalize_with_map
from .build import SECTIONS, recent_text
from .contracts import CribaAnswer, Item, Quote, Source
from .extract import ORDER, _Section

# The question texts live in the extension's _locales (cribaQ_*), the only place they are shown.
QUESTIONS = (
    "DESIGN",
    "SAMPLE",
    "STATISTICS",
    "COI",
    "GAP",
    "AIM",
    "CONTRIBUTION",
    "LIMITATIONS",
    "ASSUMED",
    "ABBREVIATION",
    "MENTIONS",
    "FIELD",
    "BUILDS_ON",
    "CITED_BY",
    "RELATED",
    "CONNECTIONS",
    "SECTIONS",
    "IDEAS_USED",
    "IDEAS_ADDED",
)
NEEDS_ARG = {"ABBREVIATION", "MENTIONS"}
FACT_KIND = {
    "SAMPLE": "sample_size",
    "COI": "coi",
    "GAP": "gap",
    "AIM": "aim",
    "CONTRIBUTION": "contribution",
    "LIMITATIONS": "limitation",
}
WORK_REL = {"BUILDS_ON": "CITES", "CITED_BY": "CITED_BY", "RELATED": "RELATED"}
SHARED = {
    "CITES": "cita",
    "IN_TOPIC": "tema",
    "HAS_DESIGN": "diseño",
    "USES_METHOD": "método",
    "DEFINES": "sigla",
    "ASSUMES": "sigla",
}
MAX_ARG = 100
MAX_MENTIONS = 20
MAX_CONNECTIONS = 20

Code = Literal["NOT_BUILT", "BAD_QUESTION"]


def answer(db: Path, doi: str, question: str, arg: str | None) -> CribaAnswer | Code:
    if question not in QUESTIONS or (question in NEEDS_ARG and not (arg and len(arg) <= MAX_ARG)):
        return "BAD_QUESTION"
    with connect(db) as c:
        row = c.execute("SELECT body FROM kg_nodes WHERE id = ?", (f"paper:{doi}",)).fetchone()
        if row is None:
            return "NOT_BUILT"
        paper = json.loads(row[0])
        edges = c.execute("SELECT rel, dst, body FROM kg_edges WHERE paper = ? ORDER BY rowid", (doi,)).fetchall()
        items = _items(c, db, doi, paper, [(r, d, json.loads(b)) for r, d, b in edges], question, arg)
    found = items if question != "ABBREVIATION" else [i for i in items if i.provenance == "paper"]
    return CribaAnswer(
        question=question,
        doi=doi,
        items=items,
        notFound=not found,
        landscape=paper["landscape"],
        textSource=paper["source"],
    )


def _q(body: dict) -> Quote:
    return Quote.model_validate(body["quote"])


def _items(c, db: Path, doi: str, paper: dict, edges: list, question: str, arg: str | None) -> list[Item]:
    if question == "DESIGN":
        return [
            Item(text=b["label"], provenance="paper", key=d.partition(":")[2], quote=_q(b))
            for r, d, b in edges
            if r == "HAS_DESIGN"
        ]
    if question == "STATISTICS":
        return [
            Item(text=b["label"], provenance="paper", key=d.partition(":")[2], quote=_q(b))
            for r, d, b in edges
            if r == "USES_METHOD"
        ]
    if question in FACT_KIND:
        kind = FACT_KIND[question]
        return [
            Item(text=_q(b).text, provenance="paper", key=b["key"], quote=_q(b))
            for r, _, b in edges
            if r == "FACT" and b["kind"] == kind
        ]
    if question == "ASSUMED":
        names = _labels(c, [d for r, d, _ in edges if r in ("HAS_DESIGN", "USES_METHOD", "ASSUMES")])
        items = [
            Item(text=names.get(d, d), provenance="background", key=d, quote=_q(b))
            for r, d, b in edges
            if r in ("HAS_DESIGN", "USES_METHOD", "ASSUMES")
        ]
        return items + _field(c, edges)
    if question == "ABBREVIATION":
        return _abbreviation(edges, arg or "")
    if question == "MENTIONS":
        return mentions(db, doi, edges, arg or "")
    if question == "FIELD":
        return _field(c, edges)
    if question in WORK_REL:
        return _works(c, [d for r, d, _ in edges if r == WORK_REL[question]])
    if question == "SECTIONS":
        return _sections(c, doi)
    if question == "IDEAS_USED":
        return _ideas(c, edges, "USES")
    if question == "IDEAS_ADDED":
        return _ideas(c, edges, "ADDS")
    return _connections(c, doi)


def _sections(c, doi: str) -> list[Item]:
    """ADR-0015: each section's sentences, in section order, once per section; prerequisite concepts as background."""
    rows = c.execute(
        "SELECT src, rel, dst, body FROM kg_edges WHERE paper = ? AND rel IN ('CONTAINS', 'NEEDS') ORDER BY rowid",
        (doi,),
    ).fetchall()
    names = _labels(c, [d for _, r, d, _ in rows if r == "NEEDS"])
    rank = {f"section:{doi}:{s}": i for i, s in enumerate(SECTIONS)}
    items: list[Item] = []
    seen: set[tuple[str, str, int]] = set()
    for src, rel, dst, body in sorted(rows, key=lambda r: rank.get(r[0], len(SECTIONS))):  # stable: paper order
        name = src.rpartition(":")[2]
        if rel == "NEEDS":
            items.append(Item(text=names.get(dst, dst), provenance="background", key=name))
            continue
        q = _q(json.loads(body))
        if (name, q.section, q.start) not in seen:
            seen.add((name, q.section, q.start))
            items.append(Item(text=q.text, provenance="paper", key=name, quote=q))
    return items


def _ideas(c, edges: list, rel: str) -> list[Item]:
    """KG2: the ideas the paper uses (background, earliest reference on this machine first) or adds (its own)."""
    found = [(d, _q(b)) for r, d, b in edges if r == rel]
    names = _labels(c, [d for d, _ in found])
    if rel == "ADDS":
        return [Item(text=names.get(d, d), provenance="paper", key=d, quote=q) for d, q in found]
    first: dict[str, Source] = {}
    marks = ",".join("?" * len(found))
    rows = c.execute(
        "SELECT e.src, n.body FROM kg_edges e JOIN kg_nodes n ON n.id = e.dst "  # noqa: S608 (marks: "?,?…")
        f"WHERE e.rel = 'PRESENT_IN' AND e.src IN ({marks})",
        [d for d, _ in found],
    ).fetchall()
    for src, body in rows:
        ref = json.loads(body)
        old = first.get(src)
        if ref.get("year") and (old is None or old.year is None or ref["year"] < old.year):
            first[src] = Source(doi=ref["doi"], year=ref["year"])
        elif old is None:
            first[src] = Source(doi=ref["doi"])
    items = [Item(text=names.get(d, d), provenance="background", key=d, quote=q, source=first.get(d)) for d, q in found]
    return sorted(items, key=lambda i: (i.source is None or i.source.year is None, i.source.year if i.source else 0))


def _labels(c, ids: list[str]) -> dict[str, str]:
    return {i: label for i, (label, _) in _nodes(c, ids).items()}


def _nodes(c, ids: list[str]) -> dict[str, tuple[str, dict]]:
    """id -> (label, body). ponytail: one query; SQLite allows 32,766 parameters, far above a paper's references."""
    q = f"SELECT id, label, body FROM kg_nodes WHERE id IN ({','.join('?' * len(ids))})"  # noqa: S608 (only ? placeholders)
    return {r[0]: (r[1], json.loads(r[2])) for r in c.execute(q, ids)}


def _field(c, edges: list) -> list[Item]:
    """Domain > field > subfield > topic for the paper's best topic."""
    topics = sorted(((b["score"], d) for r, d, b in edges if r == "IN_TOPIC"), reverse=True)
    if not topics:
        return []
    chain = [topics[0][1]]
    for _ in range(3):
        row = c.execute("SELECT dst FROM kg_edges WHERE rel = 'PART_OF' AND src = ? LIMIT 1", (chain[-1],)).fetchone()
        if row is None:
            break
        chain.append(row[0])
    names = _labels(c, chain)
    return [
        Item(text=names.get(i, i), provenance="landscape", key=i, source=Source(openalexId=i.partition(":")[2]))
        for i in reversed(chain)
    ]


def _works(c, ids: list[str]) -> list[Item]:
    rows = _nodes(c, ids)
    items = []
    for i in ids:
        label, body = rows.get(i, (i, {}))
        wid = i.partition(":")[2]
        items.append(
            Item(
                text=label,
                provenance="landscape",
                key=wid,
                source=Source(openalexId=wid, doi=body.get("doi"), year=body.get("year")),
            )
        )
    return items


def _abbreviation(edges: list, short: str) -> list[Item]:
    for exact in (True, False):
        for r, d, b in edges:
            name = d.partition(":")[2]
            if r in ("DEFINES", "ASSUMES") and (name == short if exact else name.lower() == short.lower()):
                if r == "DEFINES":
                    return [Item(text=b["expansion"], provenance="paper", key=name, quote=_q(b))]
                return [Item(text=name, provenance="background", key=name, quote=_q(b))]
    return []


def mentions(db: Path, doi: str, edges: list, term: str) -> list[Item]:
    """The full text while it is in memory; after a restart, only the sentences the graph keeps (D46)."""
    sections = recent_text(db, doi)
    return _mentions(sections, term) if sections is not None else _mentions_stored(edges, term)


def _mentions_stored(edges: list, term: str) -> list[Item]:
    needle = normalize(term)
    seen: dict[tuple[str, int], Quote] = {}
    for _, _, body in edges:
        if "quote" in body:
            q = Quote.model_validate(body["quote"])
            seen.setdefault((q.section, q.start), q)
    hits = [q for q in seen.values() if needle and find_quote(normalize_with_map(q.text), needle) >= 0]
    hits.sort(key=lambda q: (ORDER.index(q.section), q.start))
    return [Item(text=q.text, provenance="paper", quote=q) for q in hits[:MAX_MENTIONS]]


def _mentions(sections: dict[str, str], term: str) -> list[Item]:
    """Sentences holding the term, matched after the OP5V normaliser: exact, whole words only (rule 5). Each sentence is
    searched on its own, so find_quote sees the sentence edge as the boundary it is."""
    needle = normalize(term)
    items: list[Item] = []
    if not needle:
        return items
    for name in ORDER:
        if name not in sections:
            continue
        s = _Section(name, sections[name])
        norm = normalize_with_map(s.text)
        for j, (a, b) in enumerate(s.spans):
            x, y = bisect.bisect_left(norm.start, a), bisect.bisect_left(norm.start, b)
            if find_quote(Normalised(norm.text[x:y], norm.start[x:y], norm.end[x:y]), needle) >= 0:
                q = s.quote(j)
                items.append(Item(text=q.text, provenance="paper", quote=q))
                if len(items) >= MAX_MENTIONS:
                    return items
    return items


_MARKS = ",".join("?" * len(SHARED))
# Read from indexes only (kg_edges_dst covers dst, rel, paper, src): table lookups doubled its time (2026-12-11).
CONNECTIONS_SQL = f"""SELECT b.paper, a.rel, a.dst FROM kg_edges a
    JOIN kg_edges b ON b.dst = a.dst AND b.rel IN ({_MARKS})
    WHERE a.paper = ? AND a.src = ? AND a.rel IN ({_MARKS}) AND b.paper != ? AND b.src = 'paper:' || b.paper"""  # noqa: S608 (only ? placeholders)


def connections_args(doi: str) -> tuple[str, ...]:
    return (*SHARED, doi, f"paper:{doi}", *SHARED, doi)


def _connections(c, doi: str) -> list[Item]:
    rows = c.execute(CONNECTIONS_SQL, connections_args(doi)).fetchall()
    shared: dict[str, dict[str, str]] = {}
    for other, rel, dst in rows:
        shared.setdefault(other, {})[dst] = SHARED[rel]
    names = _labels(c, sorted({d for v in shared.values() for d in v}))
    ranked = sorted(shared.items(), key=lambda kv: (-len(kv[1]), kv[0]))[:MAX_CONNECTIONS]
    return [
        Item(
            text="; ".join(f"{names.get(d, d)} ({kind})" for d, kind in sorted(v.items())),
            provenance="landscape",
            key=other,
            source=Source(doi=other),
        )
        for other, v in ranked
    ]
