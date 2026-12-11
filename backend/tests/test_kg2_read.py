"""KG2 idea graph, increment 4 (ADR-0015, owner 2026-12-11): background and contribution are read from the idea graph.
Background = the ideas the paper uses, each with the sentence it is used in and where it was first present (the
earliest reference on this machine); contribution = the ideas it adds. Free-form questions (KGQ) see which sentences
carry ideas."""

from pathlib import Path

import pytest

from biovidgen.db import migrate
from biovidgen.graph import qa
from biovidgen.graph.criba import QUESTIONS, answer
from biovidgen.log import new_run_id
from biovidgen.summary.contracts import Reference

from .test_kg1 import DOI, OTHER
from .test_kg2_store import ADDED, GAP, REFS, RESULT, USED, built, idea


@pytest.fixture
def db(tmp_path: Path) -> Path:
    path = tmp_path / "kg.sqlite3"
    migrate(path)
    return path


def test_kg2_unit_07_criba_ideas(db: Path) -> None:
    """KG2-UNIT-07 IDEAS_USED answers the used ideas as background: the model's statement, the paper's verbatim
    sentence, and the earliest reference any paper on this machine ties the idea to (DOI, year), earliest first.
    IDEAS_ADDED answers the added ideas as the paper's, with their sentence. Without ideas both are notFound."""
    builder = built(db)
    assert {"IDEAS_USED", "IDEAS_ADDED"} <= set(QUESTIONS)
    for q in ("IDEAS_USED", "IDEAS_ADDED"):
        a = answer(db, DOI, q, None)
        assert not isinstance(a, str) and a.notFound and a.items == []
    builder.store_ideas(DOI, [GAP, USED, ADDED, RESULT], REFS, new_run_id())
    # another paper ties the same idea to an older source: that is where it was first present
    older = [*REFS, Reference(n=9, doi="10.1000/old", author="ng", year=1990)]
    gap_too = idea(GAP.statement, "introduction", "few studies have tested reminders", refs=["10.1000/two"])
    builder.store_ideas(OTHER, [gap_too], older, new_run_id())
    used = answer(db, DOI, "IDEAS_USED", None)
    assert not isinstance(used, str) and not used.notFound
    assert [(i.text, i.provenance, i.quote.text if i.quote else None) for i in used.items] == [
        (USED.statement, "background", USED.quote.text),  # W1 is from 2001 (OpenAlex)
        (GAP.statement, "background", GAP.quote.text),  # 10.1000/two, 2015
    ]
    assert [(i.source.doi, i.source.year) for i in used.items if i.source] == [("10.5555/w1", 2001),
                                                                               ("10.1000/two", 2015)]  # fmt: skip
    added = answer(db, DOI, "IDEAS_ADDED", None)
    assert not isinstance(added, str)
    assert [(i.text, i.provenance, i.quote) for i in added.items] == [
        (ADDED.statement, "paper", ADDED.quote),
        (RESULT.statement, "paper", RESULT.quote),
    ]


def test_kg2_unit_08_kgq_sees_ideas(db: Path) -> None:
    """KG2-UNIT-08 a free-form question over a paper with ideas packs each idea's sentence as a graph node marked
    used_idea or added_idea, with the paper's other nodes."""
    builder = built(db)
    builder.store_ideas(DOI, [USED, ADDED, RESULT], REFS, new_run_id())
    p = qa.pack(db, DOI, "¿Qué aporta el estudio sobre la adherencia?", 60_000)
    assert isinstance(p, qa.Pack)
    kinds = {n.quote.text: n.kinds for n in p.nodes}
    assert "used_idea" in kinds[USED.quote.text]
    assert "added_idea" in kinds[ADDED.quote.text] and "added_idea" in kinds[RESULT.quote.text]
    assert any(not {"used_idea", "added_idea"} & set(k) for k in kinds.values())  # KG1's nodes stay


def test_kg2_res_01_background_deadline(monkeypatch: pytest.MonkeyPatch) -> None:
    """KG2-RES-01 a call made after the answer (claim links, ideas) may take up to BACKGROUND_TIMEOUT_S (180 s; a live
    links call on 24 sentences took 58 s, so 60 s timed out three times); a summary call keeps TIMEOUT_S (60 s)."""
    from biovidgen.scholarly import http
    from biovidgen.summary import llm

    seen: list[float] = []
    monkeypatch.setattr(http, "fetch_once", lambda url, **kw: seen.append(kw["timeout_s"]) or "NETWORK")
    llm._post("https://integrate.api.nvidia.com/v1/chat/completions", b"{}", {})
    llm.slow_post("https://integrate.api.nvidia.com/v1/chat/completions", b"{}", {})
    assert seen == [llm.TIMEOUT_S, llm.BACKGROUND_TIMEOUT_S] == [60.0, 180.0]
