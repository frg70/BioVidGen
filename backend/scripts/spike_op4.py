"""OP4 spike H1/H2 (dev only, live network). How often does a publisher page, read the way the extension reads it,
give usable sections, and do the section boundaries match the paper's own structure?

  uv run python scripts/spike_op4.py pick <dir outside the repo> [--per-journal 10]
  (cd ../extension && npx tsx scripts/spike-op4.ts <dir>)
  uv run python scripts/spike_op4.py score <dir>

`pick` takes open-access research articles from five publishers that are also in PMC, and saves each one's JATS
from Europe PMC as ground truth. `spike-op4.ts` opens each paper on its publisher's site (through doi.org) and on
PMC in headless Chromium and runs the extension's reader. `score` segments those blocks with OP4's segmenter.

H1: share of pages whose DOM text is usable (methods and results ≥ 300 characters each). Target ≥ 70%.
H2: boundary accuracy. For each IMRaD section the JATS has (≥ 200 characters), the DOM section must hold the JATS
section's first and last paragraph and nothing of the next section's first paragraph. Target ≥ 85%.
Paragraphs are compared on their letters only (case folded), so citation brackets and spacing do not count.
"""

import argparse
import json
import sys
import time
import unicodedata
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from practice_kg import EPMC, get, to_article_text

from biovidgen.text.contracts import TextBlocks
from biovidgen.text.segment import segment

JOURNALS = {
    "plos": "PLoS One",
    "frontiers": "Front Public Health",
    "mdpi": "Nutrients",
    "bmc": "BMC Public Health",
    "springer": "Sci Rep",
}
FILTER = ' AND OPEN_ACCESS:y AND HAS_FT:y AND PUB_TYPE:"research-article" AND PUB_YEAR:2024'
TOPIC = " AND (adherence OR diabetes OR hypertension OR depression OR obesity OR infection)"
IMRAD = ("introduction", "methods", "results", "discussion", "conclusions")
PROBE = 40  # letters compared at each boundary


def letters(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", text).casefold() if c.isalpha())


def fetch(url: str) -> bytes:
    """Europe PMC answers 503 now and then: three tries with backoff."""
    for wait in (5, 20, 60):
        try:
            return get(url)
        except OSError as e:
            print("retry in", wait, "s:", str(e)[:80])
            time.sleep(wait)
    return get(url)


def pick(out: Path, per_journal: int) -> None:
    """Resumable: JATS already saved is reused, and the sample is saved after each publisher."""
    (out / "jats").mkdir(parents=True, exist_ok=True)
    path = out / "sample.json"
    sample = json.loads(path.read_text("utf-8")) if path.exists() else []
    for publisher, journal in JOURNALS.items():
        kept = sum(1 for x in sample if x["publisher"] == publisher)
        if kept >= per_journal:
            continue
        q = f'JOURNAL:"{journal}"' + TOPIC + FILTER
        params = {"query": q, "format": "json", "resultType": "lite", "pageSize": str(per_journal * 2)}
        hits = json.loads(fetch(f"{EPMC}/search?{urllib.parse.urlencode(params)}"))["resultList"]["result"]
        have = {x["pmcid"] for x in sample}
        for hit in hits:
            if kept == per_journal:
                break
            pmcid, doi = hit.get("pmcid"), (hit.get("doi") or "").lower()
            if not pmcid or not doi or pmcid in have:
                continue
            jats = out / "jats" / f"{pmcid}.xml"
            if not jats.exists():
                try:
                    jats.write_bytes(fetch(f"{EPMC}/{pmcid}/fullTextXML"))
                except OSError as e:
                    print(pmcid, "no JATS", e)
                    continue
            sample.append({"doi": doi, "pmcid": pmcid, "publisher": publisher})
            kept += 1
        path.write_text(json.dumps(sample, indent=1), "utf-8")
        print(publisher, kept, flush=True)


def paragraphs(text: str) -> list[str]:
    return [p for p in text.split("\n") if len(letters(p)) >= PROBE]


def boundaries(truth: dict, dom: dict) -> list[tuple[str, bool, str]]:
    """(section, correct, why) for each IMRaD section the JATS has."""
    got = []
    present = [n for n in IMRAD if n in truth and len(truth[n]["text"]) >= 200 and paragraphs(truth[n]["text"])]
    for i, name in enumerate(present):
        paras = paragraphs(truth[name]["text"])
        mine = letters(dom[name]["text"]) if name in dom else ""
        if not mine:
            got.append((name, False, "missing"))
            continue
        first, last = letters(paras[0])[:PROBE], letters(paras[-1])[-PROBE:]
        nxt = present[i + 1] if i + 1 < len(present) else None
        leak = nxt is not None and letters(paragraphs(truth[nxt]["text"])[0])[:PROBE] in mine
        ok = first in mine and last in mine and not leak
        why = (
            "ok"
            if ok
            else ",".join(
                w for w, bad in (("start", first not in mine), ("end", last not in mine), ("leak", leak)) if bad
            )
        )
        got.append((name, ok, why))
    return got


def score(out: Path) -> None:
    sample = json.loads((out / "sample.json").read_text("utf-8"))
    rows = []
    for paper in sample:
        truth = to_article_text((out / "jats" / f"{paper['pmcid']}.xml").read_bytes(), paper["doi"])["sections"]
        for route in ("publisher", "pmc"):
            f = out / "dom" / f"{paper['pmcid']}-{route}.json"
            row = {"pmcid": paper["pmcid"], "publisher": paper["publisher"], "route": route}
            raw = json.loads(f.read_text("utf-8")) if f.exists() else {"error": "not run"}
            if raw.get("error") or not raw.get("text") or raw.get("status") != 200:
                why = raw.get("error") or (f"HTTP {raw.get('status')}" if raw.get("text") else "no text")
                rows.append(row | {"loaded": False, "why": str(why)[:120]})
                continue  # an error page (e.g. a bot block's 403) is not the article
            page = TextBlocks.model_validate({"doi": paper["doi"], **raw["text"]})
            art = segment(page)
            dom = {k: v.model_dump() for k, v in art.sections.items()}
            checks = boundaries(truth, dom)
            rows.append(row | {
                "loaded": True, "status": raw.get("status"), "ms": round(raw.get("ms", 0)), "nodes": raw.get("nodes"),
                "blocks": len(page.blocks), "source": art.source, "usable": art.usable,
                "sections": {k: len(v["text"]) for k, v in dom.items()}, "checks": checks,
            })  # fmt: skip
    (out / "report.json").write_text(json.dumps(rows, indent=1), "utf-8")
    (out / "report.md").write_text(report(rows), "utf-8")
    print(report(rows))


def report(rows: list[dict]) -> str:
    lines = ["# OP4 spike H1/H2", ""]
    for route in ("publisher", "pmc"):
        mine = [r for r in rows if r["route"] == route]
        loaded = [r for r in mine if r["loaded"]]
        usable = [r for r in loaded if r["usable"]]
        checks = [c for r in loaded for c in r["checks"]]
        good = [c for c in checks if c[1]]
        ms = sorted(r["ms"] for r in loaded)
        p95 = ms[max(0, round(0.95 * len(ms)) - 1)] if ms else 0
        lines += [
            f"## {route}",
            f"- pages {len(mine)}, loaded with text {len(loaded)}",
            f"- H1 usable {len(usable)}/{len(mine)} = {100 * len(usable) / max(1, len(mine)):.0f}% of pages "
            f"({100 * len(usable) / max(1, len(loaded)):.0f}% of loaded)",
            f"- H2 boundaries {len(good)}/{len(checks)} = {100 * len(good) / max(1, len(checks)):.0f}%",
            f"- reader ms p95 {p95}",
            "",
            "| publisher | loaded | usable | boundaries ok | misses |",
            "|---|---|---|---|---|",
        ]
        for pub in JOURNALS:
            rs = [r for r in mine if r["publisher"] == pub]
            ld = [r for r in rs if r["loaded"]]
            cs = [c for r in ld for c in r["checks"]]
            miss = sorted({f"{c[0]}:{c[2]}" for c in cs if not c[1]})
            fails = sorted({r["why"][:40] for r in rs if not r["loaded"]})
            lines.append(
                f"| {pub} | {len(ld)}/{len(rs)} | {sum(r['usable'] for r in ld)} | {sum(c[1] for c in cs)}/{len(cs)} | "
                f"{'; '.join(miss[:6] + fails[:2])} |"
            )
        lines.append("")
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["pick", "score"])
    ap.add_argument("dir", type=Path)
    ap.add_argument("--per-journal", type=int, default=10)
    a = ap.parse_args()
    if a.dir.resolve().is_relative_to(Path(__file__).resolve().parents[2]):
        print("refusing to write inside the repo (fixtures rule)")
        return 2
    pick(a.dir, a.per_journal) if a.cmd == "pick" else score(a.dir)
    return 0


if __name__ == "__main__":
    sys.exit(main())
