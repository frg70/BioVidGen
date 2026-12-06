"""OP12 spike S3 (H1-H4): retraction, expression-of-concern and preprint signals in OpenAlex and Crossref.

Usage: uv run python scripts/spike_op12.py <retraction_watch.csv> <output dir outside the repo> [--seed 7]

The Retraction Watch CSV (gitlab.com/crossref/retraction-watch-data) states no licence: use it to measure, never
commit it or anything copied from it. Commit the numbers. Dev-time only, live network.
"""

import argparse
import concurrent.futures
import csv
import json
import random
import re
import statistics
import sys
import time
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from spike_op3 import get, sample

OPENALEX = "https://api.openalex.org/works/doi:"
CROSSREF = "https://api.crossref.org/"
PREPRINT_PATTERN = re.compile(r"^10\.1101/(\d{4}\.\d{2}\.\d{2}\.)?\d{6,}(v\d+)?$")  # OP12 plan §4
RETRACTING = {"retraction", "withdrawal", "removal", "partial_retraction"}


def rw_samples(path: Path, rng: random.Random) -> tuple[list[str], list[str], set[str]]:
    by_nature: dict[str, set[str]] = {}
    every: set[str] = set()
    with path.open(encoding="utf-8", errors="replace", newline="") as f:
        for row in csv.DictReader(f):
            doi = (row.get("OriginalPaperDOI") or "").strip().lower()
            if not doi.startswith("10."):
                continue
            every.add(doi)
            year = (row.get("OriginalPaperDate") or "").split(" ")[0].split("/")[-1]
            if "(HSC)" in (row.get("Subject") or "") and year.isdigit() and 2010 <= int(year) <= 2026:
                by_nature.setdefault(row.get("RetractionNature") or "", set()).add(doi)
    retracted = sorted(by_nature.get("Retraction", set()))
    eoc = sorted(by_nature.get("Expression of concern", set()) - by_nature.get("Retraction", set()))
    return rng.sample(retracted, 300), rng.sample(eoc, 100), every


def crossref_sample(path: str, n: int) -> list[str]:
    status, body, _ = get(f"{CROSSREF}{path}{'&' if '?' in path else '?'}sample={n}&select=DOI")
    return [i["DOI"].lower() for i in json.loads(body)["message"]["items"]] if status == 200 else []


def check(doi: str) -> dict:
    encoded = urllib.parse.quote(doi, safe="/")
    start = time.perf_counter()
    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        oa_f = pool.submit(get, f"{OPENALEX}{encoded}?select=doi,is_retracted,type")
        cr_f = pool.submit(get, f"{CROSSREF}works/{encoded}")
        (oa_status, oa_body, _), (cr_status, cr_body, _) = oa_f.result(), cr_f.result()
    seconds = time.perf_counter() - start
    oa = json.loads(oa_body) if oa_status == 200 else {}
    cr = json.loads(cr_body).get("message", {}) if cr_status == 200 else {}
    updates = cr.get("updated-by") or []
    relation = cr.get("relation") or {}
    return {
        "doi": doi,
        "oa_status": oa_status,
        "cr_status": cr_status,
        "oa_retracted": oa.get("is_retracted"),
        "oa_type": oa.get("type"),
        "cr_type": cr.get("type"),
        "cr_updates": sorted({u.get("type", "?") for u in updates}),
        "cr_sources": sorted({u.get("source", "?") for u in updates}),
        "cr_update_dois": sorted({(u.get("DOI") or "").lower() for u in updates}),
        "is_preprint_of": [r.get("id") for r in relation.get("is-preprint-of", [])][:1],
        "seconds": seconds,
    }


def run(dois: list[str]) -> list[dict]:
    rows = []
    for doi in dois:
        rows.append(check(doi))
        time.sleep(0.25)  # Crossref public pool: 5 requests per second
    return rows


def pct(hits: int, total: int) -> str:
    return f"{hits}/{total} = {100 * hits / total:.1f}%" if total else "0/0"


def wilson_low(hits: int, total: int, z: float = 1.96) -> float:
    if not total:
        return 0.0
    p = hits / total
    centre = p + z * z / (2 * total)
    margin = z * ((p * (1 - p) + z * z / (4 * total)) / total) ** 0.5
    return 100 * (centre - margin) / (1 + z * z / total)


def report(data: dict[str, list[dict]]) -> None:
    def cr_retracts(r: dict) -> bool:
        return bool(RETRACTING & set(r["cr_updates"]))

    def flagged(r: dict) -> bool:
        return bool(r["oa_retracted"]) or cr_retracts(r)

    ret = [r for r in data["retracted"] if r["oa_status"] == 200 or r["cr_status"] == 200]
    clean = data["clean"]
    eoc = data["eoc"]
    print(f"retracted sample: {len(data['retracted'])}, found in either source: {len(ret)}")
    for name, test in (
        ("OpenAlex is_retracted", lambda r: bool(r["oa_retracted"])),
        ("Crossref updated-by", cr_retracts),
        ("either", flagged),
    ):
        hits = sum(test(r) for r in ret)
        print(f"H1/H2 recall, {name}: {pct(hits, len(ret))} (Wilson low {wilson_low(hits, len(ret)):.1f}%)")
    fp = [r["doi"] for r in clean if flagged(r)]
    tp = sum(flagged(r) for r in ret)
    print(f"clean sample: {len(clean)}; flagged as retraction: {len(fp)} {fp[:5]}")
    print(f"H2 precision (retracted sample flags vs clean-sample flags): {pct(tp, tp + len(fp))}")
    print(
        f"EoC sample {len(eoc)}: Crossref says EoC {pct(sum('expression_of_concern' in r['cr_updates'] for r in eoc), len(eoc))}; "
        f"flagged as retraction {pct(sum(flagged(r) for r in eoc), len(eoc))}"
    )
    kinds: dict[str, int] = {}
    for r in ret + eoc:
        for k in r["cr_updates"]:
            kinds[k] = kinds.get(k, 0) + 1
    print(f"Crossref update types seen: {kinds}")
    sources: dict[str, int] = {}
    for r in ret:
        for s in r["cr_sources"]:
            sources[s] = sources.get(s, 0) + 1
    print(f"Crossref update sources on retracted: {sources}")
    h3 = data["h3"]
    print(f"H3 updated-by agrees with filter=updates: on {pct(sum(h3), len(h3))}")
    bio, cshl = data["biorxiv"], data["cshl"]
    for name, test in (
        ("pattern", lambda r: bool(PREPRINT_PATTERN.match(r["doi"]))),
        ("prefix 10.1101 only", lambda r: r["doi"].startswith("10.1101/")),
        ("OpenAlex type preprint", lambda r: r["oa_type"] == "preprint"),
        ("Crossref posted-content", lambda r: r["cr_type"] == "posted-content"),
    ):
        tp_ = sum(test(r) for r in bio)
        fp_ = sum(test(r) for r in cshl)
        print(
            f"H4 {name}: recall {pct(tp_, len(bio))}, false on CSHL journals {pct(fp_, len(cshl))}, precision {pct(tp_, tp_ + fp_)}"
        )
    print(f"preprints with is-preprint-of: {pct(sum(bool(r['is_preprint_of']) for r in bio), len(bio))}")
    every = [r["seconds"] for rows in data.values() if isinstance(rows, list) for r in rows if isinstance(r, dict)]
    print(
        f"panel check, both hosts: p50 {statistics.median(every):.3f} s, p95 {statistics.quantiles(every, n=20)[18]:.3f} s"
    )
    statuses = [
        r[k]
        for rows in data.values()
        if isinstance(rows, list)
        for r in rows
        if isinstance(r, dict)
        for k in ("oa_status", "cr_status")
    ]
    print(f"statuses other than 200/404: {[s for s in statuses if s not in (200, 404)]}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("csv", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--seed", type=int, default=7)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    cache = args.out / "rows.json"
    if cache.exists():
        report(json.loads(cache.read_text("utf-8")))
        return
    rng = random.Random(args.seed)  # noqa: S311 sampling, not secrets
    retracted, eoc, every = rw_samples(args.csv, rng)
    clean = [d for d in sample(25, args.seed) if d not in every][:300]
    biorxiv = crossref_sample("prefixes/10.1101/works?filter=type:posted-content", 100)
    cshl = crossref_sample("journals/1088-9051/works?filter=type:journal-article", 25)
    cshl += crossref_sample("journals/0890-9369/works?filter=type:journal-article", 25)
    print(
        f"samples: retracted {len(retracted)}, eoc {len(eoc)}, clean {len(clean)}, biorxiv {len(biorxiv)}, cshl {len(cshl)}",
        flush=True,
    )
    data: dict = {
        name: run(dois)
        for name, dois in (
            ("retracted", retracted),
            ("eoc", eoc),
            ("clean", clean),
            ("biorxiv", biorxiv),
            ("cshl", cshl),
        )
    }
    h3 = []
    for r in data["retracted"][:20]:
        status, body, _ = get(f"{CROSSREF}works?filter=updates:{urllib.parse.quote(r['doi'], safe='/')}&select=DOI")
        listed = sorted(i["DOI"].lower() for i in json.loads(body)["message"]["items"]) if status == 200 else None
        h3.append(listed == r["cr_update_dois"])
        time.sleep(0.25)
    data["h3"] = h3
    cache.write_text(json.dumps(data), "utf-8")
    report(data)


if __name__ == "__main__":
    main()
