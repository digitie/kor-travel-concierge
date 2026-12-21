"""geo 토큰·격리 재해결·오류·dirty 공급 효과 회귀."""

import asyncio
from itertools import product
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
from ktc.etl import admin_region_service as service
from ktc.models import FeatureExport, TravelPlace
from ktc.services import feature_export_service, settings_service
from sqlalchemy import select

TOKEN = "dd1-" + "a" * 32
OTHER = "dd1-" + "b" * 32
SETTINGS = SimpleNamespace(KOR_TRAVEL_GEO_V2_BASE_URL="http://geo.test")


def region(token=TOKEN):
    return service.AdminRegion("11680", "강남구", "1168010100", "역삼동", token)


async def seed(session_factory, **kwargs):
    async with session_factory() as session:
        place = TravelPlace(
            name="재해결 장소",
            latitude=37.5,
            longitude=127.0,
            is_geocoded=True,
            **kwargs,
        )
        session.add(place)
        await session.commit()
        return place.place_id


async def secret(_session, _key):
    return "test-key"


@pytest.mark.parametrize("token", [None, TOKEN])
async def test_reverse_token_and_header_without_query(token):
    def handler(request):
        assert "key" not in request.url.params
        assert request.headers["X-KTG-API-Key"] == "test-key"
        payload = {
            "status": "OK",
            "candidates": [{"region": {"sig_cd": "11680", "bjd_cd": "1168010100"}}],
        }
        if token:
            payload["dataset"] = {"data_token": token}
        return httpx.Response(200, json=payload)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        result = await service.fetch_admin_region(
            client, lat=37.5, lon=127.0, base_url="http://geo.test", api_key="test-key"
        )
    assert result.data_token == token


@pytest.mark.parametrize(
    "fallback_token,expected", [(TOKEN, TOKEN), (OTHER, None), (None, None)]
)
async def test_partial_merge_never_seals_mixed_dataset(fallback_token, expected):
    def handler(request):
        assert "key" not in request.url.params
        assert request.headers["X-KTG-API-Key"] == "test-key"
        if request.url.path == "/v2/reverse":
            return httpx.Response(
                200,
                json={
                    "status": "OK",
                    "dataset": {"data_token": TOKEN},
                    "candidates": [{"region": {"sig_cd": "11680"}}],
                },
            )
        return httpx.Response(
            200,
            json={
                "status": "OK",
                "dataset": {"data_token": fallback_token},
                "sido": [],
                "sigungu": [],
                "emd": [{"code": "11680101"}],
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        result = await service.fetch_admin_region(
            client, lat=37.5, lon=127.0, base_url="http://geo.test", api_key="test-key"
        )
    assert result.sigungu_code == "11680"
    assert result.legal_dong_code == "1168010100"
    assert result.data_token == expected


@pytest.mark.parametrize(
    "payload",
    [
        [],
        {"status": "ERROR"},
        {"status": "NOT_FOUND", "candidates": [{"region": {"sig_cd": "11680"}}]},
        {"status": "OK", "dataset": "bad"},
        {"status": "OK", "dataset": {"data_token": "invalid"}},
    ],
)
async def test_malformed_success_is_error_not_unresolved(payload):
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda request: httpx.Response(200, json=payload))
    ) as client:
        with pytest.raises((ValueError, TypeError)):
            await service.fetch_admin_region_lookup(
                client,
                lat=37.5,
                lon=127,
                base_url="http://geo.test",
                api_key="test-key",
            )


async def test_refresh_unresolved_retains_codes_but_does_not_export_provenance(
    session_factory, monkeypatch
):
    from .test_feature_export_api import _seed_ready_candidate

    candidate_id, place_id = await _seed_ready_candidate(session_factory)
    async with session_factory() as session:
        place = await session.get(TravelPlace, place_id)
        service.apply_admin_region(place, region(OTHER))
        await session.commit()
        await feature_export_service.sync_dirty(session)
    monkeypatch.setattr(settings_service, "get_secret", secret)
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(
                200, json={"status": "NOT_FOUND", "dataset": {"data_token": TOKEN}}
            )
        )
    ) as client:
        result = await service.refresh_place_admin_codes_isolated(
            session_factory,
            place_id,
            data_token=TOKEN,
            settings=SETTINGS,
            http_client=client,
        )
    assert result.outcome == "unresolved" and result.dirty
    async with session_factory() as session:
        place = await session.get(TravelPlace, place_id)
        assert place.sigungu_code == "11680" and place.legal_dong_code == "1168010100"
        assert place.admin_code_geo_data_token == TOKEN
        assert place.admin_code_source == service.ADMIN_CODE_SOURCE_UNRESOLVED
        assert await feature_export_service.sync_dirty(session) == 1
        exported = (
            await session.execute(
                select(FeatureExport).where(FeatureExport.candidate_id == candidate_id)
            )
        ).scalar_one()
        assert exported.payload_json["place"]["address"]["geo_data_token"] is None
        assert await feature_export_service.sync_feature_exports(session) == 0


async def test_refresh_success_dirty_golden_and_repeat_no_change(
    session_factory, monkeypatch
):
    from .test_feature_export_api import _seed_ready_candidate

    candidate_id, place_id = await _seed_ready_candidate(session_factory)
    async with session_factory() as session:
        await feature_export_service.sync_dirty(session)
    monkeypatch.setattr(settings_service, "get_secret", secret)

    async def lookup(*args, **kwargs):
        return service.AdminLookup(region(), TOKEN)

    monkeypatch.setattr(service, "resolve_admin_region_lookup", lookup)
    first = await service.refresh_place_admin_codes_isolated(
        session_factory, place_id, data_token=TOKEN, settings=SETTINGS
    )
    assert first.outcome == "resolved" and first.dirty
    async with session_factory() as session:
        assert await feature_export_service.sync_dirty(session) == 1
        exported = (
            await session.execute(
                select(FeatureExport).where(FeatureExport.candidate_id == candidate_id)
            )
        ).scalar_one()
        assert exported.payload_json["place"]["address"]["geo_data_token"] == TOKEN
        assert await feature_export_service.sync_feature_exports(session) == 0
    again = await service.refresh_place_admin_codes_isolated(
        session_factory, place_id, data_token=TOKEN, settings=SETTINGS
    )
    assert again.outcome == "resolved" and not again.dirty
    async with session_factory() as session:
        assert await feature_export_service.sync_dirty(session) == 0


@pytest.mark.parametrize(
    "error",
    [
        httpx.ConnectTimeout("test"),
        httpx.ReadTimeout("test"),
        ValueError("json"),
        httpx.HTTPStatusError(
            "test",
            request=httpx.Request("POST", "http://geo.test"),
            response=httpx.Response(503),
        ),
    ],
)
async def test_refresh_errors_do_not_record_attempt(
    session_factory, monkeypatch, error
):
    place_id = await seed(
        session_factory,
        sigungu_code="11680",
        legal_dong_code="1168010100",
        admin_code_geo_data_token=OTHER,
    )
    monkeypatch.setattr(settings_service, "get_secret", secret)

    async def lookup(*args, **kwargs):
        raise error

    monkeypatch.setattr(service, "resolve_admin_region_lookup", lookup)
    result = await service.refresh_place_admin_codes_isolated(
        session_factory, place_id, data_token=TOKEN, settings=SETTINGS
    )
    assert result.outcome == "errored" and not result.dirty
    async with session_factory() as session:
        place = await session.get(TravelPlace, place_id)
        assert (
            place.admin_code_geo_data_token == OTHER and place.sigungu_code == "11680"
        )


@pytest.mark.parametrize("changed", ["coordinate", "token"])
async def test_refresh_fence_rejects_late_response(
    session_factory, monkeypatch, changed
):
    place_id = await seed(session_factory)
    monkeypatch.setattr(settings_service, "get_secret", secret)
    started, resume = asyncio.Event(), asyncio.Event()

    async def lookup(*args, **kwargs):
        started.set()
        await resume.wait()
        return service.AdminLookup(region(), TOKEN)

    monkeypatch.setattr(service, "resolve_admin_region_lookup", lookup)
    task = asyncio.create_task(
        service.refresh_place_admin_codes_isolated(
            session_factory, place_id, data_token=TOKEN, settings=SETTINGS
        )
    )
    await asyncio.wait_for(started.wait(), 2)
    async with session_factory() as session:
        place = await session.get(TravelPlace, place_id)
        if changed == "coordinate":
            place.latitude = 38.0
        else:
            place.admin_code_geo_data_token = OTHER
        await session.commit()
    resume.set()
    result = await asyncio.wait_for(task, 2)
    assert result.outcome == "skipped" and not result.dirty
    async with session_factory() as session:
        place = await session.get(TravelPlace, place_id)
        assert place.sigungu_code is None
        assert place.admin_code_geo_data_token != TOKEN


async def test_bool_complete_skip_does_not_http_or_mutate(session_factory, monkeypatch):
    place_id = await seed(
        session_factory, sigungu_code="11680", legal_dong_code="1168010100"
    )

    calls = []

    async def forbidden(*args, **kwargs):
        calls.append(1)
        raise AssertionError("완성 코드는 기존 bool 경로에서 조회하지 않는다")

    monkeypatch.setattr(service, "resolve_admin_region", forbidden)
    assert (
        await service.enrich_place_admin_codes_isolated(
            session_factory, place_id, settings=SETTINGS
        )
        is False
    )
    assert calls == []
    async with session_factory() as session:
        assert (
            await session.get(TravelPlace, place_id)
        ).admin_code_geo_data_token is None


@pytest.mark.parametrize("isolated", [False, True])
async def test_real_factory_receives_connect_timeout_and_error_is_best_effort(
    session_factory, monkeypatch, isolated
):
    place_id = await seed(session_factory)
    monkeypatch.setattr(settings_service, "get_secret", secret)
    received = []

    def factory(**kwargs):
        received.append(kwargs["timeout"])
        raise httpx.ConnectTimeout("접속 실패")

    monkeypatch.setattr(service.httpx, "AsyncClient", factory)
    if isolated:
        result = await service.enrich_place_admin_codes_isolated(
            session_factory, place_id, settings=SETTINGS
        )
    else:
        async with session_factory() as session:
            place = await session.get(TravelPlace, place_id)
            result = await service.enrich_place_admin_codes(
                session, place, settings=SETTINGS
            )
    assert result is False
    assert received == [service.GEO_HTTP_TIMEOUT]
    assert received[0].connect == 2 and received[0].read == 10


@pytest.mark.parametrize(
    "broken",
    [
        "missing_candidates",
        "object_candidates",
        "candidate_type",
        "region_type",
        "radius_missing",
        "radius_type",
    ],
)
async def test_refresh_malformed_nested_success_does_not_seal_attempt(
    session_factory, monkeypatch, broken
):
    place_id = await seed(session_factory)
    monkeypatch.setattr(settings_service, "get_secret", secret)

    def handler(request):
        if request.url.path.endswith("within-radius"):
            payload = {
                "status": "OK",
                "dataset": {"data_token": TOKEN},
                "sido": [],
                "sigungu": [],
                "emd": [],
            }
            if broken == "radius_missing":
                del payload["emd"]
            else:
                payload["emd"] = {}
        else:
            payload = {
                "status": "OK",
                "dataset": {"data_token": TOKEN},
                "candidates": [],
            }
            if broken == "missing_candidates":
                del payload["candidates"]
            elif broken == "object_candidates":
                payload["candidates"] = {}
            elif broken == "candidate_type":
                payload["candidates"] = ["bad"]
            elif broken == "region_type":
                payload["candidates"] = [{"region": []}]
        return httpx.Response(200, json=payload)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        result = await service.refresh_place_admin_codes_isolated(
            session_factory,
            place_id,
            data_token=TOKEN,
            settings=SETTINGS,
            http_client=client,
        )
    assert result.outcome == "errored" and not result.dirty
    async with session_factory() as session:
        assert (
            await session.get(TravelPlace, place_id)
        ).admin_code_geo_data_token is None


async def test_empty_radius_of_other_release_cannot_seal_partial_reverse():
    def handler(request):
        if request.url.path.endswith("within-radius"):
            return httpx.Response(
                200,
                json={
                    "status": "OK",
                    "dataset": {"data_token": OTHER},
                    "sido": [],
                    "sigungu": [],
                    "emd": [],
                },
            )
        return httpx.Response(
            200,
            json={
                "status": "OK",
                "dataset": {"data_token": TOKEN},
                "candidates": [{"region": {"sig_cd": "11680"}}],
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        lookup = await service.fetch_admin_region_lookup(
            client, lat=37.5, lon=127, base_url="http://geo.test", api_key="test-key"
        )
    assert lookup.region.sigungu_code == "11680" and lookup.data_token is None


@pytest.mark.parametrize(
    "token",
    [
        "a" * 40,
        "dd1-" + "A" * 32,
        "dd1-" + "0" * 31,
        "dd1-" + "g" * 32,
        TOKEN + "\n",
        " " + TOKEN,
        "dd1-" + "０" * 32,
        None,
        False,
        [TOKEN],
    ],
)
def test_invalid_token_format_rejected(token):
    assert service.parse_data_token(token) is None


@pytest.mark.parametrize("token", [None, "", TOKEN + "\n", False])
async def test_forced_refresh_requires_a_version_before_opening_session(token):
    def forbidden():
        pytest.fail("버전 없는 재해결은 일반 보강으로 전환하면 안 된다")

    with pytest.raises(ValueError, match="유효한 geo 데이터 토큰"):
        await service.refresh_place_admin_codes_isolated(
            forbidden, 1, data_token=token, settings=SETTINGS
        )


def mock_place_factory(monkeypatch):
    place = TravelPlace(place_id=1, latitude=37.5, longitude=127.0)
    factory = MagicMock()
    session = factory.return_value.__aenter__.return_value
    row = MagicMock()
    row.one_or_none.return_value = (place, 1)
    session.execute = AsyncMock(return_value=row)
    session.commit = AsyncMock()
    monkeypatch.setattr(settings_service, "get_secret", secret)
    place.sigungu_code = "11680"
    place.legal_dong_code = "1168010100"
    place.admin_code_geo_data_token = OTHER
    return factory, place


@pytest.mark.parametrize("observed", [None, OTHER])
async def test_forced_refresh_stops_before_write_on_version_drift(
    monkeypatch, observed
):
    factory, _ = mock_place_factory(monkeypatch)
    lookup = AsyncMock(return_value=service.AdminLookup(region(observed), observed))
    monkeypatch.setattr(service, "resolve_admin_region_lookup", lookup)

    result = await service.refresh_place_admin_codes_isolated(
        factory, 1, data_token=TOKEN, settings=SETTINGS
    )

    lookup.assert_awaited_once()
    assert result.outcome == "errored" and not result.dirty
    factory.assert_called_once_with()


@pytest.mark.parametrize(
    "reverse,radius,expected",
    [
        (TOKEN, TOKEN, TOKEN),
        (TOKEN, OTHER, None),
        (None, TOKEN, None),
        (TOKEN, None, None),
        (None, None, None),
    ],
)
async def test_empty_lookups_only_seal_a_shared_version(reverse, radius, expected):
    def handler(request):
        if request.url.path == "/v2/reverse":
            payload = {"candidates": [], "dataset": {"data_token": reverse}}
        else:
            assert request.url.path == "/v2/regions/within-radius"
            payload = {
                "sido": [],
                "sigungu": [],
                "emd": [],
                "dataset": {"data_token": radius},
            }
        return httpx.Response(200, json={"status": "OK", **payload})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        lookup = await service.fetch_admin_region_lookup(
            client,
            lat=37.5,
            lon=127,
            base_url=SETTINGS.KOR_TRAVEL_GEO_V2_BASE_URL,
            api_key="fixture",
        )
    assert lookup.region is None
    assert lookup.data_token == expected


async def test_coordinate_correction_clears_attempt_before_new_enrichment(
    session_factory, monkeypatch
):
    from ktc.services import place_service

    place_id = await seed(
        session_factory,
        sigungu_code="11680",
        legal_dong_code="1168010100",
        admin_code_geo_data_token=OTHER,
        admin_code_source=service.ADMIN_CODE_SOURCE,
    )
    async with session_factory() as session:
        await place_service.correct_place(
            session, place_id=place_id, updates={"latitude": 37.6}, commit=False
        )
        await session.commit()
    async with session_factory() as session:
        place = await session.get(TravelPlace, place_id)
        assert place.admin_code_geo_data_token is None and place.sigungu_code is None
    monkeypatch.setattr(settings_service, "get_secret", secret)

    async def lookup(*args, **kwargs):
        return service.AdminLookup(region(), TOKEN)

    monkeypatch.setattr(service, "resolve_admin_region_lookup", lookup)
    assert (
        await service.refresh_place_admin_codes_isolated(
            session_factory, place_id, data_token=TOKEN, settings=SETTINGS
        )
    ).outcome == "resolved"
    async with session_factory() as session:
        assert (
            await session.get(TravelPlace, place_id)
        ).admin_code_geo_data_token == TOKEN


@pytest.mark.parametrize("bad", [True, 11680, {}, "True", "123", "１２３４５"])
async def test_bad_reverse_code_is_error_and_not_recorded(
    session_factory, monkeypatch, bad
):
    place_id = await seed(session_factory)
    monkeypatch.setattr(settings_service, "get_secret", secret)
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(
                200,
                json={
                    "status": "OK",
                    "dataset": {"data_token": TOKEN},
                    "candidates": [{"region": {"sig_cd": bad, "bjd_cd": "1168010100"}}],
                },
            )
        )
    ) as client:
        result = await service.refresh_place_admin_codes_isolated(
            session_factory,
            place_id,
            data_token=TOKEN,
            settings=SETTINGS,
            http_client=client,
        )
    assert result.outcome == "errored" and not result.dirty
    async with session_factory() as session:
        place = await session.get(TravelPlace, place_id)
        assert place.sigungu_code is None and place.admin_code_geo_data_token is None


@pytest.mark.parametrize(
    "bad", [{}, {"code": True}, {"code": "123"}, {"code": "11680", "name": False}]
)
async def test_bad_radius_item_is_error(bad):
    def handler(request):
        if request.url.path.endswith("reverse"):
            return httpx.Response(
                200,
                json={
                    "status": "OK",
                    "dataset": {"data_token": TOKEN},
                    "candidates": [],
                },
            )
        return httpx.Response(
            200,
            json={
                "status": "OK",
                "dataset": {"data_token": TOKEN},
                "sido": [],
                "sigungu": [bad],
                "emd": [],
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises((TypeError, ValueError)):
            await service.fetch_admin_region_lookup(
                client,
                lat=37.5,
                lon=127,
                base_url="http://geo.test",
                api_key="test-key",
            )


async def test_refresh_and_export_sync_share_lock_and_have_one_change(
    session_factory, monkeypatch
):
    from .test_feature_export_api import _seed_ready_candidate

    candidate_id, place_id = await _seed_ready_candidate(session_factory)
    async with session_factory() as session:
        await feature_export_service.sync_dirty(session)
    monkeypatch.setattr(settings_service, "get_secret", secret)

    async def lookup(*args, **kwargs):
        return service.AdminLookup(region(), TOKEN)

    monkeypatch.setattr(service, "resolve_admin_region_lookup", lookup)

    async def sync():
        async with session_factory() as session:
            return await feature_export_service.sync_dirty(session)

    result, _ = await asyncio.wait_for(
        asyncio.gather(
            service.refresh_place_admin_codes_isolated(
                session_factory, place_id, data_token=TOKEN, settings=SETTINGS
            ),
            sync(),
        ),
        3,
    )
    assert result.outcome == "resolved"
    async with session_factory() as session:
        await feature_export_service.sync_dirty(session)
        assert await feature_export_service.sync_feature_exports(session) == 0
        rows = (
            (
                await session.execute(
                    select(FeatureExport).where(
                        FeatureExport.candidate_id == candidate_id
                    )
                )
            )
            .scalars()
            .all()
        )
        assert len(rows) == 1
        assert rows[0].payload_json["place"]["address"]["geo_data_token"] == TOKEN


async def test_empty_reverse_of_other_release_cannot_seal_radius_result():
    def handler(request):
        if request.url.path.endswith("reverse"):
            return httpx.Response(
                200,
                json={
                    "status": "OK",
                    "dataset": {"data_token": OTHER},
                    "candidates": [],
                },
            )
        return httpx.Response(
            200,
            json={
                "status": "OK",
                "dataset": {"data_token": TOKEN},
                "sido": [],
                "sigungu": [{"code": "11680"}],
                "emd": [{"code": "11680101"}],
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        lookup = await service.fetch_admin_region_lookup(
            client, lat=37.5, lon=127, base_url="http://geo.test", api_key="test-key"
        )
    assert lookup.region.sigungu_code == "11680"
    assert lookup.data_token is None and lookup.region.data_token is None


async def lookup_region(client):
    return await service.fetch_admin_region_lookup(
        client,
        lat=37.5,
        lon=127,
        base_url=SETTINGS.KOR_TRAVEL_GEO_V2_BASE_URL,
        api_key="fixture",
    )


def region_client(candidate, *, sido=None, sigungu=None, emd=None, status="OK"):
    def items(code):
        if isinstance(code, dict):
            return [code]
        return [] if code is None else [{"code": code, "relation": "contains"}]

    def handler(request):
        payload = {"status": "OK", "dataset": {"data_token": TOKEN}}
        if request.url.path == "/v2/reverse":
            payload["candidates"] = [candidate]
        else:
            assert request.url.path == "/v2/regions/within-radius"
            payload.update(
                status=status, sido=items(sido), sigungu=items(sigungu), emd=items(emd)
            )
        return httpx.Response(200, json=payload)

    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


@pytest.mark.parametrize(
    "candidate,radius",
    [
        ({"region": {"sig_cd": "11680"}}, {"sigungu": "11650", "emd": "11650108"}),
        ({"region": {"bjd_cd": "1168010100"}}, {"sigungu": "11650"}),
        ({"region": {"sig_cd": "11680"}}, {"emd": "11650108"}),
        ({"region": {"sig_cd": "11680"}}, {"sigungu": "11650"}),
        ({"region": {"bjd_cd": "1168010100"}}, {"emd": "11680102"}),
        ({}, {"sigungu": "11680", "emd": "11650108"}),
        ({}, {"sido": "26", "sigungu": "11680"}),
        ({"region": {"sig_cd": "26"}}, {"sigungu": "11680"}),
        ({"region": {"sig_cd": "11", "bjd_cd": "26110101"}}, {}),
        ({"region": {"sig_cd": "11680", "bjd_cd": "1165010800"}}, {}),
        (
            {"region": {"sig_cd": "11680"}, "address": {"legal_dong_code": "11650108"}},
            {},
        ),
        (
            {
                "region": {"bjd_cd": "11680101"},
                "address": {"legal_dong_code": "11650108"},
            },
            {},
        ),
        ({}, {"status": "NOT_FOUND", "sigungu": "11680"}),
        ({}, {"emd": "1168010100"}),
        ({"region": {"sig_cd": "11"}}, {"sido": "41"}),
        ({"region": {"sig_cd": "11680"}}, {"sido": "26"}),
        ({"region": {"bjd_cd": "11680101"}}, {"sido": "26"}),
        ({"address": {"legal_dong_code": "1168010123"}}, {"sido": "26"}),
        ({"region": {"sig_cd": "11 "}}, {}),
        ({"region": {"bjd_cd": ""}}, {}),
        ({"address": {"legal_dong_code": "116801010"}}, {}),
        ({}, {"sido": " 11"}),
        ({}, {"sigungu": "11680 "}),
        ({}, {"emd": "11680101\n"}),
    ],
)
async def test_region_contract_refuses_conflict_before_write(
    monkeypatch, candidate, radius
):
    async with region_client(candidate, **radius) as client:
        with pytest.raises(ValueError):
            await lookup_region(client)
        factory, place = mock_place_factory(monkeypatch)
        result = await service.refresh_place_admin_codes_isolated(
            factory, 1, data_token=TOKEN, settings=SETTINGS, http_client=client
        )
    assert result.outcome == "errored" and not result.dirty
    assert (
        place.sigungu_code,
        place.legal_dong_code,
        place.admin_code_geo_data_token,
    ) == ("11680", "1168010100", OTHER)
    factory.assert_called_once_with()


@pytest.mark.parametrize(
    "candidate,radius,expected",
    [
        ({"region": {"sig_cd": "11680", "bjd_cd": "11680101"}}, {}, "1168010100"),
        (
            {"region": {"bjd_cd": "1168010123"}},
            {"sigungu": "11680", "emd": "11680101"},
            "1168010123",
        ),
        (
            {"region": {"sig_cd": "11"}},
            {"sigungu": "11680", "emd": "11680101"},
            "1168010100",
        ),
        (
            {
                "region": {"sig_cd": "11680"},
                "address": {"legal_dong_code": "1168010123"},
            },
            {},
            "1168010123",
        ),
    ],
)
async def test_region_contract_preserves_matching_levels(candidate, radius, expected):
    async with region_client(candidate, **radius) as client:
        lookup = await lookup_region(client)
    assert lookup.region.sigungu_code == "11680"
    assert lookup.region.legal_dong_code == expected
    assert lookup.region.data_token == lookup.data_token == TOKEN


@pytest.mark.parametrize("extra", [{}, {"candidates": []}])
async def test_region_contract_reverse_not_found_needs_no_radius(extra):
    calls = []

    def handler(request):
        calls.append(request.url.path)
        return httpx.Response(
            200, json={"status": "NOT_FOUND", "dataset": {"data_token": TOKEN}, **extra}
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        lookup = await lookup_region(client)
    assert calls == ["/v2/reverse"]
    assert lookup == service.AdminLookup(None, TOKEN)


async def test_region_contract_allows_neighboring_radius_rows():
    def handler(request):
        if request.url.path == "/v2/reverse":
            body = {"candidates": [{"region": {"sig_cd": "11680"}}]}
        else:
            body = {
                "sido": [{"code": "11", "relation": "contains"}],
                "sigungu": [
                    {"code": "11680", "relation": "contains"},
                    {"code": "11650", "relation": "overlaps"},
                ],
                "emd": [
                    {"code": "11680101", "relation": "contains"},
                    {"code": "11650108", "relation": "overlaps"},
                ],
            }
        return httpx.Response(
            200, json={"status": "OK", "dataset": {"data_token": TOKEN}, **body}
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        lookup = await lookup_region(client)
    assert lookup.region.sigungu_code == "11680"
    assert lookup.region.legal_dong_code == "1168010100"
    assert lookup.data_token == TOKEN


@pytest.mark.parametrize(
    "reverse",
    [
        {"sig_cd": "11", "bjd_cd": "11680101", "sido": "서울특별시"},
        {"sig_cd": "11680", "sido": "서울특별시", "sigungu": "강남구"},
        {
            "sig_cd": "11",
            "sido": "서울특별시",
            "sigungu": "다른 구",
            "legal_dong": "다른 동",
        },
    ],
)
async def test_region_contract_matches_names_to_levels(monkeypatch, reverse):
    factory, place = mock_place_factory(monkeypatch)
    monkeypatch.setattr(
        feature_export_service, "acquire_feature_export_lock", AsyncMock()
    )
    monkeypatch.setattr(
        feature_export_service, "mark_place_candidates_dirty", AsyncMock()
    )
    async with region_client(
        {"region": reverse},
        sido={"code": "11", "name": "서울특별시"},
        sigungu={"code": "11680", "name": "강남구"},
        emd={"code": "11680101", "name": "역삼동"},
    ) as client:
        result = await service.refresh_place_admin_codes_isolated(
            factory, 1, data_token=TOKEN, settings=SETTINGS, http_client=client
        )
    assert result.outcome == "resolved" and result.dirty
    assert (place.sigungu_code, place.sigungu_name) == ("11680", "서울특별시 강남구")
    assert (place.legal_dong_code, place.legal_dong_name) == (
        "1168010100",
        "서울특별시 강남구 역삼동",
    )
    assert place.admin_code_geo_data_token == TOKEN
    # 모의 세션 하나가 스냅샷 읽기와 갱신을 모두 기록한다.
    assert factory.return_value.__aenter__.return_value.commit.await_count == 2


@pytest.mark.parametrize(
    "bjd,legal,emd,expected",
    [
        ("5011025626", None, "구좌읍", None),
        ("5011025626", "구좌읍", None, None),
        ("5011025626", "월정리", None, "제주특별자치도 제주시 월정리"),
        ("50110256", "구좌읍", None, None),
    ],
)
async def test_region_contract_li_requires_own_name(bjd, legal, emd, expected):
    async with region_client(
        {
            "region": {"bjd_cd": bjd, "legal_dong": legal, "eup_myeon_dong": emd},
            "address": {"legal_dong_code": "5011025626"},
        },
        sido={"code": "50", "name": "제주특별자치도"},
        sigungu={"code": "50110", "name": "제주시"},
        emd={"code": "50110256", "name": "구좌읍"},
    ) as client:
        lookup = await lookup_region(client)
    assert lookup.region.legal_dong_code == "5011025626"
    assert lookup.region.legal_dong_name == expected


@pytest.mark.parametrize("complete", [True, False])
@pytest.mark.parametrize(
    "legal,explicit,nearby,expected",
    [
        ("구좌읍", None, "구좌읍", None),
        ("구좌읍", "구좌읍", "구좌읍", None),
        ("월정리", "구좌읍", "구좌읍", "월정리"),
        ("월정리", "구좌읍", None, "월정리"),
        ("월정리", None, None, None),
        ("월정리", "월정리", None, None),
        ("월정리", "  월정리  ", "구좌읍", None),
        ("제주시", "구좌읍", "구좌읍", None),
        ("한림읍", "구좌읍", "구좌읍", None),
        ("월정리", "  ", None, None),
        (None, "구좌읍", "구좌읍", None),
    ],
)
async def test_region_contract_li_refresh_requires_parent_evidence(
    monkeypatch, complete, legal, explicit, nearby, expected
):
    factory, place = mock_place_factory(monkeypatch)
    monkeypatch.setattr(
        feature_export_service, "acquire_feature_export_lock", AsyncMock()
    )
    monkeypatch.setattr(
        feature_export_service, "mark_place_candidates_dirty", AsyncMock()
    )
    region = {
        "bjd_cd": "5011025626",
        "sido": "제주특별자치도",
        "sigungu": "제주시",
        "legal_dong": legal,
    }
    if explicit is not None:
        region["eup_myeon_dong"] = explicit
    if complete:
        region["sig_cd"] = "50110"
    calls = []

    def handler(request):
        calls.append(request.url.path)
        payload = {"status": "OK", "dataset": {"data_token": TOKEN}}
        if request.url.path == "/v2/reverse":
            payload["candidates"] = [
                {"region": region, "address": {"legal_dong_code": "5011025626"}}
            ]
        else:
            payload.update(
                sido=[{"code": "50", "name": "제주특별자치도"}],
                sigungu=[{"code": "50110", "name": "제주시"}],
                emd=[{"code": "50110256", "name": nearby}],
            )
        return httpx.Response(200, json=payload)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        result = await service.refresh_place_admin_codes_isolated(
            factory, 1, data_token=TOKEN, settings=SETTINGS, http_client=client
        )
    assert calls == (
        ["/v2/reverse"]
        if complete and (not legal or (explicit or "").strip())
        else ["/v2/reverse", "/v2/regions/within-radius"]
    )
    parent = (explicit or "").strip()
    if not complete and parent and nearby and parent != nearby:
        assert result.outcome == "errored" and not result.dirty
        assert place.admin_code_geo_data_token == OTHER
        factory.assert_called_once_with()
        return
    assert result.outcome == "resolved" and result.dirty
    assert place.admin_code_geo_data_token == TOKEN
    assert (place.sigungu_code, place.sigungu_name) == (
        "50110",
        "제주특별자치도 제주시",
    )
    assert place.legal_dong_code == "5011025626"
    assert place.legal_dong_name == (
        f"제주특별자치도 제주시 {expected}" if expected else None
    )


@pytest.mark.parametrize(
    "explicit,nearby,version",
    [
        ("한림읍", "구좌읍", TOKEN),
        (None, "월정리", TOKEN),
        ("구좌읍", "월정리", OTHER),
        (None, "구좌읍", OTHER),
        (None, "구좌읍", None),
    ],
)
async def test_region_contract_li_cannot_use_ambiguous_radius(
    explicit, nearby, version
):
    def handler(request):
        if request.url.path == "/v2/reverse":
            payload = {
                "dataset": {"data_token": TOKEN},
                "candidates": [
                    {
                        "region": {
                            "bjd_cd": "5011025626",
                            "legal_dong": "월정리",
                            "eup_myeon_dong": explicit,
                        }
                    }
                ],
            }
        else:
            payload = {
                "dataset": {"data_token": version},
                "sido": [],
                "sigungu": [],
                "emd": [{"code": "50110256", "name": nearby}],
            }
        return httpx.Response(200, json={"status": "OK", **payload})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        if explicit and version == TOKEN and explicit != nearby:
            with pytest.raises(ValueError, match="명칭 불일치"):
                await lookup_region(client)
            return
        lookup = await lookup_region(client)
    assert lookup.region.legal_dong_code == "5011025626"
    assert lookup.region.legal_dong_name is None
    assert lookup.data_token == (TOKEN if version == TOKEN else None)


async def test_region_contract_hierarchy_matrix():
    # 완전한 역지오코딩이면 반경을 조회하지 않는다. 각 깊이별 접두어 집합으로 대조한다.
    for sig, bjd, addr, sido, sgg, emd in product(
        (None, "11", "11680", "26", "26110"),
        (None, "11680101", "1168010123", "26110101"),
        (None, "11680101", "1168010124"),
        (None, "11", "26"),
        (None, "11680", "11650", "26110"),
        (None, "11680101", "11680102", "26110101"),
    ):
        candidate = {
            "region": {"sig_cd": sig, "bjd_cd": bjd},
            "address": {"legal_dong_code": addr},
        }
        district = sig if sig and len(sig) == 5 else None
        complete = district and (bjd or addr)
        codes = [sig, bjd, addr] if complete else [sig, bjd, addr, sido, sgg, emd]
        conflict = any(
            len({c[:n] for c in codes if c and len(c) >= n}) > 1 for n in (2, 5, 8, 10)
        )
        async with region_client(candidate, sido=sido, sigungu=sgg, emd=emd) as client:
            if conflict:
                with pytest.raises(ValueError):
                    await lookup_region(client)
                continue
            lookup = await lookup_region(client)
        district = district or sgg
        dong = max((bjd or "", addr or "", "" if complete else emd or ""), key=len)
        expected = (
            service.AdminRegion(
                district, None, dong.ljust(10, "0") if dong else None, None, TOKEN
            )
            if district or dong
            else None
        )
        assert lookup == service.AdminLookup(expected, TOKEN), codes


@pytest.mark.parametrize(
    "field,widths",
    [
        ("sig_cd", (2, 5)),
        ("bjd_cd", (8, 10)),
        ("legal_dong_code", (8, 10)),
        ("sido", (2,)),
        ("sigungu", (5,)),
        ("emd", (8,)),
    ],
)
async def test_region_contract_exact_code_widths(field, widths):
    for code in [
        *("1" * n for n in range(12)),
        "１" * widths[0],
        " " + "1" * widths[0],
        "1" * widths[0] + "\n",
        True,
        11,
    ]:
        candidate = {}
        radius = {}
        if field in ("sig_cd", "bjd_cd"):
            candidate["region"] = {field: code}
        elif field == "legal_dong_code":
            candidate["address"] = {field: code}
        else:
            radius[field] = code
        async with region_client(candidate, **radius) as client:
            if (
                isinstance(code, str)
                and code.isascii()
                and code.isdigit()
                and len(code) in widths
            ):
                assert (await lookup_region(client)).data_token == TOKEN
            else:
                with pytest.raises((TypeError, ValueError)):
                    await lookup_region(client)


@pytest.mark.parametrize(
    "reverse,radius",
    [
        ({"sig_cd": "11680", "sido": "서울특별시", "bjd_cd": "11680101"}, {}),
        (
            {},
            {
                "sido": {"code": "11", "name": "서울특별시"},
                "sigungu": "11680",
                "emd": "11680101",
            },
        ),
    ],
)
async def test_region_contract_parent_name_alone_is_not_a_child(reverse, radius):
    async with region_client({"region": reverse}, **radius) as client:
        lookup = await lookup_region(client)
    assert lookup.region == service.AdminRegion(
        "11680", None, "1168010100", None, TOKEN
    )


# Geo acc89c76 ReverseLookup → structure_from_lookup → _candidate_from_reverse_item.
# model_dump(mode='json', exclude_none=True). 리가 없으면 같은 필드에 읍을 보낸다.
GEO_LI = {
    "confidence": 1.0,
    "match_kind": "parcel",
    "address": {
        "type": "parcel",
        "full": "제주특별자치도 제주시 구좌읍",
        "parcel_address": "제주특별자치도 제주시 구좌읍",
        "legal_dong_code": "5011025626",
    },
    "distance_m": 0.0,
    "region": {
        "sig_cd": "50110",
        "bjd_cd": "5011025626",
        "sido": "제주특별자치도",
        "sigungu": "제주시",
        "legal_dong": "월정리",
    },
    "source": "local",
    "metadata": {
        "distance_m": 0.0,
        "zip_source": None,
        "bd_mgt_sn": None,
        "rncode_full": None,
    },
}
GEO_EMD_FALLBACK = {
    **GEO_LI,
    "region": {**GEO_LI["region"], "legal_dong": "구좌읍"},
}


async def refresh_existing(
    monkeypatch, candidate, radius, *, li=False, version=TOKEN, success=False
):
    factory, place = mock_place_factory(monkeypatch)
    place.sigungu_code = "50110" if li else "11680"
    place.sigungu_name = "제주특별자치도 제주시" if li else "서울특별시 강남구"
    place.legal_dong_code = "5011025626" if li else "1168010100"
    place.legal_dong_name = place.sigungu_name + (" 월정리" if li else " 역삼동")
    before = service._admin_snapshot(place, 1)
    dirty = AsyncMock()
    monkeypatch.setattr(
        feature_export_service, "acquire_feature_export_lock", AsyncMock()
    )
    monkeypatch.setattr(feature_export_service, "mark_place_candidates_dirty", dirty)
    calls = []

    def handler(request):
        calls.append(request.url.path)
        if request.url.path == "/v2/reverse":
            body = {"candidates": [candidate], "dataset": {"data_token": TOKEN}}
        else:
            body = {
                "sido": [],
                "sigungu": [],
                "emd": [],
                **radius,
                "dataset": {"data_token": version},
            }
        return httpx.Response(200, json={"status": "OK", **body})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        result = await service.refresh_place_admin_codes_isolated(
            factory, 1, data_token=TOKEN, settings=SETTINGS, http_client=client
        )
    if success:
        assert result.outcome == "resolved"
        assert place.admin_code_geo_data_token == TOKEN
        assert factory.call_count == 2
        dirty.assert_awaited_once()
    else:
        assert result.outcome == "errored" and not result.dirty
        factory.assert_called_once_with()
        dirty.assert_not_awaited()
        assert service._admin_snapshot(place, 1) == before
        assert place.admin_code_geo_data_token == OTHER
    return place, calls


@pytest.mark.parametrize("complete", [True, False])
async def test_region_contract_geo_producer_li(monkeypatch, complete):
    candidate = {**GEO_LI, "region": dict(GEO_LI["region"])}
    if not complete:
        del candidate["region"]["sig_cd"]
    place, calls = await refresh_existing(
        monkeypatch,
        candidate,
        {
            "sigungu": [{"code": "50110", "name": "제주시", "relation": "contains"}],
            "emd": [{"code": "50110256", "name": "구좌읍", "relation": "contains"}],
        },
        li=True,
        success=True,
    )
    assert place.legal_dong_name == "제주특별자치도 제주시 월정리"
    assert place.legal_dong_code == "5011025626"
    assert calls == ["/v2/reverse", "/v2/regions/within-radius"]


@pytest.mark.parametrize(
    "candidate,code,name,version",
    [
        (GEO_EMD_FALLBACK, "50110256", "구좌읍", TOKEN),
        (GEO_LI, "50110256", "월정리", TOKEN),
        (GEO_LI, "50110256", None, TOKEN),
        (GEO_LI, "50110255", "한림읍", TOKEN),
        (GEO_LI, "50110256", "구좌읍", OTHER),
        (GEO_LI, "50110256", "구좌읍", None),
    ],
)
async def test_region_contract_preserve_unverified_li(
    monkeypatch, candidate, code, name, version
):
    await refresh_existing(
        monkeypatch,
        candidate,
        {"emd": [{"code": code, "name": name, "relation": "contains"}]},
        li=True,
        version=version,
    )


@pytest.mark.parametrize(
    "changed",
    [
        {"sido": "부산광역시"},
        {"sigungu": "서초구"},
        {"legal_dong": "개포동"},
        {"sigungu": "서초구", "legal_dong": "개포동"},
    ],
)
async def test_region_contract_same_code_conflicting_names(monkeypatch, changed):
    await refresh_existing(
        monkeypatch,
        {
            "region": {
                "sig_cd": "11",
                "bjd_cd": "11680101",
                "sido": "서울특별시",
                **changed,
            }
        },
        {
            "sido": [{"code": "11", "name": "서울특별시", "relation": "contains"}],
            "sigungu": [{"code": "11680", "name": "강남구"}],
            "emd": [{"code": "11680101", "name": "역삼동", "relation": "contains"}],
        },
    )


@pytest.mark.parametrize(
    "first,second",
    [
        ("overlaps", "contains"),
        ("overlaps", "overlaps"),
        ("contains", "contains"),
        ("invalid", "contains"),
    ],
)
async def test_region_contract_relation_selection(monkeypatch, first, second):
    ok = (first, second) == ("overlaps", "contains")
    place, _ = await refresh_existing(
        monkeypatch,
        {"region": {"sig_cd": "11", "sido": "서울특별시"}},
        {
            "sigungu": [{"code": "11680", "name": "강남구", "relation": "contains"}],
            "emd": [
                {"code": "11680103", "name": "개포동", "relation": first},
                {"code": "11680101", "name": "역삼동", "relation": second},
            ],
        },
        success=ok,
    )
    assert place.legal_dong_code == "1168010100"
    assert place.legal_dong_name == "서울특별시 강남구 역삼동"


@pytest.mark.parametrize(
    "radius",
    [
        {"sido": [{"code": "11", "name": "부산광역시", "relation": "contains"}]},
        {"emd": [{"code": "11680101", "name": "역삼동", "relation": "overlaps"}]},
        {
            "emd": [
                {"code": "11680101", "name": "역삼동", "relation": "contains"},
                {"code": "11680101", "name": "개포동", "relation": "contains"},
            ]
        },
        {
            "emd": [
                {"code": "11680101", "name": "역삼동", "relation": "contains"},
                {"code": "11680101", "name": "역삼동", "relation": "overlaps"},
            ]
        },
    ],
)
async def test_region_contract_ambiguous_radius_preserves_existing(monkeypatch, radius):
    await refresh_existing(
        monkeypatch, {"region": {"sig_cd": "11", "sido": "서울특별시"}}, radius
    )


@pytest.mark.parametrize("name", ["강남구", None])
async def test_region_contract_compatible_names(monkeypatch, name):
    place, _ = await refresh_existing(
        monkeypatch,
        {
            "region": {
                "sig_cd": "11",
                "sido": "서울특별시",
                "sigungu": "강남구",
                "bjd_cd": "11680101",
                "legal_dong": "역삼동",
            }
        },
        {
            "sido": [{"code": "11", "name": "서울 특별시", "relation": "contains"}],
            "sigungu": [{"code": "11680", "name": name, "relation": "contains"}],
            "emd": [{"code": "11680101", "relation": "contains"}],
        },
        success=True,
    )
    assert place.sigungu_name == "서울특별시 강남구"
    assert place.legal_dong_name == "서울특별시 강남구 역삼동"


@pytest.mark.parametrize(
    "candidate,expected", [(GEO_LI, "resolved"), (GEO_EMD_FALLBACK, "errored")]
)
async def test_refresh_li_keeps_persisted_name(
    session_factory, monkeypatch, candidate, expected
):
    monkeypatch.setattr(settings_service, "get_secret", secret)
    name = "제주특별자치도 제주시 월정리"
    place_id = await seed(
        session_factory,
        sigungu_code="50110",
        sigungu_name="제주특별자치도 제주시",
        legal_dong_code="5011025626",
        legal_dong_name=name,
        admin_code_geo_data_token=OTHER,
    )
    async with region_client(
        candidate, emd={"code": "50110256", "name": "구좌읍", "relation": "contains"}
    ) as client:
        result = await service.refresh_place_admin_codes_isolated(
            session_factory,
            place_id,
            data_token=TOKEN,
            settings=SETTINGS,
            http_client=client,
        )
    assert result.outcome == expected
    async with session_factory() as session:
        place = await session.get(TravelPlace, place_id)
        assert place.legal_dong_name == name
        assert place.legal_dong_code == "5011025626"
        assert place.admin_code_geo_data_token == (
            TOKEN if expected == "resolved" else OTHER
        )


async def test_region_contract_address_li_does_not_hide_emd_conflict(monkeypatch):
    await refresh_existing(
        monkeypatch,
        {
            "region": {"bjd_cd": "50110256", "legal_dong": "한림읍"},
            "address": {"legal_dong_code": "5011025626"},
        },
        {"emd": [{"code": "50110256", "name": "구좌읍", "relation": "contains"}]},
    )


@pytest.mark.parametrize("code", ["11680101", "1168010100"])
@pytest.mark.parametrize("field", ["legal_dong", "eup_myeon_dong"])
@pytest.mark.parametrize("sig", ["11680", "11", None])
async def test_address_only_emd_retains_names(monkeypatch, code, field, sig):
    place, calls = await refresh_existing(
        monkeypatch,
        {
            "region": {
                "sig_cd": sig,
                "sido": "서울특별시",
                "sigungu": "강남구",
                field: "역삼동",
            },
            "address": {"legal_dong_code": code},
        },
        {"sigungu": [{"code": "11680", "relation": "contains"}]},
        success=True,
    )
    assert place.sigungu_name == "서울특별시 강남구"
    assert place.legal_dong_code == "1168010100"
    assert place.legal_dong_name == "서울특별시 강남구 역삼동"
    assert calls == (
        ["/v2/reverse"]
        if sig == "11680"
        else ["/v2/reverse", "/v2/regions/within-radius"]
    )


@pytest.mark.parametrize(
    "candidate",
    [
        {"region": {"sig_cd": "11680", "sigungu": "강남구", "bjd_cd": "11680101"}},
        {"region": {"sig_cd": "11680", "legal_dong": "역삼동", "bjd_cd": "11680101"}},
        {"region": {"sig_cd": "11680", "sigungu": "강남구"}},
        {
            "address": {"legal_dong_code": "11680101"},
            "region": {"legal_dong": "역삼동"},
        },
        {
            "region": {"sig_cd": "11680", "sigungu": "강남구"},
            "address": {"legal_dong_code": "1168010100"},
        },
    ],
)
async def test_partial_response_cannot_erase_existing_name(monkeypatch, candidate):
    await refresh_existing(monkeypatch, candidate, {})


@pytest.mark.parametrize(
    "field,wrong", [("sigungu", "서초구"), ("legal_dong", "개포동")]
)
async def test_address_only_emd_checks_radius_names(monkeypatch, field, wrong):
    await refresh_existing(
        monkeypatch,
        {
            "region": {
                "sido": "서울특별시",
                "sigungu": "강남구",
                "legal_dong": "역삼동",
                field: wrong,
            },
            "address": {"legal_dong_code": "11680101"},
        },
        {
            "sigungu": [{"code": "11680", "name": "강남구"}],
            "emd": [{"code": "11680101", "name": "역삼동"}],
        },
    )


async def test_partial_enrichment_preserves_known_district(monkeypatch):
    _, place = mock_place_factory(monkeypatch)
    place.legal_dong_code = None
    place.sigungu_name = "서울특별시 강남구"
    before = service._admin_snapshot(place, 1)
    async with region_client(
        {
            "region": {"sig_cd": "11680", "legal_dong": "역삼동"},
            "address": {"legal_dong_code": "11680101"},
        }
    ) as client:
        assert not await service.enrich_place_admin_codes(
            MagicMock(), place, http_client=client, settings=SETTINGS
        )
    assert service._admin_snapshot(place, 1) == before


async def test_new_emd_code_does_not_inherit_old_name(monkeypatch):
    place, _ = await refresh_existing(
        monkeypatch,
        {
            "region": {"sig_cd": "11680", "sido": "서울특별시", "sigungu": "강남구"},
            "address": {"legal_dong_code": "11680103"},
        },
        {},
        success=True,
    )
    assert place.legal_dong_code == "1168010300"
    assert place.legal_dong_name is None


async def test_unversioned_li_enrichment_can_recover_name_on_refresh(monkeypatch):
    factory, place = mock_place_factory(monkeypatch)
    place.sigungu_code = place.legal_dong_code = None
    place.admin_code_geo_data_token = None

    def unversioned(request):
        assert request.url.path == "/v2/reverse"
        return httpx.Response(200, json={"status": "OK", "candidates": [GEO_LI]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(unversioned)) as client:
        assert await service.enrich_place_admin_codes(
            MagicMock(), place, http_client=client, settings=SETTINGS
        )
    assert place.legal_dong_code == "5011025626"
    assert place.legal_dong_name is None
    assert place.admin_code_geo_data_token is None

    monkeypatch.setattr(
        feature_export_service, "acquire_feature_export_lock", AsyncMock()
    )
    monkeypatch.setattr(
        feature_export_service, "mark_place_candidates_dirty", AsyncMock()
    )
    async with region_client(
        GEO_LI, emd={"code": "50110256", "name": "구좌읍"}
    ) as client:
        result = await service.refresh_place_admin_codes_isolated(
            factory, 1, data_token=TOKEN, settings=SETTINGS, http_client=client
        )
    assert result.outcome == "resolved" and result.dirty
    assert place.legal_dong_name == "제주특별자치도 제주시 월정리"
    assert place.admin_code_geo_data_token == TOKEN
