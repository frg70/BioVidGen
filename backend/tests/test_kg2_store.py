"""KG2 idea graph, increment 3 (ADR-0015, owner 2026-12-11): the ideas a paper uses and adds are stored in the graph by
its only writer (`graph/build.py`). An idea is shared across papers: two papers that state the same idea (same folded
statement) from the same references meet at one idea node. Its quote stays on the paper's own edge, so forgetting a
paper leaves no sentence of it behind."""

import json
from pathlib import Path

import pytest

from biovidgen.db import connect, migrate
from biovidgen.graph.build import IDEA_RELS, GraphBuilder, forget
from biovidgen.graph.contracts import Quote
from biovidgen.graph.ideas import Idea
from biovidgen.log import new_run_id, recent
from biovidgen.scholarly.http import Answer
from biovidgen.summary.contracts import Reference

from .test_kg1 import DOI, OTHER, SECTIONS, OpenAlex, article
from .test_kg1_sections import summarise
from .test_op5_llm import KEY, reply

REFS = [
    Reference(n=1, doi="10.5555/w1", author="smith", year=1999),  # OpenAlex knows it (W1, 2001): its year wins
    Reference(n=2, doi="10.1000/two", author="lee", year=2015),
]


@pytest.fixture
def db(tmp_path: Path) -> Path:
    path = tmp_path / "kg.sqlite3"
    migrate(path)
    return path


def quote(section: str, text: str) -> Quote:
    start = SECTIONS[section].index(text)
    return Quote(section=section, start=start, end=start + len(text), text=text)  # type: ignore[arg-type]


def idea(statement: str, section: str, text: str, status: str = "used", refs: list[str] | None = None) -> Idea:
    return Idea(statement=statement, status=status, quote=quote(section, text), refs=refs or [])  # type: ignore[arg-type]


USED = idea("La DM2 afecta a 14 millones en México.", "introduction", "affects 14 million people", refs=["10.5555/w1"])
GAP = idea("Pocos estudios probaron recordatorios.", "introduction", "few studies have tested reminders",
           refs=["10.1000/two"])  # fmt: skip
ADDED = idea("Los SMS mejoran la adherencia.", "introduction", "SMS reminders improve adherence", "added")
RESULT = idea("La adherencia subió al 78%.", "results", "Adherence rose to 78%", "added")


def idea_edges(db: Path, doi: str) -> list[tuple[str, str, str, dict]]:
    marks = ",".join("?" * len(IDEA_RELS))
    with connect(db) as c:
        rows = c.execute(
            f"SELECT src, rel, dst, body FROM kg_edges WHERE paper = ? AND rel IN ({marks}) ORDER BY rowid",  # noqa: S608
            (doi, *IDEA_RELS),
        ).fetchall()
    return [(s, r, d, json.loads(b)) for s, r, d, b in rows]


def nodes(db: Path, kind: str) -> dict[str, tuple[str, dict]]:
    with connect(db) as c:
        rows = c.execute("SELECT id, label, body FROM kg_nodes WHERE kind = ?", (kind,)).fetchall()
    return {i: (label, json.loads(b)) for i, label, b in rows}


def built(db: Path) -> GraphBuilder:
    builder = GraphBuilder(db, fetch=OpenAlex())
    builder.build(article(), new_run_id())
    builder.build(article(OTHER), new_run_id())
    return builder


def test_kg2_unit_04_store_ideas(db: Path) -> None:
    """KG2-UNIT-04 the paper USES and ADDS its ideas (the quote on the paper's edge, never on the shared idea node);
    a used idea is PRESENT_IN each reference it came from, a reference node with its year (OpenAlex's when the
    landscape fetched that work, else the reference list's); an added idea BUILDS_ON the used ideas of its section.
    Two papers stating the same idea (case and accents folded) from the same reference meet at one idea; the same
    statement from another reference is another idea. Returns how many ideas were stored; one KG2.ideas log row, sizes
    only."""
    builder = built(db)
    run_id = new_run_id()
    assert builder.store_ideas(DOI, [USED, GAP, ADDED, RESULT], REFS, run_id, {"calls": 3}) == 4
    e = idea_edges(db, DOI)
    uses = {d: b for s, r, d, b in e if r == "USES" and s == f"paper:{DOI}"}
    adds = {d: b for s, r, d, b in e if r == "ADDS" and s == f"paper:{DOI}"}
    assert len(uses) == 2 and len(adds) == 2
    ideas = nodes(db, "idea")
    assert sorted(label for label, _ in ideas.values()) == sorted(i.statement for i in (USED, GAP, ADDED, RESULT))
    assert all(set(body) <= {"statement"} for _, body in ideas.values())  # no sentence of the paper on shared nodes
    assert sorted(b["quote"]["text"] for b in [*uses.values(), *adds.values()]) == sorted(
        i.quote.text for i in (USED, GAP, ADDED, RESULT)
    )
    by_label = {label: i for i, (label, _) in ideas.items()}
    present = {(s, d) for s, r, d, _ in e if r == "PRESENT_IN"}
    assert present == {(by_label[USED.statement], "ref:10.5555/w1"), (by_label[GAP.statement], "ref:10.1000/two")}
    refs = nodes(db, "reference")
    assert refs["ref:10.5555/w1"][1]["year"] == 2001 and refs["ref:10.1000/two"][1]["year"] == 2015
    builds = {(s, d) for s, r, d, _ in e if r == "BUILDS_ON"}
    assert builds == {(by_label[ADDED.statement], by_label[USED.statement]),
                      (by_label[ADDED.statement], by_label[GAP.statement])}  # fmt: skip
    rows = [x for x in recent(db, 20) if x.op == "KG2.ideas" and x.run_id == run_id]
    assert len(rows) == 1 and rows[0].sizes == {"calls": 3, "stored": 4}

    same = idea("la dm2 afecta a 14 MILLONES en Mexico.", "introduction", "affects 14 million people",
                refs=["10.5555/w1"])  # fmt: skip
    elsewhere = idea(USED.statement, "introduction", "affects 14 million people", refs=["10.1000/two"])
    builder.store_ideas(OTHER, [same, elsewhere], REFS, new_run_id())
    other = {d for s, r, d, _ in idea_edges(db, OTHER) if r == "USES"}
    assert by_label[USED.statement] in other and len(other) == 2
    assert len(nodes(db, "idea")) == 5


def test_kg2_unit_05_ideas_lifecycle(db: Path) -> None:
    """KG2-UNIT-05 storing again replaces the paper's ideas; an idea or reference no paper reaches any more is deleted.
    A rebuild keeps the ideas while the paper has its AI structure; a stub summary takes them away with the structure
    (they come from the model). Forgetting a paper deletes its idea edges and the ideas only it reached; an idea
    another paper uses stays. A paper that was never built stores nothing."""
    builder = built(db)
    summarise(db)
    builder.link(DOI)
    builder.store_ideas(DOI, [USED, ADDED], REFS, new_run_id())
    builder.store_ideas(OTHER, [USED], REFS, new_run_id())
    builder.store_ideas(DOI, [USED, RESULT], REFS, new_run_id())
    assert ADDED.statement not in {label for label, _ in nodes(db, "idea").values()}
    kept = idea_edges(db, DOI)
    builder.build(article(), new_run_id())
    assert kept and idea_edges(db, DOI) == kept
    summarise(db, model=False)
    builder.link(DOI)
    assert idea_edges(db, DOI) == []
    builder.build(article(), new_run_id())
    assert idea_edges(db, DOI) == []
    builder.store_ideas(DOI, [USED, RESULT], REFS, new_run_id())
    forget(db, DOI)
    assert idea_edges(db, DOI) == []
    assert {label for label, _ in nodes(db, "idea").values()} == {USED.statement}
    assert set(nodes(db, "reference")) == {"ref:10.5555/w1"}
    assert builder.store_ideas("10.1234/never", [USED], REFS, new_run_id()) == 0
    assert idea_edges(db, "10.1234/never") == []


def test_kg2_unit_06_resumir_reads_ideas(settings, token) -> None:
    """KG2-UNIT-06 Resumir with AI on reads the paper's ideas (one call per body section, after the summary and its
    links) and stores them; Resumir without AI makes no idea call and leaves no idea."""
    from fastapi.testclient import TestClient

    from biovidgen.app import create_app
    from biovidgen.keys import KeyStore

    from .conftest import BASE, EXT_ORIGIN
    from .test_op4 import DOI as PAGE_DOI
    from .test_op4 import PAPER, blocks
    from .test_op5_llm import FakeKeyring, Provider

    ring = FakeKeyring()
    ring.set_password("BioVidGen", "openrouter", KEY)
    summary = Provider()
    asked: list[str] = []

    def post(url: str, body: bytes, headers: dict[str, str]) -> Answer | str:
        sent = json.loads(body)
        name = sent["response_format"]["json_schema"]["name"]
        if name == "paper_links":
            return reply(json.dumps({"links": []}))
        if name != "paper_ideas":
            return summary(url, body, headers)
        asked.append(sent["messages"][1]["content"])
        return reply(json.dumps({"ideas": []}))

    client = TestClient(create_app(settings, fetch=OpenAlex(), keys=KeyStore(ring), llm_post=post), base_url=BASE)
    h = {"Origin": EXT_ORIGIN, "X-BVG-Token": token}
    body = blocks(*PAPER).model_dump()
    assert client.post("/api/v1/text", json=body, headers=h).status_code == 200
    assert client.post("/api/v1/summary", json=body, headers=h).status_code == 200
    assert not asked
    assert client.post("/api/v1/summary?ai=1", json=body, headers=h).status_code == 200
    assert asked
    rows = [e for e in recent(settings.db_path, 50) if e.op == "KG2.ideas"]
    assert len(rows) == 1 and rows[0].sizes and rows[0].sizes["calls"] == len(asked)
    assert set(rows[0].sizes) == {
        "sections",
        "calls",
        "failed",
        "proposed",
        "restated",
        "ideas",
        "used",
        "added",
        "with_refs",
        "stored",
    }
    assert idea_edges(settings.db_path, PAGE_DOI) == []
