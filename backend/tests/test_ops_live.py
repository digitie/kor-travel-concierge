"""운영 콘솔 `{ops}`(T-221 PR 2): capabilities·ticket 키·실시간 채널·crawl_run 원장 trigger."""

from __future__ import annotations

import asyncio
import base64
import importlib.util
import json
import os
from pathlib import Path
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest
import uvicorn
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
        "KTC_OPS_USER_ROLES": {"admin": ["viewer", "log_reader", "metrics_reader"]},
        "KT_OPS_LIVE_TICKET_SECRET": TICKET_SECRET,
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


def test_uvicorn_has_a_websocket_protocol():
    config = uvicorn.Config(FastAPI())
    config.load()
    assert config.ws_protocol_class is not None


def test_retired_ticket_secret_is_ignored(monkeypatch):
    monkeypatch.setenv("KTC_OPS_LIVE_TICKET_SECRET", TICKET_SECRET)
    assert ops_api.ticket_keys(_settings(KT_OPS_LIVE_TICKET_SECRET="")) == ()


def test_ticket_keys_are_separate_secret_with_rotation():
    assert ops_api.ticket_keys(_settings()) == (TICKET_SECRET.encode(),)
    rotated = _settings(KT_OPS_LIVE_TICKET_SECRET=f"{TICKET_SECRET}-new, {TICKET_SECRET}")
    assert ops_api.ticket_keys(rotated) == ((TICKET_SECRET + "-new").encode(), TICKET_SECRET.encode())
    # 하나라도 32바이트 미만이면 열지 않는다. 관리자 proxy 비밀로 대신하지 않는다.
    assert ops_api.ticket_keys(_settings(KT_OPS_LIVE_TICKET_SECRET="short")) == ()
    assert ops_api.ticket_keys(_settings(KT_OPS_LIVE_TICKET_SECRET=f"{TICKET_SECRET},short")) == ()
    assert ops_api.ticket_keys(_settings(KT_OPS_LIVE_TICKET_SECRET="")) == ()
    placeholder = "<strong-random-ops-live-ticket-secret-placeholder>"
    assert ops_api.ticket_keys(_settings(KT_OPS_LIVE_TICKET_SECRET=placeholder)) == ()
    same = "x" * 40
    assert ops_api.ticket_keys(
        _settings(KTC_ADMIN_PROXY_SECRET=same, KT_OPS_LIVE_TICKET_SECRET=same)
    ) == ()


@pytest.mark.parametrize(
    ("overrides", "expected"),
    [
        ({}, True),
        ({"KT_OPS_LIVE_ALLOWED_ORIGINS": ""}, False),
        ({"KT_OPS_LIVE_TICKET_SECRET": ""}, False),
        ({"KT_OPS_LIVE_TICKET_SECRET": "too-short"}, False),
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


@pytest.mark.parametrize("env", ["local", "test", "e2e", "production"])
def test_allowed_origins_preserve_local_http_and_exact_ipv6(env):
    settings = _settings(
        APP_ENV=env,
        KT_OPS_LIVE_ALLOWED_ORIGINS=(
            "http://dev.example.test:80/, https://[2001:0DB8::1]:443/, https://[::1] , "
            "https://valid.example.test:8443/, https://*.example.test, "
            "https://invalid.example.test?x, https://invalid.example.test#x"
        ),
    )
    expected = {"https://[2001:0db8::1]", "https://[::1]", "https://valid.example.test:8443"}
    if env != "production":
        expected.add("http://dev.example.test")
    assert ops_api.allowed_origins(settings) == expected


def test_malformed_origins_do_not_enable_live():
    settings = _settings(
        APP_ENV="production",
        KT_OPS_LIVE_ALLOWED_ORIGINS=(
            "https://invalid.example.test:0, https://@invalid.example.test, "
            "https://invalid.example.test?, https://invalid.example.test#, "
            "https://invalid.\nexample.test, https://127.1"
        ),
    )
    assert not ops_api.allowed_origins(settings)
    assert not ops_api.live_enabled(settings)


def test_capabilities_requires_admin_proxy_and_lists_live():
    app, _ = _app(_settings())
    with TestClient(app, client=("127.0.0.1", 50000)) as client:
        assert client.get("/api/v1/admin/ops/capabilities").status_code == 403
        response = client.get("/api/v1/admin/ops/capabilities", headers=_admin_headers())
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["ops_contract"] == 1
    assert data["capabilities"] == ["logs", "calls", "dagster", "collections", "failures", "resources", "live"]
    assert set(data["topics"]) == {
        "dagster.run", "dagster.step", "failure.signature", "log.tail", "x.concierge.crawl_run",
    }
    assert data["actions"] == []


def test_live_routes_absent_when_disabled():
    app, _ = _app(_settings(KT_OPS_LIVE_ALLOWED_ORIGINS=""))
    with TestClient(app, client=("127.0.0.1", 50000)) as client:
        data = client.get("/api/v1/admin/ops/capabilities", headers=_admin_headers()).json()["data"]
        assert data["capabilities"] == ["logs", "calls", "dagster", "collections", "failures", "resources"] and data["topics"] == []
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
        ops_api.ticket_keys(settings)[0], aud=ops_api.AUDIENCE, sub="bf4bf8488ffb2a65fb0cb586",
        scopes=["ops:read", "ops:logs", "ops:metrics"], origin=ORIGIN,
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


async def test_ops_read_pages_are_scoped_signed_and_redacted(ops_db):
    request_id = "018f6b2e-7c1a-4d3e-9a4b-2f1c0e5d8a77"
    prefix = "/api/v1/admin/ops"
    async with ops_db.begin() as conn:
        await conn.execute(text("""
            INSERT INTO ops_console.ops_log (log_id, at, level, logger, message, request_id, run_id)
            VALUES ('log-a', now(), 'WARNING', 'test', '첫 로그', :rid, NULL),
                   ('log-b', now(), 'ERROR', 'test', 'token=fake-fixture-token', :rid, NULL),
                   ('log-run', now(), 'INFO', 'test', '실행 로그', :rid, 'run-id')
        """), {"rid": request_id})
        await conn.execute(text("""
            INSERT INTO ops_console.ops_request_log
              (request_log_id, request_id, at, method, route, status, duration_ms)
            VALUES ('req-one', :rid, now() - INTERVAL '2 seconds', 'GET', '/test', 502, 12)
        """), {"rid": request_id})
        await conn.execute(text("""
            INSERT INTO ops_console.ops_call_log
              (call_id, direction, request_id, target, method, url, status, duration_ms, started_at, ended_at)
            VALUES ('call-one', 'outbound', :rid, 'test-peer', 'GET',
                    'https://example.invalid/?token=fake-fixture-token', 502, 10, now() - INTERVAL '1 second', now())
        """), {"rid": request_id})

    app, _ = _app(_settings())
    with TestClient(app, client=("127.0.0.1", 50000)) as client:
        endpoints = ("/logs", "/calls/outbound", "/calls/inbound", "/calls/call-one",
                     f"/timeline/{request_id}")
        for endpoint in endpoints:
            assert client.get(prefix + endpoint).status_code == 403
        for endpoint in endpoints:
            response = client.get(prefix + endpoint, headers=_admin_headers())
            assert response.status_code == 200, endpoint
            assert "fake-fixture-token" not in response.text

        first = client.get(prefix + "/logs", params={"page_size": 1}, headers=_admin_headers()).json()
        assert first["data"]["items"][0]["log_id"] == "log-b"
        cursor = first["meta"]["page"]["next_cursor"]
        later = client.get(prefix + "/logs", params={"cursor": cursor}, headers=_admin_headers()).json()
        assert [item["log_id"] for item in later["data"]["items"]] == ["log-a"]
        assert client.get(prefix + "/logs", params={"source": "run", "cursor": cursor},
                          headers=_admin_headers()).status_code == 422
        assert client.get(prefix + "/logs", params={"cursor": "tampered"}, headers=_admin_headers()).status_code == 422

        def logs(**params):
            return client.get(prefix + "/logs", params={"source": "all", "minutes": 60, **params},
                              headers=_admin_headers())

        combined = logs(page_size=2).json()
        # 첫 요청보다 앞에 정렬될 같은 시각의 지연 기록을 추가한다.
        async with ops_db.begin() as conn:
            await conn.execute(text("""
                INSERT INTO ops_console.ops_log (log_id, at, level, logger, message)
                SELECT 'zzz-late', at, 'INFO', 'test', '지연 기록'
                FROM ops_console.ops_log WHERE log_id = 'log-b'
            """))
        assert logs().json()["data"]["items"][0]["log_id"] == "zzz-late"
        assert combined["data"]["items"] == logs(
            page_size=2, cursor=combined["data"]["first_cursor"],
        ).json()["data"]["items"]
        following = combined["meta"]["page"]["next_cursor"]
        assert combined["data"]["counts"]["all"] == 4
        assert logs(page_size=1, cursor=following).status_code == 422
        assert logs(minutes=15, page_size=2, cursor=following).status_code == 422
        records = combined["data"]["items"] + logs(page_size=2, cursor=following).json()["data"]["items"]
        assert {r["source"] for r in records} == {"system", "request", "run"}
        assert len(records) == 4
        assert logs(q="fake-fixture-token").json()["data"]["items"] == []
        assert logs(q="RUN-ID").json()["data"]["items"][0]["source"] == "run"
        assert len(logs(q=request_id, min_level="ERROR").json()["data"]["items"]) == 2
        assert logs(source="audit").json()["data"]["items"] == []

        aggregate = client.get(prefix + "/calls/outbound", headers=_admin_headers()).json()["data"]["targets"][0]
        assert (aggregate["calls"], aggregate["errors"], aggregate["p95_ms"]) == (1, 1, 10)
        timeline = client.get(prefix + f"/timeline/{request_id}", headers=_admin_headers()).json()
        assert timeline["data"]["http"]["status"] == 502
        assert [item["kind"] for item in timeline["data"]["items"]] == ["request", "call", "log", "log", "log"]
        assert [s["name"] for s in timeline["meta"]["sources"]] == ["concierge"]



async def test_operator_sees_only_own_actions_and_name(ops_db):
    """운영 동작은 자기 것만, 요청 기록의 이름도 자기 것만 보인다. 관리자는 모두 본다(ADR-56)."""
    request_id = "018f6b2e-7c1a-4d3e-9a4b-2f1c0e5d8a78"
    prefix = "/api/v1/admin/ops"
    async with ops_db.begin() as conn:
        for number, actor in enumerate(("kim", "lee")):
            await conn.execute(text("""
                INSERT INTO ops_console.ops_action
                  (action_id, actor, action, tier, target_kind, target_id, request_fingerprint, state, result, http_status,
                   request_id, attempt_token)
                VALUES (gen_random_uuid(), :actor, 'sensor.stop', 1, 'sensor', 'test-sensor', 'hash', 'done',
                        'accepted', 202, :rid, gen_random_uuid())
            """), {"actor": actor, "rid": request_id})
            await conn.execute(text("""
                INSERT INTO ops_console.ops_request_log
                  (request_log_id, request_id, at, method, route, status, duration_ms, actor)
                VALUES (:id, :rid, now(), 'POST', '/test', 403, 1, :actor)
            """), {"id": f"req-{number}", "rid": request_id, "actor": actor})

    app, _ = _app(_settings(KTC_OPS_USER_ROLES={"owner": ["viewer"]}))
    with TestClient(app, client=("127.0.0.1", 50000)) as client:
        def names(role: str, path: str) -> tuple[int, set[str | None]]:
            headers = {**_admin_headers(), "X-KTC-Actor": "kim", "X-KTC-Roles": role}
            response = client.get(prefix + path, headers=headers)
            assert response.status_code == 200, response.text
            items = response.json()["data"]["items"]
            return len(items), {item.get("actor") for item in items}

        # 기간을 주면 다른 조회기를 쓴다. 둘 다 본다.
        for period in ("", "&minutes=60"):
            assert names("operator", f"/logs?source=audit{period}") == (1, {"kim"})
            assert names("operator", f"/logs?source=all{period}") == (3, {"kim", None})
            assert names("admin", f"/logs?source=audit{period}") == (2, {"kim", "lee"})
            assert names("admin", f"/logs?source=all{period}") == (4, {"kim", "lee"})
        assert names("operator", "/calls/inbound") == (2, {"kim", None})
        assert names("admin", "/calls/inbound") == (2, {"kim", "lee"})
        assert names("operator", f"/timeline/{request_id}")[0] == 3
        assert names("admin", f"/timeline/{request_id}")[0] == 4


async def test_operator_opens_and_settles_only_own_actions(ops_db):
    """결과를 모르는 동작의 상세와 확정은 자기 것만, 관리자의 확정은 모든 계정의 것까지다. 실시간에는 동작이 없다."""
    ids = {actor: str(uuid4()) for actor in ("kim", "lee", "park")}
    prefix = "/api/v1/admin/ops"
    async with ops_db.begin() as conn:
        for actor, action_id in ids.items():
            await conn.execute(text("""
                INSERT INTO ops_console.ops_action
                  (action_id, actor, action, tier, target_kind, target_id, request_fingerprint, state, result, http_status,
                   attempt_token)
                VALUES (CAST(:id AS uuid), :actor, 'failure.ack', 0, 'failure_signature', 'test-failure', 'hash', 'done',
                        'unknown', 202, gen_random_uuid())
            """), {"id": action_id, "actor": actor})

    async def results() -> dict[str, str]:
        async with ops_db.connect() as conn:
            rows = await conn.execute(text("SELECT actor, result FROM ops_console.ops_action"))
            return {row.actor: row.result for row in rows}

    app, _ = _app(_settings(KTC_OPS_USER_ROLES={"owner": ["viewer"]}))
    with TestClient(app, client=("127.0.0.1", 50000)) as client:
        def headers(role: str) -> dict[str, str]:
            return {**_admin_headers(), "X-KTC-Actor": "kim", "X-KTC-Roles": role}

        def settle(role: str, owner: str | None):
            body = {"resolution": "applied", "reason": "대상 상태를 직접 확인했다."}
            if owner:
                body["actor"] = owner
            return client.post(f"{prefix}/actions/{ids[owner or 'kim']}/resolve", json=body, headers=headers(role))

        assert client.get(f"{prefix}/actions/{ids['kim']}", headers=headers("operator")).status_code == 200
        other = client.get(f"{prefix}/actions/{ids['lee']}", headers=headers("operator"))
        assert other.status_code == 404 and "lee" not in other.text

        denied = settle("operator", "lee")
        assert denied.status_code == 404 and "lee" not in denied.text
        assert await results() == {"kim": "unknown", "lee": "unknown", "park": "unknown"}
        assert settle("operator", None).status_code == 200
        assert settle("admin", "lee").status_code == 200
        assert await results() == {"kim": "accepted", "lee": "accepted", "park": "unknown"}

        subs = json.dumps([{"sub_id": "action", "topic": "action", "since": "0"}]).encode()
        for role in ("operator", "admin"):
            topics = client.get(f"{prefix}/capabilities", headers=headers(role)).json()["data"]["topics"]
            assert "failure.signature" in topics and "action" not in topics
            live = client.get(f"{prefix}/live/events", headers=headers(role), params={
                "subs": base64.urlsafe_b64encode(subs).decode().rstrip("="),
            })
            assert live.json()["code"] == "UNKNOWN_TOPIC"


async def test_ops_failure_list_and_details_are_admin_scoped(ops_db):
    from time import time

    from kortravelcommon.ops.alert_delivery import claim_alerts, finish_alert
    from kortravelcommon.ops.dagster_bridge import BridgeRun
    from kortravelcommon.ops.failure_store import (
        FailureObservation,
        record_run_finished,
    )
    from kortravelcommon.ops.signature import FailureComponents

    now = time()
    location, job = "kor_travel_concierge", "queue_sync"
    reason = FailureObservation(
        FailureComponents(location, job, "STEP_FAILURE", "check", "RuntimeError"),
        "token=fake-failure-value",
    )
    cfg = ops_console.LEDGER
    async with ops_db.begin() as conn:
        await record_run_finished(
            conn, cfg, BridgeRun("failed", location, job, "FAILURE", now - 1, now - 2, now - 1),
            failure=reason, alerts_enabled=True,
        )
        await record_run_finished(
            conn, cfg, BridgeRun("canceled", location, job, "CANCELED", now, now - 1, now),
        )
    async with ops_db.begin() as conn:
        [alert] = await claim_alerts(conn, cfg)
    async with ops_db.begin() as conn:
        assert await finish_alert(conn, cfg, alert, error_code=None)

    app, _ = _app(_settings())
    path = "/api/v1/admin/ops/failures"
    headers = _admin_headers()
    with TestClient(app, client=("127.0.0.1", 50000)) as client:
        assert client.get(path).status_code == 403
        response = client.get(path, headers=headers)
        assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
        assert "fake-failure-value" not in response.text
        [item] = response.json()["data"]["items"]
        assert item["job_keys"] == [f"{location}:{job}"]
        assert item["step_key"] == "check" and item["delivery"]["status"] == "sent"
        assert item["count_24h"] == item["count_total"] == 1
        assert item["allowed_actions"] == []
        assert client.get(path + "/" + item["signature"], headers=headers).json()["data"] == item
        assert client.get(path + "/v1:missing", headers=headers).status_code == 404
        first = client.get(path, params={"include_canceled": True, "page_size": 1}, headers=headers).json()
        assert first["data"]["items"][0]["signature"].startswith("CANCELED:manual:")
        cursor = first["meta"]["page"]["next_cursor"]
        second = client.get(path, params={"include_canceled": True, "cursor": cursor}, headers=headers)
        assert second.json()["data"]["items"] == [item]
        assert client.get(path, params={"cursor": cursor}, headers=headers).status_code == 422


def test_ops_dagster_filters_location_and_validates_cursor(monkeypatch):
    import httpx

    from ktc.api import ops_dagster

    own = "6cdef1b5-8104-486c-9556-b6621c404ffd"
    foreign = "8b439b45-cc48-4031-8fbd-ee94bbb79695"
    settings = _settings()
    location = settings.KTC_DAGSTER_LOCATION

    def node(run_id, site):
        return {
            "__typename": "Run", "runId": run_id, "jobName": "harvest", "status": "SUCCESS",
            "startTime": 1000, "endTime": 1010, "tags": [],
            "repositoryOrigin": {"repositoryLocationName": site, "repositoryName": "__repository__"},
        }

    async def fake_request(_client, method, url, *, json, **kwargs):
        assert method == "POST" and url.endswith("/graphql")
        variables = json["variables"]
        if json["operationName"] == "KtOpsConciergeRuns":
            assert variables["filter"]["tags"] == [
                {"key": ".dagster/repository", "value": f"__repository__@{location}"},
            ]
            assert variables["limit"] == 2
            payload = {"runsOrError": {"__typename": "Runs", "results": [
                node(own, location), node(foreign, "elsewhere"),
            ]}}
        elif json["operationName"] == "KtOpsConciergeRun":
            which = variables["runId"]
            payload = {"runOrError": node(which, location if which == own else "elsewhere")}
        else:
            assert json["operationName"] == "KtOpsConciergeRunEvents"
            assert variables["runId"] == own
            payload = {"logsForRun": {"__typename": "EventConnection", "hasMore": False, "events": [
                {"runId": own, "level": "ERROR", "message": "token=fake-fixture-token", "timestamp": "1010000"},
            ]}}
        return httpx.Response(200, request=httpx.Request(method, url), json={"data": payload})

    monkeypatch.setattr(ops_dagster, "bounded_request", fake_request)
    app, _ = _app(settings)
    prefix = "/api/v1/admin/ops/dagster"
    with TestClient(app, client=("127.0.0.1", 50000)) as client:
        result = client.get(prefix + "/runs", params={"page_size": 1}, headers=_admin_headers())
        assert result.status_code == 200
        assert [item["run_id"] for item in result.json()["data"]["items"]] == [own]
        cursor = result.json()["meta"]["page"]["next_cursor"]
        assert client.get(prefix + "/runs", params={"cursor": cursor, "status": "FAILURE"},
                          headers=_admin_headers()).status_code == 422
        assert client.get(prefix + f"/runs/{foreign}/events", headers=_admin_headers()).status_code == 404
        run = client.get(prefix + f"/runs/{own}", headers=_admin_headers())
        assert run.json()["data"]["run"]["elapsed_ms"] == 10000
        events = client.get(prefix + f"/runs/{own}/events", headers=_admin_headers())
        assert events.status_code == 200
        assert events.json()["data"]["items"][0]["level"] == "ERROR"
        assert "fake-fixture-token" not in events.text


async def test_timeline_reports_missing_geo_even_when_call_outside_page(ops_db):
    request_id = "018f6b2e-7c1a-4d3e-9a4b-2f1c0e5d8a77"
    async with ops_db.begin() as conn:
        await conn.execute(text("""
            INSERT INTO ops_console.ops_log (log_id, at, level, logger, message, request_id)
            SELECT i::text, now() - interval '1 second', 'INFO', 'test', '로컬', :rid
              FROM generate_series(1, 200) i
        """), {"rid": request_id})
        await conn.execute(text("""
            INSERT INTO ops_console.ops_call_log
              (call_id, direction, request_id, target, method, url, status, duration_ms, started_at, ended_at)
            VALUES ('geo-one', 'outbound', :rid, 'kor-travel-geo', 'GET',
                    'https://example.invalid/v2/reverse', 200, 10, now(), now())
        """), {"rid": request_id})

    app, _ = _app(_settings())
    path = f"/api/v1/admin/ops/timeline/{request_id}"
    with TestClient(app, client=("127.0.0.1", 50000)) as client:
        assert client.get(path).status_code == 403
        result = client.get(path, headers=_admin_headers()).json()
        assert len(result["data"]["items"]) == 200
        assert [(s["name"], s["status"]) for s in result["meta"]["sources"]] == [
            ("concierge", "stale"), ("geo", "unavailable"),
        ]
        assert result["meta"]["sources"][1]["reason"] == "NOT_CONFIGURED"
        local = client.get(path, params={"local_only": "true"}, headers=_admin_headers()).json()
        assert local["meta"]["sources"][0]["reason"] == "TIMELINE_TRUNCATED"
        assert local["data"] == result["data"]
        assert [s["name"] for s in local["meta"]["sources"]] == ["concierge"]


def test_resource_sources_are_independent_and_admin_only(monkeypatch):
    import httpx
    from kortravelcommon.ops import resource_snapshot

    requests = []

    def reply(request):
        requests.append(request.url.host)
        if request.url.host == "metrics.invalid":
            return httpx.Response(503, text="private-upstream-response")
        assert request.url.host == "dagster.invalid"
        assert b"KtOpsResources" in request.content
        return httpx.Response(200, json={"data": {
            "instance": {
                "concurrencyLimits": [{"concurrencyKey": "worker", "limit": 3,
                                       "activeSlotCount": 1, "pendingStepCount": 2}],
                "runQueueConfig": {"maxConcurrentRuns": -1},
            },
            "queued": {"count": 0}, "active": {"count": 2},
        }})

    async def unavailable(_engine):
        raise RuntimeError("private-database-details")

    monkeypatch.setattr(resource_snapshot, "read_database", unavailable)
    settings = _settings(KT_OPS_PROMETHEUS_URL="http://metrics.invalid",
                         KTC_DAGSTER_URL="http://dagster.invalid")
    runtime = ops_api.OpsRuntime(settings)
    async def handle(_transport, request):
        return reply(request)

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", handle)
    app = FastAPI()
    app.include_router(ops_api.build_router(runtime))
    app.dependency_overrides[get_settings] = lambda: settings
    path = "/api/v1/admin/ops/resources"
    with TestClient(app, client=("127.0.0.1", 50000)) as client:
        assert client.get(path).status_code == 403
        assert not requests
        response = client.get(path, headers=_admin_headers(), params={"url": "http://ignored.invalid"})
    assert sorted(requests) == ["dagster.invalid", "metrics.invalid"]
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    assert "private-" not in response.text and ".invalid" not in response.text
    body = response.json()
    assert {s["name"]: s["status"] for s in body["meta"]["sources"]} == {
        "dagster": "ok", "prometheus": "unavailable", "postgres": "unavailable",
    }
    assert body["data"]["db"] is None and body["data"]["hosts"] is None
    queue = body["data"]["run_queue"]
    assert queue["queued"] == 0 and queue["in_progress"] == 2 and queue["max_concurrent"] is None
    assert queue["counts_scope"] == queue["limit_scope"] == "instance"
    pool, = body["data"]["concurrency"]
    assert (pool["scope"], pool["kind"], pool["key"]) == ("instance", "pool", "worker")
    assert (pool["slots"], pool["active"], pool["pending_steps"]) == (3, 1, 2)


async def test_resource_database_excludes_sql_and_untrusted_application_names(engine):
    from kortravelcommon.ops.resource_snapshot import read_database

    async with engine.begin() as conn:
        await conn.exec_driver_sql("CREATE SCHEMA ops_monitor")
        await conn.exec_driver_sql("""
            CREATE FUNCTION ops_monitor.db_activity() RETURNS TABLE (
                pid integer, xact_start timestamptz, state text, application_name text,
                query_id bigint, query_excerpt text, wait_event_type text
            ) LANGUAGE sql AS $$
                VALUES (1, now() - interval '70 seconds', 'active', 'untrusted-input', 11::bigint, 'sensitive', 'Lock'),
                       (2, now(), 'active', 'short', 12::bigint, 'sensitive', 'Lock'),
                       (3, now() - interval '80 seconds', 'active', 'dagster-run:deadbeef', 13::bigint, 'sensitive', 'IO')
            $$
        """)
    try:
        result = await read_database(engine)
        assert result.lock_waits == 2 and result.size_bytes > 0
        assert [t.pid for t in result.long_transactions] == [3, 1]
        assert [t.application_name for t in result.long_transactions] == ["dagster-run:deadbeef", None]
        assert "sensitive" not in result.model_dump_json()
    finally:
        async with engine.begin() as conn:
            await conn.exec_driver_sql("DROP SCHEMA ops_monitor CASCADE")


def test_capabilities_recheck_role_revocation_without_hiding_aggregates():
    settings = _settings()
    app, _ = _app(settings)
    path = "/api/v1/admin/ops/capabilities"
    with TestClient(app, client=("127.0.0.1", 50000), headers=_admin_headers()) as client:
        roles = settings.KTC_OPS_USER_ROLES
        roles["admin"] = ["viewer", "metrics_reader", "failure_operator"]
        data = client.get(path).json()["data"]
        assert "resources" in data["capabilities"] and "logs" not in data["capabilities"]
        assert data["actions"] and all(a.startswith("failure.") for a in data["actions"])
        roles["admin"] = ["viewer"]
        data = client.get(path).json()["data"]
        assert data["capabilities"] == ["calls", "dagster", "collections", "failures", "live"]
        assert not {"log.tail", "action"}.intersection(data["topics"])
        assert "x.concierge.crawl_run" in data["topics"] and data["actions"] == []
        roles["admin"] = []
        assert client.get(path).status_code == 403
        roles.clear()
        assert client.get(path).status_code == 403


async def test_bridge_binds_repository_before_background_poll(monkeypatch):
    settings = _settings(APP_ENV="production", KTC_OPS_DAGSTER_BRIDGE_ENABLED=True)
    runtime = ops_api.OpsRuntime(settings)
    factory = Mock(return_value=Mock(run=AsyncMock()))
    monkeypatch.setattr(ops_api, "DagsterBridge", factory)
    monkeypatch.setattr(ops_api, "TelegramAlerter", Mock(return_value=Mock(enabled=False)))
    try:
        await runtime.start()
        options = factory.call_args.kwargs
        assert options["repositories"] == {settings.KTC_DAGSTER_LOCATION: "__repository__"}
        assert options["code_locations"] == [settings.KTC_DAGSTER_LOCATION]
        assert options["failure_app_prefixes"] == ("ktc",)
    finally:
        await runtime.stop()


@pytest.mark.parametrize("env,expected", [("production", 1), ("local", 0)])
async def test_api_start_reads_collections_ahead_without_waiting(monkeypatch, env, expected):
    """끝나지 않는 미리 읽기가 앱의 시작과 종료를 막지 않는다. 로컬에서는 공용 Dagster를 읽지 않는다."""
    started = []

    async def warm(self):
        started.append(self)
        await asyncio.Event().wait()

    monkeypatch.setattr("kortravelcommon.ops.collection_console.CollectionConsole.warm", warm)
    monkeypatch.setattr(ops_api, "DagsterBridge", Mock(return_value=Mock(run=AsyncMock())))
    monkeypatch.setattr(ops_api, "TelegramAlerter", Mock(return_value=Mock(enabled=False)))
    _, runtime = _app(_settings(APP_ENV=env, KTC_OPS_DAGSTER_BRIDGE_ENABLED=True))
    async with asyncio.timeout(3):
        async with ops_api.ops_lifespan(runtime):
            await asyncio.sleep(0)
            assert started == [runtime.collections] * expected
    assert runtime._warm_task is None or runtime._warm_task.cancelled()


async def test_bridge_defers_unverified_log_and_failure_pages_before_commit(ops_db, monkeypatch):
    from time import time

    import httpx

    settings = _settings(APP_ENV="production", KTC_OPS_DAGSTER_BRIDGE_ENABLED=True)
    runtime = ops_api.OpsRuntime(settings)
    now = time()
    invalid = {"log-missing", "log-foreign", "tail-missing", "tail-foreign"}
    runs = {
        key: {
            "__typename": "Run", "runId": key, "jobName": "sync", "status": "FAILURE",
            "repositoryOrigin": {"repositoryLocationName": settings.KTC_DAGSTER_LOCATION,
                                 "repositoryName": "__repository__"},
            "startTime": now - 150, "endTime": now, "updateTime": now if key == "valid" else now - 120,
        }
        for key in [*sorted(invalid), "valid"]
    }
    retry = False
    after = []

    async def request(_client, method, url, *, json, **kwargs):
        op, variables = json["operationName"], json["variables"]
        if op == "KtOpsRunsUpdatedSince":
            rows = [row for row in runs.values() if row["updateTime"] > variables["filter"]["updatedAfter"]]
            data = {"runsOrError": {"__typename": "Runs", "results": rows}}
        else:
            key = variables["runId"]
            assert op in {"KtOpsRunEvents", "KtOpsTerminalRun"}
            assert "MessageEvent { runId" in json["query"]
            tail = op == "KtOpsTerminalRun"
            event = {"__typename": "ExecutionStepFailureEvent", "runId": key, "stepKey": "load",
                     "eventType": "STEP_FAILURE", "timestamp": "1010000", "message": "failed"}
            events = [event]
            if not retry and key.startswith("tail-" if tail else "log-"):
                events.append({} if key.endswith("-missing") else {"runId": "other"})
            page = {"__typename": "EventConnection", "events": events, "hasMore": False, "cursor": "end"}
            if tail:
                data = {"pipelineRunOrError": {**runs[key], "eventConnection": page}}
            else:
                after.append((key, variables["afterCursor"]))
                data = {"logsForRun": page}
        return httpx.Response(200, request=httpx.Request(method, url), json={"data": data})

    async def assert_recorded(expected):
        async with ops_db.connect() as conn:
            for table in ("ops_bridge_run", "ops_run_summary", "ops_failure_occurrence"):
                ids = await conn.scalars(text(f"SELECT run_id FROM ops_console.{table}"))
                assert sorted(ids) == sorted(expected)
            emitted = await conn.scalars(text(
                "SELECT data->>'run_id' FROM ops_console.ops_event WHERE topic IN ('dagster.run', 'dagster.step')"
            ))
            assert sorted(emitted) == sorted(list(expected) * 2)

    # 실제 런타임 배선을 쓰되 백그라운드 루프·외부 전송 없이 두 주기만 직접 구동한다.
    monkeypatch.setattr("kortravelcommon.http.bounded_request", request)
    monkeypatch.setattr(ops_api.DagsterBridge, "run", AsyncMock())
    monkeypatch.setattr(ops_api, "TelegramAlerter", Mock(return_value=Mock(enabled=False)))
    try:
        await runtime.start()
        bridge = runtime._bridge
        first = await bridge.poll_once()
        assert first.run_ids == ["valid"] and first.finished == 1
        await assert_recorded({"valid"})
        retry = True
        second = await bridge.poll_once()
        assert set(second.run_ids) == invalid and second.finished == len(invalid)
        await assert_recorded(set(runs))
        for key in invalid:
            assert after.count((key, None)) == 2
    finally:
        if runtime._bridge is not None:
            await runtime._bridge.step_down()
        await runtime.stop()
