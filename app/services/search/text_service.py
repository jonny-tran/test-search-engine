"""
TextSearchService: giữ nguyên logic Text Search (FTS + fuzzy + GPS ranking) nhưng đóng gói theo service.
"""

from __future__ import annotations

from typing import Any

import asyncpg
from rapidfuzz.distance import Levenshtein

from app.core.constants import DEFAULT_NEARBY_RADIUS_KM
from app.db.session import fetch_all_dances, fetch_dances_by_geo, search_fts, search_trgm_name
from app.models.dance import DanceHit, SearchResponse
from app.models.intent import ExtractedIntent
from app.nlp.engine import (
    build_fts_plain_query,
    effective_fuzzy_tokens,
    extract_entities,
    normalize_ascii_lower,
    row_matches_intent,
    row_matches_location,
    tokenize_vi,
)
from app.services.search.base import BaseSearchService
from app.utils.geo import haversine_km


def _norm_fts(batch: list[dict[str, Any]]) -> dict[int, float]:
    ranks = [float(r["fts_rank"]) for r in batch if r.get("fts_rank") is not None]
    if not ranks:
        return {}
    m = max(ranks) or 1.0
    out: dict[int, float] = {}
    for r in batch:
        rid = int(r["id"])
        fr = r.get("fts_rank")
        val = float(fr) / m if fr is not None else 0.0
        out[rid] = max(out.get(rid, 0.0), val)
    return out


def _dedupe_trgm_max(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    by_id: dict[int, dict[str, Any]] = {}
    for r in rows:
        rid = int(r["id"])
        sim = float(r.get("trgm_sim") or 0.0)
        if rid not in by_id or sim > float(by_id[rid].get("trgm_sim") or 0.0):
            by_id[rid] = r
    return list(by_id.values())


def compute_token_fuzzy_scores(all_rows: list[dict[str, Any]], query_tokens: list[str]) -> dict[int, float]:
    if not query_tokens:
        return {}
    out: dict[int, float] = {}
    for r in all_rows:
        rid = int(r["id"])
        name = str(r["name"])
        name_words = [normalize_ascii_lower(w) for w in tokenize_vi(name) if w.strip()]
        if not name_words:
            name_words = [normalize_ascii_lower(name)]
        name_full = normalize_ascii_lower(name)
        per: list[float] = []
        for qt in query_tokens:
            best_w = max((float(Levenshtein.normalized_similarity(qt, nw)) for nw in name_words), default=0.0)
            best_all = float(Levenshtein.normalized_similarity(qt, name_full))
            per.append(max(best_w, best_all))
        out[rid] = sum(per) / len(per)
    return out


def _merge_candidates(
    fts_rows: list[dict[str, Any]],
    trgm_rows: list[dict[str, Any]],
    all_rows: list[dict[str, Any]],
    plain: str,
    token_fuzzy_by_id: dict[int, float],
) -> dict[int, dict[str, Any]]:
    qn = normalize_ascii_lower(plain)
    by_id: dict[int, dict[str, Any]] = {}
    fts_norm = _norm_fts(fts_rows)

    def ensure(rid: int) -> dict[str, Any]:
        if rid not in by_id:
            by_id[rid] = {"fts_n": 0.0, "trgm": 0.0, "fuzzy": 0.0, "row": None}
        return by_id[rid]

    for r in fts_rows:
        rid = int(r["id"])
        b = ensure(rid)
        b["fts_n"] = max(b["fts_n"], fts_norm.get(rid, 0.0))
        b["row"] = r

    for r in trgm_rows:
        rid = int(r["id"])
        b = ensure(rid)
        b["trgm"] = max(b["trgm"], float(r.get("trgm_sim") or 0.0))
        if b["row"] is None:
            b["row"] = r

    id_to_full = {int(r["id"]): r for r in all_rows}
    for r in all_rows:
        rid = int(r["id"])
        name_n = normalize_ascii_lower(str(r["name"]))
        lev_whole = float(Levenshtein.normalized_similarity(qn, name_n))
        tok = token_fuzzy_by_id.get(rid, 0.0)
        lev = max(lev_whole, tok)
        if rid not in by_id and lev < 0.2:
            continue
        b = ensure(rid)
        b["fuzzy"] = max(b["fuzzy"], lev)
        if b["row"] is None:
            b["row"] = r

    for rid, b in by_id.items():
        if b["row"] is None:
            b["row"] = id_to_full.get(rid)
        elif b["row"] is not None and "description" not in b["row"]:
            b["row"] = id_to_full.get(rid, b["row"])

    return by_id


def _location_match_score(province: str, region: str, intent: ExtractedIntent) -> float:
    if not intent.locations and not intent.regions:
        return 1.0
    return 1.0 if row_matches_location(province, region, intent) else 0.0


def _distance_score(user_lat: float | None, user_lon: float | None, row: dict[str, Any]) -> float:
    if user_lat is None or user_lon is None:
        return 0.5
    la, lo = row.get("latitude"), row.get("longitude")
    if la is None or lo is None:
        return 0.0
    d = haversine_km(user_lat, user_lon, float(la), float(lo))
    return float(1.0 / (1.0 + d / 120.0))


def _final_score(fuzzy: float, loc: float, dist: float, *, broad_search: bool) -> float:
    if broad_search:
        return min(1.0, 0.2 * fuzzy + 0.3 * loc + 0.5 * dist)
    return min(1.0, 0.4 * fuzzy + 0.3 * loc + 0.3 * dist)


def _is_named_query(tokens_fuzz: list[str], intent: ExtractedIntent) -> bool:
    return bool(tokens_fuzz) and not intent.is_search_all


def _apply_nearby_filter(
    hits: list[DanceHit],
    *,
    intent: ExtractedIntent,
    user_lat: float | None,
    user_lon: float | None,
    named_query: bool,
    nearby_radius_km: float,
) -> list[DanceHit]:
    if not intent.is_near_me or user_lat is None or user_lon is None or named_query:
        return hits
    return [h for h in hits if h.distance_km is not None and h.distance_km <= nearby_radius_km]


def _rows_to_hits(
    rows: list[dict[str, Any]],
    intent: ExtractedIntent,
    user_lat: float | None,
    user_lon: float | None,
    *,
    fuzzy_floor: float,
) -> list[DanceHit]:
    hits: list[DanceHit] = []
    for row in rows:
        if not row_matches_intent(
            str(row.get("province", "")),
            str(row.get("region", "")),
            str(row.get("festive_season", "")),
            intent,
        ):
            continue
        loc_s = _location_match_score(str(row.get("province", "")), str(row.get("region", "")), intent)
        dist_s = _distance_score(user_lat, user_lon, row)
        sc = _final_score(fuzzy_floor, loc_s, dist_s, broad_search=intent.is_search_all)
        la, lo = row.get("latitude"), row.get("longitude")
        dist_km: float | None = None
        if user_lat is not None and user_lon is not None and la is not None and lo is not None:
            dist_km = round(haversine_km(user_lat, user_lon, float(la), float(lo)), 2)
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
                score=round(sc, 4),
                distance_km=dist_km,
            )
        )
    return hits


def _sort_hits(hits: list[DanceHit], intent: ExtractedIntent, user_lat: float | None, user_lon: float | None) -> None:
    def intent_rank(h: DanceHit) -> int:
        return 1 if _location_match_score(h.province, h.region, intent) > 0 else 0

    if user_lat is not None and user_lon is not None:
        hits.sort(
            key=lambda h: (
                h.distance_km is None,
                h.distance_km if h.distance_km is not None else 1e9,
                -intent_rank(h),
                -h.score,
            )
        )
    else:
        hits.sort(key=lambda h: (-intent_rank(h), -h.score))


class TextSearchService(BaseSearchService):
    def __init__(self, pool: asyncpg.Pool):
        self._pool = pool

    async def search(
        self,
        *,
        q: str,
        lat: float | None,
        lon: float | None,
        nearby_radius_km: float = DEFAULT_NEARBY_RADIUS_KM,
    ) -> SearchResponse:
        intent = extract_entities(q)
        plain = build_fts_plain_query(q)
        tokens_fuzz = effective_fuzzy_tokens(q, plain, intent)
        named_query = _is_named_query(tokens_fuzz, intent)

        all_rows = await fetch_all_dances(self._pool)
        token_fuzz_map = compute_token_fuzzy_scores(all_rows, tokens_fuzz)

        if intent.is_near_me and lat is not None and lon is not None and not tokens_fuzz:
            hits = _rows_to_hits(all_rows, intent, lat, lon, fuzzy_floor=0.15)
            hits = _apply_nearby_filter(
                hits,
                intent=intent,
                user_lat=lat,
                user_lon=lon,
                named_query=named_query,
                nearby_radius_km=nearby_radius_km,
            )
            _sort_hits(hits, intent, lat, lon)
            return SearchResponse(
                query=q,
                hits=hits,
                extracted_locations=intent.locations,
                extracted_regions=intent.regions,
                extracted_festive=intent.festive_hints,
                intent_near_me=intent.is_near_me,
                intent_broad_search=intent.is_search_all,
            )

        if (intent.locations or intent.regions) and not tokens_fuzz:
            geo_rows = await fetch_dances_by_geo(self._pool, intent.regions, intent.locations)
            hits = _rows_to_hits(geo_rows, intent, lat, lon, fuzzy_floor=0.2)
            hits = _apply_nearby_filter(
                hits,
                intent=intent,
                user_lat=lat,
                user_lon=lon,
                named_query=named_query,
                nearby_radius_km=nearby_radius_km,
            )
            _sort_hits(hits, intent, lat, lon)
            return SearchResponse(
                query=q,
                hits=hits,
                extracted_locations=intent.locations,
                extracted_regions=intent.regions,
                extracted_festive=intent.festive_hints,
                intent_near_me=intent.is_near_me,
                intent_broad_search=intent.is_search_all,
            )

        if not plain.strip():
            return SearchResponse(
                query=q,
                hits=[],
                extracted_locations=intent.locations,
                extracted_regions=intent.regions,
                extracted_festive=intent.festive_hints,
                intent_near_me=intent.is_near_me,
                intent_broad_search=intent.is_search_all,
            )

        fts_rows = await search_fts(self._pool, plain)
        trgm_acc: list[dict[str, Any]] = []
        if not fts_rows:
            for tok in tokens_fuzz:
                trgm_acc.extend(await search_trgm_name(self._pool, tok, threshold=0.08))
            trgm_acc.extend(await search_trgm_name(self._pool, plain, threshold=0.1))
        trgm_rows = _dedupe_trgm_max(trgm_acc)

        merged = _merge_candidates(fts_rows, trgm_rows, all_rows, plain, token_fuzz_map)

        hits: list[DanceHit] = []
        for _, meta in merged.items():
            row = meta.get("row")
            if row is None:
                continue
            if not row_matches_intent(
                str(row.get("province", "")),
                str(row.get("region", "")),
                str(row.get("festive_season", "")),
                intent,
            ):
                continue

            fuzzy = float(meta["fuzzy"])
            fts_part = float(meta["fts_n"])
            trgm_part = float(meta["trgm"])
            fuzzy_for_formula = min(1.0, max(fuzzy, trgm_part, 0.85 * fts_part))
            loc_s = _location_match_score(str(row.get("province", "")), str(row.get("region", "")), intent)
            dist_s = _distance_score(lat, lon, row)
            sc = _final_score(fuzzy_for_formula, loc_s, dist_s, broad_search=intent.is_search_all)
            if sc <= 0.0:
                continue

            la, lo = row.get("latitude"), row.get("longitude")
            dist_km: float | None = None
            if lat is not None and lon is not None and la is not None and lo is not None:
                dist_km = round(haversine_km(lat, lon, float(la), float(lo)), 2)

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
                    score=round(sc, 4),
                    distance_km=dist_km,
                )
            )

        if not hits and (intent.locations or intent.regions):
            geo_rows = await fetch_dances_by_geo(self._pool, intent.regions, intent.locations)
            hits = _rows_to_hits(geo_rows, intent, lat, lon, fuzzy_floor=0.18)

        hits = _apply_nearby_filter(
            hits,
            intent=intent,
            user_lat=lat,
            user_lon=lon,
            named_query=named_query,
            nearby_radius_km=nearby_radius_km,
        )
        _sort_hits(hits, intent, lat, lon)

        return SearchResponse(
            query=q,
            hits=hits,
            extracted_locations=intent.locations,
            extracted_regions=intent.regions,
            extracted_festive=intent.festive_hints,
            intent_near_me=intent.is_near_me,
            intent_broad_search=intent.is_search_all,
        )

