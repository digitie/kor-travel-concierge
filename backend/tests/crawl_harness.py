"""crawl_runs 실행 코어 시험용 claim→execute 도우미.

운영 claim은 Dagster run worker(`ktc.dagster.runtime.claim`)만 한다. 시험은 Dagster instance 없이
같은 소유권 모양(`orchestrator_run_id` = native run id)으로 pending 행을 잡아
`ktc.jobs.execution.execute_run`을 부른다. admission(`scheduler_control`)과 발화 sensor 조건은
`test_dagster_*`가 따로 검증하므로 여기서는 보지 않는다.
"""

from __future__ import annotations

from collections.abc import Mapping
from itertools import count

from sqlalchemy import select

from ktc.jobs import execution
from ktc.models import CrawlRun, RunState, utcnow
from ktc.services import crawl_run_service

_native_ids = count(1)


async def claim_pending(session, *, lane: str | None = None, native_id: str | None = None):
    """가장 오래된 미소유 pending 행 1건을 test native id로 claim한다. 없으면 None."""
    stmt = select(CrawlRun).where(
        CrawlRun.state == RunState.PENDING, CrawlRun.orchestrator_run_id.is_(None)
    )
    if lane is not None:
        stmt = stmt.where(CrawlRun.lane == lane)
    row = await session.scalar(
        stmt.order_by(CrawlRun.id.asc()).with_for_update(skip_locked=True).limit(1)
    )
    if row is None:
        return None
    now = utcnow()
    row.orchestrator_run_id = native_id or f"test-native-{next(_native_ids)}"
    row.orchestrator_claimed_at = now
    row.state = RunState.RUNNING
    row.started_at = row.heartbeat_at = now
    await crawl_run_service.append_status_log(
        session, row.id, "시험 실행자가 작업을 시작했습니다.", progress=0.05
    )
    await session.refresh(row)
    return row


async def run_pending(
    session_factory,
    *,
    lane: str | None = None,
    handlers: Mapping | None = None,
    heartbeat_interval_seconds: float | None = None,
) -> int | None:
    """pending 1건을 claim해 실행한다. 실행한 행 id(없으면 None).

    DB 재투입으로 pending이 된 행은 `runtime.execute_claimed`처럼 소유권을 풀고 attempt를 올려
    다음 호출이 다시 claim할 수 있게 한다.
    """
    async with session_factory() as session:
        row = await claim_pending(session, lane=lane)
    if row is None:
        return None
    await execution.execute_run(
        session_factory,
        row,
        handlers=handlers,
        heartbeat_interval_seconds=heartbeat_interval_seconds,
    )
    async with session_factory() as session:
        current = await session.scalar(
            select(CrawlRun).where(CrawlRun.id == row.id).with_for_update()
        )
        if (
            current is not None
            and current.state == RunState.PENDING
            and current.orchestrator_run_id == row.orchestrator_run_id
        ):
            current.orchestrator_run_id = None
            current.orchestrator_attempt += 1
        await session.commit()
    return row.id
