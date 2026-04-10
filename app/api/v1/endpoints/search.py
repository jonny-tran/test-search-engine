from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from app.core.constants import DEFAULT_NEARBY_RADIUS_KM
from app.db.session import get_pool
from app.models.dance import SearchResponse
from app.services.search.text_service import TextSearchService


router = APIRouter(tags=["search"])


@router.get("/search", response_model=SearchResponse)
async def search(
    q: str = Query("", description="Câu truy vấn tự nhiên / typo"),
    lat: float | None = Query(None),
    lon: float | None = Query(None),
    nearby_radius_km: float = Query(
        DEFAULT_NEARBY_RADIUS_KM, ge=1.0, le=500.0, description="Bán kính lọc near-me (km)"
    ),
) -> SearchResponse:
    if (lat is None) != (lon is None):
        raise HTTPException(status_code=400, detail="Cần cả lat và lon hoặc bỏ cả hai.")

    pool = await get_pool()
    service = TextSearchService(pool)
    return await service.search(q=q, lat=lat, lon=lon, nearby_radius_km=nearby_radius_km)

