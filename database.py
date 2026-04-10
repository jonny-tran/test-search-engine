"""
Shim tương thích ngược.

Code mới nằm ở `app/db/session.py` và `app/core/config.py`.
Giữ file này để các script cũ (nếu có) không bị gãy import.
"""

from __future__ import annotations

from app.core.config import Settings, get_settings
from app.db.session import (
    close_pool,
    fetch_all_dances,
    fetch_dances_by_geo,
    get_pool,
    search_fts,
    search_trgm_name,
)

__all__ = [
    "Settings",
    "get_settings",
    "get_pool",
    "close_pool",
    "search_fts",
    "search_trgm_name",
    "fetch_all_dances",
    "fetch_dances_by_geo",
]
