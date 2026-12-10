"""KG1 landscape from OpenAlex, followed by identifiers only (rule 1): the paper's DOI, then W ids. Pure URL builders
and parsers; the call itself goes through scholarly.http (allowlist, deadline, size cap)."""

import json
import re
import urllib.parse
from dataclasses import dataclass

from ..scholarly.http import Answer, Failure

OPENALEX = "https://api.openalex.org"
RECORD_FIELDS = "id,doi,topics,referenced_works,related_works,cited_by_count"
WORK_FIELDS = "id,doi,display_name,publication_year"
CHUNK = 100  # OpenAlex OR filter limit
CITING = 10
TOPICS = 3
_W = re.compile(r"^https://openalex\.org/(W\d{1,12})$")
_ID = re.compile(r"^https://openalex\.org/(?:[a-z]+/)?([A-Za-z]?\d{1,12})$")


@dataclass(frozen=True)
class Level:
    id: str
    name: str


@dataclass(frozen=True)
class Topic:
    topic: Level
    subfield: Level
    field: Level
    domain: Level
    score: float


@dataclass(frozen=True)
class Record:
    id: str
    topics: list[Topic]
    referenced: list[str]
    related: list[str]


@dataclass(frozen=True)
class Work:
    id: str
    title: str
    doi: str | None
    year: int | None


def record_url(doi: str) -> str:
    return f"{OPENALEX}/works/doi:{urllib.parse.quote(doi, safe='/')}?select={RECORD_FIELDS}"


def works_url(ids: list[str]) -> str:
    assert all(re.fullmatch(r"W\d{1,12}", i) for i in ids) and 0 < len(ids) <= CHUNK
    return f"{OPENALEX}/works?filter=openalex:{'|'.join(ids)}&select={WORK_FIELDS}&per-page={CHUNK}"


def citing_url(work_id: str) -> str:
    assert re.fullmatch(r"W\d{1,12}", work_id)
    return f"{OPENALEX}/works?filter=cites:{work_id}&sort=cited_by_count:desc&select={WORK_FIELDS}&per-page={CITING}"


def _json(answer: Answer | Failure) -> dict | None:
    if not isinstance(answer, Answer) or answer.status != 200:
        return None
    try:
        body = json.loads(answer.body)
    except ValueError:
        return None
    return body if isinstance(body, dict) else None


def _doi(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    return value.removeprefix("https://doi.org/").lower() or None


def _wids(values: object) -> list[str]:
    if not isinstance(values, list):
        return []
    return [m.group(1) for v in values if isinstance(v, str) and (m := _W.match(v))]


def _level(value: object) -> Level | None:
    if not isinstance(value, dict) or not isinstance(value.get("display_name"), str):
        return None
    m = _ID.match(str(value.get("id", "")))
    return Level(id=m.group(1), name=value["display_name"]) if m else None


def parse_record(answer: Answer | Failure, doi: str) -> Record | None:
    """None when OpenAlex failed, answered malformed, or answered with another work (D37)."""
    body = _json(answer)
    if body is None or _doi(body.get("doi")) != doi.lower():
        return None
    wid = _W.match(str(body.get("id", "")))
    if not wid:
        return None
    topics = []
    for t in body.get("topics") or []:
        if not isinstance(t, dict):
            continue
        levels = [_level(t), _level(t.get("subfield")), _level(t.get("field")), _level(t.get("domain"))]
        score = t.get("score")
        if all(levels) and isinstance(score, int | float):
            topics.append(Topic(*levels, score=float(score)))  # type: ignore[arg-type]
    return Record(
        id=wid.group(1),
        topics=topics[:TOPICS],
        referenced=_wids(body.get("referenced_works")),
        related=_wids(body.get("related_works")),
    )


def parse_works(answer: Answer | Failure) -> list[Work] | None:
    body = _json(answer)
    if body is None or not isinstance(body.get("results"), list):
        return None
    works = []
    for r in body["results"]:
        if not isinstance(r, dict) or not (m := _W.match(str(r.get("id", "")))):
            continue
        title = r.get("display_name")
        year = r.get("publication_year")
        works.append(
            Work(
                id=m.group(1),
                title=title if isinstance(title, str) and title else m.group(1),
                doi=_doi(r.get("doi")),
                year=year if isinstance(year, int) else None,
            )
        )
    return works
