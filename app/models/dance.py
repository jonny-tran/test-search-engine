from __future__ import annotations

from pydantic import BaseModel, Field


class DanceHit(BaseModel):
    id: int
    name: str
    description: str
    province: str
    region: str
    festive_season: str
    latitude: float | None = None
    longitude: float | None = None
    score: float = Field(..., description="Điểm 0..1 theo công thức service")
    distance_km: float | None = Field(None, description="Khoảng cách km nếu có GPS")


class SearchResponse(BaseModel):
    query: str
    hits: list[DanceHit]
    extracted_locations: list[str]
    extracted_regions: list[str]
    extracted_festive: list[str]
    intent_near_me: bool = False
    intent_broad_search: bool = False

