from __future__ import annotations

import asyncpg

from app.db.session import search_dances_by_mood
from app.models.dance import DanceHit, SearchResponse
from app.services.search.base import BaseSearchService
from app.utils.geo import haversine_km


class EmotionSearchService(BaseSearchService):
    def __init__(self, pool: asyncpg.Pool):
        self._pool = pool

    async def search(
        self,
        *,
        emotion: str,
        lat: float | None = None,
        lon: float | None = None,
        limit: int = 20,
        **kwargs,
    ) -> SearchResponse:
        emotion_norm = emotion.strip().lower()
        if not emotion_norm:
            return SearchResponse(
                query="",
                hits=[],
                extracted_locations=[],
                extracted_regions=[],
                extracted_festive=[],
                intent_near_me=False,
                intent_broad_search=False,
            )

        rows = await search_dances_by_mood(self._pool, emotion_norm, limit=limit)
        hits: list[DanceHit] = []
        for row in rows:
            la, lo = row.get("latitude"), row.get("longitude")
            distance_km: float | None = None
            distance_score = 0.5
            if lat is not None and lon is not None and la is not None and lo is not None:
                distance_km = round(haversine_km(lat, lon, float(la), float(lo)), 2)
                distance_score = 1.0 / (1.0 + (distance_km / 120.0))

            mood_score = float(row.get("mood_score") or 0.0)
            score = min(1.0, 0.75 * mood_score + 0.25 * distance_score)
            hits.append(
                DanceHit(
                    id=int(row["id"]),
                    name=str(row["name"]),
                    description=str(row.get("description", "")),
                    province=str(row.get("province", "")),
                    region=str(row.get("region", "")),
                    festive_season=str(row.get("festive_season", "")),
                    latitude=float(la) if la is not None else None,
                    longitude=float(lo) if lo is not None else None,
                    score=round(score, 4),
                    distance_km=distance_km,
                )
            )

        if lat is not None and lon is not None:
            hits.sort(
                key=lambda h: (
                    h.distance_km is None,
                    h.distance_km if h.distance_km is not None else 1e9,
                    -h.score,
                )
            )
        else:
            hits.sort(key=lambda h: -h.score)

        return SearchResponse(
            query=emotion_norm,
            hits=hits,
            extracted_locations=[],
            extracted_regions=[],
            extracted_festive=[],
            intent_near_me=lat is not None and lon is not None,
            intent_broad_search=False,
        )
