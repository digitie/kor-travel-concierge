"""시간이 모자라 받아쓰지 못한 영상을 다음 작업이 이어받는 규칙.

끝없이 이어지거나, 막힌 요청을 계속 보내거나, 같은 작업이 두 번 이어지면 안 된다.
"""

from __future__ import annotations

import asyncio
import json

import pytest
from sqlalchemy import select
from sqlalchemy.exc import OperationalError

from ktc.dagster import runtime
from ktc.etl import batch_poi, batch_poi_service, postprocess_service, transcript_correction
from ktc.etl.media_store import InMemoryMediaStore
from ktc.etl.transcript import TranscriptAttempt, TranscriptOutcome, TranscriptResult, TranscriptSegment
from ktc.jobs import execution, handlers
from ktc.models import (
    LANE_BATCH,
    LANE_INTERACTIVE,
    CrawlRun,
    ExtractedPlaceCandidate,
    MatchStatus,
    RunState,
    TravelPlace,
    YoutubeVideo,
)
from ktc.services import crawl_run_service
from tests.crawl_harness import run_pending

LONG = "설명만으로도 후보를 뽑을 만큼 긴 글입니다. " * 20
FORCED = {"start_stage": "transcript", "force_whisper": True, "whisper_model": "small"}


def _attempt(video_id: str, outcome: str = "success") -> TranscriptAttempt:
    return TranscriptAttempt(
        provider="whisper",
        outcome=outcome,
        detail=None if outcome == "success" else "가짜 실패",
        result=TranscriptResult(
            video_id=video_id, source="whisper", segments=[TranscriptSegment(0.0, "가짜 말")]
        ) if outcome == "success" else None,
    )


@pytest.fixture
def outcomes() -> dict[str, str]:
    """영상 이름 → 받아쓰기 결과. "captions"는 자막 요청의 결과다."""
    return {}


@pytest.fixture
async def heard(session, monkeypatch, outcomes):
    """작업마다 첫 영상만 받아쓸 시간이 있다. 받아쓴 (영상, 모델)을 모은다."""
    for video_id in ("v1", "v2", "v3"):
        session.add(YoutubeVideo(
            video_id=video_id, title=video_id, url=f"https://youtu.be/{video_id}", channel_id="UC1",
            description_raw=LONG,
        ))
    await session.commit()
    settings = batch_poi_service.get_settings().model_copy(
        update={"KTC_DAGSTER_MAX_RUNTIME_SECONDS": 60, "WHISPER_VIDEO_TIMEOUT_SECONDS": 50}
    )
    monkeypatch.setattr(batch_poi_service, "get_settings", lambda: settings)
    monkeypatch.setattr(postprocess_service, "_make_media_store", lambda settings: InMemoryMediaStore())

    async def same(runtime, *, transcript, **kwargs):
        return transcript

    async def no_places(runtime, items, **kwargs):
        return []

    monkeypatch.setattr(transcript_correction, "correct_transcript", same)
    monkeypatch.setattr(batch_poi, "extract_batch", no_places)
    calls: list[tuple[str, str | None]] = []

    def forced(model_size):
        async def fetch(video_id: str) -> TranscriptAttempt:
            calls.append((video_id, model_size))
            return _attempt(video_id, outcomes.get(video_id, "success"))
        return fetch

    async def captions(video_id: str) -> TranscriptOutcome:
        return TranscriptOutcome(result=None, attempts=[
            TranscriptAttempt(provider="yt_dlp", outcome=outcomes.get("captions", "no_captions"))
        ])

    monkeypatch.setattr(postprocess_service, "_whisper_forced_transcript_fetcher", forced)
    monkeypatch.setattr(postprocess_service, "_default_caption_fetcher", captions)
    monkeypatch.setattr(postprocess_service, "_default_whisper_fetcher", forced(None))
    return calls


async def _start(session, payload=None, **kwargs) -> int:
    run = await crawl_run_service.create_run(
        session, job_type="poi_batch", source="web",
        payload={"video_ids": ["v1", "v2", "v3"], **(payload or {})}, **kwargs,
    )
    return run.id


async def _runs(session_factory) -> list[CrawlRun]:
    async with session_factory() as fresh:
        return list(await fresh.scalars(select(CrawlRun).order_by(CrawlRun.id)))


async def _statuses(session_factory) -> dict[str, str]:
    async with session_factory() as fresh:
        rows = await fresh.execute(select(YoutubeVideo.video_id, YoutubeVideo.crawl_status))
        return {video_id: str(getattr(status, "value", status)) for video_id, status in rows}


async def test_each_job_leaves_fewer_videos_and_keeps_the_request(session, session_factory, heard):
    """영상마다 한 번씩, 고른 모델로 받아쓰고 끝난다. 이어받을 것이 없으면 새 작업도 없다."""
    (await session.get(YoutubeVideo, "v3")).crawl_status = "done"  # 전에 끝난 영상도 다시 받아쓴다.
    first = await _start(session, FORCED, lane=LANE_INTERACTIVE)

    for _ in range(3):
        assert await run_pending(session_factory) is not None
    assert await run_pending(session_factory) is None

    runs = await _runs(session_factory)
    assert [run.state for run in runs] == [RunState.DONE] * 3
    assert sorted(heard) == [("v1", "small"), ("v2", "small"), ("v3", "small")]
    left = [handlers.load_payload(run) for run in runs]
    assert [len(payload["video_ids"]) for payload in left] == [3, 2, 1]
    for before, after, count in ((runs[0], left[1], 1), (runs[1], left[2], 2)):
        assert {key: after[key] for key in FORCED} == FORCED
        assert (after["source_job_id"], after["followup_root"], after["followups"]) == (before.id, first, count)
        assert f"다음 작업 #{before.id + 1}" in before.current_message
    # 사람이 누른 작업에서 이어졌어도 묶음 줄에서 기다린다.
    assert [run.lane for run in runs] == [LANE_INTERACTIVE, LANE_BATCH, LANE_BATCH]
    assert set((await _statuses(session_factory)).values()) == {"done"}


@pytest.mark.parametrize("failure", ["download_error", "parse_error"])
async def test_a_failed_first_video_is_not_tried_again(session, session_factory, heard, outcomes, failure):
    """시간·메모리 한도를 넘긴 받아쓰기다. 설명이 길어도 실패로 남고 다음 작업의 대상에서 빠진다."""
    outcomes.update(dict.fromkeys(("v1", "v2", "v3"), failure))
    await _start(session)

    while await run_pending(session_factory) is not None:
        assert len(heard) <= 3
    # 모두 실패해도 영상마다 한 번만 하고 끝난다.
    assert sorted(video_id for video_id, _ in heard) == ["v1", "v2", "v3"]
    assert len(await _runs(session_factory)) == 3
    assert set((await _statuses(session_factory)).values()) == {"failed"}


@pytest.mark.parametrize("where", ["whisper", "captions"])
@pytest.mark.parametrize("reason", ["blocked", "rate_limited"])
async def test_a_block_stops_the_chain(session, session_factory, heard, outcomes, monkeypatch, where, reason):
    outcomes.update({"captions": reason} if where == "captions" else dict.fromkeys(("v1", "v2", "v3"), reason))
    if where == "whisper":  # 시간이 넉넉해도 막힌 뒤에는 남은 영상을 요청하지 않는다.
        plenty = batch_poi_service.get_settings().model_copy(update={"KTC_DAGSTER_MAX_RUNTIME_SECONDS": 21_600})
        monkeypatch.setattr(batch_poi_service, "get_settings", lambda: plenty)
    await _start(session)

    await run_pending(session_factory)

    (run,) = await _runs(session_factory)
    assert len(heard) == 1 and await run_pending(session_factory) is None
    assert "영상 2개를 받아쓰지 못하고 멈췄습니다. YouTube가 요청을 막았습니다" in run.current_message
    # 처음 보는 영상으로 두면 주기 수집이 저절로 다시 넣는다.
    # 막힌 영상은 설명이 길어도 실패로 남는다. 자막만 막혔으면 받아쓴 첫 영상은 끝난다.
    first = "failed" if where == "whisper" else "done"
    assert sorted((await _statuses(session_factory)).values()) == [first, "failed", "failed"]


async def test_the_chain_has_an_end(session, session_factory, heard):
    await _start(session, {**FORCED, "followups": handlers.MAX_FOLLOWUPS})

    await run_pending(session_factory)

    (run,) = await _runs(session_factory)
    assert "영상 2개를 받아쓰지 못하고 멈췄습니다" in run.current_message and "상한(10번)" in run.current_message
    assert json.loads(run.result_json)["postponed_reason"].startswith("이어서 만든 작업이 상한")


async def test_the_chain_stops_when_nothing_was_done(session, session_factory, heard, monkeypatch):
    async def nothing(*args, videos, **kwargs):
        return {"postponed_video_ids": [video.video_id for video in videos]}

    monkeypatch.setattr(batch_poi_service, "process_video_batch", nothing)
    await _start(session)

    await run_pending(session_factory)

    (run,) = await _runs(session_factory)
    assert "영상 3개를 받아쓰지 못하고 멈췄습니다" in run.current_message
    assert "남은 영상이 줄지 않았습니다" in run.current_message


@pytest.mark.parametrize("late", [False, True])
async def test_a_stopped_job_is_not_continued(session, session_factory, heard, monkeypatch, late):
    """도는 중에 멈춘 작업도, 일을 마치는 순간에 중지 요청이 온 작업도 잇지 않는다."""
    run_id = await _start(session, FORCED)

    async def ask_to_stop(runtime, items, **kwargs):
        async with session_factory() as other:
            await crawl_run_service.request_cancel(other, run_id)
        if not late:
            await asyncio.sleep(30)
        return []

    monkeypatch.setattr(batch_poi, "extract_batch", ask_to_stop)

    await run_pending(session_factory, heartbeat_interval_seconds=60 if late else 0.01)

    (run,) = await _runs(session_factory)
    assert run.state == (RunState.DONE if late else RunState.CANCELLED)
    if late:
        assert "중지 요청을 받았습니다" in run.current_message


async def test_a_retried_job_is_continued_once(session, session_factory, heard, monkeypatch):
    """완료를 저장하다 연결이 끊기면 다음 작업도 함께 없던 일이 되고, 다시 돌 때 하나만 만든다."""
    await _start(session, FORCED)
    real, lost = crawl_run_service.mark_done, []

    async def lose_once(work, *args, **kwargs):
        if not lost:
            lost.append(await work.scalar(select(CrawlRun.id).order_by(CrawlRun.id.desc()).limit(1)))
            raise OperationalError(None, None, ConnectionResetError("connection lost"))
        await real(work, *args, **kwargs)

    monkeypatch.setattr(crawl_run_service, "mark_done", lose_once)
    monkeypatch.setattr(execution, "retry_delay", lambda attempt: 0)

    first = await run_pending(session_factory)
    assert lost == [first + 1]  # 다음 작업을 만든 뒤에 끊겼다.
    assert [run.state for run in await _runs(session_factory)] == [RunState.PENDING]
    assert await run_pending(session_factory) == first

    runs = await _runs(session_factory)
    assert [run.state for run in runs] == [RunState.DONE, RunState.PENDING]


async def test_restart_waits_for_the_following_job(session, session_factory, heard):
    first = await _start(session, FORCED)
    await run_pending(session_factory)
    second = (await _runs(session_factory))[1].id
    await run_pending(session_factory)
    third = (await _runs(session_factory))[2].id

    for origin in (first, second):  # 손자 작업이 남아 있어도 막는다.
        with pytest.raises(ValueError, match=f"#{third}"):
            await crawl_run_service.create_restart_run(session, origin, source="web")
        await session.rollback()
    await run_pending(session_factory)

    again, created = await crawl_run_service.create_restart_run(session, second, source="web")
    payload = handlers.load_payload(again)
    # 사람이 다시 시작하면 새로 센다.
    assert created and "followups" not in payload and payload["followup_root"] == first

    # 다시 시작한 작업이 또 이어져도 처음 작업의 다시 시작을 막는다.
    await run_pending(session_factory)
    following = (await _runs(session_factory))[-1].id
    assert following > again.id
    with pytest.raises(ValueError, match=f"#{following}"):
        await crawl_run_service.create_restart_run(session, first, source="web")


async def test_a_failed_video_is_finished_when_a_retry_succeeds(session, session_factory, heard, outcomes):
    """실패한 영상을 다시 받아쓰면 완료가 되고, 그 뒤의 일반 작업은 다시 받아쓰지 않는다."""
    seen = []
    for outcome, payload in (("parse_error", {}), ("success", {}), ("success", {})):
        outcomes["v1"] = outcome
        await _start(session, {**payload, "video_ids": ["v1"]})
        await run_pending(session_factory)
        seen.append((len(heard), (await _statuses(session_factory))["v1"]))

    assert seen == [(1, "failed"), (2, "done"), (2, "done")]


async def test_the_following_job_waits_behind_others(session, session_factory, heard):
    await _start(session, FORCED)
    waiting = [
        (await crawl_run_service.create_run(session, job_type="harvest", source="web")).id for _ in range(2)
    ]

    await run_pending(session_factory)

    rows = await runtime.page(session_factory, lane=LANE_BATCH)
    following = max(run.id for run in await _runs(session_factory))
    assert [row.id for row in rows] == [*waiting, following]


async def _finished_by_description(session) -> None:
    """설명만으로 끝난 v1: 확정한 장소, 제외한 장소, 아직 검수하지 않은 후보 둘."""
    place = TravelPlace(name="확정 장소", latitude=37.5, longitude=127.0)
    session.add(place)
    await session.flush()
    for name, status in (
        ("확정 장소", MatchStatus.USER_CORRECTED), ("제외 장소", MatchStatus.IGNORED),
        ("검수 장소", MatchStatus.NEEDS_REVIEW), ("설명에만 있는 장소", MatchStatus.NEEDS_REVIEW),
    ):
        session.add(ExtractedPlaceCandidate(
            video_id="v1", source_kind="description", source_text=name, ai_place_name=name, match_status=status,
            matched_place_id=place.place_id if status == MatchStatus.USER_CORRECTED else None,
        ))
    (await session.get(YoutubeVideo, "v1")).crawl_status = "done"
    await session.commit()


async def _candidates(session_factory) -> dict[int, tuple]:
    async with session_factory() as fresh:
        rows = await fresh.scalars(select(ExtractedPlaceCandidate).order_by(ExtractedPlaceCandidate.id))
        return {
            row.id: (row.ai_place_name, row.source_kind, str(row.match_status), row.matched_place_id,
                     row.state_revision, row.deleted_at)
            for row in rows
        }


@pytest.mark.parametrize("payload", [FORCED, {"start_stage": "transcript"}])
@pytest.mark.parametrize("failure", ["blocked", "rate_limited", "download_error", "parse_error", "no_captions"])
async def test_reprocessing_without_a_transcript_changes_nothing(
    session, session_factory, heard, outcomes, monkeypatch, payload, failure
):
    await _finished_by_description(session)
    before = await _candidates(session_factory)
    outcomes["v1"] = failure

    async def must_not_run(*args, **kwargs):
        raise AssertionError("받아쓰지 못했으면 후보를 다시 뽑지 않는다")

    monkeypatch.setattr(batch_poi, "extract_batch", must_not_run)
    await _start(session, {**payload, "video_ids": ["v1"]})

    await run_pending(session_factory)

    assert [run.state for run in await _runs(session_factory)] == [RunState.DONE]
    [run] = await _runs(session_factory)
    assert "처리하지 못한 영상이 1개 있습니다" in run.current_message
    assert heard and await _candidates(session_factory) == before
    assert (await _statuses(session_factory))["v1"] == "done"


async def test_reprocessing_keeps_decisions_and_makes_no_duplicates(
    session, session_factory, heard, monkeypatch
):
    """두 번 다시 처리해도 확정·제외는 그대로고, 이름마다 살아 있는 후보는 하나다."""
    await _finished_by_description(session)
    before = await _candidates(session_factory)
    names = ("확정 장소", "제외 장소", "검수 장소", "새 장소")

    async def places(runtime, items, **kwargs):
        return [batch_poi.BatchExtractedPOI(video_id=items[0][0], official_name=name, is_domestic=True)
                for name in names]

    async def no_geocode(session_, candidates, **kwargs):
        return {"matched_places": 0, "needs_review_candidates": len(candidates)}

    monkeypatch.setattr(batch_poi, "extract_batch", places)
    monkeypatch.setattr(postprocess_service, "geocode_candidates", no_geocode)
    seen = []
    for _ in range(2):
        await _start(session, {**FORCED, "video_ids": ["v1"]})
        await run_pending(session_factory)
        seen.append(await _candidates(session_factory))

    after = seen[0]
    assert seen[1] == after  # 두 번째에는 아무것도 바뀌지 않는다.
    confirmed, ignored, waiting, only_described = before
    for kept in (confirmed, ignored, only_described):
        assert after[kept] == before[kept]
    alive = [row[0] for row in after.values() if row[5] is None]
    assert sorted(alive) == sorted([*names, "설명에만 있는 장소"])
    # 검수하지 않은 설명 후보만 같은 이름의 자막 후보로 바뀐다.
    assert after[waiting][5] is not None
    assert [row[1] for row in after.values() if row[0] == "검수 장소"] == ["description", "transcript"]
