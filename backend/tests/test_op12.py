"""OP12 Check status, panel path (P0), in the backend (ADR-0010; plan docs/impl-plans/op/OP12-check-status.md, D38).

OpenAlex `is_retracted` and Crossref `updated-by`, asked in parallel. No test touches the live network: answers come
from fixtures recorded in spike S3 (tests/fixtures/op12) or are built here.
"""

import json
import os
import re
import threading
import time
import urllib.parse
from collections.abc import Callable
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from hypothesis import given
from hypothesis import strategies as st

from biovidgen.app import create_app
from biovidgen.config import Settings
from biovidgen.db import connect, migrate
from biovidgen.log import new_run_id, recent
from biovidgen.scholarly import check as ck
from biovidgen.scholarly import http as oh
from biovidgen.scholarly import status as st_
from biovidgen.scholarly.contracts import StatusCheck, StatusResult
from biovidgen.scholarly.status import RANK, decide, is_preprint_doi, parse_crossref, parse_openalex

from .conftest import BASE, EXT_ORIGIN

FIX = Path(__file__).parent / "fixtures" / "op12"
SNAPSHOT = Path(__file__).parents[2] / "extension" / "fixtures" / "backend" / "status-checks.json"
DOI = "10.1234/paper"
AT = "2026-12-05T10:00:00.000Z"
NOW = 1_796_464_800.0  # 2026-12-05T10:00:00Z
WAKEFIELD = "10.1016/s0140-6736(97)11096-0"
NOTICE = "10.1016/s0140-6736(10)60175-4"
EOC = "10.1016/j.crohns.2014.01.010"
PLOS = "10.1371/journal.pone.0185809"
BIORXIV = "10.1101/2024.01.22.576596"
GENOME_RESEARCH = "10.1101/gr.089714.108"
WITHDRAWN = "10.1016/j.jaad.2018.11.005"


def ok(body: dict | bytes, status: int = 200, ctype: str = "application/json") -> oh.Answer:
    raw = body if isinstance(body, bytes) else json.dumps(body).encode()
    return oh.Answer(status=status, content_type=ctype, body=raw, retry_after=None)


def recorded(name: str) -> oh.Answer:
    return ok((FIX / f"{name}.json").read_bytes())


def upd(kind: str, date: str | None = None, source: str = "publisher", doi: str = "10.9999/notice") -> dict:
    u: dict = {"DOI": doi, "type": kind, "source": source}
    if date is not None:
        u["updated"] = {"date-parts": [[int(x) for x in date.split("-")]], "date-time": f"{date}T00:00:00Z"}
    return u


def cr(
    *updates: dict,
    doi: str = DOI,
    kind: str = "journal-article",
    update_to: list | None = None,
    preprint_of: str | None = None,
) -> oh.Answer:
    message: dict = {"DOI": doi, "type": kind, "updated-by": list(updates), "relation": {}}
    if update_to is not None:
        message["update-to"] = update_to
    if preprint_of is not None:
        message["relation"]["is-preprint-of"] = [{"id-type": "doi", "id": preprint_of, "asserted-by": "subject"}]
    return ok({"status": "ok", "message-type": "work", "message": message})


def oa(retracted: bool, doi: str = DOI) -> oh.Answer:
    return ok({"doi": f"https://doi.org/{doi}", "is_retracted": retracted})


GONE = ok(b"", 404, "text/html")


def decided(oa_answer: oh.Answer | str, cr_answer: oh.Answer | str, doi: str = DOI) -> st_.Decision:
    d = decide(doi, parse_openalex(oa_answer), parse_crossref(cr_answer), AT)
    assert d is not None
    return d


def nature(oa_answer: oh.Answer | str, cr_answer: oh.Answer | str, doi: str = DOI) -> str:
    return decided(oa_answer, cr_answer, doi).check.retractionNature


def doi_of(url: str) -> str:
    path = urllib.parse.unquote(urllib.parse.urlsplit(url).path)
    return path.removeprefix("/works/").removeprefix("doi:")


class Clock:
    def __init__(self, t: float = NOW) -> None:
        self.t = t

    def __call__(self) -> float:
        return self.t


class Router:
    """Stands in for http.fetch: one answer list per host (the last one repeats); records every URL. An answer that
    is a function is called with the DOI asked for."""

    def __init__(self, openalex: list, crossref: list) -> None:
        self.answers = {"api.openalex.org": list(openalex), "api.crossref.org": list(crossref)}
        self.urls: list[str] = []
        self.lock = threading.Lock()

    def __call__(self, url: str) -> tuple[oh.Answer | str, int]:
        host = urllib.parse.urlsplit(url).netloc
        with self.lock:
            self.urls.append(url)
            queue = self.answers[host]
            got = queue.pop(0) if len(queue) > 1 else queue[0]
        return (got(doi_of(url)) if callable(got) else got), 1


def make(
    tmp_path: Path, fetch: Callable, now: Callable[[], float] = lambda: NOW, **kw
) -> tuple[ck.StatusChecker, Path]:
    db = tmp_path / "biovidgen.sqlite3"
    migrate(db)
    return ck.StatusChecker(db, fetch=fetch, now=now, sleep=lambda _: None, **kw), db


def history(db: Path, doi: str = DOI) -> list[StatusCheck]:
    with connect(db) as c:
        rows = c.execute("SELECT body FROM status_checks WHERE doi = ? ORDER BY checked_at", (doi,)).fetchall()
    return [StatusCheck.model_validate_json(r[0]) for r in rows]


# ---- decision table (plan §4, D38) ----


def test_op12_unit_01_nothing_anywhere_is_none_found_from_both() -> None:
    """OP12-UNIT-01 no flag and no notice → none_found, both sources ok; never a "not retracted" value."""
    d = decided(recorded("plos.oa"), recorded("plos.cr"), PLOS)
    c = d.check
    assert (c.retractionNature, c.notices, c.completeness) == ("none_found", [], "both_sources")
    assert [(s.name, s.ok) for s in c.sources] == [("openalex", True), ("crossref", True)]
    assert (c.isPreprint, c.publishedVersionDoi, c.newVersionDoi, c.noticeOf, c.schemaVersion) == (
        False,
        None,
        None,
        None,
        1,
    )
    assert not d.conflict


def test_op12_unit_02_openalex_flag_alone_is_a_retraction() -> None:
    """OP12-UNIT-02 OpenAlex is_retracted with no Crossref notice → retraction, source openalex, no date."""
    c = decided(oa(True), cr()).check
    assert c.retractionNature == "retraction"
    assert [(n.nature, n.source, n.date, n.noticeDoi) for n in c.notices] == [("retraction", "openalex", None, None)]


def test_op12_unit_03_crossref_notice_alone_is_a_retraction() -> None:
    """OP12-UNIT-03 OpenAlex says no, Crossref lists a retraction → retraction, with Crossref's source and date."""
    c = decided(oa(False), cr(upd("retraction", "2020-03-04", "retraction-watch", "10.9/r"))).check
    assert c.retractionNature == "retraction"
    assert [(n.nature, n.crossrefType, n.source, n.date, n.noticeDoi) for n in c.notices] == [
        ("retraction", "retraction", "retraction-watch", "2020-03-04", "10.9/r")
    ]


def test_op12_unit_03_notice_dates_and_types() -> None:
    """OP12-UNIT-03 a notice's date: Crossref's date-time first, else a full date-parts, else none; partial_retraction
    counts as a retraction."""

    def day(updated: object) -> str | None:
        answer = cr({"DOI": "10.9/n", "type": "partial_retraction", "source": "publisher", "updated": updated})
        c = decided(oa(False), answer).check
        assert c.retractionNature == "retraction"
        return c.notices[0].date

    assert day({"date-time": "2019-08-14T00:00:00Z", "date-parts": [[2001, 1, 1]]}) == "2019-08-14"
    assert day({"date-time": "14 Aug 2019", "date-parts": [[2019, 8, 14]]}) == "2019-08-14"
    assert day({"date-parts": [[2019, 8, 4]]}) == "2019-08-04"
    for odd in (
        {"date-parts": [[2019, 8]]},
        {"date-parts": [[2019, 8, 14, 1]]},
        {"date-parts": [[2019, "8", 14]]},
        {"date-parts": [[2019, True, 14]]},
        {"date-parts": [[12345, 1, 1]]},
        {"date-parts": []},
        {"date-parts": [2019, 8, 14]},
        {"date-parts": "2019"},
        "2019-08-14",
        None,
    ):
        assert day(odd) is None, odd


def test_op12_unit_04_expression_of_concern_alone() -> None:
    """OP12-UNIT-04 an expression of concern only → EoC, whatever OpenAlex says (plan §4 "any")."""
    assert nature(recorded("eoc.oa"), recorded("eoc.cr"), EOC) == "expression_of_concern"
    assert nature(oa(True), cr(upd("expression_of_concern", "2021-01-01"))) == "expression_of_concern"


def test_op12_unit_05_correction_alone_is_information() -> None:
    """OP12-UNIT-05 corrections (correction, erratum, corrigendum, addendum, clarification) → correction."""
    for kind in ("correction", "erratum", "corrigendum", "addendum", "clarification"):
        assert nature(oa(False), cr(upd(kind, "2019-01-01"))) == "correction", kind
    assert nature(oa(True), cr(upd("correction", "2019-01-01"))) == "correction"


def test_op12_unit_06_retraction_then_reinstatement() -> None:
    """OP12-UNIT-06 a reinstatement dated after the retraction cancels it → reinstatement."""
    c = decided(oa(False), cr(upd("retraction", "2010-01-01"), upd("reinstatement", "2012-06-01"))).check
    assert c.retractionNature == "reinstatement"
    assert {n.nature for n in c.notices} == {"retraction", "reinstatement"}  # both stay listed


def test_op12_unit_06_reinstatement_edges() -> None:
    """OP12-UNIT-06 a reinstatement also cancels an earlier withdrawal; a retraction dated the same day or later
    stands; an EoC is not cancelled."""
    assert nature(oa(False), cr(upd("withdrawal", "2010-01-01"), upd("reinstatement", "2012-01-01"))) == "reinstatement"
    assert nature(oa(False), cr(upd("retraction", "2012-01-01"), upd("reinstatement", "2012-01-01"))) == "retraction"
    assert nature(oa(False), cr(upd("reinstatement", "2012-01-01"), upd("retraction", "2013-01-01"))) == "retraction"
    assert nature(oa(False), cr(upd("retraction"), upd("reinstatement"))) == "reinstatement"
    assert nature(oa(False), cr(upd("retraction", "2010-01-01"), upd("reinstatement"))) == "retraction"
    assert (
        nature(
            oa(False),
            cr(
                upd("expression_of_concern", "2009-01-01"),
                upd("retraction", "2010-01-01"),
                upd("reinstatement", "2012-01-01"),
            ),
        )
        == "expression_of_concern"
    )


def test_op12_unit_07_openalex_flag_against_a_later_reinstatement() -> None:
    """OP12-UNIT-07 OpenAlex still flags it, Crossref has a reinstatement → reinstatement, and a SOURCE_CONFLICT."""
    d = decided(oa(True), cr(upd("reinstatement", "2012-06-01")))
    assert d.check.retractionNature == "reinstatement" and d.conflict


def test_op12_unit_08_retraction_beats_expression_of_concern() -> None:
    """OP12-UNIT-08 retraction + EoC → retraction (precedence retraction > EoC > correction)."""
    assert (
        nature(oa(False), cr(upd("expression_of_concern", "2018-01-01"), upd("retraction", "2015-01-01")))
        == "retraction"
    )
    assert nature(recorded("wakefield.oa"), recorded("wakefield.cr"), WAKEFIELD) == "retraction"


def test_op12_unit_09_expression_of_concern_upgraded_to_retraction() -> None:
    """OP12-UNIT-09 an EoC later upgraded to a retraction → retraction."""
    assert (
        nature(oa(False), cr(upd("expression_of_concern", "2015-01-01"), upd("retraction", "2017-01-01")))
        == "retraction"
    )


def test_op12_unit_10_retraction_and_replacement() -> None:
    """OP12-UNIT-10 retraction + Crossref new_version → retraction, the new version's DOI noted, not a notice."""
    c = decided(oa(True), cr(upd("retraction", "2020-01-01"), upd("new_version", "2020-02-01", doi="10.9/new"))).check
    assert c.retractionNature == "retraction" and c.newVersionDoi == "10.9/new"
    assert all(n.crossrefType != "new_version" for n in c.notices)
    assert (
        decided(oa(False), cr(upd("new_edition", "2020-02-01", doi="10.9/ed"))).check.retractionNature == "none_found"
    )


def test_op12_unit_11_withdrawal_is_its_own_nature() -> None:
    """OP12-UNIT-11 (D38) withdrawal and removal → withdrawal, below retraction; a withdrawn preprint too."""
    assert nature(oa(False), cr(upd("withdrawal", "2019-05-01"))) == "withdrawal"
    assert nature(oa(False), cr(upd("removal", "2019-05-01"))) == "withdrawal"
    pre = "10.1101/2024.01.01.123456"
    assert (
        nature(oa(False, pre), cr(upd("withdrawal", "2024-05-01"), doi=pre, kind="posted-content"), pre) == "withdrawal"
    )
    assert RANK["retraction"] > RANK["withdrawal"] > RANK["expression_of_concern"]
    c = decided(
        recorded("withdrawn.oa"), recorded("withdrawn.cr"), WITHDRAWN
    ).check  # RW retraction + publisher withdrawal
    assert c.retractionNature == "retraction"
    assert {n.nature for n in c.notices} >= {"retraction", "withdrawal", "correction"}
    assert c.noticeOf is None  # its update-to names itself


def test_op12_unit_12_the_page_is_the_retraction_notice() -> None:
    """OP12-UNIT-12 a retraction notice: noticeOf names the original; OpenAlex's flag on the notice itself is ignored."""
    d = decided(recorded("wakefield-notice.oa"), recorded("wakefield-notice.cr"), NOTICE)
    c = d.check
    assert c.noticeOf is not None and (c.noticeOf.doi, c.noticeOf.nature) == (WAKEFIELD, "retraction")
    assert c.retractionNature == "none_found" and c.notices == [] and not d.conflict


def test_op12_unit_13_preprint_and_its_published_version() -> None:
    """OP12-UNIT-13 a preprint: the published version comes from Crossref is-preprint-of, else from OpenAlex answering
    with another record (D37). That OpenAlex answer is about another work, so OpenAlex counts as not ok."""
    c = decided(recorded("biorxiv.oa"), recorded("biorxiv.cr"), BIORXIV).check
    assert c.isPreprint and c.publishedVersionDoi == "10.1007/s12035-026-06127-w"
    assert [(s.name, s.ok) for s in c.sources] == [("openalex", False), ("crossref", True)]
    assert c.completeness == "crossref_only"
    pre = "10.1101/2023.05.05.539595"
    c = decided(oa(False, pre), cr(doi=pre, kind="posted-content", preprint_of="https://doi.org/10.1038/X1"), pre).check
    assert c.isPreprint and c.publishedVersionDoi == "10.1038/x1"
    assert decided(oa(False), cr()).check.publishedVersionDoi is None
    empty = {"DOI": pre, "type": "posted-content", "relation": {"is-preprint-of": []}}
    c = decided(oa(False, pre), ok({"message": empty}), pre).check
    assert c.isPreprint and c.publishedVersionDoi is None


def test_op12_unit_13_crossref_about_another_work_is_ignored() -> None:
    """OP12-UNIT-13 OP12-SEC-04 Crossref answering with another DOI is not ok: its notices, its update-to and its
    is-preprint-of say nothing about this work."""
    pre = "10.1101/2023.05.05.539595"
    other = cr(
        upd("retraction", "2020-01-01"),
        doi="10.9/other",
        kind="posted-content",
        update_to=[{"DOI": "10.9/original", "type": "retraction"}],
        preprint_of="10.9/published",
    )
    for doi in (DOI, pre):
        c = decided(oa(False, doi), other, doi).check
        assert c.retractionNature == "none_found" and not c.notices and c.noticeOf is None
        assert c.publishedVersionDoi is None and c.isPreprint == (doi == pre)
        assert [(s.name, s.ok) for s in c.sources] == [("openalex", True), ("crossref", False)]


def test_op12_unit_14_preprint_patterns() -> None:
    """OP12-UNIT-14 DOI patterns: bioRxiv/medRxiv date and numeric styles, openRxiv, arXiv, Research Square, SSRN,
    Preprints.org, SciELO Preprints → preprint; Genome Research (10.1101/gr.*) is not, whatever OpenAlex types it."""
    for doi in (
        "10.1101/2024.01.22.576596",
        "10.1101/2024.01.22.576596v2",
        "10.1101/123456",
        "10.64898/2025.10.01.123456",
        "10.48550/arxiv.2101.00001",
        "10.21203/rs.3.rs-123456/v1",
        "10.2139/ssrn.3456789",
        "10.20944/preprints202001.0001.v1",
        "10.1590/scielopreprints.1234",
    ):
        assert is_preprint_doi(doi), doi
    for doi in (GENOME_RESEARCH, "10.1101/gad.123.4", "10.1371/journal.pone.0185809", "10.1101/12345"):
        assert not is_preprint_doi(doi), doi
    assert not decided(recorded("genome-research.oa"), recorded("genome-research.cr"), GENOME_RESEARCH).check.isPreprint
    assert decided(oa(False), cr(kind="posted-content")).check.isPreprint  # Crossref type, any prefix


def test_op12_unit_26_unknown_notice_type_is_never_silent() -> None:
    """OP12-UNIT-26 an unrecognised Crossref type → unclassified ("aviso no clasificado"), never none_found."""
    c = decided(oa(False), cr(upd("err", "2020-01-01"))).check
    assert c.retractionNature == "unclassified" and c.notices[0].crossrefType == "err"
    assert nature(oa(False), cr(upd("Brand_New_Thing"))) == "unclassified"
    assert nature(oa(False), cr(upd("correction"), upd("err"))) == "unclassified"  # above correction


def test_op12_unit_26_ranks_and_bounds() -> None:
    """OP12-UNIT-26 an EoC outranks an unclassified notice, which outranks a reinstatement; types are cut to 60
    characters; at most 50 notices are kept, the most severe first."""
    assert nature(oa(False), cr(upd("err"), upd("expression_of_concern"))) == "expression_of_concern"
    assert (
        nature(
            oa(False), cr(upd("err", "2020-01-01"), upd("retraction", "2010-01-01"), upd("reinstatement", "2011-01-01"))
        )
        == "unclassified"
    )
    assert [
        RANK[n]
        for n in (
            "none_found",
            "correction",
            "reinstatement",
            "unclassified",
            "expression_of_concern",
            "withdrawal",
            "retraction",
        )
    ] == list(range(7))
    long = decided(oa(False), cr(upd("x" * 61))).check.notices[0].crossrefType
    assert long == "x" * 60
    many = [upd("correction", f"2000-01-{d:02d}", doi=f"10.9/c{d}") for d in range(1, 29)]
    many += [upd("erratum", f"2001-01-{d:02d}", doi=f"10.9/e{d}") for d in range(1, 29)]
    c = decided(oa(False), cr(*many, upd("retraction", "2020-01-01"))).check
    assert len(c.notices) == 50 and c.notices[0].nature == "retraction" and c.retractionNature == "retraction"
    # Same rank: undated first, then by date; a notice without a DOI before one with it.
    bare = {"type": "correction", "source": "publisher"}
    c = decided(
        oa(False), cr(upd("correction", "2020-01-01", doi="10.9/b"), bare, upd("correction", doi="10.9/a"))
    ).check
    assert [(n.date, n.noticeDoi) for n in c.notices] == [(None, None), (None, "10.9/a"), ("2020-01-01", "10.9/b")]
    c = decided(oa(False), cr({"type": "err", "source": "publisher"}, {"source": "publisher"})).check
    assert [n.crossrefType for n in c.notices] == [None, "err"]  # an untyped notice is unclassified too


def test_op12_prop_02_adding_a_retraction_never_lowers_severity() -> None:
    """OP12-PROP-02 (see the hypothesis test below for random histories): retraction is the top rank."""
    assert RANK["retraction"] == max(RANK.values()) and RANK["none_found"] == min(RANK.values())


KINDS = st.sampled_from(
    [
        "retraction",
        "partial_retraction",
        "withdrawal",
        "removal",
        "expression_of_concern",
        "correction",
        "erratum",
        "reinstatement",
        "new_version",
        "err",
        "Retraction",
        "EXPRESSION_OF_CONCERN",
        "addendum",
    ]
)
DATES = st.one_of(st.none(), st.dates().map(lambda d: d.isoformat()))
UPDATES = st.lists(
    st.builds(upd, KINDS, DATES, st.sampled_from(["publisher", "retraction-watch", "other"])), max_size=8
)


@given(UPDATES, st.booleans(), DATES)
def test_op12_prop_02_monotonic(updates: list[dict], flag: bool, date: str | None) -> None:
    """OP12-PROP-02 adding a Crossref retraction notice to any history never lowers the severity."""
    before = nature(oa(flag), cr(*updates))
    after = nature(oa(flag), cr(*updates, upd("retraction", date)))
    assert RANK[after] >= RANK[before]


def _junk() -> st.SearchStrategy:
    leaf = st.one_of(st.none(), st.booleans(), st.integers(), st.text(max_size=12))
    return st.recursive(
        leaf,
        lambda inner: st.one_of(st.lists(inner, max_size=3), st.dictionaries(st.text(max_size=8), inner, max_size=3)),
        max_leaves=8,
    )


@given(UPDATES, st.lists(_junk(), max_size=3), st.booleans())
def test_op12_fuzz_01_odd_notice_json_never_throws(updates: list[dict], junk: list, dup: bool) -> None:
    """OP12-FUZZ-01 missing dates, mixed-case types, duplicates and junk items → no throw, a valid check, and the
    nature is the top-ranked notice still standing."""
    items = updates + (updates if dup else []) + junk
    answer = ok({"message": {"DOI": DOI, "type": "journal-article", "updated-by": items}})
    d = decide(DOI, parse_openalex(oa(False)), parse_crossref(answer), AT)
    if d is None:  # junk can make the whole Crossref answer invalid: then OpenAlex alone answers
        return
    c = StatusCheck.model_validate(d.check.model_dump())
    natures = [n.nature for n in c.notices]
    assert (c.retractionNature == "none_found") == (not natures)
    for n in natures:  # nothing listed outranks the result, unless a reinstatement cancelled it
        assert RANK[n] <= RANK[c.retractionNature] or (n in ("retraction", "withdrawal") and "reinstatement" in natures)
    assert len({(n.nature, n.crossrefType, n.date, n.source, n.noticeDoi) for n in c.notices}) == len(c.notices)


# ---- parsing, payload, config ----


def test_op12_sec_01_only_the_doi_leaves() -> None:
    """OP12-SEC-01 outbound URLs carry the DOI (encoded) and a field list, nothing else, to the two allowed hosts."""
    doi = "10.1016/s0140-6736(97)11096-0"
    a = urllib.parse.urlsplit(st_.openalex_url(doi))
    b = urllib.parse.urlsplit(st_.crossref_url(doi))
    assert (a.scheme, a.netloc, b.scheme, b.netloc) == ("https", "api.openalex.org", "https", "api.crossref.org")
    assert urllib.parse.unquote(a.path) == f"/works/doi:{doi}" and urllib.parse.parse_qs(a.query) == {
        "select": ["doi,is_retracted"]
    }
    assert urllib.parse.unquote(b.path) == f"/works/{doi}" and b.query == ""
    assert {"https://api.openalex.org", "https://api.crossref.org"} == set(oh.ALLOWED)
    assert (
        st_.openalex_url(doi)
        == "https://api.openalex.org/works/doi:10.1016/s0140-6736%2897%2911096-0?select=doi,is_retracted"
    )
    assert st_.crossref_url(doi) == "https://api.crossref.org/works/10.1016/s0140-6736%2897%2911096-0"


def test_op12_sec_04_malformed_answers_are_not_ok() -> None:
    """OP12-SEC-04 HTML, bad JSON, wrong field types or another status → that source is not ok (never "clean")."""
    for bad in (
        ok(b"<html>", ctype="text/html"),
        ok(b"{nope"),
        ok({"is_retracted": "yes", "doi": DOI}),
        GONE,
        "TIMEOUT",
    ):
        assert parse_openalex(bad) is None, bad
    for bad in (
        ok(b"<html>", ctype="text/html"),
        ok(b"[]"),
        ok({"message": {"DOI": DOI, "updated-by": "x"}}),
        GONE,
        "NETWORK",
    ):
        assert parse_crossref(bad) is None, bad
    assert parse_crossref(ok({"message": {"DOI": DOI, "type": 5}})) is None
    untyped = parse_crossref(ok({"message": {"DOI": DOI}}))
    assert untyped is not None and untyped.type is None
    assert decide(DOI, None, None, AT) is None


def test_op12_cfg_01_preprint_patterns_file() -> None:
    """OP12-CFG-01 preprint-patterns.json: valid, every pattern anchored, with a positive and a negative example, and
    linear on long hostile input."""
    entries = st_.PREPRINT_PATTERNS
    assert len(entries) >= 7
    for e in entries:
        rx = re.compile(e["pattern"])
        assert e["pattern"].startswith("^"), e
        assert e["positive"] and e["negative"], e
        assert all(rx.search(p) for p in e["positive"]) and not any(rx.search(n) for n in e["negative"]), e
        start = time.perf_counter()
        for hostile in ("10.1101/" + "1" * 50_000 + "x", "10.1101/" + "2024.01." * 5_000):
            rx.search(hostile)
        assert time.perf_counter() - start < 0.5, e


def test_op12_type_01_schema() -> None:
    """OP12-TYPE-01 no not_retracted member; both sources always listed; completeness keeps not-asked apart from found-nothing."""
    schema = StatusCheck.model_json_schema()
    natures = schema["properties"]["retractionNature"]["enum"]
    assert "not_retracted" not in natures and "none_found" in natures and len(natures) == 7
    assert schema["properties"]["sources"]["minItems"] == 2
    assert set(schema["properties"]["completeness"]["enum"]) == {"both_sources", "openalex_only", "crossref_only"}
    assert not any("not_retracted" in json.dumps(v) for v in schema.values())


# ---- checker: store, history, resilience ----


def test_op12_res_01_openalex_down(tmp_path: Path) -> None:
    """OP12-RES-01 OpenAlex down → Crossref only, and the check says so."""
    checker, _ = make(tmp_path, Router(["NETWORK"], [cr(upd("retraction", "2020-01-01"))]))
    r = checker.check(DOI, new_run_id())
    assert isinstance(r, StatusResult)
    assert (r.check.completeness, r.check.retractionNature, r.stale) == ("crossref_only", "retraction", False)


def test_op12_res_02_crossref_down(tmp_path: Path) -> None:
    """OP12-RES-02 Crossref down → OpenAlex only."""
    checker, _ = make(tmp_path, Router([oa(False)], [ok(b"", 503)]))
    r = checker.check(DOI, new_run_id())
    assert isinstance(r, StatusResult) and r.check.completeness == "openalex_only"
    assert [(s.name, s.ok) for s in r.check.sources] == [("openalex", True), ("crossref", False)]


def test_op12_res_03_both_down(tmp_path: Path) -> None:
    """OP12-RES-03 both down → UPSTREAM_DOWN with nothing saved; with an earlier check, that one, flagged stale."""
    router = Router(["TIMEOUT"], ["TIMEOUT"])
    checker, db = make(tmp_path, router)
    assert checker.check(DOI, new_run_id()) == "UPSTREAM_DOWN"
    assert history(db) == []
    router.answers = {"api.openalex.org": [oa(True), "TIMEOUT"], "api.crossref.org": [cr(), "TIMEOUT"]}
    first = checker.check(DOI, new_run_id())
    again = checker.check(DOI, new_run_id())
    assert isinstance(first, StatusResult) and isinstance(again, StatusResult)
    assert again.stale and again.check == first.check


def test_op12_res_05_a_lost_source_never_lowers_what_was_shown(tmp_path: Path) -> None:
    """OP12-RES-05 (D38) a partial check that would show less than the previous check returns the previous one, stale."""
    router = Router([oa(False)], [cr(upd("retraction", "2020-01-01")), ok(b"", 503)])
    checker, db = make(tmp_path, router)
    first = checker.check(DOI, new_run_id())
    second = checker.check(DOI, new_run_id())
    assert isinstance(first, StatusResult) and isinstance(second, StatusResult)
    assert second.stale and second.check.retractionNature == "retraction"
    assert len(history(db)) == 2  # the partial check is still recorded


def test_op12_sec_04_malformed_keeps_previous(tmp_path: Path) -> None:
    """OP12-SEC-04 both answers malformed → the previous StatusCheck is kept and returned stale."""
    router = Router([oa(False), ok(b"{")], [cr(), ok(b"<html>", ctype="text/html")])
    checker, db = make(tmp_path, router)
    first = checker.check(DOI, new_run_id())
    second = checker.check(DOI, new_run_id())
    assert isinstance(second, StatusResult) and second.stale and isinstance(first, StatusResult)
    assert second.check == first.check and len(history(db)) == 1


def test_op12_unit_19_history_keeps_five(tmp_path: Path) -> None:
    """OP12-UNIT-19 append-only history, 5 checks per DOI; other DOIs untouched."""
    clock = Clock()
    checker, db = make(tmp_path, Router([lambda d: oa(False, d)], [lambda d: cr(doi=d)]), now=clock)
    checker.check("10.1234/other", new_run_id())
    for _ in range(7):
        clock.t += 1
        checker.check(DOI, new_run_id())
    kept = history(db)
    assert len(kept) == ck.HISTORY == 5
    assert kept[-1].checkedAt == ck.iso(NOW + 7) and len(history(db, "10.1234/other")) == 1


def test_op12_unit_20_append_and_trim_are_one_transaction(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """OP12-UNIT-20 a failure inside the store leaves the earlier rows as they were; the answer says saved=false."""
    clock = Clock()
    checker, db = make(tmp_path, Router([oa(False)], [cr()]), now=clock)
    for _ in range(5):
        clock.t += 1
        checker.check(DOI, new_run_id())
    before = history(db)
    monkeypatch.setattr(ck, "TRIM_SQL", "DELETE FROM no_such_table")
    clock.t += 1
    r = checker.check(DOI, new_run_id())
    assert isinstance(r, StatusResult) and not r.saved and r.check.retractionNature == "none_found"
    assert history(db) == before


def test_op12_unit_21_single_flight(tmp_path: Path) -> None:
    """OP12-UNIT-21 two checks of one DOI at once share one call to each host and get the same result."""
    gate = threading.Event()
    inner = Router([oa(False)], [cr()])

    def slow(url: str):
        gate.wait(5)
        return inner(url)

    checker, _ = make(tmp_path, slow)
    results: list = []
    threads = [threading.Thread(target=lambda: results.append(checker.check(DOI, new_run_id()))) for _ in range(2)]
    for t in threads:
        t.start()
    time.sleep(0.2)
    gate.set()
    for t in threads:
        t.join(5)
    assert len(inner.urls) == 2 and len(results) == 2 and results[0] == results[1]


def test_op12_unit_22_latest_is_by_checked_at(tmp_path: Path) -> None:
    """OP12-UNIT-22 a row that arrives late with an older checkedAt never becomes the latest."""
    clock = Clock(NOW + 10)
    checker, db = make(tmp_path, Router([oa(True), oa(False)], [cr()]), now=clock)
    checker.check(DOI, new_run_id())
    clock.t = NOW + 5
    checker.check(DOI, new_run_id())
    latest = ck.latest(db, DOI)
    assert latest is not None and latest.retractionNature == "retraction" and latest.checkedAt == ck.iso(NOW + 10)


def test_op12_unit_24_retry_after_and_crossref_pace(tmp_path: Path) -> None:
    """OP12-UNIT-24 a 429 with Retry-After is honoured (http.fetch); Crossref calls are spaced ≥ 0.2 s (5 per second)."""
    waits: list[float] = []
    answers = iter([oh.Answer(429, "application/json", b"", 2.0), oa(False)])
    _, attempts = oh.fetch(st_.openalex_url(DOI), once=lambda _: next(answers), sleep=waits.append)
    assert attempts == 2 and waits == [2.0]

    now = [100.0]
    slept: list[float] = []

    def sleep(s: float) -> None:
        slept.append(s)
        now[0] += s

    db = tmp_path / "b.sqlite3"
    migrate(db)
    router = Router([lambda d: oa(False, d)], [lambda d: cr(doi=d)])
    checker = ck.StatusChecker(db, fetch=router, now=lambda: NOW, sleep=sleep, clock=lambda: now[0])
    for doi in ("10.1/a", "10.1/b", "10.1/c"):
        checker.check(doi, new_run_id())
    assert slept == [pytest.approx(ck.CROSSREF_GAP_S)] * 2


def test_op12_unit_25_changed_since_last_check(tmp_path: Path) -> None:
    """OP12-UNIT-25 none_found earlier, retracted now → changedSince = the earlier check's time; not again after."""
    clock = Clock()
    checker, _ = make(tmp_path, Router([oa(False), oa(True)], [cr()]), now=clock)
    first = checker.check(DOI, new_run_id())
    clock.t += 86_400
    second = checker.check(DOI, new_run_id())
    clock.t += 86_400
    third = checker.check(DOI, new_run_id())
    assert isinstance(first, StatusResult) and isinstance(second, StatusResult) and isinstance(third, StatusResult)
    assert first.changedSince is None
    assert second.check.retractionNature == "retraction" and second.changedSince == ck.iso(NOW)
    assert third.changedSince is None


def test_op12_mig_01_other_schema_rows_are_ignored(tmp_path: Path) -> None:
    """OP12-MIG-01 a stored row from another schema version, or one that does not parse, is not a previous check."""
    checker, db = make(tmp_path, Router(["TIMEOUT"], ["TIMEOUT"]))
    good = decided(oa(True), cr()).check.model_dump()
    with connect(db) as c:
        for body in ({**good, "schemaVersion": 0}, {**good, "retractionNature": "not_retracted"}, "garbage"):
            c.execute(
                "INSERT INTO status_checks (doi, checked_at, body) VALUES (?, ?, ?)",
                (DOI, AT, body if isinstance(body, str) else json.dumps(body)),
            )
    assert ck.latest(db, DOI) is None
    assert checker.check(DOI, new_run_id()) == "UPSTREAM_DOWN"


def test_op12_obs_01_log_entry(tmp_path: Path) -> None:
    """OP12-OBS-01 one log row per check: runId, duration, which sources answered, notices, conflicts; no DOI."""
    checker, db = make(tmp_path, Router([oa(True)], [cr(upd("reinstatement", "2012-01-01"))]))
    run_id = new_run_id()
    checker.check(DOI, run_id)
    entry = next(e for e in recent(db, 5) if e.op == "OP12.check")
    assert entry.run_id == run_id and entry.outcome == "ok" and entry.duration_ms >= 0
    assert entry.sizes == {
        "openalex_ok": 1,
        "crossref_ok": 1,
        "notices": 2,
        "source_conflict": 1,
        "stale": 0,
        "saved": 1,
    }
    assert DOI not in entry.model_dump_json()


# ---- endpoint ----


def test_op12_sec_01_endpoint(settings: Settings, token: str) -> None:
    """OP12-SEC-01 GET /api/v1/status-check: token required, DOI validated, both hosts asked with the DOI only."""
    router = Router([recorded("wakefield.oa")], [recorded("wakefield.cr")])
    client = TestClient(create_app(settings, fetch=router), base_url=BASE)
    headers = {"Origin": EXT_ORIGIN, "X-BVG-Token": token}
    assert client.get(f"/api/v1/status-check?doi={WAKEFIELD}", headers={"Origin": EXT_ORIGIN}).status_code == 401
    assert client.get("/api/v1/status-check?doi=not-a-doi", headers=headers).status_code == 400
    r = client.get("/api/v1/status-check", params={"doi": WAKEFIELD}, headers=headers)
    assert r.status_code == 200
    body = StatusResult.model_validate(r.json())
    assert body.check.retractionNature == "retraction" and body.check.completeness == "both_sources"
    assert sorted(urllib.parse.urlsplit(u).netloc for u in router.urls) == ["api.crossref.org", "api.openalex.org"]
    assert all(WAKEFIELD in urllib.parse.unquote(u) for u in router.urls)


def test_op12_res_03_endpoint_says_unavailable(settings: Settings, token: str) -> None:
    """OP12-RES-03 both hosts down and nothing saved → 503 UPSTREAM_DOWN, never a clean-looking answer."""
    client = TestClient(create_app(settings, fetch=Router(["NETWORK"], ["NETWORK"])), base_url=BASE)
    r = client.get(f"/api/v1/status-check?doi={DOI}", headers={"Origin": EXT_ORIGIN, "X-BVG-Token": token})
    assert (r.status_code, r.json()) == (503, {"error": "UPSTREAM_DOWN"})


# ---- consumer contract ----


def _examples() -> dict[str, dict]:
    """One StatusResult per nature, from recorded answers where the spike has one."""
    cases = {
        "none_found": (recorded("plos.oa"), recorded("plos.cr"), PLOS),
        "retraction": (recorded("wakefield.oa"), recorded("wakefield.cr"), WAKEFIELD),
        "withdrawal": (oa(False), cr(upd("withdrawal", "2019-05-01", doi=DOI)), DOI),
        "expression_of_concern": (recorded("eoc.oa"), recorded("eoc.cr"), EOC),
        "unclassified": (oa(False), cr(upd("err", "2020-01-01")), DOI),
        "reinstatement": (
            oa(True),
            cr(upd("retraction", "2010-01-01", "retraction-watch"), upd("reinstatement", "2012-06-01")),
            DOI,
        ),
        "correction": (oa(False), cr(upd("correction", "2019-01-01")), DOI),
        "notice": (recorded("wakefield-notice.oa"), recorded("wakefield-notice.cr"), NOTICE),
        "preprint": (recorded("biorxiv.oa"), recorded("biorxiv.cr"), BIORXIV),
        "replaced": (
            oa(True),
            cr(upd("retraction", "2020-01-01"), upd("new_version", "2020-02-01", doi="10.9/new")),
            DOI,
        ),
    }
    out = {}
    for name, (a, b, doi) in cases.items():
        check = decided(a, b, doi).check
        out[name] = StatusResult(check=check, stale=False, saved=True, changedSince=None).model_dump(mode="json")
    out["changed"] = {**out["retraction"], "changedSince": "2026-11-01T09:00:00.000Z"}
    out["stale"] = {**out["none_found"], "stale": True}
    return out


def test_op12_con_01_consumer_snapshot() -> None:
    """OP12-CON-01 one answer per nature, shared with the extension's contract tests (extension/fixtures/backend/
    status-checks.json). Set BIOVIDGEN_UPDATE_SNAPSHOTS=1 to rewrite it after a deliberate change."""
    examples = _examples()
    assert {c["check"]["retractionNature"] for c in examples.values()} >= set(RANK)
    if os.environ.get("BIOVIDGEN_UPDATE_SNAPSHOTS") == "1":
        SNAPSHOT.write_text(json.dumps(examples, indent=1, ensure_ascii=False) + "\n", "utf-8")
    assert json.loads(SNAPSHOT.read_text("utf-8")) == examples


def test_op12_unit_20_rows_only_through_the_checker(tmp_path: Path) -> None:
    """OP12-UNIT-20 rule 4: status_checks is written only in scholarly/check.py."""
    src = Path(__file__).parents[1] / "src" / "biovidgen"
    writers = [
        p.relative_to(src).as_posix()
        for p in src.rglob("*.py")
        if re.search(r"(INSERT|DELETE)[^\"']*status_checks", p.read_text("utf-8"))
    ]
    assert writers == ["scholarly/check.py"]


def test_op12_kpi_04_preprint_rule_on_a_crossref_sample() -> None:
    """OP12-KPI-04 the DOI-pattern rule alone: recall ≥ 95 % on 234 bioRxiv / medRxiv / openRxiv preprints, precision
    ≥ 98 % against 100 Genome Research and Genes & Development articles (fixture kpi04-dois.json, Crossref 2026-12-05).
    In use Crossref's posted-content type is also asked, so this is the floor."""
    sample = json.loads((FIX / "kpi04-dois.json").read_text("utf-8"))
    preprints, journals = sample["preprints"], sample["journal_articles"]
    assert len(preprints) >= 200 and len(journals) >= 100
    hits = sum(is_preprint_doi(d) for d in preprints)
    false = [d for d in journals if is_preprint_doi(d)]
    print(f"OP12-KPI-04 recall {hits}/{len(preprints)}, false on journals {len(false)}/{len(journals)}")
    assert hits / len(preprints) >= 0.95
    assert hits / (hits + len(false)) >= 0.98 and not false
