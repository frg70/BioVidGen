"""OP5 P0 stub: deterministic drafts (no model call) so the summary path runs end to end through OP5V."""

from fastapi.testclient import TestClient

from biovidgen.app import create_app
from biovidgen.config import Settings
from biovidgen.log import recent
from biovidgen.summary import stub
from biovidgen.summary.contracts import SectionDraft
from biovidgen.summary.validate import get_latest_summary

from .conftest import BASE, EXT_ORIGIN
from .test_kg1 import OpenAlex
from .test_op4 import DOI, PAPER, blocks, h, p, seg


def test_op5_unit_01_stub_drafts_verify() -> None:
    """OP5-UNIT-01 the stub returns valid SectionDrafts: "[pendiente]" and the first sentence of ≥20 chars as quote."""
    text = seg(*PAPER)
    drafts = stub.drafts(text)
    parsed = [SectionDraft.model_validate(d) for d in drafts["sections"]]
    assert [d.section for d in parsed] == ["methodology", "results", "conclusions"]
    assert all(d.summaryEs == stub.PENDING for d in parsed)
    assert parsed[0].evidence[0].quote == "We used logistic regression."
    assert parsed[0].evidence[0].section == "methods"
    assert parsed[1].evidence[0].quote == "Adherence rose to 78%."
    assert parsed[2].evidence[0].quote == "Text reminders improve adherence."
    assert parsed[2].evidence[0].section == "conclusions"
    assert "intro" not in drafts  # no topics without a model


def test_op5_unit_01_short_and_long_sentences_skipped() -> None:
    """OP5-UNIT-01 a sentence under 20 chars or over 400 is not used as the quote; the next one is."""
    long = "word " * 100 + "end."
    text = seg(h("Methods"), p("Short one. " + long + " Patients were randomised by computer."), h("Results"), p("x"))
    methods = next(d for d in stub.drafts(text)["sections"] if d["section"] == "methodology")
    assert methods["evidence"][0]["quote"] == "Patients were randomised by computer."


def test_op5_unit_01_quote_does_not_take_a_subheading() -> None:
    """OP5-UNIT-01 a subheading block before the first sentence is not glued onto the quote (P0 exit, BMC page)."""
    text = seg(
        h("Methods"),
        p("Study design and participants"),
        p("Patients were randomised by computer in two sites."),
        h("Results"),
        p("x"),
    )
    methods = next(d for d in stub.drafts(text)["sections"] if d["section"] == "methodology")
    assert methods["evidence"][0]["quote"] == "Patients were randomised by computer in two sites."


def test_op5_unit_09_missing_section_not_reported() -> None:
    """OP5-UNIT-09 a missing section gives a notReported draft with no quote; conclusions fall back to discussion."""
    text = seg(
        h("Methods"),
        p("We used logistic regression in all adults."),
        h("Discussion"),
        p("Reminders helped every group."),
    )
    by = {d["section"]: d for d in stub.drafts(text)["sections"]}
    assert by["results"] == {"section": "results", "summaryEs": stub.PENDING, "evidence": [], "notReported": True}
    assert by["conclusions"]["evidence"] == [{"quote": "Reminders helped every group.", "section": "discussion"}]


def test_op5_unit_01_route_validates_and_stores(settings: Settings, token: str) -> None:
    """OP5-UNIT-01 POST /api/v1/summary: page blocks → stub drafts → OP5V; the stored Summary is answered."""
    client = TestClient(create_app(settings, fetch=OpenAlex()), base_url=BASE)
    body = blocks(*PAPER).model_dump()
    assert client.post("/api/v1/summary", json=body, headers={"Origin": EXT_ORIGIN}).status_code == 401
    hd = {"Origin": EXT_ORIGIN, "X-BVG-Token": token}
    r = client.post("/api/v1/summary", json=body, headers=hd)
    assert r.status_code == 200, r.text
    s = r.json()
    assert s["provider"] == "stub"
    assert {k: v["status"] for k, v in s["sections"].items()} == dict.fromkeys(
        ("methodology", "results", "conclusions"), "verified"
    )
    ev = s["sections"]["results"]["evidence"][0]
    assert ev["quote"] == "Adherence rose to 78%."
    stored = get_latest_summary(settings.db_path, DOI)
    assert stored is not None and stored.model_dump(mode="json") == s
    assert any(e.op == "OP5.stub" and e.outcome == "ok" for e in recent(settings.db_path, 50))
    assert client.post("/api/v1/summary", json=dict(body, doi="nope"), headers=hd).json() == {"error": "BAD_DOI"}
    assert client.post("/api/v1/summary", json={"doi": DOI}, headers=hd).status_code == 422


def test_op5_sec_text_not_logged(settings: Settings, token: str) -> None:
    """OP5 stub logs sizes only: no page text reaches the log ring (rule 1)."""
    client = TestClient(create_app(settings, fetch=OpenAlex()), base_url=BASE)
    client.post(
        "/api/v1/summary", json=blocks(*PAPER).model_dump(), headers={"Origin": EXT_ORIGIN, "X-BVG-Token": token}
    )
    dumped = " ".join(e.model_dump_json() for e in recent(settings.db_path, 50))
    assert "logistic regression" not in dumped and "Adherence rose" not in dumped
