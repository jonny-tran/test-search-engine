#!/usr/bin/env python3
"""
Script nạp dữ liệu mẫu (mock) vào bảng dances — chạy sau khi đã apply schema.sql trên Neon.
Dùng psycopg2; đọc DATABASE_URL từ .env (python-dotenv).
"""

from __future__ import annotations

import sys
from typing import Any

import psycopg2
from dotenv import load_dotenv
from psycopg2.extras import execute_values

from app.core.config import get_settings


# Mỗi tuple: name, description, mood_tags, province, region, festive_season, lat, lon
# Mô tả có từ khóa đạo cụ / văn hóa để test FTS + entity extraction.
SEED_ROWS: list[tuple[Any, ...]] = [
    (
        "Múa Xòe Thái",
        "Điệu múa cộng đồng của người Thái với quạt hoặc khăn, thể hiện đoàn kết. "
        "Nhạc cụ thường thấy: khèn, trống chiêng. Biểu diễn nhiều trong lễ hội mùa xuân.",
        "happy, communal, festive",
        "Sơn La",
        "Tây Bắc",
        "Xuân — sau Tết Nguyên Đán",
        21.3256,
        103.9180,
    ),
    (
        "Múa Sạp",
        "Người Thái đen và các dân tộc Tây Bắc múa trên những thanh sạp tre, "
        "có tiếng sạp gõ nhịp. Đạo cụ: sạp, khèn, quạt giấy.",
        "happy, energetic, festive",
        "Lào Cai",
        "Tây Bắc",
        "Thu — lễ hội ruộng bậc thang",
        22.4856,
        103.9706,
    ),
    (
        "Múa Khèn Mông",
        "Nam giới thổi khèn và nhảy theo vòng tròn; khèn là linh hồn của điệu múa. "
        "Thường diễn ra dịp Tết cổ truyền và lễ cúng thần rừng.",
        "energetic, proud, surprised",
        "Hà Giang",
        "Đông Bắc",
        "Xuân — Tết cổ truyền",
        22.8233,
        104.9833,
    ),
    (
        "Múa Then Tày — Nùng",
        "Gắn với nghi lễ Then; có hát và đàn tính. Mùa đông nhiều làng tổ chức hầu Then.",
        "peaceful, spiritual, reflective",
        "Tuyên Quang",
        "Đông Bắc",
        "Đông — hầu Then",
        21.8236,
        105.2140,
    ),
    (
        "Múa Lân",
        "Múa lân sư rồng với trống, phường võ; phổ biến dịp Tết và khai trương. "
        "Đạo cụ: đầu lân, quạt lông, trống lớn.",
        "happy, energetic, powerful",
        "TP.HCM",
        "Đông Nam Bộ",
        "Xuân — Tết Nguyên Đán",
        10.7769,
        106.7009,
    ),
    (
        "Múa Chăm",
        "Điệu múa tôn giáo và lễ hội của người Chăm; trang phục lộng lẫy, "
        "có chiêng trống. Thường gắn mùa lễ Katê.",
        "peaceful, spiritual, graceful",
        "Ninh Thuận",
        "Duyên hải Nam Trung Bộ",
        "Thu — lễ Katê",
        11.5641,
        108.9886,
    ),
    (
        "Múa Cồng Chiêng Tây Nguyên",
        "Vòng tròn cồng chiêng; nam nữ cầm dùi gõ theo nhịp phức tạp. "
        "UNESCO công nhận không gian văn hóa cồng chiêng.",
        "energetic, powerful, communal",
        "Đắk Lắk",
        "Tây Nguyên",
        "Mùa thu hoạch — Hạ",
        12.6662,
        108.0378,
    ),
    (
        "Múa hát Bài Chòi",
        "Lễ hội với lều bài chòi, hát xướng và múa minh họa; có trống, thanh la.",
        "happy, playful, festive",
        "Quảng Nam",
        "Duyên hải Nam Trung Bộ",
        "Xuân — Tết Nguyên Đán",
        15.8801,
        108.3380,
    ),
    (
        "Múa Rực nước",
        "Điệu múa dân gian xứ Thanh với khăn, quạt; diễn trong hội làng mùa hè.",
        "peaceful, nostalgic, joyful",
        "Thanh Hóa",
        "Bắc Trung Bộ",
        "Hạ — hội làng",
        19.8067,
        105.7851,
    ),
    (
        "Múa Chèo cạn",
        "Múa trên thuyền chèo cạn sông Lam; có hát ví và nhịp mái chèo.",
        "communal, rhythmic, energetic",
        "Nghệ An",
        "Bắc Trung Bộ",
        "Hạ — đua thuyền",
        18.6796,
        105.6813,
    ),
    (
        "Múa Quạt Hà Nội",
        "Biên đạo múa đương đại lấy cảm hứng từ quạt giấy và ca dao Kinh Bắc.",
        "peaceful, elegant, reflective",
        "Hà Nội",
        "Đồng bằng Bắc Bộ",
        "Thu — Trung thu",
        21.0278,
        105.8342,
    ),
    (
        "Múa Rôbăm Khmer",
        "Điệu múa cổ điển Khmer với tay uốn lượn, nhạc trống sampho; lễ Chol Chnam Thmay.",
        "spiritual, graceful, happy",
        "Trà Vinh",
        "Đồng bằng sông Cửu Long",
        "Xuân — Tết Khmer",
        9.9347,
        106.3453,
    ),
]


def main() -> None:
    load_dotenv()
    settings = get_settings()
    url = settings.database_url.strip()
    if not url:
        print("Lỗi: DATABASE_URL trống. Hãy điền connection string Neon vào file .env.", file=sys.stderr)
        sys.exit(1)

    print("Đang kết nối tới PostgreSQL (Neon)...")
    try:
        conn = psycopg2.connect(url)
    except psycopg2.Error as e:
        print(f"Lỗi kết nối database: {e}", file=sys.stderr)
        sys.exit(2)

    insert_sql = "INSERT INTO dances (name, description, mood_tags, province, region, festive_season, latitude, longitude) VALUES %s"

    try:
        with conn:
            with conn.cursor() as cur:
                # Xóa dữ liệu cũ để seed idempotent khi dev (tùy chọn)
                cur.execute("DELETE FROM dances;")
                execute_values(
                    cur,
                    insert_sql,
                    SEED_ROWS,
                    template="(%s, %s, %s, %s, %s, %s, %s, %s)",
                )
        print(f"Đã nạp {len(SEED_ROWS)} bản ghi vào bảng dances.")
    except psycopg2.Error as e:
        print(f"Lỗi khi ghi dữ liệu: {e}", file=sys.stderr)
        conn.rollback()
        sys.exit(3)
    finally:
        conn.close()


if __name__ == "__main__":
    main()
