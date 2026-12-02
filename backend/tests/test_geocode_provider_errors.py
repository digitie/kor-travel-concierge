"""보조 지오코딩 provider 실패는 빈 후보로 계속하되 숨기지 않는다(T-213).

2026-12-02: concierge NCP 키가 Maps Geocoding에 401(errorCode 200)이었는데, 모든 예외를 빈 후보로
바꾸는 경로 때문에 운영에서 드러나지 않았다. 인증·형식 변경은 ERROR 로그와 지표로 남아야 한다.
"""

from __future__ import annotations

import logging

import pytest
from placesapi import (
    PlacesApiAuthError,
    PlacesApiRateLimitError,
    PlacesApiSchemaDriftError,
)

from ktc import telemetry
from ktc.etl import geocode_service
from ktc.etl.geocoding import GeocodeCandidate


class _Geocoder:
    def __init__(self, result=None, error: Exception | None = None) -> None:
        self.result = result or []
        self.error = error
        self.calls = 0

    async def geocode(self, query: str):
        self.calls += 1
        if self.error is not None:
            raise self.error
        return self.result


def _count(provider: str, kind: str) -> float:
    return telemetry.GEOCODE_PROVIDER_ERRORS.labels(provider=provider, kind=kind)._value.get()


@pytest.fixture(autouse=True)
def _fresh_auth_report(monkeypatch):
    monkeypatch.setattr(geocode_service, "_auth_failure_reported", set())


async def test_naver_auth_failure_is_logged_as_error_and_counted(caplog):
    auth = PlacesApiAuthError(
        "naver_cloud HTTP 401 200: Authentication information are missing",
        provider="naver_cloud",
        code="200",
        http_status=401,
    )
    naver = _Geocoder(error=auth)
    before = _count("naver", "auth")

    with caplog.at_level(logging.WARNING, logger="ktc.etl.geocode_service"):
        decision = await geocode_service.geocode_query("판교로 242", naver=naver)

    # 결과는 예전과 같다(빈 후보 → no_result). 다만 실패가 드러난다.
    assert decision.status == "needs_review" and decision.reason == "no_result"
    assert naver.calls == 1
    assert _count("naver", "auth") == before + 1
    errors = [r for r in caplog.records if r.levelno == logging.ERROR]
    assert len(errors) == 1
    assert "provider=naver" in errors[0].getMessage()
    assert "PlacesApiAuthError" in errors[0].getMessage()


async def test_kakao_drift_is_error_but_pipeline_continues_with_naver(caplog):
    drift = PlacesApiSchemaDriftError(
        "schema drift", endpoint="kakao:search/address.json documents",
        missing_fields={"x": ("x",)},
    )
    kakao = _Geocoder(error=drift)
    naver = _Geocoder(result=[GeocodeCandidate(latitude=37.4, longitude=127.1, source="naver")])
    before = _count("kakao", "schema_drift")

    with caplog.at_level(logging.WARNING, logger="ktc.etl.geocode_service"):
        decision = await geocode_service.geocode_query("판교로 242", kakao=kakao, naver=naver)

    assert naver.calls == 1  # Kakao가 실패해도 Naver로 계속한다.
    assert decision.candidate is not None and decision.candidate.source == "naver"
    assert _count("kakao", "schema_drift") == before + 1
    assert any(r.levelno == logging.ERROR for r in caplog.records)


async def test_rate_limit_is_warning_not_error(caplog):
    kakao = _Geocoder(error=PlacesApiRateLimitError("kakao HTTP 429", http_status=429))
    before = _count("kakao", "rate_limit")

    with caplog.at_level(logging.WARNING, logger="ktc.etl.geocode_service"):
        await geocode_service.geocode_query("판교로 242", kakao=kakao)

    assert _count("kakao", "rate_limit") == before + 1
    assert [r.levelno for r in caplog.records] == [logging.WARNING]


async def test_repeated_auth_failure_logs_error_once_and_counts_every_time(caplog):
    """죽은 NCP 키는 후보마다 401이다 — ERROR는 첫 번째만, 이후 DEBUG. 지표는 매번 센다."""
    naver = _Geocoder(error=PlacesApiAuthError("naver_cloud HTTP 401 200", http_status=401))
    before = _count("naver", "auth")

    with caplog.at_level(logging.DEBUG, logger="ktc.etl.geocode_service"):
        for _ in range(3):
            await geocode_service.geocode_query("판교로 242", naver=naver)

    assert _count("naver", "auth") == before + 3
    levels = [r.levelno for r in caplog.records if "provider=naver" in r.getMessage()]
    assert levels == [logging.ERROR, logging.DEBUG, logging.DEBUG]
