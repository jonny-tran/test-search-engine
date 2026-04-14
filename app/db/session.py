"""
Kết nối bất đồng bộ tới Neon PostgreSQL qua asyncpg pool.

Thiết kế để DI: endpoint/service lấy pool thông qua get_pool().
"""

from __future__ import annotations

from typing import Any

import asyncpg

from app.core.config import get_settings


_pool: asyncpg.Pool | None = None


async def get_pool() -> asyncpg.Pool:
    global _pool
    if _pool is None:
        s = get_settings()
        if not s.database_url.strip():
            raise RuntimeError("Thiếu DATABASE_URL trong .env — hãy dán connection string Neon.")
        _pool = await asyncpg.create_pool(
            dsn=s.database_url.strip(),
            min_size=1,
            max_size=10,
            ssl=True,
            statement_cache_size=0,
        )
    return _pool


async def close_pool() -> None:
    global _pool
    if _pool is not None:
        await _pool.close()
        _pool = None


async def search_fts(pool: asyncpg.Pool, plain_query: str) -> list[dict[str, Any]]:
    sql = """
    SELECT
      id,
      name,
      description,
      province,
      region,
      festive_season,
      latitude,
      longitude,
      ts_rank_cd(search_vector, query, 32) AS fts_rank
    FROM dances,
      plainto_tsquery('simple', $1) AS query
    WHERE search_vector @@ query
    ORDER BY fts_rank DESC NULLS LAST
    LIMIT 50
    """
    async with pool.acquire() as conn:
        rows = await conn.fetch(sql, plain_query)
    return [dict(r) for r in rows]


async def search_trgm_name(pool: asyncpg.Pool, pattern: str, threshold: float = 0.12) -> list[dict[str, Any]]:
    sql = """
    SELECT
      id,
      name,
      description,
      province,
      region,
      festive_season,
      latitude,
      longitude,
      similarity(unaccent(lower(name)), unaccent(lower($1::text))) AS trgm_sim
    FROM dances
    WHERE similarity(unaccent(lower(name)), unaccent(lower($1::text))) > $2
    ORDER BY trgm_sim DESC NULLS LAST
    LIMIT 50
    """
    async with pool.acquire() as conn:
        rows = await conn.fetch(sql, pattern, threshold)
    return [dict(r) for r in rows]


async def fetch_all_dances(pool: asyncpg.Pool) -> list[dict[str, Any]]:
    sql = """
    SELECT id, name, description, province, region, festive_season, latitude, longitude
    FROM dances
    """
    async with pool.acquire() as conn:
        rows = await conn.fetch(sql)
    return [dict(r) for r in rows]


async def search_dances_by_mood(pool: asyncpg.Pool, emotion: str, limit: int = 50) -> list[dict[str, Any]]:
    emo = emotion.strip().lower()
    emo_nospace = emo.replace(" ", "")
    if not emo:
        return []
    sql = """
    SELECT
      id,
      name,
      description,
      mood_tags,
      province,
      region,
      festive_season,
      latitude,
      longitude,
      CASE
        WHEN EXISTS (
          SELECT 1
          FROM unnest(string_to_array(lower(replace(mood_tags, ' ', '')), ',')) AS tag
          WHERE tag = $2
        ) THEN 1.0
        WHEN lower(mood_tags) LIKE '%' || $1 || '%' THEN 0.85
        ELSE 0.0
      END AS mood_score
    FROM dances
    WHERE lower(mood_tags) LIKE '%' || $1 || '%'
       OR EXISTS (
          SELECT 1
          FROM unnest(string_to_array(lower(replace(mood_tags, ' ', '')), ',')) AS tag
          WHERE tag = $2
       )
    ORDER BY mood_score DESC, id
    LIMIT $3
    """
    async with pool.acquire() as conn:
        rows = await conn.fetch(sql, emo, emo_nospace, limit)
    return [dict(r) for r in rows]


async def fetch_dances_by_geo(
    pool: asyncpg.Pool,
    regions: list[str],
    provinces: list[str],
) -> list[dict[str, Any]]:
    if not regions and not provinces:
        return []
    r_arr = regions or []
    p_arr = provinces or []
    sql = """
    SELECT id, name, description, province, region, festive_season, latitude, longitude
    FROM dances
    WHERE (cardinality($1::text[]) > 0 AND region = ANY($1::text[]))
       OR (cardinality($2::text[]) > 0 AND province = ANY($2::text[]))
    ORDER BY id
    """
    async with pool.acquire() as conn:
        rows = await conn.fetch(sql, r_arr, p_arr)
    return [dict(r) for r in rows]

