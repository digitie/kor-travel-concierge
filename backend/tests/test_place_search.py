"""검수 멀티 provider 장소 검색 테스트 (httpx MockTransport)."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime

import httpx
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from placesapi import PlacesApiAuthError, PlacesApiSchemaDriftError

from ktc.api import routes
from ktc.core.database import get_repeatable_read_session, get_session
from ktc.etl import llm_client, place_search
from main import app

_GOOGLE_RESPONSE = {
    "places": [
        {
            "id": "ChIJ-google-gamcheon",
            "displayName": {"text": "감천문화마을"},
            "formattedAddress": "부산 사하구 감내2로 203",
            "location": {"latitude": 35.0973904, "longitude": 129.0105924},
            "primaryTypeDisplayName": {"text": "관광 명소"},
        }
    ]
}

# provider 응답 표본은 원천의 실제 키 집합을 따른다 — python-places-api가 키가 모든 행에서
# 사라지면 형식 변경(PlacesApiSchemaDriftError)으로 본다.
_KAKAO_RESPONSE = {
    "meta": {"total_count": 1, "pageable_count": 1, "is_end": True},
    "documents": [
        {
            "id": "kakao-gamcheon-123",
            "place_name": "감천문화마을",
            "category_name": "여행 > 관광,명소",
            "category_group_code": "AT4",
            "category_group_name": "관광명소",
            "phone": "",
            "address_name": "부산 사하구 감천동 산10-2",
            "road_address_name": "부산 사하구 감내2로 203",
            "x": "129.010592",
            "y": "35.097390",
            "place_url": "http://place.map.kakao.com/123",
            "distance": "",
        }
    ],
}

_NAVER_RESPONSE = {
    "lastBuildDate": "Wed, 02 Dec 2026 10:00:00 +0900",
    "total": 1,
    "start": 1,
    "display": 1,
    "items": [
        {
            "title": "<b>감천문화마을</b>",
            "link": "",
            "category": "여행,명소>관광지",
            "description": "",
            "telephone": "",
            "address": "부산광역시 사하구 감천동 1-14",
            "roadAddress": "부산광역시 사하구 감내2로 203",
            "mapx": "1290104393",
            "mapy": "350986415",
        }
    ],
}


def _client_for(handler) -> AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


@pytest.mark.asyncio
async def test_search_google_places_normalizes():
    def handler(request):
        assert request.method == "POST"
        assert "places:searchText" in str(request.url)
        assert request.headers["X-Goog-FieldMask"] == ",".join(place_search.GOOGLE_FIELD_MASK)
        assert json.loads(request.content) == {
            "textQuery": "감천문화마을",
            "languageCode": "ko",
            "pageSize": 5,
        }
        return httpx.Response(200, json=_GOOGLE_RESPONSE)

    async with _client_for(handler) as http:
        hits = await place_search.search_google_places(
            http, query="감천문화마을", api_key="k"
        )
    assert len(hits) == 1
    hit = hits[0]
    assert hit["provider"] == "google"
    assert hit["native_id"] == "ChIJ-google-gamcheon"
    assert hit["name"] == "감천문화마을"
    assert hit["latitude"] == 35.0973904
    assert hit["longitude"] == 129.0105924
    assert hit["category"] == "관광 명소"
    assert hit["storage_allowed"] is True
    assert hit["storage_block_reason"] is None


@pytest.mark.asyncio
async def test_search_google_places_error_includes_google_body():
    def handler(request):
        return httpx.Response(
            403,
            json={
                "error": {
                    "code": 403,
                    "message": "Requests from this Android client application are blocked.",
                    "status": "PERMISSION_DENIED",
                }
            },
        )

    async with _client_for(handler) as http:
        with pytest.raises(PlacesApiAuthError) as exc_info:
            await place_search.search_google_places(
                http, query="감천문화마을", api_key="secret-google-key"
            )
    # /place-search의 errors.google에 그대로 실리는 메시지: 상태·이유가 남고 키는 없다.
    message = str(exc_info.value)
    assert "google HTTP 403 PERMISSION_DENIED" in message
    assert "Android client" in message
    assert "secret-google-key" not in message


@pytest.mark.asyncio
async def test_search_kakao_normalizes_xy():
    def handler(request):
        assert "dapi.kakao.com" in str(request.url)
        assert request.headers["Authorization"].startswith("KakaoAK ")
        return httpx.Response(200, json=_KAKAO_RESPONSE)

    async with _client_for(handler) as http:
        hits = await place_search.search_kakao(http, query="감천문화마을", api_key="k")
    assert hits[0]["category"] == "여행 > 관광,명소"
    assert hits[0]["address"] == "부산 사하구 감천동 산10-2"
    assert hits[0]["provider"] == "kakao"
    assert hits[0]["native_id"] == "kakao-gamcheon-123"
    # x=경도, y=위도
    assert hits[0]["longitude"] == 129.010592
    assert hits[0]["latitude"] == 35.097390
    assert hits[0]["road_address"] == "부산 사하구 감내2로 203"
    assert hits[0]["storage_allowed"] is True
    assert hits[0]["storage_block_reason"] is None


@pytest.mark.asyncio
async def test_search_naver_local_converts_and_strips():
    def handler(request):
        assert "openapi.naver.com" in str(request.url)
        assert request.headers["X-Naver-Client-Id"] == "id"
        return httpx.Response(200, json=_NAVER_RESPONSE)

    async with _client_for(handler) as http:
        hits = await place_search.search_naver_local(
            http, query="감천문화마을", client_id="id", client_secret="sec"
        )
    hit = hits[0]
    assert hit["provider"] == "naver"
    assert hit["native_id"] is None
    assert hit["name"] == "감천문화마을"  # <b> 제거됨
    # mapx/mapy(WGS84×10⁷) → 위경도
    assert hit["longitude"] == 129.0104393
    assert hit["latitude"] == 35.0986415
    assert hit["storage_allowed"] is True
    assert hit["storage_block_reason"] is None


@pytest.mark.asyncio
async def test_search_naver_local_unescapes_html_entities_consistently():
    """라이브러리 이관 뒤 이름·주소·분류 모두 <b> 제거에 더해 HTML 엔터티를 푼다(&amp; → &)."""
    response = {
        **_NAVER_RESPONSE,
        "items": [{
            **_NAVER_RESPONSE["items"][0],
            "title": "<b>감천</b> 커피&amp;베이커리",
            "address": "부산광역시 사하구 감천동 10-1 A&amp;B빌딩",
            "roadAddress": "부산광역시 사하구 감내2로 1 A&amp;B빌딩",
            "category": "카페,디저트&gt;베이커리",
        }],
    }

    async with _client_for(lambda request: httpx.Response(200, json=response)) as http:
        hits = await place_search.search_naver_local(
            http, query="감천", client_id="id", client_secret="sec"
        )
    assert hits[0]["name"] == "감천 커피&베이커리"
    assert hits[0]["address"] == "부산광역시 사하구 감천동 10-1 A&B빌딩"
    assert hits[0]["road_address"] == "부산광역시 사하구 감내2로 1 A&B빌딩"
    assert hits[0]["category"] == "카페,디저트>베이커리"


@pytest.mark.asyncio
async def test_search_kakao_schema_drift_is_an_error_not_empty():
    """원천이 키 이름을 바꾸면 빈 후보가 아니라 오류다(/place-search가 errors.kakao로 격리)."""
    document = dict(_KAKAO_RESPONSE["documents"][0])
    document["placeName"] = document.pop("place_name")
    response = {**_KAKAO_RESPONSE, "documents": [document]}

    async with _client_for(lambda request: httpx.Response(200, json=response)) as http:
        with pytest.raises(PlacesApiSchemaDriftError) as exc_info:
            await place_search.search_kakao(http, query="감천", api_key="k")
    assert exc_info.value.missing_fields == {"place_name": ("place_name",)}


async def test_gemini_place_opinion_parses(monkeypatch):
    captured: dict = {}

    async def fake_complete_json(*a, **k):
        captured.update(k)
        return '{"best_name":"감천문화마을","latitude":35.097,"longitude":129.01,"category":"관광지","confidence":0.9,"reason":"세 provider 일치"}'

    monkeypatch.setattr(llm_client, "complete_json", fake_complete_json)
    runtime = llm_client.LlmRuntime(model="gemini-2.5-flash", gemini_api_key="k")
    out = await place_search.gemini_place_opinion(
        runtime, query="감천문화마을", hits=[{"provider": "google", "name": "감천문화마을"}]
    )
    assert out is not None
    assert out["best_name"] == "감천문화마을"
    assert out["confidence"] == 0.9
    # 대화형: 단발 호출 + 분 윈도우 무대기(quota_max_wait=0).
    assert captured["max_attempts"] == 1
    assert captured["quota_max_wait"] == 0


async def test_gemini_place_opinion_failure_returns_none(monkeypatch):
    async def boom(*a, **k):
        raise llm_client.LlmRequestError("fail", status_code=500, model="gemini-2.5-flash")

    monkeypatch.setattr(llm_client, "complete_json", boom)
    runtime = llm_client.LlmRuntime(model="gemini-2.5-flash", gemini_api_key="k")
    assert (
        await place_search.gemini_place_opinion(
            runtime, query="x", hits=[{"provider": "kakao", "name": "x"}]
        )
        is None
    )
    # 빈 후보면 호출 없이 None.
    assert await place_search.gemini_place_opinion(runtime, query="x", hits=[]) is None


async def test_gemini_place_opinion_quota_busy_absorbed_or_raised(monkeypatch):
    async def busy(*a, **k):
        raise llm_client.GeminiQuotaBusy("분 윈도우 가득 참")

    monkeypatch.setattr(llm_client, "complete_json", busy)
    runtime = llm_client.LlmRuntime(model="gemini-2.5-flash", gemini_api_key="k")
    hits = [{"provider": "kakao", "name": "x"}]
    # 기본(raise_on_error=False): busy도 None으로 흡수(검색 흐름 비차단).
    assert await place_search.gemini_place_opinion(runtime, query="x", hits=hits) is None
    # raise_on_error=True: 호출부(routes)가 정확한 메시지로 매핑하도록 전파.
    with pytest.raises(llm_client.GeminiQuotaBusy):
        await place_search.gemini_place_opinion(
            runtime, query="x", hits=hits, raise_on_error=True
        )


@pytest_asyncio.fixture
async def api_client(session_factory):
    async def override_get_session():
        async with session_factory() as s:
            yield s

    async def override_repeatable_read_session():
        async with session_factory() as s:
            yield s

    app.dependency_overrides[get_session] = override_get_session
    app.dependency_overrides[
        get_repeatable_read_session
    ] = override_repeatable_read_session
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as ac:
        yield ac
    app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_place_search_endpoint_isolates_missing_keys(api_client, monkeypatch):
    # 테스트 환경은 provider 키가 없으므로 모두 빈 결과 + errors에 사유.
    resp = await api_client.get("/api/v1/place-search", params={"q": "감천문화마을"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["query"] == "감천문화마을"
    searched_at = datetime.fromisoformat(body["searched_at"])
    assert searched_at.tzinfo is not None
    assert body["google"] == [] and body["kakao"] == [] and body["naver"] == []
    assert set(body["errors"]).issuperset({"google", "kakao", "naver"})
    # Gemini 의견은 GET에서 제거됨(별도 POST /place-search/opinion).
    assert "gemini" not in body


@pytest.mark.asyncio
async def test_place_search_endpoint_returns_lat_and_lon(api_client, monkeypatch):
    async def fake_secret(_session, _key):
        return "test-key", None

    async def found(*_args, **_kwargs):
        return [place_search._hit("kakao", "감천문화마을", latitude=35.1, longitude=129.0)]

    async def none(*_args, **_kwargs):
        return []

    monkeypatch.setattr(routes.settings_service, "try_get_secret", fake_secret)
    monkeypatch.setattr(place_search, "search_google_places", none)
    monkeypatch.setattr(place_search, "search_kakao", found)
    monkeypatch.setattr(place_search, "search_naver_local", none)
    body = (await api_client.get("/api/v1/place-search", params={"q": "감천문화마을"})).json()
    assert (body["kakao"][0]["lat"], body["kakao"][0]["lon"]) == (35.1, 129.0)
    assert not {"latitude", "longitude"} & body["kakao"][0].keys()


@pytest.mark.asyncio
async def test_place_search_opinion_endpoint_bounded(api_client, monkeypatch):
    # 빈 후보 → LLM 호출 없이 None.
    empty = await api_client.post(
        "/api/v1/place-search/opinion", json={"query": "감천문화마을", "hits": []}
    )
    assert empty.status_code == 200
    assert empty.json() == {"gemini": None, "error": None}

    google_hit = {
        "provider": "google",
        "name": "감천문화마을",
        "address": None,
        "road_address": None,
        "lat": 35.1,
        "lon": 129.0,
        "category": None,
    }
    hit = {
        "provider": "kakao",
        "name": "감천문화마을",
        "address": None,
        "road_address": None,
        "lat": 35.1,
        "lon": 129.0,
        "category": None,
    }

    async def fake_opinion(runtime, *, query, hits, **kwargs):
        # 안쪽은 저장하는 이름을 그대로 쓴다.
        assert (hits[0]["latitude"], hits[0]["longitude"]) == (35.1, 129.0)
        return {
            "best_name": "감천문화마을",
            "latitude": 35.1,
            "longitude": 129.0,
            "confidence": 0.9,
            "reason": "ok",
        }

    monkeypatch.setattr(place_search, "gemini_place_opinion", fake_opinion)
    google_only = await api_client.post(
        "/api/v1/place-search/opinion",
        json={"query": "감천문화마을", "hits": [google_hit]},
    )
    assert google_only.status_code == 200
    assert google_only.json() == {"gemini": None, "error": None}

    ok = await api_client.post(
        "/api/v1/place-search/opinion",
        json={"query": "감천문화마을", "hits": [hit]},
    )
    assert ok.status_code == 200
    ok_body = ok.json()
    assert ok_body["error"] is None
    assert ok_body["gemini"] == {
        "best_name": "감천문화마을", "lat": 35.1, "lon": 129.0, "confidence": 0.9, "reason": "ok",
    }

    # LLM 실패는 500이 아니라 gemini=null로 흡수.
    async def boom(runtime, *, query, hits, **kwargs):
        raise RuntimeError("llm down")

    monkeypatch.setattr(place_search, "gemini_place_opinion", boom)
    failed = await api_client.post(
        "/api/v1/place-search/opinion",
        json={"query": "감천문화마을", "hits": [hit]},
    )
    assert failed.status_code == 200
    assert failed.json()["gemini"] is None
    assert failed.json()["error"]

    # 분 윈도우 혼잡(GeminiQuotaBusy)은 오도성 "시간 초과" 대신 정확한 안내로 매핑.
    async def busy(runtime, *, query, hits, **kwargs):
        raise llm_client.GeminiQuotaBusy("분 윈도우 가득 참")

    monkeypatch.setattr(place_search, "gemini_place_opinion", busy)
    busy_resp = await api_client.post(
        "/api/v1/place-search/opinion",
        json={"query": "감천문화마을", "hits": [hit]},
    )
    assert busy_resp.status_code == 200
    busy_body = busy_resp.json()
    assert busy_body["gemini"] is None
    assert "쿼터 윈도우 대기 중" in busy_body["error"]
    assert "시간 초과" not in busy_body["error"]

    too_many = await api_client.post(
        "/api/v1/place-search/opinion",
        json={"query": "감천문화마을", "hits": [hit] * 16},
    )
    assert too_many.status_code == 422


@pytest.mark.asyncio
async def test_place_search_endpoint_returns_partial_results_after_provider_deadline(
    api_client, monkeypatch
):
    async def fake_secret(_session, _key):
        return "test-key", None

    async def slow_google(*_args, **_kwargs):
        await asyncio.sleep(routes.PLACE_SEARCH_PROVIDER_TIMEOUT_SECONDS + 1)
        return []

    async def fast_kakao(*_args, **_kwargs):
        return [{"provider": "kakao", "name": "빠른 결과"}]

    async def fast_naver(*_args, **_kwargs):
        return []

    monkeypatch.setattr(routes.settings_service, "try_get_secret", fake_secret)
    monkeypatch.setattr(place_search, "search_google_places", slow_google)
    monkeypatch.setattr(place_search, "search_kakao", fast_kakao)
    monkeypatch.setattr(place_search, "search_naver_local", fast_naver)

    loop = asyncio.get_running_loop()
    started = loop.time()
    response = await api_client.get("/api/v1/place-search", params={"q": "부산 카페"})
    elapsed = loop.time() - started

    assert response.status_code == 200
    assert elapsed < routes.PLACE_SEARCH_PROVIDER_TIMEOUT_SECONDS + 0.8
    body = response.json()
    assert body["kakao"] == [{"provider": "kakao", "name": "빠른 결과"}]
    assert "Google 검색이 3초 안에 응답하지 않았습니다" in body["errors"]["google"]
