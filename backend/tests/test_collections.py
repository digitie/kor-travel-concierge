"""운영 콘솔 "수집 일정": 목록에 적은 수집, 대상의 요약, 부하 기록, 표를 만드는 migration."""

from __future__ import annotations

import importlib.util
import os
import re
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
import pytest_asyncio
from alembic.migration import MigrationContext
from alembic.operations import Operations
from fastapi import FastAPI
from kortravelcommon.collection_load import LoadSample, delete_old_loads, save_samples
from kortravelcommon.collection_spec import check_collections
from ktc.api import ops as ops_api
from ktc.core import ops_console
from ktc.core.config import Settings, get_settings
from ktc.models import COLLECTION_LOADS, SCHEDULE_SETTINGS, SchedulerControl, SourceTarget, TargetType
from ktc.services import collection_catalog, source_scan_service
from ktc.services.collection_catalog import CATALOG, RECURRING, read_recurring_targets
from sqlalchemy import insert, text
from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateIndex, CreateTable

MIGRATION = Path(__file__).resolve().parents[1] / "alembic" / "versions" / "20261224_0043_collection_load.py"
SECRET = "proxy-secret-for-tests-0123456789"
LOCATION = "ktc.dagster.definitions"
OPS = "/api/v1/admin/ops"
TABLES = (SCHEDULE_SETTINGS, *COLLECTION_LOADS)


def test_catalog_is_complete_and_names_match_the_code_location():
    from ktc.dagster.definitions import defs

    assert check_collections(CATALOG) == []
    assert CATALOG.sensor_names == {sensor.name for sensor in defs.sensors}
    assert CATALOG.jobs == {job.name for job in defs.jobs}
    # 일정이 생기면 `specs`와 `schedules`에도 적어야 화면에 보인다.
    assert not defs.schedules


async def _targets(session, *rows: tuple[int | None, datetime | None, bool], backend: str = "dagster") -> None:
    session.add(SchedulerControl(id=1, backend=backend, generation=1))
    session.add_all(
        SourceTarget(
            target_type=TargetType.KEYWORD, source_value=f"비공개 대상 {n}", scan_interval_minutes=minutes,
            next_crawl_at=at, is_active=active,
        )
        for n, (minutes, at, active) in enumerate(rows)
    )
    await session.commit()


async def test_targets_count_what_the_sensor_would_pick(session, engine):
    now = datetime.now(UTC)
    soon = now + timedelta(hours=2)
    await _targets(
        session,
        (60, now - timedelta(minutes=5), True),
        (1440, soon, True),
        # 간격이 비었거나 0이면 기본 간격, 확인한 적이 없으면 지금이 때다.
        (None, None, True),
        (0, now + timedelta(days=1), True),
        # 꺼 둔 대상은 세지 않는다.
        (5, now + timedelta(minutes=1), False),
    )
    found = await read_recurring_targets(engine)
    default = timedelta(minutes=get_settings().SOURCE_SCAN_DEFAULT_INTERVAL_MINUTES)
    assert (found.count, found.min_interval, found.max_interval) == (4, timedelta(hours=1), default)
    assert found.next_check_at == soon
    assert found.next_check_at.utcoffset() is not None
    picked = await source_scan_service.list_due_targets(session, now=datetime.now(UTC), limit=100)
    assert found.due == len(picked) == 2


@pytest.mark.parametrize(
    ("off", "backend"),
    [({"SCHEDULER_ENABLED": False}, "dagster"), ({"SOURCE_SCAN_ENABLED": False}, "dagster"), ({}, "legacy")],
)
async def test_paused_collection_promises_no_check(session, engine, monkeypatch, off, backend):
    now = datetime.now(UTC)
    await _targets(
        session, (60, now - timedelta(minutes=5), True), (1440, now + timedelta(hours=2), True), backend=backend,
    )
    settings = get_settings().model_copy(update=off)
    monkeypatch.setattr(collection_catalog, "get_settings", lambda: settings)
    found = await read_recurring_targets(engine)
    assert (found.due, found.next_check_at) == (0, None)
    # 대상 수와 간격은 그대로 보인다.
    assert (found.count, found.min_interval, found.max_interval) == (2, timedelta(hours=1), timedelta(days=1))


async def test_targets_without_any_active_source(engine):
    found = await read_recurring_targets(engine)
    assert (found.count, found.due) == (0, 0)
    assert (found.min_interval, found.max_interval, found.next_check_at) == (None, None, None)


# ── API ──


def _dagster(request: httpx.Request) -> httpx.Response:
    operation = httpx.Response(200, content=request.content).json()["operationName"]
    repository = {"name": "__repository__", "location": {"name": LOCATION}}
    nodes = {
        "OpsServerSchedules": {**repository, "schedules": [], "jobs": []},
        "OpsSensors": {**repository, "sensors": [
            {"name": "concierge_maintenance", "sensorState": {"status": "RUNNING"}},
        ]},
    }
    if operation in nodes:
        data = {"repositoriesOrError": {"__typename": "RepositoryConnection", "nodes": [nodes[operation]]}}
        return httpx.Response(200, json={"data": data})
    # 나머지는 읽지 못한 것으로 답한다. 그 칸만 비어야 한다.
    return httpx.Response(200, json={"data": None, "errors": [{"message": "시험에서 답하지 않는다"}]})


def _unreachable(request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectError("시험에서 연결하지 않는다", request=request)


@pytest_asyncio.fixture
async def api(engine, request, monkeypatch):
    # Dagster 호출 기록이 전역 큐에 남아 다른 시험에서 저장되지 않게 한다.
    monkeypatch.setattr(ops_console, "call_sink", ops_console.MeteredQueueSink("call", ops_console._write_calls))
    async with engine.begin() as conn:
        await ops_console.ensure_schema(conn)
    settings = Settings(
        KTC_ADMIN_PROXY_SECRET=SECRET, KTC_OPS_DAGSTER_BRIDGE_ENABLED=False, KTC_DAGSTER_LOCATION=LOCATION,
        KTC_OPS_USER_ROLES={"kim": ["viewer"], "outside": ["log_reader"]},
        DATABASE_URL=engine.url.render_as_string(hide_password=False),
    )
    runtime = ops_api.OpsRuntime(settings)
    await runtime.dagster_http.aclose()
    runtime.dagster_http = httpx.AsyncClient(transport=httpx.MockTransport(getattr(request, "param", _dagster)))
    app = FastAPI()
    app.include_router(ops_api.build_router(runtime))
    app.dependency_overrides[get_settings] = lambda: settings
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        yield client
    await runtime.stop()


def _as(actor: str, roles: str = "admin") -> dict[str, str]:
    return {"X-KTC-Actor": actor, "X-KTC-Admin-Proxy-Secret": SECRET, "X-KTC-Roles": roles}


def _sample(run_id: str, started: datetime) -> LoadSample:
    return LoadSample(
        run_id=run_id, job_name="concierge_batch", started_at=started, finished=True, samples=3,
        cpu_seconds=12.5, peak_rss_bytes=300 * 1024**2, read_bytes=1, write_bytes=2, db_active_seconds=0.5,
        db_lock_seconds=0.0, db_read_bytes=3, db_wal_bytes=4, now_cpu_cores=0.0, now_rss_bytes=0,
        now_read_per_second=0.0, now_write_per_second=0.0, now_db_sessions=0, now_db_active=0, now_db_waiting=0,
    )


async def test_list_and_detail_show_the_recurring_collection(api, session, engine):
    await _targets(session, (60, None, True), (1440, datetime.now(UTC) + timedelta(hours=3), True))
    async with engine.begin() as conn:
        await conn.run_sync(save_samples, COLLECTION_LOADS, [_sample("run-1", datetime.now(UTC) - timedelta(hours=1))])

    listed = await api.get(f"{OPS}/collections", headers=_as("kim"))
    assert listed.status_code == 200, listed.text
    [item] = listed.json()["data"]["items"]
    assert (item["schedule"], item["label"], item["enabled"]) == (RECURRING, "반복 수집", True)
    targets = item["targets"]
    assert (targets["count"], targets["due"]) == (2, 1)
    assert (targets["min_interval_seconds"], targets["max_interval_seconds"]) == (3600, 86400)
    assert datetime.fromisoformat(targets["next_check_at"]).utcoffset() is not None
    # 보기만 한다. 대상의 이름은 넣지 않는다.
    assert item["allowed_actions"] == []
    assert "비공개 대상" not in listed.text

    detail = await api.get(f"{OPS}/collections/{RECURRING}", headers=_as("kim"))
    assert detail.status_code == 200, detail.text
    data = detail.json()["data"]
    assert data["about"]["source"] == "YouTube"
    assert data["about"]["to_confirm"] == ["quota"]
    assert [load["run_id"] for load in data["loads"]] == ["run-1"]


@pytest.mark.parametrize("api", [_unreachable], indirect=True)
async def test_list_keeps_the_targets_when_dagster_does_not_answer(api, session):
    await _targets(session, (60, None, True))
    listed = await api.get(f"{OPS}/collections", headers=_as("kim"))
    assert listed.status_code == 200, listed.text
    [item] = listed.json()["data"]["items"]
    assert (item["targets"]["count"], item["enabled"], item["last_run"]) == (1, None, None)
    timeline = await api.get(f"{OPS}/collections/timeline", headers=_as("kim"))
    assert timeline.status_code == 503
    assert "DAGSTER_UNAVAILABLE" in timeline.text


async def test_collection_screen_is_read_only_and_needs_the_viewer_role(api):
    changed = await api.post(f"{OPS}/actions", headers={**_as("kim"), "Idempotency-Key": "a" * 32}, json={
        "action": "schedule.set_cron", "target": {"kind": "schedule", "id": RECURRING},
        "params": {"cron": "0 0 * * *"}, "reason": "시험",
    })
    assert changed.status_code in (403, 404, 409, 422)
    preview = await api.get(f"{OPS}/collections/{RECURRING}/preview", params={"cron": "0 0 * * *"}, headers=_as("kim"))
    assert preview.status_code in (404, 409)
    for path in ("collections", "collections/live", "collections/timeline", f"collections/{RECURRING}"):
        assert (await api.get(f"{OPS}/{path}", headers=_as("outside"))).status_code == 403
        assert (await api.get(f"{OPS}/{path}")).status_code in (401, 403)
    shown = (await api.get(f"{OPS}/capabilities", headers=_as("kim"))).json()["data"]
    assert "collections" in shown["capabilities"]
    assert not {name for name in shown["actions"] if name.startswith("schedule.set")}


# ── 부하 기록 ──


async def test_code_server_writes_loads_and_old_ones_are_purged(engine, monkeypatch):
    from ktc.dagster import runtime as rt

    monkeypatch.setattr(rt, "get_settings", lambda: SimpleNamespace(
        DATABASE_URL=engine.url.render_as_string(hide_password=False),
    ))
    rt.sampler_engine.cache_clear()
    now = datetime.now(UTC)
    sampler = rt.sampler_engine()
    try:
        # 측정 스레드는 저장할 때마다 부른다. 연결을 새로 만들지 않아야 한다.
        assert rt.sampler_engine() is sampler
        with sampler.begin() as conn:
            save_samples(conn, COLLECTION_LOADS, [
                _sample("old", now - timedelta(days=91)), _sample("new", now - timedelta(days=89)),
            ])
    finally:
        sampler.dispose()
        rt.sampler_engine.cache_clear()
    async with engine.begin() as conn:
        await ops_console.ensure_schema(conn)
    assert (await ops_console.purge_once(engine))["collection_run_load"] == 1
    async with engine.connect() as conn:
        assert (await conn.scalars(text("SELECT run_id FROM collection_run_load"))).all() == ["new"]


def test_retention_command_needs_every_table(monkeypatch):
    from ktc import cli

    done = dict.fromkeys(ops_console.PURGED, 0)
    monkeypatch.setattr(ops_console, "_telemetry_engine", lambda: SimpleNamespace(dispose=AsyncMock()))
    monkeypatch.setattr(ops_console, "purge_once", AsyncMock(side_effect=lambda _: done))
    assert cli._run_ops_purge() == 0
    done.pop("collection_run_load")
    assert cli._run_ops_purge() == 1


def test_code_server_starts_the_sampler_once():
    # 이 줄이 빠지면 부하 기록이 오류 없이 빈다. 다른 시험의 모듈 상태를 바꾸지 않게 따로 띄워 싣는다.
    script = """
from kortravelcommon import collection_sampler
calls = []
collection_sampler.start_collection_sampler = lambda *args, **kwargs: calls.append((args, kwargs))
from ktc.dagster import definitions, runtime
from ktc.models import COLLECTION_LOADS
[(args, kwargs)] = calls
assert args[0] is runtime.sampler_engine and args[1] is COLLECTION_LOADS and len(args) == 2 and not kwargs
"""
    done = subprocess.run(
        [sys.executable, "-c", script], cwd=Path(__file__).resolve().parents[1], env=dict(os.environ),
        capture_output=True, text=True, timeout=120, check=False,
    )
    assert done.returncode == 0, done.stderr[-2000:]


async def test_every_run_is_marked_for_the_sampler(monkeypatch):
    from ktc.dagster import definitions

    marked = []
    monkeypatch.setattr(definitions, "mark_current_run", lambda *args: marked.append(args))
    monkeypatch.setattr(ops_console, "enabled", lambda: False)

    async def work():
        return "끝"

    context = SimpleNamespace(run_id="run-1", job_name="concierge_batch", op_handle="batch_run")
    assert await definitions.observed(context, work()) == "끝"
    assert marked == [("run-1", "concierge_batch")]


# ── migration ──


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("collection_load_0043", MIGRATION)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _run(connection, direction: str, args: dict[str, str] | None = None) -> None:
    module = _load()
    module.op = Operations(MigrationContext.configure(connection))
    module.context = SimpleNamespace(get_x_argument=lambda as_dictionary: dict(args or {}))
    getattr(module, direction)()


def _flat(sql: str) -> str:
    return re.sub(r"\s+", " ", sql).replace("( ", "(").replace(" )", ")").strip()


def test_migration_sql_is_what_common_declares():
    dialect = postgresql.dialect()
    declared = []
    for table in TABLES:
        declared.append(str(CreateTable(table).compile(dialect=dialect)))
        declared += [
            str(CreateIndex(index).compile(dialect=dialect)) for index in sorted(table.indexes, key=lambda i: i.name)
        ]
    assert [_flat(sql) for sql in _load().UPGRADE] == [_flat(sql) for sql in declared]


async def test_migration_round_trip_and_runtime_role(engine):
    roles = {"runtime_role": "ktc_rt_0043", "maintenance_role": "ktc_maint_0043"}
    async with engine.begin() as conn:
        for role in roles.values():
            await conn.exec_driver_sql(
                f"DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{role}') "
                f"THEN CREATE ROLE {role}; END IF; END $$"
            )
        await conn.run_sync(_run, "downgrade")
        for table in TABLES:
            assert await conn.scalar(text("SELECT to_regclass(:name)"), {"name": table.name}) is None
        with pytest.raises(ValueError, match="maintenance_role"):
            await conn.run_sync(_run, "upgrade", {"runtime_role": "ktc_rt_0043"})
        await conn.run_sync(_run, "upgrade", roles)
        for table in TABLES:
            for privilege in ("SELECT", "INSERT", "UPDATE", "DELETE"):
                assert await conn.scalar(
                    text("SELECT has_table_privilege('ktc_rt_0043', :table, :privilege)"),
                    {"table": table.name, "privilege": privilege},
                )
        await conn.execute(insert(COLLECTION_LOADS[1]).values(id=1, until=datetime.now(UTC)))
        # 기록 정리는 정비 역할로 돈다. 부하 표를 읽고 지우는 것만 할 수 있다.
        await conn.run_sync(save_samples, COLLECTION_LOADS, [_sample("old", datetime.now(UTC) - timedelta(days=91))])
        await conn.exec_driver_sql("SET LOCAL ROLE ktc_maint_0043")
        assert await conn.run_sync(delete_old_loads, COLLECTION_LOADS) == 1
        await conn.exec_driver_sql("RESET ROLE")
        for table, privilege in (
            ("collection_run_load", "INSERT"), ("collection_run_load", "UPDATE"),
            ("collection_run_load_watch", "SELECT"), ("dagster_schedule_settings", "SELECT"),
        ):
            assert not await conn.scalar(
                text("SELECT has_table_privilege('ktc_maint_0043', :table, :privilege)"),
                {"table": table, "privilege": privilege},
            )
        # 옛 표는 그대로다. 내렸다가 다시 올려도 된다.
        await conn.run_sync(_run, "downgrade", roles)
        await conn.run_sync(_run, "upgrade", roles)
        await conn.exec_driver_sql("DROP OWNED BY ktc_rt_0043, ktc_maint_0043")
        await conn.exec_driver_sql("DROP ROLE ktc_rt_0043, ktc_maint_0043")
