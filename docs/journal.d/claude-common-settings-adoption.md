## 2026-12-18 — Common UI 1.5.0·Python 1.7.0 정식 산출물로 교체

- 임시 로컬 압축 파일을 정식 릴리스(제작 `ddee232`, 카탈로그 `36d305b`, 실행 50096754889)로 바꿨다. `update_frontend_artifacts.py`로 vendor·잠금 무결성·`common-artifacts.json`과 프런트 정책 CI 참조를 갱신했다.
- backend·Dagster의 Common Python 고정은 `py-v1.7.0` 커밋 `ddee232`, Psycopg 정책 CI 참조는 카탈로그 `36d305b`다. 태그 이름 고정은 정책 검사기가 불변 트리로 확인하지 못해 커밋 고정을 썼다.
- main(공용 Toast·운영 부품·CI 속도)을 합쳤다. AI 엔진 저장 완료 안내는 공용 `SettingsSection` 저장 막대로 두고 셸의 Toast 제공은 그대로다.

## 2026-12-17 — 공용 설정 구역·관리자 메뉴·기준 역할 채택(Common UI 1.5.0·Python 1.7.0 후보)

- 설정 화면을 `@kor-travel/ui/settings`로 바꿨다. provider 키 9개는 `SecretSettingsForm`(끝 4자 힌트), AI 엔진·사전 프롬프트는 `SettingsSection`, 공개 API 키는 `PublicApiKeyPanel`(읽기 전용·관리자 범위), 로그인 기록은 `AuthEventTable`이다. 심층 조사 모델은 그대로다.
- 보안: `GET·POST /api/v1/settings`가 admin API 키로도 열려 있던 것을 관리자 proxy 전용으로 막았다(조회 viewer, 쓰기 admin).
- 기준 역할을 더했다. BFF가 `KTC_ADMIN_SESSION_ROLES`(기본 admin)를 `X-KTC-Roles`로 넘기고 API는 조회 viewer·쓰기 operator·삭제와 설정·키 admin으로 가른다. 운영 환경에서 헤더가 없거나 틀리면 403이다. 운영 콘솔은 기존 `KTC_OPS_USER_ROLES`와 함께 본다. `GET /api/v1/admin/me`를 더했다.
- 메뉴를 `buildAdminMenu`로 만들고(홈 → 검수 → 수집 파이프라인 → 모니터링 → 시스템, `API 테스트`는 표준 이름 `API 점검`), rail은 공용 `railTone="brand"`와 `--kt-brand` 보라로 바꾸고 앱 rail 재정의를 지웠다. rail 하단에 `AdminIdentity`를 둔다.
- 설정 감사 기록의 비밀 가림 문자열이 `***`에서 `[REDACTED]`로 바뀐다.
- 검증(당시 임시 산출물): 역할·설정·인증·심층 조사·운영 동작 백엔드 시험 130건, 프런트엔드 check:dependencies·type-check·lint·doctor·vitest 530건·build. E2E는 CI·n150 몫이다.
- 다음: 운영 `.env`에 `KTC_ADMIN_SESSION_ROLES`를 정하고, 관리 API를 `curl`로 부르는 운영 절차에 `X-KTC-Roles`를 더한다.
