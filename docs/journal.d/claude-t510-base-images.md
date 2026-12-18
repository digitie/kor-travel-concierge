## 2026-12-18 — [향후] 컨테이너 베이스 이미지 common T-510 권장안 통일 계획

- common 컨테이너 베이스 이미지 권장안(T-510, 강제 아님)에 맞춘 이미지 통일·최적화를 `docs/tasks.md` T-343으로 기록했다. Dockerfile은 바꾸지 않았다.
- 다음: python tag → `3.12-slim-trixie@sha256` digest, frontend trixie-slim, api non-root 검토를 한 PR에서 옮긴다.
