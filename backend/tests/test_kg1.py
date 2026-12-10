"""KG1 paper knowledge graph and criba questions (ADR-0012 A; plan docs/impl-plans/op/KG1-paper-graph.md).

The paper text here is written for the tests (no third-party full text). OpenAlex answers are built here in the shape
of the live API; no test touches the network.
"""

import json
import re
import sqlite3
import time
import urllib.parse
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from hypothesis import given
from hypothesis import settings as hsettings
from hypothesis import strategies as st

import biovidgen
from biovidgen.app import create_app
from biovidgen.config import Settings
from biovidgen.db import MIGRATIONS, connect, migrate
from biovidgen.graph import extract as ex
from biovidgen.graph import landscape as ls
from biovidgen.graph.build import GraphBuilder
from biovidgen.graph.contracts import CribaAnswer
from biovidgen.graph.criba import QUESTIONS, answer
from biovidgen.log import new_run_id, recent
from biovidgen.scholarly import http as oh
from biovidgen.summary.contracts import ArticleText

from .conftest import BASE, EXT_ORIGIN

DOI = "10.1234/kg.a1"
OTHER = "10.1234/kg.b2"

SECTIONS = {
    "abstract": (
        "Background: Little is known about metformin adherence in Mexican adults. "
        "Methods: We conducted a randomised controlled trial in 342 patients with type 2 diabetes mellitus (T2DM). "
        "Results: HbA1c fell by 0.8% (95% CI 0.5-1.1). "
        "Conclusions: Our findings suggest that text reminders improve adherence."
    ),
    "introduction": (
        "Type 2 diabetes mellitus (T2DM) affects 14 million people in Mexico. "
        "However, few studies have tested reminders in primary care.\n"
        "The aim of this study was to test whether SMS reminders improve adherence."
    ),
    "methods": (
        "Participants were randomly assigned (n = 342) to reminders or usual care. "
        "Body mass index (BMI) was recorded at baseline. "
        "We used logistic regression and the chi-square test. "
        "Analyses followed the intention-to-treat principle, e.g. all randomised patients were analysed."
    ),
    "results": "Of 400 screened adults, 342 were randomised in 2021. Adherence rose to 78% in the reminder group.",
    "discussion": (
        "To our knowledge, this is the first trial of SMS reminders in Mexican primary care. "
        "This study has limitations. Adherence was self-reported, so recall bias may remain."
    ),
    "conclusions": "Reminders improved adherence. Competing interests: the authors declare no conflict of interest.",
}


def article(doi: str = DOI, sections: dict[str, str] | None = None) -> ArticleText:
    secs = sections if sections is not None else SECTIONS
    return ArticleText.model_validate(
        {
            "doi_norm": doi,
            "contentHash": "h",
            "source": "oa_xml",
            "sections": {k: {"text": v, "headingSeen": None, "mergedWith": None} for k, v in secs.items()},
            "missing": [],
            "language": "en",
            "usable": True,
            "truncated": False,
            "headingsVersion": "1",
            "schemaVersion": 1,
        }
    )


def ok(body: dict) -> oh.Answer:
    return oh.Answer(status=200, content_type="application/json", body=json.dumps(body).encode(), retry_after=None)


def topic() -> dict:
    return {
        "id": "https://openalex.org/T10017",
        "display_name": "Diabetes Management and Adherence",
        "score": 0.99,
        "subfield": {
            "id": "https://openalex.org/subfields/2712",
            "display_name": "Endocrinology, Diabetes and Metabolism",
        },
        "field": {"id": "https://openalex.org/fields/27", "display_name": "Medicine"},
        "domain": {"id": "https://openalex.org/domains/4", "display_name": "Health Sciences"},
    }


class OpenAlex:
    """Fake OpenAlex: a record per DOI, titles for any W id, and citing works. Records every URL asked for."""

    def __init__(self, refs: dict[str, list[str]] | None = None, down: bool = False) -> None:
        self.urls: list[str] = []
        self.refs = refs or {DOI: ["W1", "W2"], OTHER: ["W2", "W3"]}
        self.down = down

    def __call__(self, url: str) -> tuple[oh.Answer | oh.Failure, int]:
        self.urls.append(url)
        if self.down:
            return "NETWORK", 3
        u = urllib.parse.urlparse(url)
        q = urllib.parse.parse_qs(u.query)
        if u.path.startswith("/works/doi:"):
            doi = urllib.parse.unquote(u.path[len("/works/doi:") :])
            wid = "W100" if doi == DOI else "W200"
            return ok(
                {
                    "id": f"https://openalex.org/{wid}",
                    "doi": f"https://doi.org/{doi}",
                    "topics": [topic()],
                    "referenced_works": [f"https://openalex.org/{w}" for w in self.refs.get(doi, [])],
                    "related_works": ["https://openalex.org/W9"],
                    "cited_by_count": 1,
                }
            ), 1
        f = q["filter"][0]
        if f.startswith("openalex:"):
            ids = f[len("openalex:") :].split("|")
            return ok({"results": [self.work(i) for i in ids]}), 1
        if f.startswith("cites:"):
            return ok({"results": [self.work("W50")]}), 1
        return oh.Answer(status=400, content_type="application/json", body=b"{}", retry_after=None), 1

    @staticmethod
    def work(wid: str) -> dict:
        n = int(wid[1:])
        return {
            "id": f"https://openalex.org/{wid}",
            "doi": f"https://doi.org/10.5555/w{n}",
            "display_name": f"Work {n}",
            "publication_year": 2000 + n % 25,
        }


@pytest.fixture
def db(tmp_path: Path) -> Path:
    path = tmp_path / "kg.sqlite3"
    migrate(path)
    return path


@pytest.fixture
def built(db: Path) -> Path:
    GraphBuilder(db, fetch=OpenAlex()).build(article(), new_run_id())
    return db


def ask(db: Path, q: str, arg: str | None = None, doi: str = DOI) -> CribaAnswer:
    a = answer(db, doi, q, arg)
    assert isinstance(a, CribaAnswer), a
    return a


def u16_slice(text: str, start: int, end: int) -> str:
    return text.encode("utf-16-le", "surrogatepass")[2 * start : 2 * end].decode("utf-16-le", "surrogatepass")


def check_quotes(a: CribaAnswer, sections: dict[str, str]) -> None:
    for item in a.items:
        if item.quote is not None:
            assert u16_slice(sections[item.quote.section], item.quote.start, item.quote.end) == item.quote.text


# --- extraction -----------------------------------------------------------------------------------------------------


def test_kg1_unit_01_sentences() -> None:
    """KG1-UNIT-01 sentences split on .!? plus a capital and on newlines, never after et al., e.g., Fig. or vs."""
    text = "First one. Smith et al. showed it. See Fig. 2 for more, e.g. this. A vs. B differ!\nNew line here? Yes."
    got = [text[a:b] for a, b in ex.sentences(text)]
    assert got == [
        "First one.",
        "Smith et al. showed it.",
        "See Fig. 2 for more, e.g. this.",
        "A vs. B differ!",
        "New line here?",
        "Yes.",
    ]


def test_kg1_unit_02_design_dashes_and_headings() -> None:
    """KG1-UNIT-02 any dash matches ("case-control"); a heading alone is never a statement."""
    got = ex.extract(
        article(
            sections={
                "abstract": "We ran a matched case\u2013control study of 90 adults.",
                "conclusions": "Conflicts of Interest\nThe authors declare no conflicts of interest.",
            }
        )
    )
    assert [f.key for f in got.facts if f.kind == "design"] == ["case_control"]
    assert [f.label for f in got.facts if f.kind == "coi"] == ["The authors declare no conflicts of interest."]


def test_kg1_unit_02_design_specific_first(built: Path) -> None:
    """KG1-UNIT-02 a meta-analysis of cohorts is a meta-analysis only; an RCT is found; no design means notFound."""
    a = ask(built, "DESIGN")
    assert [i.key for i in a.items] == ["rct"]
    assert "randomised controlled trial" in a.items[0].quote.text  # type: ignore[union-attr]
    facts = ex.extract(article(sections={"abstract": "We did a meta-analysis of prospective cohort studies."}))
    assert [f.key for f in facts.facts if f.kind == "design"] == ["meta_analysis"]
    facts = ex.extract(article(sections={"abstract": "We describe adherence."}))
    assert [f for f in facts.facts if f.kind == "design"] == []


def test_kg1_unit_03_spanish_cues() -> None:
    """KG1-UNIT-03 Spanish cue phrases for design, conflict of interest and aim."""
    got = ex.extract(
        article(
            sections={
                "abstract": "Realizamos un ensayo clínico aleatorizado en 120 pacientes con hipertensión.",
                "introduction": "El objetivo de este estudio fue medir la adherencia. Pocos estudios lo han medido.",
                "methods": "Se trata de un estudio transversal anidado.",
                "conclusions": "Los autores declaran no tener conflicto de intereses.",
            }
        )
    )
    kinds = {(f.kind, f.key or f.label) for f in got.facts}
    assert ("design", "rct") in kinds
    assert ("sample_size", "120") in kinds
    assert any(k == "aim" for k, _ in kinds)
    assert any(k == "gap" for k, _ in kinds)
    assert any(k == "coi" for k, _ in kinds)


def test_kg1_unit_04_sample_size(built: Path) -> None:
    """KG1-UNIT-04 n candidates from 'n = …' and number + noun; years and percentages are not candidates; at most 5."""
    a = ask(built, "SAMPLE")
    values = [i.key for i in a.items]
    assert "342" in values
    assert not {"2021", "78", "0.8", "14"} & set(values)
    many = " ".join(f"Group {i} had {100 + i} participants." for i in range(9))
    got = ex.extract(article(sections={"methods": "In total n = 1,204 were followed. " + many}))
    sizes = [f.label for f in got.facts if f.kind == "sample_size"]
    assert len(sizes) == 5 and sizes[0] == "1,204"  # text order: a total stated first comes first
    abstract_first = ex.extract(
        article(sections={"methods": "Subgroup (n = 86).", "abstract": "We studied 143 adults."})
    )
    assert [f.key for f in abstract_first.facts if f.kind == "sample_size"] == ["143", "86"]


def test_kg1_unit_05_methods(built: Path) -> None:
    """KG1-UNIT-05 named statistical methods become method nodes with their sentence."""
    a = ask(built, "STATISTICS")
    keys = {i.key for i in a.items}
    assert {"logistic_regression", "chi_square", "intention_to_treat", "confidence_interval"} <= keys
    text = "Survival was compared with Kaplan\u2013Meier curves, the log-rank test and Cox regression; a t-test, Mann-Whitney and ANOVA too."
    got = {f.key for f in ex.extract(article(sections={"methods": text})).facts if f.kind == "statistic"}
    assert {"kaplan_meier", "log_rank", "cox", "t_test", "mann_whitney", "anova"} <= got


def test_kg1_unit_06_author_statements(built: Path) -> None:
    """KG1-UNIT-06 gap, aim, contribution and limitation sentences come from the right sections, in section order."""
    gap = ask(built, "GAP")
    assert [i.quote.section for i in gap.items] == ["introduction", "abstract"]  # type: ignore[union-attr]
    assert gap.items[0].text == "However, few studies have tested reminders in primary care."
    assert ask(built, "AIM").items[0].text.startswith("The aim of this study")
    contribution = ask(built, "CONTRIBUTION")
    assert contribution.items[0].text.startswith("To our knowledge")
    assert {i.quote.section for i in contribution.items} <= {"discussion", "conclusions", "abstract"}  # type: ignore[union-attr]
    lim = [i.text for i in ask(built, "LIMITATIONS").items]
    assert lim == ["This study has limitations.", "Adherence was self-reported, so recall bias may remain."]
    for q in ("GAP", "AIM", "CONTRIBUTION", "LIMITATIONS"):
        assert all(i.provenance == "paper" for i in ask(built, q).items)


def test_kg1_unit_07_conflict_of_interest(built: Path, db: Path) -> None:
    """KG1-UNIT-07 a statement in any section is found; none found is notFound, never 'none declared'."""
    a = ask(built, "COI")
    assert a.items[0].text == "Competing interests: the authors declare no conflict of interest."
    secs = {k: v for k, v in SECTIONS.items() if k != "conclusions"}
    GraphBuilder(db, fetch=OpenAlex()).build(article(OTHER, secs), new_run_id())
    none = ask(db, "COI", doi=OTHER)
    assert none.notFound and none.items == []


def test_kg1_unit_08_abbreviations() -> None:
    """KG1-UNIT-08 'long form (SF)' defines; a short form never expanded is assumed; roman numerals ignored."""
    got = ex.extract(article())
    assert got.defined["T2DM"][0] == "type 2 diabetes mellitus"
    assert got.defined["BMI"][0] == "Body mass index"
    assert {"HbA1c", "SMS"} <= set(got.assumed_abbreviations)
    assert not {"T2DM", "BMI", "CI"} & set(got.assumed_abbreviations)
    roman = ex.extract(article(sections={"methods": "Phase III and phase II trials in stage IV disease."}))
    assert not {"III", "II", "IV"} & set(roman.assumed_abbreviations)


# --- landscape ------------------------------------------------------------------------------------------------------


def test_kg1_unit_09_landscape(built: Path) -> None:
    """KG1-UNIT-09 the OpenAlex record gives the topic path and cited, related and citing works with DOI and year."""
    field = ask(built, "FIELD")
    assert [i.text for i in field.items] == [
        "Health Sciences",
        "Medicine",
        "Endocrinology, Diabetes and Metabolism",
        "Diabetes Management and Adherence",
    ]
    assert all(i.provenance == "landscape" for i in field.items)
    refs = ask(built, "BUILDS_ON")
    assert [(i.text, i.source.doi, i.source.year) for i in refs.items] == [  # type: ignore[union-attr]
        ("Work 1", "10.5555/w1", 2001),
        ("Work 2", "10.5555/w2", 2002),
    ]
    assert [i.source.openalexId for i in ask(built, "RELATED").items] == ["W9"]  # type: ignore[union-attr]
    assert [i.text for i in ask(built, "CITED_BY").items] == ["Work 50"]


def test_kg1_unit_10_landscape_down(db: Path) -> None:
    """KG1-UNIT-10 OpenAlex down: paper facts are stored, landscape questions say the landscape is unavailable."""
    s = GraphBuilder(db, fetch=OpenAlex(down=True)).build(article(), new_run_id())
    assert s.landscape == "unavailable" and s.facts > 0
    assert ask(db, "DESIGN").items
    a = ask(db, "BUILDS_ON")
    assert a.notFound and a.landscape == "unavailable"


def test_kg1_unit_11_rebuild_is_idempotent(db: Path) -> None:
    """KG1-UNIT-11 building twice leaves the same edges; shared nodes stay."""
    b = GraphBuilder(db, fetch=OpenAlex())
    b.build(article(), new_run_id())
    with connect(db) as c:
        first = sorted(c.execute("SELECT paper, src, rel, dst, body FROM kg_edges").fetchall())
    b.build(article(), new_run_id())
    with connect(db) as c:
        assert sorted(c.execute("SELECT paper, src, rel, dst, body FROM kg_edges").fetchall()) == first
        assert c.execute("SELECT count(*) FROM kg_nodes WHERE id = 'method:logistic_regression'").fetchone() == (1,)


def test_kg1_unit_12_call_budget(db: Path) -> None:
    """KG1-UNIT-12 one free record call plus at most 3 list calls, even with 150 references."""
    fake = OpenAlex(refs={DOI: [f"W{i}" for i in range(1, 151)]})
    GraphBuilder(db, fetch=fake).build(article(), new_run_id())
    assert len([u for u in fake.urls if "/works/doi:" in u]) == 1
    assert len([u for u in fake.urls if "/works?" in u]) <= 3
    assert len(ask(db, "BUILDS_ON").items) == 150


# --- criba ----------------------------------------------------------------------------------------------------------


def test_kg1_unit_13_every_question(built: Path) -> None:
    """KG1-UNIT-13 each question answers with provenance; unknown question and unbuilt paper are refused."""
    for q in QUESTIONS:
        a = ask(built, q, "BMI" if q in ("ABBREVIATION", "MENTIONS") else None)
        assert a.question == q and a.doi == DOI
        assert a.notFound == (a.items == [] or (q == "ABBREVIATION" and a.notFound))
        check_quotes(a, SECTIONS)
    assert answer(built, DOI, "VERDICT", None) == "BAD_QUESTION"
    assert answer(built, DOI, "ABBREVIATION", None) == "BAD_QUESTION"  # needs its argument
    assert answer(built, "10.1/none", "DESIGN", None) == "NOT_BUILT"


def test_kg1_unit_14_mentions_exact(built: Path) -> None:
    """KG1-UNIT-14 MENTIONS matches after the OP5V normaliser (case, dashes) and never a near match (rule 5)."""
    assert ask(built, "MENTIONS", "hba1c").items[0].quote.section == "abstract"  # type: ignore[union-attr]
    assert len(ask(built, "MENTIONS", "chi\u2013square").items) == 1  # en dash folds to hyphen
    assert len(ask(built, "MENTIONS", "adherence").items) >= 4
    assert ask(built, "MENTIONS", "metformine").notFound
    assert ask(built, "MENTIONS", "adherenc").notFound  # inside a word is not a mention


def test_kg1_unit_15_connections(db: Path) -> None:
    """KG1-UNIT-15 two stored papers sharing a cited work and a method are connected; a paper never links to itself."""
    b = GraphBuilder(db, fetch=OpenAlex())
    b.build(article(), new_run_id())
    assert ask(db, "CONNECTIONS").notFound
    cohort = {"abstract": "A prospective cohort study of 900 adults.", "methods": "We used logistic regression."}
    b.build(article(OTHER, cohort), new_run_id())
    a = ask(db, "CONNECTIONS")
    assert {i.key for i in a.items} == {OTHER}
    shared = a.items[0].text
    assert "Work 2" in shared and "logistic regression" in shared
    assert {i.key for i in ask(db, "CONNECTIONS", doi=OTHER).items} == {DOI}


def test_kg1_unit_16_abbreviation(built: Path) -> None:
    """KG1-UNIT-16 a defined abbreviation answers with its expansion and sentence; an undefined one is background."""
    bmi = ask(built, "ABBREVIATION", "BMI")
    assert not bmi.notFound and bmi.items[0].text == "Body mass index" and bmi.items[0].provenance == "paper"
    hba = ask(built, "ABBREVIATION", "HbA1c")
    assert hba.notFound and hba.items[0].provenance == "background"
    assert "HbA1c" in hba.items[0].quote.text  # type: ignore[union-attr]
    assert ask(built, "ABBREVIATION", "XYZ").items == []


def test_kg1_assumed_knowledge(built: Path) -> None:
    """KG1 ASSUMED lists what the paper uses without teaching it, labelled background, plus where it sits (landscape)."""
    a = ask(built, "ASSUMED")
    background = {i.key for i in a.items if i.provenance == "background"}
    assert {"design:rct", "method:logistic_regression", "abbr:HbA1c", "abbr:SMS"} <= background
    assert "abbr:BMI" not in background
    assert any(i.provenance == "landscape" for i in a.items)
    assert all(i.quote is not None for i in a.items if i.provenance == "background")


# --- properties -----------------------------------------------------------------------------------------------------

WORDS = st.sampled_from(
    [
        "We",
        "used",
        "logistic",
        "regression",
        "in",
        "342",
        "patients",
        "\U0001d6fc",
        "é",
        "(BMI)",
        "body",
        "mass",
        "index",
        "To",
        "our",
        "knowledge",
        "limitations",
        "n",
        "=",
        "12",
        "😀",
    ]
)
SENTENCE = st.lists(WORDS, min_size=2, max_size=12).map(lambda w: " ".join(w).capitalize() + ".")
TEXT = st.lists(SENTENCE, min_size=1, max_size=8).map(" ".join)


@hsettings(max_examples=60, deadline=None)
@given(st.fixed_dictionaries({"methods": TEXT, "discussion": TEXT, "abstract": TEXT}))
def test_kg1_prop_01_offsets(sections: dict[str, str]) -> None:
    """KG1-PROP-01 every quote's UTF-16 offsets slice its section to the quote text, astral characters included."""
    got = ex.extract(article(sections=sections))
    quotes = (
        [f.quote for f in got.facts] + [q for _, q in got.defined.values()] + list(got.assumed_abbreviations.values())
    )
    for q in quotes:
        assert u16_slice(sections[q.section], q.start, q.end) == q.text


VERDICTS = re.compile(
    r"\b(bueno|buena|malo|mala|confiable|de baja calidad|de alta calidad|good|bad|reliable|unreliable|low quality|"
    r"high quality|no retractado|not retracted)\b",
    re.IGNORECASE,
)


def test_kg1_prop_02_no_verdicts(built: Path) -> None:
    """KG1-PROP-02 outside quoted paper sentences no answer carries a verdict or 'not retracted' (rules 6 and 10)."""
    for q, text in QUESTIONS.items():
        assert not VERDICTS.search(text)
        a = ask(built, q, "BMI" if q in ("ABBREVIATION", "MENTIONS") else None)
        for i in a.items:
            if i.provenance != "paper":
                assert not VERDICTS.search(i.text), (q, i.text)


# --- security, API, storage -----------------------------------------------------------------------------------------


def test_kg1_sec_01_ids_only(db: Path) -> None:
    """KG1-SEC-01 landscape URLs go to api.openalex.org and carry only the DOI or W ids, never paper text (rule 1)."""
    fake = OpenAlex()
    GraphBuilder(db, fetch=fake).build(article(), new_run_id())
    words = set(re.findall(r"[a-z]{4,}", " ".join(SECTIONS.values()).lower())) - {"https", "works", "openalex"}
    for url in fake.urls:
        u = urllib.parse.urlparse(url)
        assert f"{u.scheme}://{u.netloc}" == ls.OPENALEX
        q = urllib.parse.parse_qs(u.query)
        assert set(q) <= {"select", "filter", "per-page", "sort"}
        assert q.get("filter", ["openalex:W1"])[0].split(":")[0] in {"openalex", "cites"}
        values = urllib.parse.unquote(u.path + " " + " ".join(q.get("filter", [])))
        assert not words & set(re.findall(r"[a-z]{4,}", values.lower())), url


def test_kg1_sec_02_only_build_writes() -> None:
    """KG1-SEC-02 sole writer: only graph/build.py writes kg_nodes and kg_edges (rule 4)."""
    root = Path(biovidgen.__file__).parent
    writes = re.compile(r"(INSERT|DELETE|UPDATE|REPLACE)[^\"']*\bkg_(nodes|edges)\b", re.IGNORECASE | re.DOTALL)
    touching = {p.relative_to(root).as_posix() for p in root.rglob("*.py") if writes.search(p.read_text("utf-8"))}
    assert touching == {"graph/build.py"}


def test_kg1_sec_03_api_01_routes(settings: Settings, token: str) -> None:
    """KG1-SEC-03 KG1-API-01 both routes need the token; build, ask, bad DOI, bad question and unbuilt paper."""
    client = TestClient(create_app(settings, fetch=OpenAlex()), base_url=BASE)
    body = article().model_dump()
    assert client.post("/api/v1/graph", json=body, headers={"Origin": EXT_ORIGIN}).status_code == 401
    assert client.get(f"/api/v1/criba?doi={DOI}&q=DESIGN", headers={"Origin": EXT_ORIGIN}).status_code == 401
    h = {"Origin": EXT_ORIGIN, "X-BVG-Token": token}
    assert client.get(f"/api/v1/criba?doi={DOI}&q=DESIGN", headers=h).json() == {"error": "NOT_BUILT"}
    r = client.post("/api/v1/graph", json=body, headers=h)
    assert r.status_code == 200 and r.json()["doi"] == DOI and r.json()["landscape"] == "ok"
    r = client.get(f"/api/v1/criba?doi={DOI}&q=DESIGN", headers=h)
    assert r.status_code == 200 and r.json()["items"][0]["key"] == "rct"
    r = client.get(f"/api/v1/criba?doi={DOI}&q=ABBREVIATION&arg=BMI", headers=h)
    assert r.json()["items"][0]["text"] == "Body mass index"
    assert client.get(f"/api/v1/criba?doi={DOI}&q=NOPE", headers=h).status_code == 400
    assert client.get("/api/v1/criba?doi=nope&q=DESIGN", headers=h).json() == {"error": "BAD_DOI"}
    bad = dict(body, doi_norm="not a doi")
    assert client.post("/api/v1/graph", json=bad, headers=h).status_code == 400
    assert client.post("/api/v1/graph", json={"x": 1}, headers=h).status_code == 422


def test_kg1_mig_01_from_v4(tmp_path: Path) -> None:
    """KG1-MIG-01 a version 4 database migrates to the graph tables and keeps its rows."""
    path = tmp_path / "old.sqlite3"
    conn = sqlite3.connect(path)
    for i, m in enumerate(MIGRATIONS[:4]):
        conn.executescript(f"BEGIN; {m} PRAGMA user_version = {i + 1}; COMMIT;")
    conn.execute("INSERT INTO articles VALUES ('10.1/a', '2026-01-01T00:00:00.000Z', '{}')")
    conn.commit()
    conn.close()
    migrate(path)
    with connect(path) as c:
        assert c.execute("PRAGMA user_version").fetchone()[0] == len(MIGRATIONS) >= 5
        assert c.execute("SELECT count(*) FROM articles").fetchone() == (1,)
        assert c.execute("SELECT count(*) FROM kg_edges").fetchone() == (0,)


def test_kg1_obs_01_log(db: Path) -> None:
    """KG1-OBS-01 one KG1.build row per build, with the run id and counts only."""
    run = new_run_id()
    GraphBuilder(db, fetch=OpenAlex()).build(article(), run)
    rows = [r for r in recent(db, 10) if r.op == "KG1.build"]
    assert len(rows) == 1 and rows[0].run_id == run and rows[0].outcome == "ok"
    assert rows[0].sizes is not None and rows[0].sizes["facts"] > 0 and rows[0].sizes["landscape_ok"] == 1


def long_paper(i: int) -> ArticleText:
    para = " ".join(f"Sentence {k} of paper {i} used logistic regression in 342 patients." for k in range(40))
    secs = {name: "\n".join([para] * 6) for name in ("abstract", "introduction", "methods", "results", "discussion")}
    return article(f"10.1234/long.{i}", secs)


def test_kg1_perf_01_build(db: Path) -> None:
    """KG1-PERF-01 build p95 ≤ 200 ms on a ~60 KB paper with the landscape stubbed out."""
    paper = long_paper(0)
    assert sum(len(s.text) for s in paper.sections.values()) >= 60_000
    b = GraphBuilder(db, fetch=OpenAlex(down=True))
    times = []
    for _ in range(12):
        t = time.perf_counter()
        b.build(paper, new_run_id())
        times.append(time.perf_counter() - t)
    times.sort()
    assert times[int(len(times) * 0.95) - 1] <= 0.2, times


def test_kg1_perf_02_criba(db: Path) -> None:
    """KG1-PERF-02 criba p95 ≤ 50 ms with 200 papers stored."""
    b = GraphBuilder(db, fetch=OpenAlex(down=True))
    for i in range(200):
        b.build(article(f"10.1234/p.{i}"), new_run_id())
    times = []
    for q in ("DESIGN", "ASSUMED", "CONNECTIONS", "MENTIONS"):
        for i in range(0, 200, 20):
            t = time.perf_counter()
            answer(db, f"10.1234/p.{i}", q, "adherence" if q == "MENTIONS" else None)
            times.append(time.perf_counter() - t)
    times.sort()
    assert times[int(len(times) * 0.95) - 1] <= 0.05, times[-5:]
