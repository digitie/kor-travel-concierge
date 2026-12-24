"""운영 콘솔 "수집 일정" 화면에 보일 수집과 대상의 요약.

Concierge에는 Dagster 일정(cron)이 없다. 반복 수집은 대상마다 간격이 다르고(`source_targets.scan_interval_minutes`)
감지기가 때가 된 것을 골라 작업 큐에 넣는다. 화면은 보기만 하고 간격은 수집 화면에서 바꾼다.

CI가 `python -m kortravelcommon.collection_spec ktc.services.collection_catalog:CATALOG`로 빠진 칸을 찾는다.
"""

from __future__ import annotations

from datetime import timedelta

from kortravelcommon.collection_spec import (
    TO_CONFIRM,
    CollectionCatalog,
    CollectionTargets,
    Quota,
    SensorCollection,
)
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from ktc.core.config import get_settings
from ktc.models import SourceTarget
from ktc.services.scheduler_control import read_control

RECURRING = "recurring_sources"

CATALOG = CollectionCatalog(
    specs=(),
    schedules={},
    sensors=(
        SensorCollection(
            name=RECURRING,
            # 때가 된 대상을 고르는 감지기다. 고른 대상은 작업 큐를 거쳐 `concierge_batch`가 받는다.
            sensor="concierge_maintenance",
            job="concierge_batch",
            label="반복 수집",
            kind="place",
            provides="등록한 검색어, 채널, 재생목록, 영상에서 새 영상과 그 안의 장소",
            source="YouTube",
            source_update="대상마다 다름",
            terms="YouTube API 서비스 약관",
            quota=Quota(daily_limit=TO_CONFIRM),
            apply_url="https://console.cloud.google.com/apis/library/youtube.googleapis.com",
            docs_url="https://developers.google.com/youtube/v3/getting-started",
        ),
    ),
    # 하루 한도는 Google Cloud 프로젝트마다 다르고 앱 설정에 없다.
    to_confirm=frozenset({(RECURRING, "quota")}),
    # API 이미지에는 Dagster가 없어 이름을 적어 둔다. 코드 위치와 같은지는 시험이 확인한다.
    sensor_names=frozenset({"concierge_dispatch", "concierge_maintenance", "concierge_recovery"}),
    jobs=frozenset({
        "concierge_interactive",
        "concierge_batch",
        "concierge_source_scan",
        "concierge_feature_exports",
        "concierge_admin_region_refresh",
    }),
)


async def read_recurring_targets(engine: AsyncEngine) -> CollectionTargets:
    """켜진 반복 수집 대상의 수와 간격, 다음 확인 때. 때의 판정은 `source_scan_service.list_due_targets`와 같다.

    앱에서 수집을 멈췄으면 때가 된 대상도 확인하지 않으므로 때를 비운다. 화면은 "확인 시각 모름"으로 보인다.
    """
    settings = get_settings()
    target = SourceTarget
    # 간격이 비었거나 0이면 기본 간격으로 돈다(`source_scan_service._next_crawl_at`).
    minutes = func.greatest(
        1, func.coalesce(func.nullif(target.scan_interval_minutes, 0),
                         settings.SOURCE_SCAN_DEFAULT_INTERVAL_MINUTES),
    )
    waiting = target.next_crawl_at > func.now()
    async with AsyncSession(engine) as session:
        # 감지기 `concierge_maintenance`가 대상을 확인하는 조건과 같다.
        scanning = (
            settings.SCHEDULER_ENABLED
            and settings.SOURCE_SCAN_ENABLED
            and (await read_control(session)).backend == "dagster"
        )
        count, due, shortest, longest, next_check = (await session.execute(
            select(
                func.count(),
                func.count().filter(or_(target.next_crawl_at.is_(None), target.next_crawl_at <= func.now())),
                func.min(minutes),
                func.max(minutes),
                func.min(target.next_crawl_at).filter(waiting),
            ).where(target.is_active.is_(True))
        )).one()
    return CollectionTargets(
        count=count,
        due=due if scanning else 0,
        min_interval=None if shortest is None else timedelta(minutes=shortest),
        max_interval=None if longest is None else timedelta(minutes=longest),
        next_check_at=next_check if scanning else None,
    )
