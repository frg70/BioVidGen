"""OP4 backend half (D40): visible text blocks from the content script → ArticleText v2 → paper graph."""

import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from hypothesis import given
from hypothesis import strategies as st

from biovidgen.app import create_app
from biovidgen.config import Settings
from biovidgen.log import new_run_id, recent
from biovidgen.summary.contracts import SECTION_NAMES, ArticleText, ProviderMeta
from biovidgen.summary.evidence import validate_drafts
from biovidgen.text import segment as sg
from biovidgen.text.contracts import TextBlocks

from .conftest import BASE, EXT_ORIGIN
from .test_kg1 import OpenAlex

DOI = "10.1234/op4.a1"
LONG = " ".join(["Words that fill a paragraph so the section passes the usable rule easily."] * 6)  # ~450 chars


def h(text: str, level: int = 2) -> dict:
    return {"tag": f"h{level}", "level": level, "text": text}


def p(text: str, tag: str = "p") -> dict:
    return {"tag": tag, "level": None, "text": text}


def blocks(*items: dict, lang: str | None = "en", doi: str = DOI) -> TextBlocks:
    return TextBlocks.model_validate({"doi": doi, "lang": lang, "blocks": list(items)})


def seg(*items: dict, lang: str | None = "en") -> ArticleText:
    return sg.segment(blocks(*items, lang=lang))


PAPER = (
    h("Abstract"),
    p("We studied adherence in 342 adults."),
    h("1. Introduction"),
    p("Adherence is low. " + LONG),
    h("2. Materials and Methods"),
    p("We used logistic regression. " + LONG),
    h("2.1 Statistical analysis", 3),
    p("Analyses used R 4.3."),
    h("3. Results"),
    p("Adherence rose to 78%. " + LONG),
    h("4. Discussion"),
    p("Reminders helped."),
    h("5. Conclusions"),
    p("Text reminders improve adherence."),
    h("Conflicts of Interest"),
    p("The authors declare no conflict of interest."),
    h("References"),
    p("1. Smith J. A trial. Lancet 2020."),
)


def test_op4_unit_01_heading_synonyms() -> None:
    """OP4-UNIT-01 en/es heading synonyms map to their sections, accents optional, case ignored."""
    for heading in ("Methods", "Materials and Methods", "Patients and methods", "Métodos", "Material y métodos",
                    "METODOLOGÍA", "metodologia", "Materiales y Métodos"):  # fmt: skip
        assert sg.match_heading(heading) == ("methods", None), heading
    assert sg.match_heading("Resultados") == ("results", None)
    assert sg.match_heading("Discusión") == ("discussion", None)
    assert sg.match_heading("Antecedentes") == ("introduction", None)
    assert sg.match_heading("Resumen") == ("abstract", None)
    assert sg.match_heading("Statistical analysis") is None


def test_op4_unit_02_portuguese() -> None:
    """OP4-UNIT-02 Portuguese headings (SciELO Brasil) map like es/en ones (D40)."""
    assert [sg.match_heading(x) for x in ("Introdução", "Métodos", "Resultados", "Discussão", "Conclusões", "Resumo")] == [
        ("introduction", None), ("methods", None), ("results", None), ("discussion", None), ("conclusions", None),
        ("abstract", None),
    ]  # fmt: skip


def test_op4_unit_03_numbered_headings() -> None:
    """OP4-UNIT-03 numbers and roman numerals before a heading are ignored."""
    for heading in ("2. Methods", "2 Methods", "II. MÉTODOS", "iv) Results", "3.1. Results:"):
        assert sg.match_heading(heading) is not None, heading
    assert sg.match_heading("2021 Methods review") is None


def test_op4_unit_04_merged_sections() -> None:
    """OP4-UNIT-04 'Results and Discussion' fills results and records the merge."""
    t = seg(h("Methods"), p(LONG), h("Results and Discussion"), p("Both together. " + LONG))
    assert set(t.sections) == {"methods", "results"}
    assert t.sections["results"].mergedWith == "discussion" and "discussion" not in t.missing
    assert sg.match_heading("Resultados y discusión") == ("results", "discussion")
    assert sg.match_heading("Resultados e Discussão") == ("results", "discussion")


def test_op4_unit_05_nested_and_order() -> None:
    """OP4-UNIT-05 an unknown sub-heading stays in its section; a deeper known heading does not leave its parent."""
    t = seg(*PAPER)
    assert "Statistical analysis" in t.sections["methods"].text and "Analyses used R 4.3." in t.sections["methods"].text
    t = seg(h("Methods"), p(LONG), h("Results", 4), p("Sub-results inside methods."), h("Results"), p(LONG))
    assert "Sub-results inside methods." in t.sections["methods"].text
    assert t.sections["results"].text == LONG


def test_op4_unit_06_no_headings() -> None:
    """OP4-UNIT-06 no headings: a structured abstract is split; plain text is one abstract; source abstract_only."""
    t = seg(p("BACKGROUND: Little is known. METHODS: We ran a trial. RESULTS: It worked. CONCLUSIONS: Do it."))
    assert t.source == "abstract_only" and not t.usable
    assert {k: v.text for k, v in t.sections.items()} == {
        "introduction": "Little is known.",
        "methods": "We ran a trial.",
        "results": "It worked.",
        "conclusions": "Do it.",
    }
    plain = seg(p("Just one paragraph of text with no structure."))
    assert plain.source == "abstract_only" and list(plain.sections) == ["abstract"]


def test_op4_unit_07_paywalled() -> None:
    """OP4-UNIT-07 a paywalled page (abstract heading only) is abstract_only, never 'dom' with empty sections."""
    t = seg(h("Abstract"), p("We studied adherence."), h("Access options"), p("Buy this article for $39.95."))
    assert t.source == "abstract_only" and list(t.sections) == ["abstract"] and not t.usable


def test_op4_unit_11_symbols_tables_captions() -> None:
    """OP4-UNIT-11 tables, captions, Greek letters, µ and ± survive as text."""
    t = seg(h("Results"), p("Dose 5 µg ± 0.2; α = 0.05; β-blockers."), p("Table 1. Baseline", "caption"),  # noqa: RUF001
            p("Age\t54 ± 9", "td"), h("Methods"), p(LONG))  # fmt: skip
    text = t.sections["results"].text
    assert "5 µg ± 0.2; α = 0.05; β-blockers." in text and "Table 1. Baseline" in text and "Age\t54 ± 9" in text  # noqa: RUF001


def test_op4_unit_12_references_excluded() -> None:
    """OP4-UNIT-12 references, bibliography and supplementary lists never reach a section."""
    t = seg(*PAPER)
    assert not any("Lancet 2020" in s.text for s in t.sections.values())
    t = seg(h("Results"), p(LONG), h("Referencias bibliográficas"), p("Pérez A. Revista 2019."), h("Methods"), p(LONG))
    assert not any("Revista 2019" in s.text for s in t.sections.values()) and "methods" in t.sections


def test_op4_unit_13_spanish_article() -> None:
    """OP4-UNIT-13 a Spanish article (SciELO MX) is segmented and its language kept as the primary subtag."""
    t = seg(h("Resumen"), p("Estudiamos la adherencia."), h("Material y métodos"), p(LONG), h("Resultados"), p(LONG),
            h("Discusión"), p("Ayudó."), h("Conflicto de intereses"), p("Los autores declaran no tener conflicto de intereses."),
            lang="es-MX")  # fmt: skip
    assert t.language == "es" and t.usable and t.source == "dom"
    assert set(t.sections) == {"abstract", "methods", "results", "discussion", "declarations"}


def test_op4_unit_14_truncation() -> None:
    """OP4-UNIT-14 more than 200k characters: cut at the cap, in paper order, with truncated set."""
    big = "x" * 9_999
    t = seg(h("Methods"), *[p(big)] * 15, h("Results"), *[p(big)] * 15)
    assert t.truncated and sum(len(s.text) for s in t.sections.values()) <= sg.MAX_CHARS
    assert len(t.sections["methods"].text) > len(t.sections["results"].text)
    assert not seg(*PAPER).truncated


def test_op4_unit_15_usable_rule() -> None:
    """OP4-UNIT-15 usable when methods and results each hold at least 300 characters."""
    ok = seg(h("Methods"), p("m" * 300), h("Results"), p("r" * 300))
    short = seg(h("Methods"), p("m" * 299), h("Results"), p("r" * 300))
    assert ok.usable and ok.source == "dom" and not short.usable and short.source == "dom"


def test_op4_unit_16_and_prop_03_hash() -> None:
    """OP4-UNIT-16 OP4-PROP-03 same blocks → same contentHash; whitespace-only and soft-hyphen changes → same hash."""
    a = seg(*PAPER)
    assert a.contentHash == seg(*PAPER).contentHash and re.fullmatch(r"[0-9a-f]{64}", a.contentHash)
    spaced = [dict(b, text="  " + b["text"].replace(" ", "   \n ") + "\t") for b in PAPER]
    assert seg(*spaced).contentHash == a.contentHash
    soft = [dict(b, text=b["text"].replace("Reminders", "Remin­ders")) for b in PAPER]
    assert seg(*soft).contentHash == a.contentHash
    assert seg(*PAPER[:-3]).contentHash != a.contentHash


def test_op4_declarations_section() -> None:
    """OP4 D39 back matter (conflicts, funding, ethics, data availability, acknowledgements) → declarations."""
    t = seg(*PAPER)
    assert t.sections["declarations"].text == "The authors declare no conflict of interest."
    for heading in ("Funding", "Competing interests", "Data Availability Statement", "Ethics approval and consent to participate",
                    "Acknowledgements", "Financiamiento", "Conflito de interesses"):  # fmt: skip
        assert sg.match_heading(heading) == ("declarations", None), heading


def test_op4_type_01_missing_vs_absent() -> None:
    """OP4-TYPE-01 missing lists the IMRaD sections not found; declarations is optional, so never missing."""
    t = seg(h("Methods"), p(LONG), h("Results"), p(LONG))
    assert t.missing == ["abstract", "introduction", "discussion", "conclusions"]
    assert t.schemaVersion == 2 and t.headingsVersion == sg.HEADINGS_VERSION
    ArticleText.model_validate(t.model_dump())


def test_op4_con_01_op5v_validates_emitted_text() -> None:
    """OP4-CON-01 OP5V verifies a quote against exactly the text this segmenter emits."""
    t = seg(*PAPER)
    drafts = {"sections": [{"section": "methodology", "summaryEs": "Usaron regresión logística.", "n": None,
              "statistics": [], "coverage": "full", "evidence": [{"quote": "We used logistic regression.", "section": "methods"}]}]}  # fmt: skip
    meta = ProviderMeta(provider="stub", modelId="stub-0", promptHash="p0", pipelineVersion="pv1")
    got = validate_drafts(t.doi_norm, drafts, t, meta, "2026-12-10T00:00:00.000Z")
    section = got.summary.sections["methodology"]
    assert [e.quote for e in section.evidence] == ["We used logistic regression."]


def test_op4_cfg_01_headings_file() -> None:
    """OP4-CFG-01 headings.json: every section has en, es and pt synonyms; no synonym maps to two places."""
    raw = json.loads((Path(sg.__file__).parent / "headings.json").read_text("utf-8"))
    assert raw["version"] == sg.HEADINGS_VERSION
    for name, langs in raw["sections"].items():
        assert name in SECTION_NAMES and all(langs.get(x) for x in ("en", "es", "pt")), name
    keys = [sg.key(s) for langs in raw["sections"].values() for words in langs.values() for s in words]
    keys += [sg.key(s) for s in raw["merged"]] + [sg.key(s) for s in raw["skip"]]
    assert len(keys) == len(set(keys)), [k for k in keys if keys.count(k) > 1]


WORD = st.sampled_from(["alpha", "beta", "Methods", "Results", "µg", "±", "α", "😀", "x"])  # noqa: RUF001
BLOCK = st.one_of(
    st.builds(lambda t, lv: h(t, lv), st.sampled_from(["Methods", "Results", "Discussion", "References", "Funding", "Other"]),
              st.integers(1, 6)),
    st.builds(lambda ws: p(" ".join(ws)), st.lists(WORD, min_size=1, max_size=8)),
)  # fmt: skip


@given(st.lists(BLOCK, max_size=30))
def test_op4_prop_01_sections_are_ordered_subsequences(items: list[dict]) -> None:
    """OP4-PROP-01 sections are disjoint and each is an in-order subsequence of the visible block texts."""
    t = seg(*items)
    paragraphs = [" ".join(b["text"].split()) for b in items]
    for s in t.sections.values():
        rest = iter(paragraphs)
        assert all(part in rest for part in s.text.split("\n\n"))  # consumes `rest`: order is checked
    assert sum(len(s.text.split("\n\n")) for s in t.sections.values()) <= len(paragraphs)


def test_op4_meta_01_layout_invariance() -> None:
    """OP4-META-01 swapping heading language or level consistently keeps the same section texts and contentHash."""
    a = seg(*PAPER)
    swapped = [dict(b, text={"2. Materials and Methods": "2. Material y métodos", "3. Results": "3. Resultados"}.get(b["text"], b["text"]))
               for b in PAPER]  # fmt: skip
    deeper = [dict(b, tag=f"h{b['level'] + 1}", level=b["level"] + 1) if b["level"] else b for b in PAPER]
    for other in (seg(*swapped), seg(*deeper)):
        assert {k: v.text for k, v in other.sections.items()} == {k: v.text for k, v in a.sections.items()}
        assert other.contentHash == a.contentHash


# --- route ----------------------------------------------------------------------------------------------------------


def test_op4_api_text_route(settings: Settings, token: str) -> None:
    """OP4 POST /api/v1/text needs the token, segments, builds the graph and answers sizes only, never text."""
    client = TestClient(create_app(settings, fetch=OpenAlex()), base_url=BASE)
    body = blocks(*PAPER).model_dump()
    assert client.post("/api/v1/text", json=body, headers={"Origin": EXT_ORIGIN}).status_code == 401
    hd = {"Origin": EXT_ORIGIN, "X-BVG-Token": token}
    r = client.post("/api/v1/text", json=body, headers=hd)
    assert r.status_code == 200
    got = r.json()
    assert got["doi"] == DOI and got["source"] == "dom" and got["usable"] and got["graph"]["saved"]
    assert set(got["sections"]) == {
        "abstract",
        "introduction",
        "methods",
        "results",
        "discussion",
        "conclusions",
        "declarations",
    }
    assert all(isinstance(v, int) for v in got["sections"].values()) and "logistic" not in r.text
    c = client.get(f"/api/v1/criba?doi={DOI}&q=COI", headers=hd).json()
    assert c["textSource"] == "dom" and c["items"][0]["quote"]["section"] == "declarations"
    assert client.post("/api/v1/text", json=dict(body, doi="nope"), headers=hd).json() == {"error": "BAD_DOI"}
    assert client.post("/api/v1/text", json={"doi": DOI}, headers=hd).status_code == 422
    bad = dict(body, blocks=[{"tag": "script", "level": None, "text": "x"}])
    assert client.post("/api/v1/text", json=bad, headers=hd).status_code == 422


def test_op4_obs_01_log(settings: Settings, token: str) -> None:
    """OP4-OBS-01 one OP4.text row: source, usable and per-section lengths; never text."""
    client = TestClient(create_app(settings, fetch=OpenAlex()), base_url=BASE)
    client.post("/api/v1/text", json=blocks(*PAPER).model_dump(), headers={"Origin": EXT_ORIGIN, "X-BVG-Token": token})
    rows = [r for r in recent(settings.db_path, 20) if r.op == "OP4.text"]
    assert len(rows) == 1 and rows[0].outcome == "ok" and rows[0].sizes is not None
    assert rows[0].sizes["usable"] == 1 and rows[0].sizes["methods"] > 300 and rows[0].sizes["blocks"] == len(PAPER)
    assert "logistic" not in json.dumps(rows[0].model_dump())


def test_op4_block_limits() -> None:
    """OP4 the block contract refuses unknown tags, bad levels and oversized lists."""
    with pytest.raises(ValueError):
        blocks(p("x", tag="script"))
    with pytest.raises(ValueError):
        blocks({"tag": "h2", "level": 9, "text": "x"})
    with pytest.raises(ValueError):
        blocks(*[p("x")] * (sg.MAX_BLOCKS + 1))
    assert new_run_id()
