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
