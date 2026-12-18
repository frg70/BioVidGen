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
from dataclasses import dataclass, field
from importlib.resources import files

from pydantic import ValidationError

from ..scholarly import http
from .contracts import ArticleText, IntroDraft, ProviderMeta, SectionDraft
from .normaliser import NORMALISER_VERSION
from .stub import SOURCES


@dataclass(frozen=True)
class Spec:
    url: str
    models: tuple[str, ...]  # the first is the default, the second the plan's one fallback (OP5 §8)
    extra: dict = field(default_factory=dict)  # provider-only request fields


PROVIDERS = {
    # D44. Live model list, 2026-12-10: the `:free` models whose endpoints support `structured_outputs`;
    # `require_parameters` makes OpenRouter refuse an endpoint that would ignore the schema.
    "openrouter": Spec(
        "https://openrouter.ai/api/v1/chat/completions",
        ("meta/muse-ember-1.1:free", "nvidia/nemotron-3.5-super-vl:free"),
        {"provider": {"require_parameters": True}},
    ),
    # D47 (owner, 2026-12-10). Probed live: `response_format` json_schema accepted and followed by this model;
    # `nvext.guided_json` refused (400). No fallback: the other catalog models probed returned no content.
    "nvidia": Spec("https://integrate.api.nvidia.com/v1/chat/completions", ("nvidia/nemotron-3.5-super-vl-120b-a12b",)),
}
PROVIDER = "openrouter"  # the default (D44)
MODELS = PROVIDERS[PROVIDER].models
# rule 1: only the chosen provider's URL is ever built, and only these origins can be reached
ALLOWED = frozenset("/".join(s.url.split("/")[:3]) for s in PROVIDERS.values())
TIMEOUT_S = 60.0
BACKGROUND_TIMEOUT_S = 180.0  # links and ideas run after the answer; a live links call took 58 s (2026-12-11)
# OP5-RES-06/07 (owner 2026-12-18): Super answered a section in 73 s and timed out every call at 60 s, so a summary
# call may wait 180 s; one Resumir stops calling at 540 s, before the panel's 600 s wait (client.ts) ends.
CALL_TIMEOUT_S = 180.0
RESUMIR_DEADLINE_S = 540.0
QUESTION_DEADLINE_S = 300.0  # KGQ-RES-01 (owner 2026-12-17): one free question stops trying at 5 min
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
SYSTEM = files(__package__).joinpath("prompts/section.v3.txt").read_text("utf-8")
INTRO_SYSTEM = files(__package__).joinpath("prompts/intro.v2.txt").read_text("utf-8")  # call 1: topic, prerequisites
PROMPT_HASH = hashlib.sha256((SYSTEM + INTRO_SYSTEM).encode()).hexdigest()[:16]
MAX_TOPICS = 10
INTRO_SOURCES = ("abstract", "introduction")  # one section per call (rule 7): the first the paper has
# Rules 6 and 10, in both UI languages: text that rates the paper or says "not retracted" is never shown (KGQ too).
VERDICT = re.compile(
    r"\b(buen|bueno|buena|malo|mala|mal|confiable|fiable|de baja calidad|de alta calidad|good|bad|reliable|unreliable|"
    r"impecable|flawless|flawed|low quality|high quality|no retractado|not retracted)\b",
    re.IGNORECASE,
)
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


def slow_post(url: str, body: bytes, headers: dict[str, str]) -> http.Answer | http.Failure:
    """For calls nobody waits on (KG1 links, KG2 ideas)."""
    return http.fetch_once(url, allowed=ALLOWED, timeout_s=BACKGROUND_TIMEOUT_S, data=body, headers=headers)


def timed_post(
    deadline: float,
    *,
    clock: Callable[[], float] = time.monotonic,
    fetch_once: Callable[..., http.Answer | http.Failure] = http.fetch_once,
) -> Post:
    """For one Resumir or one free question: each call waits up to CALL_TIMEOUT_S, never past `deadline`; after it,
    no call is made."""

    def post(url: str, body: bytes, headers: dict[str, str]) -> http.Answer | http.Failure:
        left = min(CALL_TIMEOUT_S, deadline - clock())
        if left <= 0:
            return "TIMEOUT"
        return fetch_once(url, allowed=ALLOWED, timeout_s=left, data=body, headers=headers)

    return post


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


INTRO_SCHEMA = {
    "type": "object",
    "properties": {
        "mainTopic": {"type": ["string", "null"]},
        "prerequisiteTopics": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["mainTopic", "prerequisiteTopics"],
    "additionalProperties": False,
}


def _clean_intro(raw: object) -> dict | None:
    """The model's call-1 answer, or None. Topics that are empty, too long or rate the paper are dropped (rule 10)."""
    if not isinstance(raw, dict) or set(raw) != {"mainTopic", "prerequisiteTopics"}:
        return None
    main, topics = raw["mainTopic"], raw["prerequisiteTopics"]
    if not (main is None or isinstance(main, str)) or not isinstance(topics, list):
        return None
    if not all(isinstance(t, str) for t in topics):
        return None

    def keep(t: str, cap: int) -> str | None:
        t = HIDDEN.sub("", t).strip()
        return t if t and len(t) <= cap and not VERDICT.search(t) else None

    kept = [k for k in (keep(t, 100) for t in topics) if k][:MAX_TOPICS]
    return IntroDraft(mainTopic=keep(main, 200) if main else None, prerequisiteTopics=kept).model_dump()


def intro(
    text: ArticleText,
    key: str,
    *,
    provider: str = PROVIDER,
    title: str | None = None,
    post: Post = _post,
    sleep: Callable[[float], None] = time.sleep,
    rand: Callable[[], float] = random.random,
    clock: Callable[[], float] = time.monotonic,
) -> tuple[dict | None, dict[str, int]]:
    """OP5 call 1: main topic and prerequisite topics from the abstract (else the introduction), one call. A bad answer
    gives None and no repair: the three slots matter more. Prerequisites are background knowledge (rule 10)."""
    sizes = {"calls": 0, "topics": 0, "main": 0}
    name = next((n for n in INTRO_SOURCES if n in text.sections), None)
    if name is None or clock() < _BREAKER["open_until"]:
        return None, sizes
    body_text, _ = preselect(text.sections[name].text, BUDGET_CHARS)
    spec = PROVIDERS[provider]
    cache_key = (text.doi_norm, "intro", hashlib.sha256(body_text.encode()).hexdigest(), PROMPT_HASH, spec.models)
    got = _CACHE[cache_key][0] if cache_key in _CACHE else None
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json", "X-Title": "BioVidGen"}
    messages = [
        {"role": "system", "content": INTRO_SYSTEM},
        {"role": "user", "content": _user(title, name, body_text, secrets.token_hex(8))},
    ]
    fmt = {"type": "json_schema", "json_schema": {"name": "intro_draft", "strict": True, "schema": INTRO_SCHEMA}}
    for model in spec.models if got is None else ():
        payload = {"model": model, "messages": messages, "temperature": 0, "top_p": 1, "response_format": fmt}
        body = json.dumps({**payload, **spec.extra}).encode()

        def once(_url: str, body: bytes = body) -> http.Answer | http.Failure:
            sizes["calls"] += 1
            return post(spec.url, body, headers)

        answer = http.fetch(spec.url, once=once, sleep=sleep, rand=rand)[0]
        if not isinstance(answer, http.Answer) or answer.status != 200:
            continue  # refused: the fallback model
        try:
            got = _clean_intro(json.loads(json.loads(answer.body)["choices"][0]["message"]["content"]))
        except (ValueError, KeyError, IndexError, TypeError):
            got = None
        if got is not None:
            _CACHE[cache_key] = (got, model)
        break  # the model answered: no fallback for a bad answer
    if got is not None:
        sizes.update(topics=len(got["prerequisiteTopics"]), main=int(got["mainTopic"] is not None))
    return got, sizes


def reset() -> None:
    _CACHE.clear()
    _BREAKER.update(fails=0, open_until=0.0)


def forget(doi: str) -> None:
    """D46 "Olvidar este artículo": drops the paper's model drafts held in memory."""
    for k in [k for k in _CACHE if k[0].lower() == doi.lower()]:
        del _CACHE[k]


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


def _parse(
    answer: http.Answer | http.Failure, slot: str, coverage: str, stats: dict[str, int] | None = None
) -> tuple[dict | None, str | None, str | None]:
    """(draft, raw content, error) — draft None with raw content means a repairable schema error."""
    if not isinstance(answer, http.Answer) or answer.status != 200:
        return None, None, None
    try:
        reply = json.loads(answer.body)
        choice = reply["choices"][0]
        content = choice["message"]["content"]
    except (ValueError, KeyError, IndexError, TypeError):
        return None, None, None
    if stats is not None:  # OP5-OBS-01: sizes only, to tell a cut answer from an empty one
        usage = reply.get("usage") if isinstance(reply.get("usage"), dict) else {}
        tokens = usage.get("completion_tokens")
        stats["tokens"] += tokens if isinstance(tokens, int) else 0
        stats["cut"] += choice.get("finish_reason") == "length"
    try:
        raw = json.loads(content)
        draft = SectionDraft.model_validate({**raw, "section": slot, "coverage": coverage})
    except (ValueError, TypeError, ValidationError) as e:
        return None, content, str(e)[:300]
    return draft.model_dump(exclude_none=True), content, None


def _empty(draft: dict) -> bool:
    return not draft.get("summaryEs") and not draft.get("evidence") and not draft.get("notReported")


def drafts(
    text: ArticleText,
    key: str,
    *,
    provider: str = PROVIDER,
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
    counts = {"calls": 0, "sections_ok": 0, "sections_failed": 0, "tokens": 0, "cut": 0, "empty": 0}
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json", "X-Title": "BioVidGen"}
    spec = PROVIDERS[provider]
    used = spec.models[0]
    for slot, names in SOURCES.items():
        name = next((n for n in names if n in text.sections), None)
        if name is None:
            out.append({"section": slot, "summaryEs": "", "evidence": [], "notReported": True})
            continue
        body_text, coverage = preselect(text.sections[name].text, BUDGET_CHARS)
        cache_key = (text.doi_norm, slot, hashlib.sha256(body_text.encode()).hexdigest(), PROMPT_HASH, spec.models,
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
        for model in spec.models:
            if clock() < _BREAKER["open_until"]:
                break

            def ask(msgs: list[dict], model: str = model, fmt: dict = fmt) -> http.Answer | http.Failure:
                payload = {
                    "model": model,
                    "messages": msgs,
                    "temperature": 0,
                    "top_p": 1,
                    "response_format": fmt,
                    **spec.extra,
                }
                body = json.dumps(payload).encode()

                def once(_url: str) -> http.Answer | http.Failure:
                    counts["calls"] += 1
                    return post(spec.url, body, headers)

                return http.fetch(spec.url, once=once, sleep=sleep, rand=rand)[0]

            draft, content, error = _parse(ask(messages), slot, coverage, counts)
            if draft is None and content is not None:
                repair = [
                    *messages,
                    {"role": "assistant", "content": content},
                    {
                        "role": "user",
                        "content": f"La respuesta no cumple el esquema: {error}. Devuelve solo el JSON corregido.",
                    },
                ]
                draft, _, _ = _parse(ask(repair), slot, coverage, counts)
            if draft is not None and _empty(draft):  # OP5-RES-05: one more ask (live: empty answers)
                again, _, _ = _parse(ask(messages), slot, coverage, counts)
                draft = again if again is not None else draft
            if draft is not None or content is not None:  # the model answered: no fallback for a bad answer
                _BREAKER["fails"] = 0
                used = model
                break
            _BREAKER["fails"] += 1
            if _BREAKER["fails"] >= BREAKER_FAILS:
                _BREAKER.update(fails=0, open_until=clock() + BREAKER_REST_S)
                break
        if draft is not None and not _empty(draft):  # an empty draft is not kept: the next Resumir asks again
            if len(_CACHE) >= CACHE_MAX:
                _CACHE.pop(next(iter(_CACHE)))
            _CACHE[cache_key] = (draft, used)
        if draft is not None and _empty(draft):
            counts["empty"] += 1
        out.append(draft if draft is not None else {"section": slot})
        counts["sections_ok" if draft is not None else "sections_failed"] += 1
    return {"sections": out}, meta(text, used, provider), counts


def meta(text: ArticleText, model: str, provider: str = PROVIDER) -> ProviderMeta:
    version = hashlib.sha256(f"{provider}|{model}|{PROMPT_HASH}|{NORMALISER_VERSION}|{text.headingsVersion}".encode())
    return ProviderMeta(
        provider=provider, modelId=model, promptHash=PROMPT_HASH, pipelineVersion=version.hexdigest()[:16]
    )
