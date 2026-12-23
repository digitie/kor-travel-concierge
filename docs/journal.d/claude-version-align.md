## 2026-12-23 — 공용 1.10.0·1.12.0과 의존성 기준 적용, PR 검사를 `gate`로 모음

- 공용 UI·tokens·toast 1.10.0, Common Python 1.12.0, Dagster 1.13.35, `cryptography` 51.0.1, Node 26.15.1과 npm 12.2.3으로 올렸다. 봇 PR #366의 eslint·minimatch도 들어 있다. Python은 3.12 그대로이고 버전은 `.python-version` 한 곳에서 읽는다.
- Dagster 코드 서버는 공용 Dagster가 1.13.35 이상일 때 올린다. 새 실행 상태 `SUSPENDED`는 실행 방식을 바꾸기 전에 확인하는 목록에 넣었다. 실행 목록 화면의 `active` 묶음에는 넣지 않는다. Common의 `RunStatus`에 없는 값이라 응답이 실패한다.
- PR 검사를 `ci.yml` 하나로 모았다. `policy`가 공용 정책 검사를 한 번에 돌리고 `gate`가 결과를 모은다. backend와 frontend는 `scripts/ci_scope.py`가 필요 없다고 판단한 PR에서만 건너뛴다. 확인한 경로만 건너뛰고 모르는 경로는 돌린다. base가 main이 아닌 PR은 모두 돌린다.
- `ktcctl rotate-provider-keys`와 `clear-provider-key`가 감사 기록을 남기지 않던 것을 고쳤다. 키 이름만 적는다. 설정 저장도 설정과 감사 기록을 한 트랜잭션으로 저장한다. 기록을 남기지 못하면 설정도 바뀌지 않는다.
- 관리 화면에 1.9.0의 `BackDismissRoot`를 넣어 뒤로 가기로 열린 창이 닫힌다.
- MCP SDK 2.4.0은 도구 입력 형식에서 자동으로 붙던 `title`을 빼고 보낸다. 필드 이름을 되풀이하던 값이고, 이름·타입·필수 여부·기본값은 이전과 같다. 시험은 `title`을 빼고 비교한다.
