"""자막·전사를 격리 실행하고 취소 시 다운로드·FFmpeg까지 회수한다."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import signal
import sys
import tempfile
import time
from dataclasses import asdict
from pathlib import Path
from typing import Any

from kortravelcommon.process_guard import group_rss_mb

from ktc.core.config import get_settings

# Common `process_guard` 감시자가 자식에게 감시자 PID를 알리는 환경 변수 이름(자식 `protect_child`와 같아야 한다).
GUARD_PID_ENV = "KTC_PROVIDER_GUARD_PID"

logger = logging.getLogger(__name__)

_YIELD_SECONDS = 1.0

# 알아듣기 어려운 곳을 여러 번 다시 풀면 해제한 메모리가 조각나 남아 최고치가 두 배가 된다(978 → 453MiB).
# 큰 덩어리를 쓰고 나면 바로 돌려주게 한다. 받아쓴 글은 달라지지 않는다.
_WHISPER_ENV = {
    "MALLOC_ARENA_MAX": "1",
    "MALLOC_MMAP_THRESHOLD_": "131072",
    "MALLOC_TRIM_THRESHOLD_": "131072",
}

# 두 worker lane 및 harvest/poi_batch가 동일한 상한을 공유한다.
_whisper_slots = asyncio.Semaphore(1)
_caption_slots: asyncio.Semaphore | None = None


async def _stop_group(process: asyncio.subprocess.Process) -> None:
    """정상 종료 신호를 먼저 보내고 응답하지 않는 자식만 회수한다."""
    # 종료된 group ID는 재사용될 수 있다. 남은 손자는 살아 있는 supervisor가 회수한다.
    if process.returncode is not None:
        return
    try:
        os.killpg(process.pid, signal.SIGTERM)
    except ProcessLookupError:
        pass
    try:
        await asyncio.wait_for(process.wait(), timeout=3)
    except asyncio.TimeoutError:
        pass
    # supervisor가 종료되면 자체 pidfd 회수/PDEATHSIG가 자식을 정리한다.
    if process.returncode is not None:
        return
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    await process.wait()


async def run_provider_process(provider: str, video_id: str):
    """자막 provider 하나를 자식 프로세스에서 돌리고 결과만 작은 JSON으로 받는다."""
    from ktc.etl.transcript import (
        TranscriptAttempt,
        TranscriptResult,
        TranscriptSegment,
    )

    with tempfile.TemporaryDirectory(prefix="ktc-transcript-") as work_dir:
        data = await _run_child([provider, video_id], work_dir, whisper=False, timeout=120)
    result = data.pop("result")
    if result is not None:
        result["segments"] = [TranscriptSegment(**segment) for segment in result["segments"]]
        result = TranscriptResult(**result)
    return TranscriptAttempt(**data, result=result)


async def transcribe_whisper_parts(video_id: str, *, model_size: str | None = None):
    """소리를 조각으로 나눠 조각마다 새 자식 프로세스에서 전사한다.

    조각이 끝날 때마다 메모리와 실행 자리를 돌려주므로, 긴 영상을 받아쓰는 동안에도 다른 실행의 자막 요청은
    조각 하나만큼만 기다린다. 조각은 임시 폴더에만 있다. 도중에 실패하거나 취소되면 모두 지우고, 다시 하면
    처음부터 한다. 앞부분만 받아쓴 결과는 돌려주지 않는다.
    """
    from ktc.etl.transcript import (
        TranscriptAttempt,
        TranscriptOutcomeCode,
        TranscriptProviderName,
        TranscriptResult,
        TranscriptSegment,
        _dist_version,
        _elapsed_ms,
        resolve_whisper_model,
    )

    settings = get_settings()
    started = time.monotonic()
    model = resolve_whisper_model(model_size)

    def done(outcome: str, *, detail: str | None = None, result: TranscriptResult | None = None):
        return TranscriptAttempt(
            provider=TranscriptProviderName.WHISPER.value,
            outcome=outcome,
            detail=detail,
            result=result,
            language=result.language if result else None,
            duration_ms=_elapsed_ms(started),
            tool_version=_dist_version("faster-whisper"),
        )

    with tempfile.TemporaryDirectory(prefix="ktc-transcript-") as work_dir:

        async def step(*args: str) -> dict[str, Any]:
            limit = settings.WHISPER_VIDEO_TIMEOUT_SECONDS
            left = limit - (time.monotonic() - started)
            if left <= 0:
                raise TimeoutError(f"영상 하나의 받아쓰기 시간 한도 초과({limit}초)")
            return await _run_child(
                list(args), work_dir, whisper=True,
                timeout=min(settings.WHISPER_TIMEOUT_SECONDS, left),
            )

        pcm = str(Path(work_dir) / "audio.pcm")
        prepared = await step("whisper-audio", video_id, pcm)
        if "failed" in prepared:
            code, detail = prepared["failed"]
            return done(code, detail=detail)
        parts = prepared["parts"]
        segments: list[TranscriptSegment] = []
        language = ""
        for number, (start, end) in enumerate(parts, start=1):
            # 기다리던 다른 실행이 빈자리를 먼저 잡게 한다(대기하는 쪽은 0.05초마다 확인한다).
            await asyncio.sleep(_YIELD_SECONDS)
            found = await step(
                "whisper-part", pcm, str(start), str(end), model, language,
                "cached" if number > 1 else "",
            )
            if "failed" in found:
                code, detail = found["failed"]
                return done(code, detail=f"{number}/{len(parts)}번째 조각: {detail}")
            language = found["language"] or ""
            segments += [TranscriptSegment(start=at, text=text) for at, text in found["segments"]]
            logger.info("받아쓰기 %s: %d/%d 조각을 마쳤습니다.", video_id, number, len(parts))

    if not segments:
        return done(TranscriptOutcomeCode.NO_CAPTIONS.value, detail="전사 결과 없음")
    return done(
        TranscriptOutcomeCode.SUCCESS.value,
        result=TranscriptResult(
            video_id=video_id, source="whisper", language=language or "ko", segments=segments
        ),
    )


async def _run_child(
    args: list[str], work_dir: str, *, whisper: bool, timeout: float
) -> dict[str, Any]:
    """감시자 아래에서 자식 하나를 돌린다. 메모리는 자식과 함께 돌려받는다."""
    global _caption_slots
    settings = get_settings()
    if _caption_slots is None:
        _caption_slots = asyncio.Semaphore(
            min(3, max(1, settings.CRAWL_MAX_CONCURRENT_VIDEOS))
        )
    slots = _whisper_slots if whisper else _caption_slots
    memory_mb = settings.WHISPER_MAX_MEMORY_MB if whisper else 256
    output = Path(work_dir) / "result.json"
    output.unlink(missing_ok=True)

    from ktc.etl.process_slots import reserve

    async with (
        slots,
        reserve(
            settings.KTC_TRANSCRIPT_SLOT_DIR,
            whisper=whisper,
            memory_mb=memory_mb,
            caption_limit=settings.CRAWL_MAX_CONCURRENT_VIDEOS,
        ) as slot_fds,
    ):
        env = dict(os.environ, TMPDIR=work_dir, **(_WHISPER_ENV if whisper else {}))
        read_fd, write_fd = os.pipe2(os.O_CLOEXEC)
        try:
            process = await asyncio.create_subprocess_exec(
                sys.executable,
                "-m",
                "kortravelcommon.process_guard",
                "--env",
                GUARD_PID_ENV,
                str(read_fd),
                ",".join(map(str, slot_fds)),
                str(memory_mb),
                str(timeout),
                sys.executable,
                "-m",
                "ktc.etl.transcript_process",
                str(output),
                *args,
                env=env,
                pass_fds=(read_fd, *slot_fds),
                start_new_session=True,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
        except BaseException:
            os.close(write_fd)
            raise
        finally:
            os.close(read_fd)
        started = asyncio.get_running_loop().time()
        try:
            while process.returncode is None:
                if group_rss_mb(process.pid) > memory_mb:
                    raise RuntimeError(
                        f"자막 처리 메모리 한도 초과({memory_mb}MiB)"
                    )
                if asyncio.get_running_loop().time() - started > timeout:
                    raise TimeoutError(f"자막 처리 시간 한도 초과({timeout:.0f}초)")
                try:
                    await asyncio.wait_for(process.wait(), timeout=0.25)
                except asyncio.TimeoutError:
                    pass
            if process.returncode == 124:
                raise TimeoutError(f"자막 처리 시간 한도 초과({timeout:.0f}초)")
            if process.returncode == 137:
                raise RuntimeError(f"자막 처리 메모리 한도 초과({memory_mb}MiB)")
            if process.returncode != 0:
                raise RuntimeError(
                    f"자막 처리 자식 종료(code={process.returncode})"
                )
            if output.stat().st_size > 8 * 1024 * 1024:
                raise RuntimeError("자막 결과 크기 한도 초과(8MiB)")
            return json.loads(output.read_text())
        finally:
            os.close(write_fd)
            await _stop_group(process)


def main() -> None:
    """신뢰한 내부 작업만 실행하는 자식 프로세스 진입점."""
    from kortravelcommon.process_guard import protect_child

    protect_child(GUARD_PID_ENV)
    output, kind, *args = sys.argv[1:]
    run = {"whisper-audio": _prepare_audio, "whisper-part": _transcribe_part}.get(kind)
    data = run(*args) if run else _fetch_captions(kind, *args)
    Path(output).write_text(json.dumps(data, ensure_ascii=False))


def _fetch_captions(provider: str, video_id: str) -> dict[str, Any]:
    from ktc.etl.transcript import fetch_via_transcript_api, fetch_via_ytdlp

    fetch = {
        "youtube_transcript_api": fetch_via_transcript_api,
        "yt_dlp": fetch_via_ytdlp,
    }[provider]
    return asdict(fetch(video_id))


def _prepare_audio(video_id: str, pcm: str) -> dict[str, Any]:
    from ktc.etl import whisper_audio
    from ktc.etl.transcript import (
        TranscriptOutcomeCode,
        prepare_whisper_audio,
        whisper_installed,
    )

    if not whisper_installed():
        return {
            "failed": [TranscriptOutcomeCode.NOT_CONFIGURED.value, "yt-dlp/faster-whisper 미설치"]
        }
    failed = prepare_whisper_audio(video_id, Path(pcm))
    return {"failed": failed} if failed else {"parts": whisper_audio.split(Path(pcm))}


def _transcribe_part(
    pcm: str, start: str, end: str, model_size: str, language: str, cached: str
) -> dict[str, Any]:
    from ktc.etl import whisper_audio
    from ktc.etl.transcript import TranscriptOutcomeCode, _exc_detail

    try:
        model = whisper_audio.load_model(model_size, cached=bool(cached))
        segments, found = whisper_audio.transcribe_part(
            model, Path(pcm), (int(start), int(end)), language or None
        )
    except Exception as exc:
        return {"failed": [TranscriptOutcomeCode.PARSE_ERROR.value, _exc_detail(exc)]}
    return {"segments": segments, "language": found}


if __name__ == "__main__":
    main()
