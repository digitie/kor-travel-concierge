"""도메인 소유권·metadata 인계. 센서는 payload와 heavy provider를 적재하지 않는다."""

from __future__ import annotations

import asyncio
import concurrent.futures
import hashlib
import logging
import os
import threading
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, timedelta
from functools import cache

from kortravelcommon.backoff import exponential_delay
from kortravelcommon.dagster import PROJECT_TAG, RecoveryPolicy
from kortravelcommon.dagster_active import active_or_unknown
from kortravelcommon.dagster_deadline import (
    RunMetadataState,
    classify_run,
    remaining_run_seconds,
)
from kortravelcommon.dagster_jobs import JobFactory
from kortravelcommon.deadline import call_with_deadline
from kortravelcommon.provider_errors import Verdict, classify, pg_verdict
from sqlalchemy import create_engine, func, make_url, select, update
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from dagster import DagsterRunStatus, Failure, RunsFilter
from ktc.core.config import get_settings
from ktc.models import (
    CrawlRun,
    RunState,
    VideoAnalysisRunState,
    YoutubeVideoAnalysisRun,
    utcnow,
)
from ktc.services import crawl_run_service
from ktc.services.provider_key_service import is_not_loaded
from ktc.services.scheduler_control import admitted, read_control

PROJECT = "concierge"
REPOSITORY = "__repository__"
ROW_TAG = "concierge/crawl_run_id"
RETRY_TAG = "concierge/retry_count"
ATTEMPT_TAG = "concierge/attempt"
CONTROL_TAG = "concierge/control_generation"
DISPATCH_TAG = "concierge/dispatch_sensor"
PREDECESSOR_TAG = "concierge/dispatch_predecessor"
DISPATCH_NAME = "concierge_dispatch"
LANE_JOBS = {"interactive": "concierge_interactive", "batch": "concierge_batch"}
PAGE_SIZE = 10
# claim 전에 끝난 발화(launch 실패·claim 전 일시 오류)의 유한 재시도 예산.
# 실패 n회 뒤 다음 발화는 base·2^(n-1)(상한 cap)의 [1/2, 1] 구간 jitter만큼 늦춘다.
# 6회면 대기(60·120·240·480·900초)의 합이 약 15~30분이라 짧은 launch 장애는 넘기고,
# 긴 장애는 유한하게 종결한다.
MAX_DISPATCH_RUNS = 6
DISPATCH_BACKOFF_BASE_SECONDS = 60
DISPATCH_BACKOFF_MAX_SECONDS = 900
# Common `pg_verdict`의 일시 분류(연결 단절·복구 대기·직렬화 충돌·lock timeout)에 더해, 재실행해도
# 부작용이 없는 claim 전·유지보수 경로에서는 statement timeout(57014)·자원 부족(53xxx: 연결 수·
# 메모리·디스크)·시스템 I/O(58xxx)도 서버 상태라 지나가는 일시 오류다.
PRE_CLAIM_TRANSIENT_SQLSTATES = frozenset({"57014", "53", "58"})


def backoff_seconds(failures, *, key, base, cap):
    """failures회 실패 뒤 대기 시간. key가 같으면 같은 값이라 sensor tick마다 흔들리지 않는다."""
    delay = exponential_delay(base, min(max(failures - 1, 0), 16), cap=cap)
    digest = hashlib.sha256(f"{key}:{failures}".encode()).digest()
    fraction = int.from_bytes(digest[:8], "big") / 2**64
    # equal jitter: 같은 시각에 실패한 행들이 한꺼번에 다시 발화하지 않게 흩는다.
    return delay / 2 + fraction * delay / 2


def dispatch_delay(row, failures):
    return backoff_seconds(
        failures,
        key=f"{row.id}:{row.retry}:{row.attempt}",
        base=DISPATCH_BACKOFF_BASE_SECONDS,
        cap=DISPATCH_BACKOFF_MAX_SECONDS,
    )


def is_deterministic_error(exc):
    """같은 입력이면 몇 번을 다시 해도 같은 결과인 DB 오류(데이터 22·제약 23·문법/schema 42·미지원 0A).

    분류하지 못한 오류는 결정적이라 단정하지 않고 backoff 예산에 맡긴다(Common `pg_verdict`).
    """
    return pg_verdict(exc) is Verdict.DETERMINISTIC


def finished_at(record):
    """종료된 native 실행의 종료 시각(epoch 초). launch 실패도 종료 시각이 남는다."""
    if record.end_time is not None:
        return float(record.end_time)
    updated = record.update_timestamp
    if updated.tzinfo is None:
        # Dagster storage의 naive 시각은 UTC다. 실행 환경 TZ로 해석하지 않는다.
        updated = updated.replace(tzinfo=UTC)
    return updated.timestamp()


def is_transient_error(exc):
    """다시 시도하면 나아질 수 있는 오류만 True. 그 밖은 결정적 오류로 반복하지 않는다.

    HTTP·전송 계층은 Common `classify`(408·425·429·500·502·503·504, httpx 전송 예외, timeout),
    DB는 `pg_verdict`(+claim 전 전용 SQLSTATE)가 판정한다. 외부 API 키를 아직 읽지 못한 것도 DB 상태라 일시 오류다.
    """
    if is_not_loaded(exc):
        return True
    return classify(exc) is Verdict.TRANSIENT or (
        pg_verdict(exc, also_transient=PRE_CLAIM_TRANSIENT_SQLSTATES) is Verdict.TRANSIENT
    )


def location():
    return get_settings().KTC_DAGSTER_LOCATION


def active(context, name):
    """조회 실패 시 이 작업만 보류하고 다른 작업과 커서 처리는 계속한다."""
    return active_or_unknown(
        context,
        job_name=name,
        project=PROJECT,
        location_name=location,
        timeout_seconds=5,
        on_unknown=lambda error: context.log.warning(
            "활성 metadata UNKNOWN(job=%s, %s)", name, error
        ),
    )


jobs = JobFactory(
    PROJECT,
    lambda _: RecoveryPolicy(max_runtime_seconds=get_settings().KTC_DAGSTER_MAX_RUNTIME_SECONDS),
)
job_tags = jobs.tags


def _server_settings():
    settings = {"statement_timeout": "30000", "lock_timeout": "2000"}
    # 운영 콘솔(T-221, common 설계 §7.2·§13.1 #8): run worker의 DB 세션을 `pg_stat_activity`에서 run에 잇는다.
    # `run_telemetry`가 op 동안 run_id를 contextvar에 둔다(sensor loop engine에는 없다).
    from kortravelcommon.ops.context import run_id_var

    run_id = run_id_var.get()
    if run_id:
        settings["application_name"] = f"dagster-run:{run_id[:8]}"
    return settings


def _engine(*, pool_size):
    return create_async_engine(
        get_settings().DATABASE_URL,
        pool_size=pool_size,
        hide_parameters=True,  # 예외 문장에 bind 값을 싣지 않는다(운영 콘솔 ops_log, T-221)
        max_overflow=0,
        pool_pre_ping=True,
        pool_timeout=5,
        connect_args={
            "timeout": 5,
            "command_timeout": 30,
            "server_settings": _server_settings(),
        },
    )


@cache
def sampler_engine():
    """부하 측정 스레드의 동기 연결 하나. 처음 실행이 돌 때 만든다."""
    return create_engine(
        make_url(get_settings().DATABASE_URL).set(drivername="postgresql+psycopg2"),
        pool_size=1,
        max_overflow=0,
        pool_pre_ping=True,
        hide_parameters=True,
        connect_args={"connect_timeout": 5, "application_name": "concierge-collection-load"},
    )


class _SensorLoop:
    """sensor 평가용 프로세스 공용 event loop 하나와 그 loop에 묶인 engine 하나.

    sensor tick마다 `asyncio.run` + 새 engine을 만들면 DB 조회 한 번마다 새 PostgreSQL 연결
    (backend fork·SCRAM 인증·asyncpg dialect 초기화 질의 4개)을 맺고 끊는다. 2026-12-12 n150:
    dispatch(30초)·maintenance(60초)·recovery(60초) tick이 시간당 약 500회 연결했다(T-220).
    sensor는 code server(grpc) 프로세스의 thread에서 평가되므로, 처음 쓰일 때 daemon thread에서
    loop를 하나 띄우고 모든 sensor coroutine을 그 loop에 제출한다. asyncpg 연결은 만든 loop에만
    쓸 수 있는데, 이 engine은 이 loop에서만 쓰이므로 pool을 tick 사이에 재사용해도 안전하다.
    run worker(op)는 이 loop를 쓰지 않는다 — 처음 쓰일 때만 띄우므로 import만으로는 thread가 없다.

    **sensor coroutine은 절대 loop를 막으면 안 된다**(동기 I/O·`time.sleep`·CPU 긴 계산 금지). loop
    하나를 dispatch·유지보수·회수 sensor가 함께 쓰므로 한 coroutine이 막으면 모든 sensor가 같이 멈춘다.
    방어선: `sensor_run`은 `SENSOR_CALL_TIMEOUT_SECONDS` 뒤 coroutine을 취소하고 TimeoutError를 내며,
    취소마저 듣지 않는(막힌) loop나 죽은 loop thread(SystemExit 등)는 버리고 다음 호출에서 새로 띄운다.
    버린 loop의 pool 연결은 프로세스가 끝나거나 서버가 끊을 때 회수된다.
    """

    def __init__(self):
        self._lock = threading.Lock()
        self._pid = None
        self._loop = None
        self._thread = None
        self._factory = None

    def _healthy(self):
        return (
            self._loop is not None
            and self._pid == os.getpid()
            and self._thread is not None
            and self._thread.is_alive()
            and not self._loop.is_closed()
        )

    def loop(self):
        with self._lock:
            # fork된 자식은 부모의 loop thread를 물려받지 못한다. thread가 죽었으면(coroutine의
            # SystemExit·KeyboardInterrupt가 run_forever를 끝냄) 이후 제출은 영영 끝나지 않는다.
            # 둘 다 자기 loop를 새로 띄운다.
            if not self._healthy():
                loop = asyncio.new_event_loop()
                thread = threading.Thread(
                    target=loop.run_forever, name="ktc-sensor-db", daemon=True
                )
                thread.start()
                self._loop, self._thread, self._pid = loop, thread, os.getpid()
                self._factory = None
            return self._loop

    def abandon(self, loop):
        """취소에도 응답하지 않는 loop를 버린다. 다음 `loop()` 호출이 새 loop를 띄운다."""
        with self._lock:
            if self._loop is loop:
                self._loop = self._thread = self._factory = None

    def owns_current_loop(self):
        try:
            current = asyncio.get_running_loop()
        except RuntimeError:
            return False
        return current is self._loop and self._pid == os.getpid()

    def factory(self):
        # loop thread 안에서만 불린다(owns_current_loop). 동시 sensor coroutine도 같은 thread다.
        if self._factory is None:
            # sensor 세 개가 동시에 한 연결씩 쓰는 정도다. 유휴 연결은 pool_size까지만 남는다.
            self._factory = async_sessionmaker(
                _engine(pool_size=3), expire_on_commit=False
            )
        return self._factory


_sensor_loop = _SensorLoop()


# Dagster sensor RPC 기본 timeout(60초)보다 짧게 끊어 tick이 오류로 끝나고 다음 tick이 돌게 한다.
SENSOR_CALL_TIMEOUT_SECONDS = 45
# 취소를 요청한 뒤 coroutine이 끝나기를 기다리는 시간. 넘기면 loop가 막힌 것으로 보고 버린다.
SENSOR_CANCEL_GRACE_SECONDS = 1


def sensor_run(coro, *, timeout=None):
    """sensor tick의 coroutine 하나를 공용 sensor loop에서 실행한다(`asyncio.run` 대체).

    `timeout`(기본 `SENSOR_CALL_TIMEOUT_SECONDS`)을 넘기면 coroutine을 취소하고 TimeoutError를 낸다.
    """
    loop = _sensor_loop.loop()
    future = asyncio.run_coroutine_threadsafe(coro, loop)
    limit = SENSOR_CALL_TIMEOUT_SECONDS if timeout is None else timeout
    # `future.result(timeout)`의 TimeoutError는 coroutine 자신이 낸 TimeoutError(`asyncio.wait_for`)와
    # 같은 class라 구분할 수 없다. 완료 여부로 판정한다.
    done, _ = concurrent.futures.wait([future], timeout=limit)
    if not done:
        # concurrent future 취소가 loop의 task 취소로 전달된다(await 지점에서 CancelledError).
        future.cancel()
        # 취소 표시는 즉시 끝나므로 loop가 실제로 도는지는 빈 coroutine으로 따로 확인한다.
        probe = asyncio.run_coroutine_threadsafe(asyncio.sleep(0), loop)
        done, _ = concurrent.futures.wait([probe], timeout=SENSOR_CANCEL_GRACE_SECONDS)
        if not done:
            # loop가 응답하지 않는다 — 누군가 loop를 막고 있다. 다른 sensor까지 묶이지 않게 버린다.
            probe.cancel()
            _sensor_loop.abandon(loop)
        raise TimeoutError(f"sensor DB 호출이 {limit}초를 넘었습니다")
    return future.result()


@asynccontextmanager
async def database():
    if _sensor_loop.owns_current_loop():
        # sensor loop의 공용 pool이다. tick이 끝나도 연결을 닫지 않는다.
        yield _sensor_loop.factory()
        return
    # execution advisory connection·handler·watcher를 수용한다. 루프 간 pool 재사용 금지.
    engine = _engine(pool_size=4)
    try:
        yield async_sessionmaker(engine, expire_on_commit=False)
    finally:
        await engine.dispose()


@dataclass(frozen=True)
class Lease:
    id: int
    lane: str
    retry: int
    attempt: int
    owner: str | None
    state: str
    heartbeat: object
    started: object
    updated: object
    cancel_requested: bool = False


def lease(row):
    return Lease(
        row.id,
        row.lane,
        row.retry_count,
        row.orchestrator_attempt,
        row.orchestrator_run_id,
        row.state,
        row.heartbeat_at,
        row.started_at,
        row.orchestrator_claimed_at or row.created_at,
        row.cancel_requested,
    )


async def page(factory, *, after=0, lane=None, owned=False):
    async with factory() as s:
        stmt = select(CrawlRun).where(CrawlRun.id > after)
        if owned:
            stmt = stmt.where(
                CrawlRun.orchestrator_run_id.is_not(None),
                CrawlRun.state.in_([RunState.PENDING, RunState.RUNNING]),
            )
        else:
            stmt = stmt.where(
                CrawlRun.state == RunState.PENDING,
                CrawlRun.orchestrator_run_id.is_(None),
                CrawlRun.lane == lane,
            )
        # 큰 payload는 sensor에 필요 없다. row 필드만 읽는다.
        from sqlalchemy.orm import load_only

        stmt = stmt.options(
            load_only(
                CrawlRun.id,
                CrawlRun.lane,
                CrawlRun.retry_count,
                CrawlRun.orchestrator_attempt,
                CrawlRun.orchestrator_run_id,
                CrawlRun.state,
                CrawlRun.heartbeat_at,
                CrawlRun.started_at,
                CrawlRun.orchestrator_claimed_at,
                CrawlRun.created_at,
                CrawlRun.cancel_requested,
            )
        )
        rows = list(
            (await s.scalars(stmt.order_by(CrawlRun.id).limit(PAGE_SIZE))).all()
        )
        return [lease(row) for row in rows]


def owned_native(run, job_name):
    if run.job_name != job_name or run.tags.get(PROJECT_TAG) != PROJECT:
        return False
    origin = run.remote_job_origin
    if origin:
        return (
            origin.repository_origin.code_location_origin.location_name == location()
            and origin.repository_origin.repository_name == REPOSITORY
            and origin.job_name == job_name
        )
    return run.tags.get("dagster/code_location") == location()


def metadata(instance, owner):
    return call_with_deadline(lambda: instance.get_run_by_id(owner), timeout_seconds=5)


def history(instance, row, generation):
    tags = {
        PROJECT_TAG: PROJECT,
        "dagster/code_location": location(),
        ROW_TAG: str(row.id),
        RETRY_TAG: str(row.retry),
        ATTEMPT_TAG: str(row.attempt),
        DISPATCH_TAG: DISPATCH_NAME,
        CONTROL_TAG: str(generation),
    }
    # 최신순 run record. 종료 시각이 있어야 claim 전 실패 뒤 backoff를 계산한다.
    records = call_with_deadline(
        lambda: instance.get_run_records(
            filters=RunsFilter(job_name=LANE_JOBS[row.lane], tags=tags),
            limit=MAX_DISPATCH_RUNS,
        ),
        timeout_seconds=5,
    )
    if any(
        not owned_native(record.dagster_run, LANE_JOBS[row.lane]) for record in records
    ):
        raise RuntimeError("Dagster 실행 identity가 일치하지 않습니다")
    return records


def run_key(row, predecessor):
    return f"concierge:{row.id}:{row.retry}:{row.attempt}:{predecessor}"


def dispatch_tags(row, generation, predecessor):
    return {
        **job_tags(LANE_JOBS[row.lane]),
        "dagster/code_location": location(),
        ROW_TAG: str(row.id),
        RETRY_TAG: str(row.retry),
        ATTEMPT_TAG: str(row.attempt),
        CONTROL_TAG: str(generation),
        DISPATCH_TAG: DISPATCH_NAME,
        PREDECESSOR_TAG: predecessor,
    }


async def claim(factory, row_id, lane, retry, attempt, generation, native_id):
    async with factory() as s:
        if not await admitted(s, "dagster", generation):
            return None
        row = await s.scalar(
            select(CrawlRun)
            .where(
                CrawlRun.id == row_id,
                CrawlRun.lane == lane,
                CrawlRun.state == RunState.PENDING,
                CrawlRun.retry_count == retry,
                CrawlRun.orchestrator_attempt == attempt,
                CrawlRun.orchestrator_run_id.is_(None),
                CrawlRun.cancel_requested.is_(False),
            )
            .with_for_update(skip_locked=True)
        )
        if row is None:
            return None
        row.orchestrator_run_id = native_id
        row.orchestrator_claimed_at = utcnow()
        row.state = RunState.RUNNING
        row.started_at = row.heartbeat_at = utcnow()
        await crawl_run_service.append_status_log(
            s, row.id, "Dagster 실행자가 작업을 시작했습니다.", progress=0.05
        )
        await s.refresh(row)
        return row


async def reset_analysis(s, row, *, cancelled=False):
    await s.execute(
        update(YoutubeVideoAnalysisRun)
        .where(
            YoutubeVideoAnalysisRun.owner_crawl_run_id == row.id,
            YoutubeVideoAnalysisRun.owner_retry_count == row.retry_count,
            YoutubeVideoAnalysisRun.state == VideoAnalysisRunState.RUNNING,
        )
        .values(
            state=VideoAnalysisRunState.FAILED
            if cancelled
            else VideoAnalysisRunState.PENDING,
            started_at=None,
            finished_at=None,
            owner_crawl_run_id=None,
            owner_retry_count=None,
            claim_token=None,
            last_error="dagster_cancelled" if cancelled else "dagster_worker_recovery",
        )
    )


async def reconcile_one(factory, before, native):
    settings = get_settings()
    now = utcnow()
    if native is not None and not owned_native(native, LANE_JOBS[before.lane]):
        raise RuntimeError("다른 코드 위치의 실행은 회수하지 않습니다")
    state = classify_run(native)
    if state is RunMetadataState.ACTIVE:
        return False
    if state is RunMetadataState.MISSING:
        anchor = before.started or before.updated
        if anchor is None or now - anchor < timedelta(
            seconds=settings.KTC_DAGSTER_MISSING_GRACE_SECONDS
        ):
            return False
    async with factory() as s:
        await s.execute(select(func.pg_advisory_xact_lock_shared(1960030)))
        row = await s.scalar(
            select(CrawlRun)
            .where(
                CrawlRun.id == before.id,
                CrawlRun.orchestrator_run_id == before.owner,
                CrawlRun.orchestrator_attempt == before.attempt,
                CrawlRun.retry_count == before.retry,
                CrawlRun.state == before.state,
                CrawlRun.heartbeat_at == before.heartbeat,
            )
            .with_for_update(skip_locked=True)
        )
        if row is None:
            return False
        # 예전 handler의 물리 execution lease가 남으면 외부 부작용을 반복하지 않는다.
        acquired = await s.scalar(
            select(
                func.pg_try_advisory_xact_lock(
                    func.hashtextextended(
                        crawl_run_service.crawl_run_execution_lock_name(row.id), 0
                    )
                )
            )
        )
        if not acquired:
            return False
        cancelled = row.cancel_requested or (
            native is not None and native.status == DagsterRunStatus.CANCELED
        )
        if not cancelled and row.state == RunState.RUNNING:
            heartbeat = row.heartbeat_at or row.started_at
            if heartbeat and now - heartbeat < timedelta(
                seconds=settings.SCHEDULER_STALE_THRESHOLD_SECONDS
            ):
                return False
        await reset_analysis(s, row, cancelled=cancelled)
        if cancelled:
            await crawl_run_service.mark_cancelled(s, row.id)
        elif (
            native is not None
            and native.status == DagsterRunStatus.SUCCESS
            and row.state == RunState.RUNNING
        ):
            await crawl_run_service.mark_failed(
                s,
                row.id,
                error="Dagster 성공 뒤 도메인 결과가 없어 운영 확인이 필요합니다",
            )
        elif (
            row.state == RunState.RUNNING
            and row.retry_count >= settings.SCHEDULER_MAX_RETRIES
        ):
            await crawl_run_service.mark_failed(
                s, row.id, error="Dagster 중단 복구 재시도 한도 초과"
            )
        else:
            if row.state == RunState.RUNNING:
                row.retry_count += 1
            row.orchestrator_attempt += 1
            row.orchestrator_run_id = None
            await crawl_run_service.requeue_interrupted(s, row)
        return True


async def exhaust_dispatch(factory, before, generation, last=None):
    # 원인은 Dagster run에 남는다. 운영자가 바로 찾도록 마지막 run을 함께 적는다.
    detail = f", 마지막 run {last.run_id[:8]} {last.status.value}" if last else ""
    return await fail_unclaimed(
        factory,
        before.id,
        before.retry,
        before.attempt,
        generation,
        f"claim 이전 Dagster 발화 실패 한도 초과({MAX_DISPATCH_RUNS}회{detail})",
    )


async def fail_unclaimed(factory, row_id, retry, attempt, generation, error):
    """아직 claim되지 않은 같은 attempt만 실패로 종결한다(늦은 발화는 건드리지 않는다)."""
    async with factory() as s:
        if not await admitted(s, "dagster", generation):
            return False
        row = await s.scalar(
            select(CrawlRun)
            .where(
                CrawlRun.id == row_id,
                CrawlRun.state == RunState.PENDING,
                CrawlRun.retry_count == retry,
                CrawlRun.orchestrator_attempt == attempt,
                CrawlRun.orchestrator_run_id.is_(None),
            )
            .with_for_update(skip_locked=True)
        )
        if row is None:
            return False
        if not await s.scalar(
            select(
                func.pg_try_advisory_xact_lock(
                    func.hashtextextended(
                        crawl_run_service.crawl_run_execution_lock_name(row.id), 0
                    )
                )
            )
        ):
            return False
        await crawl_run_service.mark_failed(s, row.id, error=error)
        return True


def native_runtime_expired(instance, native):
    # monitor는 CANCELING 뒤 FAILURE를 기록하므로 종료 순간 status만으로
    # 명시적 취소와 timeout을 구분할 수 없다. 실제 시작 시각·tag로 판별한다.
    record = call_with_deadline(
        lambda: instance.get_run_record_by_id(native.run_id), timeout_seconds=5
    )
    if record is None or record.start_time is None:
        raise RuntimeError("native 시작 시각을 확인하지 못했습니다")
    cap = int(native.tags["dagster/max_runtime"])
    if not 0 < cap <= 86400:
        raise ValueError("native 시간 상한이 올바르지 않습니다")
    remaining = remaining_run_seconds(cap, elapsed_seconds=utcnow().timestamp() - record.start_time)
    return remaining <= 0


async def finish_interrupt(factory, row, native, *, timed_out=False):
    # native 조회는 호출자가 transaction 밖에서 완료한다. UNKNOWN은 연결을 보존한다.
    if native is None or not owned_native(native, LANE_JOBS[row.lane]):
        return
    async with factory() as s:
        current = await s.scalar(
            select(CrawlRun)
            .where(
                CrawlRun.id == row.id,
                CrawlRun.orchestrator_run_id == row.orchestrator_run_id,
                CrawlRun.orchestrator_attempt == row.orchestrator_attempt,
            )
            .with_for_update()
        )
        if current is None or current.state not in (RunState.PENDING, RunState.RUNNING):
            return
        if timed_out:
            # 정리 완료 뒤에도 lease를 유지해 terminal/stale/물리 실행 lock을
            # 확인하는 공용 recovery가 유한 재시도 예산을 소모하게 한다.
            return
        cancel = current.cancel_requested or native.status in (
            DagsterRunStatus.CANCELING,
            DagsterRunStatus.CANCELED,
        )
        if cancel:
            await reset_analysis(s, current, cancelled=True)
            await crawl_run_service.mark_cancelled(s, current.id)
        elif (
            native.status == DagsterRunStatus.STARTED
            and current.state in (RunState.PENDING, RunState.RUNNING)
        ):
            await reset_analysis(s, current, cancelled=False)
            current.orchestrator_run_id = None
            current.orchestrator_attempt += 1
            await crawl_run_service.requeue_interrupted(s, current)


async def execute_claimed(
    factory,
    *,
    row_id,
    lane,
    retry,
    attempt,
    generation,
    native_id,
    instance,
    handlers=None,
):
    from ktc.jobs.execution import execute_run, worker_memory_mb

    if worker_memory_mb() >= get_settings().SCHEDULER_MEMORY_HIGH_WATER_MB:
        # 일시 상태다. 행은 pending으로 남고 발화 sensor가 backoff 뒤 다시 발화한다.
        raise Failure(
            "메모리 high-water: 새 작업 claim을 보류했습니다", allow_retries=False
        )
    try:
        row = await claim(factory, row_id, lane, retry, attempt, generation, native_id)
    except Exception as exc:
        kind = type(exc).__name__
        if is_transient_error(exc) or not is_deterministic_error(exc):
            raise Failure(
                f"claim 전 오류({kind}): 발화 sensor가 backoff 뒤 다시 시도합니다",
                allow_retries=False,
            ) from exc
        # 데이터·제약·schema 같은 결정적 오류는 남은 발화 예산을 쓰며 반복해도 같은 결과다. 즉시 종결한다.
        # 종결 저장마저 실패하면 행은 pending으로 남고 sensor의 유한 예산이 처리한다.
        try:
            await fail_unclaimed(
                factory,
                row_id,
                retry,
                attempt,
                generation,
                f"claim 전 결정적 오류({kind}): 재시도하지 않습니다",
            )
        except Exception as mark_error:  # noqa: BLE001 - 원래 오류를 우선 전달한다
            logging.getLogger(__name__).warning(
                "claim 전 결정적 오류 종결 실패(row=%s, %s)",
                row_id,
                type(mark_error).__name__,
            )
        raise Failure(
            f"claim 전 결정적 오류({kind}): 재시도하지 않습니다", allow_retries=False
        ) from exc
    if row is None:
        return {"state": "skipped", "crawl_run_id": row_id}
    try:
        await execute_run(factory, row, handlers=handlers)
    except asyncio.CancelledError:
        try:
            native = metadata(instance, native_id)
            if native is not None:
                timed_out = native_runtime_expired(instance, native)
                await finish_interrupt(factory, row, native, timed_out=timed_out)
        except Exception as exc:  # noqa: BLE001 - 종료 중 UNKNOWN은 다음 회수가 소유한다
            logging.getLogger(__name__).warning(
                "종료 인계 확인 실패(%s): lease 보존", type(exc).__name__
            )
        raise
    async with factory() as s:
        current = await s.scalar(
            select(CrawlRun).where(CrawlRun.id == row.id).with_for_update()
        )
        if current is None or current.orchestrator_run_id != native_id:
            raise Failure(
                "작업 소유권이 변경되어 현재 결과를 종결하지 않습니다",
                allow_retries=False,
            )
        if current.state == RunState.DONE:
            return {"state": "done", "crawl_run_id": row.id}
        if current.state == RunState.PENDING:
            current.orchestrator_run_id = None
            current.orchestrator_attempt += 1
            await s.commit()
            raise Failure(
                "DB 재투입: 다음 도메인 attempt에서 재개합니다", allow_retries=False
            )
        raise Failure(
            f"도메인 작업 {current.state}: 작업 화면에서 상세·재시작을 확인하세요",
            allow_retries=False,
        )


async def control_snapshot():
    async with database() as factory, factory() as s:
        return await read_control(s)


async def cancel_pending(factory, before, generation, *, native_cancel=False):
    async with factory() as s:
        if not await admitted(s, "dagster", generation):
            return False
        row = await s.scalar(
            select(CrawlRun)
            .where(
                CrawlRun.id == before.id,
                CrawlRun.state == RunState.PENDING,
                CrawlRun.retry_count == before.retry,
                CrawlRun.orchestrator_attempt == before.attempt,
                CrawlRun.orchestrator_run_id.is_(None),
                True if native_cancel else CrawlRun.cancel_requested.is_(True),
            )
            .with_for_update(skip_locked=True)
        )
        if row is None:
            return False
        await crawl_run_service.mark_cancelled(s, row.id)
        return True
