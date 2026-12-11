"""ADR-0015 increment 4: links between one paper's verified sentences, proposed by the model.

Rule 7 (owner, 2026-12-11): one call gets one paper's contained sentences (each already verbatim: KG1 facts and OP5V
quotes) and its topic names, inside nonce delimiters, no tools, a strict schema. `check` keeps a link only between
items it sent and only in the four allowed directions. Internal (owner, question 4): stored as `ai_proposed` edges
for question answering; no criba answer reads them. Only `build.py` writes them (rule 4)."""

import json
import random
import secrets
import time
from collections.abc import Callable
from pathlib import Path
from typing import Literal

from ..db import connect
from ..scholarly import http
from ..summary import llm
from .build import AI_RELS, SECTIONS
from .contracts import _Model

SYSTEM = (Path(__file__).parent / "links.v1.txt").read_text("utf-8")
SECTION_ORDER = SECTIONS
MAX_UNITS = 80
MAX_LINKS = 40
# rel -> (section of `from`, what `to` must be): a section name, "gap" (a gap sentence) or "topic".
ALLOWED = {
    "PRODUCES": ("methodology", "results"),
    "SUPPORTS": ("results", "conclusions"),
    "FILLS": ("conclusions", "gap"),
    "CONTRIBUTES_TO": ("conclusions", "topic"),
}
RELS = AI_RELS
SCHEMA = {
    "type": "object",
    "properties": {
        "links": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "from": {"type": "string"},
                    "rel": {"type": "string", "enum": list(RELS)},
                    "to": {"type": "string"},
                },
                "required": ["from", "rel", "to"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["links"],
    "additionalProperties": False,
}
Code = Literal["NOT_BUILT", "NO_STRUCTURE"]


class Unit(_Model):
    id: str  # C1…
    node: str  # the graph node the section CONTAINS
    section: str  # graph section: main_topic … conclusions
    kind: str
    source: str  # the paper section the sentence is quoted from
    text: str


class Topic(_Model):
    id: str  # T1…
    node: str
    label: str


class LinkPack(_Model):
    units: list[Unit]
    topics: list[Topic]


def pack(db: Path, doi: str) -> LinkPack | Code:
    """The paper's contained sentences in section order, each once per section, and its topics."""
    with connect(db) as c:
        if c.execute("SELECT 1 FROM kg_nodes WHERE id = ?", (f"paper:{doi}",)).fetchone() is None:
            return "NOT_BUILT"
        rows = c.execute(
            "SELECT src, dst, body FROM kg_edges WHERE paper = ? AND rel = 'CONTAINS' ORDER BY rowid", (doi,)
        ).fetchall()
        topics = c.execute(
            "SELECT e.dst, n.label FROM kg_edges e JOIN kg_nodes n ON n.id = e.dst "
            "WHERE e.paper = ? AND e.rel = 'IN_TOPIC' ORDER BY e.rowid",
            (doi,),
        ).fetchall()
    if not rows:
        return "NO_STRUCTURE"
    seen: set[tuple[str, str]] = set()
    found: list[tuple[str, str, dict]] = []
    for src, dst, body in sorted(rows, key=lambda r: SECTION_ORDER.index(r[0].rsplit(":", 1)[1])):  # stable
        section = src.rsplit(":", 1)[1]
        if (section, dst) not in seen:
            seen.add((section, dst))
            found.append((section, dst, json.loads(body)))
    units = [
        Unit(id=f"C{i}", node=d, section=s, kind=b["kind"], source=b["quote"]["section"], text=b["quote"]["text"])
        for i, (s, d, b) in enumerate(found[:MAX_UNITS], 1)
    ]
    return LinkPack(units=units, topics=[Topic(id=f"T{i}", node=d, label=lab) for i, (d, lab) in enumerate(topics, 1)])


def prompt(p: LinkPack, nonce: str | None = None) -> str:
    lines = [f"{u.id} ({u.section}, {u.kind}) {u.text}" for u in p.units] + [
        f"{t.id} (tema) {t.label}" for t in p.topics
    ]
    return llm._user(None, "enlaces", "\n".join(lines), nonce or secrets.token_hex(8))


def check(p: LinkPack, raw: str) -> list[tuple[str, str, str]] | Literal["BAD_OUTPUT"]:
    """(from node, rel, to node) for each allowed link, in the model's order, once; at most MAX_LINKS."""
    try:
        got = json.loads(raw)["links"]
        if not isinstance(got, list):
            return "BAD_OUTPUT"
        asked = [(x["from"], x["rel"], x["to"]) for x in got]
    except (ValueError, KeyError, TypeError):
        return "BAD_OUTPUT"
    units = {u.id: u for u in p.units}
    topics = {t.id: t for t in p.topics}
    out: list[tuple[str, str, str]] = []
    for a, rel, b in asked:
        if rel not in ALLOWED or a not in units or units[a].section != ALLOWED[rel][0]:
            continue
        want = ALLOWED[rel][1]
        if want == "topic":
            dst = topics[b].node if b in topics else None
        elif want == "gap":
            dst = units[b].node if b in units and units[b].kind == "gap" else None
        else:
            dst = units[b].node if b in units and units[b].section == want else None
        link = (units[a].node, rel, dst)
        if dst is not None and dst != units[a].node and link not in out:
            out.append(link)  # type: ignore[arg-type]  # dst checked above
    return out[:MAX_LINKS]


def propose(
    p: LinkPack,
    key: str,
    *,
    provider: str = llm.PROVIDER,
    post: llm.Post = llm._post,
    sleep: Callable[[float], None] = time.sleep,
    rand: Callable[[], float] = random.random,
) -> tuple[list[tuple[str, str, str]] | Literal["BAD_OUTPUT", "UPSTREAM"], dict[str, int]]:
    """One call (retries on 429/5xx through `http.fetch`, then the fallback model); no repair. Sizes only."""
    spec = llm.PROVIDERS[provider]
    sizes = {"units": len(p.units), "topics": len(p.topics), "calls": 0, "links": 0}
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json", "X-Title": "BioVidGen"}
    fmt = {"type": "json_schema", "json_schema": {"name": "paper_links", "strict": True, "schema": SCHEMA}}
    messages = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt(p)}]
    for model in spec.models:
        payload = {"model": model, "messages": messages, "temperature": 0, "top_p": 1, "response_format": fmt}
        body = json.dumps({**payload, **spec.extra}).encode()

        def once(_url: str, body: bytes = body) -> http.Answer | http.Failure:
            sizes["calls"] += 1
            return post(spec.url, body, headers)

        answer = http.fetch(spec.url, once=once, sleep=sleep, rand=rand)[0]
        if not isinstance(answer, http.Answer) or answer.status != 200:
            continue  # the fallback model, if there is one
        try:
            content = json.loads(answer.body)["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError):
            return "BAD_OUTPUT", sizes
        got = check(p, content) if isinstance(content, str) else "BAD_OUTPUT"
        if isinstance(got, list):
            sizes["links"] = len(got)
        return got, sizes
    return "UPSTREAM", sizes
