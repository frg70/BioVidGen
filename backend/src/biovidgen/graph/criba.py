"""KG1 criba: fixed questions answered from the paper graph. Reads only. Each item says where it comes from: the
paper (a verbatim sentence), the landscape (OpenAlex ids) or background (knowledge the paper assumes, not from it).
No answer rates the paper (rule 10)."""

import json
from pathlib import Path
from typing import Literal

from ..db import connect
from ..summary.normaliser import Normalised, find_quote, is_word, normalize, normalize_with_map
from .contracts import CribaAnswer, Item, Quote, Source
from .extract import ORDER, _Section

QUESTIONS: dict[str, str] = {
    "DESIGN": "¿Qué tipo de estudio es?",
    "SAMPLE": "¿Con cuántos participantes?",
    "STATISTICS": "¿Qué métodos estadísticos usaron?",
    "COI": "¿Declaran conflictos de interés?",
    "GAP": "¿Qué hueco de conocimiento dicen atender?",
    "AIM": "¿Qué se propusieron?",
    "CONTRIBUTION": "¿Qué dicen los autores que aporta?",
    "LIMITATIONS": "¿Qué limitaciones reconocen?",
    "ASSUMED": "¿Qué conocimientos previos asume?",
    "ABBREVIATION": "¿Qué significa esta sigla?",
    "MENTIONS": "¿Dónde menciona este término?",
    "FIELD": "¿Dónde se ubica en su campo?",
    "BUILDS_ON": "¿Sobre qué trabajos se apoya?",
    "CITED_BY": "¿Qué trabajos lo citan?",
    "RELATED": "¿Qué trabajos se relacionan?",
    "CONNECTIONS": "¿Qué otros artículos que leí se conectan con este?",
}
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
        items = _items(c, doi, paper, [(r, d, json.loads(b)) for r, d, b in edges], question, arg)
    found = items if question != "ABBREVIATION" else [i for i in items if i.provenance == "paper"]
    return CribaAnswer(question=question, doi=doi, items=items, notFound=not found, landscape=paper["landscape"])


def _q(body: dict) -> Quote:
    return Quote.model_validate(body["quote"])


def _items(c, doi: str, paper: dict, edges: list, question: str, arg: str | None) -> list[Item]:
    if question == "DESIGN":
        return [
            Item(text=b["label"], provenance="paper", key=d.split(":", 1)[1], quote=_q(b))
            for r, d, b in edges
            if r == "HAS_DESIGN"
        ]
    if question == "STATISTICS":
        return [
            Item(text=b["label"], provenance="paper", key=d.split(":", 1)[1], quote=_q(b))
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
        return _mentions(paper["sections"], arg or "")
    if question == "FIELD":
        return _field(c, edges)
    if question in WORK_REL:
        return _works(c, [d for r, d, _ in edges if r == WORK_REL[question]])
    return _connections(c, doi)


def _labels(c, ids: list[str]) -> dict[str, str]:
    if not ids:
        return {}
    out: dict[str, str] = {}
    for i in range(0, len(ids), 500):
        chunk = ids[i : i + 500]
        q = f"SELECT id, label, body FROM kg_nodes WHERE id IN ({','.join('?' * len(chunk))})"  # noqa: S608 (only ? placeholders)
        out.update({row[0]: row[1] for row in c.execute(q, chunk)})
    return out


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
        Item(text=names.get(i, i), provenance="landscape", key=i, source=Source(openalexId=i.split(":", 1)[1]))
        for i in reversed(chain)
    ]


def _works(c, ids: list[str]) -> list[Item]:
    rows: dict[str, tuple[str, dict]] = {}
    for i in range(0, len(ids), 500):
        chunk = ids[i : i + 500]
        q = f"SELECT id, label, body FROM kg_nodes WHERE id IN ({','.join('?' * len(chunk))})"  # noqa: S608 (only ? placeholders)
        rows.update({r[0]: (r[1], json.loads(r[2])) for r in c.execute(q, chunk)})
    items = []
    for i in ids:
        label, body = rows.get(i, (i, {}))
        wid = i.split(":", 1)[1]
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
            name = d.split(":", 1)[1]
            if r in ("DEFINES", "ASSUMES") and (name == short if exact else name.lower() == short.lower()):
                if r == "DEFINES":
                    return [Item(text=b["expansion"], provenance="paper", key=name, quote=_q(b))]
                return [Item(text=name, provenance="background", key=name, quote=_q(b))]
    return []


def _mentions(sections: dict[str, str], term: str) -> list[Item]:
    """Sentences holding the term, matched after the OP5V normaliser: exact, whole words only (rule 5)."""
    needle = normalize(term)
    items: list[Item] = []
    if not needle:
        return items
    for name in ORDER:
        if name not in sections:
            continue
        s = _Section(name, sections[name])
        norm = normalize_with_map(s.text)
        seen: set[int] = set()
        for i in _matches(norm, needle):
            j = s.at(norm.start[i])
            if j is not None and j not in seen:
                seen.add(j)
                q = s.quote(j)
                items.append(Item(text=q.text, provenance="paper", quote=q))
            if len(items) >= MAX_MENTIONS:
                return items
    return items


def _matches(norm: Normalised, needle: str, tries: int = 200):
    """Every match find_quote accepts. find_quote looks at the character before a match, so a slice that starts
    at `offset` hides it: that one check is repeated here for matches after the first position."""
    offset = 0
    for _ in range(tries):
        k = find_quote(Normalised(norm.text[offset:], norm.start[offset:], norm.end[offset:]), needle)
        if k < 0:
            return
        i = offset + k
        inside_word = i > 0 and is_word(norm.text[i - 1]) and is_word(needle[0])
        inside_cluster = i > 0 and norm.start[i - 1] == norm.start[i]
        if not inside_word and not inside_cluster:
            yield i
        offset = i + 1


def _connections(c, doi: str) -> list[Item]:
    rels = tuple(SHARED)
    marks = ",".join("?" * len(rels))
    rows = c.execute(
        f"""SELECT b.paper, a.rel, a.dst FROM kg_edges a JOIN kg_edges b ON b.dst = a.dst AND b.rel IN ({marks})
            WHERE a.paper = ? AND a.src = ? AND a.rel IN ({marks}) AND b.paper != ? AND b.src = 'paper:' || b.paper""",  # noqa: S608 (only ? placeholders)
        (*rels, doi, f"paper:{doi}", *rels, doi),
    ).fetchall()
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
