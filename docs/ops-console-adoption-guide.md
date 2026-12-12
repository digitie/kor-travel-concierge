# 공용 운영 콘솔 채택 — Codex 인계 가이드 (T-221)

> 2026-12-12 소유자 결정으로 concierge 운영 콘솔의 남은 일은 Codex가 맡는다. 이 문서는 지금까지 병합된 것, 남은 일,
> env 이름, n150 배포 순서, 다른 앱 리뷰에서 반복된 지적을 한곳에 모은다. 계약 정본은 kor-travel-common
> [`docs/architecture/ops-console.md`](https://github.com/digitie/kor-travel-common/blob/main/docs/architecture/ops-console.md)
> (§13.1 체크리스트, §13.2 concierge 메모)와 ADR-022·023이다. 짧은 포인터는 [`ops-console-adoption.md`](ops-console-adoption.md).

## 1. 병합된 것

| PR | 내용 |
|---|---|
| common #121 | 설계에 concierge를 여섯 번째 채택 앱(P1)으로: §1.3 조사 행, §13 "P1 Concierge", §13.2 채택 메모 |
| #298 | 채택 포인터 `ops-console-adoption.md`, T-221 등록 |
| #299 | **데이터 평면.** Common py `0.1.0.dev8`(`060ee844`) + `ops` extra. migration `20261212_0033` — `ops_console` 스키마(common DDL 생성기: 원장 `ops_event`·pending·txmark·watermark, `ops_live_ticket_claim`, `ops_bridge_state`, `ops_action`, `ops_log`, `ops_request_log`, `ops_call_log`). `ktc/core/ops_console.py`: `RequestIdMiddleware`(수신 `X-Request-ID`는 관리자 API 인증과 같은 판정일 때만 신뢰, BFF가 자체 발급), `RequestLogMiddleware`(actor = 관리자 proxy actor), `OpsLogHandler`(WARNING 이상 + `log.tail`, SQLAlchemy `[parameters: …]` 제거), 호출 로그(`http_client()` — 요청 host로 target 분류, 응답 없는 실패도 기록 / Gemini·DeepSeek `recorded_post` / Dagster `bounded_request(sink=)`), API 전용 작은 engine, Dagster run worker `run_telemetry`(op 동안 sink + `run_id`·`step_key`), 종료 flush 상한 5초, 보존 loop(원장 24시간 seq·로그 14일·요청 7일·호출 30일·동작 400일 `done`만). 모든 engine `hide_parameters=True` |
| #300 | **실시간 채널.** `{ops}` = `/api/v1/admin/ops`(`ktc/api/ops.py`): `GET capabilities`(관리자 proxy 인증, `meta.live_cursor`·`ledger_id`), common `build_live_router`로 `WS live`·`GET live/events`(`issue_tickets=False`). topic은 실제로 내는 것만: `dagster.run`·`dagster.step`(브리지), `log.tail`, `x.concierge.crawl_run`. migration `20261212_0034` — `crawl_runs` 행 trigger가 `state` 변화 때만 원장에(데이터는 id·job_type·lane·state 코드, dedupe·data_ref NULL). Dagster 브리지(common `DagsterBridge`, NullPool leader, local·test·e2e에서는 꺼짐, 호출 로그 미기록). run worker DB 세션 `application_name = dagster-run:<id8>`, geo 호출 `X-Request-ID` 전달 |
| #301 | **화면.** ui 0.2.10·tokens 0.1.11(common artifact 16603492602, catalog `02d08af8`). BFF `POST /api/ops/live-ticket`(세션 → same-origin → Origin 허용 목록 → `Sec-Fetch-Site: same-origin` 필수 → 주체별 분당 10회 → `issueOpsTicket`, `sub`은 관리자 이름의 SHA-256 hex). `OpsLiveProvider`(capabilities 시작점부터 `x.concierge.crawl_run` 구독, 이벤트·reset 때 작업 질의 재조회 400ms 묶음, reset은 `resume`, `error:*`는 멈추고 polling), rail 아래 `OpsLiveBadge` |
| #302 | T-221 진행 갱신 |
| #303 | ticket 비밀 정본 이름 `KT_OPS_LIVE_TICKET_SECRET` 우선, 옛 `KTC_OPS_LIVE_TICKET_SECRET`은 정본이 비었을 때만(거부 규칙은 정본에도 그대로, 거부되면 옛 이름으로 넘어가지 않음) |
| Manager #693 | registry `conc` `ops_console` 블록(app `concierge`, API `kor-travel-concierge-api`, origin `KTDM_PROD_URL_CONCIERGE`, DB `kor_travel_concierge`, runtime `kor_travel_concierge_app`), API compose env = 파생물 `KT_OPS_*` 다섯, UI도 ticket 발급 env 셋, `activate-concierge` canonical env 계약에 반영 |

**배포 상태**: 위 PR은 모두 병합됐지만 n150 배포 전이다(§4). 배포 전에는 아무것도 바뀌지 않는다.

## 2. env 이름

| env | 받는 곳 | 출처(운영) | 비면 |
|---|---|---|---|
| `KT_OPS_LIVE_TICKET_SECRET` | API·UI | Manager 주입(#694, root `.env`) — 32바이트 이상, `KTC_ADMIN_PROXY_SECRET`과 다른 값 | 실시간 채널 꺼짐 |
| `KTC_OPS_LIVE_TICKET_SECRET` | API·UI | 옛 이름(#693 root `KOR_TRAVEL_CONCIERGE_OPS_LIVE_TICKET_SECRET`) — #694 배포 뒤 제거 | 정본만 씀 |
| `KT_OPS_LIVE_ALLOWED_ORIGINS` | API·UI | `${KTDM_PROD_URL_CONCIERGE}` (scheme://host[:port]만, 경로 금지) | 실시간 채널 꺼짐 |
| `KTC_OPS_LIVE_URL` | UI | root `KOR_TRAVEL_CONCIERGE_UI_OPS_LIVE_URL` = `wss://<concierge API 공개 host>/api/v1/admin/ops/live` | 화면이 live를 쓰지 않음 |
| `KT_OPS_APP`·`KT_OPS_PROMETHEUS_URL`·`KT_OPS_TELEGRAM_BOT_TOKEN`·`KT_OPS_TELEGRAM_CHAT_ID` | API | Manager 파생 | 아직 concierge가 읽지 않는다(경보·자원 화면 구현 때 읽는다) |
| `KTC_OPS_TELEMETRY_ENABLED`(true)·`KTC_OPS_LOG_LEVEL`(WARNING)·`KTC_OPS_REQUEST_LOG_SAMPLE_RATE`(0.1)·`KTC_OPS_PURGE_INTERVAL_SECONDS`(3600)·`KTC_OPS_DAGSTER_BRIDGE_ENABLED`(true) | API(+ run worker) | 기본값 그대로 | — |

## 3. 남은 일(순서 권장)

1. **common 재핀**: common py dev9 + ui ~0.2.11 합동 발행(응답 모델 T-324 #120 병합, 파이프라인 화면 T-323 #122)을 기다려 backend·dagster requirements 핀·Python 정책 ref·frontend tarball/catalog/guard ref를 함께 올린다(ui는 artifact digest·SHA256SUMS·SRI 확인, Toast는 쓰지 않으면 설치하지 않음).
2. **REST + 공용 화면**: common 응답 모델대로 `{ops}`에 `logs`(`source=system|request|audit|run`)·`calls/outbound`·`calls/inbound`·`calls/{call_id}`·`timeline/{request_id}`(로컬 원천 + geo 등 kor-travel 앱 서버 간 조회, 깊이 1)·`dagster/catalog`·`dagster/runs`·`runs/{id}`·`runs/{id}/events`·`dagster/schedules`. cursor는 common `ops.cursor`(서명). capability 목록 갱신. 화면은 공용 부품을 소비만(편집 금지) — 기존 `/dagster`(`/admin/dagster/summary`)와 BFF Dagster 경로는 같은 사실 두 곳이 되지 않게 퇴역. `crawl_runs`(작업 큐)는 앱 확장 칸 `/ops/x/jobs`.
3. **실패 서명·`failures`**: common DDL(`ops_failure_signature`·`ops_failure_occurrence`·`ops_alert_delivery`·`ops_run_summary`)이 나온 뒤 migration + 브리지 `on_run_finished` 콜백.
4. **Telegram 경보**: `KT_OPS_TELEGRAM_BOT_TOKEN`·`KT_OPS_TELEGRAM_CHAT_ID`(다섯+concierge 공용 운영 bot·그룹), 메시지 첫 줄 `[concierge]`, 전달 기록 `ops_alert_delivery`(pending 선기록 → commit → 전송).
5. **자원 화면(P3)**: `KT_OPS_PROMETHEUS_URL`(n150 `127.0.0.1:12107` 질의 gateway), DB 활동은 Manager가 만든 `ops_monitor` `SECURITY DEFINER` 함수만(앱은 존재만 확인).
6. **라이브 e2e(§13.1 #15)**: 연결·재연결·since 재개·reset·polling 대체·같은 ticket 재사용 4401·다른 Origin 403. n150 live UI e2e 러너(`scripts/n150-live-ui-e2e.sh`)에 추가.
7. **옛 비밀 이름 제거**: Manager #694 배포와 concierge 재배포 뒤 `KTC_OPS_LIVE_TICKET_SECRET` 대체 읽기(`Settings.ops_live_ticket_secret`, `ops-live.ts` `LEGACY_OPS_LIVE_TICKET_SECRET_ENV`)와 Manager의 옛 키를 지운다.
8. **DB 역할 분리(Manager와 함께)**: concierge는 역할 하나(`kor_travel_concierge_app` = DB 소유자 = runtime)라 §5.7 "runtime은 `emit_event` EXECUTE만"이 DB 경계로 강제되지 않는다. 지금은 시험 `test_no_direct_ledger_writes_outside_generator`(INSERT/UPDATE/DELETE/TRUNCATE/COPY/`nextval`/`SET CONSTRAINTS ALL` grep)로만 막는다. 근본 해결은 Manager db-init에 migration(소유자) 역할과 runtime 역할을 나누고 0033을 `runtime_roles`로 다시 grant하는 별도 결정 — Manager와 함께 연다.

## 4. n150 배포 순서

배포 절차·rollback의 정본은 [`dagster-adoption.md`](dagster-adoption.md) "전환 절차"·"장애와 rollback"과 로컬 전용 `docs/deploy-runbook.local.md`.

1. **비밀**: n150 root `.env`(`/opt/kor-travel-docker-manager/.env`)에 ticket 비밀(정본 키는 #694 기준, 옛 키 `KOR_TRAVEL_CONCIERGE_OPS_LIVE_TICKET_SECRET`도 같은 값; `openssl rand -base64 48`, 값 비출력, admin proxy 비밀과 다른 값)과 `KOR_TRAVEL_CONCIERGE_UI_OPS_LIVE_URL`. 비워 두면 live만 꺼진다.
2. **Manager 설치**(#693·#694 포함) → `ktdctl targets validate` → `sudo ktdctl ops-monitor provision --dry-run` → `provision` → `verify`. runtime 역할 `kor_travel_concierge_app`은 운영 API DSN 사용자로 확인됐다.
3. **이미지**: 병합 commit `git archive`로 API(`--target api`)·code server(`--target dagster`)·UI 빌드. code server 사용자로 `import ktc.dagster.definitions, kortravelcommon.ops.events` 확인.
4. **drain**: concierge API·MCP·code server의 진행 중 작업이 없게 한다.
5. **migration**: one-shot, 작업 디렉터리 `/app`, `python -m alembic -c /app/alembic.ini upgrade head`(0032 → 0033 → 0034, 각각 `lock_timeout` 5초 — 실패하면 drain 확인 후 재실행).
6. **재생성**: Manager root `.env`의 `KOR_TRAVEL_CONCIERGE_{API,MCP,DAGSTER,UI}_IMAGE` 갱신 → `sudo ktdctl compose-boundary activate-concierge --confirm`.
7. **확인**: 로그인 POST 200 + `Set-Cookie`(AGENTS DO NOT 10), API `/health` 응답 헤더 `X-Request-ID`, `ops_console.ops_request_log`·`ops_call_log`에 행(유지보수 run 뒤 `run_id` 채움), `ops_event`에 `dagster.run`·`x.concierge.crawl_run`, `ops_event_pending` 0, `pg_stat_activity`에 `dagster-run:%`(run 중), API 로그에 `Dagster 조회 실패` 반복 없음, 관리자 화면 배지 `live`, 작업 시작 시 목록 즉시 갱신, 다른 Origin으로 ticket route 403, 같은 ticket 재사용 4401, `ktc_ops_telemetry_records_total{outcome="dropped"}` 증가 없음.
8. 소유자: OPNsense HAProxy concierge API backend의 WS upgrade 허용·`timeout tunnel` ≥ 60초.
9. **되돌리기**: 이전 이미지 태그 → `activate-concierge`. 필요하면 `alembic downgrade 20261212_0032`(trigger·`ops_console` 스키마 제거 — 관측 데이터만). env만 비우면 live만 꺼진다.

## DB 역할 전환

Manager #700의 one-shot으로 `kor_travel_concierge_runtime`을 준비한다. 운영 관측 보존 작업에는 같은 DB에 별도 로그인
`kor_travel_concierge_ops_maintenance`를 준비한다. 두 역할에 필요한 접속 권한을 주고, 객체 소유와 역할 구성원 자격을 두지 않는다.

1. 기존 소유자 접속으로 0036을 적용한다. 두 역할 설정을 함께 넘긴다.

   ```bash
   python -m alembic -c /app/alembic.ini \
     -x runtime_role=kor_travel_concierge_runtime \
     -x maintenance_role=kor_travel_concierge_ops_maintenance upgrade head
   ```

2. runtime 접속으로 업무 읽기·쓰기, 운영 콘솔 조회, `emit_event` 실행, 원장 직접 쓰기 거부를 확인한다. 새 runtime 역할의
   `ops_monitor.contract_version()`도 확인한다.
3. 격리된 one-shot에서 정비 전용 DB 접속을 `DATABASE_URL`로 받아 `python -m ktc.cli ops-purge`를 실행한다. 현행 1시간
   주기로 실행할 수 있고 모든 보존 대상이 성공하는지 확인한다. 정비·소유 접속 값은 API·MCP·Dagster에 넘기지 않는다.
4. `KTC_OPS_PURGE_INTERVAL_SECONDS=0`으로 API 자체 삭제를 끈다. Manager root `.env`의
   `KOR_TRAVEL_CONCIERGE_DOCKER_DATABASE_URL`을 runtime 접속으로 바꾸고 `activate-concierge` 후 운영 검증을 반복한다.

되돌릴 때 앱 접속과 API 보존 주기를 먼저 원복한다. 권한까지 회수할 때는 0036 적용 때와 같은 `-x` 설정으로
`downgrade 20261213_0035`를 실행한다. 별도 역할을 쓰지 않는 배포는 `-x`를 생략해 기존 동작을 유지한다.

## 5. 리뷰에서 반복된 지적(다른 앱 채택 때도 나온 것)

- **예외 문장으로 비밀 유출**: `OpsLogHandler`는 예외 문장을 저장한다. SQLAlchemy는 bind 값을 문장에 싣는다 → 모든 engine `hide_parameters=True` + handler에서 한 번 더 제거.
- **요청 ID 신뢰 경계**: BFF가 브라우저 헤더를 통째로 넘기면 브라우저가 고른 `X-Request-ID`가 "신뢰" 경로로 들어온다 → BFF가 버리고 자체 발급, API는 관리자 인증과 같은 판정일 때만 신뢰.
- **종료 상한**: `QueueCallSink.stop`의 마지막 flush에는 상한이 없다 → 여러 sink를 `gather`로 함께 `wait_for`(하나씩 timeout을 걸면 첫 sink만 취소된다).
- **업무 pool 분리**: 관측 기록·보존 삭제·브리지는 업무 engine을 쓰지 않는다(작은 전용 engine, 문장·잠금 timeout).
- **`emit_event` 인자 순서**: `(topic, key, kind, data, dedupe_key, data_ref)` — 5번째는 dedupe다. 실행별 키를 dedupe에 넣으면 첫 이벤트 뒤가 모두 버려진다.
- **ticket 비밀 분리**: ticket은 브라우저에 보인다 → 관리자 쓰기 경계 비밀에서 파생하지 않는다. 길이·자리표시자·같은 값 거부. 정본 값이 거부되면 옛 이름으로 넘어가지 않는다(fail closed).
- **Origin 정규화 일치**: BFF(JS `URL`)와 API(Python `urlsplit`)가 같은 결과를 내야 한다 — 비 ASCII·`//` 없는 형식·역슬래시·경로·`null`·wildcard는 거부.
- **원장 reset 처리**: reset 뒤 subs를 갈아끼우면 hook이 같은 키로 보고 무시한다 → 클라이언트 `resume(since, ledgerId)`. capabilities `ledger_id`와 hello `ledger_id`가 같아야 한다(시험 있음).
- **React Doctor `no-fetch-in-effect`**: 시작점 조회는 effect가 아니라 `useQuery`(`retryDelay`).
- **Manager 계약**: UI·API env를 더하면 `c6c_deployment.py`의 concierge canonical env 정확 allowlist와 시험(`test_docker_service_config`·`test_concierge_activation`·`test_compose_references`)도 같이 고친다 — 빠뜨리면 `activate-concierge`가 거부한다.
- **브리지 호출 로그 잡음**: 2~5초 polling을 호출 로그에 남기면 하루 수만 행 → 브리지 GraphQL은 기록하지 않는다.
