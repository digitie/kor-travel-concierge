## 2026-12-30 — 지표 인증 중복 거절과 수집 일정 미리보기 개선

- 같은 이름의 지표 인증 헤더가 여러 번 오면 거절한다. 두 호환 이름에 하나씩 같은 값을 보내는 경우는 유지한다. API와 코드 서버가 같은 Python 패키지를 사용한다. 수집 일정이 모두 정지된 채 남지 않도록 만료 후 상태를 다시 읽는다.
- [Common #388](https://github.com/digitie/kor-travel-common/pull/388)의 Python 1.19.2 제작 커밋 `06c584f6d889920cc1ac115fda8741d6b702e321`과 [검사 기준](https://github.com/digitie/kor-travel-common/commit/9cc2902c0d8eb3f15f148e09b9aed5fdad452b30)을 적용한다. 화면 패키지는 1.18.1을 유지한다.
- DB 스키마와 기존 수집 주기는 변경하지 않는다.
