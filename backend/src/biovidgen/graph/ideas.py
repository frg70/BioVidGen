"""KG2 idea graph, increment 2 (ADR-0015, owner 2026-12-11): a paper read as a set of ideas.

One call per section (rule 7: one section of text, nonce delimiters, strict schema, no tools). The model splits the
section into ideas and says which the paper uses and which it adds. `check` keeps an idea only with a quote found
verbatim in the section (OP5V's matcher, no fuzzy match), no number its quote lacks and no verdict (rule 10). The
references an idea came from are read from the citation markers of its sentence (`text.references`), never from the
model. Prompt `ideas.v2.txt` (model review 2026-12-12 in place of the QFB lead, owner's call; OP5-HUM-01)."""

import json
import random
import secrets
import time
from collections.abc import Callable
from pathlib import Path
from typing import Literal

from ..scholarly import http
from ..summary import llm
from ..summary.contracts import ArticleText, Reference, u16_len
from ..summary.evidence import canon_numbers
from ..text import references as rf
from .contracts import Quote, _Model
from .extract import sentences
from .qa import _verbatim

SYSTEM = (Path(__file__).parent / "ideas.v2.txt").read_text("utf-8")
SOURCES = ("introduction", "methods", "results", "discussion", "conclusions")  # the abstract repeats them
MAX_IDEAS = 15  # per section
STATEMENT_MAX = 300
SCHEMA = {
    "type": "object",
    "properties": {
        "ideas": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "statement": {"type": "string"},
                    "quote": {"type": "string"},
                    "status": {"type": "string", "enum": ["used", "added", "restated"]},
                },
                "required": ["statement", "quote", "status"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["ideas"],
    "additionalProperties": False,
}


class Idea(_Model):
    statement: str
    status: Literal["used", "added"]
    quote: Quote
    refs: list[str]  # DOIs its sentence cites


def check(section: str, text: str, refs: list[Reference], raw: str) -> list[Idea] | Literal["BAD_OUTPUT"]:
    try:
        got = json.loads(raw)["ideas"]
        items = [(str(x["statement"]), str(x["quote"]), x["status"]) for x in got]
    except (ValueError, KeyError, TypeError):
        return "BAD_OUTPUT"
    if any(s not in ("used", "added", "restated") for _, _, s in items):
        return "BAD_OUTPUT"
    items = [x for x in items if x[2] != "restated"]  # the paper's own finding said again: no new idea
    whole = Quote(section=section, start=0, end=u16_len(text), text=text)  # type: ignore[arg-type]
    spans = sentences(text)
    out: list[Idea] = []
    seen: set[int] = set()
    for statement, quote, status in items:
        statement = llm.HIDDEN.sub("", statement).strip()
        if not statement or len(statement) > STATEMENT_MAX or llm.VERDICT.search(statement):
            continue
        q = _verbatim(whole, quote)
        if q is None or q.start in seen or not set(canon_numbers(statement)) <= set(canon_numbers(q.text)):
            continue
        seen.add(q.start)
        a = text.find(q.text)
        around = " ".join(text[s:e] for s, e in spans if s < a + len(q.text) and e > a)  # the whole sentence(s)
        out.append(Idea(statement=statement, status=status, quote=q, refs=rf.cited(around or q.text, refs)))
        if len(out) == MAX_IDEAS:
            break
    return out


def extract(
    text: ArticleText,
    key: str,
    *,
    provider: str = llm.PROVIDER,
    post: llm.Post = llm._post,
    sleep: Callable[[float], None] = time.sleep,
    rand: Callable[[], float] = random.random,
) -> tuple[list[Idea], dict[str, int]]:
    """Every body section, one call each; a failed section is skipped. Sizes only."""
    spec = llm.PROVIDERS[provider]
    names = [n for n in SOURCES if n in text.sections and text.sections[n].text.strip()]
    sizes = dict.fromkeys(("calls", "failed", "proposed", "restated", "ideas", "used", "added", "with_refs"), 0)
    sizes = {"sections": len(names), **sizes}
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json", "X-Title": "BioVidGen"}
    fmt = {"type": "json_schema", "json_schema": {"name": "paper_ideas", "strict": True, "schema": SCHEMA}}
    out: list[Idea] = []
    for name in names:
        section = text.sections[name].text
        body_text, _ = llm.preselect(section, llm.BUDGET_CHARS)
        messages = [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": llm._user(None, name, body_text, secrets.token_hex(8))},
        ]
        got: list[Idea] | None = None
        for model in spec.models:
            payload = {"model": model, "temperature": 0, "top_p": 1, "response_format": fmt, "messages": messages}
            body = json.dumps({**payload, **spec.extra}).encode()

            def once(_url: str, body: bytes = body) -> http.Answer | http.Failure:
                sizes["calls"] += 1
                return post(spec.url, body, headers)

            answer = http.fetch(spec.url, once=once, sleep=sleep, rand=rand)[0]
            if not isinstance(answer, http.Answer) or answer.status != 200:
                continue  # the fallback model
            try:
                content = json.loads(answer.body)["choices"][0]["message"]["content"]
                checked = check(name, section, text.references, content) if isinstance(content, str) else "BAD_OUTPUT"
                if isinstance(checked, list):
                    proposed = json.loads(content)["ideas"]
                    sizes["proposed"] += len(proposed)
                    sizes["restated"] += sum(x.get("status") == "restated" for x in proposed)
            except (ValueError, KeyError, IndexError, TypeError):
                checked = "BAD_OUTPUT"
            got = checked if isinstance(checked, list) else None
            break  # the model answered: no fallback for a bad answer
        if got is None:
            sizes["failed"] += 1
            continue
        out += got
    sizes.update(
        ideas=len(out),
        used=sum(i.status == "used" for i in out),
        added=sum(i.status == "added" for i in out),
        with_refs=sum(bool(i.refs) for i in out),
    )
    return out, sizes
