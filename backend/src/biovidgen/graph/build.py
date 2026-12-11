"""KG1 build: the only writer of kg_nodes and kg_edges (rule 4). One paper's edges are replaced in one transaction, so
a rebuild is idempotent; shared nodes (designs, methods, abbreviations, topics, works) are upserted and kept.

D46: the disk keeps the graph's sentences only. A paper's full sections live in process memory (`TEXTS`, the last
MAX_TEXTS papers) for MENTIONS; a paper can be forgotten, and one built more than RETAIN_DAYS ago is deleted."""

import hashlib
import itertools
import json
import sqlite3
import time
import unicodedata
from collections import OrderedDict
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING

from ..db import connect
from ..log import LogEntry, append
from ..scholarly import http
from ..scholarly.check import latest
from ..scholarly.contracts import Article
from ..scholarly.resolve import Fetch, cached
from ..summary.contracts import ArticleText, Reference
from ..summary.validate import get_latest_summary
from . import landscape as ls
from .contracts import BuildSummary
from .extract import LEXICON_VERSION, ORDER, Extracted, extract

if TYPE_CHECKING:
    from .ideas import Idea  # ideas imports qa, which imports this module

Node = tuple[str, str, str, dict]  # id, kind, label, body
Edge = tuple[str, str, str, dict]  # src, rel, dst, body


# ADR-0015 increment 1: the owner's fields as sections of the paper. KG1 fact kinds go to the section they inform.
SECTIONS = ("main_topic", "prerequisites", "methodology", "results", "conclusions")
SECTION_OF = {
    "design": "methodology",
    "method": "methodology",
    "sample_size": "methodology",
    "aim": "main_topic",
    "gap": "main_topic",
    "contribution": "conclusions",
    "limitation": "conclusions",
    "assumed": "prerequisites",
}
FACT_KIND = {"HAS_DESIGN": "design", "USES_METHOD": "method", "ASSUMES": "assumed"}
AI_RELS = ("PRODUCES", "SUPPORTS", "FILLS", "CONTRIBUTES_TO")  # ADR-0015 increment 4: internal, `links.py` proposes
IDEA_RELS = ("USES", "ADDS", "PRESENT_IN", "BUILDS_ON")  # KG2 increment 3: `ideas.py` reads them, AI on only
KEPT_RELS = (*AI_RELS, *IDEA_RELS)  # from the model: a rebuild keeps them while the paper has its AI structure
LINK_RELS = ("HAS_SECTION", "CONTAINS", "NEEDS", "BY", "TAGGED", "HAS_STATUS", *KEPT_RELS)  # a new summary clears them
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


def _own(doi: str) -> list[str]:
    """The nodes that belong to one paper: it, its sections and its status. Every other node is shared."""
    return [f"paper:{doi}", f"status:{doi}", *(f"section:{doi}:{s}" for s in SECTIONS)]


def forget(db: Path, doi: str) -> None:
    """Deletes one paper's nodes and edges, and its text in memory. Shared nodes stay: they hold no paper text."""
    TEXTS.pop((str(db), doi), None)
    with connect(db) as c:
        c.execute("DELETE FROM kg_edges WHERE paper = ?", (doi,))
        c.executemany("DELETE FROM kg_nodes WHERE id = ?", [(i,) for i in _own(doi)])
        _orphans(c)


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
            snodes, sedges = _sections(doi, [(r, d, b) for _, r, d, b in edges], self._db)
            edges += sedges
            _write(self._db, doi, nodes + snodes, edges)  # one transaction with its sections, as link() does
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

    def link(self, doi: str, run_id: str | None = None) -> dict[str, int]:
        """Rewrites the paper's sections (ADR-0015 increment 1) from the stores as they are now: KG1 facts, the latest
        Summary, the OP3 cache and the latest status. Called after Resumir (build writes them itself). No LLM, no
        network."""
        marks = ",".join("?" * len(LINK_RELS))
        with connect(self._db) as c:
            if c.execute("SELECT 1 FROM kg_nodes WHERE id = ?", (f"paper:{doi}",)).fetchone() is None:
                return {}
            rows = c.execute(
                f"SELECT rel, dst, body FROM kg_edges WHERE paper = ? AND rel NOT IN ({marks}) ORDER BY rowid",  # noqa: S608 (marks is only "?,?…")
                (doi, *LINK_RELS),
            ).fetchall()
        nodes, edges = _sections(doi, [(r, d, json.loads(b)) for r, d, b in rows], self._db)
        with connect(self._db) as c:  # one transaction: readers never see a paper without its sections
            c.execute(f"DELETE FROM kg_edges WHERE paper = ? AND rel IN ({marks})", (doi, *LINK_RELS))  # noqa: S608
            c.executemany("DELETE FROM kg_nodes WHERE id = ?", [(i,) for i in _own(doi)[1:]])
            _insert(c, doi, nodes, edges)
            _orphans(c)
        sizes = {"sections": sum(r == "HAS_SECTION" for _, r, _, _ in edges), "edges": len(edges)}
        if run_id is not None:
            append(self._db, LogEntry(at=_iso(self._now()), run_id=run_id, op="KG1.link", sizes=sizes,
                   duration_ms=0, outcome="ok", error_code=None))  # fmt: skip
        return sizes

    def store_links(
        self, doi: str, links: list[tuple[str, str, str]], run_id: str, sizes: dict[str, int] | None = None
    ) -> int:
        """Replaces the paper's AI-proposed links (internal, ADR-0015 question 4); a link whose sentence or topic is
        not in the graph is dropped. Logs one KG1.links row, sizes only. Returns how many were stored."""
        marks = ",".join("?" * len(AI_RELS))
        with connect(self._db) as c:
            c.execute(f"DELETE FROM kg_edges WHERE paper = ? AND rel IN ({marks})", (doi, *AI_RELS))  # noqa: S608
            _insert(c, doi, [], [(a, rel, b, {"provenance": "ai_proposed"}) for a, rel, b in links])
            _prune(c, doi)
            stored = c.execute(
                f"SELECT count(*) FROM kg_edges WHERE paper = ? AND rel IN ({marks})",  # noqa: S608
                (doi, *AI_RELS),
            ).fetchone()[0]
        append(self._db, LogEntry(at=_iso(self._now()), run_id=run_id, op="KG1.links", sizes={**(sizes or {}),
               "stored": stored}, duration_ms=0, outcome="ok", error_code=None))  # fmt: skip
        return stored

    def store_ideas(
        self, doi: str, found: "list[Idea]", refs: list[Reference], run_id: str, sizes: dict[str, int] | None = None
    ) -> int:
        """KG2 increment 3: replaces the ideas the paper uses and adds. One idea node per folded statement and
        references, shared across papers; the quote stays on the paper's own edge. Logs one KG2.ideas row, sizes
        only. Returns how many ideas the paper reaches."""
        paper = f"paper:{doi}"
        with connect(self._db) as c:
            if c.execute("SELECT 1 FROM kg_nodes WHERE id = ?", (paper,)).fetchone() is None:
                return 0
            cited = sorted({d for i in found if i.status == "used" for d in i.refs})
            marks = ",".join("?" * len(cited))
            sql = (
                "SELECT json_extract(body, '$.doi'), json_extract(body, '$.year') FROM kg_nodes "  # noqa: S608 (marks: "?,?…")
                f"WHERE kind = 'work' AND json_extract(body, '$.doi') IN ({marks})"
            )
            years = dict(c.execute(sql, cited).fetchall()) if cited else {}
        years = {r.doi: r.year for r in refs if r.doi} | {d: y for d, y in years.items() if y}  # OpenAlex wins
        nodes: list[Node] = []
        edges: list[Edge] = []
        ids = [_idea_id(i) for i in found]
        for i, iid in zip(found, ids, strict=True):
            nodes.append((iid, "idea", i.statement, {}))
            edges.append((paper, "USES" if i.status == "used" else "ADDS", iid, {"quote": i.quote.model_dump()}))
            for d in i.refs if i.status == "used" else []:
                nodes.append((f"ref:{d}", "reference", d, {"doi": d, "year": years.get(d)}))
                edges.append((iid, "PRESENT_IN", f"ref:{d}", {}))
        # ponytail: an added idea builds on every used idea of its section; AI pairs later, measured on the gold set.
        for a, ai in zip(found, ids, strict=True):
            for u, ui in zip(found, ids, strict=True):
                if a.status == "added" and u.status == "used" and a.quote.section == u.quote.section and ai != ui:
                    edges.append((ai, "BUILDS_ON", ui, {"basis": "same_section"}))
        marks = ",".join("?" * len(IDEA_RELS))
        with connect(self._db) as c:
            c.execute(f"DELETE FROM kg_edges WHERE paper = ? AND rel IN ({marks})", (doi, *IDEA_RELS))  # noqa: S608
            _insert(c, doi, nodes, edges)
            _orphans(c)
        stored = len(set(ids))
        append(self._db, LogEntry(at=_iso(self._now()), run_id=run_id, op="KG2.ideas", sizes={**(sizes or {}),
               "stored": stored}, duration_ms=0, outcome="ok", error_code=None))  # fmt: skip
        return stored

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


def _fold(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", text.lower()) if not unicodedata.combining(c)).strip()


def _idea_id(i: "Idea") -> str:
    key = "\n".join([_fold(i.statement), *sorted(i.refs)])
    return f"idea:{hashlib.sha256(key.encode()).hexdigest()[:16]}"


def _sections(doi: str, facts: list[tuple[str, str, dict]], db: Path) -> tuple[list[Node], list[Edge]]:
    summary = get_latest_summary(db, doi)
    if summary is None or summary.provider == "stub":
        return [], []  # ADR-0015 question 3 (owner, 2026-12-11): the structure requires AI
    paper = f"paper:{doi}"
    bodies: dict[str, dict] = {}
    nodes: list[Node] = []
    edges: list[Edge] = []

    def section(name: str, body: dict | None = None) -> str:
        bodies.setdefault(name, {}).update(body or {})
        return f"section:{doi}:{name}"

    for rel, dst, body in facts:
        kind = body.get("kind") or FACT_KIND.get(rel)
        if "quote" in body and kind in SECTION_OF:
            edges.append((section(SECTION_OF[kind]), "CONTAINS", dst, {"kind": kind, "quote": body["quote"]}))
    for slot, s in summary.sections.items():
        sid = section(slot, {"summaryEs": s.summaryEs, "status": s.status})
        for i, e in enumerate(s.evidence):
            quote = {"section": e.section, "start": e.start, "end": e.end, "text": e.quote}
            edges.append((sid, "CONTAINS", f"claim:{doi}:{slot}:{i}", {"kind": "claim", "quote": quote}))
    if summary.mainTopic:
        section("main_topic", {"text": summary.mainTopic})
    for t in summary.prerequisiteTopics:
        cid = f"concept:{_fold(t.topic)}"
        nodes.append((cid, "concept", t.topic, {}))
        edges.append((section("prerequisites"), "NEEDS", cid, {"label": t.label}))
    for name, body in bodies.items():
        nodes.append((f"section:{doi}:{name}", "section", name, body))
        edges.append((paper, "HAS_SECTION", f"section:{doi}:{name}", {}))
    article = cached(db, doi)
    if article is not None:
        for a in article.authors:
            aid = f"author:{a.orcid or _fold(a.name)}"
            nodes.append((aid, "author", a.name, {"orcid": a.orcid}))
            edges.append((paper, "BY", aid, {}))
        for k in article.keywords:
            kid = f"keyword:{_fold(k.term)}"
            nodes.append((kid, "keyword", k.term, {}))
            edges.append((paper, "TAGGED", kid, {"source": k.source, "score": k.score}))
    status = latest(db, doi)
    if status is not None:
        body = status.model_dump(include={"retractionNature", "isPreprint", "checkedAt", "completeness"})
        nodes.append((f"status:{doi}", "status", status.retractionNature, body))
        edges.append((paper, "HAS_STATUS", f"status:{doi}", {}))
    return nodes, edges


def _write(db: Path, doi: str, nodes: list[Node], edges: list[Edge]) -> None:
    keep = KEPT_RELS if any(r == "HAS_SECTION" for _, r, _, _ in edges) else ()  # they live while the structure does
    with connect(db) as c:
        marks = ",".join("?" * len(keep))
        c.execute(f"DELETE FROM kg_edges WHERE paper = ? AND rel NOT IN ({marks})", (doi, *keep))  # noqa: S608
        c.executemany("DELETE FROM kg_nodes WHERE id = ?", [(i,) for i in _own(doi)[1:]])
        _insert(c, doi, nodes, edges)
        _prune(c, doi)
        _orphans(c)


def _prune(c: sqlite3.Connection, doi: str) -> None:
    """Drops AI links whose sentence (CONTAINS) or topic (IN_TOPIC) is no longer in the paper's graph."""
    marks = ",".join("?" * len(AI_RELS))
    c.execute(
        f"""DELETE FROM kg_edges WHERE paper = ? AND rel IN ({marks}) AND (
              src NOT IN (SELECT dst FROM kg_edges WHERE paper = ? AND rel = 'CONTAINS')
              OR dst NOT IN (SELECT dst FROM kg_edges WHERE paper = ? AND rel IN ('CONTAINS', 'IN_TOPIC')))""",  # noqa: S608
        (doi, *AI_RELS, doi, doi),
    )


def _orphans(c: sqlite3.Connection) -> None:
    """Deletes ideas and references no edge reaches any more: they hold model text read from a forgotten paper."""
    c.execute(
        "DELETE FROM kg_nodes WHERE kind IN ('idea', 'reference') "
        "AND NOT EXISTS (SELECT 1 FROM kg_edges WHERE dst = kg_nodes.id)"
    )


def _insert(c: sqlite3.Connection, doi: str, nodes: list[Node], edges: list[Edge]) -> None:
    c.executemany(
        "INSERT INTO kg_nodes (id, kind, label, body) VALUES (?, ?, ?, ?) "
        "ON CONFLICT(id) DO UPDATE SET label = excluded.label, body = excluded.body",
        [(i, k, label, json.dumps(b)) for i, k, label, b in nodes],
    )
    c.executemany(
        "INSERT OR IGNORE INTO kg_edges (paper, src, rel, dst, body) VALUES (?, ?, ?, ?, ?)",
        [(doi, s, r, d, json.dumps(b)) for s, r, d, b in edges],
    )
