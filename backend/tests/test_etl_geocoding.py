"""geocoding 호출 유틸리티·백오프·정규화·평가 테스트."""

from __future__ import annotations

import httpx
import pytest
import pytest_asyncio
from placesapi import (
    PlacesApiAuthError,
    PlacesApiBadRequestError,
    PlacesApiRateLimitError,
    PlacesApiServerError,
    PlacesApiTimeoutError,
)

from ktc.etl import geocoding
from ktc.etl.geocoding import (
    GeocodeCandidate,
    KakaoGeocoder,
    NaverGeocoder,
    evaluate_geocode,
    geocode_with_vworld,
    normalize_to_wgs84,
    request_with_backoff,
    reverse_with_vworld,
)

# Kakao 표본은 원천의 실제 키 집합을 따른다 — python-places-api가 키가 모든 행에서
# 사라지면 형식 변경(PlacesApiSchemaDriftError)으로 본다.
def _kakao_jibun(name: str, x: str, y: str) -> dict:
    return {
        "address_name": name, "region_1depth_name": "", "region_2depth_name": "",
        "region_3depth_name": "", "h_code": "", "b_code": "", "mountain_yn": "N",
        "main_address_no": "", "sub_address_no": "", "x": x, "y": y,
    }


def _kakao_road(name: str, x: str, y: str) -> dict:
    return {
        "address_name": name, "region_1depth_name": "", "region_2depth_name": "",
        "region_3depth_name": "", "road_name": "", "underground_yn": "N",
        "main_building_no": "", "sub_building_no": "", "building_name": "",
        "zone_no": "", "x": x, "y": y,
    }


def _kakao_meta(count: int) -> dict:
    return {"total_count": count, "pageable_count": count, "is_end": True}


_KAKAO_SINGLE = {
    "documents": [
        {
            "address_name": "부산 해운대구 우동",
            "address_type": "REGION_ADDR",
            "x": "129.1604",
            "y": "35.1587",
            "road_address": _kakao_road("부산 해운대구 해운대해변로 264", "129.1604", "35.1587"),
            "address": _kakao_jibun("부산 해운대구 우동 1411", "129.1604", "35.1587"),
        }
    ],
    "meta": _kakao_meta(1),
}

_KAKAO_MULTI = {
    "documents": [
        {"address_name": "중앙로 A", "address_type": "REGION_ADDR", "x": "129.10", "y": "35.10",
         "road_address": None, "address": _kakao_jibun("중앙로 A", "129.10", "35.10")},
        {"address_name": "중앙로 B", "address_type": "REGION_ADDR", "x": "127.00", "y": "37.50",
         "road_address": None, "address": _kakao_jibun("중앙로 B", "127.00", "37.50")},
    ],
    "meta": _kakao_meta(2),
}

_KAKAO_KEYWORD = {
    "documents": [
        {
            "id": "26338954",
            "place_name": "카카오프렌즈 코엑스점",
            "category_name": "가정,생활 > 문구,팬시 > 캐릭터상품",
            "category_group_code": "",
            "category_group_name": "생활,편의",
            "phone": "02-6002-1880",
            "address_name": "서울 강남구 삼성동 159",
            "road_address_name": "서울 강남구 영동대로 513",
            "x": "127.05902969025047",
            "y": "37.51207412593136",
            "place_url": "http://place.map.kakao.com/26338954",
            "distance": "",
        }
    ],
    "meta": {**_kakao_meta(1), "same_name": None},
}

_NAVER_GEOCODE = {
    "status": "OK",
    "meta": {"totalCount": 1, "page": 1, "count": 1},
    "addresses": [
        {
            "roadAddress": "경기도 성남시 분당구 불정로 6",
            "jibunAddress": "경기도 성남시 분당구 정자동 178-1",
            "englishAddress": "6, Buljeong-ro, Bundang-gu, Seongnam-si, Gyeonggi-do",
            "addressElements": [],
            "x": "127.1054328",
            "y": "37.3595963",
            "distance": 0.0,
        }
    ],
    "errorMessage": "",
}


def test_normalize_wgs84_identity():
    assert normalize_to_wgs84(129.16, 35.15) == (129.16, 35.15)
    assert normalize_to_wgs84(129.16, 35.15, source_crs="WGS84") == (129.16, 35.15)


async def test_kakao_geocode_parses(monkeypatch):
    def handler(request):
        assert request.headers["Authorization"].startswith("KakaoAK ")
        return httpx.Response(200, json=_KAKAO_SINGLE)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        geo = KakaoGeocoder("k", http, base_delay=0.0)
        results = await geo.geocode("부산 해운대구 우동")
    assert len(results) == 1
    assert results[0].latitude == 35.1587
    assert results[0].longitude == 129.1604
    assert results[0].road_address == "부산 해운대구 해운대해변로 264"
    assert results[0].source == "kakao"


async def test_kakao_keyword_search_used_when_address_has_no_result():
    seen_paths: list[str] = []

    def handler(request):
        seen_paths.append(request.url.path)
        assert request.headers["Authorization"].startswith("KakaoAK ")
        if request.url.path.endswith("/address.json"):
            return httpx.Response(200, json={"documents": [], "meta": _kakao_meta(0)})
        assert request.url.path.endswith("/keyword.json")
        assert request.url.params["query"] == "카카오프렌즈 코엑스점"
        return httpx.Response(200, json=_KAKAO_KEYWORD)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        geo = KakaoGeocoder("k", http, base_delay=0.0)
        results = await geo.geocode("카카오프렌즈 코엑스점")

    assert seen_paths == [
        "/v2/local/search/address.json",
        "/v2/local/search/keyword.json",
    ]
    assert len(results) == 1
    assert results[0].place_name == "카카오프렌즈 코엑스점"
    assert results[0].road_address == "서울 강남구 영동대로 513"
    assert results[0].category == "가정,생활 > 문구,팬시 > 캐릭터상품"
    assert results[0].source == "kakao_keyword"


async def test_vworld_client_direct_geocode_parses():
    class FakeVWorldClient:
        calls: list[tuple[str, str]]

        def __init__(self):
            self.calls = []

        async def get_coord(self, address, type, **kwargs):
            self.calls.append((address, type))
            if type == "parcel":
                return {"response": {"status": "NOT_FOUND"}}
            return {
                "response": {
                    "status": "OK",
                    "result": {
                        "refined": {"text": "경기도 성남시 분당구 판교로 242"},
                        "point": {"x": "127.101313354", "y": "37.402352535"},
                    },
                }
            }

    client = FakeVWorldClient()
    results = await geocode_with_vworld(client, "판교로 242")

    assert client.calls == [("판교로 242", "road"), ("판교로 242", "parcel")]
    assert len(results) == 1
    assert results[0].source == "vworld"
    assert results[0].longitude == 127.101313354
    assert results[0].latitude == 37.402352535
    assert results[0].road_address == "경기도 성남시 분당구 판교로 242"


async def test_vworld_road_parcel_same_point_merges_addresses():
    class FakeVWorldClient:
        async def get_coord(self, address, type, **kwargs):
            text = "도로명주소" if type == "road" else "지번주소"
            return {
                "response": {
                    "status": "OK",
                    "result": {
                        "refined": {"text": text},
                        "point": {"x": "127.101313354", "y": "37.402352535"},
                    },
                }
            }

    results = await geocode_with_vworld(FakeVWorldClient(), "판교로 242")

    assert len(results) == 1
    assert results[0].road_address == "도로명주소"
    assert results[0].official_address == "지번주소"


async def test_vworld_errors_return_empty_candidates():
    class FakeVWorldClient:
        async def get_coord(self, address, type, **kwargs):
            raise geocoding.VworldError("auth failed")

    assert await geocode_with_vworld(FakeVWorldClient(), "판교로 242") == []


async def test_vworld_client_direct_reverse_parses():
    class FakeVWorldClient:
        async def reverse_geocode_latlon(self, lat, lon, **kwargs):
            if kwargs["type"] == "road":
                text = "경기도 성남시 분당구 판교로 242"
            else:
                text = "경기도 성남시 분당구 삼평동 681"
            return {"response": {"status": "OK", "result": [{"text": text}]}}

    result = await reverse_with_vworld(FakeVWorldClient(), 37.402352535, 127.101313354)

    assert result == {
        "road_address": "경기도 성남시 분당구 판교로 242",
        "parcel_address": "경기도 성남시 분당구 삼평동 681",
    }


async def test_vworld_reverse_errors_return_none_addresses():
    class FakeVWorldClient:
        async def reverse_geocode_latlon(self, lat, lon, **kwargs):
            raise geocoding.VworldError("temporary")

    assert await reverse_with_vworld(FakeVWorldClient(), 37.402352535, 127.101313354) == {
        "road_address": None,
        "parcel_address": None,
    }


async def test_backoff_retries_on_429_with_retry_after():
    calls = {"n": 0}

    async def send():
        calls["n"] += 1
        if calls["n"] < 3:
            raise PlacesApiRateLimitError("429", http_status=429, retry_after=0.0)
        return "ok"

    assert await request_with_backoff(send, max_retries=5, base_delay=0.0) == "ok"
    assert calls["n"] == 3


async def test_backoff_retries_on_5xx_and_network():
    errors = [PlacesApiServerError("503", http_status=503), PlacesApiTimeoutError("t")]

    async def send():
        if errors:
            raise errors.pop(0)
        return "ok"

    assert await request_with_backoff(send, max_retries=2, base_delay=0.0) == "ok"


@pytest.mark.parametrize(
    "error",
    [
        # Kakao 일일 쿼터: HTTP 400 본문 코드 -10
        PlacesApiRateLimitError("kakao HTTP 400 -10", code="-10", http_status=400),
        # Naver 010(사용 한도 초과): 429지만 Retry-After 없음
        PlacesApiRateLimitError("naver HTTP 429 010", code="010", http_status=429),
    ],
)
async def test_backoff_does_not_retry_daily_quota(error):
    calls = {"n": 0}

    async def send():
        calls["n"] += 1
        raise error

    with pytest.raises(PlacesApiRateLimitError):
        await request_with_backoff(send, max_retries=3, base_delay=0.0)
    assert calls["n"] == 1


async def test_backoff_waits_at_least_retry_after(monkeypatch):
    slept: list[float] = []

    async def fake_sleep(seconds):
        slept.append(seconds)

    monkeypatch.setattr(geocoding.asyncio, "sleep", fake_sleep)
    calls = {"n": 0}

    async def send():
        calls["n"] += 1
        if calls["n"] == 1:
            raise PlacesApiRateLimitError("429", http_status=429, retry_after=7.0)
        return "ok"

    assert await request_with_backoff(send, max_retries=2, base_delay=0.0) == "ok"
    assert slept == [7.0]


async def test_backoff_gives_up_after_max():
    calls = {"n": 0}

    async def send():
        calls["n"] += 1
        raise PlacesApiRateLimitError("429", http_status=429, retry_after=0.0)

    with pytest.raises(PlacesApiRateLimitError):
        await request_with_backoff(send, max_retries=2, base_delay=0.0)
    assert calls["n"] == 3


async def test_backoff_does_not_retry_permanent_errors():
    calls = {"n": 0}

    async def send():
        calls["n"] += 1
        raise PlacesApiAuthError("401", http_status=401)

    with pytest.raises(PlacesApiAuthError):
        await request_with_backoff(send, max_retries=3, base_delay=0.0)
    assert calls["n"] == 1


async def test_naver_geocoder_parses_and_rejects_body_error():
    responses = [
        httpx.Response(200, json=_NAVER_GEOCODE),
        httpx.Response(200, json={"status": "INVALID_REQUEST", "meta": {}, "addresses": [],
                                  "errorMessage": "query is INVALID"}),
    ]

    def handler(request):
        assert request.url.path == "/map-geocode/v2/geocode"
        assert request.headers["X-NCP-APIGW-API-KEY-ID"] == "id"
        assert request.headers["X-NCP-APIGW-API-KEY"] == "secret"
        return responses.pop(0)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        geo = NaverGeocoder("id", "secret", http, base_delay=0.0)
        (candidate,) = await geo.geocode("불정로 6")
        # 예전에는 200 본문 오류를 빈 결과로 삼켰다. 이제 오류로 올리고
        # geocode_service가 빈 후보로 다룬다.
        with pytest.raises(PlacesApiBadRequestError):
            await geo.geocode("???")
    assert (candidate.longitude, candidate.latitude) == (127.1054328, 37.3595963)
    assert candidate.road_address == "경기도 성남시 분당구 불정로 6"
    assert candidate.official_address == "경기도 성남시 분당구 정자동 178-1"
    assert candidate.source == "naver"


def test_evaluate_no_result():
    d = evaluate_geocode([])
    assert d.status == "needs_review"
    assert d.reason == "no_result"
    assert d.candidate is None


def test_evaluate_single_matched():
    cand = GeocodeCandidate(latitude=35.1, longitude=129.1)
    d = evaluate_geocode([cand])
    assert d.status == "matched"
    assert d.confidence == 1.0
    assert d.candidate is cand


def test_evaluate_single_unrefined_vworld_goes_to_review():
    # VWorld가 정제 주소 없이 질의를 임의 좌표에 snap한 단일 결과(refined=False, 우버/GS25
    # 같은 비-POI)는 자동 확정하지 않고 검수 큐로 보낸다.
    cand = GeocodeCandidate(
        latitude=37.478, longitude=127.486, source="vworld", refined=False
    )
    d = evaluate_geocode([cand])
    assert d.status == "needs_review"
    assert d.reason == "vworld_unrefined_single"


def test_evaluate_ambiguous_needs_review():
    kakao = [
        GeocodeCandidate(latitude=35.10, longitude=129.10),
        GeocodeCandidate(latitude=37.50, longitude=127.00),
    ]
    d = evaluate_geocode(kakao, secondary=[])
    assert d.status == "needs_review"
    assert d.reason == "ambiguous"


def test_evaluate_disambiguated_by_naver():
    kakao = [
        GeocodeCandidate(latitude=35.1000, longitude=129.1000),
        GeocodeCandidate(latitude=37.50, longitude=127.00),
    ]
    # Naver 최상위가 Kakao 최상위와 매우 근접 -> 확정
    naver = [GeocodeCandidate(latitude=35.1001, longitude=129.1001, source="naver")]
    d = evaluate_geocode(kakao, naver)
    assert d.status == "matched"
    assert d.reason == "disambiguated_by_naver"
    assert d.confidence == 0.7


@pytest.mark.parametrize("mode", ["ok", "nodata", "http_error"])
async def test_canonical_vworld_real_async_client_keeps_consumer_contract(mode):
    """고정 SDK의 실제 HTTP 변환과 소비자 파싱/오류 경계를 네트워크 없이 검증한다."""
    from vworld import VworldClient

    calls = []

    def respond(request):
        params = request.url.params
        calls.append((params["request"].lower(), params["type"]))
        assert params["crs"] == "EPSG:4326"
        if mode == "http_error":
            return httpx.Response(403, json={"error": "test-only"})
        if mode == "nodata":
            return httpx.Response(200, json={"response": {"status": "NOT_FOUND"}})
        text = params["type"] + " address"
        if params["request"].lower() == "getcoord":
            result = {"crs": "EPSG:4326", "point": {"x": "127.101313354", "y": "37.402352535"}}
            return httpx.Response(200, json={"response": {
                "status": "OK", "refined": {"text": text}, "result": result,
            }})
        assert params["point"] == "127.101313354,37.402352535"
        structure = dict.fromkeys(("detail", "level0", "level1", "level2", "level3", "level4A",
                                   "level4AC", "level4L", "level4LC", "level5"), "")
        addresses = [{"type": params["type"], "text": text, "zipcode": "00000", "structure": structure}]
        return httpx.Response(200, json={"response": {"status": "OK", "result": addresses}})

    async with (
        httpx.AsyncClient(transport=httpx.MockTransport(respond)) as session,
        VworldClient(api_key="test-only", session=session, max_retries=0, max_rps=1000) as client,
    ):
        candidates = await geocode_with_vworld(client, "test address")
        reverse = await reverse_with_vworld(client, 37.402352535, 127.101313354)
    assert calls == [("getcoord", "road"), ("getcoord", "parcel"),
                     ("getaddress", "road"), ("getaddress", "parcel")]
    if mode == "ok":
        assert len(candidates) == 1
        assert candidates[0].latitude == 37.402352535
        assert candidates[0].longitude == 127.101313354
        assert candidates[0].road_address == "road address"
        assert candidates[0].official_address == "parcel address"
        assert reverse == {"road_address": "road address", "parcel_address": "parcel address"}
    else:
        assert candidates == []
        assert reverse == {"road_address": None, "parcel_address": None}
