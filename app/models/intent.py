from __future__ import annotations

from pydantic import BaseModel, Field


class ExtractedIntent(BaseModel):
    """Ý định trích từ câu hỏi người dùng."""

    locations: list[str] = Field(default_factory=list)
    regions: list[str] = Field(default_factory=list)
    festive_hints: list[str] = Field(default_factory=list)
    tokens: list[str] = Field(default_factory=list)

    is_near_me: bool = False
    is_search_all: bool = False

