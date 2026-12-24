## 2026-12-24 — 음성 전사

- `faster-whisper` 1.2.1은 음성을 열 때 `av.open(metadata_errors=...)`를 부르는데 `av` 19가 그 인자를 없앴다. 18.1.1은 연다. 다른 전사 시험은 가짜
  모듈을 써서 잡지 못했으므로 짧은 음성 파일을 실제로 여는 `test_whisper_audio.py`를 더했다. `faster-whisper`가 `av` 19를 지원하면 함께 올린다.
- `av`의 버전은 Common `versions.json`이 정한다. 그 값이 18.1.1로 바뀐 커밋(`2f38430c`)을 CI의 정책 검사가 가리키게 올렸다.
