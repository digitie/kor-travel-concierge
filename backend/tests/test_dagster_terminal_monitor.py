"""종료 진단은 업무·Dagster를 바꾸지 않고 같은 회차만 확인한다."""

import asyncio
from contextlib import asynccontextmanager
from datetime import timedelta
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock

import pytest
from ktc.dagster import definitions
from ktc.dagster import runtime as rt
from ktc.dagster import terminal_monitor as monitor
from ktc.models import utcnow
from sqlalchemy import create_engine

from dagster import DagsterRunStatus


def native(row_id=1, lane="batch", status=DagsterRunStatus.STARTED):
    row = NS(id=row_id, lane=lane, attempt=3, retry=2)
    job = rt.LANE_JOBS[lane]
    return NS(
        run_id=f"00000000-0000-4000-8000-{row_id:012d}",
        status=status,
        is_finished=status == DagsterRunStatus.SUCCESS,
        job_name=job,
        remote_job_origin=NS(
            job_name=job,
            repository_origin=NS(
                repository_name=rt.REPOSITORY,
                code_location_origin=NS(location_name=rt.location()),
            ),
        ),
        tags=rt.dispatch_tags(row, 1, "initial"),
    )


@pytest.fixture
def observation(monkeypatch):
    now = utcnow()
    monkeypatch.setattr(monitor, "utcnow", lambda: now)
    cutoff = now - timedelta(
        seconds=rt.get_settings().KTC_DAGSTER_MISSING_GRACE_SECONDS
    )
    context = NS(
        instance=Mock(spec=["get_runs"]),
        log=Mock(spec=["info"]),
        code_location_origin=NS(location_name=rt.location()),
        repository_name=rt.REPOSITORY,
        cursor="7",
        update_cursor=Mock(),
    )
    context.instance.get_runs.return_value = [native()]
    engine = create_engine("sqlite://")
    with engine.connect() as conn:
        conn.exec_driver_sql(
            "CREATE TABLE crawl_runs (id INTEGER PRIMARY KEY, lane, retry_count, "
            "orchestrator_attempt, orchestrator_run_id, state, finished_at)"
        )
        for i, (state, end) in enumerate(
            [
                ("failed", cutoff),
                ("cancelled", cutoff),
                ("done", cutoff),
                ("running", cutoff),
                ("pending", cutoff),
                ("failed", None),
                ("cancelled", cutoff + timedelta(seconds=1)),
            ],
            1,
        ):
            conn.exec_driver_sql(
                "INSERT INTO crawl_runs VALUES (?,?,?,?,?,?,?)",
                (
                    i,
                    "interactive" if i == 2 else "batch",
                    2,
                    3,
                    f"00000000-0000-4000-8000-{i:012d}",
                    state,
                    end.strftime("%Y-%m-%d %H:%M:%S.%f") if end else None,
                ),
            )
        conn.commit()
        conn.exec_driver_sql("PRAGMA query_only=ON")
        execute = AsyncMock(side_effect=conn.execute)

        @asynccontextmanager
        async def session():
            yield NS(execute=execute)

        @asynccontextmanager
        async def database():
            yield session

        monkeypatch.setattr(rt, "database", database)
        monkeypatch.setattr(rt, "sensor_run", lambda coro, **kw: asyncio.run(coro))
        yield context, execute
    engine.dispose()


def test_only_old_failed_or_cancelled_attempts_are_observed(observation, monkeypatch):
    context, execute = observation
    context.instance.get_runs.return_value = [
        native(),
        native(2, "interactive", DagsterRunStatus.CANCELING),
        *(native(i) for i in range(3, 12)),
    ]
    monkeypatch.setattr(definitions, "owned_page", AsyncMock(return_value=[]))
    assert definitions.reconcile(context) == 0
    context.update_cursor.assert_called_once_with("0")
    context.instance.get_runs.assert_called_once()
    kwargs = context.instance.get_runs.call_args.kwargs
    assert kwargs["limit"] == rt.PAGE_SIZE + 1 and kwargs["ascending"]
    assert kwargs["filters"].tags == {
        "dagster/code_location": rt.location(),
        rt.PROJECT_TAG: rt.PROJECT,
        rt.DISPATCH_TAG: rt.DISPATCH_NAME,
    }
    execute.assert_awaited_once()
    assert execute.call_args.args[0].is_select
    context.log.info.assert_called_once()
    assert sorted(context.log.info.call_args.args[1]) == [1, 2]
    assert context.log.info.call_args.args[2] is True


@pytest.mark.parametrize(
    "field",
    [
        rt.ATTEMPT_TAG,
        rt.RETRY_TAG,
        rt.ROW_TAG,
        rt.DISPATCH_TAG,
        rt.PROJECT_TAG,
        "dagster/code_location",
        monitor.JOB_TAG,
    ],
)
def test_foreign_or_stale_tags_are_ignored(observation, field):
    context, _ = observation
    context.instance.get_runs.return_value[0].tags[field] = "other"
    monitor.observe_terminal_runs(context)
    context.log.info.assert_not_called()


def test_missing_owner_origin_or_changed_lane_is_not_evidence(observation):
    context, _ = observation
    run = native()
    run.remote_job_origin.repository_origin.repository_name = "other"
    relocated = native()
    relocated.remote_job_origin.repository_origin.code_location_origin.location_name = (
        "other"
    )
    unverified = native()
    unverified.remote_job_origin = None
    for runs in (
        [],
        [native(42)],
        [native(lane="interactive")],
        [run],
        [relocated],
        [unverified],
        [native(status=DagsterRunStatus.SUCCESS)],
    ):
        context.instance.get_runs.return_value = runs
        monitor.observe_terminal_runs(context)
    context.log.info.assert_not_called()


@pytest.mark.parametrize("failure", ["storage", "database", "location"])
def test_unknown_never_leaks_or_changes_recovery(observation, monkeypatch, failure):
    context, execute = observation
    if failure == "storage":
        context.instance.get_runs.side_effect = TimeoutError("private")
    elif failure == "database":
        execute.side_effect = TimeoutError("private")
    else:
        context.code_location_origin.location_name = "other"
    monkeypatch.setattr(definitions, "owned_page", AsyncMock(return_value=[]))
    assert definitions.reconcile(context) == 0
    context.update_cursor.assert_called_once_with("0")
    context.log.info.assert_called_once_with("종료 작업 활성 실행 대조 UNKNOWN")
    if failure != "database":
        execute.assert_not_awaited()


def test_recovery_has_priority_over_monitor(observation, monkeypatch):
    context, execute = observation
    monkeypatch.setattr(definitions, "owned_page", AsyncMock(return_value=[]))
    monkeypatch.setattr(definitions, "time", NS(monotonic=Mock(side_effect=[0, 24])))
    assert definitions.reconcile(context) == 0
    context.instance.get_runs.assert_not_called()
    execute.assert_not_awaited()


def test_real_dagster_storage_filters_and_origin(observation):
    from dagster._core.remote_origin import (
        GrpcServerCodeLocationOrigin,
        RemoteJobOrigin,
        RemoteRepositoryOrigin,
    )

    from dagster import DagsterInstance

    context, execute = observation
    location = GrpcServerCodeLocationOrigin(
        host="example.invalid", port=1, location_name=rt.location()
    )
    origin = RemoteJobOrigin(
        repository_origin=RemoteRepositoryOrigin(
            code_location_origin=location, repository_name=rt.REPOSITORY
        ),
        job_name="concierge_batch",
    )
    config = {"run_id": 1, "retry_count": 2, "attempt": 3, "control_generation": 1}
    with DagsterInstance.ephemeral() as instance:
        run = instance.create_run_for_job(
            definitions.concierge_batch,
            run_id=native().run_id,
            status=DagsterRunStatus.STARTED,
            tags=native().tags,
            remote_job_origin=origin,
            run_config={"ops": {"batch_run": {"config": config}}},
        )
        context.instance = instance
        monitor.observe_terminal_runs(context)
        execute.assert_awaited_once()
        context.log.info.assert_called_once()
        assert context.log.info.call_args.args[1:] == ([1], False)
        assert instance.get_run_by_id(run.run_id).status == DagsterRunStatus.STARTED


async def test_postgres_rechecks_owner_and_attempt(
    session, session_factory, monkeypatch
):
    from ktc.services import crawl_run_service

    @asynccontextmanager
    async def database():
        yield session_factory

    monkeypatch.setattr(rt, "database", database)
    row = await crawl_run_service.create_run(session, job_type="harvest", source="web")
    run = native(row.id)
    row.retry_count = 2
    row.orchestrator_attempt = 3
    row.orchestrator_run_id = run.run_id
    await crawl_run_service.mark_failed(session, row.id, error="fixture")
    cutoff = row.finished_at
    owner = [run.run_id]

    async def observed():
        return [
            candidate.id
            for candidate in await monitor._terminal_rows(owner, cutoff)
            if monitor._matches(candidate, run)
        ]

    assert await observed() == [row.id]
    row.orchestrator_attempt += 1
    await session.commit()
    assert await observed() == []
    row.orchestrator_run_id = None
    await session.commit()
    assert await monitor._terminal_rows(owner, cutoff) == []
