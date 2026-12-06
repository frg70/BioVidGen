"""Article v1 (OP3 plan §5 with deltas D3 and D36). The extension mirrors it in src/contracts/article.ts.

Semantics: `[]` means "asked, none found" and `coverage` says so; `null` means the source gave no value.
"""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

ARTICLE_SCHEMA_VERSION = 2  # 2: matchedDoi (D37). Stored v1 rows read as misses and are fetched again.

Short = Annotated[str, Field(min_length=1, max_length=500)]
Long = Annotated[str, Field(min_length=1, max_length=2000)]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class Author(_Strict):
    name: Short
    orcid: Annotated[str, Field(pattern=r"^\d{4}-\d{4}-\d{4}-\d{3}[\dX]$")] | None


class Keyword(_Strict):
    term: Short
    source: Literal["openalex_keyword", "openalex_topic"]
    score: float | None


class Topic(_Strict):
    name: Short
    field: Short | None


class Coverage(_Strict):
    authors: Literal["found", "none_found"]
    keywords: Literal["found", "none_found"]


class Article(_Strict):
    doi: Annotated[str, Field(max_length=256)]
    # The DOI OpenAlex answered with, when it is not `doi`. OpenAlex answers about a third of bioRxiv DOIs with
    # the published article (S3 spike), so every field below then describes that work, not the one asked for.
    matchedDoi: Annotated[str, Field(max_length=256)] | None
    openalexId: Annotated[str, Field(pattern=r"^W\d{1,12}$")] | None
    pmid: Annotated[str, Field(pattern=r"^\d{1,9}$")] | None
    pmcid: Annotated[str, Field(pattern=r"^PMC\d{1,9}$")] | None
    title: Long | None
    journal: Short | None
    year: int | None
    authors: list[Author]
    keywords: Annotated[list[Keyword], Field(max_length=15)]
    primaryTopic: Topic | None
    type: Short | None
    abstract: Annotated[str, Field(min_length=1, max_length=50_000)] | None
    oaUrl: Annotated[str, Field(max_length=2048, pattern=r"^https?://")] | None
    isOA: bool | None
    coverage: Coverage
    fetchedAt: str
    schemaVersion: Literal[2]


class Resolved(_Strict):
    """What the endpoint answers. `stale`: OpenAlex could not be reached, so this is the last copy.
    `saved`: false when storing failed; the article is still correct, it just is not cached."""

    article: Article
    stale: bool
    saved: bool


# ---- OP12 StatusCheck v1 (plan §5 with delta D38). The extension mirrors it in src/contracts/status-check.ts. ----

STATUS_SCHEMA_VERSION = 1

# No "not_retracted" member, by design (rule 6): "none_found" means only that the sources named found nothing.
Nature = Literal[
    "none_found", "retraction", "withdrawal", "expression_of_concern", "unclassified", "reinstatement", "correction"
]
NoticeNature = Literal[
    "retraction", "withdrawal", "expression_of_concern", "unclassified", "reinstatement", "correction"
]
Doi = Annotated[str, Field(min_length=1, max_length=256)]
Day = Annotated[str, Field(pattern=r"^\d{4}-\d{2}-\d{2}$")]


class Notice(_Strict):
    nature: NoticeNature
    crossrefType: Annotated[str, Field(min_length=1, max_length=60)] | None  # as Crossref wrote it; null from OpenAlex
    date: Day | None
    source: Literal["publisher", "retraction-watch", "crossref", "openalex"]  # "crossref": any other Crossref source
    noticeDoi: Doi | None


class NoticeOf(_Strict):
    """This work is itself a notice (Crossref `update-to`): of what, and what kind (OP12-UNIT-12)."""

    doi: Doi
    nature: NoticeNature


class SourceState(_Strict):
    """ok: the source answered about this very DOI. A failure, a 404 or an answer about another record is not ok."""

    name: Literal["openalex", "crossref"]
    ok: bool


class StatusCheck(_Strict):
    doi: Doi
    checkedAt: str
    retractionNature: Nature
    notices: Annotated[list[Notice], Field(max_length=50)]
    isPreprint: bool
    publishedVersionDoi: Doi | None
    newVersionDoi: Doi | None  # a Crossref new_version notice: "retraction and replacement" (OP12-UNIT-10)
    noticeOf: NoticeOf | None
    sources: Annotated[list[SourceState], Field(min_length=2, max_length=2)]  # both, always; `ok` says which answered
    completeness: Literal["both_sources", "openalex_only", "crossref_only"]
    schemaVersion: Literal[1]


class StatusResult(_Strict):
    """What the endpoint answers. `stale`: this check could not be repeated (or lost a source and would have shown
    less), so it is the last good one. `changedSince`: the previous check's time, when severity has risen since."""

    check: StatusCheck
    stale: bool
    saved: bool
    changedSince: str | None
