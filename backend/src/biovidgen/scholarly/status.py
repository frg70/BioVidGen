"""OP12 decide (plan §4 and §8, delta D38): an OpenAlex and a Crossref answer → StatusCheck. Pure functions.

Crossref's typed notices say what happened; OpenAlex's `is_retracted` is a bare flag. The flag adds a retraction
unless Crossref lists an expression of concern or a correction, which the flag is taken to stand for (plan §4,
"any"). A reinstatement cancels the retraction-class notices dated before it. Wording lives in the extension.
"""

import json
import re
import urllib.parse
from dataclasses import dataclass
from importlib.resources import files

from .contracts import (
    STATUS_SCHEMA_VERSION,
    Nature,
    Notice,
    NoticeNature,
    NoticeOf,
    SourceState,
    StatusCheck,
)
from .http import Answer, Failure
from .openalex import OPENALEX

CROSSREF = "https://api.crossref.org"

RANK: dict[Nature, int] = {
    "none_found": 0,
    "correction": 1,
    "reinstatement": 2,
    "unclassified": 3,
    "expression_of_concern": 4,
    "withdrawal": 5,
    "retraction": 6,
}
# Crossref update types (spike S3) → nature. Any other type is "unclassified": never silently nothing (OP12-UNIT-26).
CROSSREF_TYPES: dict[str, NoticeNature] = {
    "retraction": "retraction",
    "partial_retraction": "retraction",
    "withdrawal": "withdrawal",
    "removal": "withdrawal",
    "expression_of_concern": "expression_of_concern",
    "correction": "correction",
    "erratum": "correction",
    "corrigendum": "correction",
    "addendum": "correction",
    "clarification": "correction",
    "reinstatement": "reinstatement",  # [verify]: not seen in the spike
}
NEW_VERSION = frozenset({"new_version", "new_edition"})  # a note, not a status (OP12-UNIT-10)
RETRACTING = frozenset({"retraction", "withdrawal"})
EXPLAINS_FLAG = frozenset({"expression_of_concern", "correction"})
NOTICES_MAX = 50
TYPE_MAX = 60

PREPRINT_PATTERNS: list[dict] = json.loads(files(__package__).joinpath("preprint-patterns.json").read_text("utf-8"))[
    "patterns"
]
_PREPRINT = [re.compile(p["pattern"]) for p in PREPRINT_PATTERNS]
_DOI = re.compile(r"(?:https?://(?:dx\.)?doi\.org/)?(10\.\S{1,240})")
_DAY = re.compile(r"\d{4}-\d{2}-\d{2}")


def is_preprint_doi(doi: str) -> bool:
    return any(rx.match(doi) for rx in _PREPRINT)


def openalex_url(doi: str) -> str:
    """Only the DOI and the field list leave the machine (OP12-SEC-01). Single lookups are free."""
    return f"{OPENALEX}/works/doi:{urllib.parse.quote(doi, safe='/')}?select=doi,is_retracted"


def crossref_url(doi: str) -> str:
    return f"{CROSSREF}/works/{urllib.parse.quote(doi, safe='/')}"


def _doi(value: object) -> str | None:
    match = _DOI.fullmatch(value.strip().lower()) if isinstance(value, str) else None
    return match.group(1) if match else None


def _json(answer: Answer | Failure) -> dict | None:
    if not isinstance(answer, Answer) or answer.status != 200 or answer.content_type != "application/json":
        return None
    try:
        body = json.loads(answer.body)
    except ValueError:  # JSONDecodeError and UnicodeDecodeError
        return None
    return body if isinstance(body, dict) else None


@dataclass(frozen=True)
class OaView:
    doi: str | None  # the DOI OpenAlex answered with: another record when it differs from the one asked (D37)
    retracted: bool


@dataclass(frozen=True)
class CrUpdate:
    kind: str | None  # lower case; None when Crossref gave no usable type
    doi: str | None
    date: str | None
    source: str


@dataclass(frozen=True)
class CrView:
    doi: str | None
    type: str | None
    updated_by: tuple[CrUpdate, ...]
    update_to: tuple[CrUpdate, ...]
    preprint_of: str | None


def parse_openalex(answer: Answer | Failure) -> OaView | None:
    """None: no usable answer (failure, 404, not JSON, a field of the wrong type)."""
    body = _json(answer)
    if body is None or not isinstance(body.get("is_retracted"), bool):
        return None
    return OaView(doi=_doi(body.get("doi")), retracted=body["is_retracted"])


def _day(updated: object) -> str | None:
    if not isinstance(updated, dict):
        return None
    stamp = updated.get("date-time")
    if isinstance(stamp, str) and _DAY.match(stamp):
        return stamp[:10]
    parts = updated.get("date-parts")
    first = parts[0] if isinstance(parts, list) and parts and isinstance(parts[0], list) else None
    if first and len(first) == 3 and all(isinstance(x, int) and not isinstance(x, bool) for x in first):
        day = f"{first[0]:04d}-{first[1]:02d}-{first[2]:02d}"
        return day if _DAY.fullmatch(day) else None
    return None


def _update(item: object) -> CrUpdate | None:
    """One `updated-by` / `update-to` item. A dict with no usable type still counts, as an unclassified notice."""
    if not isinstance(item, dict):
        return None
    kind = item.get("type")
    kind = (kind.strip().lower()[:TYPE_MAX] or None) if isinstance(kind, str) else None
    source = item.get("source")
    return CrUpdate(
        kind=kind,
        doi=_doi(item.get("DOI")),
        date=_day(item.get("updated")),
        source=source if source in ("publisher", "retraction-watch") else "crossref",
    )


def parse_crossref(answer: Answer | Failure) -> CrView | None:
    """None: no usable answer. The lists must be lists; their odd items are dealt with one by one (OP12-FUZZ-01)."""
    body = _json(answer)
    message = body.get("message") if body else None
    if not isinstance(message, dict):
        return None
    by, to = message.get("updated-by", []), message.get("update-to", [])
    relation = message.get("relation", {})
    kind = message.get("type")
    if not (isinstance(by, list) and isinstance(to, list) and isinstance(relation, dict)):
        return None
    if kind is not None and not isinstance(kind, str):
        return None
    preprint_of = relation.get("is-preprint-of")
    first = preprint_of[0] if isinstance(preprint_of, list) and preprint_of else None
    return CrView(
        doi=_doi(message.get("DOI")),
        type=kind,
        updated_by=tuple(u for u in map(_update, by) if u is not None),
        update_to=tuple(u for u in map(_update, to) if u is not None),
        preprint_of=_doi(first.get("id")) if isinstance(first, dict) else None,
    )


def _nature(kind: str | None) -> NoticeNature:
    return CROSSREF_TYPES.get(kind or "", "unclassified")


def precedence(notices: list[Notice]) -> Nature:
    """retraction > withdrawal > EoC > unclassified > reinstatement > correction; a reinstatement cancels the
    retraction-class notices dated before it (an undated one counts as before)."""
    reinstated = [n.date for n in notices if n.nature == "reinstatement"]
    latest = max((d for d in reinstated if d), default=None)

    def cancelled(n: Notice) -> bool:
        if not reinstated or n.nature not in RETRACTING:
            return False
        return n.date is None or (latest is not None and n.date < latest)

    return max((n.nature for n in notices if not cancelled(n)), key=RANK.__getitem__, default="none_found")


@dataclass(frozen=True)
class Decision:
    check: StatusCheck
    conflict: bool  # OpenAlex flags it, the result is not a retraction or withdrawal: logged as SOURCE_CONFLICT


def decide(doi: str, oa: OaView | None, cr: CrView | None, checked_at: str) -> Decision | None:
    """None when neither source answered about this DOI."""
    oa_ok = oa is not None and oa.doi == doi
    cr_ok = cr is not None and cr.doi == doi
    if not (oa_ok or cr_ok):
        return None
    updated_by = cr.updated_by if cr is not None and cr_ok else ()
    update_to = cr.update_to if cr is not None and cr_ok else ()

    notices_of = (u for u in update_to if u.doi and u.doi != doi and u.kind not in NEW_VERSION)
    notice_of = next((NoticeOf(doi=u.doi, nature=_nature(u.kind)) for u in notices_of if u.doi), None)
    new_version = next((u.doi for u in updated_by if u.kind in NEW_VERSION and u.doi), None)
    found = {
        Notice(nature=_nature(u.kind), crossrefType=u.kind, date=u.date, source=u.source, noticeDoi=u.doi)  # type: ignore[arg-type]
        for u in updated_by
        if u.kind not in NEW_VERSION
    }
    # OpenAlex flags retraction notices themselves, so on a notice the flag says nothing about this page (UNIT-12).
    flag = oa is not None and oa_ok and oa.retracted and notice_of is None
    if flag and not any(n.nature in EXPLAINS_FLAG for n in found):
        found.add(Notice(nature="retraction", crossrefType=None, date=None, source="openalex", noticeDoi=None))
    notices = sorted(
        found, key=lambda n: (-RANK[n.nature], n.date or "", n.source, n.noticeDoi or "", n.crossrefType or "")
    )
    nature = precedence(notices)

    preprint = is_preprint_doi(doi) or (cr is not None and cr_ok and cr.type == "posted-content")
    other_record = oa.doi if oa is not None and oa.doi and oa.doi != doi else None
    published = ((cr.preprint_of if cr is not None and cr_ok else None) or other_record) if preprint else None
    completeness = "both_sources" if oa_ok and cr_ok else "openalex_only" if oa_ok else "crossref_only"
    check = StatusCheck(
        doi=doi,
        checkedAt=checked_at,
        retractionNature=nature,
        notices=notices[:NOTICES_MAX],
        isPreprint=preprint,
        publishedVersionDoi=published,
        newVersionDoi=new_version,
        noticeOf=notice_of,
        sources=[SourceState(name="openalex", ok=oa_ok), SourceState(name="crossref", ok=cr_ok)],
        completeness=completeness,
        schemaVersion=STATUS_SCHEMA_VERSION,
    )
    return Decision(check=check, conflict=flag and nature not in RETRACTING)
