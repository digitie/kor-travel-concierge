"""검수(review) 페이지용 멀티 provider 장소 검색.

Google Places(New)/Kakao(키워드)/Naver(local)에서 같은 질의로 장소 후보를 모으고,
Gemini가 후보 중 최적값을 골라 의견을 낸다. 각 provider는 독립적으로 호출하므로
한 provider가 실패해도 다른 결과에 영향을 주지 않는다(호출부에서 격리).

provider HTTP 호출·응답 파싱(형식 변경 감지 포함)은 `python-places-api`(`placesapi`)가 맡는다.
이 모듈은 주입받은 `httpx.AsyncClient`를 라이브러리 클라이언트에 넘기고(테스트는 `MockTransport`),
결과를 검수 후보 dict로 옮기는 정책만 갖는다. 라이브러리 오류는 `placesapi.PlacesApiError` 하위
예외로 올라오며 `/place-search`가 `errors.<provider>`로 격리한다.
Gemini 의견은 비동기 게이트웨이(`llm_client.complete_json`)를 경유한다 — thread 격리·
rate limiter 예약은 게이트웨이가 처리한다(T-161).
"""

from __future__ import annotations

import json
from typing import Any

import httpx
from placesapi import GooglePlacesClient, KakaoLocalClient, NaverLocalSearchClient

from ktc.core.config import get_settings
from ktc.etl import llm_client


class PlaceSearchProviderDisabled(RuntimeError):
    """Phase -1 provider 정책 kill switch로 비활성화된 provider 호출 (T-158)."""

# Text Search Pro SKU 범위의 필드만 요청한다
# (전화·웹사이트 같은 Enterprise 필드는 과금 단계를 올린다).
GOOGLE_FIELD_MASK: tuple[str, ...] = (
    "places.id",
    "places.displayName",
    "places.formattedAddress",
    "places.location",
    "places.primaryTypeDisplayName",
)

GEMINI_OPINION_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "best_name": {"type": "string"},
        "latitude": {"type": "number"},
        "longitude": {"type": "number"},
        "category": {"type": "string"},
        "confidence": {"type": "number"},
        "reason": {"type": "string"},
    },
    "required": ["best_name", "latitude", "longitude", "confidence", "reason"],
}


def _hit(
    provider: str,
    name: str | None,
    *,
    native_id: str | None = None,
    address: str | None = None,
    road_address: str | None = None,
    latitude: float | None = None,
    longitude: float | None = None,
    category: str | None = None,
) -> dict[str, Any]:
    """provider별 응답을 공통 후보 dict로 정규화한다."""
    storage_allowed = True
    return {
        "provider": provider,
        "native_id": str(native_id) if native_id is not None else None,
        "name": name or "",
        "address": address,
        "road_address": road_address,
        "latitude": latitude,
        "longitude": longitude,
        "category": category,
        # 2026-08-13 사용자 결정: 검수자가 명시적으로 선택한 Google Places 결과는
        # 확정 provenance로 저장할 수 있다. 이 capability는 검수 선택만 뜻하며,
        # provider 응답 cache 정책과는 독립적이다.
        "storage_allowed": storage_allowed,
        "storage_block_reason": None,
    }


async def search_google_places(
    client: httpx.AsyncClient, *, query: str, api_key: str, max_results: int = 5
) -> list[dict[str, Any]]:
    """Google Places API(New) text search 결과를 후보로 변환한다.

    `GOOGLE_PLACE_SEARCH_ENABLED=false`(Phase -1 정책 게이트)면 호출 없이
    `PlaceSearchProviderDisabled`를 던진다. `/place-search` 호출부는 이 예외를
    빈 목록 + `errors.google`의 disabled 사유로 격리한다.
    """
    if not get_settings().GOOGLE_PLACE_SEARCH_ENABLED:
        raise PlaceSearchProviderDisabled(
            "disabled: GOOGLE_PLACE_SEARCH_ENABLED=false — "
            "Phase -1 provider 정책 게이트(docs/provider-policy.md)"
        )
    # 오류 메시지에는 Google이 돌려준 error.status·message·details[].reason
    # (SERVICE_DISABLED, API_KEY_HTTP_REFERRER_BLOCKED, BILLING_DISABLED 등)이 실려 403 원인을
    # 진단할 수 있다(이 메시지는 /place-search의 errors.google로 노출됨). 키는 라이브러리가 지운다.
    page = await GooglePlacesClient(api_key, http_client=client).text_search(
        query,
        field_mask=GOOGLE_FIELD_MASK,
        language_code="ko",
        page_size=max_results,
    )
    return [
        _hit(
            "google",
            place.display_name,
            native_id=place.id,
            address=place.formatted_address,
            latitude=place.latitude,
            longitude=place.longitude,
            category=place.primary_type_display_name,
        )
        for place in page.places
    ]


async def search_kakao(
    client: httpx.AsyncClient, *, query: str, api_key: str, max_results: int = 5
) -> list[dict[str, Any]]:
    """Kakao Local 키워드 장소 검색 결과를 후보로 변환한다(x=경도, y=위도)."""
    page = await KakaoLocalClient(api_key, http_client=client).search_keyword(
        query, size=max_results
    )
    return [
        _hit(
            "kakao",
            doc.place_name,
            native_id=doc.id,
            address=doc.address_name,
            road_address=doc.road_address_name,
            latitude=doc.y,
            longitude=doc.x,
            category=doc.category_name or doc.category_group_name,
        )
        for doc in page.documents
    ]


async def search_naver_local(
    client: httpx.AsyncClient,
    *,
    query: str,
    client_id: str,
    client_secret: str,
    max_results: int = 5,
) -> list[dict[str, Any]]:
    """Naver Developers 지역 검색 결과를 후보로 변환한다.

    이름·주소(지번·도로명)·분류는 라이브러리가 `<b>` 강조 태그를 지우고 HTML 엔터티(`&amp;` 등)를
    푼 값이다(네이버 검색 API는 문자열을 HTML로 보낸다).
    좌표는 mapx/mapy(현재 WGS84×10⁷, 이전 형식 KATEC도 판별해 변환)를 WGS84 위경도로 바꾼 값이다.
    원천 제한상 `max_results`는 1~5다.
    """
    page = await NaverLocalSearchClient(client_id, client_secret, http_client=client).search(
        query, display=max_results
    )
    return [
        _hit(
            "naver",
            item.name,
            # NAVER Developers Local Search는 안정적인 장소 ID를 제공하지 않는다.
            # link/map 좌표를 ID로 가장하지 않고 nullable 계약을 유지한다.
            native_id=None,
            address=item.address,
            road_address=item.road_address,
            latitude=item.lat,
            longitude=item.lon,
            category=item.category,
        )
        for item in page.items
    ]


def _build_opinion_prompt(query: str, hits: list[dict[str, Any]]) -> str:
    lines = [
        f"- [{hit.get('provider')}] {hit.get('name')} | "
        f"{hit.get('road_address') or hit.get('address') or '주소 없음'} | "
        f"{hit.get('latitude')},{hit.get('longitude')} | {hit.get('category') or '-'}"
        for hit in hits
    ]
    body = "\n".join(lines)
    return (
        f'사용자가 찾는 장소: "{query}"\n\n'
        "아래는 여러 검색 제공자(Google/Kakao/Naver)의 후보 목록이다:\n"
        f"{body}\n\n"
        "이 중 사용자가 찾는 장소에 가장 부합하는 하나를 고르거나 종합해, 표준 이름·위도·경도·"
        "카테고리와 0~1 사이 신뢰도(confidence), 한국어 근거(reason)를 JSON으로 답하라."
    )


async def gemini_place_opinion(
    runtime: llm_client.LlmRuntime,
    *,
    query: str,
    hits: list[dict[str, Any]],
    timeout_seconds: float = 10.0,
    max_attempts: int = 1,
    raise_on_error: bool = False,
) -> dict[str, Any] | None:
    """후보 목록을 받아 Gemini가 최적 장소를 고른 의견을 반환한다(게이트웨이 경유).

    검수 검색은 대화형이라 기본을 **단발 호출(max_attempts=1)·짧은 타임아웃·리미터
    무대기(quota_max_wait=0)**로 둔다. 느린 사람-유사 재시도(15초~)나 분 윈도우 대기를
    타지 않으므로 응답이 빠르고, 실패해도 검색 흐름을 막지 않는다. 윈도우 혼잡은
    `GeminiQuotaBusy`로 즉시 반환된다(호출부가 정확한 안내 메시지로 매핑).
    LLM/파싱 실패는 None으로 흡수한다.
    """
    if not hits:
        return None
    prompt = _build_opinion_prompt(query, hits)
    try:
        raw = await llm_client.complete_json(
            runtime,
            prompt,
            response_schema=GEMINI_OPINION_SCHEMA,
            timeout_seconds=timeout_seconds,
            max_attempts=max_attempts,
            # 대화형: 분 윈도우가 꽉 차 있으면 대기하지 않고 즉시 GeminiQuotaBusy.
            quota_max_wait=0,
        )
    except (
        llm_client.LlmRequestError,
        llm_client.GeminiQuotaExceeded,
        llm_client.GeminiQuotaBusy,
    ):
        if raise_on_error:
            raise
        return None
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return None
    return data if isinstance(data, dict) else None
