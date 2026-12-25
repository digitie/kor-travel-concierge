"""교정 + 배치 POI 오케스트레이션 (영상 묶음 ETL).

영상 묶음(≤10)에 대해: 각 영상 자막 확보 → 교정(영상 설명 활용) → raw/교정본 RustFS 저장,
교정본을 한 번에 묶어 POI 배치 추출, 결과를 영상별 `needs_review` 후보로 생성한다. 카테고리는
AI가 마스터 코드표에서 고른 8자리 코드를 그대로 후보 evidence에 싣는다(확정 시 복사, 변경 금지).

1단계 자막 캡션 fetch만 병렬화한다(T-172, PR-24). 캡션은 순수 네트워크 I/O라
`CRAWL_MAX_CONCURRENT_VIDEOS` semaphore로 다수 영상을 동시에 시도하고, 캡션이 최종
실패한 영상만 CPU 집약적인 whisper로 동시성 1 폴백한다(gather 금지). 그 외(교정·POI
배치 추출·지오코딩)는 여전히 순차이며 Gemini 호출은 키 전역 rate limiter(T-161)를
통과한다 — 병렬 구간은 공유 `AsyncSession`에 절대 접근하지 않는다.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ktc.core.config import get_settings
from ktc.etl import (
    batch_poi,
    category_catalog,
    gemini_rate_limiter,
    grounding,
    llm_client,
    media_store,
    transcript_correction,
)
from ktc.etl.place_name import normalize_place_name
from ktc.etl.transcript import (
    TranscriptAttempt,
    TranscriptOutcome,
    TranscriptOutcomeCode,
    TranscriptResult,
    canonical_provider,
    may_succeed_later,
    merge_outcomes,
    whisper_failure_attempt,
)
from ktc.models import (
    AssetType,
    CrawlStatus,
    EvidenceSourceKind,
    ExtractedPlaceCandidate,
    FeatureExportStatus,
    GroundingStatus,
    MatchStatus,
    YoutubePlaylistVideo,
    YoutubeVideo,
)

StatusReporter = Callable[[str, float | None], Awaitable[None]]
# T-172: 캡션/whisper fetcher를 분리 주입받는다(과거 단일 transcript_fetcher 대체,
# 하위호환 shim 없음). 캡션 fetcher는 순수 네트워크 I/O(`TranscriptOutcome` 반환)라
# 병렬(Semaphore) 호출이 안전하다. 구 계약(TranscriptResult|None)도
# `TranscriptOutcome.coerce`로 흡수한다(주입 fake 호환).
CaptionFetcher = Callable[
    [str], Awaitable["TranscriptOutcome | TranscriptResult | None"]
]
# whisper fetcher는 단건 시도(`TranscriptAttempt`)만 반환한다 — CPU 집약이라 항상
# 동시성 1(순차)로만 호출한다(gather 금지).
WhisperFetcher = Callable[[str], Awaitable[TranscriptAttempt]]
# durable 단계 이벤트 콜백(T-162, crawl_run_service.StageReporter 계약과 동일):
# (stage, *, outcome, provider=None, attempt=None, item_ref=None,
#  elapsed_ms=None, detail=None). 주입형으로 두어 ETL 계층이 crawl_run에
# 직접 의존하지 않게 한다(테스트 가능성 포함).
StageReporter = Callable[..., Awaitable[None]]
# transcript 시도 기록 콜백(T-164, crawl_run_service.AttemptRecorder 계약과 동일):
# (video_id, attempts) — provider별 시도를 transcript_attempts에 durable하게 남긴다.
AttemptRecorder = Callable[[str, list[TranscriptAttempt]], Awaitable[None]]

# whisper는 CPU 집약(로컬 전사)이라 캡션과 별개로 항상 동시성 1로만 실행한다(T-172
# §5 위험 방어). 노출 설정이 아니라 정책 상수로 고정한다(전역 CPU 폭주 방지가 핵심).
WHISPER_MAX_CONCURRENT = 1


def _attempts_one_line(outcome: TranscriptOutcome) -> str:
    """provider별 시도 요약 1줄(작업 상태 로그용). stage 이벤트와 정합(요약 vs 상세)."""
    return ", ".join(f"{a.provider}={a.outcome}" for a in outcome.attempts)


def _source_from_transcript_asset_key(object_key: str | None) -> str | None:
    """저장된 자막 asset의 object_key(`{video_id}/transcript_{source}.txt`)에서
    성공 provider(레거시 표기)를 되뽑는다. 캐시 자막 재사용 시 요약 캐시 파생용."""
    if not object_key:
        return None
    name = object_key.rsplit("/", 1)[-1]
    if name.startswith("transcript_") and name.endswith(".txt"):
        return name[len("transcript_") : -len(".txt")] or None
    return None


def _apply_cached_transcript_cache(video: YoutubeVideo, raw_asset: Any) -> None:
    """저장된 자막을 재사용해 성공적으로 진행할 때 요약 캐시를 갱신한다(리뷰 MINOR-3).

    fresh fetch 경로에서만 갱신하면 캐시 재처리 시 transcript_source가 stale/NULL로
    남아 §7 수율 지표를 왜곡한다. object_key에서 provider를 되뽑아 canonical로 세팅하고
    (성공이므로) failure_code는 비운다. provider를 못 뽑으면 기존 값을 보존한다."""
    source = _source_from_transcript_asset_key(getattr(raw_asset, "object_key", None))
    if source:
        video.transcript_source = canonical_provider(source)
    video.transcript_failure_code = None

# 단일 영상 자막이 분당 토큰 한도(TPM)를 넘지 않도록 LLM 입력에 적용하는 문자 상한.
# 원본(raw) 자막은 전체를 RustFS에 저장하고, 교정·추출 입력만 절단한다(긴 영상 대응).
_MAX_TRANSCRIPT_CHARS = 350_000

# description 단독 후보(T-168) evidence에 남기는 원문 발췌 상한. 검수 참고용 근거이므로
# 전체 설명을 복사해 evidence JSON을 부풀리지 않고 앞부분만 발췌한다.
_DESCRIPTION_EVIDENCE_EXCERPT_CHARS = 4_000


def _build_description_text(video: YoutubeVideo) -> str:
    """영상 설명 단독 POI 추출에 투입할 텍스트(제목+설명 원문+태그)를 조립한다(T-168).

    자막이 최종 실패했을 때만 쓰는 fallback 입력이다. **저장된 `description_raw`를 재활용**
    하며 새로 YouTube API를 호출하지 않는다 — YouTube API metadata의 refresh/delete·30일
    보존 규칙은 metadata 저장 계층(`youtube_videos`) 소관이고(T-158 `docs/provider-policy.md`
    C-7), 이 파생 후보는 그 규칙의 대상이 아니다(파생 POI로 확대 금지).
    """
    parts: list[str] = []
    if video.title:
        parts.append(video.title.strip())
    if video.description_raw:
        parts.append(video.description_raw.strip())
    tags = video.tags_json
    if isinstance(tags, list) and tags:
        tag_text = " ".join(str(tag).strip() for tag in tags if str(tag).strip())
        if tag_text:
            parts.append(tag_text)
    return "\n".join(part for part in parts if part)


# recall 경로 source_kind(자막 실패 fallback으로 생성되는 저신뢰 후보). 같은 (영상, 이름)
# pair에 자막 등 실제 소스 후보가 있으면 그것을 우선한다(자막 우선순위 역전 방지).
_RECALL_SOURCE_KINDS = frozenset(
    {EvidenceSourceKind.DESCRIPTION.value, EvidenceSourceKind.VISUAL.value}
)


def _source_kind_priority(source_kind: str | None) -> int:
    """dedup 우선순위. 실제 소스(transcript 등)=1 > recall 소스(description/visual)=0."""
    return 0 if source_kind in _RECALL_SOURCE_KINDS else 1


def _is_supersedable(candidate: ExtractedPlaceCandidate) -> bool:
    """상위 소스 후보가 대체할 수 있는 저우선 후보인지 판정한다.

    사람이 손대지 않은 needs_review 후보만 대상이다 — user_corrected/ignored/matched(사람
    확정·제외 결정)는 보존한다. 자막 복구 후 재처리에서 미검수 description 후보만 자막
    후보로 승격 교체하고, 이미 확정·제외된 후보는 그 결정을 존중한다.
    """
    return candidate.match_status == MatchStatus.NEEDS_REVIEW.value


async def _report(reporter: StatusReporter | None, message: str, progress: float | None = None) -> None:
    if reporter is not None:
        await reporter(message, progress)


async def _report_stage(
    reporter: StageReporter | None,
    stage: str,
    *,
    outcome: str,
    started: float | None = None,
    elapsed_ms: int | None = None,
    provider: str | None = None,
    attempt: int | None = None,
    item_ref: str | None = None,
    detail: str | None = None,
) -> None:
    """단계 이벤트를 best-effort로 보고한다.

    `elapsed_ms`를 직접 주면 그대로 쓴다(T-172 병렬 caption fetch처럼 실측 소요를
    다른 시점 — Phase 1a/1b — 에서 이미 캡처해 둔 경우). 없으면 `started`
    (`time.monotonic()` 시각)로부터 elapsed_ms를 실측 계산한다(§7 지표·T-172 게이트의
    정확성 요건 — 병렬 구간에서는 `started` 기준 계산이 다른 동시 요청의 대기시간까지
    끌어들이므로 반드시 사전 계산한 `elapsed_ms`를 넘겨야 한다).
    """
    if reporter is None:
        return
    if elapsed_ms is None and started is not None:
        elapsed_ms = int((time.monotonic() - started) * 1000)
    await reporter(
        stage,
        outcome=outcome,
        provider=provider,
        attempt=attempt,
        item_ref=item_ref,
        elapsed_ms=elapsed_ms,
        detail=detail,
    )


async def _source_playlist_id_for_video(session: AsyncSession, video_id: str) -> str | None:
    result = await session.execute(
        select(YoutubePlaylistVideo.playlist_id)
        .where(YoutubePlaylistVideo.video_id == video_id)
        .order_by(YoutubePlaylistVideo.first_seen_at, YoutubePlaylistVideo.playlist_id)
        .limit(1)
    )
    return result.scalar_one_or_none()


@dataclass
class _VideoPrepState:
    """Phase 0(순차 캐시 판정) → Phase 1c(순차 소비)로 넘기는 영상별 작업 상태(T-172).

    캐시 재사용 판정(DB/RustFS 읽기, 공유 세션)은 Phase 0에서 순차로 끝내 두고, fresh
    fetch가 필요한 영상만 `raw_text=None`으로 남겨 Phase 1a/1b(병렬 caption + 순차
    whisper)의 대상으로 표시한다.
    """

    video: YoutubeVideo
    alias: str
    label: str
    transcript_source: str = "cached"
    raw_asset_id: int | None = None
    corrected: str | None = None
    grounding_raw_text: str | None = None
    raw_text: str | None = None


async def _persist_candidates(
    session: AsyncSession,
    *,
    batch: dict[str, dict[str, Any]],
    pois: list[Any],
    normalized_default_category: str | None = None,
) -> list[ExtractedPlaceCandidate]:
    """POI 배치 결과를 영상별 `needs_review` 후보로 만든다(T-173 refactor).

    dedup(source_kind 우선순위·supersede)·evidence 조립·dirty outbox 표시를 담당하는
    공용 persist 로직이다. description(자막 실패 fallback, `process_video_batch` inline
    경로)과 visual(신규 프레임 비전 job, `ktc.etl.visual_extraction`)이 이 함수를 공유한다.

    `batch`는 alias(예: `video_001`, `batch_poi.extract_batch` 계약의 입력 별칭 — 실제
    YouTube `video_id`가 아니다) → `{video, transcript_source, asset_id, corrected,
    raw_text, source_kind, frames?}` 딕셔너리다. `pois`의 각 원소는 `poi.video_id`가
    이 alias와 일치해야 매칭된다(`batch_poi.BatchExtractedPOI` 계약).

    source_kind가 VISUAL이면 원문 대조 grounding(`grounding.evaluate_transcript_grounding`)을
    **건너뛰고** `GroundingStatus.NOT_APPLICABLE`로 고정한다(부록 B 보강) — OCR 추출
    텍스트는 transcript raw segment가 아니라서 그대로 평가하면 근거 없이 missing/
    unverified로 오판정되고, `geocode_service`의 transcript 전용 grounding 게이트
    (`_grounding_blocks_autoconfirm`)에도 혼선을 준다. VISUAL evidence는 `frames`
    (asset_id·timestamp_seconds·frame_index 목록)를 그대로 보존한다.

    후보를 `session.add`하고 flush + dirty outbox 표시까지 하지만 **commit은 호출자
    책임**이다(caller가 자신의 video/crawl_status 갱신과 함께 한 트랜잭션으로 묶는다).
    """
    batch_video_ids = [item["video"].video_id for item in batch.values()]
    existing_by_pair: dict[tuple[str, str], list[ExtractedPlaceCandidate]] = {}
    if batch_video_ids:
        rows = await session.execute(
            select(ExtractedPlaceCandidate).where(
                ExtractedPlaceCandidate.video_id.in_(batch_video_ids),
                ExtractedPlaceCandidate.deleted_at.is_(None),
            )
        )
        for existing in rows.scalars().all():
            key = (
                str(existing.video_id),
                normalize_place_name(existing.ai_place_name),
            )
            existing_by_pair.setdefault(key, []).append(existing)
    # grounding haystack은 영상당 1회만 정규화해 재사용한다(350k자×POI 반복 정규화 방지,
    # 리뷰 MINOR-1). VISUAL 항목은 grounding을 평가하지 않으므로 인덱스를 만들지 않는다
    # (불필요한 정규화 비용 회피).
    grounding_indexes: dict[str, grounding.GroundingIndex] = {
        alias: grounding.build_grounding_index(it.get("raw_text"))
        for alias, it in batch.items()
        if it.get("source_kind") != EvidenceSourceKind.VISUAL.value
    }
    created_candidates: list[ExtractedPlaceCandidate] = []
    supersede_conflicted_pairs: set[tuple[str, str]] = set()
    for poi in pois:
        item = batch.get(poi.video_id)
        if item is None:
            continue
        video = item["video"]
        source_kind = item.get("source_kind", EvidenceSourceKind.TRANSCRIPT.value)
        dedup_key = (video.video_id, normalize_place_name(poi.official_name))
        if dedup_key in supersede_conflicted_pairs:
            continue
        existing = existing_by_pair.get(dedup_key, [])
        new_priority = _source_kind_priority(source_kind)
        # 같은/상위 우선순위 후보가 이미 있으면 새 후보를 억제한다(멱등 + 자막 우선).
        if any(_source_kind_priority(c.source_kind) >= new_priority for c in existing):
            continue
        # 여기부터 existing은 전부 하위 우선순위(예: 기존 description, 신규 transcript).
        # 사람이 손댄(needs_review 아님) 하위 후보가 있으면 그 결정을 존중해 새 후보를
        # 만들지 않는다(확정 장소·제외 결정 보존).
        if any(not _is_supersedable(c) for c in existing):
            continue
        # 하위 후보가 전부 미검수면 supersede(T-160 soft delete)하고 새 상위 소스 후보 생성.
        if existing:
            from ktc.services import place_service  # 지연 import(순환 회피)

            expected_revisions = {
                candidate.id: candidate.state_revision for candidate in existing
            }
            try:
                await place_service.soft_delete_candidates(
                    session,
                    [candidate.id for candidate in existing],
                    reason="superseded_by_higher_priority_source",
                    deleted_by="system",
                    expected_status=MatchStatus.NEEDS_REVIEW,
                    expected_revisions=expected_revisions,
                )
            except (
                place_service.CandidateRevisionConflictError,
                place_service.CandidateStatusConflictError,
            ):
                # 초기 dedup SELECT 뒤 사람이 ignore/reopen/delete하거나 evidence를
                # 갱신했다. helper는 lock 아래 선행조건 확인 전 mutation하지 않으므로
                # transaction은 계속 사용 가능하며, 이 pair의 신규 후보도 만들지 않는다.
                supersede_conflicted_pairs.add(dedup_key)
                continue
        existing_by_pair[dedup_key] = []
        playlist_id = await _source_playlist_id_for_video(session, video.video_id)
        category_code = (
            poi.category_code
            or normalized_default_category
            or category_catalog.UNKNOWN_CATEGORY_CODE
        )
        category_label = category_catalog.label_for_or_unknown(category_code)
        category_source = (
            "llm" if poi.category_code else ("default" if normalized_default_category else "unknown")
        )

        if source_kind == EvidenceSourceKind.VISUAL.value:
            # OCR 추출 텍스트는 raw timestamp segment가 아니므로 원문 대조 grounding을
            # 적용하지 않는다(부록 B 보강) — 잘못된 missing/unverified 판정과 그로 인한
            # queue_reason=ungrounded 오분류를 막는다. NOT_APPLICABLE은 T-165 게이트가
            # transcript 전용이라 자동확정에도 영향이 없다(geocode_service의 recall
            # source_kind 예외가 별도로 VISUAL 자동확정을 막는다).
            grounding_status_value = GroundingStatus.NOT_APPLICABLE.value
            common_evidence: dict[str, Any] = {
                "timestamp_start": poi.timestamp_start,
                "timestamp_end": poi.timestamp_end,
                "speaker_note": poi.speaker_note,
                "location_hint": poi.location_hint,
                "category_code": category_code,
                "category_source": category_source,
                "evidence_quote": poi.evidence_quote,
                "grounding_status": grounding_status_value,
                "grounded": False,
                "matched_segment_index": None,
                "matched_segment_start_seconds": None,
                "llm_confidence": poi.confidence,
            }
        else:
            # 원문 대조 grounding(T-165/T-168, B3). transcript 후보는 원본 자막, description
            # 후보는 원문 설명(raw description)을 haystack으로 대조한다(grounding_indexes가
            # 영상별 raw_text로 만들어졌으므로 source_kind에 맞는 원천이 자동 반영). 실패
            # (unverified/missing) 후보도 폐기하지 않고 상태만 기록한다.
            grounded = grounding.evaluate_transcript_grounding(
                poi.evidence_quote, index=grounding_indexes.get(poi.video_id)
            )
            grounding_status_value = grounded.status.value
            common_evidence = {
                "timestamp_start": poi.timestamp_start,
                "timestamp_end": poi.timestamp_end,
                "speaker_note": poi.speaker_note,
                "location_hint": poi.location_hint,
                "category_code": category_code,
                "category_source": category_source,
                "evidence_quote": grounded.evidence_quote,
                "grounding_status": grounding_status_value,
                "grounded": grounded.status == grounding.GroundingStatus.VERIFIED_RAW,
                "matched_segment_index": grounded.matched_segment_index,
                "matched_segment_start_seconds": grounded.matched_segment_start_seconds,
                "llm_confidence": poi.confidence,
            }

        if source_kind == EvidenceSourceKind.DESCRIPTION.value:
            # description 단독 후보(T-168): 원문 출처(발췌·영상 id)를 evidence에 남긴다.
            provider_evidence: dict[str, Any] = {
                "description": {
                    "source": "youtube_description",
                    "video_id": video.video_id,
                    "excerpt": (item.get("raw_text") or "")[
                        :_DESCRIPTION_EVIDENCE_EXCERPT_CHARS
                    ],
                    **common_evidence,
                }
            }
        elif source_kind == EvidenceSourceKind.VISUAL.value:
            # 프레임 비전/OCR 후보(T-173): 어느 프레임(asset_id·timestamp)에서 뽑았는지
            # 근거로 남긴다(description evidence와 대칭 형태).
            provider_evidence = {
                "visual": {
                    "source": "video_frame_ocr",
                    "video_id": video.video_id,
                    "frames": item.get("frames") or [],
                    **common_evidence,
                }
            }
        else:
            provider_evidence = {
                "transcript": {
                    "source": item["transcript_source"],
                    "asset_id": item["asset_id"],
                    **common_evidence,
                }
            }
        candidate = ExtractedPlaceCandidate(
            video_id=video.video_id,
            source_channel_id=video.channel_id,
            source_playlist_id=playlist_id,
            source_kind=source_kind,
            source_text=poi.speaker_note or poi.official_name,
            ai_place_name=poi.official_name,
            speaker_note=poi.speaker_note,
            location_hint=poi.location_hint,
            timestamp_start=poi.timestamp_start,
            timestamp_end=poi.timestamp_end,
            candidate_category=category_label,
            match_status=MatchStatus.NEEDS_REVIEW,
            grounding_status=grounding_status_value,
            is_domestic=poi.is_domestic,
            review_note=(
                "해외(국내 아님) — 검수 필요" if poi.is_domestic is False else None
            ),
            provider_evidence_json=provider_evidence,
            feature_export_status=FeatureExportStatus.PENDING.value,
        )
        session.add(candidate)
        # 같은 배치 후속 poi가 방금 만든 후보를 같은 우선순위로 dedup하도록 맵에 등록한다.
        existing_by_pair.setdefault(dedup_key, []).append(candidate)
        created_candidates.append(candidate)

    if created_candidates:
        # 신규 후보를 durable dirty outbox에 표시한다(T-171). 대부분 PENDING/needs_review라
        # 이 시점엔 export 대상이 아니지만(sync 시 no-op consume), outbox를 정본으로 유지한다.
        # 이후 지오코딩 자동확정 시 apply_geocode가 다시 dirty로 표시한다.
        await session.flush()  # candidate.id 확보(같은 트랜잭션)
        from ktc.services import feature_export_service  # 지연 import(순환 회피)

        # 신규 행은 아직 다른 transaction에 보이지 않지만 outbox writer 계약을 일관되게
        # 유지하고 sync_dirty claim과의 잠금 순서를 고정한다(T-171/T-184).
        await feature_export_service.acquire_feature_export_lock(session)
        await feature_export_service.mark_candidates_dirty(
            session,
            [c.id for c in created_candidates],
            reason="candidate_created",
        )
    return created_candidates


# 실행 하나의 시간 한도 가운데 받아쓰기에 쓰는 몫. 나머지는 자막 요청, 교정, 후보 추출에 남긴다.
WHISPER_RUNTIME_SHARE = 5 / 6
_FINISHED = {CrawlStatus.SUMMARIZED, CrawlStatus.GEOCODED, CrawlStatus.DONE}
_YOUTUBE_BLOCKED = {TranscriptOutcomeCode.BLOCKED.value, TranscriptOutcomeCode.RATE_LIMITED.value}


async def _has_candidates(session: AsyncSession, video_id: str) -> bool:
    return await session.scalar(
        select(ExtractedPlaceCandidate.id).where(ExtractedPlaceCandidate.video_id == video_id).limit(1)
    ) is not None


async def process_video_batch(
    session: AsyncSession,
    store: media_store.MediaStore,
    *,
    videos: list[YoutubeVideo],
    runtime: llm_client.LlmRuntime,
    caption_fetcher: CaptionFetcher | None,
    whisper_fetcher: WhisperFetcher | None,
    status_reporter: StatusReporter | None = None,
    stage_reporter: StageReporter | None = None,
    attempt_recorder: AttemptRecorder | None = None,
    start_stage: str = "transcript",
    default_category_code: str | None = None,
) -> dict[str, Any]:
    """영상 묶음(≤10)을 교정→배치 추출→후보 생성까지 처리한다.

    `start_stage`로 어느 단계부터 다시 할지 고른다(검수 재처리):
    - "transcript": 기본. YouTube에서 자막을 새로 받아 교정→POI까지.
    - "correction": 저장된 원본 자막을 재사용해 자막 fetch를 건너뛰고 교정→POI.
    - "poi": 저장된 교정본을 재사용해 fetch·교정을 건너뛰고 POI만 다시 추출.
    저장된 자막/교정본이 없으면 한 단계 앞(없으면 fetch)으로 자동 폴백한다.

    1단계 자막 fetch만 병렬화한다(T-172): fresh fetch가 필요한 영상들을
    `caption_fetcher`로 `CRAWL_MAX_CONCURRENT_VIDEOS` semaphore 아래 동시에 시도하고
    (Phase 1a, 순수 네트워크 I/O), 캡션이 최종 실패한 영상만 `whisper_fetcher`로
    동시성 1 순차 폴백한다(Phase 1b, CPU 집약이라 gather 금지). `caption_fetcher`가
    None이면(force_whisper 수동 재전사) 캡션 단계를 건너뛰고 전부 whisper로만
    처리하고, `whisper_fetcher`가 None이면 whisper 폴백 없이 캡션 결과로 확정한다.
    attempt 기록·ORM 반영·RustFS 저장·LLM 교정 등 나머지는 전부 순차(공유 세션,
    Phase 1c)로 처리한다 — 병렬 구간(1a/1b)은 `session`에 절대 접근하지 않는다.
    """
    began = time.monotonic()
    summary: dict[str, Any] = {
        "processed_videos": 0,
        "corrected_videos": 0,
        "created_candidates": 0,
        "failed_videos": 0,
        "matched_places": 0,
        "needs_review_candidates": 0,
        "skipped_state_changed_candidates": 0,
    }
    normalized_default_category = category_catalog.normalize_code(default_category_code)

    # --- Phase 0(순차): 캐시 재사용 판정. DB/RustFS 읽기라 공유 세션이 필요하다 ---
    prep: dict[str, _VideoPrepState] = {}
    fresh_video_ids: list[str] = []
    for index, video in enumerate(videos, start=1):
        alias = f"video_{index:03d}"
        label = video.title or video.video_id
        state = _VideoPrepState(video=video, alias=alias, label=label)

        # POI부터: 저장된 교정본을 그대로 재사용해 fetch·교정을 건너뛴다.
        if start_stage == "poi":
            corrected = await media_store.load_latest_asset_text(
                session,
                store,
                video_id=video.video_id,
                asset_type=AssetType.TRANSCRIPT_CORRECTED,
            )
            if corrected is not None:
                raw_asset = await media_store.load_latest_asset(
                    session, video_id=video.video_id, asset_type=AssetType.TRANSCRIPT
                )
                state.raw_asset_id = raw_asset.id if raw_asset is not None else None
                # grounding 대조용 원본 자막을 함께 로드한다(교정본만 재사용하는 경로에서도
                # raw 대조가 가능하도록 — 없으면 None으로 두어 fail-close).
                state.grounding_raw_text = await media_store.load_latest_asset_text(
                    session,
                    store,
                    video_id=video.video_id,
                    asset_type=AssetType.TRANSCRIPT,
                )
                # 캐시 교정본 재사용도 성공 자막 확보이므로 요약 캐시를 갱신한다(MINOR-3).
                _apply_cached_transcript_cache(video, raw_asset)
                await _report(
                    status_reporter,
                    f"{label} 저장된 교정본으로 POI만 다시 추출합니다.",
                )
                for skipped_stage in ("transcript_fetch", "correction"):
                    await _report_stage(
                        stage_reporter,
                        skipped_stage,
                        outcome="skipped",
                        item_ref=video.video_id,
                        detail="저장된 교정본 재사용(fetch·교정 생략)",
                    )
                state.corrected = corrected

        # 교정본이 없으면(또는 transcript/correction 단계면) 원본 자막이 필요하다.
        if state.corrected is None:
            # 교정부터/POI부터(교정본 없음): 저장된 원본 자막을 재사용해 fetch를 건너뛴다.
            if start_stage in ("correction", "poi"):
                raw_asset = await media_store.load_latest_asset(
                    session, video_id=video.video_id, asset_type=AssetType.TRANSCRIPT
                )
                if raw_asset is not None:
                    raw_bytes = await asyncio.to_thread(
                        store.get_object, raw_asset.bucket, raw_asset.object_key
                    )
                    state.raw_text = raw_bytes.decode("utf-8")
                    state.raw_asset_id = raw_asset.id
                    # 캐시 원본 자막 재사용도 성공 확보이므로 요약 캐시를 갱신한다(MINOR-3).
                    _apply_cached_transcript_cache(video, raw_asset)
                    await _report(
                        status_reporter, f"{label} 저장된 자막으로 교정부터 다시 합니다."
                    )
                    await _report_stage(
                        stage_reporter,
                        "transcript_fetch",
                        outcome="skipped",
                        item_ref=video.video_id,
                        detail="저장된 원본 자막 재사용(fetch 생략)",
                    )
            # 자막부터 또는 저장된 자막이 없으면: fresh fetch가 필요하다(Phase 1a/1b 대상).
            if state.raw_text is None:
                fresh_video_ids.append(video.video_id)

        prep[video.video_id] = state

    # --- Phase 1a(병렬, 순수 네트워크 I/O): caption fetch. 공유 세션에 절대 접근하지
    #     않는다(session race 방지) — 결과는 dict[video_id -> ...]에 담아 Phase 1c에서
    #     반드시 원본 videos 순서로 소비한다(gather 완료 순서 비의존) ---
    caption_outcomes: dict[str, tuple[TranscriptOutcome, int]] = {}
    caption_exceptions: dict[str, tuple[BaseException, int | None]] = {}
    if fresh_video_ids:
        if caption_fetcher is not None:
            sem = asyncio.Semaphore(get_settings().CRAWL_MAX_CONCURRENT_VIDEOS)

            async def _fetch_one_caption(
                video_id: str,
            ) -> tuple[str, TranscriptOutcome | None, BaseException | None, int]:
                async with sem:
                    started = time.monotonic()
                    try:
                        raw = await caption_fetcher(video_id)
                    except Exception as exc:  # 개별 영상 실패를 격리해 elapsed까지 보존
                        return video_id, None, exc, int((time.monotonic() - started) * 1000)
                    elapsed_ms = int((time.monotonic() - started) * 1000)
                    return video_id, TranscriptOutcome.coerce(raw), None, elapsed_ms

            gathered = await asyncio.gather(
                *(_fetch_one_caption(vid) for vid in fresh_video_ids),
                return_exceptions=True,
            )
            for vid, item in zip(fresh_video_ids, gathered, strict=True):
                if isinstance(item, BaseException):
                    # _fetch_one_caption이 못 삼킨 치명적 예외(취소 등)만 여기로 온다.
                    caption_exceptions[vid] = (item, None)
                    continue
                _vid, outcome, exc, elapsed_ms = item
                if exc is not None:
                    caption_exceptions[_vid] = (exc, elapsed_ms)
                elif outcome is not None:
                    caption_outcomes[_vid] = (outcome, elapsed_ms)
        else:
            # force_whisper 모드: 캡션 단계 자체를 건너뛰고 whisper 전용으로 처리한다.
            for vid in fresh_video_ids:
                caption_outcomes[vid] = (TranscriptOutcome(result=None, attempts=[]), 0)

    # --- Phase 1b(순차, 동시성 1): 캡션이 최종 실패한 영상만 whisper 폴백. CPU 집약
    #     이라 gather 금지 — 반드시 한 번에 한 영상씩 실행한다(WHISPER_MAX_CONCURRENT) ---
    whisper_outcomes: dict[str, tuple[TranscriptAttempt, int]] = {}
    postponed: list[str] = []
    # 자막을 얻지 못한 영상에서 YouTube가 요청을 막았는지. 막혔으면 부르는 쪽이 다음 작업을 만들지 않는다.
    youtube_blocked = any(
        attempt.outcome in _YOUTUBE_BLOCKED
        for outcome, _elapsed in caption_outcomes.values()
        if outcome.result is None
        for attempt in outcome.attempts
    )
    whisper_blocked = False
    if whisper_fetcher is not None:
        # 자막은 1c에서야 저장한다. 실행 한도에 걸려 앞서 받아쓴 것까지 잃지 않게, 영상 하나를 끝까지
        # 받아쓰고 뒤 단계를 마칠 시간이 남았을 때만 새로 시작한다. 첫 영상은 언제나 해서, 미룬 영상을
        # 이어받는 작업마다 하나 이상은 끝난다.
        settings = get_settings()
        whisper_until = (
            began
            + settings.KTC_DAGSTER_MAX_RUNTIME_SECONDS * WHISPER_RUNTIME_SHARE
            - settings.WHISPER_VIDEO_TIMEOUT_SECONDS
        )
        whisper_started = False
        for vid in fresh_video_ids:
            if vid in caption_exceptions:
                continue  # 예외 영상은 Phase 1c에서 그대로 전파한다(whisper 불필요).
            outcome, _elapsed = caption_outcomes.get(
                vid, (TranscriptOutcome(result=None, attempts=[]), 0)
            )
            if outcome.result is not None:
                continue  # 캡션 성공 — whisper 불필요.
            started = time.monotonic()
            # 소리를 받다가 막혔으면 남은 영상도 요청하지 않는다. 계속 요청하면 차단이 길어진다.
            if whisper_blocked or (whisper_started and started > whisper_until):
                postponed.append(vid)
                continue
            whisper_started = True
            try:
                attempt = await whisper_fetcher(vid)
            except Exception as exc:
                # 기본 fetcher(`transcribe_whisper_async`)는 예외를 이미 삼키지만, 임의
                # 주입 fetcher가 raise해도 배치 전체를 죽이지 않도록 caption Phase 1a와
                # 동일하게 per-video 격리한다. 구 순차 체인 `_run_provider`와 동일 분류로
                # whisper 실패 attempt를 만들어 merge→description-fallback으로 잇는다.
                attempt = whisper_failure_attempt(exc, started=started)
            elapsed_ms = int((time.monotonic() - started) * 1000)
            whisper_outcomes[vid] = (attempt, elapsed_ms)
            whisper_blocked = attempt.outcome in _YOUTUBE_BLOCKED
    if postponed:
        summary["postponed_video_ids"] = postponed
        summary["youtube_blocked"] = youtube_blocked or whisper_blocked

    # 1) 영상별 자막 확보 → 교정 → raw/교정본 저장(Phase 1c, 순차·공유 세션).
    #    (alias, video, asset_id, corrected) 수집.
    batch: dict[str, dict[str, Any]] = {}
    for index, video in enumerate(videos, start=1):
        alias = f"video_{index:03d}"
        state = prep[video.video_id]
        label = state.label
        transcript_source = state.transcript_source
        raw_asset_id = state.raw_asset_id
        corrected = state.corrected
        grounding_raw_text = state.grounding_raw_text
        raw_text = state.raw_text

        # 교정본이 없으면(또는 transcript/correction 단계면) 원본 자막을 확보해 교정한다.
        if corrected is None:
            # 자막부터 또는 저장된 자막이 없으면: Phase 1a/1b prefetch 결과를 소비한다.
            if raw_text is None:
                if video.video_id in caption_exceptions:
                    exc, exc_elapsed_ms = caption_exceptions[video.video_id]
                    await _report_stage(
                        stage_reporter,
                        "transcript_fetch",
                        outcome="failure",
                        elapsed_ms=exc_elapsed_ms,
                        item_ref=video.video_id,
                        detail=str(exc),
                    )
                    raise exc
                caption_outcome, elapsed_ms = caption_outcomes[video.video_id]
                if video.video_id in postponed:
                    # 자막이 없다고 판정한 것이 아니다. 설명만으로 처리하면 완료가 되어 다시 받아쓰지 않으므로
                    # 상태를 그대로 두고 다음 작업에 맡긴다.
                    if attempt_recorder is not None and caption_outcome.attempts:
                        await attempt_recorder(video.video_id, caption_outcome.attempts)
                    await _report_stage(
                        stage_reporter,
                        "transcript_fetch",
                        outcome="deferred",
                        elapsed_ms=elapsed_ms,
                        item_ref=video.video_id,
                        detail="YouTube가 요청을 막아 받아쓰지 않음" if whisper_blocked
                        else "실행 시간이 모자라 받아쓰지 않음",
                    )
                    await _report(status_reporter, f"{label}은(는) 이 작업에서 받아쓰지 않았습니다.")
                    continue
                whisper_entry = whisper_outcomes.get(video.video_id)
                if whisper_entry is not None:
                    whisper_attempt, whisper_elapsed_ms = whisper_entry
                    outcome = merge_outcomes(caption_outcome, whisper_attempt)
                    elapsed_ms += whisper_elapsed_ms
                else:
                    outcome = caption_outcome
                # provider별 시도(성공 전 실패 포함)를 durable하게 기록하고, 영상의
                # 요약 캐시(성공 provider·최종 실패 코드)를 attempts에서 파생 갱신한다.
                if attempt_recorder is not None and outcome.attempts:
                    await attempt_recorder(video.video_id, outcome.attempts)
                transcript = outcome.result
                finished_before = video.crawl_status in _FINISHED
                # 다시 처리하다 실패해도 전에 얻은 자막의 출처를 지우지 않는다.
                if transcript is not None or not (finished_before and video.transcript_source):
                    video.transcript_source = outcome.success_provider
                    video.transcript_failure_code = outcome.failure_code
                attempts_line = _attempts_one_line(outcome)
                if transcript is None or not transcript.segments:
                    detail = (
                        f"자막 실패(provider별: {attempts_line})"
                        if attempts_line
                        else "자막을 찾지 못함(모든 provider 실패)"
                    )
                    await _report_stage(
                        stage_reporter,
                        "transcript_fetch",
                        outcome="failure",
                        elapsed_ms=elapsed_ms,
                        item_ref=video.video_id,
                        detail=detail,
                    )
                    if finished_before and await _has_candidates(session, video.video_id):
                        # 전에 끝난 영상을 다시 처리했지만 새로 얻은 것이 없다. 확정하거나 제외한 장소와 검수
                        # 후보, 완료 상태를 그대로 둔다. 설명에서 다시 뽑으면 이름만 다른 후보가 늘 수 있다.
                        summary["failed_videos"] += 1
                        await _report(
                            status_reporter,
                            f"{label}의 자막을 다시 얻지 못했습니다. 지금 있는 결과를 그대로 둡니다. "
                            f"자막 사유: {attempts_line or '없음'}.",
                        )
                        continue
                    if may_succeed_later(outcome):
                        # 차단, 요청 한도, 시간·메모리 초과처럼 다시 하면 될 수 있는 실패다. 설명만으로 끝내면
                        # 완료가 되어 다시 받아쓰지 않으므로 실패로 남긴다.
                        video.crawl_status = CrawlStatus.FAILED
                        summary["failed_videos"] += 1
                        await _report(
                            status_reporter,
                            f"{label}의 자막을 얻지 못해 실패로 남깁니다. 나중에 다시 처리하세요. "
                            f"자막 사유: {attempts_line or '없음'}.",
                        )
                        continue
                    # 자막 전 provider 최종 실패(T-164 판정). 영상을 폐기하는 대신 description
                    # 단독 경로(T-168, recall)를 시도한다: 저장된 설명(제목·태그 포함)이 임계
                    # 길이 이상이면 그 텍스트로 검수 전용 후보를 만든다(자동확정 금지). 이 경로는
                    # 자막 최종 실패 fallback 전용이라 자막이 있으면(위 분기에서 진행) 타지 않는다.
                    description_text = _build_description_text(video)
                    min_length = get_settings().DESCRIPTION_POI_MIN_LENGTH
                    if len(description_text) >= min_length:
                        await _report(
                            status_reporter,
                            f"{label} 자막 최종 실패 — 영상 설명"
                            f"({len(description_text)}자)으로 검수 전용 후보를 추출합니다. "
                            f"자막 사유: {attempts_line or '없음'}.",
                        )
                        # description은 교정·자막 asset 저장을 거치지 않고(정제된 metadata라
                        # 교정 불필요, 신규 취득 아님) 그대로 배치 POI 입력·grounding haystack이
                        # 된다. source_kind=description으로 아래 후보 생성이 분기한다.
                        batch[alias] = {
                            "video": video,
                            "transcript_source": "description",
                            "asset_id": None,
                            "corrected": description_text,
                            "raw_text": description_text,
                            "source_kind": EvidenceSourceKind.DESCRIPTION.value,
                        }
                        continue
                    # description 미달: 기존대로 실패. 사유 코드 description_too_short를 남긴다
                    # (T-164 관측 재사용 — transcript_failure_code는 실제 자막 실패 코드를 보존).
                    video.crawl_status = CrawlStatus.FAILED
                    summary["failed_videos"] += 1
                    await _report(
                        status_reporter,
                        f"{label}의 자막을 찾지 못했고 설명도 짧아 건너뜁니다"
                        f"(description_too_short: {len(description_text)}자<{min_length}자). "
                        f"자막 사유: {attempts_line or '없음'}.",
                    )
                    continue
                await _report_stage(
                    stage_reporter,
                    "transcript_fetch",
                    outcome="success",
                    elapsed_ms=elapsed_ms,
                    # G7 조인 위해 stage 이벤트 provider도 canonical로 통일한다
                    # (transcript_attempts·요약 캐시와 동일 어휘 — 리뷰 MINOR-2).
                    provider=outcome.success_provider,
                    item_ref=video.video_id,
                    detail=f"segments={len(transcript.segments)}; 시도: {attempts_line}",
                )
                # 최종 성공 provider·이전 실패 코드를 작업 상태 로그에도 요약 1줄로 남긴다
                # (stage 이벤트는 요약, transcript_attempts는 provider별 상세 — 정합).
                await _report(
                    status_reporter,
                    f"{label} 자막 확보(provider={transcript.source}). 시도: {attempts_line}.",
                )
                raw_text = transcript.to_timestamped_text()
                transcript_source = transcript.source
                raw_asset = await media_store.store_and_record(
                    session,
                    store,
                    asset_type=AssetType.TRANSCRIPT,
                    object_key=f"{video.video_id}/transcript_{transcript.source}.txt",
                    data=raw_text.encode("utf-8"),
                    content_type="text/plain; charset=utf-8",
                    video_id=video.video_id,
                )
                raw_asset_id = raw_asset.id
            # grounding 대조 원천은 교정 전 원본 자막이다(교정본 아님, T-165).
            grounding_raw_text = raw_text
            await _report(status_reporter, f"{label}의 자막을 교정 중입니다.")
            # 긴 영상 대응 절단(D7 미통지 해소): 원 길이→절단 길이를 작업 로그에 남긴다.
            correction_input = raw_text[:_MAX_TRANSCRIPT_CHARS]
            if len(raw_text) > _MAX_TRANSCRIPT_CHARS:
                await _report(
                    status_reporter,
                    f"{label} 자막이 길어 교정 입력을 "
                    f"{len(raw_text)}자→{_MAX_TRANSCRIPT_CHARS}자로 절단했습니다.",
                )
            correction_timeout = get_settings().LLM_TRANSCRIPT_CORRECTION_TIMEOUT_SECONDS
            correction_started = time.monotonic()
            try:
                corrected = await asyncio.wait_for(
                    transcript_correction.correct_transcript(
                        runtime,
                        transcript=correction_input,
                        description=video.description_raw,
                    ),
                    timeout=correction_timeout,
                )
                summary["corrected_videos"] += 1
                await _report_stage(
                    stage_reporter,
                    "correction",
                    outcome="success",
                    started=correction_started,
                    provider=runtime.model,
                    item_ref=video.video_id,
                )
            except TimeoutError:
                # 한 영상의 교정이 시간예산을 넘으면(긴 자막·느린 LLM) 단일 워커를 무한
                # 점유하지 않도록 원본 자막으로 진행하고 다음 영상으로 넘어간다.
                corrected = raw_text
                await _report_stage(
                    stage_reporter,
                    "correction",
                    outcome="failure",
                    started=correction_started,
                    provider=runtime.model,
                    item_ref=video.video_id,
                    detail=f"교정 시간 초과({correction_timeout}s) — 원본 자막으로 진행",
                )
                await _report(
                    status_reporter,
                    f"{label} 자막 교정 시간 초과({correction_timeout}s) — 원본으로 진행합니다.",
                )
            except Exception as exc:  # 교정 실패는 best-effort: 원본 자막으로 진행
                corrected = raw_text
                await _report_stage(
                    stage_reporter,
                    "correction",
                    outcome="failure",
                    started=correction_started,
                    provider=runtime.model,
                    item_ref=video.video_id,
                    detail=f"교정 실패 — 원본 자막으로 진행: {exc}",
                )
                await _report(status_reporter, f"{label} 자막 교정 실패({exc}) — 원본으로 진행합니다.")
            await media_store.store_and_record(
                session,
                store,
                asset_type=AssetType.TRANSCRIPT_CORRECTED,
                object_key=f"{video.video_id}/transcript_corrected.txt",
                data=corrected.encode("utf-8"),
                content_type="text/plain; charset=utf-8",
                video_id=video.video_id,
            )

        batch[alias] = {
            "video": video,
            "transcript_source": transcript_source,
            "asset_id": raw_asset_id,
            "corrected": corrected,
            "raw_text": grounding_raw_text,
        }
    await session.commit()

    if not batch:
        await _report(status_reporter, "교정 가능한 자막이 없어 POI 추출을 건너뜁니다.")
        return summary

    # 2) 교정본을 묶어 POI 배치 추출. 토큰 예산을 넘으면 sub-batch로 나눈다(긴 영상 대응) —
    #    단일 콜이 분당 토큰 한도(TPM)를 넘지 않도록 보장한다.
    budget = max(20_000, get_settings().POI_BATCH_TOKEN_BUDGET)
    items = [(alias, item["corrected"]) for alias, item in batch.items()]
    sub_batches: list[list[tuple[str, str]]] = []
    current: list[tuple[str, str]] = []
    current_tokens = 0
    max_chars = max(1000, 2 * (budget - 2048))
    for alias, corrected in items:
        # 단일 영상이 예산을 넘지 않도록 절단(rate limiter 무한 보류 방지).
        if len(corrected) > max_chars:
            # D7 미통지 해소: 토큰 예산 절단 사실(원 길이→절단 길이)을 1줄 남긴다.
            item_label = batch[alias]["video"].title or batch[alias]["video"].video_id
            await _report(
                status_reporter,
                f"{item_label} POI 입력을 토큰 예산으로 "
                f"{len(corrected)}자→{max_chars}자로 절단했습니다.",
            )
            corrected = corrected[:max_chars]
        tok = gemini_rate_limiter.estimate_tokens(corrected)
        if current and current_tokens + tok > budget:
            sub_batches.append(current)
            current, current_tokens = [], 0
        current.append((alias, corrected))
        current_tokens += tok
    if current:
        sub_batches.append(current)
    pois = []
    extract_started = time.monotonic()
    sub_index = 0
    try:
        for sub_index, sub in enumerate(sub_batches, start=1):
            await _report(
                status_reporter, f"동영상 {len(sub)}개를 묶어 POI를 추출 중입니다."
            )
            extract_started = time.monotonic()
            extracted = await batch_poi.extract_batch(runtime, sub)
            pois.extend(extracted)
            await _report_stage(
                stage_reporter,
                "poi_extract",
                outcome="success",
                started=extract_started,
                provider=runtime.model,
                attempt=sub_index,
                detail=f"videos={len(sub)}, pois={len(extracted)}",
            )
    except gemini_rate_limiter.GeminiQuotaExceeded as exc:
        # 일일 쿼터 소진 → 하드 실패 대신 보류(교정본은 저장됨, 영상은 DISCOVERED 유지로
        # 다음 PT일/수동 재실행 시 재처리). 후보는 생성하지 않는다.
        await _report_stage(
            stage_reporter,
            "poi_extract",
            outcome="deferred",
            started=extract_started,
            provider=runtime.model,
            attempt=sub_index,
            detail=f"일일 쿼터 보류: {exc}",
        )
        await _report(status_reporter, f"Gemini 일일 한도로 POI 추출을 보류합니다: {exc}")
        summary["quota_deferred"] = True
        return summary
    except llm_client.LlmRequestError as exc:
        # Google 측 429(키 쿼터 소진)도 하드 실패 대신 보류로 처리한다(작업 실패 스팸 방지).
        # 그 외 LLM 오류는 실제 실패로 전파한다.
        message = str(exc)
        # status_code는 이제 재시도 소진 경로에서도 신뢰 가능하다(gemini/deepseek_client가
        # last_status를 보존) — bare "429" 부분일치는 상세 detail이 풍부해진 메시지에서
        # URL/응답 텍스트에 우연히 "429"가 섞여 오탐(실제 실패를 쿼터 보류로 묻음)할 수
        # 있어 "status=429" 형식으로 좁힌다("quota"는 상태코드 무관 provider 표현이라 유지).
        if exc.status_code == 429 or "status=429" in message or "quota" in message.lower():
            await _report_stage(
                stage_reporter,
                "poi_extract",
                outcome="deferred",
                started=extract_started,
                provider=runtime.model,
                attempt=sub_index,
                detail=f"쿼터(429) 보류: {exc}",
            )
            await _report(
                status_reporter, f"Gemini 쿼터(429)로 POI 추출을 보류합니다: {exc}"
            )
            summary["quota_deferred"] = True
            return summary
        await _report_stage(
            stage_reporter,
            "poi_extract",
            outcome="failure",
            started=extract_started,
            provider=runtime.model,
            attempt=sub_index,
            detail=message,
        )
        raise
    except Exception as exc:
        await _report_stage(
            stage_reporter,
            "poi_extract",
            outcome="failure",
            started=extract_started,
            provider=runtime.model,
            attempt=sub_index,
            detail=str(exc),
        )
        raise

    # 3) 결과를 영상별 needs_review 후보로 생성. (영상, 정규화 장소명) 중복은 건너뛴다.
    #    멱등성(부분 재실행/재시작 시 중복 후보 방지)에 더해, 정규화 이름 기준이라 같은
    #    영상 내 "성심당/성심당 본점" 같은 변형 표기가 별개 후보로 흩어지지 않는다(D6,
    #    로드맵 PR-14 절차 2). soft delete된 후보는 dedup 기준에서 제외한다(T-160/B1 절차 2 —
    #    재추출 시 새 후보로 검수 큐에 재등장할 수 있고 영구 억제는 `ignored`·영상 제외 담당).
    #    dedup은 source_kind 우선순위로 **비대칭** 처리한다(자막 우선순위 역전 방지): 같은
    #    pair에 같은/상위 우선 소스 후보가 있으면 새 후보를 억제하고, 새 상위 소스 후보(예:
    #    자막 복구 후 transcript)가 기존 미검수 하위 소스 후보(description)만 만나면 그 하위
    #    후보를 supersede(soft delete)하고 새 후보를 만든다. 저품질 description 후보가 고품질
    #    transcript 후보를 영구 차단하던 문제를 막는다.
    #    실제 dedup·grounding·evidence·dirty outbox 로직은 `_persist_candidates`(T-173
    #    refactor)에 공용화돼 있다 — visual(신규 프레임 비전 job)도 같은 헬퍼를 쓴다.
    created_candidates = await _persist_candidates(
        session,
        batch=batch,
        pois=pois,
        normalized_default_category=normalized_default_category,
    )
    summary["created_candidates"] += len(created_candidates)

    for item in batch.values():
        video = item["video"]
        if video.crawl_status != CrawlStatus.FAILED:
            video.crawl_status = CrawlStatus.SUMMARIZED
    summary["processed_videos"] = len(batch)
    await session.commit()
    await _report(
        status_reporter,
        f"POI 배치 추출 완료 — 영상 {len(batch)}개에서 후보 {summary['created_candidates']}개 생성.",
    )

    # 4) 새 후보 지오코딩(자동 확정/검수 큐). 카테고리 8자리 코드는 evidence 값 그대로.
    #    단, 해외(is_domestic=False)는 지오코딩/자동확정을 생략하고 needs_review로만 남긴다
    #    (이 서비스는 국내 여행지만 다룬다 — 기록은 남기고 사용자가 검수에서 재시도/제외).
    geocode_targets = [c for c in created_candidates if c.is_domestic is not False]
    foreign_count = len(created_candidates) - len(geocode_targets)
    # 정상 완료 summary는 created = matched + needs_review + state_changed_skip으로 분할한다.
    summary["needs_review_candidates"] += foreign_count
    if foreign_count:
        await _report(
            status_reporter,
            f"해외로 판정된 후보 {foreign_count}개는 지오코딩을 생략하고 검수 큐에 남깁니다.",
        )
    if geocode_targets:
        from ktc.etl import postprocess_service  # 지연 import(순환 회피)

        geocode_started = time.monotonic()
        try:
            geo = await postprocess_service.geocode_candidates(
                session, geocode_targets, status_reporter=status_reporter
            )
        except Exception as exc:
            await _report_stage(
                stage_reporter,
                "geocode",
                outcome="failure",
                started=geocode_started,
                detail=str(exc),
            )
            raise
        summary["matched_places"] += geo.get("matched_places", 0)
        summary["needs_review_candidates"] += geo.get("needs_review_candidates", 0)
        skipped_state_changed = geo.get("skipped_state_changed_candidates", 0)
        summary["skipped_state_changed_candidates"] += skipped_state_changed
        await _report_stage(
            stage_reporter,
            "geocode",
            outcome="success",
            started=geocode_started,
            detail=(
                f"candidates={len(geocode_targets)}, "
                f"created_candidates={summary['created_candidates']}, "
                f"geocode_targets={len(geocode_targets)}, "
                f"foreign_needs_review={foreign_count}, "
                f"matched={summary['matched_places']}, "
                f"needs_review={summary['needs_review_candidates']}, "
                "skipped_state_changed_candidates="
                f"{summary['skipped_state_changed_candidates']}"
            ),
        )
    await _report(
        status_reporter,
        "POI 후보 처리 집계 — "
        f"전체 {summary['created_candidates']}개, "
        f"확정 {summary['matched_places']}개, "
        f"검수 필요 {summary['needs_review_candidates']}개(해외 {foreign_count}개 포함), "
        "사용자 처리로 건너뜀 "
        f"{summary['skipped_state_changed_candidates']}개입니다.",
    )
    return summary
