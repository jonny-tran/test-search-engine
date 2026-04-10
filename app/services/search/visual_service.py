from __future__ import annotations

import base64
import re
from typing import Any

import asyncpg
import httpx
from unidecode import unidecode

from app.core.config import get_settings
from app.db.session import search_trgm_name
from app.models.dance import DanceHit, SearchResponse
from app.services.search.base import BaseSearchService

LABEL_ALIAS_MAP: dict[str, str] = {
    "mua_lan": "Múa lân",
    "cong_chieng": "Cồng chiêng Tây Nguyên",
}


class VisualSearchService(BaseSearchService):
    def __init__(self, pool: asyncpg.Pool):
        self._pool = pool
        self._settings = get_settings()

    async def search(self, image_content: bytes, **kwargs: Any) -> SearchResponse:
        if not image_content:
            return SearchResponse(
                query="visual_search",
                hits=[],
                extracted_locations=[],
                extracted_regions=[],
                extracted_festive=[],
                intent_near_me=False,
                intent_broad_search=False,
            )

        try:
            result = await self._call_roboflow(image_content)
        except httpx.HTTPStatusError as exc:
            raise RuntimeError(f"Roboflow API error: {exc.response.text}") from exc
        except httpx.HTTPError as exc:
            raise RuntimeError(f"Roboflow request failed: {exc}") from exc

        return await self._process_roboflow_result(result)

    async def _call_roboflow(self, image_content: bytes) -> dict[str, Any]:
        if (
            not self._settings.roboflow_api_key.strip()
            or not self._settings.roboflow_workspace.strip()
            or not self._settings.roboflow_workflow_id.strip()
        ):
            raise RuntimeError("Thiếu cấu hình ROBOFLOW_* trong .env.")

        image_base64 = base64.b64encode(image_content).decode("utf-8")
        url = (
            f"https://api.roboflow.com/workflows/"
            f"{self._settings.roboflow_workspace}/{self._settings.roboflow_workflow_id}/run"
        )
        params = {"api_key": self._settings.roboflow_api_key}
        payload = {
            "inputs": {
                "image": {
                    "type": "base64",
                    "value": image_base64,
                }
            }
        }

        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(
                url,
                params=params,
                json=payload,
            )
            response.raise_for_status()
            return response.json()

    def _extract_labels_with_confidence(self, payload: Any) -> list[tuple[str, float]]:
        found: list[tuple[str, float]] = []

        def parse_prediction(pred: dict[str, Any]) -> None:
            label_raw = pred.get("class_name") or pred.get("class") or pred.get("label") or pred.get("name")
            conf_raw = pred.get("confidence")
            if isinstance(label_raw, str) and label_raw.strip():
                confidence = float(conf_raw) if isinstance(conf_raw, (int, float)) else 0.0
                found.append((label_raw.strip(), max(0.0, min(1.0, confidence))))

        def walk(node: Any) -> None:
            if isinstance(node, dict):
                preds = node.get("predictions")
                if isinstance(preds, list):
                    for pred in preds:
                        if isinstance(pred, dict):
                            parse_prediction(pred)
                parse_prediction(node)
                for value in node.values():
                    walk(value)
                return
            if isinstance(node, list):
                for item in node:
                    walk(item)

        walk(payload)
        return found

    def _canonicalize_label_key(self, raw_label: str) -> str:
        cleaned = raw_label.strip().lower()
        cleaned = cleaned.replace("-", "_").replace(" ", "_")
        cleaned = re.sub(r"_+", "_", cleaned)
        return cleaned

    def _normalize_label(self, raw_label: str) -> str:
        alias_key = self._canonicalize_label_key(raw_label)
        mapped = LABEL_ALIAS_MAP.get(alias_key, raw_label.strip())
        return re.sub(r"\s+", " ", mapped).strip()

    async def _process_roboflow_result(self, result: dict[str, Any]) -> SearchResponse:
        label_conf_pairs = self._extract_labels_with_confidence(result)
        if not label_conf_pairs:
            return SearchResponse(
                query="visual_search",
                hits=[],
                extracted_locations=[],
                extracted_regions=[],
                extracted_festive=[],
                intent_near_me=False,
                intent_broad_search=False,
            )

        best_conf_by_label: dict[str, float] = {}
        for raw_label, conf in label_conf_pairs:
            normalized_label = self._normalize_label(raw_label)
            best_conf_by_label[normalized_label] = max(best_conf_by_label.get(normalized_label, 0.0), conf)

        by_id: dict[int, DanceHit] = {}
        for normalized_label, conf in best_conf_by_label.items():
            ascii_query = unidecode(normalized_label).lower()
            rows = await search_trgm_name(self._pool, ascii_query, threshold=0.08)
            for row in rows:
                rid = int(row["id"])
                trgm = float(row.get("trgm_sim") or 0.0)
                score = round(min(1.0, max(0.0, 0.7 * conf + 0.3 * trgm)), 4)
                hit = DanceHit(
                    id=rid,
                    name=str(row["name"]),
                    description=str(row.get("description", "")),
                    province=str(row.get("province", "")),
                    region=str(row.get("region", "")),
                    festive_season=str(row.get("festive_season", "")),
                    latitude=float(row["latitude"]) if row.get("latitude") is not None else None,
                    longitude=float(row["longitude"]) if row.get("longitude") is not None else None,
                    score=score,
                    distance_km=None,
                )
                existing = by_id.get(rid)
                if existing is None or hit.score > existing.score:
                    by_id[rid] = hit

        hits = sorted(by_id.values(), key=lambda h: h.score, reverse=True)
        return SearchResponse(
            query=", ".join(sorted(best_conf_by_label.keys(), key=lambda x: x.lower())),
            hits=hits,
            extracted_locations=[],
            extracted_regions=[],
            extracted_festive=[],
            intent_near_me=False,
            intent_broad_search=False,
        )
