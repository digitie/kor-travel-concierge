## 2026-12-25 — 공용 UI 1.14.0·Python 1.16.0 채택

- 공용 UI 1.14.0과 Python 1.16.0은 Common #353의 병합 커밋 `5c0c9b51655e06290fd283132fae2468b701a2de`로, CI 정책은 Common #354의 병합 커밋 `b021bf742e74e126792864dd6e6c938caea79df2`로 고정했다. DB migration과 새 환경 변수는 없다.
- 화면 규칙: 직접 적은 글자 크기와 움직임, 초점, 투명도 색을 토큰으로 옮긴다.
- API 규약: 관리 화면이 쓰는 좌표 이름을 `lon`/`lat`로 맞추고 `/version`을 더한다. Map이 읽는 내보내기 이름은 바꾸지 않는다.
- 좌표 이름은 요청과 응답의 경계에서만 바꾼다. 서비스 안쪽, 검수 근거와 감사 기록, MCP는 전과 같은 이름을 쓴다. 배포 전에 열어 둔 화면이 옛 이름을 보내면 좌표를 조용히 버리지 않고 새로 고치라는 오류를 준다.
- 공용 채택 검사는 이미 CI의 `policy` job이 `kor-travel-common.policy.toml`의 `[adoption]`으로 돌린다. workflow를 더하지 않는다.
- 요청 번호는 `ApiRequestError`의 문구 끝에 `withRequestId`로 붙인다. 화면이 다시 감싼 오류와 앞에 말을 덧붙인 문구에도 따라가므로 번호를 따로 넘기지 않는다. 화면은 `ErrorText`로 문구와 번호를 나눠 그린다. 정해 둔 문구만 보이던 곳(설정, 운영 화면, 검수 안내)은 `withErrorRequestId`로 받은 오류의 번호를 옮겨 붙인다. 로그아웃은 응답에 번호가 없어 그대로 두었다. 글만 받는 자리(일괄 처리 창, 설정 저장 안내, 설정을 읽지 못한 안내)와 문구 가운데에 놓인 번호(여러 후보의 삭제 실패를 이은 문구)는 괄호째 보인다.
- 배포한 migration 43개의 SHA-256을 `backend/alembic/deployed.sha256`에 적었다. 새 migration을 배포한 뒤에는 common의 `tools/deployed_migrations.py record`로 줄을 더한다. 적지 않은 파일이 3개를 넘으면 CI가 막는다(`max-pending`).
