## 2026-12-30 — Common UI·tokens·toast 1.18.0 이관 안내

[Common #372](https://github.com/digitie/kor-travel-common/pull/372)의 발행 예정일은 2026년 12월 30일(한국 시각)입니다. 패키지와 소비 앱 검증을 통과한 뒤 발행합니다.

Common UI·tokens·toast 내장 정책 분리판을 발행할 예정입니다. `frontend`의 UI 검사와 이어지는 `scripts/check-common-ui.mjs`를 모두 유지하세요. 기존 핀은 그대로 동작합니다. 채택 시 동결 커밋의 정책 핀·배포 파일·원장·lock을 함께 올려 주세요. 내장 검사는 패키지 식별·자체 peer와 관련 파일을 확인하며 전체 의존성 버전과 소스 사용 규칙은 중앙 CI에서 계속 검사합니다.

- 이 PR에서 적용과 검증을 함께 진행합니다. 제작 커밋은 [87faca44](https://github.com/digitie/kor-travel-common/commit/87faca4454f0f3561c6d56c869acbaf27477e60c)입니다. 중앙 정책은 별도 카탈로그 병합본으로 고정합니다.
