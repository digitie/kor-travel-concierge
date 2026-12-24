"""Map·PinVi·Geo 공용 instance에 등록하는 단일 Definitions."""

import asyncio
import json
import signal
import time

from kortravelcommon.collection_sampler import mark_current_run, start_collection_sampler
from kortravelcommon.dagster import reconciliation_sensor
from kortravelcommon.dagster_diagnostics import RecoveryObservation
from kortravelcommon.dagster_retry import retry_in_op

from dagster import (
    Config,
    DagsterExecutionInterruptedError,
    DagsterRunStatus,
    DefaultSensorStatus,
    Definitions,
    Failure,
    RunRequest,
    SensorResult,
    SkipReason,
    op,
    sensor,
)
from ktc.core import ops_console
from ktc.core.config import get_settings
from ktc.dagster import runtime as rt
from ktc.dagster.runtime import active
from ktc.dagster.terminal_monitor import observe_terminal_runs
from ktc.models.collection import COLLECTION_LOADS
from ktc.services import provider_key_service
from ktc.services.scheduler_control import admitted


class CrawlConfig(Config):
    run_id: int
    retry_count: int
    attempt: int
    control_generation: int


class MaintenanceConfig(Config):
    control_generation: int


def cooperative(coro):
    async def run():
        loop = asyncio.get_running_loop()
        task = asyncio.current_task()
        old = {sig: signal.getsignal(sig) for sig in (signal.SIGTERM, signal.SIGINT)}
        for sig in old:
            loop.add_signal_handler(sig, task.cancel)
        try:
            return await coro
        finally:
            for sig, handler in old.items():
                loop.remove_signal_handler(sig)
                signal.signal(sig, handler)

    try:
        return asyncio.run(run())
    except asyncio.CancelledError:
        raise DagsterExecutionInterruptedError() from None


def _step_key(context):
    # op 하나짜리 job이라 op 이름이 step key다(동적 mapping 없음).
    try:
        return str(context.op_handle)
    except Exception:  # noqa: BLE001 - 상관 키는 관측용
        return None


async def observed(context, coro):
    """op 본문을 운영 콘솔 관측 기록 안에서 돈다 — 호출·경고 로그에 `run_id`·`step_key`가 붙는다(T-221)."""
    # 코드 서버가 이 프로세스의 부하를 재서 "수집 일정" 화면에 보인다.
    mark_current_run(context.run_id, context.job_name)
    async with ops_console.run_telemetry(run_id=context.run_id, step_key=_step_key(context)):
        return await coro


async def execute(context, config, lane):
    if (
        min(
            config.run_id,
            config.retry_count + 1,
            config.attempt + 1,
            config.control_generation + 1,
        )
        < 1
    ):
        raise Failure("유효하지 않은 claim 설정", allow_retries=False)
    async with rt.database() as factory:
        return await rt.execute_claimed(
            factory,
            row_id=config.run_id,
            lane=lane,
            retry=config.retry_count,
            attempt=config.attempt,
            generation=config.control_generation,
            native_id=context.run_id,
            instance=context.instance,
        )


@op
def interactive_run(context, config: CrawlConfig):
    return cooperative(observed(context, execute(context, config, "interactive")))


@op
def batch_run(context, config: CrawlConfig):
    return cooperative(observed(context, execute(context, config, "batch")))


# 모든 job은 op 하나라 step 자식 프로세스가 격리할 것이 없다. `executor_for`는 재시도 대기가 있는
# op(`RetryPolicy(delay=...)`)가 없으면 in-process executor를 고른다 — run 하나 = 프로세스 하나다.
# 예전 `multiprocess_executor(max_concurrent=1)`은 run worker가 location을 import한 뒤 step마다 자식
# 프로세스를 하나 더 띄워 같은 import를 반복했다(T-214). 유지보수 op의 재시도 대기는 op 안에서
# 하므로(`retry_in_op`) 종료 요청을 막지 않는다.
@rt.jobs.job()
def concierge_interactive():
    interactive_run()


@rt.jobs.job()
def concierge_batch():
    batch_run()


async def maintenance(config, kind):
    settings = get_settings()
    enabled = (
        settings.SOURCE_SCAN_ENABLED
        if kind == "scan"
        else settings.FEATURE_EXPORT_RECONCILE_ENABLED
    )
    if not enabled:
        return {"state": "disabled"}
    async with rt.database() as factory, factory() as s:
        if not await admitted(s, "dagster", config.control_generation):
            return {"state": "skipped"}
        if kind == "scan":
            from ktc.services import source_scan_service

            # sensor 판정 뒤 상태가 바뀌었거나 판정이 UNKNOWN이었으면 여기서 다시 거른다.
            if not await source_scan_service.has_scan_work(s):
                return {"state": "idle"}
            row, created = await source_scan_service.ensure_source_scan_run(
                s,
                payload={
                    "limit": settings.SOURCE_SCAN_BATCH_SIZE,
                    "default_interval_minutes": settings.SOURCE_SCAN_DEFAULT_INTERVAL_MINUTES,
                    "duplicate_backoff_minutes": settings.SOURCE_SCAN_DUPLICATE_BACKOFF_MINUTES,
                    "max_videos": settings.YOUTUBE_MAX_VIDEOS_PER_RUN,
                },
            )
            return {"created": created, "crawl_run_id": row.id if row else None}
        from ktc.services import feature_export_service

        # 오류를 흡수하는 legacy wrapper 대신 실제 실패를 Dagster에 전달한다.
        return {"changed": await feature_export_service.sync_feature_exports(s)}


# 유지보수 job은 멱등이라 같은 run 안에서 일시 오류를 짧게 다시 시도한다. 과금·비멱등
# 구간이 있는 interactive/batch op에는 적용하지 않는다(그쪽은 도메인 재시도 예산).
MAINTENANCE_RETRIES = 2
MAINTENANCE_BACKOFF_BASE_SECONDS = 30
MAINTENANCE_BACKOFF_MAX_SECONDS = 120


def is_maintenance_transient(error):
    """다시 시도하면 나아질 수 있는 유지보수 오류. geo 갱신 오류는 스스로 분류를 들고 온다."""
    from ktc.etl.admin_region_refresh import RefreshError

    if isinstance(error, RefreshError):
        return error.transient
    return rt.is_transient_error(error)


def maintenance_retry(label):
    """일시 오류만 op 안에서 기다린 뒤 같은 run에서 다시 시도한다(`retry_in_op`).

    대기를 executor(`RetryRequested(seconds_to_wait=...)`)에 맡기면 in-process executor는 op 밖
    `time.sleep`이라 그동안 종료 요청·`dagster/max_runtime`·배포 drain을 보지 않는다.
    """
    return retry_in_op(
        should_retry=is_maintenance_transient,
        max_retries=MAINTENANCE_RETRIES,
        # 전역을 호출 때 읽는다(시험이 기준 대기를 0으로 바꾼다). 유지보수 job은 location에 하나씩만
        # 도므로 run 사이 jitter가 필요 없어 key는 job 이름이다.
        delay_seconds=lambda attempt: rt.backoff_seconds(
            attempt + 1,
            key=label,
            base=MAINTENANCE_BACKOFF_BASE_SECONDS,
            cap=MAINTENANCE_BACKOFF_MAX_SECONDS,
        ),
        label=f"{label} 일시 오류",
    )


@op
@maintenance_retry("concierge_source_scan")
def source_scan(context, config: MaintenanceConfig):
    return cooperative(observed(context, maintenance(config, "scan")))


@op
@maintenance_retry("concierge_feature_exports")
def feature_exports(context, config: MaintenanceConfig):
    return cooperative(observed(context, maintenance(config, "export")))


@rt.jobs.job()
def concierge_source_scan():
    source_scan()


@rt.jobs.job()
def concierge_feature_exports():
    feature_exports()


async def refresh_maintenance(config):
    settings = get_settings()
    if not settings.ADMIN_REGION_REFRESH_ENABLED:
        return {"state": "disabled"}
    async with rt.database() as factory:
        async with factory() as session:
            if not await admitted(session, "dagster", config.control_generation):
                return {"state": "skipped"}
            await session.commit()
        from ktc.etl.admin_region_refresh import refresh_admin_regions

        return (await refresh_admin_regions(factory, settings=settings)).metadata()


@maintenance_retry("concierge_admin_region_refresh")
def refresh_attempt(context, config):
    return cooperative(observed(context, refresh_maintenance(config)))


@op
def admin_region_refresh(context, config: MaintenanceConfig):
    from ktc.etl.admin_region_refresh import RefreshError

    try:
        # 일시 오류는 `refresh_attempt`가 재시도를 요청한다(`RetryRequested`는 여기서 잡히지 않는다).
        result = refresh_attempt(context, config)
    except RefreshError as error:
        raise Failure(
            str(error), metadata=error.stats.metadata(), allow_retries=False
        ) from None
    context.add_output_metadata(result)
    return result


@rt.jobs.job()
def concierge_admin_region_refresh():
    admin_region_refresh()


JOBS = [
    concierge_interactive,
    concierge_batch,
    concierge_source_scan,
    concierge_feature_exports,
    concierge_admin_region_refresh,
]


async def pending_page(lane, after):
    async with rt.database() as factory:
        return await rt.page(factory, lane=lane, after=after)


async def exhaust(row, generation, last=None):
    async with rt.database() as factory:
        return await rt.exhaust_dispatch(factory, row, generation, last)


# 대화형 작업의 발화 지연은 최대 이 간격이다. 15초 → 30초(T-214): 2026-12-11 n150 24시간 tick
# 5,316회 중 run을 낸 것은 289회였고 그 대부분은 빈 source scan의 batch run이었다.
DISPATCH_INTERVAL_SECONDS = 30
# 유지보수 job 주기(기본 300·3600초)보다 충분히 짧으면 된다. 30초 → 60초(T-214).
MAINTENANCE_SENSOR_INTERVAL_SECONDS = 60


@sensor(
    name=rt.DISPATCH_NAME,
    jobs=JOBS[:2],
    minimum_interval_seconds=DISPATCH_INTERVAL_SECONDS,
    default_status=DefaultSensorStatus.RUNNING,
)
def concierge_dispatch(context):
    control = rt.sensor_run(rt.control_snapshot())
    if control.backend != "dagster" or not get_settings().SCHEDULER_ENABLED:
        return SkipReason("실행 backend가 Dagster가 아니거나 중지됐습니다")
    cursor = json.loads(context.cursor or "{}")
    requests = []
    deadline = time.monotonic() + 25
    lanes = list(rt.LANE_JOBS.items())
    first = cursor.get("next_lane", lanes[0][0])
    index = next((i for i, item in enumerate(lanes) if item[0] == first), 0)
    lanes = lanes[index:] + lanes[:index]
    # 한 lane의 UNKNOWN backlog가 다음 lane의 조회 기회를 영구 독점하지 않는다.
    cursor["next_lane"] = lanes[1][0]
    for lane, name in lanes:
        if time.monotonic() >= deadline:
            break
        rows = rt.sensor_run(pending_page(lane, int(cursor.get(lane, 0))))
        if not rows:
            # 빈 lane은 Dagster run storage를 묻지 않는다. 그 조회는 매번 새 PostgreSQL 연결이다
            # (dagster_postgres NullPool) — 유휴 시 tick당 2회였다(T-220). 빈 page는 keyset을 되감는다.
            cursor[lane] = 0
            continue
        if active(context, name):
            continue
        processed = 0
        for row in rows:
            if time.monotonic() >= deadline:
                break
            processed += 1
            cursor[lane] = row.id
            if row.cancel_requested:

                async def cancel(candidate=row):
                    async with rt.database() as factory:
                        return await rt.cancel_pending(
                            factory, candidate, control.generation
                        )

                rt.sensor_run(cancel())
                continue
            try:
                history = rt.history(context.instance, row, control.generation)
            except Exception as exc:  # noqa: BLE001 - UNKNOWN을 넘겨 다음 keyset 행을 처리한다
                context.log.warning(
                    "발화 metadata UNKNOWN(row=%s, %s)", row.id, type(exc).__name__
                )
                continue
            record = history[0] if history else None
            latest = record.dagster_run if record else None
            if latest and latest.status == DagsterRunStatus.CANCELED:

                async def native_cancel(candidate=row):
                    async with rt.database() as factory:
                        return await rt.cancel_pending(
                            factory, candidate, control.generation, native_cancel=True
                        )

                rt.sensor_run(native_cancel())
                continue
            if latest and latest.status == DagsterRunStatus.NOT_STARTED:
                predecessor = latest.tags.get(rt.PREDECESSOR_TAG, "")
                key = rt.run_key(row, predecessor)
                if not predecessor or latest.tags.get("dagster/run_key") != key:
                    raise RuntimeError("미제출 실행의 원래 key를 확인할 수 없습니다")
                if latest.tags.get(rt.CONTROL_TAG) != str(control.generation):
                    raise RuntimeError("미제출 실행의 전환 세대가 일치하지 않습니다")
            else:
                if latest and not latest.is_finished:
                    continue
                if len(history) >= rt.MAX_DISPATCH_RUNS:
                    rt.sensor_run(exhaust(row, control.generation, latest))
                    continue
                # claim 전에 끝난 실행(launch 실패·일시 오류) 뒤에는 곧바로 다시 띄우지
                # 않는다. 실패 횟수에 따른 backoff가 지날 때까지 이 행만 건너뛴다.
                if record is not None and time.time() < rt.finished_at(
                    record
                ) + rt.dispatch_delay(row, len(history)):
                    continue
                predecessor = latest.run_id if latest else "root"
                key = rt.run_key(row, predecessor)
            requests.append(
                RunRequest(
                    run_key=key,
                    job_name=name,
                    run_config={
                        "ops": {
                            "interactive_run"
                            if lane == "interactive"
                            else "batch_run": {
                                "config": {
                                    "run_id": row.id,
                                    "retry_count": row.retry,
                                    "attempt": row.attempt,
                                    "control_generation": control.generation,
                                }
                            }
                        }
                    },
                    tags=rt.dispatch_tags(row, control.generation, predecessor),
                )
            )
            break
        if processed == len(rows) and len(rows) < rt.PAGE_SIZE:
            cursor[lane] = 0
    return SensorResult(run_requests=requests, cursor=json.dumps(cursor))


async def scan_has_work():
    from ktc.services import source_scan_service

    async with rt.database() as factory, factory() as s:
        return await source_scan_service.has_scan_work(s)


def wants_scan(context):
    """할 일이 없으면 source scan run(과 그것이 만드는 batch run)을 띄우지 않는다.

    판정 UNKNOWN(조회 실패·5초 초과)은 띄운다 — op가 같은 판정을 다시 한다.
    """
    try:
        # tick 전체(다른 유지보수 job 발화 포함)가 느린 DB에 묶이지 않게 짧게 끊는다.
        return rt.sensor_run(asyncio.wait_for(scan_has_work(), timeout=5))
    except Exception as exc:  # noqa: BLE001 - op가 같은 판정을 다시 하므로 발화로 둔다
        context.log.warning("source scan 판정 UNKNOWN(%s)", type(exc).__name__)
        return True


async def owned_page(after):
    async with rt.database() as factory:
        return await rt.page(factory, after=after, owned=True)


async def reclaim(row, native):
    async with rt.database() as factory:
        return await rt.reconcile_one(factory, row, native)


def reconcile(context):
    after = int(context.cursor or "0")
    rows = rt.sensor_run(owned_page(after))
    recovered = 0
    processed = 0
    deadline = time.monotonic() + 25
    for row in rows:
        if time.monotonic() >= deadline:
            break
        processed += 1
        after = row.id
        try:
            native = rt.metadata(context.instance, row.owner)
        except Exception as exc:  # noqa: BLE001 - 조회 실패는 사망이 아니며 다음 page도 순회한다
            context.log.warning(
                "회수 metadata UNKNOWN(row=%s, %s)", row.id, type(exc).__name__
            )
            continue
        recovered += int(rt.sensor_run(reclaim(row, native)))
    if processed < len(rows):
        # owned_page 조회는 끝났다. 남은 페이지 행 수는 전체 잔여 실행 수가 아니다.
        scan = RecoveryObservation(scan_started=True, scan_complete=False, recovered_count=recovered)
        context.log.info(
            "소유 실행 회수 예산 소진 checked=%d pending=%d recovered=%d",
            processed, len(rows) - processed, recovered,
            extra={"recovery_scan": scan.scan_state},
        )
    elif len(rows) < rt.PAGE_SIZE:
        after = 0
    context.update_cursor(str(after))
    if deadline - time.monotonic() >= 5:  # 조회 2초씩과 공용 루프 취소 유예 1초
        observe_terminal_runs(context)
    return recovered


concierge_recovery = reconciliation_sensor(
    name="concierge_recovery", reconcile=reconcile, required_resource_keys=set()
)


@sensor(
    jobs=JOBS[2:],
    minimum_interval_seconds=MAINTENANCE_SENSOR_INTERVAL_SECONDS,
    default_status=DefaultSensorStatus.RUNNING,
)
def concierge_maintenance(context):
    control = rt.sensor_run(rt.control_snapshot())
    settings = get_settings()
    if control.backend != "dagster" or not settings.SCHEDULER_ENABLED:
        return SkipReason("실행 backend가 Dagster가 아니거나 중지됐습니다")
    previous = json.loads(context.cursor or "{}")
    idle = False
    requests = []
    now = time.time()
    for name, op_name, enabled, interval in [
        (
            "concierge_source_scan",
            "source_scan",
            settings.SOURCE_SCAN_ENABLED,
            settings.SOURCE_SCAN_INTERVAL_SECONDS,
        ),
        (
            "concierge_feature_exports",
            "feature_exports",
            settings.FEATURE_EXPORT_RECONCILE_ENABLED,
            settings.FEATURE_EXPORT_RECONCILE_INTERVAL_SECONDS,
        ),
        (
            "concierge_admin_region_refresh",
            "admin_region_refresh",
            settings.ADMIN_REGION_REFRESH_ENABLED,
            settings.ADMIN_REGION_REFRESH_INTERVAL_SECONDS,
        ),
    ]:
        if not enabled:
            continue
        last = float(previous.get(name, 0))
        if last and now - last < interval:
            continue
        # 주기가 된 job만 활성 run을 묻는다(새 PostgreSQL 연결 1회). 예전에는 60초 tick마다 세 job을
        # 모두 물었다 — 주기 300·3600·3600초라 대부분 버려지는 조회였다(T-220).
        if active(context, name):
            continue
        if name == "concierge_source_scan" and not wants_scan(context):
            # 빈 scan run과 그 뒤 batch run을 만들지 않고 다음 주기에 다시 본다. 같은 주기 안에서
            # 판정을 반복하지 않게 cursor 시각만 옮긴다.
            previous[name] = now
            idle = True
            continue
        # cursor는 sensor tick의 durable run-request 인계와 함께 저장된다. 첫 발화는 즉시다.
        key = f"{name}:{control.generation}:{int(last)}"
        requests.append(
            RunRequest(
                run_key=key,
                job_name=name,
                run_config={
                    "ops": {
                        op_name: {"config": {"control_generation": control.generation}}
                    }
                },
                tags={**rt.job_tags(name), rt.CONTROL_TAG: str(control.generation)},
            )
        )
        previous[name] = now
    # 판정을 했고 띄울 것이 없으면 tick에 이유를 남긴다(빈 SKIPPED tick과 구분).
    reason = "source scan 할 일 없음(due 대상·POI 백로그 0)" if idle and not requests else None
    return SensorResult(
        run_requests=requests, cursor=json.dumps(previous), skip_reason=reason
    )


# provider 키 암호화 key 형식을 code server 기동(정의 적재) 때 검사한다 — API(main.py)와 같이, 틀린 key는 run마다
# 늦게 실패하지 않고 여기서 `SecretKeyInvalid`로 바로 드러난다. key가 없는 것은 허용한다(저장 키를 읽는 run만 실패).
provider_key_service.credential_cipher()

# 코드 서버에서만 뜬다. 도는 실행이 없으면 DB에 연결하지 않는다.
start_collection_sampler(rt.sampler_engine, COLLECTION_LOADS)

defs = Definitions(
    jobs=JOBS, sensors=[concierge_dispatch, concierge_recovery, concierge_maintenance]
)
