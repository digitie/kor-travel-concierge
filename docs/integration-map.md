# 장소 조사와 검색 연동 경로

주소와 좌표는 Geo에 요청한다. 검색 결과의 판정과 저장 정책은 이 서비스가 소유한다.

| 경계 | 확인 위치 | 확인할 동작 |
|---|---|---|
| 소비 범위 | [kor-travel-common.lock.json](../kor-travel-common.lock.json) | 패키지 버전과 잠금 파일 경로를 대조한다. |
| API | [backend/main.py](../backend/main.py) | 잘못된 입력의 응답과 공개 필드, 관리자 권한을 확인한다. |
| 관리 화면 | [frontend/src/app/(admin)/layout.tsx](../frontend/src/app/(admin)/layout.tsx) | 세션 변경 후 이전 데이터가 남는지 확인한다. |
| 수집 | [backend/ktc/dagster/definitions.py](../backend/ktc/dagster/definitions.py) | 예약 상태와 실행 주체가 둘 이상 생기지 않는지 확인한다. |
| 검사 | [.github/workflows/common-adoption.yml](../.github/workflows/common-adoption.yml) | 공용 검사기의 고정 리비전과 이 저장소의 실제 검사 범위를 확인한다. |

## 공용 패키지를 갱신할 때

Common의 `docs/evidence/releases/frontend-artifact-update.md`에 따라 제작 커밋과 카탈로그 커밋을 구분한다. 산출물의 SHA-256과 npm 잠금 파일의 무결성 값을 각각 대조한다.
`tools/update_frontend_artifacts.py`의 기본 실행으로 변경 계획부터 확인한다. 이 저장소의 대상 인자는 `--frontend frontend`이다.
`--tools-only tests`는 시험 도구의 잠금 파일만 검사한다. 여기에 화면 패키지를 설치하지 않는다.

| 대조 대상 | 확인 위치 |
|---|---|
| 프런트 선언 | [frontend/package.json](../frontend/package.json) · [tests/package.json](../tests/package.json) |
| npm 잠금 | [frontend/package-lock.json](../frontend/package-lock.json) · [tests/package-lock.json](../tests/package-lock.json) |
| 산출물 기록 | [frontend/common-artifacts.json](../frontend/common-artifacts.json) |
| Python 잠금과 제약 | [backend/requirements.txt](../backend/requirements.txt) · [dagster/requirements.txt](../dagster/requirements.txt) · [etl/requirements.txt](../etl/requirements.txt) · [mcp/requirements.txt](../mcp/requirements.txt) · [backend/application-constraints.txt](../backend/application-constraints.txt) |
| 프런트 정책 호출과 `common-ref` | [common-frontend-policy.yml](../.github/workflows/common-frontend-policy.yml) |
| 본문·보조문과 페이지 배경의 대비 | [frontend/tokens.css (both)](../frontend/tokens.css) |

1. [채택 명세](../kor-travel-common.lock.json)의 종류·경로·범위를 [채택 검사](../.github/workflows/common-adoption.yml)의 `--lock` 순서와 대조한다. 정책 호출 SHA와 해당 `common-ref`를 맞추고 별도 체크아웃에 `tools/consumer_adoption.py`가 있는지 확인한다.
2. Common #286 검사기는 `--palette`에 지정한 색상 두 쌍과 `--ux`의 변경분을 검사한다. Common `docs/standards/ux-guide.md` UX-G9에 따라 실제 화면에서 키보드 이동과 초점 표시도 확인한다.
3. 운영 정보 가림은 [저장소 도구](../.github/workflows/common-adoption.yml)의 docs-check에서 `docs` 범위를 확인한다. Common #286은 문서 링크 전체와 변경 문서의 새 가림 대상을 따로 검사한다.
4. 워크플로 버전 정책은 소비자 루트에서 Common의 `tools/check_versions.py`에 `. --manifest kor-travel-common.lock.json`을 넘겨 별도로 확인한다. 루트 경로를 생략하면 엄격 검사 범위가 달라진다.
5. [OpenAPI 검사](../.github/workflows/backend.yml)와 [경보 규칙 검사](../.github/workflows/prometheus-rules.yml)의 [규칙 설정](../deploy/prometheus/lint.toml)은 별도로 확인한다. 채택 명세만으로 API 응답이나 경보 규칙을 검증할 수 없다.

### 관리자 설정과 접근성

[설정 화면](../frontend/src/components/SettingsPanel.tsx) · [연결 점검](../frontend/src/components/ApiTestPanel.tsx) · [세션 검사](../frontend/src/components/settings-session.ts)

Common #286과 #288은 UI 1.7.3·Python 1.9.2 통합 발행본에 함께 포함된다. 설정 구역은 Common `packages/ui/README.md`의 ‘관리자 설정 구역’을 따른다. `SettingsWorkspace`에는 권한과 표시 조건을 확인한 구역만 전달한다.

| 앱 내 경로 | 구역과 접근 조건 |
|---|---|
| [/settings](../frontend/src/app/%28admin%29/settings/page.tsx) | `general`에서 일반 설정을 조회한다. 응답이 있으면 `providers`와 공개 키를 표시한다. `credentials`의 비밀번호 변경과 `audit`의 로그인 기록은 관리자 전용이다. |
| [/settings/credentials](../frontend/src/app/%28admin%29/settings/credentials/page.tsx) | 감사를 제외한다. 일반·연동 설정은 남기며 관리자 또는 설정 응답이 있는 경우 `credentials`를 표시한다. |
| [/settings/audit](../frontend/src/app/%28admin%29/settings/audit/page.tsx) | 설정 조회를 시작하지 않는다. 관리자는 `audit`에서 로그인 기록과 관리자 활동을 보고 다른 역할은 권한 안내만 본다. |
| [/api-test](../frontend/src/app/%28admin%29/api-test/page.tsx) | 관리자의 여행 DB 수동 점검만 `checks`로 묶는다. 기존 API 예제와 실행 조건은 별도로 둔다. |

권한 확인, 일반 설정, 심층 조사 설정, 공개 키 목록, 로그인 기록은 각각 조회를 다시 시도한다. 제공기관 키 쓰기는 관리자이면서 쓰기가 허용된 경우로 제한한다. 심층 조사 편집은 응답의 `can_edit`을 따른다. 역할 전환 후에는 이전 폼의 저장 콜백을 거부한다.

[화면 오류 패널](../frontend/src/components/layout/AppErrorPanel.tsx)은 복구 방법을 결정한 뒤 표시용 상세 정보만 가린다. 화면 복구와 설정 조회 재시도는 별개다.

[서버 점검 시험](../backend/tests/test_admin_roles.py)에서 허용된 작업과 거부 응답을 대조한다. DB 점검은 관리자만 허용한다. 운영자 요청은 403, 관리자가 대소문자를 바꾼 점검 ID를 보내면 404여야 한다.

[화면 회귀 시험](../frontend/src/components/SettingsPanel.test.ts) · [검토 대기열의 한글 검색](../frontend/src/components/review/ReviewQueueSidebar.tsx)

같은 화면에서 표시할 구역이 둘 이상이면 이동 버튼으로 초점을 옮긴다. 주소와 입력값은 유지한다. 구역이 사라지면 남은 허용 영역으로 초점을 복구하며 설정 밖의 초점은 가져오지 않는다.

좁은 화면에서는 공개 키 행마다 열 이름과 폐기 대상을 확인한다. 폐기 확인을 취소하면 해당 버튼으로 초점이 돌아와야 한다.

Common `docs/standards/admin-console.md` AC-12·17에 따라 역할 응답이 잘못되면 쓰기를 잠그고 안내한다. 조회 재시도는 저장·삭제·점검을 재실행하지 않는다. 실행 권한은 서버에서 다시 확인한다.
