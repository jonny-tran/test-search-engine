from __future__ import annotations

from fastapi import APIRouter, File, HTTPException, Query, UploadFile

from app.core.constants import DEFAULT_NEARBY_RADIUS_KM
from app.db.session import get_pool
from app.models.dance import SearchResponse
from app.services.search.text_service import TextSearchService
from app.services.search.visual_service import VisualSearchService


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


@router.post("/search/visual", response_model=SearchResponse)
async def visual_search(image: UploadFile = File(..., description="Ảnh đầu vào để visual search")) -> SearchResponse:
    if not image.content_type or not image.content_type.startswith("image/"):
        raise HTTPException(status_code=400, detail="File tải lên phải là ảnh.")

    image_content = await image.read()
    if not image_content:
        raise HTTPException(status_code=400, detail="File ảnh rỗng.")

    pool = await get_pool()
    service = VisualSearchService(pool)
    return await service.search(image_content=image_content)

