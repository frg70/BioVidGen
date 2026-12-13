"""KG2 idea graph, increment 2 (ADR-0015): with AI on, each section is read as a set of ideas, one call per section
(rule 7 as it stands). An idea is kept only with a quote found verbatim in that section (OP5V's matcher), no number
its quote lacks and no verdict; whether the paper uses it or adds it is the model's reading, and the references it
came from are read from the citation markers of its sentence, not from the model."""

import json

from biovidgen.graph import ideas
from biovidgen.scholarly.http import Answer
from biovidgen.summary.contracts import ArticleText
from biovidgen.text import references as rf

from .test_op5_llm import KEY, reply

INTRO = (
    "Type 2 diabetes affects 14 million adults in Mexico [1]. "
    "HbA1c reflects about three months of blood glucose because red cells live about 120 days [4]. "
    "Text reminders changed health behaviour in earlier trials (Brown and Lee 2015). "
    "We tested whether SMS reminders improve adherence."
)
RESULTS = "Adherence rose to 78% in the reminder group. HbA1c fell by 0.8% at six months."
REFS = rf.parse(
    [
        "1. Smith J. Diabetes in Mexico. Lancet 2020. doi:10.1000/one",
        "2. Pérez A. Other. 2019.",
        "3. Lee H. Book. 2018.",
        "4. Nguyen T. HbA1c and red cells. Diabetes Care 2017. doi:10.1000/four",
        "5. Brown R, Lee K. Reminders and behaviour. BMJ 2015. doi:10.1000/five",
    ]
)


def article(sections: dict[str, str] | None = None) -> ArticleText:
    secs = sections if sections is not None else {"introduction": INTRO, "results": RESULTS}
    return ArticleText.model_validate(
        {
            "doi_norm": "10.1234/kg2.a",
            "contentHash": "h",
            "source": "dom",
            "sections": {n: {"text": t, "headingSeen": n, "mergedWith": None} for n, t in secs.items()},
            "missing": [],
            "language": "en",
            "usable": True,
            "truncated": False,
            "headingsVersion": "v",
            "schemaVersion": 2,
            "references": [r.model_dump() for r in REFS],
        }
    )


def idea(statement: str, quote: str, status: str = "used") -> dict:
    return {"statement": statement, "quote": quote, "status": status}


def test_kg2_unit_03_ideas_check() -> None:
    """KG2-UNIT-03 an idea is kept with its verbatim quote (section offsets) and its sentence's references, even when
    the quote stops before the marker; dropped when the quote is not in the section, when the statement has a number
    the quote lacks, rates the paper, is empty or too long; once per quote; at most MAX_IDEAS per section. Output
    outside the schema is BAD_OUTPUT."""
    raw = {
        "ideas": [
            idea("La HbA1c refleja unos tres meses de glucosa.", "HbA1c reflects about three months of blood glucose"),
            idea("Los recordatorios cambian conductas.", "Text reminders changed health behaviour in earlier trials"),
            idea("Probamos recordatorios por SMS.", "We tested whether SMS reminders improve adherence", "added"),
            idea("La diabetes afecta a 20 millones.", "Type 2 diabetes affects 14 million adults in Mexico"),
            idea("Algo inventado.", "Reminders cured diabetes in every patient"),
            idea("Un estudio excelente y confiable.", "We tested whether SMS reminders improve adherence"),
            idea("", "Type 2 diabetes affects 14 million adults in Mexico"),
            idea("x" * (ideas.STATEMENT_MAX + 1), "Type 2 diabetes affects 14 million adults in Mexico"),
            idea("Otra vez la HbA1c.", "HbA1c reflects about three months of blood glucose"),
        ]
    }
    got = ideas.check("introduction", INTRO, REFS, json.dumps(raw))
    assert isinstance(got, list)
    assert [(i.statement, i.status, i.refs) for i in got] == [
        ("La HbA1c refleja unos tres meses de glucosa.", "used", ["10.1000/four"]),
        ("Los recordatorios cambian conductas.", "used", ["10.1000/five"]),
        ("Probamos recordatorios por SMS.", "added", []),
    ]
    for i in got:
        assert i.quote.section == "introduction" and INTRO[i.quote.start : i.quote.end] == i.quote.text
    many = {"ideas": [idea(f"Idea {k}.", s) for k, s in enumerate(INTRO.split(". ") * 10)]}
    assert len(ideas.check("introduction", INTRO, REFS, json.dumps(many))) <= ideas.MAX_IDEAS  # type: ignore[arg-type]
    bad = [
        "no json",
        json.dumps({"ideas": [idea("a", "b", "maybe")]}),
        json.dumps({"ideas": [{"statement": "a"}]}),
        json.dumps([]),
    ]
    for raw_bad in bad:
        assert ideas.check("introduction", INTRO, REFS, raw_bad) == "BAD_OUTPUT"


def test_kg2_sec_02_ideas_call() -> None:
    """KG2-SEC-02 (rule 7) one call per section that has text, each with the ideas system prompt and only that
    section inside nonce delimiters, a strict schema, temperature 0, no tools; a section whose call fails does not
    stop the others. Sizes only come back, with how many ideas the model proposed."""
    sent: list[dict] = []

    def post(url: str, body: bytes, headers: dict[str, str]) -> Answer:
        payload = json.loads(body)
        sent.append(payload)
        user = payload["messages"][1]["content"]
        if "Sección: results" in user:
            return reply("", status=503)
        return reply(json.dumps({"ideas": [idea("Probamos recordatorios.", "We tested whether SMS reminders"),
                                           idea("Inventada.", "Not in the section at all")]}))  # fmt: skip

    got, sizes = ideas.extract(article(), KEY, post=post, sleep=lambda _: None, rand=lambda: 0.0)
    assert [(i.quote.section, i.status) for i in got] == [("introduction", "used")]
    intro_calls = [s for s in sent if "Sección: introduction" in s["messages"][1]["content"]]
    assert len(intro_calls) == 1
    body = intro_calls[0]
    assert body["messages"][0]["content"] == ideas.SYSTEM and "tools" not in body and body["temperature"] == 0
    assert body["response_format"]["json_schema"]["strict"] is True
    user = body["messages"][1]["content"]
    nonce = user.split("<<SECTION-", 1)[1].split(">>", 1)[0]
    assert f"<<END-{nonce}>>" in user and INTRO in user and RESULTS not in user
    assert sizes["sections"] == 2 and sizes["failed"] == 1 and sizes["ideas"] == 1 and sizes["with_refs"] == 0
    assert sizes["proposed"] == 2  # what the model gave, so the share kept verbatim can be measured
    assert all(isinstance(v, int) for v in sizes.values())
    none, nsizes = ideas.extract(article({"abstract": INTRO}), KEY, post=post, sleep=lambda _: None, rand=lambda: 0.0)
    assert none == [] and nsizes["sections"] == 0


def test_kg2_unit_13_restated_ideas() -> None:
    """KG2-UNIT-13 (ideas.v2, model review 2026-12-12) the paper's own finding repeated in another section is
    "restated": the schema offers it, check accepts it and keeps no idea for it (neither used nor added), and the
    prompt defines it."""
    assert ideas.SCHEMA["properties"]["ideas"]["items"]["properties"]["status"]["enum"] == ["used", "added", "restated"]
    raw = {
        "ideas": [
            idea("La adherencia subió al 78%.", "Adherence rose to 78% in the reminder group", "restated"),
            idea("La HbA1c bajó.", "HbA1c fell by 0.8% at six months", "added"),
        ]
    }
    got = ideas.check("results", RESULTS, REFS, json.dumps(raw))
    assert isinstance(got, list)
    assert [(i.statement, i.status) for i in got] == [("La HbA1c bajó.", "added")]
    assert '"restated"' in ideas.SYSTEM
