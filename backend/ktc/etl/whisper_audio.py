"""받아쓸 소리를 내려받아 조용한 곳에서 짧게 자르고, 한 조각씩 전사한다.

faster-whisper는 받은 소리 전체의 특징을 한 번에 계산해 메모리가 소리 길이만큼 늘어난다. 그래서 소리를
16kHz 한 채널 PCM 파일로 풀어 두고 필요한 조각만 읽는다. 조각은 겹치지도 비지도 않으므로 조각의 시작
시각만 더하면 원본의 시각이 된다.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

SAMPLE_RATE = 16_000
PART_SECONDS = 300
# 조각의 끝 30초 안에서 가장 조용한 곳을 자른다. 마지막 조각은 이만큼 길어질 수 있다.
SEARCH_SECONDS = 30
_FRAME = SAMPLE_RATE // 50  # 20ms
_QUIET_FRAMES = 20  # 0.4초. 자음 사이의 짧은 틈이 아니라 말이 쉬는 곳을 고른다.

Part = tuple[int, int]  # 표본 번호 [시작, 끝)


def download(video_id: str, directory: Path) -> Path | None:
    """영상의 소리를 내려받는다. 실패는 yt-dlp 예외 그대로 올린다."""
    import yt_dlp  # type: ignore

    opts = {
        "format": "bestaudio/best",
        "socket_timeout": 20,
        "retries": 2,
        "fragment_retries": 2,
        # 기본값은 받지 못한 조각을 건너뛰고 성공으로 끝낸다. 그러면 말이 빠진 자막이 저장된다.
        "skip_unavailable_fragments": False,
        "outtmpl": str(directory / "audio.%(ext)s"),
        "quiet": True,
        "no_warnings": True,
    }
    with yt_dlp.YoutubeDL(opts) as ydl:
        ydl.download([f"https://www.youtube.com/watch?v={video_id}"])
    return next(iter(sorted(directory.glob("audio.*"))), None)


def to_pcm(source: Path, target: Path) -> None:
    """소리를 통째로 메모리에 올리지 않고 16kHz 한 채널 PCM 파일로 바꾼다."""
    done = subprocess.run(
        [
            "ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(source), "-vn",
            "-ac", "1", "-ar", str(SAMPLE_RATE), "-f", "s16le", str(target),
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        check=False,
    )
    if done.returncode != 0:
        message = done.stderr.decode("utf-8", "replace").strip()[-500:]
        raise RuntimeError(f"소리 변환 실패(code={done.returncode}): {message}")


def split(pcm: Path) -> list[Part]:
    """소리 전체를 빠짐없이, 겹치지 않게 나눈다."""
    import numpy as np

    total = pcm.stat().st_size // 2
    longest = (PART_SECONDS + SEARCH_SECONDS) * SAMPLE_RATE
    parts: list[Part] = []
    start = 0
    while total - start > longest:
        first = start + (PART_SECONDS - SEARCH_SECONDS) * SAMPLE_RATE
        window = np.fromfile(
            pcm, dtype="<i2", count=SEARCH_SECONDS * SAMPLE_RATE, offset=first * 2
        ).astype(np.float32)
        energy = np.square(window).reshape(-1, _FRAME).sum(axis=1, dtype=np.float64)
        quiet = np.convolve(energy, np.ones(_QUIET_FRAMES), mode="valid")
        end = first + (int(np.argmin(quiet)) + _QUIET_FRAMES // 2) * _FRAME
        parts.append((start, end))
        start = end
    if total > start:
        parts.append((start, total))
    return parts


def load_model(size: str, *, cached: bool = False):
    from faster_whisper import WhisperModel  # type: ignore

    return WhisperModel(
        size, device="cpu", compute_type="int8", cpu_threads=2, num_workers=1,
        local_files_only=cached,
    )


def transcribe_part(
    model, pcm: Path, part: Part, language: str | None
) -> tuple[list[tuple[float, str]], str | None]:
    """조각 하나를 전사한다. `language`를 주면 언어를 다시 알아내지 않는다."""
    import numpy as np

    start, end = part
    samples = np.fromfile(pcm, dtype="<i2", count=end - start, offset=start * 2)
    found, info = model.transcribe(samples.astype(np.float32) / 32768.0, language=language)
    offset = start / SAMPLE_RATE
    # 모델은 조각 끝에 빈 소리를 채워 30초로 만들어 푼다. 가끔 그 빈 곳에서 앞말을 되풀이해 지어내므로, 말이
    # 쉬는 곳으로 고른 끝 0.2초나 그 뒤에서 시작한 문장은 버린다. 그곳에는 받아쓸 말이 없다.
    last = (end - start - _QUIET_FRAMES // 2 * _FRAME) / SAMPLE_RATE
    segments = [
        (round(offset + float(item.start), 3), item.text.strip())
        for item in found
        if item.text and item.text.strip() and float(item.start) < last
    ]
    return segments, language or getattr(info, "language", None)
