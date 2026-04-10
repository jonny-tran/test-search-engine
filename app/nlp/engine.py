"""
NLP cho truy vấn tiếng Việt tự nhiên: tokenization (underthesea), chuẩn hóa không dấu (unidecode),
bóc tách thực thể (địa danh / mùa lễ), cờ \"gần tôi\" và tìm kiếm rộng (lễ hội / điệu múa).
"""

from __future__ import annotations

import re

from underthesea import word_tokenize
from unidecode import unidecode

from app.models.intent import ExtractedIntent


_PROVINCE_ALIASES: dict[str, str] = {
    "son la": "Sơn La",
    "lao cai": "Lào Cai",
    "ha giang": "Hà Giang",
    "tuyen quang": "Tuyên Quang",
    "dien bien": "Điện Biên",
    "lai chau": "Lai Châu",
    "yen bai": "Yên Bái",
    "ha noi": "Hà Nội",
    "thanh hoa": "Thanh Hóa",
    "nghe an": "Nghệ An",
    "ha tinh": "Hà Tĩnh",
    "quang nam": "Quảng Nam",
    "khanh hoa": "Khánh Hòa",
    "ninh thuan": "Ninh Thuận",
    "tp hcm": "TP.HCM",
    "ho chi minh": "TP.HCM",
    "tp. hcm": "TP.HCM",
    "sai gon": "TP.HCM",
    "dac lak": "Đắk Lắk",
    "dak lak": "Đắk Lắk",
    "gia lai": "Gia Lai",
    "kon tum": "Kon Tum",
    "tra vinh": "Trà Vinh",
    "an giang": "An Giang",
    "can tho": "Cần Thơ",
    "hue": "Huế",
    "thua thien hue": "Thừa Thiên Huế",
}

_REGION_ALIASES: dict[str, str] = {
    "tay bac": "Tây Bắc",
    "dong bac": "Đông Bắc",
    "bac trung bo": "Bắc Trung Bộ",
    "duyen hai nam trung bo": "Duyên hải Nam Trung Bộ",
    "tay nguyen": "Tây Nguyên",
    "dong nam bo": "Đông Nam Bộ",
    "dong bang song cuu long": "Đồng bằng sông Cửu Long",
    "dong bang bac bo": "Đồng bằng Bắc Bộ",
    "mien bac": "Miền Bắc",
    "mien trung": "Miền Trung",
    "mien nam": "Miền Nam",
}

# Không dùng key quá ngắn (tránh 'ha' trong 'thai'); khớp theo ranh giới từ.
_FESTIVE_ALIASES: dict[str, str] = {
    "xuan": "Xuân",
    "mua xuan": "Xuân",
    "tet": "Tết",
    "tet nguyen dan": "Tết",
    "mua he": "Hạ",
    "mua ha": "Hạ",
    "mua dong": "Đông",
    "mua thu": "Thu",
    "trung thu": "Trung thu",
    "ram thang gieng": "tháng Giêng",
    "thang gieng": "tháng Giêng",
    "thang chap": "tháng Chạp",
}

_NEAR_ME_PHRASES: tuple[str, ...] = (
    "gan day",
    "hien tai",
    "quanh day",
    "quanh toi",
    "gan toi",
    "cho toi",
    "gan minh",
    "xung quanh day",
    "cho minh",
)

_BROAD_SEARCH_PHRASES: tuple[str, ...] = (
    "le hoi",
    "vu dieu",
    "dieu mua",
)

_STOPWORDS_NORMALIZED: frozenset[str] = frozenset(
    {
        "o",
        "tai",
        "cho",
        "oi",
        "a",
        "gi",
        "co",
        "khong",
        "toi",
        "nao",
        "va",
        "cua",
        "ve",
        "bay",
        "gio",
        "the",
        "nhu",
        "voi",
        "cac",
        "nhung",
        "hay",
        "la",
        "duoc",
        "mot",
        "hai",
        "con",
        "thi",
        "le",
        "hoi",
        "vu",
        "dieu",
    }
)


def normalize_ascii_lower(text: str) -> str:
    return unidecode(text or "").lower().strip()


def tokenize_vi(text: str) -> list[str]:
    if not (text or "").strip():
        return []
    return [t for t in word_tokenize(text.strip()) if t.strip()]


def build_fts_plain_query(text: str) -> str:
    toks = tokenize_vi(text)
    if not toks:
        return normalize_ascii_lower(text)
    return " ".join(normalize_ascii_lower(t) for t in toks)


def _unique_preserve(seq: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for x in seq:
        k = x.strip()
        if not k or k in seen:
            continue
        seen.add(k)
        out.append(k)
    return out


def _key_matches(norm_spaced: str, key: str) -> bool:
    key = key.strip().lower()
    if not key:
        return False
    if " " in key:
        return f" {key} " in f" {norm_spaced} "
    return bool(re.search(rf"(?<!\w){re.escape(key)}(?!\w)", norm_spaced))


def extract_entities(query: str) -> ExtractedIntent:
    raw_tokens = tokenize_vi(query)
    norm_full = normalize_ascii_lower(query)
    norm_spaced = re.sub(r"[^a-z0-9\s]+", " ", norm_full)
    norm_spaced = re.sub(r"\s+", " ", norm_spaced).strip()

    provinces: list[str] = []
    regions: list[str] = []
    festive: list[str] = []

    for key, canon in sorted(_PROVINCE_ALIASES.items(), key=lambda kv: -len(kv[0])):
        if _key_matches(norm_spaced, key):
            provinces.append(canon)
    for key, canon in sorted(_REGION_ALIASES.items(), key=lambda kv: -len(kv[0])):
        if _key_matches(norm_spaced, key):
            regions.append(canon)
    for key, canon in sorted(_FESTIVE_ALIASES.items(), key=lambda kv: -len(kv[0])):
        if _key_matches(norm_spaced, key):
            festive.append(canon)

    is_near_me = any(_key_matches(norm_spaced, p) for p in _NEAR_ME_PHRASES)
    is_search_all = any(_key_matches(norm_spaced, p) for p in _BROAD_SEARCH_PHRASES)

    return ExtractedIntent(
        locations=_unique_preserve(provinces),
        regions=_unique_preserve(regions),
        festive_hints=_unique_preserve(festive),
        tokens=raw_tokens,
        is_near_me=is_near_me,
        is_search_all=is_search_all,
    )


def _all_geo_alias_tokens() -> set[str]:
    s: set[str] = set()
    for key in _PROVINCE_ALIASES:
        s.update(key.split())
    for key in _REGION_ALIASES:
        s.update(key.split())
    return s


_GEO_ALIAS_TOKENS = _all_geo_alias_tokens()
_GEO_KEY_PHRASES: frozenset[str] = frozenset(_PROVINCE_ALIASES.keys()) | frozenset(_REGION_ALIASES.keys())
_BROAD_NEAR_SKIP: frozenset[str] = frozenset(_BROAD_SEARCH_PHRASES) | frozenset(_NEAR_ME_PHRASES)


def meaningful_search_tokens(query: str, intent: ExtractedIntent) -> list[str]:
    raw = tokenize_vi(query)
    out: list[str] = []
    nq = normalize_ascii_lower(query)
    norm_full = f" {re.sub(r'[^a-z0-9\\s]+', ' ', nq)} "
    norm_full = re.sub(r"\s+", " ", norm_full)

    for t in raw:
        nt = normalize_ascii_lower(t)
        if len(nt) < 2:
            continue
        if nt in _STOPWORDS_NORMALIZED:
            continue
        if nt in _GEO_ALIAS_TOKENS:
            continue
        if nt in _GEO_KEY_PHRASES:
            continue
        if nt in _BROAD_NEAR_SKIP:
            continue
        skip = False
        for p in _NEAR_ME_PHRASES + _BROAD_SEARCH_PHRASES:
            parts = p.split()
            if nt in parts and p in norm_full:
                skip = True
                break
        if skip:
            continue
        if intent.festive_hints and nt in ("xuan", "he", "ha", "thu", "dong", "tet"):
            continue
        out.append(nt)
    return _unique_preserve(out)


def effective_fuzzy_tokens(query: str, plain: str, intent: ExtractedIntent) -> list[str]:
    m = meaningful_search_tokens(query, intent)
    if m:
        return m
    return [
        t
        for t in plain.split()
        if len(t) >= 2
        and t not in _STOPWORDS_NORMALIZED
        and t not in _GEO_ALIAS_TOKENS
        and t not in _GEO_KEY_PHRASES
        and t not in _BROAD_NEAR_SKIP
    ]


def row_matches_location(province: str, region: str, intent: ExtractedIntent) -> bool:
    if not intent.locations and not intent.regions:
        return True
    p_n = normalize_ascii_lower(province)
    r_n = normalize_ascii_lower(region)
    loc_ok = True
    if intent.locations:
        loc_ok = any(normalize_ascii_lower(loc) in p_n or p_n in normalize_ascii_lower(loc) for loc in intent.locations)
    reg_ok = True
    if intent.regions:
        reg_ok = any(normalize_ascii_lower(reg) in r_n or r_n in normalize_ascii_lower(reg) for reg in intent.regions)
    return loc_ok and reg_ok


def row_matches_festive(festive_season: str, intent: ExtractedIntent) -> bool:
    if not intent.festive_hints:
        return True
    f_n = normalize_ascii_lower(festive_season)
    return any(normalize_ascii_lower(h) in f_n for h in intent.festive_hints)


def row_matches_intent(province: str, region: str, festive_season: str, intent: ExtractedIntent) -> bool:
    if not row_matches_location(province, region, intent):
        return False
    if intent.is_search_all and not intent.festive_hints:
        return True
    return row_matches_festive(festive_season, intent)

