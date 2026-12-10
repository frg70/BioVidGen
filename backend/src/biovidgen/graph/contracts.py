"""KG1 contracts (ADR-0012 A). Answers carry provenance on every item; nothing here rates a paper (rule 10)."""

from typing import Literal

from pydantic import BaseModel, ConfigDict

from ..summary.contracts import SectionName

GRAPH_SCHEMA_VERSION = 1
Provenance = Literal["paper", "landscape", "background"]
Landscape = Literal["ok", "unavailable"]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Quote(_Model):
    """A sentence of the paper. Offsets are UTF-16 units into ArticleText.sections[section].text, like OP5V."""

    section: SectionName
    start: int
    end: int
    text: str


class Source(_Model):
    openalexId: str | None = None
    doi: str | None = None
    year: int | None = None


class Item(_Model):
    text: str
    provenance: Provenance
    key: str | None = None
    quote: Quote | None = None
    source: Source | None = None


class CribaAnswer(_Model):
    schemaVersion: Literal[1] = 1
    question: str
    doi: str
    items: list[Item]
    notFound: bool  # "no se encontró en el texto disponible", never "does not exist"
    landscape: Landscape
    textSource: Literal["dom", "oa_xml", "pdfjs", "abstract_only"]  # abstract_only: built from the OpenAlex abstract


class BuildSummary(_Model):
    doi: str
    facts: int
    abbreviations: list[str]
    landscape: Landscape
    saved: bool
