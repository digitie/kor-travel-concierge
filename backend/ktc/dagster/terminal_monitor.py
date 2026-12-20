"""이미 실패·취소한 업무와 아직 활성인 Dagster 실행을 읽기 전용으로 대조한다."""

import logging
import threading
from datetime import timedelta

from kortravelcommon.dagster import ACTIVE_STATUSES, JOB_TAG, PROJECT_TAG
from kortravelcommon.dagster_deadline import RunMetadataState, classify_run
from kortravelcommon.dagster_run_scope import (
    code_location_runs_filter,
    require_code_location,
)
from kortravelcommon.deadline import call_with_deadline
from sqlalchemy import select

from dagster import DagsterInstance
from ktc.dagster import runtime as rt
from ktc.models import CrawlRun, RunState, utcnow

# 느린 진단이 dispatch·회수의 공용 조회 슬롯을 잠식하지 않게 한다.
_LOOKUP_SLOT = threading.BoundedSemaphore(1)


def _active_runs(instance_ref, filters):
    # 대기 시간 초과 뒤 센서가 먼저 닫혀도 조회와 정리는 같은 스레드에서 끝낸다.
    with DagsterInstance.from_ref(instance_ref) as instance:
        return instance.get_runs(
            filters=filters, ascending=True, limit=rt.PAGE_SIZE + 1
        )


def _matches(row, run):
    job = rt.LANE_JOBS.get(row.lane)
    # 위치 태그만으로는 저장소를 확인할 수 없다. 회수보다 엄격하게 출처를 요구한다.
    return (
        job is not None
        and run.remote_job_origin is not None
        and rt.owned_native(run, job)
        and run.tags.get(JOB_TAG) == f"{rt.PROJECT}/{job}"
        and run.tags.get(rt.ROW_TAG) == str(row.id)
        and run.tags.get(rt.RETRY_TAG) == str(row.retry_count)
        and run.tags.get(rt.ATTEMPT_TAG) == str(row.orchestrator_attempt)
    )


async def _terminal_rows(owners, cutoff):
    # 활성 실행을 먼저 읽고, 마지막에 DB의 현재 소유자·회차를 한 번에 대조한다.
    stmt = (
        select(
            CrawlRun.id,
            CrawlRun.lane,
            CrawlRun.retry_count,
            CrawlRun.orchestrator_attempt,
            CrawlRun.orchestrator_run_id,
        )
        .where(
            CrawlRun.orchestrator_run_id.in_(owners),
            CrawlRun.state.in_([RunState.FAILED, RunState.CANCELLED]),
            CrawlRun.finished_at <= cutoff,
        )
        .limit(rt.PAGE_SIZE)
    )
    async with rt.database() as factory, factory() as session:
        return (await session.execute(stmt)).all()


def observe_terminal_runs(context):
    """회수 수·커서·알림과 분리된 관측이다. 조회 실패는 불일치로 집계하지 않는다."""
    try:
        cutoff = utcnow() - timedelta(
            seconds=rt.get_settings().KTC_DAGSTER_MISSING_GRACE_SECONDS
        )
        location = rt.location()
        origin = context.code_location_origin
        require_code_location(location, origin.location_name if origin else None)
        if context.repository_name not in (None, rt.REPOSITORY):
            raise ValueError("센서 저장소 불일치")
        filters = code_location_runs_filter(
            location,
            statuses=ACTIVE_STATUSES,
            tags={PROJECT_TAG: rt.PROJECT, rt.DISPATCH_TAG: rt.DISPATCH_NAME},
        )
        instance_ref = context.instance_ref
        if instance_ref is None:
            raise ValueError("독립 조회에 필요한 인스턴스 참조가 없습니다")
        runs = call_with_deadline(
            lambda: _active_runs(instance_ref, filters),
            timeout_seconds=2,
            slots=_LOOKUP_SLOT,
        )
        owners = {
            run.run_id: run
            for run in runs[: rt.PAGE_SIZE]
            if run.run_id
            and run.status in ACTIVE_STATUSES
            and classify_run(run) is RunMetadataState.ACTIVE
            and all(run.tags.get(k) == v for k, v in filters.tags.items())
        }
        rows = (
            rt.sensor_run(_terminal_rows(list(owners), cutoff), timeout=2)
            if owners
            else []
        )
        matches = [
            row.id for row in rows if _matches(row, owners[row.orchestrator_run_id])
        ]
    except Exception:  # noqa: BLE001 - 진단 실패로 기존 회수를 실패시키지 않는다
        # context.log는 실패한 인스턴스를 센서 스레드에서 다시 열 수 있다.
        logging.getLogger(__name__).info("종료 작업 활성 실행 대조 UNKNOWN")
        return
    if matches or len(runs) > rt.PAGE_SIZE:
        context.log.info(
            "종료 작업 활성 실행 불일치 행=%s, 조회 상한 초과=%s",
            matches,
            len(runs) > rt.PAGE_SIZE,
        )
