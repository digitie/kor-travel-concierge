"""claim된 crawl_runs 작업 1건의 실행 코어(lease·heartbeat·취소·DB 일시 오류 재투입).

호출자는 Dagster run worker(`ktc.dagster.runtime.execute_claimed`) 하나뿐이다. claim은
`runtime.claim`이 `orchestrator_run_id`(native run id)를 기록하며 하고, 이 모듈은 그 소유권
(`orchestrator_run_id`·`retry_count`)이 그대로일 때만 상태를 쓴다. Dagster에는 의존하지 않는다.
옛 APScheduler 실행자(`scheduler/worker.py`)에서 옮겼다(ADR-13 퇴역, ADR-48).
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Mapping
from contextlib import asynccontextmanager
from contextvars import ContextVar
from pathlib import Path

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ktc.core.config import get_settings
from ktc.core.db_retry import (
    is_transient_database_error,
    retry_database,
    retry_delay,
    transient_root,
)
from ktc.jobs.handlers import DEFAULT_HANDLERS, JobHandler, _is_quota_deferred
from ktc.models import (
    CrawlRun,
    VideoAnalysisRunState,
    YoutubeVideoAnalysisRun,
    utcnow,
)
from ktc.services import crawl_run_service

logger = logging.getLogger(__name__)


def worker_memory_mb() -> float:
    """제한된 Docker cgroup의 익명 메모리, 그 밖에서는 실행자 RSS를 읽는다."""
    try:
        root = Path("/sys/fs/cgroup")
        if (root / "memory.max").read_text().strip() != "max":
            entries = dict(
                line.split() for line in (root / "memory.stat").read_text().splitlines()
            )
            return int(entries["anon"]) / (1024 * 1024)
    except (OSError, ValueError, KeyError):
        pass
    try:
        for line in Path("/proc/self/status").read_text().splitlines():
            if line.startswith("VmRSS:"):
                return int(line.split()[1]) / 1024
    except (OSError, ValueError):
        pass
    return 0.0


_execution_owner: ContextVar[str | None] = ContextVar("crawl_native_owner", default=None)


async def _lock_owned_crawl_run_attempt(
    session: AsyncSession,
    *,
    run_id: int,
    retry_count: int,
) -> CrawlRun | None:
    """현재 running retry generation만 잠가 이전 attempt의 상태 덮어쓰기를 막는다."""
    return (
        await session.execute(
            select(CrawlRun)
            .where(
                CrawlRun.id == run_id,
                CrawlRun.state == "running",
                CrawlRun.retry_count == retry_count,
                CrawlRun.orchestrator_run_id == _execution_owner.get(),
            )
            .with_for_update()
            .execution_options(populate_existing=True, autoflush=False)
        )
    ).scalar_one_or_none()


async def _requeue_database_retry(session_factory, run: CrawlRun) -> None:
    """DB 일시 오류 뒤 현재 attempt를 retry_count를 올려 재투입한다(소유권 확인 뒤)."""
    async with session_factory() as session:
        owned_run = await _lock_owned_crawl_run_attempt(
            session, run_id=run.id, retry_count=int(run.retry_count)
        )
        if owned_run is None:
            await session.rollback()
        else:
            if not owned_run.cancel_requested:
                # parent를 재claim하기 전에 이전 attempt가 소유한 분석 lease도 회수한다.
                # retry_count는 유지하므로 이를 놓치면 child가 running으로 남아 건너뛰어진다.
                await session.execute(
                    update(YoutubeVideoAnalysisRun)
                    .where(
                        YoutubeVideoAnalysisRun.owner_crawl_run_id == run.id,
                        YoutubeVideoAnalysisRun.owner_retry_count == int(run.retry_count),
                        YoutubeVideoAnalysisRun.state == VideoAnalysisRunState.RUNNING,
                    )
                    .values(
                        state=VideoAnalysisRunState.PENDING,
                        started_at=None, finished_at=None,
                        owner_crawl_run_id=None, owner_retry_count=None, claim_token=None,
                        last_error="database_retry: DB 일시 오류 뒤 재실행 대기",
                    )
                )
            if not owned_run.cancel_requested:
                owned_run.retry_count += 1
            await crawl_run_service.requeue_interrupted(
                session, owned_run, database_retry=True,
            )


async def _run_handler_with_session(
    session_factory: async_sessionmaker[AsyncSession],
    run: CrawlRun,
    handler: JobHandler,
) -> None:
    """handler를 자체 세션에서 실행하고 완료 상태까지 기록한다(취소 가능한 실행 단위)."""
    async with session_factory() as session:
        expected_retry_count = int(run.retry_count)
        owned_run = await _lock_owned_crawl_run_attempt(
            session,
            run_id=run.id,
            retry_count=expected_retry_count,
        )
        if owned_run is None:
            await session.rollback()
            return
        await crawl_run_service.append_status_log(
            session, run.id, "작업 실행 환경을 준비 중입니다.", progress=0.1
        )
        fresh_run = await crawl_run_service.get_run(session, run.id)
        if fresh_run is None:
            raise RuntimeError(f"claim된 작업을 다시 조회할 수 없음: {run.id}")
        result = await handler(session, fresh_run)
        # analysis claim token을 잃은 이전 attempt는 최신 generation의 parent 상태도
        # DONE/FAILED로 덮지 않고 조용히 종료한다.
        if result.get("ownership_lost") is True:
            await session.rollback()
            return
        # 쿼터 보류 등 비-성공 종료는 "완료"로 덮어쓰지 않고 경고로 명시한다(사용자 오해 방지).
        if _is_quota_deferred(result):
            owned_run = await _lock_owned_crawl_run_attempt(
                session,
                run_id=run.id,
                retry_count=expected_retry_count,
            )
            if owned_run is None:
                await session.rollback()
                return
            await crawl_run_service.mark_done(
                session,
                run.id,
                result=result,
                final_message="일일 쿼터로 POI 추출을 보류했습니다(추후 재처리)."
                + (
                    f" 받아쓰지 못한 영상 {len(result['postponed_video_ids'])}개가 남았습니다."
                    if result.get("postponed_video_ids") else ""
                ),
                final_level="warning",
            )
        else:
            owned_run = await _lock_owned_crawl_run_attempt(
                session,
                run_id=run.id,
                retry_count=expected_retry_count,
            )
            if owned_run is None:
                await session.rollback()
                return
            await crawl_run_service.append_status_log(
                session, run.id, "수집 결과를 정리 중입니다.", progress=0.9
            )
            owned_run = await _lock_owned_crawl_run_attempt(
                session,
                run_id=run.id,
                retry_count=expected_retry_count,
            )
            if owned_run is None:
                await session.rollback()
                return
            # 이 행을 잠근 채 다음 작업을 만들고 완료로 바꾸는 것까지 한 번에 저장한다.
            next_payload = result.pop("next_payload", None)
            left = len(result.get("postponed_video_ids") or [])
            if next_payload and owned_run.cancel_requested:
                result["postponed_reason"] = "중지 요청을 받았습니다"
            elif next_payload:
                following = await crawl_run_service.create_run(
                    session,
                    job_type=owned_run.job_type,
                    source=owned_run.source,
                    payload=next_payload,
                    commit=False,
                )
                result["next_run_id"] = following.id
            closing = {}
            if result.get("postponed_reason"):
                closing = {
                    "final_message": f"영상 {left}개를 받아쓰지 못하고 멈췄습니다. "
                    f"{result['postponed_reason']}. 나중에 다시 처리하세요.",
                    "final_level": "warning",
                }
            elif next_payload:
                closing = {
                    "final_message": f"받아쓰지 못한 영상 {left}개를 다음 작업 "
                    f"#{result['next_run_id']}에 맡기고 마쳤습니다."
                }
            if failed := result.get("failed_videos"):
                # 실패한 영상이 있으면 성공으로만 보이지 않게 수를 남긴다.
                closing = {
                    "final_message": f"{closing.get('final_message') or '작업을 마쳤습니다.'} "
                    f"처리하지 못한 영상이 {failed}개 있습니다. 까닭은 작업 로그에 있습니다.",
                    "final_level": "warning",
                }
            await crawl_run_service.mark_done(session, run.id, result=result, **closing)


async def _heartbeat_and_cancel_watch(
    session_factory: async_sessionmaker[AsyncSession],
    run_id: int,
    *,
    retry_count: int,
    interval_seconds: float,
    on_cancel: Callable[[], None],
) -> None:
    """heartbeat를 주기 갱신하고 `cancel_requested` 신호를 폴링해 작업을 협조적 취소한다."""
    while True:
        await asyncio.sleep(interval_seconds)
        try:
            async with session_factory() as session:
                owned_run = await _lock_owned_crawl_run_attempt(
                    session,
                    run_id=run_id,
                    retry_count=retry_count,
                )
                if owned_run is None:
                    await session.rollback()
                    on_cancel()
                    return
                owned_run.heartbeat_at = utcnow()
                cancel_requested = bool(owned_run.cancel_requested)
                await session.commit()
                if cancel_requested:
                    on_cancel()
                    return
        except Exception as exc:  # pragma: no cover - DB 상태에 따라 메시지가 달라진다.
            logger.warning(
                "crawl_run heartbeat 갱신 실패(run_id=%s, %s)", run_id, type(exc).__name__
            )


@asynccontextmanager
async def _hold_crawl_run_execution_lock(
    session_factory: async_sessionmaker[AsyncSession], run_id: int
):
    """작업 handler가 끝날 때까지 삭제와 공유하는 session advisory lock을 보유한다."""
    lock_name = crawl_run_service.crawl_run_execution_lock_name(run_id)
    async with session_factory() as lock_session:
        # session.commit()은 연결을 풀에 반환한다. session advisory lock은 같은
        # 물리 연결로 해제해야 하므로 handler 동안 전용 연결을 실제로 보유한다.
        async with lock_session.bind.connect() as connection:
            await connection.execute(
                select(func.pg_advisory_lock(func.hashtextextended(lock_name, 0)))
            )
            await connection.commit()
            try:
                yield
            finally:
                async def release() -> None:
                    await connection.execute(
                        select(func.pg_advisory_unlock(func.hashtextextended(lock_name, 0)))
                    )
                    await connection.commit()

                try:
                    await asyncio.wait_for(release(), timeout=5)
                except Exception as exc:
                    # 잠금 해제를 못한 연결을 pool에 재사용하지 않는다.
                    await connection.invalidate()
                    logger.warning(
                        "실행 잠금 연결 정리(run_id=%s, %s)", run_id, type(exc).__name__
                    )


async def execute_run(
    session_factory: async_sessionmaker[AsyncSession],
    run: CrawlRun,
    *,
    handlers: Mapping[str, JobHandler] | None = None,
    heartbeat_interval_seconds: float | None = None,
) -> None:
    """작업 실행과 삭제의 경합을 lease로 보호한다.

    `run`은 Dagster가 claim해 `orchestrator_run_id`가 기록된 행이어야 한다. 소유자 없는
    실행(옛 legacy claim)은 소유권 fence가 `IS NULL`로 풀려 다른 attempt를 덮을 수 있어 거부한다.
    """
    if not run.orchestrator_run_id:
        raise ValueError(f"소유자(orchestrator_run_id) 없는 작업은 실행하지 않는다: {run.id}")
    owner_token = _execution_owner.set(run.orchestrator_run_id)
    try:
        async with _hold_crawl_run_execution_lock(session_factory, run.id):
            await _execute_run_locked(
                session_factory,
                run,
                handlers=handlers,
                heartbeat_interval_seconds=heartbeat_interval_seconds,
            )
    except Exception as exc:
        if not is_transient_database_error(exc):
            raise
        # 연결 자체를 잃어 재투입 저장까지 실패한 경우 lease를 남긴다.
        # Dagster 회수(`runtime.reconcile_one`)가 횟수 제한과 소유권 확인을 적용한다.
        logger.warning(
            "작업 DB 상태 저장 실패(run_id=%s, %s): heartbeat 복구를 기다립니다.",
            run.id, type(exc).__name__,
        )
    finally:
        _execution_owner.reset(owner_token)


async def _execute_run_locked(
    session_factory: async_sessionmaker[AsyncSession],
    run: CrawlRun,
    *,
    handlers: Mapping[str, JobHandler] | None = None,
    heartbeat_interval_seconds: float | None = None,
) -> None:
    """claim된 작업 1건을 실행하고 완료/실패/취소 상태를 기록한다.

    handler는 별도 task로 실행하고, heartbeat watcher가 `cancel_requested`를 폴링해
    중지 요청 시 handler task를 취소한다. 협조적 취소는 `failed`가 아니라 `cancelled`로
    마감한다.
    """
    handler = (handlers or DEFAULT_HANDLERS).get(run.job_type)
    if handler is None:
        async with session_factory() as session:
            owned = await _lock_owned_crawl_run_attempt(session, run_id=run.id, retry_count=int(run.retry_count))
            if owned is not None:
                await crawl_run_service.mark_failed(
                    session, run.id, error=f"지원하지 않는 job_type: {run.job_type}"
                )
        return

    settings = get_settings()
    heartbeat_interval = (
        heartbeat_interval_seconds
        if heartbeat_interval_seconds is not None
        else settings.SCHEDULER_HEARTBEAT_INTERVAL_SECONDS
    )

    handler_task = asyncio.create_task(
        _run_handler_with_session(session_factory, run, handler)
    )
    cancel_state = {"requested": False}

    def _request_handler_cancel() -> None:
        cancel_state["requested"] = True
        handler_task.cancel()

    watch_task = asyncio.create_task(
        _heartbeat_and_cancel_watch(
            session_factory,
            run.id,
            retry_count=int(run.retry_count),
            interval_seconds=heartbeat_interval,
            on_cancel=_request_handler_cancel,
        )
    )
    try:
        try:
            await handler_task
        except Exception as exc:
            if not is_transient_database_error(exc):
                raise
            if int(run.retry_count) >= settings.SCHEDULER_MAX_RETRIES:
                raise
            delay = retry_delay(int(run.retry_count) + 1)
            logger.warning(
                "작업 DB 일시 오류(run_id=%s, %s): %s초 뒤 대기열에 재투입합니다.",
                run.id, type(exc).__name__, delay,
            )
            # watcher가 사용자 중지 시 백오프도 취소하도록 현재 task를 교체한다.
            handler_task = asyncio.create_task(asyncio.sleep(delay))
            await handler_task
            await retry_database(
                lambda: _requeue_database_retry(session_factory, run),
                context="작업 재투입",
                max_retries=settings.SCHEDULER_MAX_RETRIES,
            )
    except asyncio.CancelledError:
        if cancel_state["requested"]:
            async with session_factory() as session:
                owned_run = await _lock_owned_crawl_run_attempt(
                    session,
                    run_id=run.id,
                    retry_count=int(run.retry_count),
                )
                if owned_run is not None:
                    await crawl_run_service.mark_cancelled(session, run.id)
                else:
                    await session.rollback()
        else:
            # 외부(run worker 종료·시간 상한) 취소는 handler와 자식 프로세스를 정리하고
            # 그대로 전파한다. 행은 running으로 남기고, Dagster 상태·시간 상한을 확인한
            # `runtime.finish_interrupt`가 인계한다(timeout을 정상 종료로 먼저 재투입하면
            # 재시도 예산을 우회한다).
            handler_task.cancel()
            await asyncio.gather(handler_task, return_exceptions=True)
            raise
    except Exception as exc:
        if (
            is_transient_database_error(exc)
            and int(run.retry_count) < settings.SCHEDULER_MAX_RETRIES
        ):
            # 재투입 저장 자체가 실패하면 실패 확정 대신 lease 복구에 맡긴다.
            raise
        async with session_factory() as session:
            owned_run = await _lock_owned_crawl_run_attempt(
                session,
                run_id=run.id,
                retry_count=int(run.retry_count),
            )
            if owned_run is not None:
                await crawl_run_service.mark_failed(
                    session, run.id,
                    error=(
                        f"DB 일시 오류 재시도 한도 초과({type(transient_root(exc)).__name__})"
                        if is_transient_database_error(exc) else str(exc)
                    ),
                )
            else:
                await session.rollback()
    finally:
        watch_task.cancel()
        try:
            await watch_task
        except asyncio.CancelledError:
            pass
        except Exception:
            logger.exception("crawl_run heartbeat task 종료 중 예외(run_id=%s)", run.id)

