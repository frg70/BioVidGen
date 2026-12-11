"""OP5 with a real provider (D44): OpenRouter `:free` models, called from the backend with the student's key (D45).

Rule 7: no tools; one section per call, wrapped in nonce delimiters; output constrained to a JSON Schema and untrusted
until OP5V validates it. Per slot: up to 3 attempts on the first model (429/5xx/timeouts, `http.fetch`), then the
fallback model once; output that breaks the schema gets one repair call. A slot that still fails becomes an invalid
draft, which OP5V marks `failed`.
"""

import hashlib
import json
import random
import re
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
BUDGET_CHARS = 60_000  # section text per call; longer sections are preselected (plan §4), coverage "partial"
BREAKER_FAILS = 3  # consecutive refusals (quota, transport) before the provider rests
BREAKER_REST_S = 600.0
CACHE_MAX = 256
# OP5-SEC-03: tag, zero-width and bidi control characters can hide instructions; they never reach the prompt.
HIDDEN = re.compile("[\U000e0000-\U000e007f\u200b-\u200f\u202a-\u202e\u2060-\u2064\u2066-\u2069\ufeff]")
NUMERIC = re.compile(r"\d|%|\bp\s*[<=>]")
# ponytail: per-process state; a restart clears both. (key -> (draft, model)); breaker counters.
_CACHE: dict[tuple, tuple[dict, str]] = {}
_BREAKER = {"fails": 0, "open_until": 0.0}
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


def reset() -> None:
    _CACHE.clear()
    _BREAKER.update(fails=0, open_until=0.0)


def preselect(text: str, budget: int) -> tuple[str, str]:
    """OP5 plan §4: paragraphs in order up to 70% of the budget, then paragraphs with numbers, % or p-values, in paper
    order, never over the budget. The first paragraph is always kept (cut to the budget if it alone is longer)."""
    if len(text) <= budget:
        return text, "full"
    paras = text.split("\n\n")
    if len(paras[0]) >= budget:
        return paras[0][:budget], "partial"
    keep, size = [0], len(paras[0])
    rest = iter(range(1, len(paras)))
    for i in rest:
        if size + 2 + len(paras[i]) > 0.7 * budget:
            later = [i, *rest]
            break
        keep.append(i)
        size += 2 + len(paras[i])
    else:
        later = []
    for i in later:
        if NUMERIC.search(paras[i]) and size + 2 + len(paras[i]) <= budget:
            keep.append(i)
            size += 2 + len(paras[i])
    return "\n\n".join(paras[i] for i in sorted(keep)), "partial"


def _user(title: str | None, section: str, text: str, nonce: str) -> str:
    safe = HIDDEN.sub("", text).replace("<<", "\u2039\u2039")  # text that guesses the delimiter cannot close it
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
    clock: Callable[[], float] = time.monotonic,
) -> tuple[dict, ProviderMeta, dict[str, int]]:
    """One call (plus retries, one fallback, one repair) per summary slot, in order; never in parallel (RPM limits).
    A draft made before for the same paper, slot, text and pipeline is reused (OP5-UNIT-14); after BREAKER_FAILS
    refusals in a row no call is made for BREAKER_REST_S (OP5-UNIT-13)."""
    out: list[dict] = []
    counts = {"calls": 0, "sections_ok": 0, "sections_failed": 0}
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json", "X-Title": "BioVidGen"}
    used = MODELS[0]
    for slot, names in SOURCES.items():
        name = next((n for n in names if n in text.sections), None)
        if name is None:
            out.append({"section": slot, "summaryEs": "", "evidence": [], "notReported": True})
            continue
        body_text, coverage = preselect(text.sections[name].text, BUDGET_CHARS)
        cache_key = (text.doi_norm, slot, hashlib.sha256(body_text.encode()).hexdigest(), PROMPT_HASH, MODELS,
                     NORMALISER_VERSION, text.headingsVersion)  # fmt: skip
        if cache_key in _CACHE:
            draft, used = _CACHE[cache_key]
            out.append(draft)
            counts["sections_ok"] += 1
            continue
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
            if clock() < _BREAKER["open_until"]:
                break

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
                _BREAKER["fails"] = 0
                used = model
                break
            _BREAKER["fails"] += 1
            if _BREAKER["fails"] >= BREAKER_FAILS:
                _BREAKER.update(fails=0, open_until=clock() + BREAKER_REST_S)
                break
        if draft is not None:
            if len(_CACHE) >= CACHE_MAX:
                _CACHE.pop(next(iter(_CACHE)))
            _CACHE[cache_key] = (draft, used)
        out.append(draft if draft is not None else {"section": slot})
        counts["sections_ok" if draft is not None else "sections_failed"] += 1
    return {"sections": out}, meta(text, used), counts


def meta(text: ArticleText, model: str) -> ProviderMeta:
    version = hashlib.sha256(f"{PROVIDER}|{model}|{PROMPT_HASH}|{NORMALISER_VERSION}|{text.headingsVersion}".encode())
    return ProviderMeta(
        provider=PROVIDER, modelId=model, promptHash=PROMPT_HASH, pipelineVersion=version.hexdigest()[:16]
    )
