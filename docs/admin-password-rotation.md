# Concierge 관리자 계정과 비밀번호

계정은 비밀번호 저장소에 여럿 둔다([ADR-56](decisions.md)). 첫 계정은 `KTC_ADMIN_USERNAME`이고, 나머지는 관리 화면의 "비밀번호·키"에서
관리자가 만든다. 규칙은 Common의 [관리자 계정 여러 개](https://github.com/digitie/kor-travel-common/blob/ui-v1.10.0/docs/architecture/admin-accounts.md)를 따른다.
저장소를 켜지 않으면 첫 계정만 쓸 수 있다.

`KTC_UI_PASSWORD_DB`를 생략하면 기존 로그인 설정을 사용하고 교체는 503으로 닫힌다. 준비 상태 조회는 200과 `state: "unconfigured"`로 답한다.
빈 값도 설정으로 간주한다. 활성화한 뒤에는 파일 누락, 권한 오류, 계정 불일치 시 로그인을 거부한다.

## 최초 준비

- 기존 `KTC_ADMIN_PASSWORD_HASH`에 `pbkdf2_sha256$반복수$salt$hash` 해시를 사용한다. salt와 32바이트 해시의 인코딩은 패딩 없는 Base64URL이다.
- `KTC_UI_SESSION_SECRET`에는 독립적인 무작위 비밀을 유지한다. 계정은 `KTC_ADMIN_USERNAME`의 앞뒤 공백을 제거한 값이며 기본값은 admin이다.
- 로그인한 계정은 누구나 자기 비밀번호를 바꿀 수 있다. 프록시가 외부 Host와 전달 헤더를 검증하고 덮어써야 한다. POST에는 허용된 Origin이 필수다.


단일 호스트의 전용 영속 디렉터리 `/var/lib/kor-travel/concierge-ui/auth`를 컨테이너의 같은 경로에 읽기·쓰기로 연결한다.
UI 실행 사용자 node 소유, 모드 0700으로 준비한다. SQLite 저널도 함께 쓸 수 있도록 디렉터리 전체를 연결한다.
다른 서비스와 공유하거나 네트워크 파일시스템에 두지 않는다.

서버 시작 전에 동일 마운트와 계정 설정을 사용해 한 번만 실행한다.
Node 26과 해당 릴리스의 전체 UI 의존성이 있는 /app에서 node 사용자로 실행한다.

```sh
cd /app
umask 077
node --input-type=module <<'NODE'
import { initializePasswordStore } from "@kor-travel/ui/admin-password-rotation";
const actor = process.env.KTC_ADMIN_USERNAME?.trim() || "admin";
initializePasswordStore("/var/lib/kor-travel/concierge-ui/auth/password.sqlite", actor);
NODE
```

기존 파일은 덮어쓰지 않는다. 파일 소유자와 모드 0600을 확인하고 UI 서버에 다음 값을 설정한다.

```dotenv
KTC_UI_PASSWORD_DB=/var/lib/kor-travel/concierge-ui/auth/password.sqlite
```

## 검증과 복구

로그인 후 `GET /api/auth/password`의 버전 0을 확인한다. 같은 경로에 JSON으로
`current_password`, `new_password`, `expected_version`을 POST한다.
짧은 시간에 거부된 시도가 많으면 429로 답한다. 로그인 제한은 별도다.
비밀번호를 바꾼 기기는 새 쿠키를 받아 계속 쓰고, 그 전에 로그인한 다른 기기는 다시 로그인해야 한다. 버전 1과 새 로그인 성공, 이전 비밀번호 거부를 확인한 다음 초기 해시를 환경에서 제거한다.
재시작 후에도 같은 계정, 마운트, DB 경로와 새 로그인을 확인한다.

계정 표는 새 버전이 저장소를 처음 열 때 더한다. 첫 계정의 비밀번호는 옮기지 않으므로 이전 이미지로 되돌려도 첫 계정으로 로그인된다.
더한 계정은 그동안 로그인하지 못하고 저장소에 남는다. 배포한 뒤 `GET /api/auth/accounts`의 `state`가 `ready`인지 확인한다. 다른 값이면
경로나 권한이 빠진 것이다.

여러 계정을 쓰는 버전으로 올릴 때는 API를 먼저, 웹을 나중에 바꾼다. 되돌릴 때는 웹을 먼저, API를 나중에 바꾼다. 어느 조합이든 로그인은
되지만, 이전 API는 관리자만 할 수 있는 동작을 모두 가리지 못한다. 한 번에 바꾸는 배포에서는 되돌리기 전에 웹을 멈춘다.

관리자가 모두 들어오지 못하면 서버에서 Manager의 `ui-password reset concierge`로 첫 계정을 되살린다. 다른 계정은 그대로 남는다.

DB에는 해시와 감사 기록, 계정 목록이 있다. 중지 상태에서 안전하게 백업하고 장애 시 같은 경로와 권한으로 복원한다.
이전 백업은 당시 비밀번호를 다시 활성화할 수 있다. 초기화 재실행이나 경로 해제로 복구하지 않는다.
