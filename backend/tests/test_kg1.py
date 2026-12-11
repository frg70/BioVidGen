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
from biovidgen.graph.criba import CONNECTIONS_SQL, QUESTIONS, answer, connections_args
from biovidgen.log import new_run_id, recent
from biovidgen.scholarly import http as oh
from biovidgen.summary.contracts import ArticleText

from .conftest import BASE, EXT_ORIGIN

SNAPSHOT = Path(__file__).parents[2] / "extension" / "fixtures" / "backend" / "criba-answers.json"
DOI = "10.1234/kg.a1"
OTHER = "10.1234/kg.b2"
FRESH = "10.1234/kg.c3"
MISSING = "10.1234/kg.d4"
ABSTRACT_WORDS = ["We", "conducted", "a", "randomised", "controlled", "trial", "in", "120", "patients."]
ABSTRACT_INDEX = {w: [i for i, x in enumerate(ABSTRACT_WORDS) if x == w] for w in ABSTRACT_WORDS}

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
            "schemaVersion": 2,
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
            if doi == MISSING:
                return oh.Answer(status=404, content_type="application/json", body=b"{}", retry_after=None), 1
            wid = "W100" if doi == DOI else "W200"
            return ok(
                {
                    "abstract_inverted_index": ABSTRACT_INDEX,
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
    """KG1-UNIT-07 a statement in any section, declarations included, is found; none found is notFound."""
    a = ask(built, "COI")
    assert a.items[0].text == "Competing interests: the authors declare no conflict of interest."
    secs = {k: v for k, v in SECTIONS.items() if k != "conclusions"}
    GraphBuilder(db, fetch=OpenAlex()).build(article(OTHER, secs), new_run_id())
    none = ask(db, "COI", doi=OTHER)
    assert none.notFound and none.items == []
    back = {
        "conclusions": "Reminders worked.",
        "declarations": "Funding: none. The authors declare no competing interests here.",
    }
    got = [f for f in ex.extract(article(FRESH, back)).facts if f.kind == "coi"]
    assert [f.quote.section for f in got] == ["declarations"]  # D39: back matter has its own section


def test_kg1_unit_08_abbreviations() -> None:
    """KG1-UNIT-08 'long form (SF)' defines; a short form never expanded is assumed; roman numerals ignored."""
    got = ex.extract(article())
    assert got.defined["T2DM"][0] == "type 2 diabetes mellitus"
    assert got.defined["BMI"][0] == "Body mass index"
    assert {"HbA1c", "SMS"} <= set(got.assumed_abbreviations)
    assert not {"T2DM", "BMI", "CI"} & set(got.assumed_abbreviations)
    roman = ex.extract(article(sections={"methods": "Phase III and phase II trials in stage IV disease."}))
    assert not {"III", "II", "IV"} & set(roman.assumed_abbreviations)
    many = " ".join(f"Z{c}Q and Y{c}K were measured." for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ")
    assert len(ex.extract(article(sections={"methods": many})).assumed_abbreviations) == 30
    edge = ex.extract(
        article(sections={"methods": "ABCDEF ABCDEFG ABCDEFGHIJK1 ABCDEFGHIJKL1 and body mass index (BMI) BMIs."})
    )
    assert set(edge.assumed_abbreviations) == {"ABCDEF", "ABCDEFGHIJK1"}


# Literal on purpose: a test that read ex.NO_SPLIT_AFTER would pass whatever the set held.
NO_SPLIT = [
    "al",
    "e.g",
    "i.e",
    "eg",
    "ie",
    "fig",
    "figs",
    "vs",
    "approx",
    "no",
    "p",
    "dr",
    "mr",
    "mrs",
    "ref",
    "refs",
    "eq",
    "ca",
    "cf",
    "et",
    "st",
    "vol",
    "pp",
]


def test_kg1_unit_01_no_split_words() -> None:
    """KG1-UNIT-01 a period after each listed abbreviation never ends a sentence; after a plain word it does."""
    for w in NO_SPLIT:
        text = f"Shown in {w}. Twelve more here."
        assert [text[a:b] for a, b in ex.sentences(text)] == [text], w
    assert len(ex.sentences("Shown in vitro. Twelve more here.")) == 2
    text = "Fig. 2 shows it. Next one here."
    assert [text[a:b] for a, b in ex.sentences(text)] == ["Fig. 2 shows it.", "Next one here."]


def test_kg1_unit_02_design_fallback_sections() -> None:
    """KG1-UNIT-02 a design named only outside abstract and methods is still found, from any section."""
    for name in ("methods", "introduction", "results", "discussion", "conclusions"):
        assert kinds({name: "We ran a cohort study here."}, "design"), name


def test_kg1_unit_04_years_and_zero() -> None:
    """KG1-UNIT-04 1900-2100 before a noun is a year (bounds inclusive); after n = it is a count; 0 is never a size."""
    text = (
        "We enrolled 1899 adults, 1900 adults, 2100 adults and 2101 adults; n = 2000. Then 0 patients and 50 patients."
    )
    assert [f for f in kinds({"methods": text}, "sample_size")] == ["1899", "2101", "2000", "50"]


def kinds(sections: dict[str, str], kind: str) -> list[str]:
    return [f.label for f in ex.extract(article(sections=sections)).facts if f.kind == kind]


def test_kg1_unit_06_sections_and_caps() -> None:
    """KG1-UNIT-06 each kind reads its own sections; each kind keeps at most its cap; statement size bounds are inclusive."""
    aim = "The aim of this study was to measure adherence."
    contribution = "To our knowledge, no trial has measured adherence."
    assert kinds({"abstract": aim}, "aim") == [aim]
    assert kinds({"methods": aim}, "aim") == [aim]
    assert kinds({"conclusions": contribution}, "contribution") == [contribution]
    assert kinds({"abstract": contribution}, "contribution") == [contribution]
    assert kinds({"conclusions": "Its main limitation was the small sample."}, "limitation")
    assert kinds({"results": "Of 250 participants, most finished."}, "sample_size") == ["250"]
    six = {
        "gap": "Little is known about outcome {}.",
        "aim": "The aim of this study was outcome {}.",
        "contribution": "To our knowledge outcome {} is new.",
        "limitation": "Limitation {} is worth noting here.",
    }
    for kind, sentence in six.items():
        section = {"gap": "introduction", "aim": "introduction"}.get(kind, "discussion")
        text = " ".join(sentence.format(i) for i in range(6))
        assert len(kinds({section: text}, kind)) == 5, kind
    coi = " ".join(f"Author {i} declares a competing interest here." for i in range(4))
    assert len(kinds({"conclusions": coi}, "coi")) == 3
    designs = (
        "We ran a cohort study. We ran a case-control study. We ran a cross-sectional study. We ran a case report."
    )
    assert len(kinds({"abstract": designs}, "design")) == 3
    assert kinds({"discussion": "One limitation is n."}, "limitation") == ["One limitation is n."]  # 20 chars
    assert kinds({"discussion": "Limitations were considerable everywhere."}, "limitation")  # 4 words
    assert kinds({"discussion": "Limitations remained considerable."}, "limitation") == []  # 3 words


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


def test_kg1_unit_14_mentions_exact(built: Path, tmp_path: Path) -> None:
    """KG1-UNIT-14 MENTIONS matches after the OP5V normaliser (case, dashes) and never a near match (rule 5)."""
    assert ask(built, "MENTIONS", "hba1c").items[0].quote.section == "abstract"  # type: ignore[union-attr]
    assert len(ask(built, "MENTIONS", "chi\u2013square").items) == 1  # en dash folds to hyphen
    assert len(ask(built, "MENTIONS", "adherence").items) >= 4
    assert ask(built, "MENTIONS", "metformine").notFound
    assert ask(built, "MENTIONS", "adherenc").notFound  # inside a word is not a mention
    assert len(ask(built, "MENTIONS", "Adherence").items) == 6  # one item per sentence
    text = "Adherence was low. " + " ".join(f"Group {i} reported adherence twice, adherence again." for i in range(25))
    got = answer_from(tmp_path, {"abstract": "No mention here at all.", "results": text}, "MENTIONS", "adherence")
    assert len(got.items) == 20  # twice in one sentence counts once and got.items[0].text == "Adherence was low."
    assert got.items[0].quote.section == "results"  # type: ignore[union-attr]


def answer_from(tmp: Path, sections: dict[str, str], q: str, arg: str | None = None) -> CribaAnswer:
    path = tmp / "one.sqlite3"
    migrate(path)
    GraphBuilder(path, fetch=OpenAlex(down=True)).build(article(sections=sections), new_run_id())
    return ask(path, q, arg)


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
    assert {i.text for i in a.items if i.key == "abbr:HbA1c"} == {"HbA1c"}


# --- wire contract, limits and stored shape -------------------------------------------------------------------------


def test_kg1_sec_01_exact_urls() -> None:
    """KG1-SEC-01 the three OpenAlex URLs, exactly: identifiers, fixed fields and page sizes, nothing else."""
    works = "&select=id,doi,display_name,publication_year&per-page="
    assert ls.record_url("10.1/a b") == (
        "https://api.openalex.org/works/doi:10.1/a%20b?select=id,doi,topics,referenced_works,related_works,cited_by_count"
    )
    assert ls.works_url(["W1", "W2"]) == f"https://api.openalex.org/works?filter=openalex:W1|W2{works}100"
    assert ls.citing_url("W7") == (f"https://api.openalex.org/works?filter=cites:W7&sort=cited_by_count:desc{works}10")
    assert ls.works_url(["W1"] * 100)
    for bad in ([], ["W1"] * 101, ["X1"], ["W1", "10.1/x"]):
        with pytest.raises(AssertionError):
            ls.works_url(bad)


def test_kg1_unit_09_parsers_skip_malformed() -> None:
    """KG1-UNIT-09 malformed topics and works are skipped, never fatal; at most 3 topics; a work without a title is
    named by its id."""

    def t(score: object, sub: dict | None = None) -> dict:
        return {**topic(), "score": score, **({"subfield": sub} if sub is not None else {})}

    topics = ["x", t(0.9), t(None), t(0.85, {"id": "https://openalex.org/subfields/1"}), t(0.8), t(0.7), t(0.6)]
    body = {"id": "https://openalex.org/W100", "doi": "https://doi.org/10.1/A", "topics": topics}
    record = ls.parse_record(ok(body), "10.1/a")
    assert record is not None and [x.score for x in record.topics] == [0.9, 0.8, 0.7]
    results = [
        "x",
        {"id": "https://openalex.org/W5", "publication_year": "2001"},
        {"id": "https://openalex.org/W6", "display_name": ""},
    ]
    assert ls.parse_works(ok({"results": results})) == [
        ls.Work(id="W5", title="W5", doi=None, year=None),
        ls.Work(id="W6", title="W6", doi=None, year=None),
    ]
    assert ls.parse_works(ok({})) is None


class TwoTopics(OpenAlex):
    """The best topic listed second: FIELD must follow the score, not the order."""

    def __call__(self, url: str) -> tuple[oh.Answer | oh.Failure, int]:
        got, n = super().__call__(url)
        if "/works/doi:" in url and isinstance(got, oh.Answer):
            body = json.loads(got.body)
            low = {**topic(), "id": "https://openalex.org/T1", "display_name": "Other topic", "score": 0.4}
            body["topics"] = [low, topic()]
            return ok(body), n
        return got, n


def test_kg1_unit_09_stored_shape(db: Path) -> None:
    """KG1-UNIT-09 node kinds, the paper body, fact ids, citing works' DOI and year, and FIELD from the best topic."""
    GraphBuilder(db, fetch=TwoTopics(), now=lambda: 0.0).build(article(), new_run_id())
    with connect(db) as c:
        kinds = {k for (k,) in c.execute("SELECT DISTINCT kind FROM kg_nodes")}
        paper = c.execute("SELECT kind, body FROM kg_nodes WHERE id = ?", (f"paper:{DOI}",)).fetchone()
        facts = [
            (d, json.loads(b)["kind"])
            for d, b in c.execute("SELECT dst, body FROM kg_edges WHERE rel = 'FACT' ORDER BY rowid")
        ]
    assert kinds == {  # no "section": ADR-0015's structure requires a model summary (owner, 2026-12-11)
        "paper", "design", "method", "abbreviation", "topic", "subfield", "field", "domain", "work"
    }  # fmt: skip
    body = json.loads(paper[1])
    assert (
        paper[0] == "paper" and body["builtAt"] == "1970-01-01T00:00:00.000Z" and body["lexicon"] == ex.LEXICON_VERSION
    )
    assert [d for d, _ in facts] == [f"fact:{k}:{n}" for n, (_, k) in enumerate(facts, 1)]
    cited = ask(db, "CITED_BY").items[0].source
    assert cited is not None and (cited.doi, cited.year) == ("10.5555/w50", 2000)
    assert ask(db, "FIELD").items[-1].text == "Diabetes Management and Adherence"


def test_kg1_api_02_abstract_text() -> None:
    """KG1-API-02 an OpenAlex abstract becomes an abstract-only ArticleText with the other sections missing."""
    from biovidgen.graph.build import abstract_text
    from biovidgen.scholarly.contracts import Article

    got = abstract_text(Article.model_construct(doi=DOI, abstract="We studied 40 adults."))
    assert got.source == "abstract_only" and list(got.sections) == ["abstract"] and got.usable
    assert got.missing == list(ex.ORDER[1:]) and not got.truncated and got.headingsVersion == "openalex"
    empty = abstract_text(Article.model_construct(doi=DOI, abstract=None))
    assert empty.sections == {} and not empty.usable and empty.missing == list(ex.ORDER)


def test_kg1_unit_13_argument_limits(built: Path) -> None:
    """KG1-UNIT-13 ABBREVIATION and MENTIONS need an argument of at most 100 characters."""
    assert answer(built, DOI, "MENTIONS", None) == "BAD_QUESTION"
    assert isinstance(answer(built, DOI, "MENTIONS", "x" * 100), CribaAnswer)
    assert answer(built, DOI, "MENTIONS", "x" * 101) == "BAD_QUESTION"


def test_kg1_unit_16_abbreviation_case(tmp_path: Path) -> None:
    """KG1-UNIT-16 the exact spelling wins over a case-insensitive match; the case-insensitive one is the fallback."""
    secs = {"methods": "We measured HbA1c and HBA1C in 40 patients."}
    assert answer_from(tmp_path, secs, "ABBREVIATION", "HBA1C").items[0].key == "HBA1C"
    (tmp_path / "one.sqlite3").unlink()
    assert answer_from(tmp_path, secs, "ABBREVIATION", "hba1c").items[0].key == "HbA1c"


def test_kg1_unit_15_shared_kinds_and_cap(db: Path) -> None:
    """KG1-UNIT-15 every kind of shared node is named; at most 20 connected papers, the most shared first."""
    b = GraphBuilder(db, fetch=OpenAlex())
    b.build(article(), new_run_id())
    b.build(article(OTHER), new_run_id())
    text = ask(db, "CONNECTIONS").items[0].text
    for kind in ("(cita)", "(tema)", "(diseño)", "(método)", "(sigla)"):
        assert kind in text, kind
    parts = text.split("; ")
    assert all(re.fullmatch(r".+ \((cita|tema|diseño|método|sigla)\)", x) for x in parts), parts
    assert {"BMI (sigla)", "HbA1c (sigla)"} <= set(parts)  # defined and assumed abbreviations both connect
    down = GraphBuilder(db, fetch=OpenAlex(down=True))
    for i in range(21):
        down.build(article(f"10.1234/kg.n{i}", {"methods": "We used logistic regression."}), new_run_id())
    keys = [i.key for i in ask(db, "CONNECTIONS").items]
    assert len(keys) == 20 and keys[0] == OTHER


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
    locales = Path(__file__).parents[2] / "extension" / "public" / "_locales"
    for lang in ("es", "en"):
        messages = json.loads((locales / lang / "messages.json").read_text("utf-8"))
        shown = [v["message"] for k, v in messages.items() if k.startswith("criba")]
        assert len(shown) >= len(QUESTIONS)
        assert not [t for t in shown if VERDICTS.search(t)], lang
    for q in QUESTIONS:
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
    """KG1-SEC-03 KG1-API-01 both routes need the token; ask (built from the abstract first), build, bad DOI,
    bad question, bad body."""
    client = TestClient(create_app(settings, fetch=OpenAlex()), base_url=BASE)
    body = article().model_dump()
    assert client.post("/api/v1/graph", json=body, headers={"Origin": EXT_ORIGIN}).status_code == 401
    assert client.get(f"/api/v1/criba?doi={DOI}&q=DESIGN", headers={"Origin": EXT_ORIGIN}).status_code == 401
    h = {"Origin": EXT_ORIGIN, "X-BVG-Token": token}
    assert client.get(f"/api/v1/criba?doi={DOI}&q=DESIGN", headers=h).json()["textSource"] == "abstract_only"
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


def test_kg1_api_02_built_from_the_abstract(settings: Settings, token: str) -> None:
    """KG1-API-02 asking about a paper never built builds it from the OpenAlex abstract (only the DOI goes out);
    full text sent later replaces it; a DOI OpenAlex does not know is 404."""
    fake = OpenAlex()
    client = TestClient(create_app(settings, fetch=fake), base_url=BASE)
    h = {"Origin": EXT_ORIGIN, "X-BVG-Token": token}
    r = client.get(f"/api/v1/criba?doi={FRESH}&q=DESIGN", headers=h)
    assert r.status_code == 200, r.json()
    assert r.json()["textSource"] == "abstract_only" and r.json()["items"][0]["key"] == "rct"
    assert client.get(f"/api/v1/criba?doi={FRESH}&q=SAMPLE", headers=h).json()["items"][0]["key"] == "120"
    asked = len(fake.urls)
    client.get(f"/api/v1/criba?doi={FRESH}&q=GAP", headers=h)
    assert len(fake.urls) == asked  # built once
    client.post("/api/v1/graph", json=article(FRESH).model_dump(), headers=h)
    assert client.get(f"/api/v1/criba?doi={FRESH}&q=DESIGN", headers=h).json()["textSource"] == "oa_xml"
    assert client.get(f"/api/v1/criba?doi={MISSING}&q=DESIGN", headers=h).status_code == 404


def test_kg1_con_01_snapshot_is_current(built: Path) -> None:
    """KG1-CON-01 the answers the extension tests against are what this backend sends for the same paper."""
    snapshot = json.loads(SNAPSHOT.read_text("utf-8"))
    for name, body in snapshot.items():
        assert CribaAnswer.model_validate(body)
        if name in QUESTIONS:
            arg = "HbA1c" if name == "ABBREVIATION" else None
            assert ask(built, name, arg).model_dump(mode="json") == body, name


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
    got = ex.extract(article())
    assert rows[0].sizes == {
        "facts": len(got.facts),
        "defined": len(got.defined),
        "assumed": len(got.assumed_abbreviations),
        "landscape_ok": 1,
        "edges": rows[0].sizes["edges"],
        "calls": 3,  # record, one list of works, citing works
    }
    with connect(db) as c:
        assert rows[0].sizes["edges"] == c.execute("SELECT count(*) FROM kg_edges").fetchone()[0]


def test_kg1_obs_01_store_failure(db: Path) -> None:
    """KG1-OBS-01 a store failure is logged as STORE_FAILED and the summary says not saved; time is in milliseconds."""

    def slow(url: str) -> tuple[oh.Answer | oh.Failure, int]:
        time.sleep(0.005)
        return "NETWORK", 1

    with connect(db) as c:
        c.execute("DROP TABLE kg_edges")
    s = GraphBuilder(db, fetch=slow).build(article(), new_run_id())
    assert not s.saved
    row = next(r for r in recent(db, 10) if r.op == "KG1.build")
    assert (row.outcome, row.error_code) == ("error", "STORE_FAILED")
    assert 5 <= row.duration_ms < 60_000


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


def test_kg1_perf_03_connections_plan(db: Path) -> None:
    """KG1-PERF-03 CONNECTIONS reads kg_edges through covering indexes only, so its cost does not grow with the table."""
    GraphBuilder(db, fetch=OpenAlex(down=True)).build(article(), new_run_id())
    with connect(db) as c:
        plan = [r[3] for r in c.execute("EXPLAIN QUERY PLAN " + CONNECTIONS_SQL, connections_args(DOI))]
    assert len(plan) == 2, plan
    assert all("COVERING INDEX" in step for step in plan), plan


def stored_text(db: Path) -> str:
    """Every byte KG1 keeps on disk."""
    with connect(db) as c:
        rows = c.execute("SELECT body FROM kg_nodes UNION ALL SELECT body FROM kg_edges").fetchall()
    return "\n".join(r[0] for r in rows)


UNQUOTED = "Zymurgy appears only in an ordinary sentence of the introduction."


def test_kg1_sec_05_no_section_text_stored(db: Path) -> None:
    """KG1-SEC-05 (D46) the graph keeps its sentences, never the sections: a sentence no fact quotes is not on disk,
    yet MENTIONS finds it while the text is in memory."""
    a = article()
    sections = {**{n: s.text for n, s in a.sections.items()}, "introduction": UNQUOTED}
    GraphBuilder(db, fetch=OpenAlex()).build(article(sections=sections), new_run_id())
    on_disk = stored_text(db)
    assert "Zymurgy" not in on_disk and '"sections"' not in on_disk
    assert ask(db, "MENTIONS", "zymurgy").items[0].quote.text == UNQUOTED  # type: ignore[union-attr]
    assert ask(db, "DESIGN").items  # the graph's own sentences are kept


def test_kg1_unit_17_mentions_after_restart(db: Path) -> None:
    """KG1-UNIT-17 (D46) with no text in memory (a restart), MENTIONS searches the stored sentences only."""
    from biovidgen.graph import build

    a = article()
    sections = {**{n: s.text for n, s in a.sections.items()}, "introduction": UNQUOTED}
    GraphBuilder(db, fetch=OpenAlex()).build(article(sections=sections), new_run_id())
    design = ask(db, "DESIGN").items[0].quote
    assert design is not None
    word = max(re.findall(r"[A-Za-z]{6,}", design.text), key=len)
    build.TEXTS.clear()
    assert ask(db, "MENTIONS", "zymurgy").notFound
    found = ask(db, "MENTIONS", word).items
    assert found and all(word.lower() in i.quote.text.lower() for i in found if i.quote)


def test_kg1_sec_06_forget(settings: Settings, token: str) -> None:
    """KG1-SEC-06 (D46) forgetting a paper removes its node, edges, text in memory, model drafts in memory and
    stored summaries; another paper's graph and drafts stay; the route needs the token."""
    from biovidgen.graph import build
    from biovidgen.summary import llm
    from biovidgen.summary.validate import get_latest_summary

    from .test_op4 import PAPER, blocks

    client = TestClient(create_app(settings, fetch=OpenAlex()), base_url=BASE)
    h = {"Origin": EXT_ORIGIN, "X-BVG-Token": token}
    other = "10.5555/other"
    assert client.post("/api/v1/graph", json=article().model_dump(), headers=h).status_code == 200
    assert client.post("/api/v1/graph", json=article(doi=other).model_dump(), headers=h).status_code == 200
    from .test_op4 import DOI as OP4_DOI

    assert client.post("/api/v1/summary", json=blocks(*PAPER).model_dump(), headers=h).status_code == 200
    assert get_latest_summary(settings.db_path, OP4_DOI) is not None
    llm.reset()
    llm._CACHE[(OP4_DOI, "methods", "h", "p", ("m",))] = ({}, "m")
    llm._CACHE[(other, "methods", "h", "p", ("m",))] = ({}, "m")
    assert client.post(f"/api/v1/forget?doi={DOI}", headers={"Origin": EXT_ORIGIN}).status_code == 401
    assert client.post("/api/v1/forget?doi=nope", headers=h).json() == {"error": "BAD_DOI"}
    r = client.post(f"/api/v1/forget?doi={DOI}", headers=h)
    assert r.status_code == 200 and r.json() == {"doi": DOI, "forgotten": True}
    assert client.post(f"/api/v1/forget?doi={OP4_DOI}", headers=h).status_code == 200
    with connect(settings.db_path) as c:
        assert c.execute("SELECT count(*) FROM kg_edges WHERE paper = ?", (DOI,)).fetchone() == (0,)
        assert c.execute("SELECT count(*) FROM kg_nodes WHERE id = ?", (f"paper:{DOI}",)).fetchone() == (0,)
        assert c.execute("SELECT count(*) FROM kg_edges WHERE paper = ?", (other,)).fetchone()[0] > 0
    assert (str(settings.db_path), DOI) not in build.TEXTS
    assert get_latest_summary(settings.db_path, OP4_DOI) is None
    assert [k[0] for k in llm._CACHE] == [other]
    llm.reset()
    assert answer(settings.db_path, DOI, "DESIGN", None) == "NOT_BUILT"


def test_kg1_sec_07_ninety_days(db: Path) -> None:
    """KG1-SEC-07 (D46) a paper built more than 90 days ago goes at the next build and at start."""
    t0 = 1_800_000_000.0
    GraphBuilder(db, fetch=OpenAlex(), now=lambda: t0).build(article(), new_run_id())
    GraphBuilder(db, fetch=OpenAlex(), now=lambda: t0 + 89 * 86400).build(article(doi="10.5555/b"), new_run_id())
    assert answer(db, DOI, "DESIGN", None) != "NOT_BUILT"
    GraphBuilder(db, fetch=OpenAlex(), now=lambda: t0 + 91 * 86400).build(article(doi="10.5555/c"), new_run_id())
    assert answer(db, DOI, "DESIGN", None) == "NOT_BUILT"
    assert answer(db, "10.5555/b", "DESIGN", None) != "NOT_BUILT"
    from biovidgen.graph.build import expire

    expire(db, t0 + 200 * 86400)
    assert answer(db, "10.5555/b", "DESIGN", None) == "NOT_BUILT"


def test_kg1_mig_02_sections_stripped(db: Path) -> None:
    """KG1-MIG-02 (D46) at start, paper nodes stored before D46 lose their `sections`; edges kept."""
    from biovidgen.graph.build import expire

    body = json.dumps({"sections": {"methods": "Secret text."}, "source": "dom", "landscape": "ok", "builtAt": "9999"})
    with connect(db) as c:
        c.execute("INSERT INTO kg_nodes VALUES ('paper:10.1/a', 'paper', '10.1/a', ?)", (body,))
        c.execute("INSERT INTO kg_edges VALUES ('10.1/a', 'paper:10.1/a', 'FACT', 'fact:aim:1', '{}')")
    expire(db, time.time())
    with connect(db) as c:
        assert "Secret" not in c.execute("SELECT body FROM kg_nodes").fetchone()[0]
        assert c.execute("SELECT count(*) FROM kg_edges").fetchone() == (1,)
