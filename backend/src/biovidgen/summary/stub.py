"""OP5 P0 stub (plan §4): deterministic SectionDrafts with no model call, so the summary path
(page text → drafts → OP5V → stored Summary → panel) runs end to end before any provider exists.
ponytail: replaced by the provider chain in P3; the drafts' shape is the contract that stays."""

import hashlib
import re

from .contracts import ArticleText, ProviderMeta
from .evidence import MAX_CHARS, MIN_CHARS, MIN_WORDS
from .normaliser import NORMALISER_VERSION

PENDING = "[pendiente]"
MODEL_ID = "stub-1"
# summary slot → sections it draws on, in order of preference
SOURCES = {"methodology": ("methods",), "results": ("results",), "conclusions": ("conclusions", "discussion")}
_ENDS = re.compile(r"[.!?][\"'\u201d\u2019)\]]*$")
_SENTENCE = re.compile(r"(?<=[.!?])\s+|\n\s*\n")  # sentence end or block break (subheadings)


def first_sentence(text: str) -> str | None:
    """The first sentence OP5V would accept as a quote (length and word bounds), else None.
    A candidate ending in . ! ? (or a closing bracket/quote after one) wins over a subheading-like one."""
    fits = [
        c
        for c in (s.strip() for s in _SENTENCE.split(text))
        if MIN_CHARS <= len(c) <= MAX_CHARS and len(c.split()) >= MIN_WORDS
    ]
    return next((c for c in fits if _ENDS.search(c)), fits[0] if fits else None)


def drafts(text: ArticleText) -> dict:
    out = []
    for slot, names in SOURCES.items():
        quotes = ((n, first_sentence(text.sections[n].text)) for n in names if n in text.sections)
        found = next(((n, q) for n, q in quotes if q), None)
        if found is None:
            out.append({"section": slot, "summaryEs": PENDING, "evidence": [], "notReported": True})
        else:
            out.append({"section": slot, "summaryEs": PENDING, "evidence": [{"quote": found[1], "section": found[0]}]})
    return {"sections": out}


def meta(text: ArticleText) -> ProviderMeta:
    version = hashlib.sha256(f"{MODEL_ID}|{NORMALISER_VERSION}|{text.headingsVersion}".encode()).hexdigest()[:16]
    return ProviderMeta(provider="stub", modelId=MODEL_ID, promptHash="none", pipelineVersion=version)
