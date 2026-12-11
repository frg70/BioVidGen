"""KG2 idea graph, increment 1 (ADR-0015, owner 2026-12-11): papers are the references where an idea was first present
and later used. OP4 keeps the paper's reference list as identifiers (number, DOI, first author, year), never in any
section's text, and a sentence's citation markers resolve to the DOIs of the references they point to."""

from biovidgen.summary.contracts import Reference
from biovidgen.text import references as rf
from biovidgen.text import segment as sg

from .test_op4 import LONG, blocks, h, p

ENTRIES = [
    "1. Smith J, Jones K. Metformin adherence in adults. Lancet. 2020;395:10-15. "
    "https://doi.org/10.1016/S0140-6736(20)30001-1.",
    "[2] García-López M, Pérez A. Recordatorios por SMS. Salud Publica Mex. 2019. doi:10.21149/ABC.123",
    "3. Lee H. A book without a DOI. Springer; 2018.",
    "4. Nguyen T, et al. HbA1c and red cell lifespan. Diabetes Care 2017;40:1-8. DOI: 10.2337/dc17-0001",
    "5. Brown R. Reminders and behaviour. BMJ 2015;350:h1. 10.1136/bmj.h1;",
    "6. Ochoa P. Adherencia terapéutica. Gac Med Mex. 2016. https://doi.org/10.1234/x.6",
    "7. Ochoa P. Adherencia en atención primaria. Gac Med Mex. 2021. https://doi.org/10.1234/x.7",
]


def refs() -> list[Reference]:
    return rf.parse(ENTRIES)


def test_kg2_unit_01_references_kept() -> None:
    """KG2-UNIT-01 the entries under a references heading (en, es, pt) become ArticleText.references: number (from
    "1." or "[2]", else position), DOI (doi.org link, `doi:`, `DOI:` or bare; lower case, closing punctuation off),
    first author's surname and year; an entry with no DOI keeps its number. The entries reach no section's text, and
    supplementary lists are not references."""
    got = refs()
    assert [r.n for r in got] == [1, 2, 3, 4, 5, 6, 7]
    assert [r.doi for r in got] == [
        "10.1016/s0140-6736(20)30001-1",
        "10.21149/abc.123",
        None,
        "10.2337/dc17-0001",
        "10.1136/bmj.h1",
        "10.1234/x.6",
        "10.1234/x.7",
    ]
    assert [r.author for r in got] == ["smith", "garcia-lopez", "lee", "nguyen", "brown", "ochoa", "ochoa"]
    assert [r.year for r in got] == [2020, 2019, 2018, 2017, 2015, 2016, 2021]
    assert [r.n for r in rf.parse(["Smith J. 2020. doi:10.1/a", "Lee K. 2019. doi:10.1/b"])] == [1, 2]
    for heading in ("References", "Referencias bibliográficas", "Referências", "Bibliography"):
        text = sg.segment(
            blocks(
                h("Methods"),
                p("We used logistic regression [1]. " + LONG),
                h("Results"),
                p("Adherence rose. " + LONG),
                h(heading),
                *(p(e) for e in ENTRIES),
                h("Supplementary material"),
                p("S1 Table. doi:10.1371/journal.pone.0000001.s001"),
            )
        )
        assert [r.doi for r in text.references] == [r.doi for r in got], heading
        assert not any("10.2337" in s.text or "Springer" in s.text for s in text.sections.values())
    assert sg.segment(blocks(h("Methods"), p(LONG))).references == []
    assert len(rf.parse([f"{i}. A B. 2020. doi:10.1/{i}" for i in range(1, 900)])) == rf.MAX_REFS


def test_kg2_unit_02_citation_markers() -> None:
    """KG2-UNIT-02 a sentence's markers resolve to the DOIs they point to, in order, once each: [n], lists and ranges
    ("[3, 5]", "[4-6]", "[2,4-5]"), author-year ("(Smith et al., 2020)", "(Brown and Lee 2015; Nguyen, 2017)",
    "Smith et al. (2020)"), the year telling two works by one author apart. References without a DOI, numbers past
    the list, and brackets or parentheses that are not citations ("(n = 342)", "[95% CI 0.5-1.1]", "in 2021") give
    nothing."""
    r = refs()
    assert rf.cited("HbA1c reflects three months of glucose [4].", r) == ["10.2337/dc17-0001"]
    assert rf.cited("Shown before [1, 4] and again [1].", r) == ["10.1016/s0140-6736(20)30001-1", "10.2337/dc17-0001"]
    assert rf.cited("Several trials [4\u20136].", r) == ["10.2337/dc17-0001", "10.1136/bmj.h1", "10.1234/x.6"]
    assert rf.cited("Mixed [2,4-5].", r) == ["10.21149/abc.123", "10.2337/dc17-0001", "10.1136/bmj.h1"]
    assert rf.cited("A book [3] and a number past the list [40].", r) == []
    assert rf.cited("Adherence is low (Smith et al., 2020).", r) == ["10.1016/s0140-6736(20)30001-1"]
    assert rf.cited("As (Brown and Lee 2015; Nguyen, 2017) showed.", r) == ["10.1136/bmj.h1", "10.2337/dc17-0001"]
    assert rf.cited("Smith et al. (2020) found it.", r) == ["10.1016/s0140-6736(20)30001-1"]
    assert rf.cited("Later work (Ochoa, 2021) agreed.", r) == ["10.1234/x.7"]
    assert rf.cited("In a 2019 study (García-López et al., 2019).", r) == ["10.21149/abc.123"]
    for text in ("We enrolled adults (n = 342).", "HbA1c fell [95% CI 0.5\u20131.1].", "Recruited in 2021 (Table 2)."):
        assert rf.cited(text, r) == [], text
    assert rf.cited("Shown [1].", []) == []


def test_kg2_unit_09_reference_links() -> None:
    """KG2-UNIT-09 a reference whose DOI is only in a link (PLOS "View Article", Springer "Article", Frontiers
    "CrossRef Full Text") takes the DOI the page sent with that link's block: the link block (no number, no year) is
    not a reference itself, and gives its DOI to the entry before it unless that entry printed one. A block may carry
    at most 5 DOIs, each a DOI."""
    from pydantic import ValidationError

    from biovidgen.text.contracts import Block

    def li(text: str, dois: list[str] | None = None) -> dict:
        return {"tag": "li", "level": None, "text": text, **({"dois": dois} if dois else {})}

    page = blocks(h("Methods"), p("We used logistic regression [1, 3]. " + LONG), h("Results"), p("Rose. " + LONG),
                  h("References"))  # fmt: skip
    page.blocks += [
        Block.model_validate(b)
        for b in (
            li(
                "1. Cilluffo S, Terzoni S. Devices for female urinary incontinence. J Clin Nurs. 2023;32:3361\u201377. pmid:35851974."
            ),
            li("View Article", ["10.1111/jocn.16457"]),
            li("PubMed/NCBI"),
            li("Google Scholar"),
            li(
                "2. Hersh L, Salzman B. Clinical management of urinary incontinence. Am Fam Physician. 2013;87:634\u201340."
            ),
            li("Google Scholar"),
            li("3. Ochoa P. Adherencia. Gac Med Mex. 2020. doi:10.1234/x.3"),
            li("View Article", ["10.9999/other"]),
        )
    ]
    text = sg.segment(page)
    assert [(r.n, r.doi) for r in text.references] == [(1, "10.1111/jocn.16457"), (2, None), (3, "10.1234/x.3")]
    assert rf.cited("We used logistic regression [1, 3].", text.references) == ["10.1111/jocn.16457", "10.1234/x.3"]
    for bad in (["not a doi"], [f"10.1000/{i}" for i in range(6)], ["10.1000/" + "x" * 300]):
        try:
            Block.model_validate(li("View Article", bad))
        except ValidationError:
            continue
        raise AssertionError(bad)


def test_kg2_unit_11_round_bracket_numbers() -> None:
    """KG2-UNIT-11 numeric markers in round brackets (Frontiers, Vancouver style: "(1)", "(1, 2)", "(3-5)") resolve like
    square ones; a year, a confidence interval, a count and a number outside the list do not."""
    got = refs()
    assert rf.cited("Quality of life depends on health (1).", got) == ["10.1016/s0140-6736(20)30001-1"]
    assert rf.cited("Social context matters (1, 2), as do values (4\u20136).", got) == [
        "10.1016/s0140-6736(20)30001-1",
        "10.21149/abc.123",
        "10.2337/dc17-0001",
        "10.1136/bmj.h1",
        "10.1234/x.6",
    ]
    for none in ("Trials began (2015).", "HbA1c fell (95% CI 1.2-3.4).", "Patients (n = 5) left.", "Seen (99)."):
        assert rf.cited(none, got) == [], none


def test_kg2_unit_12_number_label_blocks() -> None:
    """KG2-UNIT-12 a block that is only a number ("1.", "[2]") labels the entry after it (Frontiers puts each number
    in its own block, then the entry, then its links); it is not a reference itself. Blocks as the live page gave them
    (2026-12-11)."""
    entries = [
        "1.",
        "JoulaeiHMousaviSG. Health-related quality of life in people living with HIV. BioMed Res Int. (2021) 2021:9935175.",
        "Pubmed Abstract",
        "CrossRef ",
        "Google Scholar",
        "View reference in article",
        "[2]",
        "ArjunBYUnnikrishnanB. Factors influencing quality of life. J Int Assoc Provid AIDS Care (2015) 14:3. "
        "10.1177/2325957415599213",
        "Pubmed Abstract",
    ]
    links = [[], [], [], ["10.1155/2021/9935175"], [], [], [], [], []]
    got = rf.parse(entries, links)
    assert [(r.n, r.doi, r.year) for r in got] == [
        (1, "10.1155/2021/9935175", 2021),
        (2, "10.1177/2325957415599213", 2015),
    ]
    assert rf.cited("Quality of life depends on many factors (1, 2).", got) == [
        "10.1155/2021/9935175",
        "10.1177/2325957415599213",
    ]
