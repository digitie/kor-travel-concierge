# Concierge 운영 콘솔 사용자 권한

API의 환경 변수 `KTC_OPS_USER_ROLES`에 사용자 이름과 역할 목록을 JSON 객체로 설정한다.
기본값은 `{}`다. 등록되지 않은 사용자와 `viewer`가 없는 사용자는 관리자 로그인에 성공해도
`/api/v1/admin/ops`의 조회·조작·실시간 구독을 할 수 없다. 로컬 환경도 같다.

예를 들어 BFF의 `KTC_ADMIN_USERNAME`이 `ops-example`이고 실행 조회와 실패 대응만 필요하면 아래처럼 지정한다.

```dotenv
KTC_OPS_USER_ROLES='{"ops-example":["viewer","failure_operator"]}'
```

BFF가 검증한 사용자명과 대소문자까지 일치해야 한다. 현재 BFF는 관리자 계정 하나를 사용하므로
그 계정을 공유하는 사람을 서로 구별할 수 없다. 공유 계정에는 모두에게 허용할 역할만 지정한다.
브라우저의 역할 헤더, 와일드카드, 관리자 기본 이름에 자동으로 권한을 부여하지 않는다.
알 수 없는 역할을 넣으면 설정 검증에 실패한다.

| 역할 | 허용 범위 |
|---|---|
| `viewer` | 기본 조회, Dagster 카탈로그·실행·스케줄·센서, 실패 서명, 외부 호출 집계, 일반 실시간 이벤트 |
| `log_reader` | 로그와 실행 이벤트, 호출 개별 기록, 타임라인, 가린 실패 표본과 확인자·메모, 실시간 로그와 작업자 정보가 담긴 `action` 이벤트 |
| `metrics_reader` | 자원 조회 |
| `failure_operator` | 실패 확인, 음소거, 음소거 해제 |
| `destructive_admin` | 실행 취소·강제 종료·전체 재실행, 스케줄·센서 시작과 중지 |

모든 추가 역할은 `viewer`와 함께 지정한다. 예컨대 `destructive_admin`은 실패 처리나 로그 조회 권한을 포함하지 않는다.
API 프로세스를 다시 시작해 변경을 반영하고 새 세션에서 `GET /api/v1/admin/ops/capabilities`의
`capabilities`, `topics`, `actions`를 확인한다. 권한 회수 시 기존 연결도 종료한다.
BFF는 서명 직전 `GET /api/v1/admin/ops/live/session`에서 해당 사용자의 허용 범위를 가져온다.
WebSocket은 티켓의 익명 주체와 서버 정책을 다시 대조해 양쪽이 허용하는 범위만 연다.
조작 권한만으로는 실시간 구독·재생·폴링에서 다른 작업자의 감사 정보를 볼 수 없다.

## 관리 세션 기준 역할

관리 화면 전체에는 Common 기준 역할 `viewer`(조회자) ⊂ `operator`(운영자) ⊂ `admin`(관리자)이 함께 걸린다([ADR-55](decisions.md)).
UI 서버의 `KTC_ADMIN_SESSION_ROLES`(쉼표 구분, 변수가 없으면 `admin`)가 세션 역할이며 BFF가 `X-KTC-Roles`로 API에 넘긴다.
운영 콘솔은 위 `KTC_OPS_USER_ROLES`와 이 역할을 모두 만족해야 한다. 조회는 `viewer`, 실패 처리·실행 조작은 `operator`,
실행 강제 종료는 `admin`이다. 그 밖의 관리 API는 조회 `viewer`, 쓰기 `operator`, 삭제와 설정·공개 API 키 쓰기·로그인 기록 조회가 `admin`이다.
운영 환경에서 `curl`로 관리 API를 부를 때도 `X-KTC-Roles`가 필요하다. 없거나 틀리면 403이다.

## 조작과 결과 확인

- 항목의 `allowed_actions`에서 비활성 사유가 없는 동작만 선택한다. 서버는 제출·조회·복구마다 현재 권한을 확인한다.
- `POST /api/v1/admin/ops/actions`에 `Idempotency-Key`로 UUID v4 또는 v7을 보낸다. 같은 의도의 재시도에는 같은 키와 본문을 유지한다. 진행 중인 요청은 409 `IDEMPOTENCY_IN_PROGRESS`다.
- 실행 취소와 강제 종료, 음소거는 앞뒤 공백을 제외하고 5자 이상의 사유가 필요하다. 강제 종료는 실행 ID 앞 8자도 확인한다. 강제 종료가 작업 프로세스 정리를 보장하지 않는다.
- 전체 재실행은 해당 코드 위치와 저장소에서 실패한 전체 실행으로 제한한다. 수집 행을 소유한 실행과 즉시·대량 수집 작업은 기존 수집 큐에서 처리한다. 스케줄·센서는 실제 저장소에 있는 항목만 제어한다.
- 실패 확인 메모는 500자 이하이며 저장 전에 가린다. 음소거는 정수 1~168시간으로 기본 24시간이다. 확인하면 음소거를 해제하고 확인 상태를 유지한다. 해결된 서명은 변경하지 않는다. 기존에 예약된 Telegram 전달은 취소하지 않는다.
- 결과가 불명확하면 본인 키로 `GET /api/v1/admin/ops/actions/{action_id}`를 조회한다. 서버는 Dagster의 현재 상태를 재확인한다. 이미 목표 상태이면 `unchanged`로 확정한다.
- `POST /api/v1/admin/ops/actions/{action_id}/recover`는 현재 역할과 확인 단계를 재검사한다. 원본당 제출 키가 고정된 전체 재실행만 대체 실행이 없음을 확인한 뒤 재전송한다. 그 밖의 불확실한 요청은 409 `RECOVERY_NEEDS_OPERATOR`로 유지한다. 원장과 대상 상태를 확인하기 전에 새 키로 재시도하지 않는다.

기존 `ops_console.ops_action`과 `ops_console.ops_failure_signature`를 사용한다.
멱등 지문은 관리자 프록시 비밀에서 별도 용도로 파생하므로 비밀 교체 전의 요청을 재전송하면 지문이 달라질 수 있다.
기존 키의 상태 조회는 계속 가능하다.
