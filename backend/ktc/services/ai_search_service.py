# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Youn-sok Choi (digitie)
"""장소 심층 조사 전용 모델 설정. 일반 설정 API의 쓰기 허용 목록과 분리한다."""

import json
from hashlib import sha256
from uuid import UUID

from kortravelcommon.ai_search import model_options
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from ktc.core.config import Settings
from ktc.etl.llm_client import search_key
from ktc.models import LANE_INTERACTIVE, CrawlRun, RunSource, RunState, SystemSetting
from ktc.services import audit_service, crawl_run_service, settings_service

MODEL_KEY = "ai_search_model"
DEFAULT = "default"


def is_owner(actor: str | None, settings: Settings) -> bool:
    return bool(actor and actor != "*" and actor == settings.KTC_ADMIN_USERNAME.strip())


def options(settings: Settings) -> list[dict[str, str | bool]]:
    return [
        {"id": DEFAULT, "label": "기본 (기존 AI 엔진)", "available": True},
        *model_options(
            openai_configured=bool(search_key("gpt-6-luna", settings)),
            anthropic_configured=bool(search_key("claude-haiku-5-5", settings)),
        ),
    ]


async def selected(session: AsyncSession) -> str:
    return await settings_service.get_setting(session, MODEL_KEY, DEFAULT) or DEFAULT


async def save(session: AsyncSession, *, model: str, actor: str) -> None:
    await session.execute(
        insert(SystemSetting)
        .values(key=MODEL_KEY, value=model)
        .on_conflict_do_update(
            index_elements=[SystemSetting.key],
            set_={"value": model, "updated_at": func.now()},
        )
    )
    await audit_service.record(
        session,
        actor_type="web",
        action="ai_search.update",
        target_type="system_settings",
        target_id=MODEL_KEY,
        payload={"model": model, "actor": actor},
    )


async def _lock(session: AsyncSession, name: str) -> None:
    await session.execute(select(func.pg_advisory_xact_lock(func.hashtextextended(name, 0))))


async def enqueue(
    session: AsyncSession,
    *,
    place_id: int,
    job: dict,
    actor: str | None,
    token: UUID | None,
) -> CrawlRun:
    """응답 유실 재시도와 서로 다른 탭의 동시 요청을 각각 직렬화한다."""
    if "search_model" in job and (not actor or token is None):
        raise ValueError("심층 조사 요청의 소유자와 식별자가 필요합니다.")
    key = None
    run = None
    action = "deep_research.create"
    if token is not None:
        key = sha256(f"{actor}:{token}".encode()).hexdigest()
        await _lock(session, "research:key:" + key)
        receipt = await audit_service.find_by_idempotency_key(
            session, actor_type="web", action=action, idempotency_key=key
        )
        if receipt:
            previous = await session.get(CrawlRun, int(receipt.target_id))
            if (
                previous is None
                or previous.job_type != "deep_research"
                or previous.target_type != "place"
                or previous.target_id != str(place_id)
                or json.loads(previous.payload_json or "{}") != job
            ):
                raise ValueError("이미 사용한 심층 조사 요청입니다.")
            return previous
        await _lock(session, f"research:place:{place_id}")
        run = await session.scalar(
            select(CrawlRun)
            .where(
                CrawlRun.job_type == "deep_research",
                CrawlRun.target_type == "place",
                CrawlRun.target_id == str(place_id),
                CrawlRun.state.in_([RunState.PENDING, RunState.RUNNING]),
            )
            .limit(1)
        )
        if run and (run.source != RunSource.WEB or json.loads(run.payload_json or "{}") != job):
            raise ValueError("이 장소에서 다른 심층 조사를 진행 중입니다.")

    if run is None:
        run = await crawl_run_service.create_run(
            session,
            job_type="deep_research",
            source=RunSource.WEB,
            target_type="place",
            target_id=str(place_id),
            payload=job,
            lane=LANE_INTERACTIVE,
            commit=False,
        )
    audit = dict(job)
    if key:
        audit.update(idempotency_key=key, idempotency_state="final")
    await audit_service.record(
        session,
        actor_type="web",
        action=action,
        target_type="crawl_run",
        target_id=str(run.id),
        payload=audit,
        idempotency_key=key,
        idempotency_state="final" if key else None,
    )
    return run


async def reserve_dispatch(session: AsyncSession, run: CrawlRun, model: str) -> None:
    """응답 유실 뒤 같은 실행이 회수되더라도 새 유료 요청을 내보내지 않는다."""
    key = str(run.id)
    await _lock(session, "research:dispatch:" + key)
    action = "deep_research.dispatch"
    if await audit_service.find_by_idempotency_key(
        session, actor_type="scheduler", action=action, idempotency_key=key
    ):
        raise ValueError("이미 요청한 심층 조사는 자동으로 재호출하지 않습니다.")
    await audit_service.record(
        session,
        actor_type="scheduler",
        action=action,
        target_type="crawl_run",
        target_id=key,
        payload={"model": model, "idempotency_key": key, "idempotency_state": "final"},
        idempotency_key=key,
        idempotency_state="final",
    )
