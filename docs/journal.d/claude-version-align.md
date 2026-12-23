## 2026-12-23 — 공용 1.10.0·1.12.0과 의존성 기준 적용, PR 검사를 `gate`로 모음

- 공용 UI·tokens·toast 1.10.0, Common Python 1.12.0, Dagster 1.13.35, `cryptography` 51.0.1, Node 26.15.1과 npm 12.2.3으로 올렸다. 봇 PR #366의 eslint·minimatch도 들어 있다. Python은 3.12 그대로이고 버전은 `.python-version` 한 곳에서 읽는다.
- Dagster 코드 서버는 공용 Dagster가 1.13.35 이상일 때 올린다. 새 실행 상태 `SUSPENDED`는 실행 방식을 바꾸기 전에 확인하는 목록에 넣었다. 실행 목록 화면의 `active` 묶음에는 넣지 않는다. Common의 `RunStatus`에 없는 값이라 응답이 실패한다.
- PR 검사를 `ci.yml` 하나로 모았다. `policy`가 공용 정책 검사를 한 번에 돌리고 `gate`가 결과를 모은다. backend와 frontend는 `scripts/ci_scope.py`가 필요 없다고 판단한 PR에서만 건너뛴다. 확인한 경로만 건너뛰고 모르는 경로는 돌린다. base가 main이 아닌 PR은 모두 돌린다.
- 외부 API 키 저장을 Common `provider_keys`로 바꿨다. 앱에 있던 저장, 읽기, 교체, 지우기, 상태 지표 코드를 지웠다.
  - 표는 `provider_api_keys`다. migration 0041이 암호문을 풀지 않고 그대로 복사하고 이름마다 원래와 같은지 확인한다. 옛 행과 그 CHECK는 남긴다. 이전 이미지로 되돌려도 저장한 키가 통하고, 다음 배포의 migration이 지운다. downgrade는 바꾸거나 지운 키를 옛 행에 되돌려 쓴다.
  - 저장소는 DB engine마다 하나다. asyncpg의 연결은 만든 이벤트 루프에서만 쓸 수 있어 Dagster의 op와 API가 저장소를 함께 쓰지 못한다.
  - 저장한 키를 아직 읽지 못한 것(`PROVIDER_KEYS_NOT_LOADED`)은 DB의 상태이므로 작업이 일시 오류로 보고 다시 시도한다. 풀 수 없는 키는 다시 시도하지 않는다.
  - 설정 화면은 일반 설정과 키를 따로 저장한다. API도 나눴다. 하나가 실패해도 다른 구역에 저장 결과가 섞이지 않는다.
  - Geo 키가 비어 있으면 환경 설정의 VWorld 키를 쓰는 규칙은 그대로다. 화면에서 바꾼 VWorld 키는 쓰지 않는다.
- 일반 설정과 그 감사 기록을 한 트랜잭션으로 저장한다. 기록을 남기지 못하면 설정도 바뀌지 않는다.
- 관리 화면에 1.9.0의 `BackDismissRoot`를 넣어 뒤로 가기로 열린 창이 닫힌다.
- MCP SDK 2.4.0은 도구 입력 형식에서 자동으로 붙던 `title`을 빼고 보낸다. 필드 이름을 되풀이하던 값이고, 이름·타입·필수 여부·기본값은 이전과 같다. 시험은 `title`을 빼고 비교한다.
