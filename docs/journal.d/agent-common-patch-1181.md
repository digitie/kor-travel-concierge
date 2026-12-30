## 2026-12-30 — API와 Dagster, 관리 화면의 공용 라이브러리 정렬

- API와 Dagster에서 같은 제작 커밋을 설치하고 관리 화면의 패키지 해시와 잠금을 갱신한다.
- [Common #382](https://github.com/digitie/kor-travel-common/pull/382)의 Python 1.19.1 제작 커밋 `dc906a64f1c22832e2639c882a563a2e117faf6c`과 UI·tokens·toast 1.18.1 중 이 앱이 사용하는 패키지를 반영한다. 정책 기준은 [Common #383](https://github.com/digitie/kor-travel-common/pull/383)의 병합본 `7835473e45c9df50eedd7a1fabc6caa1a7c7735d`이다.
- CI는 PR에서 의존성 캐시를 읽고 main 푸시에서만 새 항목을 저장한다.
- 중복 키 헤더를 거부하고 내부 서비스 키 비교와 사용 기록을 공용 처리로 옮긴다.
- 화면 하단의 안전 영역을 이용하는 경로에만 viewport 설정과 브라우저 회귀 시험을 추가했다.
- 로컬 분석에서도 Ruff와 mypy가 Python 3.14 기준을 사용하도록 설정했다.
- 계정 권한 응답 대기 중 잘못된 권한 경고가 발생하지 않도록 한다. 관리자 계정 390px 브라우저 회귀를 포함한다.
