-- 1. Kích hoạt Extension
CREATE EXTENSION IF NOT EXISTS unaccent;
CREATE EXTENSION IF NOT EXISTS pg_trgm;

-- 2. "Lách luật": Tạo hàm unaccent bất biến (IMMUTABLE)
-- Đây là bước quan trọng nhất để sửa lỗi "generation expression is not immutable"
CREATE OR REPLACE FUNCTION immutable_unaccent(text)
  RETURNS text AS
$func$
  SELECT unaccent($1);
$func$ LANGUAGE sql IMMUTABLE;

-- 3. Xóa bảng cũ nếu có (để tránh lỗi relation "dances" already exists)
DROP TABLE IF EXISTS dances CASCADE;

-- 4. Tạo bảng dances với hàm unaccent mới
CREATE TABLE dances (
    id SERIAL PRIMARY KEY,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    mood_tags TEXT NOT NULL DEFAULT '',
    province TEXT NOT NULL DEFAULT '',
    region TEXT NOT NULL DEFAULT '',
    festive_season TEXT NOT NULL DEFAULT '',
    latitude DOUBLE PRECISION,
    longitude DOUBLE PRECISION,
    
    -- Sử dụng hàm immutable_unaccent thay vì unaccent mặc định
    search_vector tsvector GENERATED ALWAYS AS (
        setweight(
            to_tsvector('simple', immutable_unaccent(COALESCE(name, ''))),
            'A'
        )
        || setweight(
            to_tsvector('simple', immutable_unaccent(COALESCE(description, ''))),
            'B'
        )
    ) STORED
);

-- 5. Thiết lập Index để search nhanh "đỉnh nóc"
CREATE INDEX idx_dances_search_vector ON dances USING GIN (search_vector);
CREATE INDEX idx_dances_name_trgm_gist ON dances USING GIST (name gist_trgm_ops);
CREATE INDEX idx_dances_mood_tags ON dances(mood_tags);

COMMENT ON TABLE dances IS 'Điệu múa dân gian — Dancestry Capstone';