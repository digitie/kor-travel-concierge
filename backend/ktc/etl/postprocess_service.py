"""수집 영상 후처리 오케스트레이션.

`pipeline.run_harvest`가 YouTube 영상 후보를 `youtube_videos`에 적재한 뒤,
각 영상의 자막 확보, Gemini POI 추출, 지오코딩 적용까지 이어 붙인다. 외부
호출은 주입 가능하게 두어 테스트에서는 결정론적 fake로 검증하고, 운영에서는
설정된 Gemini/RustFS/VWorld/Kakao/Naver 키를 사용한다.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from vworld import VworldClient

from ktc.core import ops_console
from ktc.core.config import Settings, get_settings
from ktc.etl import geocode_service, media_store, poi_extraction, summarize_service
from ktc.etl.geocoding import (
    GeocodeCacheStore,
    GeocodeDecision,
    KakaoGeocoder,
    NaverGeocoder,
)
from ktc.etl.transcript import (
    TranscriptAttempt,
    TranscriptOutcome,
    TranscriptResult,
    fetch_captions_async,
    fetch_transcript_async,
    transcribe_whisper_async,
)
from ktc.models import (
    CrawlStatus,
    ExtractedPlaceCandidate,
    TravelPlace,
    YoutubeVideo,
)
from ktc.services import settings_service

StatusReporter = Callable[[str, float | None], Awaitable[None]]
# fetcher는 T-164 이후 `TranscriptOutcome`을 반환한다(구 계약 TranscriptResult|None도
# `TranscriptOutcome.coerce`로 흡수 — 주입 fake 호환). `process_harvest_videos` 전용
# (순차 harvest 후처리 경로 — T-172 병렬화 대상 아님).
TranscriptFetcher = Callable[
    [str], Awaitable["TranscriptOutcome | TranscriptResult | None"]
]
# T-172: `process_video_batch`(poi_batch)는 캡션/whisper fetcher를 분리 주입받는다.
# 캡션 fetcher는 순수 네트워크 I/O만 수행하는 `TranscriptOutcome` 반환 계약이라
# 다수 영상을 동시에(Semaphore) 호출해도 안전하다.
CaptionFetcher = Callable[[str], Awaitable["TranscriptOutcome | TranscriptResult | None"]]
# whisper fetcher는 단건 시도(`TranscriptAttempt`)만 반환한다 — CPU 집약이라 항상
# 동시성 1로만 호출한다(gather 금지).
WhisperFetcher = Callable[[str], Awaitable[TranscriptAttempt]]
AttemptRecorder = Callable[[str, list[TranscriptAttempt]], Awaitable[None]]
GeocodeDecider = Callable[[ExtractedPlaceCandidate], Awaitable[GeocodeDecision]]
GeocodeApplier = Callable[
    [AsyncSession, ExtractedPlaceCandidate, GeocodeDecision, int],
    Awaitable[TravelPlace | None],
]


async def process_harvest_videos(
    session: AsyncSession,
    *,
    video_ids: Sequence[str] | None = None,
    limit: int | None = None,
    store: media_store.MediaStore | None = None,
    llm: poi_extraction.LlmCallable | None = None,
    transcript_fetcher: TranscriptFetcher | None = None,
    attempt_recorder: AttemptRecorder | None = None,
    geocode_decider: GeocodeDecider | None = None,
    geocode_applier: GeocodeApplier | None = None,
    status_reporter: StatusReporter | None = None,
    max_retries: int = 2,
    default_category_code: str | None = None,
) -> dict[str, Any]:
    """수집 영상에서 장소 후보와 확정 장소를 생성한다.

    공급자별 실패는 전체 작업 실패로 전파하지 않고 영상 단위 실패로 집계한다.
    이렇게 해야 하나의 자막/Gemini/지오코딩 실패가 전체 harvest 큐를 막지 않는다.
    """
    settings = get_settings()
    videos = await _load_target_videos(session, video_ids=video_ids, limit=limit)
    resolved_store = store or _make_media_store(settings)

    summary = {
        "processed_videos": 0,
        "summarized_videos": 0,
        "failed_videos": 0,
        "skipped_videos": 0,
        "created_candidates": 0,
        "matched_places": 0,
        "needs_review_candidates": 0,
        "skipped_state_changed_candidates": 0,
        "storage_mode": _storage_mode(resolved_store),
    }
    if not videos:
        await _report(status_reporter, "장소 추출 대상 신규 동영상이 없습니다.", None)
        return summary

    runtime = await settings_service.get_llm_runtime(session)
    gemini_model = runtime.model
    resolved_llm = llm or poi_extraction.make_llm(runtime)
    resolved_transcript_fetcher = transcript_fetcher or _default_transcript_fetcher
    vworld_key = await settings_service.get_secret(session, "vworld_service_key")
    kakao_key = await settings_service.get_secret(session, "kakao_rest_api_key")
    async with ops_console.http_client(timeout=30.0) as http_client:
        owned_geocode_context = await _make_geocode_context(
            http_client,
            settings=settings,
            geocode_decider=geocode_decider,
            geocode_applier=geocode_applier,
            vworld_key=vworld_key,
            kakao_key=kakao_key,
            cache_session_factory=_cache_factory_from_session(session),
        )

        await _report(
            status_reporter,
            f"동영상 {len(videos)}개의 자막·장소 추출을 시작합니다.",
            0.87,
        )

        for index, video in enumerate(videos, start=1):
            if video.crawl_status in {CrawlStatus.SUMMARIZED, CrawlStatus.GEOCODED, CrawlStatus.DONE}:
                summary["skipped_videos"] += 1
                continue

            video_label = video.title or video.video_id
            summary["processed_videos"] += 1
            progress = 0.87 + (0.02 * index / max(1, len(videos)))
            try:
                await _report(
                    status_reporter,
                    f"Youtube 동영상 {video_label}의 자막을 추출 중입니다.",
                    progress,
                )
                existing_candidate_ids = await _candidate_ids_for_video(session, video.video_id)
                fetched = await resolved_transcript_fetcher(video.video_id)
                # provider별 시도 기록(성공 전 실패 보존) + 요약 캐시 파생 갱신(T-164).
                outcome = TranscriptOutcome.coerce(fetched)
                if attempt_recorder is not None and outcome.attempts:
                    await attempt_recorder(video.video_id, outcome.attempts)
                video.transcript_source = outcome.success_provider
                video.transcript_failure_code = outcome.failure_code
                transcript = outcome.result
                result = await summarize_service.summarize_video(
                    session,
                    resolved_store,
                    video=video,
                    transcript=transcript,
                    llm=resolved_llm,
                    gemini_model=gemini_model,
                    max_retries=max_retries,
                    status_reporter=status_reporter,
                    default_category_code=default_category_code,
                )
                if result.get("status") != "summarized":
                    summary["failed_videos"] += 1
                    continue

                summary["summarized_videos"] += 1
                new_candidates = await _new_candidates_for_video(
                    session,
                    video.video_id,
                    existing_candidate_ids,
                )
                summary["created_candidates"] += len(new_candidates)
                geocoded_any = await _apply_geocoding(
                    session,
                    new_candidates,
                    context=owned_geocode_context,
                    summary=summary,
                    status_reporter=status_reporter,
                )
                if geocoded_any:
                    refreshed_video = await session.get(YoutubeVideo, video.video_id)
                    if refreshed_video is not None:
                        refreshed_video.crawl_status = CrawlStatus.GEOCODED
                        await session.commit()
            except Exception as exc:
                summary["failed_videos"] += 1
                await _report(
                    status_reporter,
                    f"{video_label}의 장소 추출 후처리에 실패했습니다: {exc}",
                    None,
                )

        await _report(
            status_reporter,
            "장소 추출 후처리를 완료했습니다. "
            f"후보 {summary['created_candidates']}개, "
            f"확정 장소 {summary['matched_places']}개, "
            f"검수 필요 {summary['needs_review_candidates']}개, "
            f"사용자 처리로 건너뜀 {summary['skipped_state_changed_candidates']}개입니다.",
            0.89,
        )
        return summary


async def _apply_geocoding(
    session: AsyncSession,
    candidates: Sequence[ExtractedPlaceCandidate],
    *,
    context: "_GeocodeContext",
    summary: dict[str, Any],
    status_reporter: StatusReporter | None,
) -> bool:
    geocoded_any = False
    for candidate in candidates:
        snapshot = await geocode_service.read_candidate_geocode_snapshot(
            session, candidate.id
        )
        # 후보/xmin SELECT가 연 read transaction과 connection을 provider 대기 전에 닫는다.
        await session.commit()
        if snapshot is None or not snapshot.eligible:
            summary["skipped_state_changed_candidates"] = (
                summary.get("skipped_state_changed_candidates", 0) + 1
            )
            await _report(
                status_reporter,
                f"{candidate.ai_place_name}는 이미 처리되어 지오코딩을 건너뜁니다.",
                None,
            )
            continue

        if context.decider is None:
            if not await geocode_service.candidate_geocode_snapshot_is_current(
                session, candidate.id, snapshot.version
            ):
                summary["skipped_state_changed_candidates"] = (
                    summary.get("skipped_state_changed_candidates", 0) + 1
                )
                await _report(
                    status_reporter,
                    f"{candidate.ai_place_name}는 이미 처리되어 지오코딩을 건너뜁니다.",
                    None,
                )
                continue
            summary["needs_review_candidates"] += 1
            await _report(
                status_reporter,
                f"{candidate.ai_place_name}의 지오코딩 공급자 키가 없어 검수 큐에 남겼습니다.",
                None,
            )
            continue

        query = _candidate_query(candidate)
        await _report(status_reporter, f"{candidate.ai_place_name}의 위치를 보정 중입니다.", None)
        # reporter 구현이 같은 DB를 썼더라도 provider 호출 직전 connection을 반환한다.
        await session.commit()
        decision = await context.decider(candidate)
        try:
            place = await context.applier(
                session, candidate, decision, snapshot.version
            )
        except geocode_service.CandidateStateChangedError:
            summary["skipped_state_changed_candidates"] = (
                summary.get("skipped_state_changed_candidates", 0) + 1
            )
            await _report(
                status_reporter,
                f"{candidate.ai_place_name}는 이미 처리되어 지오코딩 적용을 건너뜁니다.",
                None,
            )
            continue
        if place is None:
            summary["needs_review_candidates"] += 1
            await _report(
                status_reporter,
                f"{candidate.ai_place_name}의 위치를 자동 확정하지 못해 검수 큐에 남겼습니다.",
                None,
            )
            continue

        geocoded_any = True
        summary["matched_places"] += 1
        await _report(
            status_reporter,
            f"{candidate.ai_place_name}를 장소 목록에 확정했습니다. 검색어는 \"{query}\" 입니다.",
            None,
        )
    return geocoded_any


async def geocode_candidates(
    session: AsyncSession,
    candidates: Sequence[ExtractedPlaceCandidate],
    *,
    status_reporter: StatusReporter | None = None,
) -> dict[str, Any]:
    """`needs_review` 후보들을 지오코딩해 자동 확정/검수 큐로 보낸다(배치 POI 흐름 재사용).

    `process_harvest_videos`의 지오코딩 단계를 후보 목록 단독으로 재사용한다. 공급자 키가
    없으면 모두 검수 큐에 남긴다. 8자리 카테고리 코드는 후보 evidence 값을 그대로 쓴다.
    """
    summary: dict[str, Any] = {
        "matched_places": 0,
        "needs_review_candidates": 0,
        "skipped_state_changed_candidates": 0,
    }
    if not candidates:
        return summary
    settings = get_settings()
    vworld_key = await settings_service.get_secret(session, "vworld_service_key")
    kakao_key = await settings_service.get_secret(session, "kakao_rest_api_key")
    # secret SELECT가 연 transaction/connection을 provider HTTP 대기 전에 반환한다.
    await session.commit()
    async with ops_console.http_client(timeout=30.0) as http_client:
        context = await _make_geocode_context(
            http_client,
            settings=settings,
            geocode_decider=None,
            geocode_applier=None,
            vworld_key=vworld_key,
            kakao_key=kakao_key,
            cache_session_factory=_cache_factory_from_session(session),
        )
        await _apply_geocoding(
            session,
            candidates,
            context=context,
            summary=summary,
            status_reporter=status_reporter,
        )
    return summary


async def _load_target_videos(
    session: AsyncSession,
    *,
    video_ids: Sequence[str] | None,
    limit: int | None,
) -> list[YoutubeVideo]:
    stmt = select(YoutubeVideo).where(YoutubeVideo.crawl_status != CrawlStatus.DONE)
    # 빈 리스트([])는 "처리할 영상 없음"으로 스코프해야 한다(전역 백로그로 폴백 금지).
    # None만 "스코프 없음(미완료 전체)"으로 둔다.
    if video_ids is not None:
        stmt = stmt.where(YoutubeVideo.video_id.in_(list(video_ids)))
    stmt = stmt.order_by(YoutubeVideo.crawled_at.desc())
    if limit is not None:
        stmt = stmt.limit(max(1, limit))
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def _candidate_ids_for_video(session: AsyncSession, video_id: str) -> set[int]:
    result = await session.execute(
        select(ExtractedPlaceCandidate.id).where(
            ExtractedPlaceCandidate.video_id == video_id
        )
    )
    return {int(value) for value in result.scalars().all()}


async def _new_candidates_for_video(
    session: AsyncSession,
    video_id: str,
    existing_ids: set[int],
) -> list[ExtractedPlaceCandidate]:
    """지오코딩 대상(요약 단계에서 새로 생긴) 후보를 고른다.

    soft delete된 후보는 자동 처리(지오코딩) 대상에서 제외한다(T-160).
    `_candidate_ids_for_video`의 제외 스냅샷은 삭제 여부와 무관하게 넓게 잡는다.
    """
    stmt = select(ExtractedPlaceCandidate).where(
        ExtractedPlaceCandidate.video_id == video_id,
        ExtractedPlaceCandidate.deleted_at.is_(None),
    )
    if existing_ids:
        stmt = stmt.where(ExtractedPlaceCandidate.id.not_in(existing_ids))
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def _default_transcript_fetcher(video_id: str) -> TranscriptOutcome:
    """설정된 provider 체인(캡션+whisper 순차)으로 자막을 확보한다(T-164).

    `process_harvest_videos`(harvest 후처리, 순차) 전용 기본 fetcher다. T-172로 도입된
    `process_video_batch`(poi_batch)의 병렬 캡션 fetch는 `_default_caption_fetcher`/
    `_default_whisper_fetcher`로 분리 배선한다 — 이 함수는 건드리지 않는다.
    """
    return await fetch_transcript_async(video_id)


async def _default_caption_fetcher(video_id: str) -> TranscriptOutcome:
    """`process_video_batch`(poi_batch) 병렬 캡션 fetch 기본 구현(T-172).

    캡션 전용 체인(whisper 제외)만 시도하는 순수 네트워크 I/O라 다수 영상을
    `asyncio.Semaphore`로 동시 호출해도 안전하다(DB 세션 미접근).
    """
    return await fetch_captions_async(video_id)


async def _default_whisper_fetcher(video_id: str) -> TranscriptAttempt:
    """`process_video_batch`(poi_batch) whisper 단건 기본 구현(T-172, auto 경로).

    `TRANSCRIPT_WHISPER_ENABLED` 게이트를 그대로 따른다(꺼져 있으면 `disabled` 즉시
    반환). 캡션이 최종 실패한 영상에 한해 동시성 1로만 호출된다.
    """
    return await transcribe_whisper_async(video_id, force=False, model_size=None)


def _whisper_forced_transcript_fetcher(
    model_size: str | None = None,
) -> WhisperFetcher:
    """whisper 강제 전사 단건 fetcher를 만든다(T-169 수동 재전사, 게이트 우회).

    T-172부터 caption/whisper가 분리되어 이 fetcher는 `TranscriptOutcome`이 아니라
    whisper 단건 시도(`TranscriptAttempt`)만 반환한다 — `process_video_batch`의
    `whisper_fetcher` 계약과 정합. `caption_fetcher=None`과 함께 주입되어 force_whisper
    모드 전용으로 쓰인다(캡션 단계 자체를 건너뛰고 whisper만 동시성 1로 실행).
    auto whisper 게이트(`TRANSCRIPT_WHISPER_ENABLED`)와 기본 경로
    (`_default_caption_fetcher`/`_default_whisper_fetcher`)는 건드리지 않는다.
    `model_size`가 없으면 whisper 함수의 env 기본값을 따른다(라우트가 config 기본을 주입한다).
    """

    async def _fetch(video_id: str) -> TranscriptAttempt:
        return await transcribe_whisper_async(video_id, force=True, model_size=model_size)

    return _fetch


def _make_media_store(settings: Settings) -> media_store.MediaStore:
    if (
        settings.RUSTFS_ENABLED
        and _configured_secret(settings.RUSTFS_ACCESS_KEY)
        and _configured_secret(settings.RUSTFS_SECRET_KEY)
    ):
        return media_store.RustFSMediaStore()
    return media_store.InMemoryMediaStore(endpoint="memory://rustfs-unconfigured")


def _storage_mode(store: media_store.MediaStore) -> str:
    if isinstance(store, media_store.InMemoryMediaStore):
        return "memory"
    return "rustfs"


class _GeocodeContext:
    def __init__(
        self,
        decider: GeocodeDecider | None,
        applier: GeocodeApplier,
    ) -> None:
        self.decider = decider
        self.applier = applier


def _cache_factory_from_session(
    session: AsyncSession,
) -> async_sessionmaker[AsyncSession] | None:
    """지오코딩 캐시 전용 독립 세션 팩토리. provider HTTP 대기 중 메인 트랜잭션과 분리된다."""
    if session.bind is None:
        return None
    return async_sessionmaker(session.bind, expire_on_commit=False)


def _build_geocode_cache(
    settings: Settings,
    cache_session_factory: async_sessionmaker[AsyncSession] | None,
) -> GeocodeCacheStore | None:
    """설정이 켜져 있고 세션 팩토리가 있으면 Kakao 전용(정책 allowlist) 캐시를 만든다."""
    if cache_session_factory is None or not settings.GEOCODE_CACHE_ENABLED:
        return None
    return GeocodeCacheStore(
        cache_session_factory,
        ttl_overrides={
            "kakao": (
                settings.GEOCODE_CACHE_KAKAO_POSITIVE_TTL_DAYS,
                settings.GEOCODE_CACHE_KAKAO_NEGATIVE_TTL_DAYS,
            )
        },
    )


async def _make_geocode_context(
    http_client: httpx.AsyncClient,
    *,
    settings: Settings,
    geocode_decider: GeocodeDecider | None,
    geocode_applier: GeocodeApplier | None,
    vworld_key: str | None = None,
    kakao_key: str | None = None,
    cache_session_factory: async_sessionmaker[AsyncSession] | None = None,
) -> _GeocodeContext:
    if geocode_decider is not None:
        return _GeocodeContext(
            geocode_decider,
            geocode_applier or _default_geocode_applier(None),
        )

    # DB(system_settings) 오버라이드 키가 주어지면 그것을, 없으면 `.env` 값을 쓴다.
    vworld_secret = vworld_key if vworld_key is not None else settings.VWORLD_SERVICE_KEY
    kakao_secret = kakao_key if kakao_key is not None else settings.KAKAO_REST_API_KEY
    vworld_client = (
        VworldClient(api_key=vworld_secret)
        if _configured_secret(vworld_secret)
        else None
    )
    # 캐시는 정책상 캐시 허용 provider(Kakao)에만 주입한다. VWorld/Naver 경로에는 개입하지 않는다.
    geocode_cache = _build_geocode_cache(settings, cache_session_factory)
    kakao = (
        KakaoGeocoder(kakao_secret, http_client, cache=geocode_cache)
        if _configured_secret(kakao_secret)
        else None
    )
    naver = (
        NaverGeocoder(settings.NAVER_CLIENT_ID, settings.NAVER_CLIENT_SECRET, http_client)
        if _configured_secret(settings.NAVER_CLIENT_ID)
        and _configured_secret(settings.NAVER_CLIENT_SECRET)
        else None
    )

    if vworld_client is None and kakao is None and naver is None:
        return _GeocodeContext(None, geocode_applier or _default_geocode_applier(None))

    async def default_decider(candidate: ExtractedPlaceCandidate) -> GeocodeDecision:
        return await geocode_service.geocode_query(
            _candidate_query(candidate),
            vworld=vworld_client,
            kakao=kakao,
            naver=naver,
        )

    return _GeocodeContext(
        default_decider,
        geocode_applier or _default_geocode_applier(vworld_client),
    )


def _default_geocode_applier(vworld_client: VworldClient | None) -> GeocodeApplier:
    async def apply(
        session: AsyncSession,
        candidate: ExtractedPlaceCandidate,
        decision: GeocodeDecision,
        expected_candidate_version: int,
    ) -> TravelPlace | None:
        return await geocode_service.apply_geocode_to_candidate(
            session,
            candidate,
            decision,
            vworld=vworld_client,
            expected_candidate_version=expected_candidate_version,
        )

    return apply


def _candidate_query(candidate: ExtractedPlaceCandidate) -> str:
    parts = [candidate.location_hint, candidate.ai_place_name]
    return " ".join(part.strip() for part in parts if part and part.strip())


def _configured_secret(value: str | None) -> bool:
    if not value:
        return False
    lowered = value.strip().casefold()
    return not lowered.startswith("your_") and "placeholder" not in lowered


async def _report(
    status_reporter: StatusReporter | None,
    message: str,
    progress: float | None = None,
) -> None:
    if status_reporter is not None:
        await status_reporter(message, progress)
