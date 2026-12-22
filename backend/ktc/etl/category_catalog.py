"""Common 장소 분류를 Concierge 검수·추천·내보내기 계약으로 변환한다."""

from __future__ import annotations

import re
from typing import Any

from kortravelcommon.feature import category

# 분류 미지정 루트 코드. 선택 결과가 이 코드면 "제안 없음"(None)으로 취급한다.
UNCLASSIFIED_CODE = "00000000"
# Concierge에 없는 카테고리는 명시적인 unknown/0으로 저장한다(T-142).
UNKNOWN_CATEGORY_CODE = "0"
UNKNOWN_CATEGORY_LABEL = "unknown"


def _row(item: category.PlaceCategory) -> dict[str, Any]:
    """기존 문자열 경로와 필드만 공개한다. 수정 가능한 결과를 호출 사이에 공유하지 않는다."""
    return {
        "code": item.code,
        "label": item.label,
        "path": " > ".join(item.path),
        "tier1_name": item.tier1_name,
        "tier2_name": item.tier2_name,
        "tier3_name": item.tier3_name,
        "tier4_name": item.tier4_name,
        "depth": item.depth,
        "is_active": item.is_active,
    }


def iter_categories() -> list[dict[str, Any]]:
    """과거 저장 코드 표시를 위해 비활성 행도 포함한다."""
    return [_row(item) for item in category.iter_categories(active_only=False)]


def synced_on() -> str:
    """Common 코드표 기준일."""
    return category.PLACE_CATEGORY_SYNCED_ON


def is_known_code(code: str | None) -> bool:
    """8자리 코드가 카탈로그에 존재하는지 확인한다."""
    return bool(code) and (code == UNKNOWN_CATEGORY_CODE or code in category.PLACE_CATEGORY_BY_CODE)


def normalize_code(code: str | None) -> str | None:
    """카탈로그에 존재하는 유효 코드만 통과시킨다(미분류·미지정은 None).

    POI 추출이 장소별로 받은 후보 코드를 검증할 때 쓴다. 자동 확정을 막기 위해
    불확실한 결과는 강제로 채우지 않는다(`suggest_category_code`와 동일 정책).
    """
    code = (code or "").strip()
    if code == UNKNOWN_CATEGORY_CODE:
        return UNKNOWN_CATEGORY_CODE
    if not code or code == UNCLASSIFIED_CODE:
        return None
    return code if is_known_code(code) else None


def normalize_code_or_unknown(code: str | None) -> str:
    """유효 카테고리 코드를 반환하고, 없거나 모르면 unknown(0)을 반환한다."""
    return normalize_code(code) or UNKNOWN_CATEGORY_CODE


def label_for(code: str | None) -> str | None:
    """코드의 표시 label(계층 경로)을 반환한다."""
    if not code:
        return None
    if code == UNKNOWN_CATEGORY_CODE:
        return UNKNOWN_CATEGORY_LABEL
    item = category.PLACE_CATEGORY_BY_CODE.get(code)
    return item.label if item else None


def label_for_or_unknown(code: str | None) -> str:
    """표시 label을 반환하고, 없거나 모르면 unknown을 반환한다."""
    return label_for(normalize_code_or_unknown(code)) or UNKNOWN_CATEGORY_LABEL


def selectable_categories() -> list[dict[str, Any]]:
    """제안 후보가 될 수 있는 활성·분류 코드(루트 `00000000` 제외)."""
    return [
        _row(item)
        for item in category.iter_categories(active_only=True)
        if item.code != UNCLASSIFIED_CODE
    ]


def ui_categories() -> list[dict[str, Any]]:
    """UI 드롭다운용 카테고리 목록. unknown(0)을 맨 앞에 둔다."""
    return [
        {
            "code": UNKNOWN_CATEGORY_CODE,
            "label": UNKNOWN_CATEGORY_LABEL,
            "path": UNKNOWN_CATEGORY_LABEL,
            "depth": 0,
            "tier1_name": UNKNOWN_CATEGORY_LABEL,
            "is_active": True,
        },
        *selectable_categories(),
    ]


def prompt_catalog() -> str:
    """Gemini 프롬프트에 넣을 `코드\\t경로` 목록 문자열."""
    lines = [f"{row['code']}\t{row['path']}" for row in selectable_categories()]
    return "\n".join(lines)


def match_label(query: str | None) -> dict[str, Any] | None:
    """외부 검색결과 카테고리 문자열을 카탈로그 행으로 근사 매핑한다(키워드 겹침, LLM 없이).

    카카오 등의 카테고리(예: '음식점 > 한식 > 한정식')를 토큰화해, 각 카탈로그 행의
    label/path/tier 이름에 겹치는 토큰 수가 가장 많고 가장 구체적(깊은) 행을 고른다.
    겹치는 토큰이 없으면 None을 반환한다(자동으로 채우지 않음)."""
    text = (query or "").strip()
    if not text:
        return None
    tokens = [t for t in re.split(r"[>\s/,·\-_|]+", text) if len(t) >= 2]
    if not tokens:
        return None
    best: dict[str, Any] | None = None
    best_rank = (0, -1)
    for row in selectable_categories():
        haystack = " ".join(
            str(row.get(key) or "")
            for key in (
                "label",
                "path",
                "tier1_name",
                "tier2_name",
                "tier3_name",
                "tier4_name",
            )
        )
        score = sum(1 for token in tokens if token in haystack)
        if score == 0:
            continue
        rank = (score, int(row.get("depth") or 0))
        if rank > best_rank:
            best_rank = rank
            best = {"code": row["code"], "label": row["label"]}
    return best
