from __future__ import annotations

import asyncio
import os
import re
import tempfile
from typing import Any

import asyncpg
from inference_sdk import InferenceHTTPClient
from unidecode import unidecode

from app.core.config import get_settings
from app.db.session import search_trgm_name
from app.models.dance import DanceHit, SearchResponse
from app.services.search.base import BaseSearchService

LABEL_ALIAS_MAP: dict[str, str] = {
    "mua_lan": "Múa lân",
    "ong_dia": "Múa lân",
    "cong_chien": "Múa Cồng Chiêng Tây Nguyên",
    "cong_chieng": "Múa Cồng Chiêng Tây Nguyên",
    "trang_phuc_dan_toc": "Múa Chăm",
    "le_hoi_cong_chien": "Múa Cồng Chiêng Tây Nguyên",
}

# Mục tiêu: giảm nhiễu, ưu tiên kết quả "đúng và đủ".
MIN_LABEL_CONFIDENCE = 0.35
DB_TRGM_THRESHOLD = 0.22
MIN_FINAL_SCORE = 0.45
MAX_LABELS_TO_USE = 3
MAX_HITS_PER_LABEL = 3
MAX_TOTAL_HITS = 5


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
        except Exception as exc:
            raise RuntimeError(f"Roboflow request failed: {exc}") from exc

        return await self._process_roboflow_result(result)

    async def _call_roboflow(self, image_content: bytes) -> dict[str, Any]:
        if (
            not self._settings.roboflow_api_key.strip()
            or not self._settings.roboflow_workspace.strip()
            or not self._settings.roboflow_workflow_id.strip()
        ):
            raise RuntimeError("Thiếu cấu hình ROBOFLOW_* trong .env.")

        client = InferenceHTTPClient(
            api_url="https://serverless.roboflow.com",
            api_key=self._settings.roboflow_api_key.strip(),
        )
        tmp_fd, tmp_path = tempfile.mkstemp(suffix=".jpg")
        try:
            with os.fdopen(tmp_fd, "wb") as tmp:
                tmp.write(image_content)
            return await asyncio.to_thread(
                client.run_workflow,
                workspace_name=self._settings.roboflow_workspace.strip(),
                workflow_id=self._settings.roboflow_workflow_id.strip(),
                images={"image": tmp_path},
                use_cache=True,
            )
        finally:
            try:
                os.remove(tmp_path)
            except OSError:
                # Không chặn flow chính nếu file tạm đã bị SDK hoặc hệ thống dọn trước đó.
                pass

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

    def _normalize_text(self, value: str) -> str:
        return re.sub(r"\s+", " ", unidecode(value).lower()).strip()

    def _name_overlap_score(self, dance_name: str, label_name: str) -> float:
        dance_tokens = set(self._normalize_text(dance_name).split())
        label_tokens = set(self._normalize_text(label_name).split())
        if not dance_tokens or not label_tokens:
            return 0.0
        overlap = len(dance_tokens.intersection(label_tokens))
        return overlap / max(1, len(label_tokens))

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
            if conf < MIN_LABEL_CONFIDENCE:
                continue
            normalized_label = self._normalize_label(raw_label)
            best_conf_by_label[normalized_label] = max(best_conf_by_label.get(normalized_label, 0.0), conf)

        if not best_conf_by_label:
            return SearchResponse(
                query="visual_search",
                hits=[],
                extracted_locations=[],
                extracted_regions=[],
                extracted_festive=[],
                intent_near_me=False,
                intent_broad_search=False,
            )

        selected_labels = sorted(best_conf_by_label.items(), key=lambda item: item[1], reverse=True)[:MAX_LABELS_TO_USE]
        by_id: dict[int, DanceHit] = {}
        for normalized_label, conf in selected_labels:
            ascii_query = unidecode(normalized_label).lower().strip()
            rows = await search_trgm_name(self._pool, ascii_query, threshold=DB_TRGM_THRESHOLD)
            if not rows:
                # Fallback cho trường hợp label từ model khác nhiều tên hiển thị trong DB.
                label_key = self._canonicalize_label_key(normalized_label)
                alias = LABEL_ALIAS_MAP.get(label_key)
                if alias:
                    alias_ascii_query = unidecode(alias).lower().strip()
                    rows = await search_trgm_name(self._pool, alias_ascii_query, threshold=DB_TRGM_THRESHOLD)

            ranked_rows: list[tuple[dict[str, Any], float]] = []
            for row in rows:
                trgm = float(row.get("trgm_sim") or 0.0)
                overlap = self._name_overlap_score(str(row.get("name", "")), normalized_label)
                # Ưu tiên match theo tên điệu múa thay vì "na ná".
                score = round(min(1.0, max(0.0, 0.6 * conf + 0.3 * trgm + 0.1 * overlap)), 4)
                if score >= MIN_FINAL_SCORE:
                    ranked_rows.append((row, score))

            ranked_rows.sort(key=lambda item: item[1], reverse=True)
            for row, score in ranked_rows[:MAX_HITS_PER_LABEL]:
                rid = int(row["id"])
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

        hits = sorted(by_id.values(), key=lambda h: h.score, reverse=True)[:MAX_TOTAL_HITS]
        return SearchResponse(
            query=", ".join(label for label, _ in selected_labels),
            hits=hits,
            extracted_locations=[],
            extracted_regions=[],
            extracted_festive=[],
            intent_near_me=False,
            intent_broad_search=False,
        )
