"""category_catalog 로더와 category_suggestion 선택기 단위 테스트 (T-070).

DB 없이 순수 함수만 검증한다. 실제 Gemini 호출은 주입형 fake llm으로 대체한다.
"""

from __future__ import annotations

import hashlib
import json
import runpy
from pathlib import Path

from kortravelcommon.feature import category
from ktc.etl import category_catalog, category_suggestion, poi_extraction

# --- 카탈로그 로더 ---


def test_catalog_loads_full_table():
    cats = category_catalog.iter_categories()
    assert [row["code"] for row in cats] == [
        item.code for item in category.iter_categories(active_only=False)
    ]
    assert category_catalog.synced_on() == category.PLACE_CATEGORY_SYNCED_ON
    # 교체 직전 144행의 필드·한글 경로·상대 순서를 고정한다. 신규 코드 추가는 허용한다.
    old = {*_migration_codes(), "00000000"}
    legacy = [row for row in cats if row["code"] in old]
    assert len(legacy) == 144
    assert hashlib.sha256(json.dumps(legacy, sort_keys=True).encode()).hexdigest() == (
        "02ad0732f5b9f08acbb3c31fd93774518f1a0b77c5e428e858cd1ef47ba78c85"
    )


def _migration_codes():
    path = Path(__file__).resolve().parents[1] / "alembic/versions/20260627_0014_category_admin_codes.py"
    return runpy.run_path(str(path))["_category_codes"]()


def test_old_upgrade_uses_only_its_original_allowlist():
    codes = _migration_codes()
    assert codes[0] == "0" and "00000000" not in codes
    assert hashlib.sha256(",".join(codes).encode()).hexdigest() == (
        "1e6a21fea6988124cfd57babde8b99056a59f378b88c69087ada7e722285b5aa"
    )


async def test_common_categories_reach_review_and_both_prompts():
    from ktc.api.routes import list_categories

    choices = await list_categories()
    assert choices[0] == {"code": "0", "label": "unknown", "depth": 0, "tier1_name": "unknown"}
    items = [item for item in category.iter_categories() if item.code != "00000000"]
    assert choices[1:] == [
        {"code": item.code, "label": item.label, "depth": item.depth, "tier1_name": item.tier1_name}
        for item in items
    ]
    catalog = category_catalog.prompt_catalog()
    assert catalog.splitlines() == [f"{item.code}\t{item.label}" for item in items]
    assert catalog in category_suggestion.build_prompt(name="등대")
    assert catalog in poi_extraction.build_prompt(timestamped_transcript="등대", description_raw=None)
    assert category_catalog.match_label("전통시장") == {"code": "05070000", "label": "편의 > 전통시장"}


def test_new_codes_and_unknown_survive_extraction_and_export():
    from ktc.models import ExtractedPlaceCandidate, TravelPlace
    from ktc.services.feature_export_service import _build_payload

    for code in ("01050400", "01080600", "01090000", "05070000", "06060000", "0"):
        entry = {"name": "시험", "category_code": code}
        assert category_suggestion.select_category_code(json.dumps(entry)) == code
        result = poi_extraction.parse_extraction(json.dumps({"places": [entry]}))
        assert result.places[0].category_code == code
        place = TravelPlace(category_code_suggestion=category_catalog.normalize_code_or_unknown(code))
        payload = _build_payload(
            ExtractedPlaceCandidate(id=3), video=None, channel=None, playlist=None, place=place
        )
        assert payload["place"]["category_code_suggestion"] == code
    for missing in ("00000000", "99999999", "", None):
        assert category_catalog.normalize_code(missing) is None
        assert category_catalog.normalize_code_or_unknown(missing) == "0"


def test_catalog_is_known_code():
    assert category_catalog.is_known_code("0") is True
    assert category_catalog.is_known_code("01050100") is True
    assert category_catalog.is_known_code("00000000") is True
    assert category_catalog.is_known_code("99999999") is False
    assert category_catalog.is_known_code(None) is False


def test_catalog_label_for():
    assert category_catalog.label_for("0") == "unknown"
    assert category_catalog.label_for("01000000") == "관광"
    assert "해수욕장" in (category_catalog.label_for("01050100") or "")
    assert category_catalog.label_for("99999999") is None


def test_prompt_catalog_excludes_root_and_lists_codes():
    text = category_catalog.prompt_catalog()
    assert "01050100" in text
    # 분류 미지정 루트는 선택 목록에서 제외한다.
    assert not any(line.startswith("00000000") for line in text.splitlines())


# --- 선택 결과 파싱/검증 ---


def test_select_valid_code():
    assert category_suggestion.select_category_code('{"category_code": "01050100"}') == "01050100"


def test_select_rejects_unclassified():
    assert category_suggestion.select_category_code('{"category_code": "00000000"}') is None


def test_select_rejects_unknown_code():
    assert category_suggestion.select_category_code('{"category_code": "99999999"}') is None


def test_select_rejects_invalid_json():
    assert category_suggestion.select_category_code("not json") is None


def test_select_rejects_non_dict():
    assert category_suggestion.select_category_code('["01050100"]') is None


# --- suggest_category_code (주입형 llm) ---


async def test_suggest_returns_code_from_fake_llm():
    captured = {}

    def fake_llm(prompt: str) -> str:
        captured["prompt"] = prompt
        return json.dumps({"category_code": "01050100", "reason": "해변"})

    code = await category_suggestion.suggest_category_code(
        name="월정리 해변", category_label="해변", llm=fake_llm
    )
    assert code == "01050100"
    # 프롬프트에 카탈로그와 장소명이 포함된다.
    assert "카테고리 목록" in captured["prompt"]
    assert "월정리 해변" in captured["prompt"]


async def test_suggest_none_llm_returns_none():
    assert await category_suggestion.suggest_category_code(name="월정리 해변", llm=None) is None


async def test_suggest_empty_name_returns_none():
    assert await category_suggestion.suggest_category_code(name="", llm=lambda p: "{}") is None


async def test_suggest_swallows_llm_error():
    def boom(prompt: str) -> str:
        raise RuntimeError("gemini down")

    assert await category_suggestion.suggest_category_code(name="월정리 해변", llm=boom) is None


async def test_suggest_rejects_hallucinated_code():
    def fake_llm(prompt: str) -> str:
        return json.dumps({"category_code": "12345678"})

    assert await category_suggestion.suggest_category_code(name="월정리 해변", llm=fake_llm) is None
