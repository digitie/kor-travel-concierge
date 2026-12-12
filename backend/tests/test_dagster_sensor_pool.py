"""sensor tick은 공용 sensor loop의 pool을 재사용한다 — tick마다 새 연결을 맺지 않는다(T-220)."""

from __future__ import annotations

import asyncio
import json
import os
import threading
from types import SimpleNamespace

import pytest
from sqlalchemy import text

from ktc.dagster import runtime as rt


@pytest.fixture
def sensor_loop(monkeypatch):
    monkeypatch.setattr(rt, "SENSOR_CANCEL_GRACE_SECONDS", 0.2)
    loop = rt._SensorLoop()
    monkeypatch.setattr(rt, "_sensor_loop", loop)
    yield loop
    if loop._factory is not None:
        rt.sensor_run(loop._factory.kw["bind"].dispose())
    if loop._loop is not None:
        loop._loop.call_soon_threadsafe(loop._loop.stop)


def test_sensor_run_uses_one_background_loop(sensor_loop):
    async def where():
        return threading.current_thread().name, asyncio.get_running_loop()

    first = rt.sensor_run(where())
    second = rt.sensor_run(where())
    assert first == second
    assert first[0] == "ktc-sensor-db"
    assert first[0] != threading.current_thread().name


def test_sensor_run_propagates_errors_and_timeouts(sensor_loop):
    async def broken():
        raise ConnectionError("db down")

    with pytest.raises(ConnectionError):
        rt.sensor_run(broken())

    async def hang():
        await asyncio.sleep(60)

    loop = sensor_loop.loop()
    with pytest.raises(TimeoutError):
        rt.sensor_run(asyncio.wait_for(hang(), timeout=0.05))
    # coroutine 자신의 TimeoutError는 그대로 전달되고 loop를 버리지 않는다.
    assert sensor_loop.loop() is loop

    async def ok():
        return 1

    assert rt.sensor_run(ok()) == 1


def test_sensor_run_timeout_cancels_coroutine_and_keeps_loop(sensor_loop):
    cancelled = threading.Event()

    async def slow():
        try:
            await asyncio.sleep(60)
        except asyncio.CancelledError:
            cancelled.set()
            raise

    loop = sensor_loop.loop()
    with pytest.raises(TimeoutError, match="sensor DB"):
        rt.sensor_run(slow(), timeout=0.1)
    assert cancelled.wait(2)
    assert sensor_loop.loop() is loop

    async def ok():
        return 2

    assert rt.sensor_run(ok()) == 2


def test_blocked_loop_is_abandoned_and_replaced(sensor_loop, monkeypatch):
    import time

    monkeypatch.setattr(rt, "SENSOR_CANCEL_GRACE_SECONDS", 0.1)

    async def blocks():
        time.sleep(1.5)  # 금지된 동기 대기 — loop 전체가 멈춘다

    loop = sensor_loop.loop()
    started = time.monotonic()
    with pytest.raises(TimeoutError):
        rt.sensor_run(blocks(), timeout=0.2)
    assert time.monotonic() - started < 1.0

    async def where():
        return asyncio.get_running_loop()

    # 막힌 loop를 기다리지 않고 새 loop에서 바로 돈다.
    started = time.monotonic()
    assert rt.sensor_run(where(), timeout=1) is not loop
    assert time.monotonic() - started < 1.0


@pytest.mark.filterwarnings("ignore::pytest.PytestUnhandledThreadExceptionWarning")
def test_dead_loop_thread_is_replaced(sensor_loop):
    async def dies():
        raise SystemExit  # run_forever 밖으로 나가 loop thread가 죽는다

    loop = sensor_loop.loop()
    thread = sensor_loop._thread
    with pytest.raises(TimeoutError):
        rt.sensor_run(dies(), timeout=0.5)
    thread.join(2)
    assert not thread.is_alive()

    async def where():
        return asyncio.get_running_loop()

    # 예전에는 이후 모든 sensor_run이 영영 끝나지 않았다.
    assert rt.sensor_run(where(), timeout=2) is not loop


def test_dead_thread_detected_before_submit(sensor_loop):
    loop = sensor_loop.loop()
    loop.call_soon_threadsafe(loop.stop)  # thread가 run_forever를 빠져나가 끝난다
    sensor_loop._thread.join(2)

    async def where():
        return asyncio.get_running_loop()

    # 시간 초과를 기다리지 않고 제출 전에 새 loop를 띄운다.
    assert rt.sensor_run(where(), timeout=2) is not loop


def test_loop_is_not_started_by_import_or_op_path(sensor_loop, monkeypatch):
    monkeypatch.setattr(
        rt,
        "get_settings",
        lambda: SimpleNamespace(DATABASE_URL="postgresql+asyncpg://u:p@127.0.0.1:1/x"),
    )

    async def op_path():
        async with rt.database() as factory:
            return factory

    # run worker(op)는 자기 loop에서 매번 새 engine을 만들고 닫는다. sensor loop는 뜨지 않는다.
    first = asyncio.run(op_path())
    second = asyncio.run(op_path())
    assert first is not second
    assert sensor_loop._loop is None


def test_forked_child_starts_its_own_loop(sensor_loop, monkeypatch):
    async def where():
        return asyncio.get_running_loop()

    parent = rt.sensor_run(where())
    monkeypatch.setattr(rt.os, "getpid", lambda: -1)
    child = rt.sensor_run(where())
    assert child is not parent


def test_sensor_ticks_reuse_one_database_connection(sensor_loop, monkeypatch):
    dsn = os.getenv("KTC_TEST_PG_DSN")
    if not dsn:
        pytest.skip("KTC_TEST_PG_DSN이 없어 PostGIS DB 테스트를 건너뜁니다.")
    monkeypatch.setattr(rt, "get_settings", lambda: SimpleNamespace(DATABASE_URL=dsn))

    async def backend_pid():
        async with rt.database() as factory, factory() as s:
            return await s.scalar(text("SELECT pg_backend_pid()"))

    pids = {rt.sensor_run(backend_pid()) for _ in range(5)}
    # 예전에는 tick 조회마다 새 engine → 새 backend였다.
    assert len(pids) == 1

    async def op_pid():
        async with rt.database() as factory, factory() as s:
            return await s.scalar(text("SELECT pg_backend_pid()"))

    # op 경로는 여전히 실행마다 자기 engine이다(공용 pool과 섞이지 않는다).
    assert asyncio.run(op_pid()) not in pids


# --- 유휴 tick은 Dagster run storage를 묻지 않는다(그 조회는 매번 새 PostgreSQL 연결) ---


def _tick(monkeypatch, sensor, *, now=1000.0, cursor=None, settings=None):
    from dagster import DagsterInstance, build_sensor_context

    from ktc.dagster import definitions as module

    async def control():
        return SimpleNamespace(backend="dagster", generation=1)

    calls = []
    monkeypatch.setattr(rt, "control_snapshot", control)
    monkeypatch.setattr(module.time, "time", lambda: now)
    monkeypatch.setattr(
        module, "active", lambda context, name: calls.append(name) or False
    )
    monkeypatch.setattr(module, "wants_scan", lambda context: False)
    monkeypatch.setattr(
        module,
        "get_settings",
        lambda: settings
        or SimpleNamespace(
            SCHEDULER_ENABLED=True,
            SOURCE_SCAN_ENABLED=True,
            SOURCE_SCAN_INTERVAL_SECONDS=300,
            FEATURE_EXPORT_RECONCILE_ENABLED=True,
            FEATURE_EXPORT_RECONCILE_INTERVAL_SECONDS=3600,
            ADMIN_REGION_REFRESH_ENABLED=True,
            ADMIN_REGION_REFRESH_INTERVAL_SECONDS=3600,
        ),
    )
    with (
        DagsterInstance.ephemeral() as instance,
        build_sensor_context(
            instance=instance,
            repository_def=module.defs.get_repository_def(),
            cursor=cursor,
        ) as context,
    ):
        return getattr(module, sensor).evaluate_tick(context), calls


def test_idle_dispatch_tick_skips_active_lookup(monkeypatch, sensor_loop):
    from ktc.dagster import definitions as module

    pages = []

    async def page(lane, after):
        pages.append((lane, after))
        return []

    monkeypatch.setattr(module, "pending_page", page)
    result, calls = _tick(
        monkeypatch, "concierge_dispatch", cursor='{"batch": 9, "interactive": 3}'
    )
    assert not result.run_requests
    assert calls == []
    assert sorted(pages) == [("batch", 9), ("interactive", 3)]
    cursor = json.loads(result.cursor)
    # 빈 page는 예전과 같이 keyset을 처음으로 되감는다.
    assert cursor["batch"] == 0 and cursor["interactive"] == 0


def test_dispatch_still_checks_active_before_launching(monkeypatch, sensor_loop):
    from ktc.dagster import definitions as module
    from ktc.models import RunState

    async def page(lane, after):
        if lane != "batch" or after >= 7:
            return []
        return [rt.Lease(7, "batch", 0, 0, None, RunState.PENDING, None, None, None)]

    monkeypatch.setattr(module, "pending_page", page)
    monkeypatch.setattr(rt, "history", lambda instance, row, generation: [])
    result, calls = _tick(monkeypatch, "concierge_dispatch")
    assert calls == ["concierge_batch"]
    assert [r.job_name for r in result.run_requests] == ["concierge_batch"]


def test_maintenance_asks_active_only_for_due_jobs(monkeypatch, sensor_loop):
    first, calls = _tick(monkeypatch, "concierge_maintenance", now=1000.0)
    # 첫 tick은 셋 다 주기가 됐다(scan은 할 일 없음으로 판정만).
    assert calls == [
        "concierge_source_scan",
        "concierge_feature_exports",
        "concierge_admin_region_refresh",
    ]
    assert {r.job_name for r in first.run_requests} == {
        "concierge_feature_exports",
        "concierge_admin_region_refresh",
    }
    _, calls = _tick(
        monkeypatch, "concierge_maintenance", now=1060.0, cursor=first.cursor
    )
    # 60초 뒤에는 어느 job도 주기가 아니다 — run storage를 묻지 않는다.
    assert calls == []
    _, calls = _tick(
        monkeypatch, "concierge_maintenance", now=1301.0, cursor=first.cursor
    )
    assert calls == ["concierge_source_scan"]
