"""공용 운영 콘솔 관측 기록(T-221): 호출 로그·요청 ID·로그 handler·스키마·보존."""

from __future__ import annotations

import importlib.util
import logging
import os
import re
import uuid
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
import requests
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from ktc.core import ops_console

BACKEND = Path(__file__).resolve().parents[1]
MIGRATION = BACKEND / "alembic" / "versions" / "20261212_0033_ops_console.py"


class Collector:
    def __init__(self):
        self.records = []

    def submit(self, record):
        self.records.append(record)


@pytest.fixture
def collector(monkeypatch):
    sink = Collector()
    monkeypatch.setattr(ops_console, "call_sink", sink)
    return sink


def _settings(**overrides):
    base = {
        "KTC_OPS_TELEMETRY_ENABLED": True,
        "KTC_ADMIN_PROXY_SECRET": "",
        "KOR_TRAVEL_GEO_V2_BASE_URL": "http://geo.internal:12501",
        "RUSTFS_ENDPOINT": "http://rustfs.internal:12101",
    }
    base.update(overrides)
    return SimpleNamespace(**base)


def test_migration_constants_match_app():
    spec = importlib.util.spec_from_file_location("m0033", MIGRATION)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.SCHEMA == ops_console.SCHEMA
    assert module.NAMESPACE_KEY == ops_console.NAMESPACE_KEY
    assert module.down_revision == "20261212_0032"


def test_no_direct_ledger_writes_outside_generator():
    """DB 역할이 하나라 §5.7 권한 강제가 DB 경계로 안 된다 — 원장 표 직접 쓰기 금지를 코드로 지킨다."""
    pattern = re.compile(
        r"(INSERT\s+INTO|UPDATE|DELETE\s+FROM)\s+\S*ops_event(_pending|_txmark|_watermark)?\b",
        re.IGNORECASE,
    )
    offenders = [
        str(path.relative_to(BACKEND))
        for path in (BACKEND / "ktc").rglob("*.py")
        if pattern.search(path.read_text(encoding="utf-8"))
    ]
    assert offenders == []


@pytest.mark.parametrize(
    ("url", "target"),
    [
        ("https://www.googleapis.com/youtube/v3/search?key=x", "youtube"),
        ("https://generativelanguage.googleapis.com/v1beta/models/m:generateContent", "gemini"),
        ("https://api.deepseek.com/chat/completions", "deepseek"),
        ("https://dapi.kakao.com/v2/local/search/keyword.json", "kakao"),
        ("https://openapi.naver.com/v1/search/local.json", "naver"),
        ("https://places.googleapis.com/v1/places:searchText", "google-places"),
        ("http://geo.internal:12501/v2/reverse", "kor-travel-geo"),
        ("http://rustfs.internal:12101/health/live", "rustfs"),
        ("https://other.example.org/x?token=1", "other.example.org"),
        ("not a url", "unknown"),
    ],
)
def test_target_for(monkeypatch, url, target):
    monkeypatch.setattr(ops_console, "get_settings", lambda: _settings())
    assert ops_console.target_for(url) == target


async def test_http_client_records_response_and_redacts_key(monkeypatch, collector):
    monkeypatch.setattr(ops_console, "get_settings", lambda: _settings())

    def handler(request):
        return httpx.Response(200, json={"items": []}, headers={"content-length": "12"})

    client = ops_console.http_client(timeout=5, transport=httpx.MockTransport(handler))
    async with client:
        response = await client.get(
            "https://www.googleapis.com/youtube/v3/search", params={"key": "SECRET-KEY-123", "q": "x"}
        )
    assert response.status_code == 200
    [record] = collector.records
    assert record["target"] == "youtube"
    assert record["status"] == 200
    assert record["bytes_in"] == 12
    assert record["method"] == "GET"
    assert "SECRET-KEY-123" not in record["url"]
    assert record["error_class"] is None


async def test_http_client_records_failure_without_response(monkeypatch, collector):
    monkeypatch.setattr(ops_console, "get_settings", lambda: _settings())

    def handler(request):
        raise httpx.ConnectTimeout("timed out", request=request)

    client = ops_console.http_client(transport=httpx.MockTransport(handler))
    async with client:
        with pytest.raises(httpx.ConnectTimeout):
            await client.get("http://geo.internal:12501/v2/reverse")
    [record] = collector.records
    assert record["target"] == "kor-travel-geo"
    assert record["status"] is None
    assert record["error_class"] == "httpx.ConnectTimeout"


def test_http_client_disabled_is_plain(monkeypatch, collector):
    monkeypatch.setattr(
        ops_console, "get_settings", lambda: _settings(KTC_OPS_TELEMETRY_ENABLED=False)
    )
    client = ops_console.http_client(timeout=5)
    assert not isinstance(client._transport, ops_console.CallLogTransport)


def test_http_client_moves_transport_kwargs(monkeypatch, collector):
    monkeypatch.setattr(ops_console, "get_settings", lambda: _settings())
    client = ops_console.http_client(
        timeout=5, limits=httpx.Limits(max_connections=1, max_keepalive_connections=1)
    )
    assert isinstance(client._transport, ops_console.CallLogTransport)
    assert isinstance(client._transport._inner, httpx.AsyncHTTPTransport)


def test_recorded_post_records_status_and_attempt(monkeypatch, collector):
    monkeypatch.setattr(ops_console, "get_settings", lambda: _settings())

    class Fake:
        status_code = 429
        headers = {"content-length": "5"}

    monkeypatch.setattr(requests, "post", lambda url, **kwargs: Fake())
    response = ops_console.recorded_post(
        "gemini", "https://generativelanguage.googleapis.com/v1beta/models/m:generateContent",
        attempt=3, headers={"X-goog-api-key": "SECRET"}, json={"prompt": "자막 본문"}, timeout=1,
    )
    assert response.status_code == 429
    [record] = collector.records
    assert (record["target"], record["status"], record["attempt"], record["bytes_in"]) == (
        "gemini", 429, 3, 5,
    )
    assert "SECRET" not in repr(record) and "자막" not in repr(record)


def test_recorded_post_records_error_and_reraises(monkeypatch, collector):
    monkeypatch.setattr(ops_console, "get_settings", lambda: _settings())

    def boom(url, **kwargs):
        raise requests.exceptions.ConnectionError("down")

    monkeypatch.setattr(requests, "post", boom)
    with pytest.raises(requests.exceptions.ConnectionError):
        ops_console.recorded_post("deepseek", "https://api.deepseek.com/chat/completions")
    [record] = collector.records
    assert record["error_class"] == "requests.exceptions.ConnectionError"
    assert record["status"] is None


def test_gemini_client_records_each_attempt(monkeypatch, collector):
    from ktc.etl import gemini_client

    monkeypatch.setattr(ops_console, "get_settings", lambda: _settings())
    statuses = iter([503, 200])

    class Resp:
        def __init__(self, status):
            self.status_code = status
            self.headers = {}
            self.text = ""

        def json(self):
            return {"candidates": []}

    monkeypatch.setattr(gemini_client.requests, "post", lambda url, **kw: Resp(next(statuses)))
    gemini_client.post_generate_content(
        api_key="k", model="m", body={}, base_delay_seconds=0.0, max_attempts=2,
        sleep=lambda _s: None,
    )
    assert [(r["target"], r["attempt"], r["status"]) for r in collector.records] == [
        ("gemini", 1, 503), ("gemini", 2, 200),
    ]


def test_trust_request_id_only_with_proxy_secret(monkeypatch):
    monkeypatch.setattr(
        ops_console, "get_settings", lambda: _settings(KTC_ADMIN_PROXY_SECRET="s3cret")
    )
    good = {"headers": [(b"x-ktc-admin-proxy-secret", b"s3cret")]}
    bad = {"headers": [(b"x-ktc-admin-proxy-secret", b"nope")]}
    assert ops_console.trust_request_id(good) is True
    assert ops_console.trust_request_id(bad) is False
    assert ops_console.trust_request_id({"headers": []}) is False
    monkeypatch.setattr(ops_console, "get_settings", lambda: _settings())
    assert ops_console.trust_request_id(good) is False


async def test_app_issues_request_id_and_ignores_untrusted_incoming():
    from main import app

    incoming = str(uuid.uuid4())
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/health", headers={"X-Request-ID": incoming})
    issued = response.headers["x-request-id"]
    assert issued and issued != incoming


def _pg_dsn():
    dsn = os.getenv("KTC_TEST_PG_DSN")
    if not dsn:
        pytest.skip("KTC_TEST_PG_DSN이 없어 PostGIS DB 테스트를 건너뜁니다.")
    return dsn


@pytest.fixture
async def ops_engine():
    eng = create_async_engine(_pg_dsn())
    async with eng.begin() as conn:
        await conn.exec_driver_sql(f"DROP SCHEMA IF EXISTS {ops_console.SCHEMA} CASCADE")
        assert await ops_console.ensure_schema(conn) is True
        assert await ops_console.ensure_schema(conn) is False
    yield eng
    async with eng.begin() as conn:
        await conn.exec_driver_sql(f"DROP SCHEMA IF EXISTS {ops_console.SCHEMA} CASCADE")
    await eng.dispose()


async def test_writers_log_tail_and_purge(ops_engine, monkeypatch):
    monkeypatch.setattr(
        ops_console,
        "get_settings",
        lambda: SimpleNamespace(
            KTC_OPS_TELEMETRY_ENABLED=True,
            KTC_OPS_LOG_LEVEL="WARNING",
            KTC_OPS_PURGE_INTERVAL_SECONDS=0,
            KOR_TRAVEL_GEO_V2_BASE_URL="",
            RUSTFS_ENDPOINT="",
        ),
    )
    async with ops_console.api_lifespan(ops_engine):
        with ops_console.bind_call_context(run_id="run-1", step_key="batch_run"):
            def handler(request):
                return httpx.Response(204)

            async with ops_console.http_client(transport=httpx.MockTransport(handler)) as client:
                await client.get("https://dapi.kakao.com/v2/local/search/keyword.json?query=a")
            logging.getLogger("ktc.test").warning("주의 key=ABCDEF0123456789 남김")
            logging.getLogger("ktc.test").info("INFO는 저장하지 않는다")
    async with ops_engine.connect() as conn:
        call = (
            await conn.execute(
                text(f"SELECT target, status, run_id, step_key FROM {ops_console.SCHEMA}.ops_call_log")
            )
        ).one()
        logs = (
            await conn.execute(text(f"SELECT level, message, run_id FROM {ops_console.SCHEMA}.ops_log"))
        ).all()
        tail = (
            await conn.execute(
                text(f"SELECT count(*) FROM {ops_console.SCHEMA}.ops_event WHERE topic = 'log.tail'")
            )
        ).scalar_one()
    assert tuple(call) == ("kakao", 204, "run-1", "batch_run")
    assert [(r.level, r.run_id) for r in logs] == [("WARNING", "run-1")]
    assert "INFO는" not in logs[0].message
    assert tail == 1

    async with ops_engine.begin() as conn:
        await conn.execute(
            text(f"UPDATE {ops_console.SCHEMA}.ops_call_log SET started_at = now() - interval '31 days'")
        )
    totals = await ops_console.purge_once(ops_engine)
    assert totals["ops_call_log"] == 1
    assert totals["ops_log"] == 0
