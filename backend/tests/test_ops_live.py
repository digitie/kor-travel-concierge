"""운영 콘솔 `{ops}`(T-221 PR 2): capabilities·ticket 키·실시간 채널·crawl_run 원장 trigger."""

from __future__ import annotations

import importlib.util
import os
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from kortravelcommon.ops.ticket import issue_ticket
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from starlette.websockets import WebSocketDisconnect

from ktc.api import ops as ops_api
from ktc.core import ops_console
from ktc.core.config import Settings, get_settings

BACKEND = Path(__file__).resolve().parents[1]
MIGRATION = BACKEND / "alembic" / "versions" / "20261212_0034_crawl_run_ops_event.py"
ORIGIN = "https://concierge-admin.example.test"
SECRET = "proxy-secret-for-tests-0123456789"
TICKET_SECRET = "ops-live-ticket-secret-for-tests-0123456789"


def _settings(**overrides) -> Settings:
    base = {
        "KTC_ADMIN_PROXY_SECRET": SECRET,
        "KTC_OPS_LIVE_TICKET_SECRET": TICKET_SECRET,
        "KT_OPS_LIVE_TICKET_SECRET": "",  # 개발 환경의 정본 env가 시험의 옛 이름 값을 덮지 않게
        "KT_OPS_LIVE_ALLOWED_ORIGINS": ORIGIN,
        "KTC_OPS_DAGSTER_BRIDGE_ENABLED": False,
        "DATABASE_URL": os.getenv("KTC_TEST_PG_DSN") or "postgresql+asyncpg://x:x@127.0.0.1:1/x",
    }
    base.update(overrides)
    return Settings(**base)


def _app(settings: Settings) -> tuple[FastAPI, ops_api.OpsRuntime]:
    runtime = ops_api.OpsRuntime(settings)
    app = FastAPI()
    app.include_router(ops_api.build_router(runtime))
    app.dependency_overrides[get_settings] = lambda: settings
    return app, runtime


def _admin_headers():
    return {"X-KTC-Admin-Proxy-Secret": SECRET, "X-KTC-Actor": "admin"}


def test_migration_trigger_matches_bootstrap_sql():
    spec = importlib.util.spec_from_file_location("m0034", MIGRATION)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.FUNCTION == ops_console.CRAWL_RUN_TRIGGER_STATEMENTS[0]
    assert module.TRIGGER == ops_console.CRAWL_RUN_TRIGGER_STATEMENTS[3]
    assert module.down_revision == "20261212_0033"


def test_canonical_ticket_secret_name_wins_over_legacy():
    canonical = "canonical-ops-live-ticket-secret-0123456789"
    both = _settings(KT_OPS_LIVE_TICKET_SECRET=canonical)  # 옛 이름(TICKET_SECRET)도 있다
    assert ops_api.ticket_keys(both) == (canonical.encode(),)
    legacy_only = _settings(KT_OPS_LIVE_TICKET_SECRET="")
    assert ops_api.ticket_keys(legacy_only) == (TICKET_SECRET.encode(),)
    canonical_only = _settings(KT_OPS_LIVE_TICKET_SECRET=canonical, KTC_OPS_LIVE_TICKET_SECRET="")
    assert ops_api.ticket_keys(canonical_only) == (canonical.encode(),)
    # 정본 값에도 같은 거부 규칙(자리표시자·proxy 비밀과 같은 값·짧은 값)
    assert ops_api.ticket_keys(_settings(KT_OPS_LIVE_TICKET_SECRET="<placeholder-secret-value-0123456789>")) == ()
    assert ops_api.ticket_keys(_settings(KT_OPS_LIVE_TICKET_SECRET=SECRET)) == ()
    assert ops_api.ticket_keys(_settings(KT_OPS_LIVE_TICKET_SECRET="short")) == ()


def test_ticket_keys_are_separate_secret_with_rotation():
    assert ops_api.ticket_keys(_settings()) == (TICKET_SECRET.encode(),)
    rotated = _settings(KTC_OPS_LIVE_TICKET_SECRET=f"{TICKET_SECRET}-new, {TICKET_SECRET}")
    assert ops_api.ticket_keys(rotated) == ((TICKET_SECRET + "-new").encode(), TICKET_SECRET.encode())
    # 하나라도 32바이트 미만이면 열지 않는다. 관리자 proxy 비밀로 대신하지 않는다.
    assert ops_api.ticket_keys(_settings(KTC_OPS_LIVE_TICKET_SECRET="short")) == ()
    assert ops_api.ticket_keys(_settings(KTC_OPS_LIVE_TICKET_SECRET=f"{TICKET_SECRET},short")) == ()
    assert ops_api.ticket_keys(_settings(KTC_OPS_LIVE_TICKET_SECRET="")) == ()
    placeholder = "<strong-random-ops-live-ticket-secret-placeholder>"
    assert ops_api.ticket_keys(_settings(KTC_OPS_LIVE_TICKET_SECRET=placeholder)) == ()
    same = "x" * 40
    assert ops_api.ticket_keys(
        _settings(KTC_ADMIN_PROXY_SECRET=same, KTC_OPS_LIVE_TICKET_SECRET=same)
    ) == ()


@pytest.mark.parametrize(
    ("overrides", "expected"),
    [
        ({}, True),
        ({"KT_OPS_LIVE_ALLOWED_ORIGINS": ""}, False),
        ({"KTC_OPS_LIVE_TICKET_SECRET": ""}, False),
        ({"KTC_OPS_LIVE_TICKET_SECRET": "too-short"}, False),
        ({"KTC_OPS_TELEMETRY_ENABLED": False}, False),
    ],
)
def test_live_enabled(overrides, expected):
    assert ops_api.live_enabled(_settings(**overrides)) is expected


def test_allowed_origins_normalized():
    settings = _settings(
        APP_ENV="production",
        KT_OPS_LIVE_ALLOWED_ORIGINS=(
            f" {ORIGIN}/ , HTTPS://B.Example.Test:443, https://c.example.test:8443, null, *, "
            "http://plain.example.test, https://d.example.test/path, https://u:p@e.example.test"
        ),
    )
    assert ops_api.allowed_origins(settings) == frozenset(
        {ORIGIN, "https://b.example.test", "https://c.example.test:8443"}
    )
    local = _settings(APP_ENV="local", KT_OPS_LIVE_ALLOWED_ORIGINS="http://127.0.0.1:12605")
    assert ops_api.allowed_origins(local) == frozenset({"http://127.0.0.1:12605"})


def test_capabilities_requires_admin_proxy_and_lists_live():
    app, _ = _app(_settings())
    with TestClient(app, client=("127.0.0.1", 50000)) as client:
        assert client.get("/api/v1/admin/ops/capabilities").status_code == 403
        response = client.get("/api/v1/admin/ops/capabilities", headers=_admin_headers())
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["ops_contract"] == 1
    assert data["capabilities"] == ["live"]
    assert set(data["topics"]) == {"dagster.run", "dagster.step", "log.tail", "x.concierge.crawl_run"}
    assert data["actions"] == []


def test_live_routes_absent_when_disabled():
    app, _ = _app(_settings(KT_OPS_LIVE_ALLOWED_ORIGINS=""))
    with TestClient(app, client=("127.0.0.1", 50000)) as client:
        data = client.get("/api/v1/admin/ops/capabilities", headers=_admin_headers()).json()["data"]
        assert data["capabilities"] == [] and data["topics"] == []
        assert client.get("/api/v1/admin/ops/live/events", headers=_admin_headers()).status_code == 404


def test_ws_rejects_foreign_origin_before_accept():
    app, runtime = _app(_settings())
    ticket = issue_ticket(
        ops_api.ticket_keys(runtime.settings)[0], aud=ops_api.AUDIENCE, sub="admin",
        scopes=["ops:read"], origin="https://evil.example.test",
    )
    with TestClient(app, client=("127.0.0.1", 50000)) as client:
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect(
                "/api/v1/admin/ops/live",
                subprotocols=["kt-ops-live.v1", ticket],
                headers={"Origin": "https://evil.example.test"},
            ):
                pass


def _pg_dsn():
    dsn = os.getenv("KTC_TEST_PG_DSN")
    if not dsn:
        pytest.skip("KTC_TEST_PG_DSN이 없어 PostGIS DB 테스트를 건너뜁니다.")
    return dsn


@pytest.fixture
async def ops_db(engine):
    """Base 표(crawl_runs 포함)는 conftest `engine`이 만든다. 여기서 원장 스키마와 trigger를 붙인다."""
    async with engine.begin() as conn:
        await conn.exec_driver_sql(f"DROP SCHEMA IF EXISTS {ops_console.SCHEMA} CASCADE")
        await ops_console.ensure_schema(conn)
        await ops_console.ensure_crawl_run_trigger(conn)
    yield engine
    async with engine.begin() as conn:
        await conn.exec_driver_sql("DROP TRIGGER IF EXISTS crawl_runs_ops_event ON public.crawl_runs")
        await conn.exec_driver_sql(f"DROP SCHEMA IF EXISTS {ops_console.SCHEMA} CASCADE")


async def _insert_run(engine, state="pending"):
    async with engine.begin() as conn:
        return (
            await conn.execute(
                text(
                    "INSERT INTO crawl_runs (job_type, lane, source, state, progress, retry_count, created_at) "
                    "VALUES ('harvest', 'interactive', 'web', :s, 0, 0, now()) "
                    "RETURNING id"
                ),
                {"s": state},
            )
        ).scalar_one()


async def test_crawl_run_trigger_emits_only_on_state_change(ops_db):
    run_id = await _insert_run(ops_db)
    async with ops_db.begin() as conn:
        await conn.execute(text("UPDATE crawl_runs SET heartbeat_at = now() WHERE id = :i"), {"i": run_id})
        await conn.execute(text("UPDATE crawl_runs SET state = 'running' WHERE id = :i"), {"i": run_id})
    async with ops_db.connect() as conn:
        rows = (
            await conn.execute(
                text(
                    f"SELECT key, kind, data FROM {ops_console.SCHEMA}.ops_event "
                    "WHERE topic = 'x.concierge.crawl_run' ORDER BY seq"
                )
            )
        ).all()
    assert [(r.key, r.data["state"]) for r in rows] == [(str(run_id), "pending"), (str(run_id), "running")]
    assert set(rows[0].data) == {"crawl_run_id", "job_type", "lane", "state"}
    assert rows[0].kind == "crawl_run.state"
    async with ops_db.connect() as conn:
        refs = (
            await conn.execute(
                text(f"SELECT data_ref, dedupe_key FROM {ops_console.SCHEMA}.ops_event "
                     "WHERE topic = 'x.concierge.crawl_run'")
            )
        ).all()
    assert all(r.data_ref is None and r.dedupe_key is None for r in refs)


async def test_capabilities_meta_has_live_cursor(ops_db):
    app, _ = _app(_settings())
    with TestClient(app, client=("127.0.0.1", 50000)) as client:
        meta = client.get("/api/v1/admin/ops/capabilities", headers=_admin_headers()).json()["meta"]
    assert meta["live_cursor"].isdigit()
    assert meta["ledger_id"]


async def test_ws_ticket_subscribe_and_receive_crawl_run_event(ops_db):
    _pg_dsn()
    settings = _settings()
    app, runtime = _app(settings)
    ticket = issue_ticket(
        ops_api.ticket_keys(settings)[0], aud=ops_api.AUDIENCE, sub="admin",
        scopes=sorted(ops_api.ADMIN_SCOPES), origin=ORIGIN,
    )
    with TestClient(app, client=("127.0.0.1", 50000)) as client:
        with client.websocket_connect(
            "/api/v1/admin/ops/live",
            subprotocols=["kt-ops-live.v1", ticket],
            headers={"Origin": ORIGIN},
        ) as ws:
            hello = ws.receive_json()
            assert hello["type"] == "hello"
            # 화면은 capabilities `ledger_id`로 구독한다 — hello와 다르면 reset 고리가 된다.
            caps = client.get("/api/v1/admin/ops/capabilities", headers=_admin_headers()).json()["meta"]
            assert caps["ledger_id"] == hello["ledger_id"]
            assert "x.concierge.crawl_run" in hello["topics_allowed"]
            ws.send_json(
                {"type": "subscribe", "id": "s1",
                 "subs": [{"sub_id": "runs", "topic": "x.concierge.crawl_run",
                           "since": hello["replay"]["purged_through"]}]}
            )
            ack = ws.receive_json()
            assert ack["type"] == "subscribed", ack
            run_id = await _insert_run(ops_db)
            for _ in range(20):
                frame = ws.receive_json()
                if frame["type"] == "event":
                    break
            assert frame["topic"] == "x.concierge.crawl_run"
            assert frame["data"]["crawl_run_id"] == run_id
        # 같은 ticket은 한 번만 쓴다(nonce claim).
        with pytest.raises(WebSocketDisconnect) as closed:
            with client.websocket_connect(
                "/api/v1/admin/ops/live",
                subprotocols=["kt-ops-live.v1", ticket],
                headers={"Origin": ORIGIN},
            ) as ws:
                ws.receive_json()
        assert closed.value.code == 4401


async def test_engine_fixture_dsn_matches(ops_db):
    # 위 WS 시험은 runtime이 설정 DSN으로 따로 연결한다 — 같은 DB여야 한다.
    eng = create_async_engine(_pg_dsn())
    async with eng.connect() as conn:
        assert await conn.scalar(text("SELECT to_regnamespace('ops_console') IS NOT NULL"))
    await eng.dispose()


def test_geo_headers_forward_request_id():
    from kortravelcommon.ops.context import request_id_var

    from ktc.etl.admin_region_service import _geo_headers

    assert _geo_headers("k") == {"X-KTG-API-Key": "k"}
    token = request_id_var.set("018f6b2e-7c1a-4d3e-9a4b-2f1c0e5d8a77")
    try:
        assert _geo_headers("k")["X-Request-ID"] == "018f6b2e-7c1a-4d3e-9a4b-2f1c0e5d8a77"
    finally:
        request_id_var.reset(token)


def test_run_worker_db_sessions_carry_run_application_name():
    from kortravelcommon.ops.calllog import bind_call_context

    from ktc.dagster import runtime as rt

    assert "application_name" not in rt._server_settings()
    with bind_call_context(run_id="0123456789abcdef"):
        assert rt._server_settings()["application_name"] == "dagster-run:01234567"


def test_bridge_never_runs_in_local_env():
    assert ops_api.OpsRuntime(_settings(APP_ENV="local", KTC_OPS_DAGSTER_BRIDGE_ENABLED=True)).bridge_enabled is False
    assert ops_api.OpsRuntime(_settings(APP_ENV="production", KTC_OPS_DAGSTER_BRIDGE_ENABLED=True)).bridge_enabled is True
