"""KG1 sections (ADR-0015 increment 1, the skeleton): the owner's fields as graph sections. A paper links to its main
topic, prerequisites, methodology, results and conclusions sections; each section contains the paper's verified
sentences (KG1 facts and OP5V quotes); authors, keywords and status hang off the paper. No LLM in this step."""

import json
from pathlib import Path

import pytest

from biovidgen.db import connect, migrate
from biovidgen.graph import build, qa
from biovidgen.graph.build import GraphBuilder
from biovidgen.log import new_run_id
from biovidgen.scholarly.resolve import _put
from biovidgen.summary import stub
from biovidgen.summary.validate import validate_and_store

from .test_kg1 import DOI, SECTIONS, OpenAlex, article, stored_text
from .test_op3 import PLOS, article_of
from .test_op12 import cr, decided, oa

INTRO = {"mainTopic": "Recordatorios por SMS y adherencia", "prerequisiteTopics": ["Adherencia terapéutica", "HbA1c"]}


@pytest.fixture
def db(tmp_path: Path) -> Path:
    path = tmp_path / "kg.sqlite3"
    migrate(path)
    return path


def edges(db: Path, rel: str | None = None) -> list[tuple[str, str, str, dict]]:
    with connect(db) as c:
        rows = c.execute("SELECT src, rel, dst, body FROM kg_edges WHERE paper = ? ORDER BY rowid", (DOI,)).fetchall()
    return [(s, r, d, json.loads(b)) for s, r, d, b in rows if rel is None or r == rel]


def node(db: Path, nid: str) -> tuple[str, str, dict] | None:
    with connect(db) as c:
        row = c.execute("SELECT kind, label, body FROM kg_nodes WHERE id = ?", (nid,)).fetchone()
    return (row[0], row[1], json.loads(row[2])) if row else None


def sec(name: str) -> str:
    return f"section:{DOI}:{name}"


def summarise(db: Path, intro: dict | None = INTRO) -> None:
    text = article()
    drafts = {**stub.drafts(text), **({"intro": intro} if intro else {})}
    assert not isinstance(validate_and_store(db, new_run_id(), DOI, drafts, text, stub.meta(text)), str)


def test_kg1_unit_18_sections_without_a_summary(db: Path) -> None:
    """KG1-UNIT-18 every built paper gets its sections from KG1's own sentences, with no LLM: design and methods in
    methodology, contribution and limitation in conclusions, aim and gap in main topic, abbreviations the paper never
    defines in prerequisites. Each contained sentence is verbatim at its offsets."""
    GraphBuilder(db, fetch=OpenAlex()).build(article(), new_run_id())
    has = {d for s, _, d, _ in edges(db, "HAS_SECTION")}
    assert {sec("methodology"), sec("conclusions"), sec("main_topic")} <= has
    contains = edges(db, "CONTAINS")
    by_section = {s: [b["kind"] for t, _, _, b in contains if t == s] for s in has}
    assert {"design", "method"} <= set(by_section[sec("methodology")])
    assert {"contribution", "limitation"} <= set(by_section[sec("conclusions")])
    assert {"aim", "gap"} <= set(by_section[sec("main_topic")])
    for _, _, _, b in contains:
        q = b["quote"]
        assert q["text"] in SECTIONS[q["section"]]
    assert node(db, sec("methodology"))[0] == "section"  # type: ignore[index]


def test_kg1_unit_19_sections_from_the_summary(db: Path) -> None:
    """KG1-UNIT-19 after Resumir the sections also hold OP5V's verified quotes (kind claim) and the slot's Spanish
    text; main topic carries OP5 call 1's topic; prerequisites need shared concept nodes labelled background
    knowledge, so two papers that assume one concept meet at one node."""
    builder = GraphBuilder(db, fetch=OpenAlex())
    builder.build(article(), new_run_id())
    summarise(db)
    builder.link(DOI, new_run_id())
    results = node(db, sec("results"))
    assert results and results[2]["status"] == "verified" and results[2]["summaryEs"]
    claims = [b for s, _, _, b in edges(db, "CONTAINS") if s == sec("results") and b["kind"] == "claim"]
    assert claims and all(c["quote"]["text"] in SECTIONS[c["quote"]["section"]] for c in claims)
    assert node(db, sec("main_topic"))[2]["text"] == INTRO["mainTopic"]  # type: ignore[index]
    needs = edges(db, "NEEDS")
    assert [d for _, _, d, _ in needs] == ["concept:adherencia terapeutica", "concept:hba1c"]
    assert all(b["label"] == "background_knowledge" for _, _, _, b in needs)
    assert node(db, "concept:hba1c")[:2] == ("concept", "HbA1c")  # type: ignore[index]
    builder.build(article(), new_run_id())  # a rebuild keeps the sections: they come from the stores again
    assert len(edges(db, "NEEDS")) == 2 and node(db, sec("results"))


def test_kg1_unit_20_authors_keywords_status(db: Path) -> None:
    """KG1-UNIT-20 the paper links to its authors and keywords (OP3 cache) and to its latest status (OP12), as shared
    author and keyword nodes and one status node per paper."""
    _put(db, article_of(PLOS, DOI))
    check = decided(oa(True, doi=DOI), cr(doi=DOI), DOI).check
    with connect(db) as c:
        c.execute(
            "INSERT INTO status_checks (doi, checked_at, body) VALUES (?, ?, ?)",
            (DOI, check.checkedAt, check.model_dump_json()),
        )
    GraphBuilder(db, fetch=OpenAlex()).build(article(), new_run_id())
    assert len(edges(db, "BY")) == len(article_of(PLOS, DOI).authors) > 0
    assert len(edges(db, "TAGGED")) == len(article_of(PLOS, DOI).keywords) > 0
    ((_, _, status, _),) = edges(db, "HAS_STATUS")
    assert node(db, status)[2]["retractionNature"] == "retraction"  # type: ignore[index]


def test_kg1_sec_08_forget_sections(db: Path) -> None:
    """KG1-SEC-08 (D46) forgetting a paper also removes its section and status nodes, which hold its sentences and
    summary text; shared concept, author and keyword nodes stay (they hold no paper text). No full section text is
    stored (KG1-SEC-05 still holds)."""
    builder = GraphBuilder(db, fetch=OpenAlex())
    builder.build(article(), new_run_id())
    summarise(db)
    builder.link(DOI, new_run_id())
    assert '"sections"' not in stored_text(db)
    build.forget(db, DOI)
    assert node(db, sec("results")) is None and node(db, sec("methodology")) is None
    assert node(db, "concept:hba1c") is not None and not edges(db)


def test_kg1_unit_21_pack_reads_sections(db: Path) -> None:
    """KG1-UNIT-21 the KGQ evidence pack takes the sections' contained sentences: a summary quote that no KG1 rule
    found reaches the model as a `claim` node."""
    builder = GraphBuilder(db, fetch=OpenAlex())
    builder.build(article(), new_run_id())
    summarise(db)
    builder.link(DOI, new_run_id())
    p = qa.pack(db, DOI, "¿Qué encontraron?", 20_000)
    assert isinstance(p, qa.Pack)
    assert any("claim" in n.kinds for n in p.nodes)


def test_kg1_unit_22_resumir_links_sections(settings, token) -> None:
    """KG1-UNIT-22 Resumir on a built paper refreshes its sections from the new summary (one KG1.link log row, sizes
    only); on a paper not built yet it builds nothing."""
    from fastapi.testclient import TestClient

    from biovidgen.app import create_app
    from biovidgen.log import recent

    from .conftest import BASE, EXT_ORIGIN
    from .test_op4 import DOI as PAGE_DOI
    from .test_op4 import PAPER, blocks

    client = TestClient(create_app(settings, fetch=OpenAlex()), base_url=BASE)
    h = {"Origin": EXT_ORIGIN, "X-BVG-Token": token}
    body = blocks(*PAPER).model_dump()
    assert client.post("/api/v1/summary", json=body, headers=h).status_code == 200
    assert not [e for e in recent(settings.db_path, 50) if e.op == "KG1.link"]  # not built: nothing to link
    assert client.post("/api/v1/text", json=body, headers=h).status_code == 200  # builds the graph
    assert client.post("/api/v1/summary", json=body, headers=h).status_code == 200
    rows = [e for e in recent(settings.db_path, 50) if e.op == "KG1.link"]
    assert rows and rows[0].sizes and rows[0].sizes["sections"] >= 3
    with connect(settings.db_path) as c:
        got = c.execute("SELECT body FROM kg_nodes WHERE id = ?", (f"section:{PAGE_DOI}:results",)).fetchone()
    assert got and json.loads(got[0])["status"] in ("verified", "no_verificado")


def test_kg1_unit_23_sections_question(db: Path) -> None:
    """KG1-UNIT-23 the SECTIONS criba question lists each section's sentences in section order (main topic,
    prerequisites, methodology, results, conclusions), each sentence once per section, keyed by section, with its
    quote; prerequisite concepts come as background items (rule 10)."""
    from biovidgen.graph.criba import answer

    builder = GraphBuilder(db, fetch=OpenAlex())
    builder.build(article(), new_run_id())
    summarise(db)
    builder.link(DOI, new_run_id())
    a = answer(db, DOI, "SECTIONS", None)
    assert not isinstance(a, str) and not a.notFound
    keys = [i.key for i in a.items]
    order = ["main_topic", "prerequisites", "methodology", "results", "conclusions"]
    assert keys == sorted(keys, key=order.index) and {"methodology", "results", "conclusions"} <= set(keys)
    paper = [i for i in a.items if i.provenance == "paper"]
    assert all(i.quote and i.text == i.quote.text and i.text in SECTIONS[i.quote.section] for i in paper)
    spans = [(i.key, i.quote.section, i.quote.start) for i in paper if i.quote]
    assert len(spans) == len(set(spans))
    assert [i.text for i in a.items if i.provenance == "background"] == INTRO["prerequisiteTopics"]
