"""수집 시 DB 접근 금지와 작업 지표의 마지막 성공값 보존."""

import asyncio
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, Mock

import pytest
from kortravelcommon.secrets import SecretCipher
from kortravelcommon.testing.prometheus import assert_counter_preinitialized
from prometheus_client import CollectorRegistry, Gauge, generate_latest

from ktc import telemetry
from ktc.core import database
from ktc.models import SystemSetting
from ktc.services import settings_service


@pytest.fixture
def registry(monkeypatch):
    registry = CollectorRegistry()
    for name, metric in (
        ("SECRET_UNREADABLE", telemetry.SECRET_UNREADABLE),
        ("RUNS_BY_STATE", telemetry.RUNS_BY_STATE),
        ("RUN_ERRORS_BY_KIND", telemetry.RUN_ERRORS_BY_KIND),
        ("RUN_METRICS_LAST_SUCCESS", telemetry.RUN_METRICS_LAST_SUCCESS),
        ("RUN_METRICS_REFRESH_SUCCESS", telemetry.RUN_METRICS_REFRESH_SUCCESS),
    ):
        gauge = Gauge(metric._name, metric._documentation, metric._labelnames, registry=registry)
        monkeypatch.setattr(telemetry, name, gauge)
    return registry


async def test_failed_refresh_preserves_last_good_snapshot(registry, monkeypatch):
    state = Mock()
    state.all.return_value = [("crawl", "failed", 3)]
    errors = Mock()
    errors.all.return_value = [("crawl", "timeout")]
    session = AsyncMock()
    session.scalars.return_value = []
    session.execute.side_effect = [state, errors]
    closed = asyncio.Event()

    @asynccontextmanager
    async def factory():
        try:
            yield session
        finally:
            closed.set()

    monkeypatch.setattr(database, "async_session_factory", factory)
    async with telemetry.run_metrics_lifespan(enabled=True):
        await asyncio.wait_for(closed.wait(), 2)
    closed.clear()
    timestamp = "ktc_crawl_run_metrics_refresh_last_success_timestamp_seconds"
    last_success = registry.get_sample_value(timestamp)
    assert last_success > 0
    assert registry.get_sample_value("ktc_crawl_run_metrics_refresh_success") == 1

    # 첫 조회만 성공해도 기존 두 집계를 모두 보존한다.
    state.all.return_value = []
    session.execute.side_effect = [state, RuntimeError("unavailable")]
    async with telemetry.run_metrics_lifespan(enabled=True):
        await asyncio.wait_for(closed.wait(), 2)
    assert registry.get_sample_value("ktc_crawl_run_metrics_refresh_success") == 0
    assert registry.get_sample_value(timestamp) == last_success
    body = generate_latest(registry).decode()
    assert 'ktc_crawl_runs{job_type="crawl",state="failed"} 3.0' in body
    assert 'ktc_crawl_run_errors{job_type="crawl",kind="network"} 1.0' in body


async def test_disabled_metrics_never_open_a_session(monkeypatch):
    factory = Mock()
    monkeypatch.setattr(database, "async_session_factory", factory)
    async with telemetry.run_metrics_lifespan(enabled=False):
        await asyncio.sleep(0)
    factory.assert_not_called()

async def test_secret_snapshot_is_closed_redacted_and_recovers(registry, monkeypatch):
    state = Mock()
    state.all.return_value = []
    session = AsyncMock()
    session.execute.return_value = state
    cipher = SecretCipher([SecretCipher.generate_key()])
    value = cipher.encrypt("synthetic-provider-value")
    row = SystemSetting(key="gemini_api_key", value=value, hint="hint")
    session.scalars.return_value = [row]

    @asynccontextmanager
    async def factory():
        yield session

    monkeypatch.setattr(database, "async_session_factory", factory)
    metric = "ktc_secret_unreadable"

    async def refresh(key, expected):
        monkeypatch.setattr(settings_service, "credential_cipher", lambda: key)
        telemetry._publish_run_metrics(await telemetry._load_run_metrics())
        body = generate_latest(registry).decode()
        for code in telemetry.SECRET_CODES:
            assert registry.get_sample_value(metric, {"code": code}) == int(code == expected)
        assert all(text not in body for text in (value, row.key, row.hint, "synthetic-provider-value"))

    await refresh(None, "SECRET_KEY_MISSING")
    await refresh(SecretCipher([SecretCipher.generate_key()]), "SECRET_DECRYPT_FAILED")
    session.scalars.side_effect = RuntimeError("unavailable")
    with pytest.raises(RuntimeError):
        await telemetry._load_run_metrics()
    assert registry.get_sample_value(metric, {"code": "SECRET_DECRYPT_FAILED"}) == 1
    session.scalars.side_effect = None
    await refresh(cipher, None)
    session.scalars.return_value = []
    await refresh(None, None)


def test_initial_secret_series_are_zero():
    assert_counter_preinitialized(
        generate_latest(), "ktc_secret_unreadable",
        {"code": ["SECRET_KEY_MISSING", "SECRET_DECRYPT_FAILED"]},
    )
