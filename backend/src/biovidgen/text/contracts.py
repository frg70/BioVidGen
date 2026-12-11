"""OP4 contracts (D40). The content script sends only visible text, as plain-text blocks in document order."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..graph.contracts import BuildSummary
from ..summary.contracts import SectionName, Text

MAX_BLOCKS = 20_000
HEADINGS = ("h1", "h2", "h3", "h4", "h5", "h6")
Tag = Literal[
    "h1", "h2", "h3", "h4", "h5", "h6", "p", "li", "caption", "figcaption", "td", "th", "dd", "dt", "blockquote", "pre"
]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Block(_Model):
    tag: Tag
    level: Annotated[int, Field(ge=1, le=6)] | None  # the heading level; None for everything else
    text: Annotated[Text, Field(max_length=50_000)]
    # KG2: DOIs of the block's doi.org links (a reference list's "View Article"); never shown, never section text.
    dois: Annotated[list[Annotated[str, Field(max_length=256, pattern=r"^10\.\d{4,9}/\S+$")]], Field(max_length=5)] = []

    @model_validator(mode="after")
    def _level_matches_tag(self) -> "Block":
        expected = int(self.tag[1]) if self.tag in HEADINGS else None
        if self.level != expected:
            raise ValueError("level must be the heading's number, and None for other blocks")
        return self


class TextBlocks(_Model):
    doi: Annotated[Text, Field(max_length=256)]
    lang: Annotated[Text, Field(max_length=35)] | None  # <html lang>
    blocks: Annotated[list[Block], Field(max_length=MAX_BLOCKS)]


class TextSummary(_Model):
    """What POST /api/v1/text answers: sizes, never text."""

    doi: str
    source: Literal["dom", "abstract_only"]
    usable: bool
    truncated: bool
    sections: dict[SectionName, int]  # characters per section
    missing: list[SectionName]
    graph: BuildSummary
