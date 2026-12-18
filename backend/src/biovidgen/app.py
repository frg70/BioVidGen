"""FastAPI app factory. One process serves the extension API and (later) the local web app."""

import contextlib
import os
import re
import sqlite3
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime

from fastapi import FastAPI, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from starlette.background import BackgroundTask

from . import __version__
from .config import Settings
from .db import migrate
from .graph import build as graph_store
from .graph import ideas, links, qa
from .graph.build import GraphBuilder, abstract_text
from .graph.contracts import CribaAnswer
from .graph.criba import answer as criba_answer
from .keys import KeyStore
from .log import LogEntry, append, is_run_id, new_run_id
from .scholarly import http
from .scholarly.check import StatusChecker
from .scholarly.resolve import Fetch, Resolver, forget_old
from .security import (
    CORS_HEADERS,
    PAIR_PATH,
    PUBLIC_PATHS,
    allowed_hosts,
    allowed_origins,
    load_or_create_token,
    token_matches,
)
from .summary import llm, stub, validate
from .summary.contracts import ArticleText
from .summary.validate import validate_and_store
from .text.contracts import TextBlocks, TextSummary
from .text.segment import segment

BODY_METHODS = frozenset({"POST", "PUT", "PATCH"})
# Normalised DOI, the extension's DOI_PATTERN (src/contracts/page-context.ts) and DOI_MAX.
DOI = re.compile(r"10\.\d{4,9}/[-._;()/:a-z0-9<>]{1,240}")
# Distinct statuses, because the extension's http client drops error bodies.
ARTICLE_ERRORS = {"NOT_FOUND": 404, "UPSTREAM_INVALID": 502, "UPSTREAM_DOWN": 503}
CHECK_ERRORS = {"UPSTREAM_DOWN": 503}


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


class QuestionBody(BaseModel):
    """ADR-0013: the student's typed question; `qa.pack` refuses it empty or over 500 characters."""

    model_config = ConfigDict(extra="forbid", strict=True)
    question: str = Field(max_length=2000)


class KeyBody(BaseModel):
    """D45: the student's key, saved only once they acknowledge that section text goes to the provider."""

    model_config = ConfigDict(extra="forbid", strict=True)
    key: str = Field(pattern=r"^[\x21-\x7e]{20,200}$")
    acknowledged: bool


def create_app(
    settings: Settings,
    fetch: Fetch = http.fetch,
    keys: KeyStore | None = None,
    llm_post: llm.Post | None = None,
) -> FastAPI:
    migrate(settings.db_path)
    forget_old(settings.db_path, time.time())
    graph_store.expire(settings.db_path, time.time())  # D46: graphs older than 90 days
    resolver = Resolver(settings.db_path, fetch=fetch)
    checker = StatusChecker(settings.db_path, fetch=fetch)
    graph = GraphBuilder(settings.db_path, fetch=fetch)
    token = load_or_create_token(settings.data_dir)
    keystore = keys if keys is not None else KeyStore()
    slow = llm_post if llm_post is not None else llm.slow_post  # calls made after the answer
    chosen = settings.llm_provider

    def api_key() -> str | None:
        """The keychain; for a dev run, `<PROVIDER>_API_KEY` in this process's environment (D47). Never answered."""
        return keystore.get(chosen) or os.environ.get(f"{chosen.upper()}_API_KEY") or None

    hosts = allowed_hosts(settings)
    origins = allowed_origins(settings)
    extension_origins = frozenset(o for o in origins if o.startswith("chrome-extension://"))

    # No docs: Swagger UI loads assets from a CDN (egress) and widens the surface (BE0-SEC-09).
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @app.post(PAIR_PATH)
    def pair(request: Request) -> JSONResponse:
        """ADR-0014 B: the allowed extension pairs itself (the guard let only its Origin through). Logged, never the
        token; off with BIOVIDGEN_PAIRING=manual."""
        if settings.pairing == "manual":
            return JSONResponse({"error": "PAIRING_MANUAL"}, status_code=403)
        with contextlib.suppress(sqlite3.Error):
            append(settings.db_path, LogEntry(at=_now(), run_id=request.state.run_id, op="BE0.pair", outcome="ok",
                   error_code=None, duration_ms=0, sizes={}))  # fmt: skip
        return JSONResponse({"token": token})

    @app.get("/health")
    def health() -> dict[str, object]:
        return {"ok": True, "version": __version__}

    @app.get("/api/v1/status")
    def status() -> dict[str, object]:
        return {"paired": True}

    @app.get("/api/v1/article")
    def article(request: Request, doi: str = "") -> JSONResponse:
        """OP3: the article's metadata from OpenAlex, cached. Only the DOI comes in, and only the DOI goes out."""
        if not DOI.fullmatch(doi):
            return JSONResponse({"error": "BAD_DOI"}, status_code=400)
        result = resolver.resolve(doi, request.state.run_id)
        if isinstance(result, str):
            return JSONResponse({"error": result}, status_code=ARTICLE_ERRORS[result])
        return JSONResponse(result.model_dump(mode="json"))

    @app.get("/api/v1/status-check")
    def status_check(request: Request, doi: str = "") -> JSONResponse:
        """OP12 panel path: retraction, expression-of-concern and preprint status from OpenAlex and Crossref, checked
        on every call. Only the DOI comes in, and only the DOI goes out."""
        if not DOI.fullmatch(doi):
            return JSONResponse({"error": "BAD_DOI"}, status_code=400)
        result = checker.check(doi, request.state.run_id)
        if isinstance(result, str):
            return JSONResponse({"error": result}, status_code=CHECK_ERRORS[result])
        return JSONResponse(result.model_dump(mode="json"))

    @app.post("/api/v1/graph")
    async def build_graph(request: Request) -> JSONResponse:
        """KG1: builds the paper's knowledge graph from its text (ArticleText, the OP4 contract). Only the DOI and
        OpenAlex W ids go out (rule 1); the text stays on this machine."""
        try:
            text = ArticleText.model_validate(await request.json())
        except (ValidationError, ValueError):
            return JSONResponse({"error": "BAD_BODY"}, status_code=422)
        if not DOI.fullmatch(text.doi_norm):
            return JSONResponse({"error": "BAD_DOI"}, status_code=400)
        summary = await run_in_threadpool(graph.build, text, request.state.run_id)
        return JSONResponse(summary.model_dump(mode="json"))

    @app.post("/api/v1/text")
    async def page_text(request: Request) -> JSONResponse:
        """OP4 (D40): the page's visible text blocks → ArticleText → the paper graph (KG1). Answers sizes, never text;
        the text stays on this machine (only the DOI and OpenAlex W ids go out, rule 1)."""
        start = time.perf_counter()
        try:
            page = TextBlocks.model_validate(await request.json())
        except (ValidationError, ValueError):
            return JSONResponse({"error": "BAD_BODY"}, status_code=422)
        text = segment(page)
        if not DOI.fullmatch(text.doi_norm):
            return JSONResponse({"error": "BAD_DOI"}, status_code=400)
        built = await run_in_threadpool(graph.build, text, request.state.run_id)
        lengths = {n: len(s.text) for n, s in text.sections.items()}
        sizes = {"blocks": len(page.blocks), "usable": int(text.usable), "truncated": int(text.truncated)} | lengths
        with contextlib.suppress(sqlite3.Error):
            append(settings.db_path, LogEntry(at=_now(), run_id=request.state.run_id, op="OP4.text",
                   duration_ms=int((time.perf_counter() - start) * 1000), outcome="ok", sizes=sizes))  # fmt: skip
        answer = TextSummary(doi=text.doi_norm, source=text.source, usable=text.usable, truncated=text.truncated,
                             sections=lengths, missing=text.missing, graph=built)  # fmt: skip
        return JSONResponse(answer.model_dump(mode="json"))

    @app.post("/api/v1/summary")
    async def summarise(request: Request, ai: int = 0) -> JSONResponse:
        """OP5 (P0 stub) → OP5V: the page's visible blocks → ArticleText → drafts → validated, stored Summary.
        The text is not kept (OP4-SEC-04); only the Summary, whose quotes are verbatim from it, is stored."""
        start = time.perf_counter()
        try:
            page = TextBlocks.model_validate(await request.json())
        except (ValidationError, ValueError):
            return JSONResponse({"error": "BAD_BODY"}, status_code=422)
        text = segment(page)
        if not DOI.fullmatch(text.doi_norm):
            return JSONResponse({"error": "BAD_DOI"}, status_code=400)
        run_id = request.state.run_id
        key = api_key() if ai == 1 else None
        if key:  # ADR-0008: only when the student turned on AI summarising (`ai=1`) and a key is set; else the stub
            # OP5-RES-07: the slots and the intro share one deadline, so the panel never waits past its 600 s
            timed = llm_post or llm.timed_post(time.monotonic() + llm.RESUMIR_DEADLINE_S)
            drafts, meta, sizes = await run_in_threadpool(llm.drafts, text, key, provider=chosen, post=timed)
            op = "OP5.llm"
            got, isizes = await run_in_threadpool(llm.intro, text, key, provider=chosen, post=timed)
            if got is not None:
                drafts = {**drafts, "intro": got}
            with contextlib.suppress(sqlite3.Error):
                append(settings.db_path, LogEntry(at=_now(), run_id=run_id, op="OP5.intro",
                       outcome="ok" if got else "error", error_code=None if got else "NO_INTRO",
                       duration_ms=0, sizes=isizes))  # fmt: skip
        else:
            drafts, meta, sizes, op = stub.drafts(text), stub.meta(text), {"sections": len(text.sections)}, "OP5.stub"
        result = await run_in_threadpool(
            validate_and_store, settings.db_path, run_id, text.doi_norm, drafts, text, meta
        )
        failed = isinstance(result, str)
        with contextlib.suppress(sqlite3.Error):
            append(settings.db_path, LogEntry(at=_now(), run_id=run_id, op=op,
                   outcome="error" if failed else "ok", error_code=result if failed else None,
                   duration_ms=int((time.perf_counter() - start) * 1000), sizes=sizes))  # fmt: skip
        if failed:
            return JSONResponse({"error": result}, status_code=422 if result == "ALL_SECTIONS_FAILED" else 500)
        with contextlib.suppress(sqlite3.Error):  # ADR-0015: the paper's sections take the new summary
            await run_in_threadpool(graph.link, text.doi_norm, run_id)
        later = BackgroundTask(after_summary, text, key, run_id) if key else None  # nobody waits on these calls
        return JSONResponse(result.model_dump(mode="json"), background=later)

    def after_summary(text: ArticleText, key: str, run_id: str) -> None:
        """AI on only, after the answer: the internal claim links (ADR-0015 increment 4), then the paper's ideas
        (KG2), read section by section and stored in the graph."""
        with contextlib.suppress(sqlite3.Error):
            p = links.pack(settings.db_path, text.doi_norm)
            if isinstance(p, links.LinkPack):
                got, lsizes = links.propose(p, key, provider=chosen, post=slow)
                if isinstance(got, list):
                    graph.store_links(text.doi_norm, got, run_id, lsizes)
                else:
                    append(settings.db_path, LogEntry(at=_now(), run_id=run_id, op="KG1.links", outcome="error",
                           error_code=got, duration_ms=0, sizes=lsizes))  # fmt: skip
        found, sizes = ideas.extract(text, key, provider=chosen, post=slow)
        with contextlib.suppress(sqlite3.Error):
            graph.store_ideas(text.doi_norm, found, text.references, run_id, sizes)

    @app.get("/api/v1/provider")
    def provider() -> dict[str, object]:
        """D44/D45: the provider and models used to summarise, and whether a key is saved. Never the key."""
        return {"provider": chosen, "models": list(llm.PROVIDERS[chosen].models), "keySet": bool(api_key())}

    @app.post("/api/v1/provider/key")
    async def save_key(request: Request) -> JSONResponse:
        try:
            body = KeyBody.model_validate(await request.json())
        except (ValidationError, ValueError):
            return JSONResponse({"error": "BAD_KEY"}, status_code=422)
        if not body.acknowledged:
            return JSONResponse({"error": "NOT_ACKNOWLEDGED"}, status_code=422)
        if not keystore.set(chosen, body.key):
            return JSONResponse({"error": "KEYCHAIN_UNAVAILABLE"}, status_code=503)
        return JSONResponse({"keySet": True})

    @app.post("/api/v1/provider/key/delete")
    def delete_key() -> dict[str, bool]:
        keystore.delete(chosen)
        return {"keySet": False}

    @app.post("/api/v1/forget")
    def forget(doi: str = "") -> JSONResponse:
        """D46 "Olvidar este artículo": the paper's graph, its text and model drafts in memory and every stored Summary
        of it."""
        if not DOI.fullmatch(doi):
            return JSONResponse({"error": "BAD_DOI"}, status_code=400)
        graph_store.forget(settings.db_path, doi)
        validate.forget(settings.db_path, doi)
        llm.forget(doi)
        return JSONResponse({"doi": doi, "forgotten": True})

    @app.get("/api/v1/criba")
    def criba(request: Request, doi: str = "", q: str = "", arg: str | None = None) -> JSONResponse:
        """KG1: answers one criba question from the stored graph. A paper never built is built first from its
        OpenAlex abstract (OP3; only the DOI goes out); full text sent to POST /api/v1/graph replaces it."""
        if not DOI.fullmatch(doi):
            return JSONResponse({"error": "BAD_DOI"}, status_code=400)
        result = criba_answer(settings.db_path, doi, q, arg)
        if result == "NOT_BUILT":
            if refused := build_from_abstract(doi, request.state.run_id):
                return refused
            result = criba_answer(settings.db_path, doi, q, arg)
        if isinstance(result, str):
            return JSONResponse({"error": result}, status_code=404 if result == "NOT_BUILT" else 400)
        return JSONResponse(result.model_dump(mode="json"))

    def build_from_abstract(doi: str, run_id: str) -> JSONResponse | None:
        """A paper never built is built from its OpenAlex abstract (OP3; only the DOI goes out)."""
        resolved = resolver.resolve(doi, run_id)
        if isinstance(resolved, str):
            return JSONResponse({"error": resolved}, status_code=ARTICLE_ERRORS[resolved])
        graph.build(abstract_text(resolved.article), run_id)
        return None

    @app.post("/api/v1/criba/free")
    async def criba_free(request: Request, doi: str = "", ai: int = 0) -> JSONResponse:
        """ADR-0013: a free-form question, in the body (never in a URL or a log), answered by the model from one
        evidence pack of this paper's graph nodes; only claims `qa.check` supports come back. The model is asked only
        with `ai=1` and a key (ADR-0008)."""
        start = time.perf_counter()
        if not DOI.fullmatch(doi):
            return JSONResponse({"error": "BAD_DOI"}, status_code=400)
        try:
            question = QuestionBody.model_validate(await request.json()).question
        except (ValidationError, ValueError):
            return JSONResponse({"error": "BAD_BODY"}, status_code=422)
        key = api_key() if ai == 1 else None
        if not key:
            return JSONResponse({"error": "AI_OFF"}, status_code=409)
        run_id = request.state.run_id
        p = qa.pack(settings.db_path, doi, question, llm.BUDGET_CHARS)
        if p == "NOT_BUILT":
            if refused := await run_in_threadpool(build_from_abstract, doi, run_id):
                return refused
            p = qa.pack(settings.db_path, doi, question, llm.BUDGET_CHARS)
        if isinstance(p, str):
            return JSONResponse({"error": p}, status_code=404 if p == "NOT_BUILT" else 400)
        timed = llm_post or llm.timed_post(time.monotonic() + llm.QUESTION_DEADLINE_S)  # KGQ-RES-01: 180 s a try, 5 min
        items, sizes = await run_in_threadpool(qa.ask, p, key, provider=chosen, post=timed)
        failed = isinstance(items, str)
        with contextlib.suppress(sqlite3.Error):
            append(settings.db_path, LogEntry(at=_now(), run_id=run_id, op="KGQ.ask",
                   outcome="error" if failed else "ok", error_code=items if failed else None,
                   duration_ms=int((time.perf_counter() - start) * 1000), sizes=sizes))  # fmt: skip
        if isinstance(items, str):
            return JSONResponse({"error": items}, status_code=502)
        found = CribaAnswer(question="FREE", doi=doi, items=items, notFound=not items,
                            landscape=p.landscapeStatus, textSource=p.textSource)  # type: ignore[arg-type]  # fmt: skip
        return JSONResponse(found.model_dump(mode="json"))

    # Route names for the log; never log the raw (attacker-controlled) path.
    op_names = {getattr(r, "path", ""): getattr(r, "name", "") for r in app.routes}

    def guard(request: Request) -> tuple[int, str] | None:
        """(status, code) to refuse the request, or None to let it through. Order matters."""
        if request.headers.get("host", "") not in hosts:
            return 403, "FORBIDDEN_HOST"
        origin = request.headers.get("origin")
        if origin is not None and origin not in origins:
            return 403, "FORBIDDEN_ORIGIN"
        if request.method == "OPTIONS":
            return None  # preflight carries no token by design
        if request.method in BODY_METHODS:
            length = request.headers.get("content-length")
            if length is None:
                return 411, "LENGTH_REQUIRED"
            if not length.isdigit():
                return 400, "BAD_REQUEST"
            if int(length) > settings.max_body_bytes:
                return 413, "BODY_TOO_LARGE"
        if request.url.path == PAIR_PATH and request.method == "POST":
            # ADR-0014 B: the token goes only to an allowed extension; a missing Origin, a web page or the backend's
            # own web-app origin never gets it. The Host and Origin checks above already ran.
            return None if origin is not None and origin in extension_origins else (403, "FORBIDDEN_ORIGIN")
        if request.url.path not in PUBLIC_PATHS and not token_matches(request.headers.get("x-bvg-token"), token):
            return 401, "UNAUTHORIZED"
        return None

    @app.middleware("http")
    async def boundary(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        start = time.perf_counter()
        given_run_id = request.headers.get("x-bvg-run-id")
        run_id = given_run_id if given_run_id is not None and is_run_id(given_run_id) else new_run_id()
        request.state.run_id = run_id

        denied = guard(request)
        if denied is not None:
            response: Response = JSONResponse({"error": denied[1]}, status_code=denied[0])
        elif request.method == "OPTIONS":
            response = Response(status_code=204)
        else:
            response = await call_next(request)

        origin = request.headers.get("origin")
        if origin is not None and origin in origins:
            response.headers["Access-Control-Allow-Origin"] = origin
            response.headers["Vary"] = "Origin"
            if request.method == "OPTIONS":
                response.headers.update(CORS_HEADERS)

        error_code = denied[1] if denied else f"HTTP_{response.status_code}" if response.status_code >= 400 else None
        entry = LogEntry(
            at=_now(),
            run_id=run_id,
            op=op_names.get(request.url.path) or "unrouted",
            duration_ms=int((time.perf_counter() - start) * 1000),
            outcome="ok" if response.status_code < 400 else "error",
            error_code=error_code,
            status=response.status_code,
        )
        # Logging must never break the request it observes.
        # ponytail: synchronous SQLite write per request; fine for one local user. Queue it if latency matters.
        with contextlib.suppress(sqlite3.Error):
            append(settings.db_path, entry)
        response.headers["X-BVG-Run-Id"] = run_id
        return response

    return app
