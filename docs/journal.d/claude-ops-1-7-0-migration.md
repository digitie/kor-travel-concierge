## 2026-12-18 — Common Python 1.7.0 운영자 확정 열 migration 0038 (T-221)

- #345가 Common Python 1.7.0으로 올렸지만 `ops_action` 보강 migration이 없었다. 1.7.0 `ActionStore`는 `resolution_actor`·`resolution_reason`을 조회·반환하므로 0037 운영 DB에서는 운영 동작 조회·실행이 실패한다.
- `20261218_0038`이 py-v1.7.0 `store_patch_sql`을 고정해 열·`resolved_by` 허용값·운영자 확정 제약·대상별 색인·새 감사 보호 함수와 runtime 역할의 새 열 UPDATE 권한을 적용한다. 역할을 분리한 DB에서 `-x` 인수를 빠뜨리면 거부한다. downgrade는 옛 보호 함수를 먼저 되돌리고 운영자 확정 행이 있어도 진행한다.
- 고정 문장과 Common 출력 대조(역할 유무), 격리한 PostgreSQL에서 내림·올림·재적용·내림 왕복과 분리 역할 인수 누락 거부 시험을 통과했다. 실제 `alembic`으로 0035 → head(분리 역할) → 0037 → head도 확인했다.
- 다음: 배포 때 앱 이미지를 올리기 전에 기존 소유자 접속과 0036과 같은 `-x runtime_role=… -x maintenance_role=…`로 `upgrade head`를 실행한다.
