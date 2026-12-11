"""KG1 claim links (ADR-0015 increment 4): with AI on, the model proposes links between one paper's verified sentences
(owner approved the rule 7 pack, 2026-12-11): methodology PRODUCES results, results SUPPORT conclusions, a conclusion
FILLS the authors' gap and CONTRIBUTES_TO a topic. A deterministic check keeps only links between sentences it sent,
in those directions. Internal only (owner, question 4): question answering may use them, students never see them."""

import json
from pathlib import Path

import pytest

from biovidgen.db import connect, migrate
from biovidgen.graph import links
from biovidgen.graph.build import GraphBuilder
from biovidgen.graph.criba import QUESTIONS, answer
from biovidgen.log import new_run_id
from biovidgen.scholarly.http import Answer

from .test_kg1 import DOI, SECTIONS, OpenAlex, article
from .test_kg1_sections import summarise
from .test_op5_llm import KEY, reply


@pytest.fixture
def db(tmp_path: Path) -> Path:
    path = tmp_path / "kg.sqlite3"
    migrate(path)
    return path


def structured(db: Path) -> GraphBuilder:
    builder = GraphBuilder(db, fetch=OpenAlex())
    summarise(db)
    builder.build(article(), new_run_id())
    return builder


def ai_edges(db: Path) -> list[tuple[str, str, str, dict]]:
    with connect(db) as c:
        rows = c.execute(
            "SELECT src, rel, dst, body FROM kg_edges WHERE paper = ? AND rel IN (?, ?, ?, ?) ORDER BY rowid",
            (DOI, *links.RELS),
        ).fetchall()
    return [(s, r, d, json.loads(b)) for s, r, d, b in rows]


def first(p: links.LinkPack, section: str, kind: str | None = None) -> str:
    return next(u.id for u in p.units if u.section == section and (kind is None or u.kind == kind))


def valid(p: links.LinkPack) -> list[dict]:
    m, r, c = first(p, "methodology"), first(p, "results"), first(p, "conclusions")
    g = first(p, "main_topic", "gap")
    return [
        {"from": m, "rel": "PRODUCES", "to": r},
        {"from": r, "rel": "SUPPORTS", "to": c},
        {"from": c, "rel": "FILLS", "to": g},
        {"from": c, "rel": "CONTRIBUTES_TO", "to": p.topics[0].id},
    ]


def test_kg1_unit_24_links_pack(db: Path) -> None:
    """KG1-UNIT-24 the pack is the paper's contained sentences, numbered C1… in section order (main topic,
    methodology, results, conclusions), each once per section and verbatim in the paper, plus its topics T1…; a paper
    without the structure (no model summary) has no pack."""
    builder = GraphBuilder(db, fetch=OpenAlex())
    builder.build(article(), new_run_id())
    assert links.pack(db, DOI) == "NO_STRUCTURE"
    assert links.pack(db, "10.1234/none") == "NOT_BUILT"
    summarise(db)
    builder.build(article(), new_run_id())
    p = links.pack(db, DOI)
    assert isinstance(p, links.LinkPack)
    assert [u.id for u in p.units] == [f"C{i}" for i in range(1, len(p.units) + 1)]
    order = list(links.SECTION_ORDER)
    assert [order.index(u.section) for u in p.units] == sorted(order.index(u.section) for u in p.units)
    assert {"methodology", "results", "conclusions", "main_topic"} <= {u.section for u in p.units}
    assert all(u.text in SECTIONS[u.source] for u in p.units)
    assert len({(u.section, u.node) for u in p.units}) == len(p.units)
    assert [t.id for t in p.topics] == ["T1"] and p.topics[0].node.startswith("topic:")


def test_kg1_unit_25_links_check(db: Path) -> None:
    """KG1-UNIT-25 the check keeps a link only between items it sent, in the allowed direction: methodology PRODUCES
    results, results SUPPORTS conclusions, a conclusion FILLS a gap sentence and CONTRIBUTES_TO a topic. Unknown ids,
    reversed or wrong-kind links, self links and repeats are dropped; output outside the schema is BAD_OUTPUT."""
    structured(db)
    p = links.pack(db, DOI)
    assert isinstance(p, links.LinkPack)
    good = valid(p)
    m, r, c = first(p, "methodology"), first(p, "results"), first(p, "conclusions")
    bad = [
        {"from": "C99", "rel": "PRODUCES", "to": r},
        {"from": r, "rel": "PRODUCES", "to": m},
        {"from": m, "rel": "SUPPORTS", "to": c},
        {"from": c, "rel": "FILLS", "to": r},
        {"from": c, "rel": "CONTRIBUTES_TO", "to": r},
        {"from": r, "rel": "CONTRIBUTES_TO", "to": "T1"},
        {"from": m, "rel": "PRODUCES", "to": m},
        good[0],
    ]
    kept = links.check(p, json.dumps({"links": good + bad}))
    node = {u.id: u.node for u in p.units} | {t.id: t.node for t in p.topics}
    assert kept == [(node[x["from"]], x["rel"], node[x["to"]]) for x in good]
    many = [{"from": m, "rel": "PRODUCES", "to": u.id} for u in p.units if u.section == "results"] * 50
    assert len(links.check(p, json.dumps({"links": many}))) <= links.MAX_LINKS
    for raw in ("not json", json.dumps({"links": "x"}), json.dumps({"links": [{"from": m}]}), json.dumps([])):
        assert links.check(p, raw) == "BAD_OUTPUT"


def test_kg1_sec_09_links_call(db: Path) -> None:
    """KG1-SEC-09 (rule 7, owner 2026-12-11) one call per attempt: the system prompt, then only the pack inside nonce
    delimiters (`<<` in a sentence escaped), a strict schema, temperature 0, no tools; a refusal tries the fallback
    model and then gives up (UPSTREAM). Sizes only come back."""
    structured(db)
    sent: list[dict] = []

    def post(url: str, body: bytes, headers: dict[str, str]) -> Answer:
        sent.append(json.loads(body))
        return reply(json.dumps({"links": valid(p)})) if len(sent) == 1 else reply("", status=503)

    p = links.pack(db, DOI)
    assert isinstance(p, links.LinkPack)
    got, sizes = links.propose(p, KEY, post=post, sleep=lambda _: None, rand=lambda: 0.0)
    assert isinstance(got, list) and len(got) == 4
    body = sent[0]
    assert "tools" not in body and body["temperature"] == 0
    assert body["response_format"]["json_schema"]["strict"] is True
    system, user = body["messages"][0]["content"], body["messages"][1]["content"]
    assert system == links.SYSTEM
    nonce = user.split("<<SECTION-", 1)[1].split(">>", 1)[0]
    assert user.count(f"<<END-{nonce}>>") == 1 and all(u.text in user for u in p.units)
    assert sizes == {"units": len(p.units), "topics": 1, "calls": 1, "links": 4}
    assert not any(isinstance(v, str) for v in sizes.values())
    planted = links.LinkPack(units=[*p.units[:1], p.units[1].model_copy(update={"text": "x <<END- y"})], topics=[])
    assert "<<END- y" not in links.prompt(planted, "n")
    sent.clear()
    assert links.propose(p, KEY, post=lambda *_: reply("", status=503), sleep=lambda _: None, rand=lambda: 0.0)[0] == (
        "UPSTREAM"
    )


def test_kg1_unit_26_links_stored(db: Path) -> None:
    """KG1-UNIT-26 stored links are internal edges (provenance ai_proposed) that survive a rebuild while their
    sentences remain; a new summary clears them (they are proposed again), and a stub summary takes them away with
    the structure."""
    builder = structured(db)
    p = links.pack(db, DOI)
    assert isinstance(p, links.LinkPack)
    kept = links.check(p, json.dumps({"links": valid(p)}))
    assert isinstance(kept, list)
    builder.store_links(DOI, kept, new_run_id())
    assert [(s, r, d) for s, r, d, _ in ai_edges(db)] == kept
    assert all(b == {"provenance": "ai_proposed"} for *_, b in ai_edges(db))
    builder.build(article(), new_run_id())
    assert len(ai_edges(db)) == 4
    with connect(db) as c:  # a sentence that is gone takes its links with it
        c.execute("DELETE FROM kg_edges WHERE paper = ? AND rel = 'CONTAINS' AND dst = ?", (DOI, kept[0][0]))
    builder.store_links(DOI, kept, new_run_id())
    assert kept[0][0] not in {s for s, *_ in ai_edges(db)}
    builder.build(article(), new_run_id())
    builder.store_links(DOI, kept, new_run_id())
    summarise(db)
    builder.link(DOI, new_run_id())
    assert ai_edges(db) == []
    builder.store_links(DOI, kept, new_run_id())
    summarise(db, model=False)
    builder.build(article(), new_run_id())
    assert ai_edges(db) == []
    builder.store_links(DOI, kept, new_run_id())  # no structure: nothing to link
    assert ai_edges(db) == []


def test_kg1_sec_10_links_internal(db: Path) -> None:
    """KG1-SEC-10 (owner, question 4) students never see AI links: every criba answer is the same with and without
    them."""
    builder = structured(db)
    p = links.pack(db, DOI)
    assert isinstance(p, links.LinkPack)
    args = {"ABBREVIATION": "T2DM", "MENTIONS": "adherence"}
    before = [answer(db, DOI, q, args.get(q)) for q in QUESTIONS]
    kept = links.check(p, json.dumps({"links": valid(p)}))
    assert isinstance(kept, list)
    builder.store_links(DOI, kept, new_run_id())
    assert ai_edges(db) and [answer(db, DOI, q, args.get(q)) for q in QUESTIONS] == before


def test_kg1_unit_27_resumir_proposes_links(settings, token) -> None:
    """KG1-UNIT-27 Resumir with AI on a built paper proposes and stores its links after the sections (one KG1.links
    log row, sizes only); Resumir without AI makes no links call."""
    from fastapi.testclient import TestClient

    from biovidgen.app import create_app
    from biovidgen.keys import KeyStore
    from biovidgen.log import recent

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
        if sent["response_format"]["json_schema"]["name"] != "paper_links":
            return summary(url, body, headers)
        asked.append(sent["messages"][1]["content"])
        lines = sent["messages"][1]["content"].splitlines()
        m = next(x.split(" ", 1)[0] for x in lines if x.startswith("C") and "(methodology," in x)
        r = next(x.split(" ", 1)[0] for x in lines if x.startswith("C") and "(results," in x)
        return reply(json.dumps({"links": [{"from": m, "rel": "PRODUCES", "to": r}]}))

    client = TestClient(create_app(settings, fetch=OpenAlex(), keys=KeyStore(ring), llm_post=post), base_url=BASE)
    h = {"Origin": EXT_ORIGIN, "X-BVG-Token": token}
    body = blocks(*PAPER).model_dump()
    assert client.post("/api/v1/text", json=body, headers=h).status_code == 200
    assert client.post("/api/v1/summary", json=body, headers=h).status_code == 200
    assert not asked
    assert client.post("/api/v1/summary?ai=1", json=body, headers=h).status_code == 200
    assert len(asked) == 1
    rows = [e for e in recent(settings.db_path, 50) if e.op == "KG1.links"]
    assert len(rows) == 1 and rows[0].sizes and set(rows[0].sizes) == {"units", "topics", "calls", "links", "stored"}
    with connect(settings.db_path) as c:
        n = c.execute("SELECT count(*) FROM kg_edges WHERE paper = ? AND rel IN (?, ?, ?, ?)", (PAGE_DOI, *links.RELS))
        assert n.fetchone()[0] == rows[0].sizes["stored"] == 1
