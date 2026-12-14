"""실제 PostGIS row lock/native metadata로 인계·late owner·유한 발화를 회귀한다."""

import asyncio
from datetime import timedelta
from types import SimpleNamespace

import pytest
from kortravelcommon.dagster_runtime import SINGLE_PROCESS_EXECUTOR
from ktc.dagster import runtime as rt
from ktc.dagster.definitions import concierge_batch, concierge_dispatch, defs
from ktc.models import RunState, SchedulerControl, utcnow
from ktc.services import crawl_run_service as service
from ktc.services.scheduler_control import switch_backend

from dagster import DagsterInstance, DagsterRunStatus, Failure, build_sensor_context
from scheduler import worker


async def activate(session):
    session.add(SchedulerControl(id=1, backend="dagster", generation=1))
    await session.commit()


async def pending(session):
    return await service.create_run(session, job_type="harvest", source="web")


def native(owner, status, **extra):
    return SimpleNamespace(
        run_id=owner,
        status=status,
        is_finished=status
        in (
            DagsterRunStatus.SUCCESS,
            DagsterRunStatus.FAILURE,
            DagsterRunStatus.CANCELED,
        ),
        job_name="concierge_batch",
        remote_job_origin=None,
        tags={
            "kortravelcommon/project": "concierge",
            "dagster/code_location": rt.location(),
        },
        **extra,
    )


async def owned(session, state=RunState.RUNNING):
    row = await pending(session)
    row.state = state
    row.orchestrator_run_id = "native-old"
    row.started_at = row.heartbeat_at = utcnow() - timedelta(hours=1)
    await session.commit()
    return row


async def test_claim_race_and_mode_generation(session, session_factory):
    row = await pending(session)
    assert (
        await rt.claim(session_factory, row.id, "batch", 0, 0, 0, "wrong-mode") is None
    )
    await activate(session)
    assert (
        await rt.claim(session_factory, row.id, "batch", 0, 0, 0, "old-generation")
        is None
    )
    results = await asyncio.gather(
        *(
            rt.claim(session_factory, row.id, "batch", 0, 0, 1, owner)
            for owner in ("one", "two")
        )
    )
    assert sum(value is not None for value in results) == 1
    await session.refresh(row)
    assert row.orchestrator_run_id in ("one", "two") and row.state == RunState.RUNNING
    assert await service.claim_next_pending(session) is None
    with pytest.raises(ValueError, match="drain"):
        await switch_backend(session, "legacy", 1)
    await session.rollback()


async def test_previous_native_owner_cannot_complete_same_retry(
    session, session_factory
):
    row = await owned(session)
    row.orchestrator_run_id = "native-new"
    await session.commit()
    token = worker._execution_owner.set("native-old")
    try:
        assert (
            await worker._lock_owned_crawl_run_attempt(
                session, run_id=row.id, retry_count=0
            )
            is None
        )
    finally:
        worker._execution_owner.reset(token)


@pytest.mark.parametrize(
    "status,expected",
    [
        (DagsterRunStatus.STARTED, RunState.RUNNING),
        (DagsterRunStatus.CANCELING, RunState.RUNNING),
        (DagsterRunStatus.FAILURE, RunState.PENDING),
        (DagsterRunStatus.CANCELED, RunState.CANCELLED),
        (DagsterRunStatus.SUCCESS, RunState.FAILED),
    ],
)
async def test_recovery_native_states(session, session_factory, status, expected):
    row = await owned(session)
    before = rt.lease(row)
    changed = await rt.reconcile_one(
        session_factory, before, native("native-old", status)
    )
    assert changed == (expected != RunState.RUNNING)
    await session.refresh(row)
    assert row.state == expected
    if expected == RunState.PENDING:
        assert (
            row.retry_count == 1
            and row.orchestrator_attempt == 1
            and row.orchestrator_run_id is None
        )


async def test_live_execution_advisory_blocks_recovery(session, session_factory):
    row = await owned(session)
    async with worker._hold_crawl_run_execution_lock(session_factory, row.id):
        assert not await rt.reconcile_one(
            session_factory,
            rt.lease(row),
            native("native-old", DagsterRunStatus.FAILURE),
        )
    await session.refresh(row)
    assert row.state == RunState.RUNNING


async def test_metadata_missing_grace_retry_budget_and_legacy_exclusion(
    session, session_factory
):
    await activate(session)
    row = await owned(session)
    row.retry_count = 3
    await session.commit()
    assert await service.requeue_stale(session, threshold_seconds=1) == 0
    row.started_at = row.heartbeat_at = utcnow()
    await session.commit()
    assert not await rt.reconcile_one(session_factory, rt.lease(row), None)
    row.started_at = row.heartbeat_at = utcnow() - timedelta(hours=1)
    await session.commit()
    assert await rt.reconcile_one(session_factory, rt.lease(row), None)
    await session.refresh(row)
    assert row.state == RunState.FAILED and row.attention == "open"


async def test_recovery_cas_heartbeat_and_foreign_origin(session, session_factory):
    row = await owned(session)
    before = rt.lease(row)
    row.heartbeat_at = utcnow()
    await session.commit()
    assert not await rt.reconcile_one(
        session_factory, before, native("native-old", DagsterRunStatus.FAILURE)
    )
    wrong = native("native-old", DagsterRunStatus.FAILURE)
    wrong.tags["dagster/code_location"] = "foreign"
    with pytest.raises(RuntimeError, match="다른"):
        await rt.reconcile_one(session_factory, rt.lease(row), wrong)


async def test_normal_shutdown_and_user_native_cancel(session, session_factory):
    row = await owned(session, RunState.PENDING)
    await rt.finish_interrupt(
        session_factory, row, native("native-old", DagsterRunStatus.STARTED)
    )
    await session.refresh(row)
    assert (
        row.state == RunState.PENDING
        and row.orchestrator_run_id is None
        and row.orchestrator_attempt == 1
        and row.retry_count == 0
    )
    # 옛 CANCELED receipt로 새 attempt를 취소할 수 없다.
    old = rt.Lease(
        row.id,
        row.lane,
        0,
        0,
        "native-old",
        RunState.PENDING,
        row.heartbeat_at,
        row.started_at,
        row.orchestrator_claimed_at or row.created_at,
    )
    assert not await rt.reconcile_one(
        session_factory, old, native("native-old", DagsterRunStatus.CANCELED)
    )
    row2 = await owned(session, RunState.PENDING)
    await rt.finish_interrupt(
        session_factory, row2, native("native-old", DagsterRunStatus.CANCELING)
    )
    await session.refresh(row2)
    assert row2.state == RunState.CANCELLED


async def test_provider_failure_is_native_failure_without_retry(
    session, session_factory, monkeypatch
):
    await activate(session)
    row = await pending(session)
    monkeypatch.setattr(worker, "_worker_memory_mb", lambda: 0)

    async def fail(_s, _r):
        raise ValueError("provider unavailable")

    with pytest.raises(Failure) as caught:
        await rt.execute_claimed(
            session_factory,
            row_id=row.id,
            lane="batch",
            retry=0,
            attempt=0,
            generation=1,
            native_id="native-provider",
            instance=None,
            handlers={"harvest": fail},
        )
    assert caught.value.allow_retries is False
    await session.refresh(row)
    assert row.state == RunState.FAILED and row.retry_count == 0


async def test_control_rollback_and_stale_request_fence(session, session_factory):
    await activate(session)
    row = await pending(session)
    control = await switch_backend(session, "legacy", 1)
    assert control.generation == 2
    assert (
        await rt.claim(session_factory, row.id, "batch", 0, 0, 1, "late-native") is None
    )
    assert (await service.claim_next_pending(session)).id == row.id


async def test_not_started_same_key_and_preclaim_budget(
    session, session_factory, monkeypatch
):
    await activate(session)
    row = await pending(session)
    import os
    from contextlib import asynccontextmanager

    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    @asynccontextmanager
    async def test_database():
        engine = create_async_engine(
            os.environ["KTC_TEST_PG_DSN"], pool_size=4, max_overflow=0
        )
        try:
            yield async_sessionmaker(engine, expire_on_commit=False)
        finally:
            await engine.dispose()

    monkeypatch.setattr(rt, "database", test_database)
    with DagsterInstance.ephemeral() as instance:
        snapshot = rt.lease(row)
        key = rt.run_key(snapshot, "root")
        tags = {
            **rt.dispatch_tags(snapshot, 1, "root"),
            "dagster/run_key": key,
            "dagster/sensor_name": rt.DISPATCH_NAME,
        }
        config = {
            "ops": {
                "batch_run": {
                    "config": {
                        "run_id": row.id,
                        "retry_count": 0,
                        "attempt": 0,
                        "control_generation": 1,
                    }
                }
            }
        }
        first = instance.create_run_for_job(
            concierge_batch,
            status=DagsterRunStatus.NOT_STARTED,
            tags=tags,
            run_config=config,
        )

        def evaluate():
            with build_sensor_context(
                instance=instance, repository_def=defs.get_repository_def()
            ) as ctx:
                return concierge_dispatch.evaluate_tick(ctx)

        result = await asyncio.to_thread(evaluate)
        assert len(result.run_requests) == 1 and result.run_requests[0].run_key == key
        instance.report_run_canceled(first)
        result = await asyncio.to_thread(evaluate)
        assert not result.run_requests
        await session.refresh(row)
        assert row.state == RunState.CANCELLED
        row = await pending(session)
        snapshot = rt.lease(row)
        tags = {
            **rt.dispatch_tags(snapshot, 1, "root"),
            "dagster/run_key": rt.run_key(snapshot, "root"),
            "dagster/sensor_name": rt.DISPATCH_NAME,
        }
        config = {
            "ops": {
                "batch_run": {
                    "config": {
                        "run_id": row.id,
                        "retry_count": 0,
                        "attempt": 0,
                        "control_generation": 1,
                    }
                }
            }
        }
        first = instance.create_run_for_job(
            concierge_batch,
            status=DagsterRunStatus.FAILURE,
            tags=tags,
            run_config=config,
        )
        # 첫 실패 직후에는 backoff 동안 다시 띄우지 않는다.
        result = await asyncio.to_thread(evaluate)
        assert not result.run_requests
        await session.refresh(row)
        assert row.state == RunState.PENDING
        for _ in range(rt.MAX_DISPATCH_RUNS - 1):
            instance.create_run_for_job(
                concierge_batch,
                status=DagsterRunStatus.FAILURE,
                tags=tags,
                run_config=config,
            )
        result = await asyncio.to_thread(evaluate)
        assert not result.run_requests
        await session.refresh(row)
        assert row.state == RunState.FAILED and row.attention == "open"


def test_defs_resolved_executor_and_paid_retry_policy():
    jobs = defs.resolve_all_job_defs()
    assert {job.name for job in jobs} == {
        "concierge_interactive", "concierge_batch", "concierge_source_scan",
        "concierge_feature_exports", "concierge_admin_region_refresh",
    }
    for job in jobs:
        assert job.tags["dagster/max_retries"] == "0"
        assert job.tags["dagster/retry_on_asset_or_op_failure"] == "false"
        # 모든 job이 op 하나이고 재시도 대기는 op 안에서 한다 — step 자식 프로세스 없이 run 하나 =
        # 프로세스 하나(T-214).
        assert job.executor_def is SINGLE_PROCESS_EXECUTOR
        assert len(job.graph.node_dict) == 1


async def test_native_timeout_preserves_owned_lease_and_spends_recovery_budget(
    session, session_factory
):
    row = await owned(session)
    await rt.finish_interrupt(
        session_factory,
        row,
        native("native-old", DagsterRunStatus.CANCELING),
        timed_out=True,
    )
    await session.refresh(row)
    assert row.state == RunState.RUNNING and row.orchestrator_run_id == "native-old"
    assert await rt.reconcile_one(
        session_factory, rt.lease(row), native("native-old", DagsterRunStatus.FAILURE)
    )
    await session.refresh(row)
    assert (
        row.state == RunState.PENDING
        and row.retry_count == 1
        and row.orchestrator_run_id is None
    )


def test_native_timeout_uses_actual_start_and_native_cap(monkeypatch):
    now = utcnow()
    monkeypatch.setattr(rt, "utcnow", lambda: now)
    run = native("native-old", DagsterRunStatus.CANCELING)
    run.tags["dagster/max_runtime"] = "60"
    instance = SimpleNamespace(
        get_run_record_by_id=lambda owner: SimpleNamespace(
            start_time=now.timestamp() - 60
        )
    )
    assert rt.native_runtime_expired(instance, run)
    instance.get_run_record_by_id = lambda owner: SimpleNamespace(
        start_time=now.timestamp() - 59.99
    )
    assert not rt.native_runtime_expired(instance, run)
    instance.get_run_record_by_id = lambda owner: None
    with pytest.raises(RuntimeError):
        rt.native_runtime_expired(instance, run)


def test_unknown_metadata_advances_partial_page_cursor_with_evaluation_budget(
    monkeypatch,
):
    import json

    from ktc.dagster import definitions as definitions_module

    clock = [0.0]
    visited = []

    async def control():
        return SimpleNamespace(backend="dagster", generation=1)

    async def page(lane, after):
        return [
            rt.Lease(i, lane, 0, 0, None, RunState.PENDING, None, None, None)
            for i in range(after + 1, after + 11)
        ]

    def unknown(instance, row, generation):
        visited.append((row.lane, row.id))
        clock[0] += 6
        raise RuntimeError("metadata UNKNOWN")

    monkeypatch.setattr(rt, "control_snapshot", control)
    monkeypatch.setattr(definitions_module, "pending_page", page)
    monkeypatch.setattr(definitions_module, "active", lambda context, name: False)
    monkeypatch.setattr(rt, "history", unknown)
    monkeypatch.setattr(definitions_module.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(
        definitions_module,
        "get_settings",
        lambda: SimpleNamespace(SCHEDULER_ENABLED=True),
    )
    with DagsterInstance.ephemeral() as instance:
        with build_sensor_context(
            instance=instance, repository_def=defs.get_repository_def()
        ) as context:
            first = concierge_dispatch.evaluate_tick(context)
        assert not first.run_requests and json.loads(first.cursor)["interactive"] == 5
        with build_sensor_context(
            instance=instance,
            repository_def=defs.get_repository_def(),
            cursor=first.cursor,
        ) as context:
            second = concierge_dispatch.evaluate_tick(context)
        assert not second.run_requests and json.loads(second.cursor)["batch"] == 5
        assert json.loads(second.cursor)["interactive"] == 5
        with build_sensor_context(
            instance=instance,
            repository_def=defs.get_repository_def(),
            cursor=second.cursor,
        ) as context:
            third = concierge_dispatch.evaluate_tick(context)
        assert not third.run_requests and json.loads(third.cursor)["interactive"] == 10
    assert visited == [("interactive", i) for i in range(1, 6)] + [
        ("batch", i) for i in range(1, 6)
    ] + [("interactive", i) for i in range(6, 11)]


def test_actual_resolved_executor_runs_steps_in_the_run_worker():
    from dagster._core.system_config.objects import ResolvedRunConfig

    for job in defs.resolve_all_job_defs():
        op_name = next(iter(job.graph.node_dict))
        config = {"control_generation": 0}
        if job.name in rt.LANE_JOBS.values():
            config.update(run_id=1, retry_count=0, attempt=0)
        resolved = ResolvedRunConfig.build(job, {"ops": {op_name: {"config": config}}})
        # in-process executor는 multiprocess 설정(`max_concurrent`)을 받지 않는다.
        assert "max_concurrent" not in (resolved.execution.execution_engine_config or {})
        # op 정의에 재시도 대기(RetryPolicy.delay)를 붙이면 in-process 대기가 종료 요청을 막는다.
        assert job.graph.node_dict[op_name].definition.retry_policy is None


def test_sensor_intervals_match_latency_budget():
    sensors = {s.name: s for s in defs.sensors}
    assert sensors[rt.DISPATCH_NAME].minimum_interval_seconds == 30
    assert sensors["concierge_maintenance"].minimum_interval_seconds == 60


@pytest.mark.parametrize("failing_lane", ["interactive", "batch"])
def test_unknown_lane_allows_other_lane_actual_request_next_tick(
    monkeypatch, failing_lane
):
    import json

    from ktc.dagster import definitions as module

    clock = [0.0]
    generation = [1]
    healthy_lane = "batch" if failing_lane == "interactive" else "interactive"

    async def control():
        return SimpleNamespace(backend="dagster", generation=generation[0])

    async def page(lane, after):
        ids = range(after + 1, after + 11) if lane == failing_lane else [100000]
        return [
            rt.Lease(i, lane, 0, 0, None, RunState.PENDING, None, None, None)
            for i in ids
        ]

    def history(instance, row, current_generation):
        if row.lane == failing_lane:
            clock[0] += 6
            raise RuntimeError("lane metadata UNKNOWN")
        return []

    monkeypatch.setattr(rt, "control_snapshot", control)
    monkeypatch.setattr(module, "pending_page", page)
    monkeypatch.setattr(module, "active", lambda context, name: False)
    monkeypatch.setattr(rt, "history", history)
    monkeypatch.setattr(module.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(
        module, "get_settings", lambda: SimpleNamespace(SCHEDULER_ENABLED=True)
    )
    # 기존 interactive/batch cursor도 읽으며 새 시작lane cursor로 점진 이관한다.
    cursor = {"interactive": 0, "batch": 0}
    if failing_lane == "batch":
        cursor["next_lane"] = "batch"
    with DagsterInstance.ephemeral() as instance:
        with build_sensor_context(
            instance=instance,
            repository_def=defs.get_repository_def(),
            cursor=json.dumps(cursor),
        ) as context:
            first = concierge_dispatch.evaluate_tick(context)
        assert not first.run_requests
        generation[0] = 2
        with build_sensor_context(
            instance=instance,
            repository_def=defs.get_repository_def(),
            cursor=first.cursor,
        ) as context:
            second = concierge_dispatch.evaluate_tick(context)
        assert len(second.run_requests) == 1
        request = second.run_requests[0]
        assert request.job_name == rt.LANE_JOBS[healthy_lane]
        assert request.tags[rt.CONTROL_TAG] == "2"
        assert (
            json.loads(second.cursor)[failing_lane]
            > json.loads(first.cursor)[failing_lane]
        )


@pytest.mark.parametrize("failing_lane", ["interactive", "batch"])
def test_scoped_active_unknown_holds_only_lane_and_recovers(monkeypatch, failing_lane):
    import json

    from ktc.dagster import definitions as module

    healthy_lane = "batch" if failing_lane == "interactive" else "interactive"
    visited = []
    failing = [True]

    async def control():
        return SimpleNamespace(backend="dagster", generation=1)

    async def page(lane, after):
        visited.append(lane)
        return [rt.Lease(100, lane, 0, 0, None, RunState.PENDING, None, None, None)]

    monkeypatch.setattr(rt, "control_snapshot", control)
    monkeypatch.setattr(module, "pending_page", page)
    monkeypatch.setattr(
        module, "get_settings", lambda: SimpleNamespace(SCHEDULER_ENABLED=True)
    )
    cursor = json.dumps({"next_lane": failing_lane})
    with DagsterInstance.ephemeral() as instance:
        original = instance.get_runs

        def scoped_failure(*args, **kwargs):
            filters = kwargs.get("filters") or (args[0] if args else None)
            if (
                failing[0]
                and filters is not None
                and filters.job_name == rt.LANE_JOBS[failing_lane]
            ):
                raise RuntimeError("scoped active metadata UNKNOWN")
            return original(*args, **kwargs)

        monkeypatch.setattr(instance, "get_runs", scoped_failure)
        for _ in range(3):
            with build_sensor_context(
                instance=instance,
                repository_def=defs.get_repository_def(),
                cursor=cursor,
            ) as context:
                result = concierge_dispatch.evaluate_tick(context)
            assert [request.job_name for request in result.run_requests] == [
                rt.LANE_JOBS[healthy_lane]
            ]
            assert (
                json.loads(result.cursor)["next_lane"]
                != json.loads(cursor)["next_lane"]
            )
            # UNKNOWN lane은 보류된다 — keyset도 움직이지 않는다.
            assert failing_lane not in json.loads(result.cursor)
            cursor = result.cursor
        # 빈 lane에서 run storage를 묻지 않도록 page를 먼저 읽는다(T-220). 읽기만 하고 발화하지 않는다.
        assert sorted(visited) == sorted([healthy_lane, failing_lane] * 3)
        failing[0] = False
        with build_sensor_context(
            instance=instance, repository_def=defs.get_repository_def(), cursor=cursor
        ) as context:
            recovered = concierge_dispatch.evaluate_tick(context)
        assert {request.job_name for request in recovered.run_requests} == set(
            rt.LANE_JOBS.values()
        )


@pytest.mark.parametrize(
    "failing_job", ["concierge_source_scan", "concierge_feature_exports"]
)
def test_scoped_maintenance_active_unknown_holds_only_job_and_recovers(
    monkeypatch, failing_job
):
    import json

    from ktc.dagster import definitions as module

    jobs = {"concierge_source_scan", "concierge_feature_exports"}
    healthy_job = (jobs - {failing_job}).pop()
    failing = [True]
    now = [1000.0]

    async def control():
        return SimpleNamespace(backend="dagster", generation=1)

    monkeypatch.setattr(rt, "control_snapshot", control)
    monkeypatch.setattr(module.time, "time", lambda: now[0])
    # source scan 할 일 판정은 test_source_scan_gate가 다룬다. 여기서는 항상 있다.
    monkeypatch.setattr(module, "wants_scan", lambda context: True)
    monkeypatch.setattr(
        module,
        "get_settings",
        lambda: SimpleNamespace(
            SCHEDULER_ENABLED=True,
            SOURCE_SCAN_ENABLED=True,
            SOURCE_SCAN_INTERVAL_SECONDS=10,
            FEATURE_EXPORT_RECONCILE_ENABLED=True,
            FEATURE_EXPORT_RECONCILE_INTERVAL_SECONDS=10,
            ADMIN_REGION_REFRESH_ENABLED=False,
            ADMIN_REGION_REFRESH_INTERVAL_SECONDS=3600,
        ),
    )
    cursor = None
    with DagsterInstance.ephemeral() as instance:
        original = instance.get_runs

        def scoped_failure(*args, **kwargs):
            filters = kwargs.get("filters") or (args[0] if args else None)
            if failing[0] and filters is not None and filters.job_name == failing_job:
                raise RuntimeError("scoped active metadata UNKNOWN")
            return original(*args, **kwargs)

        monkeypatch.setattr(instance, "get_runs", scoped_failure)
        for _ in range(3):
            with build_sensor_context(
                instance=instance,
                repository_def=defs.get_repository_def(),
                cursor=cursor,
            ) as context:
                result = module.concierge_maintenance.evaluate_tick(context)
            assert [request.job_name for request in result.run_requests] == [
                healthy_job
            ]
            assert json.loads(result.cursor) == {healthy_job: now[0]}
            cursor = result.cursor
            now[0] += 11
        failing[0] = False
        with build_sensor_context(
            instance=instance, repository_def=defs.get_repository_def(), cursor=cursor
        ) as context:
            recovered = module.concierge_maintenance.evaluate_tick(context)
        assert {request.job_name for request in recovered.run_requests} == jobs


def test_admin_refresh_failure_emits_actual_failure_metadata(monkeypatch):
    from ktc.dagster import definitions as module
    from ktc.etl.admin_region_refresh import RefreshError, RefreshStats

    def fail(coro):
        coro.close()
        raise RefreshError("재해결 오류 비율 초과", RefreshStats(scanned=51, resolved=48, errored=3))

    monkeypatch.setattr(module, "cooperative", fail)
    result = module.concierge_admin_region_refresh.execute_in_process(
        run_config={"ops": {"admin_region_refresh": {"config": {"control_generation": 1}}}},
        raise_on_error=False,
    )
    assert not result.success
    failures = result.get_step_failure_events()
    assert len(failures) == 1
    metadata = failures[0].event_specific_data.user_failure_data.metadata
    assert metadata["scanned"].value == 51 and metadata["errored"].value == 3
    assert not any(event.event_type_value == "STEP_UP_FOR_RETRY" for event in result.all_events)


@pytest.mark.parametrize("unknown", [False, True])
def test_admin_refresh_admission_and_unknown_metadata_are_scoped(monkeypatch, unknown):
    import json
    from ktc.dagster import definitions as module

    async def control():
        return SimpleNamespace(backend="dagster", generation=7)

    monkeypatch.setattr(rt, "control_snapshot", control)
    monkeypatch.setattr(module.time, "time", lambda: 1000.0)
    monkeypatch.setattr(module, "wants_scan", lambda context: True)
    monkeypatch.setattr(module, "get_settings", lambda: SimpleNamespace(
        SCHEDULER_ENABLED=True, SOURCE_SCAN_ENABLED=unknown,
        SOURCE_SCAN_INTERVAL_SECONDS=3600,
        FEATURE_EXPORT_RECONCILE_ENABLED=unknown,
        FEATURE_EXPORT_RECONCILE_INTERVAL_SECONDS=3600,
        ADMIN_REGION_REFRESH_ENABLED=True, ADMIN_REGION_REFRESH_INTERVAL_SECONDS=3600,
    ))
    with DagsterInstance.ephemeral() as instance:
        original = instance.get_runs
        if unknown:
            def get_runs(*args, **kwargs):
                filters = kwargs.get("filters") or (args[0] if args else None)
                if filters is not None and filters.job_name == "concierge_admin_region_refresh":
                    raise RuntimeError("refresh metadata UNKNOWN")
                return original(*args, **kwargs)
            monkeypatch.setattr(instance, "get_runs", get_runs)
        else:
            row = instance.create_run_for_job(
                module.concierge_admin_region_refresh, status=DagsterRunStatus.STARTED,
                run_config={"ops": {"admin_region_refresh": {"config": {"control_generation": 7}}}},
                tags={"kortravelcommon/project": "concierge", "dagster/code_location": rt.location()},
            )
        with build_sensor_context(instance=instance, repository_def=defs.get_repository_def()) as context:
            first = module.concierge_maintenance.evaluate_tick(context)
        assert "concierge_admin_region_refresh" not in {request.job_name for request in first.run_requests}
        assert "concierge_admin_region_refresh" not in json.loads(first.cursor)
        if unknown:
            assert {request.job_name for request in first.run_requests} == {"concierge_source_scan", "concierge_feature_exports"}
            monkeypatch.setattr(instance, "get_runs", original)
        else:
            assert not first.run_requests
            instance.report_run_failed(row)
        with build_sensor_context(instance=instance, repository_def=defs.get_repository_def(), cursor=first.cursor) as context:
            recovered = module.concierge_maintenance.evaluate_tick(context)
        assert [request.job_name for request in recovered.run_requests] == ["concierge_admin_region_refresh"]
        assert recovered.run_requests[0].run_config["ops"]["admin_region_refresh"]["config"]["control_generation"] == 7
