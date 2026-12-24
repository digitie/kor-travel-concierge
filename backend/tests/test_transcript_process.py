"""자막 프로세스의 동시성·메모리 한도·취소 회수를 실제 자식으로 검증한다."""

import asyncio
import json
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest
from ktc.etl import process_slots, transcript, transcript_process


@pytest.fixture
def settings(monkeypatch, tmp_path):
    value = SimpleNamespace(
        CRAWL_MAX_CONCURRENT_VIDEOS=3,
        KTC_TRANSCRIPT_SLOT_DIR=str(tmp_path / "slots"),
        WHISPER_MAX_MEMORY_MB=1024,
        WHISPER_TIMEOUT_SECONDS=10,
        WHISPER_VIDEO_TIMEOUT_SECONDS=60,
    )
    monkeypatch.setattr(transcript_process, "get_settings", lambda: value)
    monkeypatch.setattr(transcript_process, "_whisper_slots", asyncio.Semaphore(1))
    monkeypatch.setattr(transcript_process, "_caption_slots", None)
    return value


def _fake_child(monkeypatch, answer, *, seconds=0.05):
    """실제 감시자 아래에서 `answer(작업, 인자)`를 결과로 쓰는 자식을 띄우고 부른 순서를 남긴다."""
    original = asyncio.create_subprocess_exec
    calls = []

    async def spawn(*args, **kwargs):
        output, kind, *rest = args[12:]
        calls.append((kind, rest))
        data = answer(kind, rest)
        script = (
            f"import time,pathlib; time.sleep({seconds}); "
            f"pathlib.Path({output!r}).write_text({json.dumps(data)!r})"
        )
        process = await original(*args[:9], sys.executable, "-c", script, **kwargs)
        assert (kwargs["env"].get("MALLOC_ARENA_MAX") == "1") == kind.startswith("whisper-")
        calls[-1] += (process, Path(kwargs["env"]["TMPDIR"]))
        return process

    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
    return calls


def _speech(kind, rest):
    if kind == "whisper-audio":
        return {"parts": [[0, 160_000], [160_000, 320_000], [320_000, 400_000]]}
    start = int(rest[1]) / 16_000
    return {"segments": [[start + 1, f"{start:.0f}초 말"]], "language": "ko"}


@pytest.mark.asyncio
async def test_parts_join_in_order_and_two_lanes_share_one_process(monkeypatch, settings):
    monkeypatch.setattr(transcript_process, "_YIELD_SECONDS", 0.01)
    calls = _fake_child(monkeypatch, _speech)
    active = maximum = 0
    reserve = process_slots.reserve

    @asynccontextmanager
    async def counted(*args, **kwargs):
        nonlocal active, maximum
        async with reserve(*args, **kwargs) as held:
            active += 1
            maximum = max(maximum, active)
            try:
                yield held
            finally:
                active -= 1

    monkeypatch.setattr(process_slots, "reserve", counted)

    results = await asyncio.gather(
        transcript_process.transcribe_whisper_parts("one", model_size="small"),
        transcript_process.transcribe_whisper_parts("two", model_size="small"),
    )

    assert maximum == 1
    for result in results:
        assert result.succeeded and result.language == "ko"
        assert [(item.start, item.text) for item in result.result.segments] == [
            (1, "0초 말"), (11, "10초 말"), (21, "20초 말"),
        ]
    parts = [rest for kind, rest, *_ in calls if kind == "whisper-part" and rest[3] == "small"]
    # 첫 조각만 언어를 알아내고 모델을 받는다.
    assert sorted((rest[1], rest[4], rest[5]) for rest in parts) == sorted(
        2 * [("0", "", ""), ("160000", "ko", "cached"), ("320000", "ko", "cached")]
    )


@pytest.mark.asyncio
async def test_caption_request_gets_its_turn_between_parts(monkeypatch, settings):
    """받아쓰기는 실행 자리를 모두 쓴다. 끝까지 쥐고 있으면 다른 실행의 자막 요청이 시간 초과로 실패한다."""
    calls = _fake_child(monkeypatch, lambda kind, rest: (
        {"provider": "yt_dlp", "outcome": "no_captions", "result": None}
        if kind == "yt_dlp" else _speech(kind, rest)
    ), seconds=0.3)
    whisper = asyncio.create_task(transcript_process.transcribe_whisper_parts("long"))
    while not any(kind == "whisper-part" for kind, *_ in calls):
        await asyncio.sleep(0.01)

    caption = await transcript_process.run_provider_process("yt_dlp", "short")

    assert caption.outcome == "no_captions" and not whisper.done()
    assert (await whisper).succeeded
    assert [kind for kind, *_ in calls] == [
        "whisper-audio", "whisper-part", "yt_dlp", "whisper-part", "whisper-part",
    ]


@pytest.mark.asyncio
async def test_failed_or_stopped_part_leaves_nothing_and_retry_starts_over(monkeypatch, settings):
    monkeypatch.setattr(transcript_process, "_YIELD_SECONDS", 0.01)
    broken = True

    def answer(kind, rest):
        if broken and kind == "whisper-part" and rest[1] == "160000":
            return {"failed": ["parse_error", "RuntimeError: 가짜 오류"]}
        return _speech(kind, rest)

    calls = _fake_child(monkeypatch, answer)
    failed = await transcript_process.transcribe_whisper_parts("video")
    assert (failed.outcome, failed.result) == ("parse_error", None)
    assert failed.detail == "2/3번째 조각: RuntimeError: 가짜 오류"
    assert not any(directory.exists() for *_, directory in calls)

    task = asyncio.create_task(transcript_process.transcribe_whisper_parts("video"))
    before = len(calls)
    while len(calls) < before + 2 or len(calls[-1]) < 4:
        await asyncio.sleep(0.01)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert calls[-1][2].returncode is not None
    assert not any(directory.exists() for *_, directory in calls)

    broken, before = False, len(calls)
    again = await transcript_process.transcribe_whisper_parts("video")
    assert len(again.result.segments) == 3
    assert [kind for kind, *_ in calls[before:]] == ["whisper-audio"] + 3 * ["whisper-part"]


@pytest.mark.asyncio
async def test_long_audio_may_exceed_the_step_limit_but_not_the_video_limit(monkeypatch, settings):
    monkeypatch.setattr(transcript_process, "_YIELD_SECONDS", 0.01)
    _fake_child(monkeypatch, _speech, seconds=0.5)
    settings.WHISPER_TIMEOUT_SECONDS = 1.5
    assert (await transcript_process.transcribe_whisper_parts("video")).duration_ms > 1_500

    settings.WHISPER_VIDEO_TIMEOUT_SECONDS = 1
    with pytest.raises(TimeoutError, match="한도 초과"):
        await transcript_process.transcribe_whisper_parts("video")


@pytest.mark.asyncio
@pytest.mark.parametrize("reason", ["memory", "timeout", "cancel"])
async def test_limit_or_cancel_reaps_process_group_and_temp_files(
    tmp_path, monkeypatch, settings, reason
):
    original = asyncio.create_subprocess_exec
    ready = tmp_path / "ready"
    processes = []
    directories = []
    if reason == "memory":
        settings.WHISPER_MAX_MEMORY_MB = 128
    if reason == "timeout":
        settings.WHISPER_TIMEOUT_SECONDS = 0.3

    async def spawn(*args, **kwargs):
        directories.append(Path(kwargs["env"]["TMPDIR"]))
        script = """
import subprocess, sys, pathlib, time
child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
pathlib.Path(sys.argv[1]).write_text(str(child.pid))
payload = bytearray(160 * 1024 * 1024)
time.sleep(60)
"""
        process = await original(
            *args[:9], sys.executable, "-c", script, str(ready), **kwargs
        )
        processes.append(process)
        return process

    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
    task = asyncio.create_task(
        transcript_process.transcribe_whisper_parts("video")
    )
    for _ in range(100):
        if ready.exists():
            break
        await asyncio.sleep(0.01)
    assert ready.exists()
    if reason == "cancel":
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    else:
        with pytest.raises((RuntimeError, TimeoutError), match="한도 초과"):
            await task
    assert processes[0].returncode is not None
    child_status = Path("/proc") / ready.read_text() / "status"
    if child_status.exists():
        assert "State:\tZ" in child_status.read_text()
    assert all(not directory.exists() for directory in directories)


@pytest.mark.asyncio
async def test_async_chain_preserves_provider_order_and_failure_fallback(monkeypatch):
    calls = []

    async def attempt(provider, video_id, **kwargs):
        calls.append(provider)
        return transcript.TranscriptAttempt(provider=provider, outcome="blocked")

    monkeypatch.setattr(transcript_process, "run_provider_process", attempt)

    async def parts(video_id, *, model_size):
        return await attempt("whisper", video_id)

    monkeypatch.setattr(transcript_process, "transcribe_whisper_parts", parts)
    monkeypatch.setenv("TRANSCRIPT_WHISPER_ENABLED", "true")
    monkeypatch.setattr(
        transcript,
        "_resolve_provider_chain",
        lambda: (
            transcript.transcribe_via_whisper,
            transcript.fetch_via_ytdlp,
            transcript.fetch_via_transcript_api,
        ),
    )
    outcome = await transcript.fetch_transcript_async("video")
    assert calls == ["whisper", "yt_dlp", "youtube_transcript_api"]
    assert [a.sequence for a in outcome.attempts] == [1, 2, 3]
    assert not outcome.succeeded
