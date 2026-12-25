"""공용 운영 콘솔 관측 기록(T-221): 호출 로그·요청 ID·로그 handler·스키마·보존."""

from __future__ import annotations

import asyncio
import importlib.util
import logging
import os
import re
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import httpx
import pytest
import requests
from httpx import ASGITransport, AsyncClient
from kortravelcommon.ops.calllog import AsyncCallLogTransport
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
    # sink를 연 프로세스에서만 기록한다(`_engine`이 열려 있어야 한다).
    monkeypatch.setattr(ops_console, "_engine", object())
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


# 원장 표·sequence 직접 쓰기와 deferred trigger 우회(§5.7①·§13.1 #2). common 생성기·`emit_event`만 원장을 쓴다.
_LEDGER_TABLE = r"\S*ops_event(?:_pending|_txmark|_watermark|_seq)?\b"
LEDGER_WRITE = re.compile(
    rf"(?:INSERT\s+INTO|UPDATE|DELETE\s+FROM|TRUNCATE(?:\s+TABLE)?|COPY)\s+{_LEDGER_TABLE}"
    r"|nextval\s*\(\s*'\S*ops_event_seq"
    r"|SET\s+CONSTRAINTS\s+ALL",
    re.IGNORECASE,
)


def test_no_direct_ledger_writes_outside_generator():
    """DB 역할이 하나라 §5.7 권한 강제가 DB 경계로 안 된다 — 원장 표 직접 쓰기 금지를 코드로 지킨다."""
    root = BACKEND.parent
    sources = [
        path
        for folder in ("backend/ktc", "backend/alembic", "scheduler", "mcp", "etl", "scripts", "dagster")
        if (root / folder).exists()
        for path in (root / folder).rglob("*")
        if path.suffix in {".py", ".sql", ".sh"}
    ]
    assert sources
    offenders = [
        str(path.relative_to(root))
        for path in sources
        if LEDGER_WRITE.search(path.read_text(encoding="utf-8", errors="replace"))
    ]
    assert offenders == []


@pytest.mark.parametrize(
    "bad",
    [
        "INSERT INTO ops_console.ops_event (seq) VALUES (1)",
        "truncate ops_console.ops_event_pending",
        "SELECT nextval('ops_console.ops_event_seq')",
        "SET CONSTRAINTS ALL IMMEDIATE",
        "UPDATE ops_console.ops_event_watermark SET purged_through = 0",
    ],
)
def test_ledger_grep_catches_violations(bad):
    assert LEDGER_WRITE.search(bad)
    assert not LEDGER_WRITE.search("SELECT ops_console.emit_event(:topic)")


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
    assert not isinstance(client._transport, AsyncCallLogTransport)


def test_http_client_moves_transport_kwargs(monkeypatch, collector):
    monkeypatch.setattr(ops_console, "get_settings", lambda: _settings())
    client = ops_console.http_client(
        timeout=5, limits=httpx.Limits(max_connections=1, max_keepalive_connections=1)
    )
    assert isinstance(client._transport, AsyncCallLogTransport)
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


def _scope(headers, client=("127.0.0.1", 50000)):
    return {"type": "http", "method": "GET", "path": "/", "headers": headers, "client": client}


def test_trust_request_id_only_from_admin_bff(monkeypatch):
    from ktc.core.config import Settings

    monkeypatch.setattr(ops_console, "get_settings", lambda: Settings(KTC_ADMIN_PROXY_SECRET="s3cret"))
    good = [(b"x-ktc-admin-proxy-secret", b"s3cret"), (b"x-ktc-actor", b"admin")]
    assert ops_console.trust_request_id(_scope(good)) is True
    assert ops_console.trust_request_id(_scope([(b"x-ktc-admin-proxy-secret", b"nope"),
                                                (b"x-ktc-actor", b"admin")])) is False
    assert ops_console.trust_request_id(_scope(good[:1])) is False  # actor 없음
    assert ops_console.trust_request_id(_scope(good, client=("203.0.113.9", 1))) is False  # 신뢰 CIDR 밖
    monkeypatch.setattr(ops_console, "get_settings", lambda: Settings(KTC_ADMIN_PROXY_SECRET=""))
    assert ops_console.trust_request_id(_scope(good)) is False


def test_log_handler_strips_sql_parameters():
    record = logging.LogRecord("ktc.x", logging.ERROR, __file__, 1, "저장 실패", None, None)
    try:
        raise RuntimeError(
            "(asyncpg.exceptions.LockNotAvailableError) lock timeout\n"
            "[SQL: UPDATE system_settings SET value=$1 WHERE key=$2]\n"
            "[parameters: ('AIzaSyD-PLAINTEXT-KEY', 'youtube_api_key')]\n"
            "(Background on this error at: https://sqlalche.me/e/20/e3q8)"
        )
    except RuntimeError:
        import sys as _sys

        record.exc_info = _sys.exc_info()
    built = ops_console.log_handler.build_record(record)
    assert "PLAINTEXT" not in built["message"]
    assert "[parameters: [REDACTED]]" in built["message"]
    # 닫는 괄호가 없는(2 KiB에서 잘린) 덩어리도 지운다
    cut = logging.LogRecord(
        "ktc.x", logging.ERROR, __file__, 1, "x [parameters: ('AIzaSy-CUT-KEY', 'a]b'", None, None
    )
    assert "CUT-KEY" not in ops_console.log_handler.build_record(cut)["message"]


def test_http_client_wraps_proxy_mounts(monkeypatch, collector):
    monkeypatch.setattr(ops_console, "get_settings", lambda: _settings())
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.internal:3128")
    client = ops_console.http_client(timeout=5)
    assert client._mounts, "환경 proxy mount가 그대로 있어야 한다"
    assert all(
        t is None or isinstance(t, AsyncCallLogTransport) for t in client._mounts.values()
    )


def test_submit_call_skips_when_no_sink_opened(monkeypatch):
    sink = Collector()
    monkeypatch.setattr(ops_console, "call_sink", sink)
    monkeypatch.setattr(ops_console, "_engine", None)
    monkeypatch.setattr(ops_console, "get_settings", lambda: _settings())
    ops_console.submit_call({"call_id": "c_1"})
    assert sink.records == []


async def test_stop_writers_is_bounded_when_db_hangs(monkeypatch):

    async def hang(records):
        await asyncio.sleep(3600)

    monkeypatch.setattr(ops_console, "STOP_BUDGET_SECONDS", 0.3)
    monkeypatch.setattr(ops_console, "get_settings", lambda: SimpleNamespace(KTC_OPS_LOG_LEVEL="WARNING"))
    sink = ops_console.MeteredQueueSink("call", hang)
    requests_sink = ops_console.MeteredQueueSink("request", hang)
    monkeypatch.setattr(ops_console, "call_sink", sink)
    monkeypatch.setattr(ops_console, "request_sink", requests_sink)
    ops_console._start_writers(object())
    sink.submit({"call_id": "c_1"})
    requests_sink.submit({"request_log_id": "r_1"})
    loop = asyncio.get_running_loop()
    started = loop.time()
    await ops_console._stop_writers()
    assert loop.time() - started < 3
    assert ops_console._engine is None and ops_console.log_handler.sink is None


async def test_app_issues_request_id_and_ignores_untrusted_incoming():
    from main import app

    incoming = str(uuid.uuid4())
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/health", headers={"X-Request-ID": incoming})
    issued = response.headers["x-request-id"]
    assert issued and issued != incoming


async def test_cross_origin_response_exposes_request_id_and_retry_after():
    from ktc.core.config import get_settings
    from main import app

    origin = get_settings().cors_allow_origins[0]
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/health", headers={"Origin": origin})
    assert response.headers["access-control-allow-origin"] == origin
    assert response.headers["access-control-expose-headers"] == "X-Request-ID, Retry-After"
    assert response.headers["x-request-id"]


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
    assert totals["ops_event"] == 0


async def test_purge_keeps_in_progress_actions(ops_engine):
    insert = text(
        f"INSERT INTO {ops_console.SCHEMA}.ops_action (actor, action_id, action, target_kind, target_id, "
        "tier, request_fingerprint, state, result, lease_until, attempt_token, created_at) VALUES "
        "('admin', :aid, 'failure.ack', 'signature', 'v1:x', 1, 'f', :state, :result, :lease, :tok, "
        "now() - interval '500 days')"
    )
    async with ops_engine.begin() as conn:
        await conn.execute(insert, {"aid": uuid.uuid4(), "state": "done", "result": "accepted",
                                    "lease": None, "tok": None})
        await conn.execute(insert, {"aid": uuid.uuid4(), "state": "in_progress", "result": None,
                                    "lease": datetime(2000, 1, 1, tzinfo=UTC), "tok": uuid.uuid4()})
    totals = await ops_console.purge_once(ops_engine)
    assert totals["ops_action"] == 1
    async with ops_engine.connect() as conn:
        left = (
            await conn.execute(text(f"SELECT state FROM {ops_console.SCHEMA}.ops_action"))
        ).scalars().all()
    assert left == ["in_progress"]


async def test_purge_preserves_partial_failure_and_done_only_batch(monkeypatch):
    engine = Mock()
    ledger = AsyncMock(side_effect=RuntimeError)
    older = AsyncMock(return_value=1)
    done = AsyncMock(return_value=7)
    monkeypatch.setattr(ops_console, "purge_ledger", ledger)
    monkeypatch.setattr(ops_console, "purge_older_than", older)
    monkeypatch.setattr(ops_console, "_purge_done_actions", done)
    totals = await ops_console.purge_once(engine, batch=7, budget_seconds=3)
    ledger.assert_awaited_once_with(engine, ops_console.SCHEMA, keep=timedelta(hours=24), batch=7, budget_seconds=3)
    done.assert_awaited_once_with(engine, timedelta(days=400), 7)
    assert totals == {**dict.fromkeys(ops_console.RETENTION, 1), "ops_action": 7}
    assert [call.args[1] for call in older.await_args_list] == [
        f"{ops_console.SCHEMA}.{table}" for table in ops_console.RETENTION if table != "ops_action"
    ]
    assert all(call.kwargs == {"batch": 7, "budget_seconds": 3} for call in older.await_args_list)
    ledger.side_effect = asyncio.CancelledError
    with pytest.raises(asyncio.CancelledError):
        await ops_console.purge_once(engine)
    assert done.await_count == 1


async def test_stop_before_first_purge(monkeypatch):
    purge = AsyncMock()
    monkeypatch.setattr(ops_console, "purge_once", purge)
    stop = asyncio.Event()
    asyncio.get_running_loop().call_soon(stop.set)
    await asyncio.wait_for(ops_console._purge_loop(Mock(), stop, 60), timeout=1)
    purge.assert_not_awaited()
