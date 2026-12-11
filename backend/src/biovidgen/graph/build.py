"""KG1 build: the only writer of kg_nodes and kg_edges (rule 4). One paper's edges are replaced in one transaction, so
a rebuild is idempotent; shared nodes (designs, methods, abbreviations, topics, works) are upserted and kept.

D46: the disk keeps the graph's sentences only. A paper's full sections live in process memory (`TEXTS`, the last
MAX_TEXTS papers) for MENTIONS; a paper can be forgotten, and one built more than RETAIN_DAYS ago is deleted."""

import hashlib
import itertools
import json
import sqlite3
import time
from collections import OrderedDict
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

from ..db import connect
from ..log import LogEntry, append
from ..scholarly import http
from ..scholarly.contracts import Article
from ..scholarly.resolve import Fetch
from ..summary.contracts import ArticleText
from . import landscape as ls
from .contracts import BuildSummary
from .extract import LEXICON_VERSION, ORDER, Extracted, extract

Node = tuple[str, str, str, dict]  # id, kind, label, body
Edge = tuple[str, str, str, dict]  # src, rel, dst, body


MAX_TEXTS = 32
RETAIN_DAYS = 90
# (db path, doi) -> {section: text}. ponytail: one process-wide LRU; lost on restart, then MENTIONS searches sentences.
TEXTS: OrderedDict[tuple[str, str], dict[str, str]] = OrderedDict()


def recent_text(db: Path, doi: str) -> dict[str, str] | None:
    return TEXTS.get((str(db), doi))


def _remember(db: Path, doi: str, sections: dict[str, str]) -> None:
    key = (str(db), doi)
    TEXTS[key] = sections
    TEXTS.move_to_end(key)
    while len(TEXTS) > MAX_TEXTS:
        TEXTS.popitem(last=False)


def forget(db: Path, doi: str) -> None:
    """Deletes one paper's node and edges, and its text in memory. Shared nodes stay: they hold no paper text."""
    TEXTS.pop((str(db), doi), None)
    with connect(db) as c:
        c.execute("DELETE FROM kg_edges WHERE paper = ?", (doi,))
        c.execute("DELETE FROM kg_nodes WHERE id = ?", (f"paper:{doi}",))


def expire(db: Path, now: float) -> None:
    """Forgets every paper built more than RETAIN_DAYS before `now` (builtAt is ISO 8601 UTC, so text order is time),
    and strips section text that builds before D46 kept on paper nodes."""
    cutoff = (datetime.fromtimestamp(now, UTC) - timedelta(days=RETAIN_DAYS)).isoformat(timespec="milliseconds")
    cutoff = cutoff.replace("+00:00", "Z")
    with connect(db) as c:
        c.execute(
            "UPDATE kg_nodes SET body = json_remove(body, '$.sections') "
            "WHERE kind = 'paper' AND json_type(body, '$.sections') IS NOT NULL"
        )
        old = [r[0] for r in c.execute(
            "SELECT label FROM kg_nodes WHERE kind = 'paper' AND json_extract(body, '$.builtAt') < ?", (cutoff,)
        )]  # fmt: skip
    for doi in old:
        forget(db, doi)


def _iso(seconds: float) -> str:
    return datetime.fromtimestamp(seconds, UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


class GraphBuilder:
    def __init__(self, db: Path, fetch: Fetch = http.fetch, now: Callable[[], float] = time.time) -> None:
        self._db = db
        self._fetch = fetch
        self._now = now

    def build(self, article: ArticleText, run_id: str) -> BuildSummary:
        start = time.perf_counter()
        doi = article.doi_norm
        got = extract(article)
        land, calls = self._landscape(doi)
        nodes, edges = _graph(article, got, land, self._now())
        saved = True
        try:
            expire(self._db, self._now())
            _write(self._db, doi, nodes, edges)
            _remember(self._db, doi, {name: s.text for name, s in article.sections.items()})
        except sqlite3.Error:
            saved = False
        summary = BuildSummary(
            doi=doi,
            facts=len(got.facts),
            abbreviations=sorted(got.defined) + sorted(got.assumed_abbreviations),
            landscape="unavailable" if land is None else "ok",
            saved=saved,
        )
        append(
            self._db,
            LogEntry(
                at=_iso(self._now()),
                run_id=run_id,
                op="KG1.build",
                duration_ms=int((time.perf_counter() - start) * 1000),
                outcome="ok" if saved else "error",
                error_code=None if saved else "STORE_FAILED",
                sizes={
                    "facts": len(got.facts),
                    "defined": len(got.defined),
                    "assumed": len(got.assumed_abbreviations),
                    "landscape_ok": int(land is not None),
                    "edges": len(edges),
                    "calls": calls,
                },
            ),
        )
        return summary

    def _landscape(self, doi: str) -> tuple[tuple[ls.Record, dict[str, ls.Work], list[ls.Work]] | None, int]:
        """1 free record call, then list calls: works in chunks of 100 and the 10 most cited citing works."""
        answer, _ = self._fetch(ls.record_url(doi))
        calls = 1
        record = ls.parse_record(answer, doi)
        if record is None:
            return None, calls
        works: dict[str, ls.Work] = {}
        ids = list(dict.fromkeys(record.referenced + record.related))
        for i in range(0, len(ids), ls.CHUNK):
            answer, _ = self._fetch(ls.works_url(ids[i : i + ls.CHUNK]))
            calls += 1
            for w in ls.parse_works(answer) or []:
                works[w.id] = w
        answer, _ = self._fetch(ls.citing_url(record.id))
        calls += 1
        citing = ls.parse_works(answer) or []
        return (record, works, citing), calls


def abstract_text(article: Article) -> ArticleText:
    """The OpenAlex abstract as an abstract-only ArticleText, until OP4 sends the page text."""
    abstract = article.abstract or ""
    sections = {"abstract": {"text": abstract, "headingSeen": None, "mergedWith": None}} if abstract else {}
    return ArticleText.model_validate(
        {
            "doi_norm": article.doi,
            "contentHash": hashlib.sha256(abstract.encode()).hexdigest(),
            "source": "abstract_only",
            "sections": sections,
            "missing": [n for n in ORDER if n not in sections],
            "language": None,
            "usable": bool(abstract),
            "truncated": False,
            "headingsVersion": "openalex",
            "schemaVersion": 2,
        }
    )


def _graph(
    article: ArticleText,
    got: Extracted,
    land: tuple[ls.Record, dict[str, ls.Work], list[ls.Work]] | None,
    now: float,
) -> tuple[list[Node], list[Edge]]:
    doi = article.doi_norm
    paper = f"paper:{doi}"
    body = {
        "landscape": "unavailable" if land is None else "ok",
        "source": article.source,
        "builtAt": _iso(now),
        "lexicon": LEXICON_VERSION,
    }
    nodes: list[Node] = [(paper, "paper", doi, body)]
    edges: list[Edge] = []
    n = 0
    for f in got.facts:
        q = f.quote.model_dump()
        if f.kind == "design":
            nodes.append((f"design:{f.key}", "design", f.label, {}))
            edges.append((paper, "HAS_DESIGN", f"design:{f.key}", {"label": f.label, "quote": q}))
        elif f.kind == "statistic":
            nodes.append((f"method:{f.key}", "method", f.label, {}))
            edges.append((paper, "USES_METHOD", f"method:{f.key}", {"label": f.label, "quote": q}))
        else:
            n += 1
            edges.append((paper, "FACT", f"fact:{f.kind}:{n}", {"kind": f.kind, "key": f.key, "quote": q}))
    for short, (expansion, q) in got.defined.items():
        nodes.append((f"abbr:{short}", "abbreviation", short, {}))
        edges.append((paper, "DEFINES", f"abbr:{short}", {"expansion": expansion, "quote": q.model_dump()}))
    for short, q in got.assumed_abbreviations.items():
        nodes.append((f"abbr:{short}", "abbreviation", short, {}))
        edges.append((paper, "ASSUMES", f"abbr:{short}", {"quote": q.model_dump()}))
    if land is not None:
        record, works, citing = land
        for t in record.topics:
            chain = [("topic", t.topic), ("subfield", t.subfield), ("field", t.field), ("domain", t.domain)]
            for kind, level in chain:
                nodes.append((f"{kind}:{level.id}", kind, level.name, {}))
            edges.append((paper, "IN_TOPIC", f"topic:{t.topic.id}", {"score": t.score}))
            for (k1, l1), (k2, l2) in itertools.pairwise(chain):
                edges.append((f"{k1}:{l1.id}", "PART_OF", f"{k2}:{l2.id}", {}))
        for rel, ids in (("CITES", record.referenced), ("RELATED", record.related)):
            for wid in ids:
                w = works.get(wid, ls.Work(id=wid, title=wid, doi=None, year=None))
                nodes.append((f"work:{wid}", "work", w.title, {"doi": w.doi, "year": w.year}))
                edges.append((paper, rel, f"work:{wid}", {}))
        for w in citing:
            nodes.append((f"work:{w.id}", "work", w.title, {"doi": w.doi, "year": w.year}))
            edges.append((paper, "CITED_BY", f"work:{w.id}", {}))
    return nodes, edges


def _write(db: Path, doi: str, nodes: list[Node], edges: list[Edge]) -> None:
    with connect(db) as c:
        c.execute("DELETE FROM kg_edges WHERE paper = ?", (doi,))
        c.executemany(
            "INSERT INTO kg_nodes (id, kind, label, body) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(id) DO UPDATE SET label = excluded.label, body = excluded.body",
            [(i, k, label, json.dumps(b)) for i, k, label, b in nodes],
        )
        c.executemany(
            "INSERT OR IGNORE INTO kg_edges (paper, src, rel, dst, body) VALUES (?, ?, ?, ?, ?)",
            [(doi, s, r, d, json.dumps(b)) for s, r, d, b in edges],
        )
