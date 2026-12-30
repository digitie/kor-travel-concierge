"""Prometheus 지표 label과 오류 분류 단위 테스트."""

from pathlib import Path

import pytest
from fastapi import HTTPException
from kortravelcommon.testing.prometheus import (
    assert_promtool_rules,
    assert_rules_metrics_exposed,
)
from starlette.requests import Request

from ktc.core.config import Settings
from ktc.core.security import require_prometheus_access
from ktc.telemetry import classify_error, label_value, request_path

RULES = Path(__file__).resolve().parents[2] / "deploy/prometheus/alerts.yml"


def test_alert_rules_with_promtool():
    assert_promtool_rules(RULES, RULES.parent / "tests/alerts_test.yml")


def _request(
    path: str,
    *,
    route_path: str | None = None,
    headers: tuple[tuple[str, str], ...] = (),
    client: tuple[str, int] = ("127.0.0.1", 1234),
) -> Request:
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "headers": [
            (name.lower().encode(), value.encode()) for name, value in headers
        ],
        "client": client,
        "server": ("testserver", 80),
    }
    if route_path is not None:
        scope["route"] = type("Route", (), {"path": route_path})()
    return Request(scope)


def test_classify_error_uses_stable_low_cardinality_kinds():
    assert classify_error(
        "YouTube API search 호출 실패(status=403; reason=quotaExceeded)"
    ) == "youtube_quota"
    assert classify_error("YouTube API videos 네트워크 오류") == "network"
    assert classify_error("입력 검증 실패") == "validation"
    assert classify_error("알 수 없는 워커 예외") == "unknown"


def test_label_value_limits_cardinality_and_length():
    assert label_value("seoul jeju") == "seoul_jeju"
    assert label_value("x" * 200, max_length=16) == "x" * 16
    assert label_value("   ") == "unknown"


def test_request_path_uses_route_template_and_groups_unmatched_requests():
    request = _request(
        "/api/v1/videos/video-A-123/transcript",
        route_path="/api/v1/videos/{video_id}/transcript",
    )
    other_request = _request(
        "/api/v1/themes/video/video-B-456/places",
        route_path="/api/v1/themes/video/{video_id}/places",
    )
    unmatched_request = _request("/api/v1/no-route/nonce-123")

    assert request_path(request) == "/api/v1/videos/{video_id}/transcript"
    assert request_path(other_request) == "/api/v1/themes/video/{video_id}/places"
    assert request_path(unmatched_request) == "/unmatched"


@pytest.mark.asyncio
async def test_prometheus_access_rejects_forwarded_peer_without_dedicated_key():
    request = _request(
        "/metrics",
        headers=(("x-forwarded-for", "127.0.0.1"),),
    )
    settings = Settings(APP_ENV="production")

    with pytest.raises(HTTPException) as raised:
        await require_prometheus_access(request, settings)

    assert getattr(raised.value, "status_code", None) == 403


@pytest.mark.asyncio
async def test_scrape_checks_key_without_opening_a_db_session(monkeypatch):
    from unittest.mock import AsyncMock, Mock

    from httpx import ASGITransport, AsyncClient
    from kortravelcommon.health import ProbeSuccess

    from ktc.core import database
    from ktc.core.config import get_settings
    from main import create_app

    app = create_app()
    settings = Settings(
        PROMETHEUS_METRICS_ENABLED=True,
        PROMETHEUS_METRICS_API_KEY="metrics-test-key",
    )
    app.dependency_overrides[get_settings] = lambda: settings
    factory = Mock(side_effect=AssertionError("scrape opened a session"))
    monkeypatch.setattr(database, "async_session_factory", factory)
    monkeypatch.setattr("main.bounded_probe", AsyncMock(return_value=ProbeSuccess(None, 1.0)))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        assert (await client.get("/health")).status_code == 200
        assert (await client.get("/readyz")).status_code == 200
        assert (await client.get("/")).status_code == 200
        assert (await client.get("/metrics")).status_code == 403
        key = settings.PROMETHEUS_METRICS_API_KEY
        assert (await client.get("/metrics", params={"key": key})).status_code == 403
        for name, alias in (("X-API-Key", "X-KTC-Api-Key"), ("X-KTC-Api-Key", "X-API-Key")):
            assert (await client.get("/metrics", headers={name: key, alias: "wrong"})).status_code == 403
            for first, second in ((key, key), (key, "wrong"), ("wrong", key), (key, ""), ("", key)):
                repeated = [(name, first), (name.lower(), second)]
                assert (await client.get("/metrics", headers=repeated)).status_code == 403
            with_alias = [(name, ""), (name, ""), (alias, key)]
            assert (await client.get("/metrics", headers=with_alias)).status_code == 403
        aliases = {"X-KTC-Api-Key": key, "X-API-Key": key}
        assert (await client.get("/metrics", headers=aliases)).status_code == 200
        assert (await client.get("/metrics", headers={"X-KTC-Api-Key": key})).status_code == 200
        response = await client.get("/metrics", headers={"X-API-Key": key})
    assert response.status_code == 200
    assert "ktc_crawl_run_metrics_refresh_last_success_timestamp_seconds" in response.text
    factory.assert_not_called()
    assert_rules_metrics_exposed(RULES, response.text)
    assert 'path="/"' in response.text
    for path in ("/health", "/metrics", "/readyz"):
        assert f'path="{path}"' not in response.text
