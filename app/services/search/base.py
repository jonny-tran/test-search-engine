from __future__ import annotations

from abc import ABC, abstractmethod

from app.models.dance import SearchResponse


class BaseSearchService(ABC):
    """Interface cho các loại Search Service (text/emotion/humming/visual...)."""

    @abstractmethod
    async def search(self, **kwargs) -> SearchResponse:  # pragma: no cover
        raise NotImplementedError

