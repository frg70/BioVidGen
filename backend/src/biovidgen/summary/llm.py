"""OP5 with a real provider (D44): OpenRouter `:free` models, called from the backend with the student's key (D45).

Rule 7: no tools; one section per call, wrapped in nonce delimiters; output constrained to a JSON Schema and untrusted
until OP5V validates it. Per slot: up to 3 attempts on the first model (429/5xx/timeouts, `http.fetch`), then the
fallback model once; output that breaks the schema gets one repair call. A slot that still fails becomes an invalid
draft, which OP5V marks `failed`.
"""

import hashlib
import json
import random
import secrets
import time
from collections.abc import Callable
from importlib.resources import files

from pydantic import ValidationError

from ..scholarly import http
from .contracts import ArticleText, ProviderMeta, SectionDraft
from .normaliser import NORMALISER_VERSION
from .stub import SOURCES

PROVIDER = "openrouter"
URL = "https://openrouter.ai/api/v1/chat/completions"
ALLOWED = frozenset({"https://openrouter.ai"})  # rule 1: the student's chosen LLM host
# Live model list, 2026-12-10: the `:free` models whose endpoints support `structured_outputs`. The first is the
# default, the second the plan's one fallback (OP5 §8).
MODELS = ("meta/muse-ember-1.1:free", "nvidia/nemotron-3.5-super-vl:free")
TIMEOUT_S = 60.0
MAX_SECTION_CHARS = 60_000  # ponytail: cut at a paragraph, coverage "partial"; preselection (plan §4) if it matters
SYSTEM = files(__package__).joinpath("prompts/section.v1.txt").read_text("utf-8")
PROMPT_HASH = hashlib.sha256(SYSTEM.encode()).hexdigest()[:16]
DESIGNS = [
    "ensayo clínico aleatorizado",
    "cohorte",
    "casos y controles",
    "transversal",
    "revisión sistemática o metaanálisis",
    "reporte o serie de casos",
    "cualitativo",
    "precisión diagnóstica",
    "otro",
]
NAMES_ES = {"methods": "métodos", "results": "resultados", "conclusions": "conclusiones", "discussion": "discusión"}

Post = Callable[[str, bytes, dict[str, str]], http.Answer | http.Failure]


def _post(url: str, body: bytes, headers: dict[str, str]) -> http.Answer | http.Failure:
    return http.fetch_once(url, allowed=ALLOWED, timeout_s=TIMEOUT_S, data=body, headers=headers)


def _schema(section: str, methodology: bool) -> dict:
    props: dict = {
        "summaryEs": {"type": "string"},
        "evidence": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"quote": {"type": "string"}, "section": {"type": "string", "enum": [section]}},
                "required": ["quote", "section"],
                "additionalProperties": False,
            },
        },
        "notReported": {"type": "boolean"},
    }
    if methodology:
        props["design"] = {"type": ["string", "null"], "enum": [*DESIGNS, None]}
        props["n"] = {"type": ["integer", "null"]}
    return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}


def _cut(text: str) -> tuple[str, str]:
    if len(text) <= MAX_SECTION_CHARS:
        return text, "full"
    head = text[:MAX_SECTION_CHARS]
    return head[: head.rfind("\n\n")] if "\n\n" in head else head, "partial"


def _user(title: str | None, section: str, text: str, nonce: str) -> str:
    safe = text.replace("<<", "\u2039\u2039")  # text that guesses the delimiter cannot close it
    return (
        f"Título: {title or 'sin título'}\nSección: {section}\n"
        f"<<SECTION-{nonce}>>\n{safe}\n<<END-{nonce}>>\nDevuelve JSON con el esquema indicado."
    )


def _parse(answer: http.Answer | http.Failure, slot: str, coverage: str) -> tuple[dict | None, str | None, str | None]:
    """(draft, raw content, error) — draft None with raw content means a repairable schema error."""
    if not isinstance(answer, http.Answer) or answer.status != 200:
        return None, None, None
    try:
        content = json.loads(answer.body)["choices"][0]["message"]["content"]
    except (ValueError, KeyError, IndexError, TypeError):
        return None, None, None
    try:
        raw = json.loads(content)
        draft = SectionDraft.model_validate({**raw, "section": slot, "coverage": coverage})
    except (ValueError, TypeError, ValidationError) as e:
        return None, content, str(e)[:300]
    return draft.model_dump(exclude_none=True), content, None


def drafts(
    text: ArticleText,
    key: str,
    *,
    title: str | None = None,
    post: Post = _post,
    sleep: Callable[[float], None] = time.sleep,
    rand: Callable[[], float] = random.random,
) -> tuple[dict, ProviderMeta, dict[str, int]]:
    """One call (plus retries, one fallback, one repair) per summary slot, in order; never in parallel (RPM limits)."""
    out: list[dict] = []
    counts = {"calls": 0, "sections_ok": 0, "sections_failed": 0}
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json", "X-Title": "BioVidGen"}
    used = MODELS[0]
    for slot, names in SOURCES.items():
        name = next((n for n in names if n in text.sections), None)
        if name is None:
            out.append({"section": slot, "summaryEs": "", "evidence": [], "notReported": True})
            continue
        body_text, coverage = _cut(text.sections[name].text)
        messages = [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": _user(title, name, body_text, secrets.token_hex(8))},
        ]
        fmt = {
            "type": "json_schema",
            "json_schema": {"name": "section_draft", "strict": True, "schema": _schema(name, slot == "methodology")},
        }
        draft = None
        for model in MODELS:

            def ask(msgs: list[dict], model: str = model, fmt: dict = fmt) -> http.Answer | http.Failure:
                payload = {
                    "model": model,
                    "messages": msgs,
                    "temperature": 0,
                    "top_p": 1,
                    "response_format": fmt,
                    "provider": {"require_parameters": True},
                }
                body = json.dumps(payload).encode()

                def once(_url: str) -> http.Answer | http.Failure:
                    counts["calls"] += 1
                    return post(URL, body, headers)

                return http.fetch(URL, once=once, sleep=sleep, rand=rand)[0]

            draft, content, error = _parse(ask(messages), slot, coverage)
            if draft is None and content is not None:
                repair = [
                    *messages,
                    {"role": "assistant", "content": content},
                    {
                        "role": "user",
                        "content": f"La respuesta no cumple el esquema: {error}. Devuelve solo el JSON corregido.",
                    },
                ]
                draft, _, _ = _parse(ask(repair), slot, coverage)
            if draft is not None or content is not None:  # the model answered: no fallback for a bad answer
                used = model
                break
        out.append(draft if draft is not None else {"section": slot})
        counts["sections_ok" if draft is not None else "sections_failed"] += 1
    return {"sections": out}, meta(text, used), counts


def meta(text: ArticleText, model: str) -> ProviderMeta:
    version = hashlib.sha256(f"{PROVIDER}|{model}|{PROMPT_HASH}|{NORMALISER_VERSION}|{text.headingsVersion}".encode())
    return ProviderMeta(
        provider=PROVIDER, modelId=model, promptHash=PROMPT_HASH, pipelineVersion=version.hexdigest()[:16]
    )
