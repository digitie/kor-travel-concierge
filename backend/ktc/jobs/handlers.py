"""crawl_runs 작업 handler(job_type별 도메인 실행).

Dagster run worker가 `ktc.jobs.execution.execute_run`으로 호출한다. 이 모듈은 Dagster에
의존하지 않는다(옛 `scheduler/worker.py`에서 옮겼다 — ADR-13 퇴역, ADR-48).
"""

from __future__ import annotations

import json
import time
from collections.abc import Awaitable, Callable, Mapping
from datetime import timedelta
from typing import Any
from uuid import uuid4

import httpx
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from ktc.core.config import get_settings
from ktc.etl import (
    batch_poi_service,
    category_catalog,
    deep_research_service,
    postprocess_service,
    video_analysis_service,
    visual_extraction,
)
from ktc.etl.pipeline import run_harvest
from ktc.etl.youtube_client import YouTubeClient
from ktc.models import (
    LANE_BATCH,
    CrawlRun,
    CrawlStatus,
    RunSource,
    VideoAnalysisRunState,
    VideoAnalysisRunType,
    YoutubePlaylistVideo,
    YoutubeVideo,
    YoutubeVideoAnalysisRun,
    utcnow,
)
from ktc.services import (
    ai_search_service,
    crawl_run_service,
    place_service,
    settings_service,
    source_scan_service,
)

JobHandler = Callable[[AsyncSession, CrawlRun], Awaitable[dict[str, Any]]]


VIDEO_ANALYSIS_STALE_MAX_ATTEMPTS = 3
VIDEO_ANALYSIS_RUNNING_LEASE_SECONDS = 15 * 60


def _analysis_state_value(value: object) -> str:
    return value.value if isinstance(value, VideoAnalysisRunState) else str(value)



def load_payload(run: CrawlRun) -> dict[str, Any]:
    """`crawl_runs.payload_json`을 dict로 파싱한다."""
    if not run.payload_json:
        return {}
    try:
        payload = json.loads(run.payload_json)
    except json.JSONDecodeError as exc:
        raise ValueError(f"잘못된 payload_json: {exc.msg}") from exc
    if not isinstance(payload, dict):
        raise ValueError("payload_json은 JSON object여야 한다")
    return payload


def _is_quota_deferred(result: object) -> bool:
    """명시적인 JSON boolean `true`만 비성공 쿼터 보류로 판정한다."""
    return isinstance(result, Mapping) and result.get("quota_deferred") is True


def _max_videos_from_payload(payload: Mapping[str, Any]) -> int:
    settings = get_settings()
    raw = payload.get("max_videos", settings.YOUTUBE_MAX_VIDEOS_PER_RUN)
    try:
        value = int(raw)
    except (TypeError, ValueError):
        value = settings.YOUTUBE_MAX_VIDEOS_PER_RUN
    return max(1, min(value, settings.YOUTUBE_MAX_VIDEOS_PER_RUN))


def _default_category_code_from_payload(payload: Mapping[str, Any]) -> str | None:
    value = payload.get("default_category_code")
    return category_catalog.normalize_code(str(value)) if value is not None else None


async def _force_target_video_ids(
    session: AsyncSession, payload: Mapping[str, Any]
) -> list[str]:
    """강제 재실행 시 재처리 대상이 될 기존 영상 ID(재생목록/채널 스코프)."""
    playlist_id = payload.get("playlist_id")
    if playlist_id:
        result = await session.execute(
            select(YoutubePlaylistVideo.video_id).where(
                YoutubePlaylistVideo.playlist_id == str(playlist_id)
            )
        )
        return [str(value) for value in result.scalars().all()]
    channel_id = payload.get("channel_id")
    if channel_id:
        result = await session.execute(
            select(YoutubeVideo.video_id).where(
                YoutubeVideo.channel_id == str(channel_id)
            )
        )
        return [str(value) for value in result.scalars().all()]
    return []


def _max_sources_from_payload(payload: Mapping[str, Any]) -> int:
    raw = payload.get("max_sources", 8)
    try:
        value = int(raw)
    except (TypeError, ValueError):
        value = 8
    return max(1, min(value, 20))


async def harvest_handler(session: AsyncSession, run: CrawlRun) -> dict[str, Any]:
    """기본 `harvest` 작업 handler.

    keyword/channel/playlist target을 모두 같은 수집·상세조회·ranking·ingest 경로로
    처리한다(T-019).
    """
    payload = load_payload(run)
    target_type = run.target_type or "keyword"
    query = payload.get("query") or (run.target_id if target_type == "keyword" else None)
    channel_id = payload.get("channel_id") or (
        run.target_id if target_type == "channel" else None
    )
    playlist_id = payload.get("playlist_id") or (
        run.target_id if target_type == "playlist" else None
    )
    raw_video_ids = payload.get("video_ids")
    direct_video_ids: list[str] | None = None
    if isinstance(raw_video_ids, list) and raw_video_ids:
        direct_video_ids = [str(v) for v in raw_video_ids if v]
    elif target_type == "video" and run.target_id:
        direct_video_ids = [str(run.target_id)]

    if target_type == "keyword" and not query:
        raise ValueError("keyword harvest 작업에는 query 또는 target_id가 필요하다")
    if target_type == "channel" and not channel_id:
        raise ValueError("channel harvest 작업에는 channel_id 또는 target_id가 필요하다")
    if target_type == "playlist" and not playlist_id:
        raise ValueError("playlist harvest 작업에는 playlist_id 또는 target_id가 필요하다")
    if target_type == "video" and not direct_video_ids:
        raise ValueError("video harvest 작업에는 video_ids 또는 target_id가 필요하다")
    if target_type not in ("keyword", "channel", "playlist", "video"):
        raise ValueError(f"지원하지 않는 harvest target_type: {target_type}")

    settings = get_settings()
    youtube_key = await settings_service.get_secret(session, "youtube_api_key")
    async with httpx.AsyncClient(timeout=30.0) as http_client:
        client = YouTubeClient(
            api_key=youtube_key,
            http_client=http_client,
            quota_budget_units=settings.YOUTUBE_SEARCH_DAILY_BUDGET_UNITS,
        )

        async def report_status(message: str, progress: float | None = None) -> None:
            await crawl_run_service.append_status_log(
                session,
                run.id,
                message,
                progress=progress,
            )

        # durable 단계 이벤트(T-162): harvest는 검색(harvest_search)/적재(harvest_ingest)
        # 2단계가 순차라, 마지막 경계 이후 경과를 monotonic으로 실측해 단계 소요로
        # 기록한다. run_harvest는 성공 경계만 발행하고, 실패 귀속(어느 단계에서
        # 죽었는지)은 아래 except에서 발행된 경계 집합으로 판정한다.
        stage_clock: dict[str, Any] = {"last": time.monotonic(), "wall": utcnow()}
        emitted_stages: set[str] = set()

        async def report_stage(stage: str, *, outcome: str, detail: str | None = None) -> None:
            now_mono = time.monotonic()
            elapsed_ms = int((now_mono - stage_clock["last"]) * 1000)
            emitted_stages.add(stage)
            await crawl_run_service.record_stage_event(
                session,
                run.id,
                stage=stage,
                outcome=outcome,
                started_at=stage_clock["wall"],
                elapsed_ms=elapsed_ms,
                detail=detail,
            )
            stage_clock["last"] = now_mono
            stage_clock["wall"] = utcnow()

        await report_status("수집 작업 입력값을 검증했습니다.", 0.12)
        try:
            harvest_summary = await run_harvest(
                session,
                client,
                seed_keyword=str(query) if query else None,
                channel_id=str(channel_id) if channel_id else None,
                playlist_id=str(playlist_id) if playlist_id else None,
                direct_video_ids=direct_video_ids,
                max_videos=_max_videos_from_payload(payload),
                content_filter=str(payload.get("content_filter") or "both"),
                shorts_max_seconds=settings.SHORTS_MAX_DURATION_SECONDS,
                # 강제 재실행(force)이면 증분 워터마크를 무시하고 처음부터 다시 수집한다.
                ignore_watermark=bool(payload.get("force")),
                status_reporter=report_status,
                stage_reporter=report_stage,
            )
        except Exception as exc:
            # harvest_search 경계 이전 실패면 검색 단계, 이후면 적재 단계 실패다.
            failed_stage = (
                "harvest_ingest" if "harvest_search" in emitted_stages else "harvest_search"
            )
            await report_stage(failed_stage, outcome="failure", detail=str(exc))
            raise
        if payload.get("skip_transcript"):
            collected = harvest_summary.get("video_ids") or []
            await report_status(
                f"영상 {len(collected)}개 수집을 완료했습니다. "
                "자막 생성은 확인 후 별도 작업으로 실행됩니다.",
                1.0,
            )
            return {**harvest_summary, "transcript_skipped": True}
        new_video_ids = [str(v) for v in (harvest_summary.get("video_ids") or [])]
        if payload.get("force"):
            # 강제 재실행: 대상(재생목록/채널)의 기존 영상까지 재처리 대상에 포함한다.
            target_ids = await _force_target_video_ids(session, payload)
            post_video_ids: list[str] = list(
                dict.fromkeys([*new_video_ids, *target_ids])
            )
        else:
            post_video_ids = new_video_ids
        # 자막 교정·POI는 묶음(≤10) 단위 poi_batch 작업으로 분리 enqueue한다(키 전역 rate
        # limit·순차 처리를 위해 별도 job으로 돌린다). 개별 영상 작업은 없다.
        batch_run_ids = await _enqueue_poi_batches(
            session,
            post_video_ids,
            source=RunSource.SCHEDULER.value,
            default_category_code=_default_category_code_from_payload(payload),
            source_job_id=run.id,
        )
        await report_status(
            f"영상 {len(post_video_ids)}개를 POI 배치 작업 {len(batch_run_ids)}건으로 등록했습니다.",
            1.0,
        )
        return {**harvest_summary, "poi_batch_runs": batch_run_ids}


async def transcript_handler(session: AsyncSession, run: CrawlRun) -> dict[str, Any]:
    """수집 완료된 영상의 자막·POI 처리를 묶음(poi_batch) 작업으로 등록하는 handler.

    `harvest`에서 `skip_transcript`로 수집만 끝낸 뒤, 사용자 확인을 거쳐 생성되는
    `transcript` 작업을 받아 묶음 단위 poi_batch 작업으로 분리 enqueue한다.
    """
    payload = load_payload(run)
    video_ids = [str(v) for v in (payload.get("video_ids") or [])]
    if not video_ids:
        raise ValueError("transcript 작업에는 video_ids가 필요하다")

    async def report_status(message: str, progress: float | None = None) -> None:
        await crawl_run_service.append_status_log(
            session, run.id, message, progress=progress
        )

    await report_status("자막·POI 배치 작업을 등록합니다.", 0.1)
    batch_run_ids = await _enqueue_poi_batches(
        session,
        video_ids,
        source=RunSource.WEB.value,
        default_category_code=_default_category_code_from_payload(payload),
        source_job_id=run.id,
    )
    await report_status(
        f"영상 {len(video_ids)}개를 POI 배치 작업 {len(batch_run_ids)}건으로 등록했습니다.",
        1.0,
    )
    return {"video_ids": video_ids, "poi_batch_runs": batch_run_ids}


async def _enqueue_poi_batches(
    session: AsyncSession,
    video_ids: list[str],
    *,
    source: str,
    default_category_code: str | None = None,
    source_job_id: int | None = None,
) -> list[int]:
    """video_ids를 ≤POI_BATCH_MAX_VIDEOS개씩 묶어 `poi_batch` 작업으로 enqueue한다.

    POI 추출은 묶음 단위라 개별 영상이 아닌 job 단위로만 처리한다(예: 15개→[10,5] 2건).

    `source_job_id`(부모 run의 id)를 받으면 child payload에 `source_job_id`로 실어
    parent→child lineage를 payload 레벨로 전파한다(PR-04 개정). self-FK 컬럼은 두지
    않는다 — 추적엔 payload로 충분하다. child(poi_batch_handler)는 이 필드를 읽지
    않으므로 무시돼도 무해하다.
    """
    unique = list(dict.fromkeys(str(v) for v in video_ids if v))
    if not unique:
        return []
    size = max(1, get_settings().POI_BATCH_MAX_VIDEOS)
    run_ids: list[int] = []
    for start in range(0, len(unique), size):
        chunk = unique[start : start + size]
        payload: dict[str, Any] = {"video_ids": chunk}
        if default_category_code:
            payload["default_category_code"] = default_category_code
        if source_job_id is not None:
            payload["source_job_id"] = source_job_id
        run = await crawl_run_service.create_run(
            session,
            job_type="poi_batch",
            source=source,
            payload=payload,
            # poi_batch child는 발원(harvest/transcript/백로그)과 무관하게 배치다
            # (자막 fetch·LLM 추출·지오코딩의 순차 배치 작업 — T-163).
            lane=LANE_BATCH,
            commit=False,
        )
        run_ids.append(run.id)
    await session.commit()
    return run_ids


# 작업마다 영상이 하나 이상 줄고 한 작업은 보통 10개까지라 여기에 닿지 않는다. 잘못됐을 때 끝을 정해 둔다.
MAX_FOLLOWUPS = 10


async def poi_batch_handler(session: AsyncSession, run: CrawlRun) -> dict[str, Any]:
    """묶음 POI 작업: 영상별 자막 교정 → 묶음(≤10) POI 추출 → 후보 생성 → 지오코딩.

    개별 영상이 아닌 묶음 단위로만 처리한다(payload.video_ids). 카테고리는 AI가 마스터
    코드표에서 고른 8자리 코드를 그대로 쓴다(변경 금지).
    """
    payload = load_payload(run)
    video_ids = [str(v) for v in (payload.get("video_ids") or [])]
    if not video_ids:
        raise ValueError("poi_batch 작업에는 video_ids가 필요하다")
    # 검수 재처리(start_stage 지정)면 이미 완료된 영상도 어느 단계부터든 다시 처리한다.
    start_stage = str(payload.get("start_stage") or "transcript")
    reprocess = bool(payload.get("start_stage"))
    default_category_code = _default_category_code_from_payload(payload)
    # 수동 whisper 재전사(T-169): payload에 force_whisper가 실리면 캡션 단계를 건너뛰고
    # whisper 강제 fetcher만 주입해 auto 게이트를 우회한다(T-172부터 캡션/whisper 분리
    # 주입 — force 경로는 caption_fetcher=None + whisper_fetcher만 담당). 없으면 기본
    # 경로대로 캡션 병렬 fetch + whisper auto 폴백을 그대로 쓴다.
    force_whisper = bool(payload.get("force_whisper"))
    whisper_model = payload.get("whisper_model")
    if force_whisper:
        caption_fetcher = None
        whisper_fetcher = postprocess_service._whisper_forced_transcript_fetcher(
            str(whisper_model) if whisper_model else None
        )
    else:
        caption_fetcher = postprocess_service._default_caption_fetcher
        whisper_fetcher = postprocess_service._default_whisper_fetcher

    async def report_status(message: str, progress: float | None = None) -> None:
        await crawl_run_service.append_status_log(
            session, run.id, message, progress=progress
        )

    await report_status("자막 교정·POI 배치 추출을 시작합니다.", 0.1)
    # 일반 처리: 이미 처리된 영상(SUMMARIZED/GEOCODED/DONE)은 건너뛴다 — 재실행/강제/
    # 재시작 시 중복 후보가 생기지 않도록(멱등성). DISCOVERED/FAILED만 처리.
    # 단, 명시적 재처리(reprocess)면 완료 영상도 포함한다(후보 dedup은 batch service가 보장).
    stmt = select(YoutubeVideo).where(YoutubeVideo.video_id.in_(video_ids))
    if not reprocess:
        stmt = stmt.where(
            YoutubeVideo.crawl_status.notin_(
                [
                    CrawlStatus.SUMMARIZED,
                    CrawlStatus.GEOCODED,
                    CrawlStatus.DONE,
                ]
            )
        )
    videos = list((await session.execute(stmt)).scalars().all())
    if not videos:
        return {"video_ids": video_ids, "processed_videos": 0, "skipped_done": True}
    runtime = await settings_service.get_llm_runtime(session)
    store = postprocess_service._make_media_store(get_settings())
    # 배치 총소요 경계(T-162, T-172 게이트 분모): 4개 세부 stage(fetch/correction/
    # poi_extract/geocode)의 elapsed 합에는 stage 사이의 RustFS 업로드·commit·dedup
    # 시간이 안 잡힌다. 그 합을 "배치 시간"으로 쓰면 자막 fetch 비율이 과대로 읽히므로,
    # process_video_batch 전체 벽시계를 `poi_batch_total` 1건으로 남겨 T-172가 참
    # 분모를 쓰게 한다. try/finally로 성공·보류·예외 모든 경로에서 기록한다.
    total_started = time.monotonic()
    total_started_wall = utcnow()
    total_outcome = "success"
    try:
        summary = await batch_poi_service.process_video_batch(
            session,
            store,
            videos=videos,
            runtime=runtime,
            caption_fetcher=caption_fetcher,
            whisper_fetcher=whisper_fetcher,
            status_reporter=report_status,
            # durable 단계 이벤트(T-162): 영상 단위 자막 fetch/교정, 배치 단위 LLM 추출/
            # 지오코딩의 provider·elapsed_ms·outcome을 crawl_run_stage_events에 남긴다.
            stage_reporter=crawl_run_service.make_stage_reporter(session, run.id),
            # provider별 자막 시도(성공 전 실패 포함)를 transcript_attempts에 남긴다(T-164, G7).
            attempt_recorder=crawl_run_service.make_transcript_attempt_recorder(
                session, run.id
            ),
            start_stage=start_stage,
            default_category_code=default_category_code,
        )
        if _is_quota_deferred(summary):
            total_outcome = "deferred"
    except BaseException:
        total_outcome = "failure"
        raise
    finally:
        await crawl_run_service.record_stage_event(
            session,
            run.id,
            stage="poi_batch_total",
            outcome=total_outcome,
            started_at=total_started_wall,
            elapsed_ms=int((time.monotonic() - total_started) * 1000),
            detail=f"videos={len(videos)}",
        )
    postponed = summary.get("postponed_video_ids") or []
    followups = _int_from_payload(payload, "followups", 0, minimum=0)
    if not postponed:
        stopped = None
    elif _is_quota_deferred(summary):
        stopped = "Gemini 일일 한도에 걸렸습니다"
    elif summary.get("youtube_blocked"):
        stopped = "YouTube가 요청을 막았습니다"
    elif len(postponed) >= len(videos):
        stopped = "이 작업에서 남은 영상이 줄지 않았습니다"
    elif followups >= MAX_FOLLOWUPS:
        stopped = f"이어서 만든 작업이 상한({MAX_FOLLOWUPS}번)에 닿았습니다"
    else:
        # 같은 조건의 다음 작업에 맡긴다. 이 작업을 완료로 바꾸는 트랜잭션에서 실행 코어가 만든다
        # (`execution`). 그래서 중지나 재시도 때 잘못 만들거나 두 번 만들지 않는다.
        stopped = None
        summary["next_payload"] = {
            **payload,
            "video_ids": postponed,
            "source_job_id": run.id,
            "followups": followups + 1,
            "followup_root": payload.get("followup_root") or run.id,
        }
    if stopped:
        summary["postponed_reason"] = stopped
    # 일일 쿼터 보류 시에는 DONE으로 표시하지 않는다 — 영상을 DISCOVERED로 두어
    # 다음 PT일/수동 재실행 때 재처리되게 한다(중복은 dedup으로 방지).
    if not _is_quota_deferred(summary):
        for video in videos:
            if video.video_id in postponed:
                # 멈췄으면 주기 수집이 저절로 다시 넣지 않게 실패로 남긴다. 전에 끝난 영상은 그대로 둔다.
                if stopped and video.crawl_status == CrawlStatus.DISCOVERED:
                    video.crawl_status = CrawlStatus.FAILED
            elif video.crawl_status != CrawlStatus.FAILED:
                video.crawl_status = CrawlStatus.DONE
        await session.commit()
        await report_status("POI 배치 작업을 완료했습니다.", 1.0)
    else:
        await report_status("Gemini 일일 한도로 POI 배치를 보류했습니다(추후 재처리).", 1.0)
    return {"video_ids": video_ids, **summary}


async def deep_research_handler(session: AsyncSession, run: CrawlRun) -> dict[str, Any]:
    """장소 기준 `deep_research` 작업 handler."""
    payload = load_payload(run)
    if run.target_type != "place":
        raise ValueError("deep_research 작업에는 target_type=place가 필요하다")
    if not run.target_id:
        raise ValueError("deep_research 작업에는 target_id(place_id)가 필요하다")
    try:
        place_id = int(run.target_id)
    except ValueError as exc:
        raise ValueError("deep_research target_id는 place_id 정수여야 한다") from exc

    place = await place_service.get_place(session, place_id)
    if place is None:
        raise ValueError(f"place not found: {place_id}")

    async def report_status(message: str, progress: float | None = None) -> None:
        await crawl_run_service.append_status_log(
            session,
            run.id,
            message,
            progress=progress,
        )

    search_model = payload.get("search_model", ai_search_service.DEFAULT)
    if search_model != ai_search_service.DEFAULT:
        if run.source != RunSource.WEB or search_model not in ("gpt-6-luna", "claude-haiku-5-5"):
            raise ValueError("허용되지 않은 심층 조사 모델 요청입니다")
        await ai_search_service.reserve_dispatch(session, run, search_model)

    # 정책 주석(T-161): RPD 소진(GeminiQuotaExceeded)이면 이 run은 terminal failed로
    # 남는다 — poi_batch의 quota_deferred(보류)와 비대칭. 보류 통일은 후속 검토.
    return await deep_research_service.research_place(
        session,
        place,
        prompt=payload.get("prompt") if isinstance(payload.get("prompt"), str) else None,
        max_sources=_max_sources_from_payload(payload),
        search_model=search_model,
        status_reporter=report_status,
    )


def _int_from_payload(
    payload: Mapping[str, Any],
    key: str,
    default: int,
    *,
    minimum: int = 1,
    maximum: int | None = None,
) -> int:
    raw = payload.get(key, default)
    try:
        value = int(raw)
    except (TypeError, ValueError):
        value = default
    if maximum is not None:
        value = min(value, maximum)
    return max(minimum, value)


async def source_scan_handler(session: AsyncSession, run: CrawlRun) -> dict[str, Any]:
    """active source target을 스캔해 후속 작업을 enqueue한다."""
    payload = load_payload(run)
    settings = get_settings()
    await crawl_run_service.append_status_log(
        session,
        run.id,
        "주기 수집 대상을 확인 중입니다.",
        progress=0.2,
    )
    summary = await source_scan_service.scan_due_targets(
        session,
        limit=_int_from_payload(
            payload,
            "limit",
            settings.SOURCE_SCAN_BATCH_SIZE,
            maximum=100,
        ),
        default_interval_minutes=_int_from_payload(
            payload,
            "default_interval_minutes",
            settings.SOURCE_SCAN_DEFAULT_INTERVAL_MINUTES,
            maximum=525_600,
        ),
        duplicate_backoff_minutes=_int_from_payload(
            payload,
            "duplicate_backoff_minutes",
            settings.SOURCE_SCAN_DUPLICATE_BACKOFF_MINUTES,
            maximum=1_440,
        ),
        max_videos=_max_videos_from_payload(payload),
        api_budget_group=(
            str(payload["api_budget_group"]) if payload.get("api_budget_group") else None
        ),
    )
    # 백로그 재처리: 처리되지 않은 DISCOVERED 영상(쿼터 보류·실패 잔여)을 poi_batch로
    # 재투입한다. 이미 대기/실행 중인 poi_batch가 있으면 쌓지 않는다(중복·폭주 방지).
    backlog_runs: list[int] = []
    existing_poi = await session.scalar(
        select(CrawlRun.id)
        .where(
            CrawlRun.job_type == "poi_batch",
            CrawlRun.state.in_(["pending", "running"]),
        )
        .limit(1)
    )
    if existing_poi is None:
        discovered = list(
            (
                await session.execute(
                    select(YoutubeVideo.video_id)
                    .where(YoutubeVideo.crawl_status == CrawlStatus.DISCOVERED)
                    .order_by(YoutubeVideo.crawled_at.desc().nullslast())
                    .limit(50)
                )
            )
            .scalars()
            .all()
        )
        if discovered:
            backlog_runs = await _enqueue_poi_batches(
                session, discovered, source=RunSource.SCHEDULER.value, source_job_id=run.id
            )
    summary["poi_backlog_runs"] = backlog_runs
    await crawl_run_service.append_status_log(
        session,
        run.id,
        f"source target {summary['scanned_targets']}건을 확인하고 "
        f"후속 작업 {summary['enqueued_runs']}건을 등록했습니다"
        + (f" (미처리 영상 백로그 {len(backlog_runs)}건 추가)." if backlog_runs else "."),
        progress=0.75,
    )
    return summary


def _analysis_run_type_values(payload: Mapping[str, Any]) -> list[str]:
    raw = payload.get("analysis_run_types") or [VideoAnalysisRunType.URL_SUMMARY]
    if not isinstance(raw, list):
        raw = [raw]
    allowed = {item.value for item in VideoAnalysisRunType}
    values: list[str] = []
    for item in raw:
        value = str(item)
        if value in allowed and value not in values:
            values.append(value)
    values = values or [VideoAnalysisRunType.URL_SUMMARY.value]
    priority = {
        VideoAnalysisRunType.URL_SUMMARY.value: 10,
        VideoAnalysisRunType.RECONCILE.value: 20,
        VideoAnalysisRunType.TRANSCRIPT_EXTRACT.value: 30,
    }
    return sorted(values, key=lambda value: priority.get(value, 100))


async def _has_analysis_run(
    session: AsyncSession,
    *,
    video_id: str,
    run_type: str,
) -> bool:
    stmt = (
        select(YoutubeVideoAnalysisRun.id)
        .where(
            YoutubeVideoAnalysisRun.video_id == video_id,
            YoutubeVideoAnalysisRun.run_type == run_type,
            YoutubeVideoAnalysisRun.state.in_(
                [
                    VideoAnalysisRunState.PENDING,
                    VideoAnalysisRunState.RUNNING,
                    VideoAnalysisRunState.DONE,
                ]
            ),
        )
        .limit(1)
    )
    result = await session.execute(stmt)
    return result.scalar_one_or_none() is not None


async def _acquire_analysis_run_creation_lock(
    session: AsyncSession,
    *,
    video_id: str,
    run_type: str,
) -> None:
    """동일 영상·분석 종류의 check→insert를 transaction 단위로 직렬화한다."""
    lock_name = f"ktc:video-analysis:{video_id}:{run_type}"
    await session.execute(
        select(func.pg_advisory_xact_lock(func.hashtextextended(lock_name, 0)))
        .execution_options(autoflush=False)
    )


async def _reclaim_stale_analysis_runs(
    session: AsyncSession,
    *,
    video_id: str,
    run_type: str,
    lease_seconds: int = VIDEO_ANALYSIS_RUNNING_LEASE_SECONDS,
) -> int:
    """중단된 worker가 남긴 오래된 running 분석을 같은 row의 pending으로 회수한다.

    호출자는 영상·분석 종류 advisory lock을 이미 보유해야 한다. 정상 외부 호출의
    timeout보다 긴 lease만 회수해, 프로세스 재시작 뒤에도 `_has_analysis_run`에 영구
    고착되지 않으면서 살아 있는 분석을 섣불리 중복 실행하지 않는다.
    """
    cutoff = utcnow() - timedelta(seconds=max(1, lease_seconds))
    result = await session.execute(
        select(YoutubeVideoAnalysisRun)
        .outerjoin(
            CrawlRun,
            CrawlRun.id == YoutubeVideoAnalysisRun.owner_crawl_run_id,
        )
        .where(
            YoutubeVideoAnalysisRun.video_id == video_id,
            YoutubeVideoAnalysisRun.run_type == run_type,
            YoutubeVideoAnalysisRun.state == VideoAnalysisRunState.RUNNING,
            or_(
                # migration 전/직접 실행 row는 owner가 없으므로 보수적인 시간 만료만 쓴다.
                and_(
                    YoutubeVideoAnalysisRun.owner_crawl_run_id.is_(None),
                    or_(
                        YoutubeVideoAnalysisRun.started_at.is_(None),
                        YoutubeVideoAnalysisRun.started_at <= cutoff,
                    ),
                ),
                # scheduler 소유 row는 parent attempt가 끝났거나 retry generation이
                # 바뀐 즉시 회수한다. 살아 있는 parent heartbeat가 있으면 LLM admission이
                # 오래 걸려도 단순 started_at만으로 소유권을 빼앗지 않는다.
                and_(
                    YoutubeVideoAnalysisRun.owner_crawl_run_id.is_not(None),
                    or_(
                        CrawlRun.id.is_(None),
                        CrawlRun.state != "running",
                        YoutubeVideoAnalysisRun.owner_retry_count.is_(None),
                        YoutubeVideoAnalysisRun.owner_retry_count
                        != CrawlRun.retry_count,
                        and_(
                            CrawlRun.heartbeat_at.is_not(None),
                            CrawlRun.heartbeat_at <= cutoff,
                        ),
                        and_(
                            CrawlRun.heartbeat_at.is_(None),
                            or_(
                                YoutubeVideoAnalysisRun.started_at.is_(None),
                                YoutubeVideoAnalysisRun.started_at <= cutoff,
                            ),
                        ),
                    ),
                ),
            ),
        )
        .order_by(YoutubeVideoAnalysisRun.id)
        .with_for_update(of=YoutubeVideoAnalysisRun)
        .execution_options(populate_existing=True, autoflush=False)
    )
    rows = list(result.scalars().all())
    for analysis_run in rows:
        analysis_run.state = VideoAnalysisRunState.PENDING
        analysis_run.started_at = None
        analysis_run.finished_at = None
        analysis_run.owner_crawl_run_id = None
        analysis_run.owner_retry_count = None
        analysis_run.claim_token = None
        analysis_run.last_error = (
            "stale_running_reclaimed: 이전 worker의 분석 lease가 만료되어 재실행"
        )
    await session.flush()
    return len(rows)


async def _pending_analysis_runs(
    session: AsyncSession,
    *,
    video_id: str,
    run_type: str,
    claim: bool = False,
    owner_crawl_run_id: int | None = None,
    owner_retry_count: int | None = None,
) -> list[YoutubeVideoAnalysisRun]:
    if claim and owner_crawl_run_id is not None:
        current_parent = await session.scalar(
            select(CrawlRun.id)
            .where(
                CrawlRun.id == owner_crawl_run_id,
                CrawlRun.state == "running",
                CrawlRun.retry_count == owner_retry_count,
            )
            .with_for_update()
        )
        if current_parent is None:
            return []
    stmt = (
        select(YoutubeVideoAnalysisRun)
        .where(
            YoutubeVideoAnalysisRun.video_id == video_id,
            YoutubeVideoAnalysisRun.run_type == run_type,
            YoutubeVideoAnalysisRun.state == VideoAnalysisRunState.PENDING,
        )
        .order_by(YoutubeVideoAnalysisRun.id)
    )
    if claim:
        stmt = stmt.with_for_update(skip_locked=True).limit(1)
    result = await session.execute(stmt)
    rows = list(result.scalars().all())
    if claim:
        # 첫 서비스 `_mark_running` commit이 이 claim을 확정한다. 그 전까지 row lock이
        # 다른 handler의 SKIP LOCKED claim을 막고, 여러 row도 한꺼번에 running으로 flush된다.
        for analysis_run in rows:
            analysis_run.state = VideoAnalysisRunState.RUNNING
            analysis_run.owner_crawl_run_id = owner_crawl_run_id
            analysis_run.owner_retry_count = owner_retry_count
            analysis_run.claim_token = str(uuid4())
        await session.flush()
    return rows


async def _supersede_pending_analysis_runs_with_done_peer(
    session: AsyncSession,
    *,
    video_id: str,
    run_type: str,
) -> int:
    """먼저 완료된 같은 종류 run이 있으면 남은 pending 중복을 외부 호출 없이 끝낸다."""
    done_peer_id = await session.scalar(
        select(YoutubeVideoAnalysisRun.id)
        .where(
            YoutubeVideoAnalysisRun.video_id == video_id,
            YoutubeVideoAnalysisRun.run_type == run_type,
            YoutubeVideoAnalysisRun.state == VideoAnalysisRunState.DONE,
        )
        .order_by(YoutubeVideoAnalysisRun.id)
        .limit(1)
    )
    if done_peer_id is None:
        return 0
    rows = list(
        (
            await session.execute(
                select(YoutubeVideoAnalysisRun)
                .where(
                    YoutubeVideoAnalysisRun.video_id == video_id,
                    YoutubeVideoAnalysisRun.run_type == run_type,
                    YoutubeVideoAnalysisRun.state == VideoAnalysisRunState.PENDING,
                )
                .order_by(YoutubeVideoAnalysisRun.id)
                .with_for_update(skip_locked=True)
                .execution_options(populate_existing=True, autoflush=False)
            )
        )
        .scalars()
        .all()
    )
    if not rows:
        # 정상 DONE/no-pending 경로다. rollback은 handler가 계속 쓸 run/video identity를
        # expire해 다음 run_type 접근에서 async lazy-load 오류를 만들 수 있으므로, 읽기
        # transaction과 parent row lock만 정상 종료한다.
        await session.commit()
        return 0
    now = utcnow()
    for analysis_run in rows:
        analysis_run.state = VideoAnalysisRunState.FAILED
        analysis_run.finished_at = now
        analysis_run.last_error = (
            "superseded_by_completed_peer: "
            f"analysis_run_id={done_peer_id} 결과가 먼저 확정됨"
        )
        analysis_run.owner_crawl_run_id = None
        analysis_run.owner_retry_count = None
        analysis_run.claim_token = None
    await session.commit()
    return len(rows)


async def _run_analysis_with_stale_retry(
    session: AsyncSession,
    video: YoutubeVideo,
    analysis_run: YoutubeVideoAnalysisRun,
    runner: Callable[
        [AsyncSession, YoutubeVideo, YoutubeVideoAnalysisRun],
        Awaitable[dict[str, Any]],
    ],
) -> dict[str, Any]:
    """정상 동시 입력 drift는 최신 snapshot으로 bounded 즉시 재실행한다."""
    result: dict[str, Any] = {}
    for attempt in range(1, VIDEO_ANALYSIS_STALE_MAX_ATTEMPTS + 1):
        analysis_run_id = analysis_run.id
        claim_token = analysis_run.claim_token
        owner_crawl_run_id = analysis_run.owner_crawl_run_id
        owner_retry_count = analysis_run.owner_retry_count
        try:
            result = await runner(session, video, analysis_run)
        except Exception as exc:
            # apply transaction의 DB 예외는 service 내부 LLM try/except 밖에서 발생할 수
            # 있다. 실패 transaction을 먼저 버린 뒤 같은 run을 terminal failed로 남겨
            # `_has_analysis_run`의 running 영구 고착을 막고, crawl run 실패는 그대로
            # 상위로 전파한다.
            await session.rollback()
            parent_owned = True
            if owner_crawl_run_id is not None:
                parent = (
                    await session.execute(
                        select(CrawlRun)
                        .where(CrawlRun.id == owner_crawl_run_id)
                        .with_for_update()
                        .execution_options(populate_existing=True, autoflush=False)
                    )
                ).scalar_one_or_none()
                parent_owned = (
                    parent is not None
                    and parent.state == "running"
                    and parent.retry_count == owner_retry_count
                )
            failed_run = (
                await session.execute(
                    select(YoutubeVideoAnalysisRun)
                    .where(YoutubeVideoAnalysisRun.id == analysis_run_id)
                    .with_for_update()
                    .execution_options(populate_existing=True, autoflush=False)
                )
            ).scalar_one_or_none()
            if (
                failed_run is not None
                and parent_owned
                and failed_run.claim_token == claim_token
                and failed_run.state != VideoAnalysisRunState.DONE.value
            ):
                failed_run.state = VideoAnalysisRunState.FAILED
                failed_run.finished_at = utcnow()
                failed_run.last_error = f"runner_apply_failed: {exc}"
                failed_run.owner_crawl_run_id = None
                failed_run.owner_retry_count = None
                failed_run.claim_token = None
                await session.commit()
            elif failed_run is not None and (
                not parent_owned or failed_run.claim_token != claim_token
            ):
                ownership_lost = {
                    "analysis_run_id": failed_run.id,
                    "run_type": failed_run.run_type,
                    "state": _analysis_state_value(failed_run.state),
                    "stale_input": False,
                    "superseded": True,
                    "ownership_lost": True,
                    "attempts": attempt,
                }
                await session.rollback()
                return ownership_lost
            else:
                await session.rollback()
            raise
        result["attempts"] = attempt
        if result.get("stale_input") is not True:
            return result

    # 계속 변하는 입력은 무한 외부 호출하지 않고 명시적 failed로 끝낸다. FAILED는
    # `_has_analysis_run`에서 제외되므로 다음 사용자/스케줄러 job이 새 run으로 재시도한다.
    await session.rollback()
    parent_owned = True
    if owner_crawl_run_id is not None:
        parent = (
            await session.execute(
                select(CrawlRun)
                .where(CrawlRun.id == owner_crawl_run_id)
                .with_for_update()
                .execution_options(populate_existing=True, autoflush=False)
            )
        ).scalar_one_or_none()
        parent_owned = (
            parent is not None
            and parent.state == "running"
            and parent.retry_count == owner_retry_count
        )
    current = (
        await session.execute(
            select(YoutubeVideoAnalysisRun)
            .where(YoutubeVideoAnalysisRun.id == analysis_run_id)
            .with_for_update()
            .execution_options(populate_existing=True, autoflush=False)
        )
    ).scalar_one()
    if not parent_owned or current.claim_token != claim_token:
        ownership_lost = {
            "analysis_run_id": current.id,
            "run_type": current.run_type,
            "state": _analysis_state_value(current.state),
            "stale_input": False,
            "superseded": True,
            "ownership_lost": True,
            "attempts": VIDEO_ANALYSIS_STALE_MAX_ATTEMPTS,
        }
        await session.rollback()
        return ownership_lost
    current.state = VideoAnalysisRunState.FAILED
    current.finished_at = utcnow()
    current.last_error = (
        "stale_input_retry_exhausted: "
        f"최신 입력 적용을 {VIDEO_ANALYSIS_STALE_MAX_ATTEMPTS}회 재시도했으나 계속 변경됨"
    )
    current.owner_crawl_run_id = None
    current.owner_retry_count = None
    current.claim_token = None
    await session.commit()
    return {
        **result,
        "state": VideoAnalysisRunState.FAILED.value,
        "retryable": True,
        "error": current.last_error,
    }


async def _lock_analysis_parent_attempt(
    session: AsyncSession,
    run: CrawlRun,
) -> bool:
    """child claim transaction이 현재 parent retry generation에 속하는지 확인한다."""
    run_id = getattr(run, "id", None)
    retry_count = getattr(run, "retry_count", None)
    if run_id is None:
        # service 단위 테스트의 경량 run double은 parent persistence가 없다.
        return True
    current = await session.scalar(
        select(CrawlRun.id)
        .where(
            CrawlRun.id == run_id,
            CrawlRun.state == "running",
            CrawlRun.retry_count == retry_count,
        )
        .with_for_update()
    )
    return current is not None


async def video_analysis_handler(session: AsyncSession, run: CrawlRun) -> dict[str, Any]:
    """영상 분석 실행 row를 보장하고 pending 분석을 실제 처리한다."""
    payload = load_payload(run)
    video_id = str(payload.get("video_id") or run.target_id or "")
    if run.target_type != "video" or not video_id:
        raise ValueError("video_analysis 작업에는 target_type=video와 video_id가 필요하다")
    video = await session.get(YoutubeVideo, video_id)
    if video is None:
        raise ValueError(f"video not found: {video_id}")

    created_run_ids: list[int] = []
    skipped = 0
    if not await _lock_analysis_parent_attempt(session, run):
        await session.rollback()
        return {
            "video_id": video_id,
            "created_analysis_runs": 0,
            "skipped_existing_analysis_runs": 0,
            "analysis_run_ids": [],
            "executed_analysis_runs": 0,
            "failed_analysis_runs": 0,
            "superseded_analysis_runs": 0,
            "ownership_lost_analysis_runs": 0,
            "ownership_lost": True,
            "skipped_unsupported_analysis_runs": 0,
            "analysis_results": [],
        }
    for run_type in _analysis_run_type_values(payload):
        await _acquire_analysis_run_creation_lock(
            session,
            video_id=video_id,
            run_type=run_type,
        )
        await _reclaim_stale_analysis_runs(
            session,
            video_id=video_id,
            run_type=run_type,
        )
        if await _has_analysis_run(session, video_id=video_id, run_type=run_type):
            skipped += 1
            continue
        analysis_run = YoutubeVideoAnalysisRun(
            video_id=video_id,
            run_type=run_type,
            state=VideoAnalysisRunState.PENDING,
            prompt_version="t063-placeholder",
        )
        session.add(analysis_run)
        await session.flush()
        created_run_ids.append(analysis_run.id)
    await session.commit()

    executed_results: list[dict[str, Any]] = []
    skipped_unsupported = 0
    preflight_superseded = 0
    parent_ownership_lost = False
    # 정책 주석(T-161): RPD 소진(GeminiQuotaExceeded)이면 analysis run은 서비스 내부
    # broad except로 terminal failed 처리된다 — poi_batch의 quota_deferred(보류)와
    # 비대칭. 보류 통일은 후속 검토.
    for run_type in _analysis_run_type_values(payload):
        if run_type == VideoAnalysisRunType.URL_SUMMARY.value:
            while True:
                if not await _lock_analysis_parent_attempt(session, run):
                    parent_ownership_lost = True
                    await session.rollback()
                    break
                preflight_superseded += (
                    await _supersede_pending_analysis_runs_with_done_peer(
                        session,
                        video_id=video_id,
                        run_type=run_type,
                    )
                )
                pending_runs = await _pending_analysis_runs(
                    session,
                    video_id=video_id,
                    run_type=run_type,
                    claim=True,
                    owner_crawl_run_id=getattr(run, "id", None),
                    owner_retry_count=getattr(run, "retry_count", None),
                )
                if not pending_runs:
                    break
                analysis_run = pending_runs[0]
                analysis_result = await _run_analysis_with_stale_retry(
                    session,
                    video,
                    analysis_run,
                    video_analysis_service.run_url_summary_analysis,
                )
                executed_results.append(analysis_result)
                if analysis_result.get("ownership_lost") is True:
                    parent_ownership_lost = True
                    break
        elif run_type == VideoAnalysisRunType.RECONCILE.value:
            if not await _lock_analysis_parent_attempt(session, run):
                parent_ownership_lost = True
                await session.rollback()
                break
            # URL canonical 결과가 아직 없으면 reconcile 입력 자체가 성립하지 않는다.
            # pending을 claim하지 않아 다음 job에서 URL 성공 뒤 실행할 수 있게 남긴다.
            current_video = (
                await session.execute(
                    select(YoutubeVideo)
                    .where(YoutubeVideo.video_id == video_id)
                    .execution_options(populate_existing=True, autoflush=False)
                )
            ).scalar_one()
            if not current_video.gemini_url_summary_json:
                continue
            while True:
                if not await _lock_analysis_parent_attempt(session, run):
                    parent_ownership_lost = True
                    await session.rollback()
                    break
                preflight_superseded += (
                    await _supersede_pending_analysis_runs_with_done_peer(
                        session,
                        video_id=video_id,
                        run_type=run_type,
                    )
                )
                pending_runs = await _pending_analysis_runs(
                    session,
                    video_id=video_id,
                    run_type=run_type,
                    claim=True,
                    owner_crawl_run_id=getattr(run, "id", None),
                    owner_retry_count=getattr(run, "retry_count", None),
                )
                if not pending_runs:
                    break
                analysis_run = pending_runs[0]
                analysis_result = await _run_analysis_with_stale_retry(
                    session,
                    video,
                    analysis_run,
                    video_analysis_service.run_reconcile_analysis,
                )
                executed_results.append(analysis_result)
                if analysis_result.get("ownership_lost") is True:
                    parent_ownership_lost = True
                    break
        else:
            pending_runs = await _pending_analysis_runs(
                session,
                video_id=video_id,
                run_type=run_type,
            )
            skipped_unsupported += len(pending_runs)
        if parent_ownership_lost:
            break

    failed = sum(
        1
        for item in executed_results
        if item.get("state") == VideoAnalysisRunState.FAILED.value
        and item.get("superseded") is not True
    )
    superseded = preflight_superseded + sum(
        1 for item in executed_results if item.get("superseded") is True
    )
    ownership_lost = sum(
        1 for item in executed_results if item.get("ownership_lost") is True
    )
    return {
        "video_id": video_id,
        "created_analysis_runs": len(created_run_ids),
        "skipped_existing_analysis_runs": skipped,
        "analysis_run_ids": created_run_ids,
        "executed_analysis_runs": len(executed_results),
        "failed_analysis_runs": failed,
        "superseded_analysis_runs": superseded,
        "ownership_lost_analysis_runs": ownership_lost,
        "ownership_lost": parent_ownership_lost or ownership_lost > 0,
        "skipped_unsupported_analysis_runs": skipped_unsupported,
        "analysis_results": executed_results,
    }


async def visual_extraction_handler(session: AsyncSession, run: CrawlRun) -> dict[str, Any]:
    """프레임 비전/OCR 실험 경로 job handler(T-173, 로드맵 PR-19, 기본 게이트 off).

    이 레인 결정은 whisper 수동 재전사(T-169)와 동일하다 — `crawl_run_service.create_run`
    기본값이 이미 `LANE_BATCH`라 대화형 레인을 잠식하지 않는다(명시 override 없음).

    payload에 `video_ids`가 있으면 그 영상만(명시 재처리), 없으면
    `visual_extraction.select_visual_targets`가 자막·whisper 최종 실패 + 미시도 영상을
    `limit`개까지 고른다. 실제 게이트(`VISUAL_EXTRACTION_ENABLED`)·DeepSeek 엔진 가드는
    `visual_extraction.run_visual_extraction`이 진입 즉시 확인한다(부록 B) — 이 handler는
    payload를 풀어 그대로 위임하는 얇은 래퍼다.
    """
    payload = load_payload(run)
    settings = get_settings()
    runtime = await settings_service.get_llm_runtime(session)
    store = postprocess_service._make_media_store(settings)
    video_ids = [str(v) for v in (payload.get("video_ids") or [])] or None

    async def report_status(message: str, progress: float | None = None) -> None:
        await crawl_run_service.append_status_log(
            session, run.id, message, progress=progress
        )

    if settings.VISUAL_EXTRACTION_ENABLED:
        await report_status("프레임 비전/OCR 추출을 시작합니다.", 0.1)
    summary = await visual_extraction.run_visual_extraction(
        session,
        store,
        runtime=runtime,
        video_ids=video_ids,
        limit=_int_from_payload(payload, "limit", 1, maximum=20),
    )
    if summary.get("skipped"):
        await report_status(
            f"프레임 비전/OCR 추출을 건너뜁니다({summary['skipped']}).", 1.0
        )
    else:
        await report_status(
            f"프레임 비전/OCR 추출 완료 — 영상 {summary['processed_videos']}개에서 "
            f"후보 {summary['created_candidates']}개 생성.",
            1.0,
        )
    return summary


DEFAULT_HANDLERS: dict[str, JobHandler] = {
    "harvest": harvest_handler,
    "transcript": transcript_handler,
    "poi_batch": poi_batch_handler,
    "deep_research": deep_research_handler,
    "source_scan": source_scan_handler,
    "video_analysis": video_analysis_handler,
    "visual_extraction": visual_extraction_handler,
}
