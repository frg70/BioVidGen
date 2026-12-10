"""OP12 Check status, panel path (P0, delta D38): both sources in parallel, append-only history, log.
The only writer of `status_checks` (rule 4). The list path (batching, budget, badges) is P1.

The panel re-checks on every open; nothing here is a cache. History keeps the last HISTORY checks per DOI, so a
later check can say what changed (UNIT-25) and a check that lost a source never shows less than before (RES-05).
"""

import sqlite3
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Literal

from pydantic import ValidationError

from ..db import connect
from ..log import LogEntry, append
from . import http
from .contracts import StatusCheck, StatusResult
from .flight import SingleFlight
from .resolve import Fetch
from .resolve import _iso as iso
from .status import RANK, crossref_url, decide, openalex_url, parse_crossref, parse_openalex

CheckCode = Literal["UPSTREAM_DOWN"]

HISTORY = 5
CROSSREF_GAP_S = 0.2  # Crossref's public pool: 5 requests per second
TRIM_SQL = (
    "DELETE FROM status_checks WHERE doi = ? AND seq NOT IN "
    "(SELECT seq FROM status_checks WHERE doi = ? ORDER BY checked_at DESC, seq DESC LIMIT ?)"
)

__all__ = ["CROSSREF_GAP_S", "HISTORY", "CheckCode", "StatusChecker", "iso", "latest"]


def latest(db: Path, doi: str) -> StatusCheck | None:
    """The newest check by checkedAt (UNIT-22). Rows from another schema, or that do not parse, are skipped (MIG-01)."""
    with connect(db) as c:
        rows = c.execute(
            "SELECT body FROM status_checks WHERE doi = ? ORDER BY checked_at DESC, seq DESC", (doi,)
        ).fetchall()
    for (body,) in rows:
        try:
            return StatusCheck.model_validate_json(body)
        except ValidationError:
            continue
    return None


class StatusChecker:
    def __init__(
        self,
        db: Path,
        fetch: Fetch = http.fetch,
        now: Callable[[], float] = time.time,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._db = db
        self._fetch = fetch
        self._now = now
        self._sleep = sleep
        self._clock = clock
        self._flight: SingleFlight[tuple[StatusResult | CheckCode, dict[str, int]]] = SingleFlight()
        self._pace = threading.Lock()
        self._last_crossref = float("-inf")

    def check(self, doi: str, run_id: str) -> StatusResult | CheckCode:
        start = time.perf_counter()
        result, sizes = self._flight.run(doi, lambda: self._check(doi))
        append(
            self._db,
            LogEntry(
                at=iso(self._now()),
                run_id=run_id,
                op="OP12.check",
                duration_ms=int((time.perf_counter() - start) * 1000),
                outcome="error" if isinstance(result, str) else "ok",
                error_code=result if isinstance(result, str) else None,
                sizes=sizes,
            ),
        )
        return result

    def _crossref(self, doi: str) -> http.Answer | http.Failure:
        # ponytail: one lock spaces every Crossref call; per-host token buckets if the list path (P1) needs bursts.
        with self._pace:
            wait = self._last_crossref + CROSSREF_GAP_S - self._clock()
            if wait > 0:
                self._sleep(wait)
            self._last_crossref = self._clock()
        return self._fetch(crossref_url(doi))[0]

    def _store(self, check: StatusCheck) -> bool:
        """Append and trim in one transaction (UNIT-20): a failure leaves the history as it was."""
        try:
            with connect(self._db) as c:
                c.execute(
                    "INSERT INTO status_checks (doi, checked_at, body) VALUES (?, ?, ?)",
                    (check.doi, check.checkedAt, check.model_dump_json()),
                )
                c.execute(TRIM_SQL, (check.doi, check.doi, HISTORY))
        except sqlite3.Error:
            return False
        return True

    def _check(self, doi: str) -> tuple[StatusResult | CheckCode, dict[str, int]]:
        # ponytail: a pool per check; one local user opens one paper at a time.
        with ThreadPoolExecutor(2) as pool:
            oa_answer = pool.submit(lambda: self._fetch(openalex_url(doi))[0])
            cr_answer = pool.submit(self._crossref, doi)
            oa, cr = parse_openalex(oa_answer.result()), parse_crossref(cr_answer.result())
        previous = latest(self._db, doi)
        decision = decide(doi, oa, cr, iso(self._now()))
        sizes = {"openalex_ok": 0, "crossref_ok": 0, "notices": 0, "source_conflict": 0, "stale": 0, "saved": 0}
        if decision is None:
            if previous is None:
                return "UPSTREAM_DOWN", sizes
            return StatusResult(check=previous, stale=True, saved=True, changedSince=None), {**sizes, "stale": 1}

        check = decision.check
        saved = self._store(check)
        sizes |= {
            "openalex_ok": int(check.sources[0].ok),
            "crossref_ok": int(check.sources[1].ok),
            "notices": len(check.notices),
            "source_conflict": int(decision.conflict),
            "saved": int(saved),
        }
        now_rank = RANK[check.retractionNature]
        if previous is not None and check.completeness != "both_sources" and RANK[previous.retractionNature] > now_rank:
            return StatusResult(check=previous, stale=True, saved=saved, changedSince=None), {**sizes, "stale": 1}
        rose = previous is not None and now_rank > RANK[previous.retractionNature]
        changed = previous.checkedAt if previous is not None and rose else None
        return StatusResult(check=check, stale=False, saved=saved, changedSince=changed), sizes
