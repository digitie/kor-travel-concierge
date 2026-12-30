## 2026-12-30 — 저장소 용량 표시와 장소 조사 영업시간 검증

- 상태 화면에서 저장소 용량을 아직 모르면 `—`, 실제로 비었으면 `0 B`로 구분한다. 1,024바이트부터 `KiB` 단위로 표시한다.
- 장소 심층 조사의 영업시간은 `optional_research_hours`로 검사한다. CI는 공용 도구로 변경 경로를 읽고 설치 재사용 전에 필수 개발 패키지와 작업 공간 링크를 검사한다.
- [Common #371](https://github.com/digitie/kor-travel-common/pull/371)과 [#372](https://github.com/digitie/kor-travel-common/pull/372)를 통합한 Python 1.19.0과 UI·tokens·toast 1.18.0을 채택했다. 제작 커밋은 `87faca4454f0f3561c6d56c869acbaf27477e60c`이고 중앙 정책과 카탈로그는 [Common #376](https://github.com/digitie/kor-travel-common/pull/376)의 `27b878aba72911037e67d093e4f17a7f1b2ff7be`에 고정했다.
- 관리 화면의 Tailwind 설정을 `@config`에서 `@theme`으로 옮기고 Chromium에서 기존 색·글꼴·간격을 대조했다.
- WSL Ubuntu 26.04에서 `python3 -B ../common/tools/fragments.py --root . check`로 문서 조각을 검사했다(종료 코드 0).
- Ubuntu 26.04 WSL2 ext4에서 프론트엔드 단위 시험 625건과 의존성·타입·lint 검사를 통과했다. 관리와 모바일 브라우저 76건, 임시 DB와 AI 검색 등 26건이 통과했다.
