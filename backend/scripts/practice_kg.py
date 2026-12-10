"""KG1 practice set (dev only). Downloads CC-BY research articles from Europe PMC as JATS XML, turns each into an
ArticleText, builds the paper graph with live OpenAlex landscape calls and runs every criba question.

  uv run python scripts/practice_kg.py fetch <dir outside the repo> [--per-topic 1]
  uv run python scripts/practice_kg.py run <same dir>

Writes <dir>/<pmcid>.xml, <dir>/manifest.json, <dir>/report.json and <dir>/report.md. Never write into the repo:
the texts are CC-BY but the fixtures rule keeps full text out unless a gold-set decision says otherwise (Q7).
"""

import argparse
import hashlib
import json
import re
import sys
import tempfile
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

EPMC = "https://www.ebi.ac.uk/europepmc/webservices/rest"
UA = {"User-Agent": "BioVidGen-dev (practice set; https://github.com/frg70/BioVidGen)"}

# One query per kind of study a health-science student meets in a journal club. Topic words go to Europe PMC from
# this dev script only; the product never sends text to a scholarly API (rule 1).
TOPICS = {
    "rct": 'TITLE:"randomized controlled trial" AND (metformin OR "type 2 diabetes")',
    "cohort": 'TITLE:"cohort" AND hypertension',
    "case_control": 'TITLE:"case-control" AND (dengue OR tuberculosis)',
    "cross_sectional": 'TITLE:"cross-sectional" AND (obesity OR overweight) AND (Mexico OR Mexican)',
    "diagnostic": 'TITLE:"diagnostic accuracy" AND (tuberculosis OR "COVID-19")',
    "meta_analysis": 'TITLE:"meta-analysis" AND (preeclampsia OR "gestational diabetes")',
    "survival": 'TITLE:"survival" AND "breast cancer" AND (Kaplan OR Cox)',
    "mental_health": '(depression OR burnout) AND "medical students" AND TITLE:"cross-sectional"',
    "vaccine": 'TITLE:"vaccine" AND (effectiveness OR efficacy) AND "COVID-19" AND TITLE:"trial"',
    "antibiotic": '"antimicrobial resistance" AND TITLE:"prevalence"',
    "basic_science": '(mice OR "mouse model") AND (insulin OR inflammation) AND TITLE:"mechanism"',
    "qualitative": 'TITLE:"qualitative" AND (nurses OR physicians) AND Mexico',
}
FILTER = (
    ' AND OPEN_ACCESS:y AND LICENSE:"cc by" AND HAS_FT:y AND PUB_TYPE:"research-article" AND PUB_YEAR:[2015 TO 2025]'
)

# JATS section titles to ArticleText section names. ponytail: prefix match on lower-case titles; OP4's
# headings.json replaces this when it exists.
HEADINGS = [
    ("introduction", ("introduction", "background", "rationale")),
    ("methods", ("method", "materials and method", "patients and method", "study design", "experimental")),
    ("results", ("result", "findings")),
    ("discussion", ("discussion",)),
    ("conclusions", ("conclusion", "summary and conclusion")),
]
BACK = ("competing interest", "conflict", "declaration of interest", "disclosure", "funding", "declarations")


def get(url: str) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=90) as r:  # noqa: S310 (EPMC https only)
        return r.read()


def fetch(out: Path, per_topic: int) -> None:
    out.mkdir(parents=True, exist_ok=True)
    manifest = []
    for kind, q in TOPICS.items():
        params = {"query": q + FILTER, "format": "json", "resultType": "lite", "pageSize": "10"}
        try:
            hits = json.loads(get(f"{EPMC}/search?{urllib.parse.urlencode(params)}"))["resultList"]["result"]
        except OSError as e:  # Europe PMC answers 500 or times out on some queries; skip the topic
            print(f"{kind}: search failed: {e}", flush=True)
            continue
        taken = 0
        for h in hits:
            if taken == per_topic:
                break
            pmcid, doi = h.get("pmcid"), h.get("doi")
            if not pmcid or not doi:
                continue
            cached = out / f"{pmcid}.xml"
            try:
                xml = cached.read_bytes() if cached.exists() else get(f"{EPMC}/{pmcid}/fullTextXML")
            except OSError as e:
                print(f"{kind}: {pmcid} failed: {e}")
                continue
            lic = licence(xml)
            if lic is None:
                print(f"{kind}: {pmcid} skipped, not CC BY in its own XML")
                continue
            (out / f"{pmcid}.xml").write_bytes(xml)
            manifest.append({"kind": kind, "pmcid": pmcid, "doi": doi.lower(), "title": h.get("title"), "license": lic})
            print(f"{kind}: {pmcid} {doi} {h.get('title', '')[:80]}", flush=True)
            taken += 1
            time.sleep(0.3)
    (out / "manifest.json").write_text(json.dumps(manifest, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"{len(manifest)} papers in {out}")


def licence(xml: bytes) -> str | None:
    """The CC BY URL the article's own <license> states, or None. The search filter alone is not trusted."""
    for el in ET.fromstring(xml).iter():  # noqa: S314 (dev only, Europe PMC; see to_article_text)
        for v in el.attrib.values():
            if "creativecommons.org/licenses/by/" in v:
                return v
        if el.text and "creativecommons.org/licenses/by/" in el.text:
            return el.text.strip()
    return None


def _text(el: ET.Element) -> str:
    parts = []
    for node in el.iter():
        if node.tag in ("table-wrap", "fig", "xref") and node is not el:
            continue
        if node.tag == "p" or node.tag == "title":
            parts.append(" ".join("".join(node.itertext()).split()))
    return "\n".join(p for p in parts if p)


def to_article_text(xml: bytes, doi: str) -> dict[str, object]:
    # Dev only, Europe PMC XML. Python's expat does not fetch external entities and caps entity expansion
    # (3.7.1+), so stdlib ElementTree is enough here; never parse user-supplied XML in the product this way.
    root = ET.fromstring(xml)  # noqa: S314
    sections: dict[str, dict[str, object]] = {}
    abstract = root.find(".//front//abstract")
    if abstract is not None:
        sections["abstract"] = {"text": _text(abstract), "headingSeen": "Abstract", "mergedWith": None}
    body = root.find(".//body")
    back_texts = []
    for sec in (body.findall("sec") if body is not None else []) + root.findall(".//back/sec"):
        title = " ".join("".join(sec.findtext("title") or "").split())
        low = re.sub(r"^(?:\d+(?:\.\d+)*|[ivx]+)[.)]?\s+", "", title.lower())  # "2. Materials and Methods"
        name = next((n for n, keys in HEADINGS if any(low.startswith(k) for k in keys)), None)
        if name is None and any(k in low for k in BACK):
            back_texts.append(_text(sec))
            continue
        if name is None:
            continue
        if name in sections:
            sections[name]["text"] = f"{sections[name]['text']}\n{_text(sec)}"
        else:
            sections[name] = {"text": _text(sec), "headingSeen": title[:200], "mergedWith": None}
    for fn in root.findall(".//back//fn") + root.findall(".//back//notes"):
        t = " ".join("".join(fn.itertext()).split())
        if any(k in t.lower() for k in ("competing interest", "conflict of interest", "conflicts of interest")):
            back_texts.append(t)
    if back_texts and "conclusions" not in sections:
        sections["conclusions"] = {"text": "", "headingSeen": None, "mergedWith": None}
    if back_texts:
        # ponytail: ArticleText has no back-matter section, so declarations ride at the end of conclusions
        # (KG1 plan §open: delta D39 proposes a `declarations` section).
        sections["conclusions"]["text"] = (str(sections["conclusions"]["text"]) + "\n" + "\n".join(back_texts)).strip()
    names = ("abstract", "introduction", "methods", "results", "discussion", "conclusions")
    body_text = "\n".join(str(s["text"]) for s in sections.values())
    return {
        "doi_norm": doi,
        "contentHash": hashlib.sha256(body_text.encode()).hexdigest(),
        "source": "oa_xml",
        "sections": {k: v for k, v in sections.items() if v["text"]},
        "missing": [n for n in names if n not in sections or not sections[n]["text"]],
        "language": "en",
        "usable": True,
        "truncated": False,
        "headingsVersion": "practice-0",
        "schemaVersion": 1,
    }


def run(out: Path) -> None:
    from biovidgen.db import migrate
    from biovidgen.graph.build import GraphBuilder
    from biovidgen.graph.criba import QUESTIONS, answer
    from biovidgen.log import new_run_id
    from biovidgen.summary.contracts import ArticleText

    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    db = Path(tempfile.mkdtemp()) / "kg.sqlite3"
    migrate(db)
    builder = GraphBuilder(db)
    report = []
    for m in manifest:
        text = ArticleText.model_validate(to_article_text((out / f"{m['pmcid']}.xml").read_bytes(), m["doi"]))
        t = time.perf_counter()
        built = builder.build(text, new_run_id())
        dt = time.perf_counter() - t
        answers = {}
        for qid in QUESTIONS:
            a = answer(db, m["doi"], qid, None)
            answers[qid] = a.model_dump() if not isinstance(a, str) else a
        if built.abbreviations:
            first = built.abbreviations[0]
            a = answer(db, m["doi"], "ABBREVIATION", first)
            answers["ABBREVIATION"] = a.model_dump() if not isinstance(a, str) else a
        report.append({**m, "build_s": round(dt, 2), "landscape": built.landscape, "answers": answers})
        print(f"{m['kind']:15} {dt:5.2f}s landscape={built.landscape:8} {m['doi']}")
    (out / "report.json").write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8")
    (out / "report.md").write_text(markdown(report), encoding="utf-8")
    print(f"report: {out / 'report.md'}")


def markdown(report: list[dict[str, object]]) -> str:
    lines = ["# KG1 practice report", ""]
    for r in report:
        lines += [
            f"## {r['kind']}: {r['title']}",
            f"DOI {r['doi']} · build {r['build_s']} s · landscape {r['landscape']}",
            "",
        ]
        for qid, a in r["answers"].items():  # type: ignore[union-attr]
            if isinstance(a, str):
                lines.append(f"- **{qid}**: {a}")
                continue
            lines.append(f"- **{qid}** ({a['question']}): {'NO ENCONTRADO' if a['notFound'] else ''}")
            for item in a["items"][:6]:
                src = item["provenance"]
                q = item.get("quote")
                where = f" [{q['section']} {q['start']}-{q['end']}]" if q else ""
                lines.append(f"  - ({src}{where}) {item['text'][:220]}")
        lines.append("")
    return "\n".join(lines)


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("cmd", choices=("fetch", "run"))
    p.add_argument("dir", type=Path)
    p.add_argument("--per-topic", type=int, default=1)
    a = p.parse_args()
    repo = Path(__file__).resolve().parents[2]
    if repo == a.dir.resolve() or repo in a.dir.resolve().parents:
        print("refusing: the directory must be outside the repo")
        return 2
    if a.cmd == "fetch":
        fetch(a.dir, a.per_topic)
    else:
        run(a.dir)
    return 0


if __name__ == "__main__":
    sys.exit(main())
