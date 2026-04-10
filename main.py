from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.v1.endpoints.search import router as search_router
from app.db.session import close_pool


@asynccontextmanager
async def lifespan(app: FastAPI):
    yield
    await close_pool()


app = FastAPI(
    title="Dancestry Search API",
    description="Service-Oriented Search Engine (Text Search hiện tại, mở rộng cho Emotion/Humming/Visual).",
    lifespan=lifespan,
)

app.include_router(search_router)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}
