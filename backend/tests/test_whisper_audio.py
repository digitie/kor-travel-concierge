"""설치된 faster-whisper와 av가 음성 파일을 실제로 여는지 본다.

다른 전사 시험은 가짜 모듈을 쓰므로 두 패키지의 버전이 맞지 않아도 통과한다.
"""

import wave

import numpy as np
from faster_whisper.audio import decode_audio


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
