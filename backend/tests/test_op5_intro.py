"""OP5 call 1 (plan §formulation; ADR-0006 fields): main topic and prerequisite topics from one section, the abstract
(or the introduction when there is none), behind the AI switch. Prerequisites are background knowledge, not from the
paper (rule 10)."""

import json

import pytest
from fastapi.testclient import TestClient

from biovidgen.app import create_app
from biovidgen.config import Settings
from biovidgen.keys import KeyStore
from biovidgen.log import recent
from biovidgen.summary import llm

from .conftest import BASE, EXT_ORIGIN
from .test_kg1 import OpenAlex
from .test_op4 import PAPER, blocks, seg
from .test_op5_llm import KEY, FakeKeyring, Provider, reply


@pytest.fixture(autouse=True)
def fresh() -> None:
    """The draft cache (which also holds call 1) is per process: each test starts clean."""
    llm.reset()


GOOD = {"mainTopic": "Metformina en hígado graso", "prerequisiteTopics": ["Resistencia a la insulina", "HbA1c"]}


def intro(provider: Provider, text=None) -> tuple[dict | None, dict]:
    return llm.intro(text or seg(*PAPER), KEY, post=provider, sleep=lambda _: None, rand=lambda: 0.0)


def test_op5_unit_26_intro_call() -> None:
    """OP5-UNIT-26 one call, one section (the abstract), the intro prompt, a strict schema with mainTopic and
    prerequisiteTopics, temperature 0, no tools; the answer becomes the `intro` draft OP5V reads."""
    p = Provider(reply(GOOD))
    text = seg(*PAPER)
    got, sizes = intro(p, text)
    assert got == GOOD and sizes["calls"] == 1 and sizes["topics"] == 2
    ((url, sent, headers),) = p.calls
    assert url == llm.PROVIDERS[llm.PROVIDER].url and headers["Authorization"] == f"Bearer {KEY}"
    assert KEY not in json.dumps(sent)
    assert sent["messages"][0]["content"] == llm.INTRO_SYSTEM and sent["temperature"] == 0
    assert not {"tools", "tool_choice", "functions"} & set(sent)
    fmt = sent["response_format"]["json_schema"]
    assert fmt["strict"] and set(fmt["schema"]["required"]) == {"mainTopic", "prerequisiteTopics"}
    user = sent["messages"][1]["content"]
    assert "Sección: abstract" in user and text.sections["abstract"].text.split(". ")[0] in user
    assert text.sections["methods"].text.split(". ")[0] not in user  # one section only (rule 7)


def test_op5_unit_27_intro_source_and_bounds() -> None:
    """OP5-UNIT-27 without an abstract the introduction is sent; with neither, no call. At most 10 topics; a topic over
    100 characters, empty, or rating the paper (rule 10) is dropped; a main topic that rates the paper is dropped."""
    text = seg(*PAPER)
    no_abs = text.model_copy(update={"sections": {k: v for k, v in text.sections.items() if k != "abstract"}})
    p = Provider(reply(GOOD))
    intro(p, no_abs)
    assert "Sección: introduction" in p.calls[0][1]["messages"][1]["content"]
    bare = text.model_copy(update={"sections": {"methods": text.sections["methods"]}})
    none = Provider()
    assert intro(none, bare)[0] is None and not none.calls
    many = {"mainTopic": "Un estudio de alta calidad", "prerequisiteTopics": [f"Tema {i}" for i in range(14)]
            + ["x" * 101, " ", "Un ensayo confiable"]}  # fmt: skip
    got, _ = intro(Provider(reply(many)))
    assert got == {"mainTopic": None, "prerequisiteTopics": [f"Tema {i}" for i in range(10)]}


def test_op5_unit_28_intro_failures() -> None:
    """OP5-UNIT-28 an answer that is not the schema, or a refused call, gives no intro: the summary goes on without it
    (no repair call; the slots matter more). A good answer is cached like the slots."""
    for bad in (reply("no json"), reply({"mainTopic": 3}), reply({"summaryEs": "x"})):
        llm.reset()
        p = Provider(bad)
        assert intro(p)[0] is None and len(p.calls) == 1
    down = Provider(*["NETWORK"] * 10)
    got, sizes = intro(down)
    assert got is None and sizes["calls"] == len(down.calls) > 0
    first = Provider(reply(GOOD))
    intro(first)
    assert intro(Provider())[0] == GOOD  # a good answer is kept for the same paper: no second call


def test_op5_unit_29_route_main_topic_and_prerequisites(settings: Settings, token: str) -> None:
    """OP5-UNIT-29 with AI on, the Summary carries the main topic and the prerequisites labelled background knowledge;
    the stub has none; the OP5.intro log row has counts only, no topic text."""
    ring = FakeKeyring()
    ring.set_password("BioVidGen", "openrouter", KEY)

    def post(url: str, body: bytes, headers: dict[str, str]):
        sent = json.loads(body)
        return reply(GOOD) if sent["messages"][0]["content"] == llm.INTRO_SYSTEM else Provider()(url, body, headers)

    client = TestClient(create_app(settings, fetch=OpenAlex(), keys=KeyStore(ring), llm_post=post), base_url=BASE)
    h = {"Origin": EXT_ORIGIN, "X-BVG-Token": token}
    body = blocks(*PAPER).model_dump()
    stub = client.post("/api/v1/summary", json=body, headers=h).json()
    assert stub["mainTopic"] is None and stub["prerequisiteTopics"] == []
    r = client.post("/api/v1/summary?ai=1", json=body, headers=h).json()
    assert r["mainTopic"] == GOOD["mainTopic"]
    assert r["prerequisiteTopics"] == [
        {"topic": t, "label": "background_knowledge"} for t in GOOD["prerequisiteTopics"]
    ]
    rows = [e for e in recent(settings.db_path, 50) if e.op == "OP5.intro"]
    assert len(rows) == 1 and rows[0].sizes == {"calls": 1, "topics": 2, "main": 1}
    assert "Metformina" not in json.dumps([e.__dict__ for e in recent(settings.db_path, 50)])
