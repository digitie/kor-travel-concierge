"""할 일이 없으면 source scan run(과 뒤따르는 batch run)을 띄우지 않는다."""

import json
import os
from contextlib import asynccontextmanager
from datetime import timedelta
from types import SimpleNamespace

from ktc.dagster import definitions as module
from ktc.dagster import runtime as rt
from ktc.dagster.definitions import defs
from ktc.models import (
    CrawlRun,
    CrawlStatus,
    RunState,
    SchedulerControl,
    SourceTarget,
    YoutubeVideo,
    utcnow,
)
from ktc.services import crawl_run_service, source_scan_service
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from dagster import DagsterInstance, build_sensor_context


def target(next_crawl_at, *, active=True):
    return SourceTarget(
        target_type="keyword",
        source_value=f"검색어-{next_crawl_at}",
        is_active=active,
        next_crawl_at=next_crawl_at,
        scan_interval_minutes=60,
    )


async def test_scan_work_follows_due_targets(session):
    now = utcnow()
    assert not await source_scan_service.has_scan_work(session, now=now)
    session.add(target(now + timedelta(hours=1)))
    session.add(target(now - timedelta(hours=1), active=False))
    await session.commit()
    assert not await source_scan_service.has_scan_work(session, now=now)
    session.add(target(now - timedelta(minutes=1)))
    await session.commit()
    assert await source_scan_service.has_scan_work(session, now=now)


async def test_new_target_without_schedule_is_due(session):
    session.add(target(None))
    await session.commit()
    assert await source_scan_service.has_scan_work(session)


async def test_scan_work_follows_poi_backlog(session):
    session.add(
        YoutubeVideo(
            video_id="vidBacklog",
            title="미처리 영상",
            url="https://youtu.be/vidBacklog",
            channel_id="UCgate",
            crawl_status=CrawlStatus.DISCOVERED,
        )
    )
    await session.commit()
    assert await source_scan_service.has_scan_work(session)
    # 이미 poi_batch가 대기/실행 중이면 scan handler도 backlog를 더 쌓지 않는다.
    poi = await crawl_run_service.create_run(
        session, job_type="poi_batch", source="scheduler"
    )
    assert not await source_scan_service.has_scan_work(session)
    poi.state = RunState.DONE
    await session.commit()
    assert await source_scan_service.has_scan_work(session)
    video = await session.get(YoutubeVideo, "vidBacklog")
    video.crawl_status = CrawlStatus.DONE
    await session.commit()
    assert not await source_scan_service.has_scan_work(session)


async def test_idle_scan_op_creates_no_crawl_run(session, monkeypatch):
    session.add(SchedulerControl(id=1, backend="dagster", generation=1))
    await session.commit()

    @asynccontextmanager
    async def test_database():
        engine = create_async_engine(os.environ["KTC_TEST_PG_DSN"], pool_size=2)
        try:
            yield async_sessionmaker(engine, expire_on_commit=False)
        finally:
            await engine.dispose()

    monkeypatch.setattr(rt, "database", test_database)
    config = SimpleNamespace(control_generation=1)
    assert await module.maintenance(config, "scan") == {"state": "idle"}
    count = select(func.count()).select_from(CrawlRun)
    assert await session.scalar(count) == 0

    session.add(target(utcnow() - timedelta(minutes=1)))
    await session.commit()
    result = await module.maintenance(config, "scan")
    assert result["created"] is True
    assert await session.scalar(count) == 1


def evaluate(monkeypatch, *, work, now=1000.0, cursor=None):
    async def control():
        return SimpleNamespace(backend="dagster", generation=1)

    monkeypatch.setattr(rt, "control_snapshot", control)
    monkeypatch.setattr(module.time, "time", lambda: now)
    monkeypatch.setattr(module, "active", lambda context, name: False)
    monkeypatch.setattr(module, "wants_scan", lambda context: work)
    monkeypatch.setattr(
        module,
        "get_settings",
        lambda: SimpleNamespace(
            SCHEDULER_ENABLED=True,
            SOURCE_SCAN_ENABLED=True,
            SOURCE_SCAN_INTERVAL_SECONDS=300,
            FEATURE_EXPORT_RECONCILE_ENABLED=False,
            FEATURE_EXPORT_RECONCILE_INTERVAL_SECONDS=3600,
            ADMIN_REGION_REFRESH_ENABLED=False,
            ADMIN_REGION_REFRESH_INTERVAL_SECONDS=3600,
        ),
    )
    with (
        DagsterInstance.ephemeral() as instance,
        build_sensor_context(
            instance=instance, repository_def=defs.get_repository_def(), cursor=cursor
        ) as context,
    ):
        return module.concierge_maintenance.evaluate_tick(context)


def test_sensor_skips_scan_without_work_and_checks_again_next_interval(monkeypatch):
    idle = evaluate(monkeypatch, work=False)
    assert not idle.run_requests
    assert json.loads(idle.cursor) == {"concierge_source_scan": 1000.0}
    assert "할 일 없음" in idle.skip_message
    # 판정도 주기마다 한 번이다(sensor tick마다 DB를 보지 않는다).
    early = evaluate(monkeypatch, work=True, now=1100.0, cursor=idle.cursor)
    assert not early.run_requests
    later = evaluate(monkeypatch, work=True, now=1301.0, cursor=idle.cursor)
    assert [r.job_name for r in later.run_requests] == ["concierge_source_scan"]
    assert later.run_requests[0].run_key == "concierge_source_scan:1:1000"


def test_scan_judgement_unknown_still_dispatches(monkeypatch):
    async def broken():
        raise ConnectionError("db down")

    monkeypatch.setattr(module, "scan_has_work", broken)
    context = SimpleNamespace(log=SimpleNamespace(warning=lambda *args: None))
    assert module.wants_scan(context) is True


def test_scan_judgement_is_time_bounded(monkeypatch):
    import asyncio

    async def hang():
        await asyncio.sleep(60)

    monkeypatch.setattr(module, "scan_has_work", hang)
    original = asyncio.wait_for

    async def fast_wait_for(coro, timeout):
        return await original(coro, timeout=0.05)

    monkeypatch.setattr(module.asyncio, "wait_for", fast_wait_for)
    context = SimpleNamespace(log=SimpleNamespace(warning=lambda *args: None))
    assert module.wants_scan(context) is True


def test_sensor_dispatches_scan_with_work(monkeypatch):
    result = evaluate(monkeypatch, work=True)
    assert [r.job_name for r in result.run_requests] == ["concierge_source_scan"]
    assert not result.skip_message
