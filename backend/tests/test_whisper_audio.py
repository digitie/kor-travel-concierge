"""설치된 faster-whisper와 av가 음성 파일을 실제로 여는지, 소리를 빠짐없이 나누는지 본다.

다른 전사 시험은 가짜 모듈을 쓰므로 두 패키지의 버전이 맞지 않아도 통과한다.
"""

import wave
from types import SimpleNamespace

import numpy as np
import pytest
from faster_whisper.audio import decode_audio
from ktc.etl import whisper_audio

RATE = whisper_audio.SAMPLE_RATE


def test_installed_versions_open_an_audio_file(tmp_path):
    rate = 44_100
    tone = (np.sin(2 * np.pi * 440 * np.arange(rate) / rate) * 9_000).astype("<i2")
    path = tmp_path / "tone.wav"
    with wave.open(str(path), "wb") as audio:
        audio.setnchannels(2)
        audio.setsampwidth(2)
        audio.setframerate(rate)
        audio.writeframes(np.column_stack([tone, tone]).tobytes())

    samples = decode_audio(str(path))

    # 1초를 16kHz 한 채널로 바꾼다. 440Hz가 그대로 남아야 소리를 제대로 읽은 것이다.
    assert samples.shape == (16_000,)
    assert abs(int(np.argmax(np.abs(np.fft.rfft(samples)))) - 440) <= 1


def _pcm(path, seconds, quiet_at=()):
    """말이 이어지는 것처럼 큰 소리에, `quiet_at`초부터 0.6초씩만 조용하게 한 소리."""
    samples = np.random.default_rng(1).integers(-9_000, 9_000, int(seconds * RATE), dtype="<i2")
    for at in quiet_at:
        samples[int(at * RATE) : int((at + 0.6) * RATE)] = 0
    samples.tofile(path)
    return samples


def test_split_cuts_where_it_is_quiet_without_gap_or_overlap(tmp_path):
    path = tmp_path / "audio.pcm"
    _pcm(path, 900, quiet_at=(280, 565))

    parts = whisper_audio.split(path)

    assert parts[0][0] == 0 and parts[-1][1] == 900 * RATE
    assert all(before[1] == after[0] for before, after in zip(parts, parts[1:], strict=False))
    cuts = [end / RATE for _, end in parts[:-1]]
    assert 280 < cuts[0] < 280.6 and 565 < cuts[1] < 565.6
    longest = whisper_audio.PART_SECONDS + whisper_audio.SEARCH_SECONDS
    assert max(end - start for start, end in parts) <= longest * RATE


@pytest.mark.parametrize("seconds", [0, 1, 300, 330, 331, 1_000])
def test_split_covers_the_whole_audio(tmp_path, seconds):
    path = tmp_path / "audio.pcm"
    _pcm(path, seconds)

    parts = whisper_audio.split(path)

    assert sum(end - start for start, end in parts) == seconds * RATE
    # 330초까지는 한 조각이다. 짧은 꼬리를 따로 전사하지 않는다.
    assert len(parts) == (0 if seconds == 0 else 1 if seconds <= 330 else 2 if seconds == 331 else 4)
    assert all(end - start >= RATE for start, end in parts)


def test_part_reads_only_its_samples_and_returns_times_in_the_original(tmp_path):
    path = tmp_path / "audio.pcm"
    samples = _pcm(path, 20)
    heard = {}

    class Model:
        def transcribe(self, audio, language=None):
            heard.update(audio=audio, language=language)
            found = [(1.5, " 서울 "), (2, " "), (2.7, "부산"), (2.9, "서울"), (9, "서울")]
            return iter([SimpleNamespace(start=at, text=text) for at, text in found]), (
                SimpleNamespace(language="ko")
            )

    segments, language = whisper_audio.transcribe_part(Model(), path, (12 * RATE, 15 * RATE), None)

    assert np.array_equal(np.round(heard["audio"] * 32_768), samples[12 * RATE : 15 * RATE])
    # 조각(3초)의 끝 0.2초나 그 뒤에서 시작한 문장은 모델이 빈 소리에서 지어낸 말이다.
    assert segments == [(13.5, "서울"), (14.7, "부산")]
    assert (heard["language"], language) == (None, "ko")
    # 첫 조각에서 알아낸 언어를 다음 조각에 그대로 쓴다.
    whisper_audio.transcribe_part(Model(), path, (0, RATE), "en")
    assert heard["language"] == "en"


def test_pcm_keeps_length_and_pitch_and_reports_a_broken_file(tmp_path):
    source, target = tmp_path / "audio.wav", tmp_path / "audio.pcm"
    rate = 44_100
    tone = (np.sin(2 * np.pi * 440 * np.arange(rate * 3) / rate) * 9_000).astype("<i2")
    with wave.open(str(source), "wb") as audio:
        audio.setnchannels(2)
        audio.setsampwidth(2)
        audio.setframerate(rate)
        audio.writeframes(np.column_stack([tone, tone]).tobytes())

    whisper_audio.to_pcm(source, target)

    samples = np.fromfile(target, dtype="<i2")
    assert abs(len(samples) - 3 * RATE) <= 32
    peak = int(np.argmax(np.abs(np.fft.rfft(samples[: 2 * RATE])))) / 2
    assert abs(peak - 440) <= 1

    source.write_bytes(b"not audio")
    with pytest.raises(RuntimeError, match="소리 변환 실패"):
        whisper_audio.to_pcm(source, target)


@pytest.mark.parametrize(
    ("pause", "found_at"),
    # 짧게 쉬면 다음 말이 경계 0.1초 앞에서 시작한다. 길게 쉬면 경계 뒤에서 시작한다.
    [(0.1, 290.2), (0.6, 290.6)],
)
def test_speech_starting_at_the_cut_is_found_exactly_once(tmp_path, pause, found_at):
    path = tmp_path / "audio.pcm"
    samples = _pcm(path, 400)
    samples[int(290 * RATE) :] //= 4  # 다음 말이 작아 쉬는 곳의 처음부터 가장 조용하다.
    samples[int(285 * RATE) : int(285.04 * RATE)] = 0
    samples[int(290 * RATE) : int((290 + pause) * RATE)] = 0
    samples.tofile(path)

    class Model:
        """쉬었다가 소리가 다시 나는 곳마다 문장 하나로 받아쓴다."""

        def transcribe(self, audio, language=None):
            loud = np.abs(audio).reshape(-1, RATE // 50).max(axis=1) > 0
            starts = np.flatnonzero(loud & ~np.concatenate([[False], loud[:-1]])) / 50
            return iter([SimpleNamespace(start=at, text="말") for at in starts]), (
                SimpleNamespace(language="ko")
            )

    parts = whisper_audio.split(path)
    assert [end / RATE for _, end in parts] == [290.2, 400]
    found = [whisper_audio.transcribe_part(Model(), path, part, "ko")[0] for part in parts]

    # 끝 0.2초에서 시작한 말은 앞 조각에서 버려도 그 소리가 이어지는 다음 조각에서 나온다.
    assert [at for at, _ in found[0]] == [0, 285.04]
    assert [at for at, _ in found[1]] == [found_at]
